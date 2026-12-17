"""Backups of the data folder (DATA-SAFETY-001). Temp folders only; never the real data/."""

from __future__ import annotations

import json
import sqlite3
import zipfile
from datetime import datetime
from pathlib import Path

import pytest

from sai import backup as bk
from sai import erase

NO_PORTS: tuple[int, ...] = ()


def _write(path: Path, data: bytes | str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)
    return path


@pytest.fixture
def data(tmp_path: Path) -> Path:
    d = tmp_path / "root" / "data"
    _write(d / "conversations" / "messages.jsonl", '{"id": 1}\n{"id": 2}\n{"id": 3, "part')
    _write(d / "context" / "items.jsonl", '{"k": "v"}\n')
    _write(d / "settings" / "providers.json", '{"qwen": {"enabled": true}}')
    _write(d / "knowledge" / "workspace" / "b.yaml", "id: b\n")
    _write(d / "cache" / "big.bin", b"x" * 100)
    _write(d / "temp" / "scratch.tmp", "x")
    db = d / "memory" / "sai_memory.db"
    db.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db)
    con.execute("create table t (v text)")
    con.executemany("insert into t values (?)", [("a",), ("b",)])
    con.commit()
    con.close()
    return d


def _backup(data: Path, tmp_path: Path, **kw) -> bk.BackupResult:
    return bk.create_backup(data, tmp_path / "backups", ports=NO_PORTS, **kw)


def test_backup_restores_to_the_same_data_without_the_torn_tail(data, tmp_path):
    r = _backup(data, tmp_path)
    assert r.path.parent == tmp_path / "backups" and r.path.suffix == ".zip"
    assert r.trimmed == ["conversations/messages.jsonl"] and r.unsettled == []
    assert bk.verify_backup(r.path) == []
    out = bk.restore_backup(r.path, to=tmp_path / "restored")
    assert (out / "conversations" / "messages.jsonl").read_text() == '{"id": 1}\n{"id": 2}\n'
    assert (out / "settings" / "providers.json").read_text() == (data / "settings" / "providers.json").read_text()
    assert (out / "knowledge" / "workspace" / "b.yaml").read_text() == "id: b\n"
    con = sqlite3.connect(out / "memory" / "sai_memory.db")
    assert [v for (v,) in con.execute("select v from t order by v")] == ["a", "b"]
    con.close()
    assert not (out / "cache").exists() and not (out / "temp").exists()


def test_the_manifest_lists_every_file_with_its_checksum(data, tmp_path):
    r = _backup(data, tmp_path)
    m = bk.read_manifest(r.path)
    assert m["format"] == bk.FORMAT and m["runtime_running_on_ports"] == []
    paths = {e["path"] for e in m["files"]}
    assert paths == {"conversations/messages.jsonl", "context/items.jsonl", "settings/providers.json",
                     "knowledge/workspace/b.yaml", "memory/sai_memory.db"}
    torn = next(e for e in m["files"] if e["path"] == "conversations/messages.jsonl")
    assert torn["trimmed_tail_bytes"] == len('{"id": 3, "part')


def test_verify_catches_a_changed_or_missing_file(data, tmp_path):
    r = _backup(data, tmp_path)
    tampered = tmp_path / "tampered.zip"
    with zipfile.ZipFile(r.path) as src, zipfile.ZipFile(tampered, "w") as dst:
        for item in src.infolist():
            payload = src.read(item.filename)
            if item.filename == "data/context/items.jsonl":
                payload = b'{"k": "changed"}\n'
            if item.filename != "data/settings/providers.json":
                dst.writestr(item, payload)
    problems = bk.verify_backup(tampered)
    assert "checksum differs: context/items.jsonl" in problems
    assert "missing settings/providers.json" in problems
    with pytest.raises(bk.BackupError, match="does not verify"):
        bk.restore_backup(tampered, to=tmp_path / "never")
    assert not (tmp_path / "never").exists()


def test_retention_keeps_the_newest(data, tmp_path):
    for day in (1, 2, 3, 4):
        r = _backup(data, tmp_path, keep=2, now=datetime(2026, 11, day, 3, 0, 0))
    names = [p.name for p in bk.list_backups(tmp_path / "backups")]
    assert names == ["sai-data-20261103-030000.zip", "sai-data-20261104-030000.zip"]
    assert [p.name for p in r.pruned] == ["sai-data-20261102-030000.zip"]


def test_replacing_live_data_refuses_while_a_runtime_has_it_open(data, tmp_path):
    r = _backup(data, tmp_path)
    with erase.hold(data, 18950), pytest.raises(bk.BackupError, match="127.0.0.1:18950; stop it"):
        bk.restore_backup(r.path, data_dir=data, replace_live=True)
    assert (data / "cache" / "big.bin").exists(), "live data untouched"


def test_replacing_live_data_moves_the_current_folder_aside(data, tmp_path):
    r = _backup(data, tmp_path)
    _write(data / "context" / "items.jsonl", '{"k": "newer"}\n')
    out = bk.restore_backup(r.path, data_dir=data, replace_live=True, now=datetime(2026, 11, 2, 9, 0, 0))
    assert out == data and (data / "context" / "items.jsonl").read_text() == '{"k": "v"}\n'
    aside = data.with_name("data.before-restore-20261102-090000")
    assert (aside / "context" / "items.jsonl").read_text() == '{"k": "newer"}\n'


def test_restore_refuses_a_non_empty_target_and_unsafe_paths(data, tmp_path):
    r = _backup(data, tmp_path)
    _write(tmp_path / "busy" / "x", "x")
    with pytest.raises(bk.BackupError, match="not empty"):
        bk.restore_backup(r.path, to=tmp_path / "busy")
    evil = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil, "w") as zf:
        zf.writestr("data/../outside.txt", "x")
        zf.writestr(bk.MANIFEST, json.dumps({"format": bk.FORMAT, "files": [
            {"path": "../outside.txt", "bytes": 1, "sha256": bk._sha256(b"x")}]}))
    with pytest.raises(bk.BackupError, match="unsafe path"):
        bk.restore_backup(evil, to=tmp_path / "evil-out")
    assert not (tmp_path / "outside.txt").exists()
    # A drive-relative name is not absolute, yet on Windows it leaves the staging folder.
    drive = tmp_path / "drive.zip"
    with zipfile.ZipFile(drive, "w") as zf:
        zf.writestr("data/Z:outside.txt", "x")
        zf.writestr(
            bk.MANIFEST,
            json.dumps(
                {"format": bk.FORMAT, "files": [{"path": "Z:outside.txt", "bytes": 1, "sha256": bk._sha256(b"x")}]}
            ),
        )
    if Path("Z:outside.txt").drive:
        with pytest.raises(bk.BackupError, match="unsafe path"):
            bk.restore_backup(drive, to=tmp_path / "drive-out")


def test_the_backup_folder_cannot_be_inside_the_data_folder(data):
    with pytest.raises(bk.BackupError, match="outside the data folder"):
        bk.create_backup(data, data / "backups", ports=NO_PORTS)


def test_check_reports_damaged_lines_without_changing_anything(data):
    _write(data / "outcomes" / "outcomes.jsonl", '{"ok": 1}\nnot json\n{"ok": 2}\n')
    before = (data / "outcomes" / "outcomes.jsonl").read_bytes()
    rows = {r["path"]: r for r in bk.check_data(data)}
    assert rows["outcomes/outcomes.jsonl"] == {"path": "outcomes/outcomes.jsonl", "lines": 3, "not_json": 1, "torn_tail_bytes": 0}
    assert rows["conversations/messages.jsonl"]["torn_tail_bytes"] > 0
    assert (data / "outcomes" / "outcomes.jsonl").read_bytes() == before


def test_a_json_file_mid_rewrite_is_flagged_not_hidden(data, tmp_path):
    _write(data / "settings" / "providers.json", '{"qwen": {"enab')
    r = _backup(data, tmp_path)
    assert r.unsettled == ["settings/providers.json"]
    entry = next(e for e in bk.read_manifest(r.path)["files"] if e["path"] == "settings/providers.json")
    assert entry["unsettled"] is True
