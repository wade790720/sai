"""SAI-510: delete all data. Temp folders only; never the real data/."""

from __future__ import annotations

import json
import os
import socket
import stat
import subprocess
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from sai import backup, erase
from sai.runtime import server as srv
from sai.runtime.core import SaiCore

pytestmark = pytest.mark.quick


def _write(path: Path, text: str = "x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _files(root: Path) -> set[str]:
    return {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}


@pytest.fixture
def root(tmp_path: Path, monkeypatch) -> Path:
    root = tmp_path / "root"
    for rel in ("conversations/messages.jsonl", "conversations/.gitkeep", "context/items.jsonl", "settings/providers.json",
                "knowledge/workspace/b.yaml", "knowledge/examples/e.yaml", "knowledge/fixtures/f.md",
                "dev/executions.jsonl", "world_snapshots/s1/context_items.jsonl", "new_store_of_tomorrow/rows.jsonl",
                "knowledge/staging/.gitkeep", "knowledge/staging/col_1/extraction/.gitkeep"):
        _write(root / "data" / rel)
    _write(root / "data.before-restore-20261101-000000" / "context" / "items.jsonl")
    _write(root / "data.before-restore-20261101-000000" / "context" / ".gitkeep")
    _write(root / ".env.local", "KEY=1")
    monkeypatch.setenv("SAI_ROOT", str(root))
    return root


def test_nothing_is_deleted_without_a_request(root):
    before = _files(root)
    assert erase.run_pending(root / "data") is False
    assert _files(root) == before


def test_a_request_deletes_every_store_old_copies_and_snapshots(root):
    locked = root / "data" / "context" / "items.jsonl"
    os.chmod(locked, stat.S_IREAD)
    if os.name == "nt":
        subprocess.run(["attrib", "+R", str(root / "data" / "world_snapshots" / "s1")], check=True)
    _write(root / "data.restoring-abc" / "conversations" / "messages.jsonl")
    erase.request(root / "data")
    assert erase.run_pending(root / "data") is True
    assert _files(root) == {".env.local", "data/conversations/.gitkeep", "data/dev/executions.jsonl",
                            "data/knowledge/examples/e.yaml", "data/knowledge/fixtures/f.md",
                            "data/knowledge/staging/.gitkeep"}
    assert not (root / "data/knowledge/staging/col_1").exists()
    assert not (root / "data.before-restore-20261101-000000").exists()


def test_a_linked_folder_is_unlinked_and_its_target_kept(root, tmp_path):
    target = _write(tmp_path / "elsewhere" / "mine.txt").parent
    link = root / "data" / "attachments"
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)
    else:
        link.symlink_to(target, target_is_directory=True)
    erase.request(root / "data")
    erase.run_pending(root / "data")
    assert not os.path.lexists(link) and (target / "mine.txt").exists()


def test_a_link_to_a_missing_folder_does_not_block_the_delete(root, tmp_path):
    link, target = root / "data" / "attachments", tmp_path / "gone"
    target.mkdir()
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)
    else:
        link.symlink_to(target, target_is_directory=True)
    target.rmdir()
    erase.request(root / "data")
    assert erase.run_pending(root / "data") is True
    assert not os.path.lexists(link)


def test_a_failed_delete_names_the_file_and_the_next_start_finishes(root, monkeypatch):
    erase.request(root / "data")
    real = Path.unlink

    def refuse(self, *a, **kw):
        if self.name == "messages.jsonl":
            raise OSError(13, "in use", str(self))
        return real(self, *a, **kw)

    monkeypatch.setattr(Path, "unlink", refuse)
    assert srv._erase_if_requested().endswith("messages.jsonl")
    assert erase.is_pending(root / "data")
    monkeypatch.setattr(Path, "unlink", real)
    assert srv._erase_if_requested() == ""
    assert not erase.is_pending(root / "data") and not (root / "data/conversations/messages.jsonl").exists()


class _StoresWouldOpen(Exception):
    pass


def test_a_start_does_not_delete_under_a_sai_that_never_asked(root, monkeypatch, capsys):
    def stop_before_the_stores(_prefer_mock):
        raise _StoresWouldOpen

    monkeypatch.setattr(erase, "GRACE", 0.1)
    monkeypatch.setattr(srv, "load_dotenv_once", lambda: None)
    monkeypatch.setattr(srv, "_build_core", stop_before_the_stores)
    for name in ("_DATA_HOLD", "_BOUND_PORT", "_ERASE_PROBLEM"):
        monkeypatch.setattr(srv, name, None, raising=False)
    with socket.create_server(("127.0.0.1", 0)) as a_socket, socket.create_server(("127.0.0.1", 0)) as b_socket:
        a, b = a_socket.getsockname()[1], b_socket.getsockname()[1]
    try:
        with pytest.raises(_StoresWouldOpen):
            srv.serve(port=b)
        erase.request(root / "data")
        for port in (a, b):
            with pytest.raises(SystemExit, match=str(erase.EXIT_ALREADY_OPEN)):
                srv.serve(port=port)
            assert f"already running on port {b}" in capsys.readouterr().err
        assert (root / "data/conversations/messages.jsonl").exists() and erase.is_pending(root / "data")
        srv._DATA_HOLD.close()
        with pytest.raises(_StoresWouldOpen):
            srv.serve(port=a)
        assert not (root / "data/conversations/messages.jsonl").exists()
    finally:
        if srv._DATA_HOLD is not None:
            srv._DATA_HOLD.close()


def test_a_start_with_nothing_pending_waits_for_whoever_holds_start_lock(root, monkeypatch):
    monkeypatch.setattr(srv, "_DATA_HOLD", None)
    start = threading.Thread(target=srv._open_data, args=(1,), daemon=True)
    with erase.starting(root / "data"):
        start.start()
        start.join(0.3)
        assert start.is_alive(), "the start went on to open its stores while start.lock was held"
    start.join(5)
    assert not start.is_alive()
    srv._DATA_HOLD.close()


def test_a_backup_never_carries_the_request_and_a_restore_drops_it(root, tmp_path):
    erase.request(root / "data")
    made = backup.create_backup(root / "data", tmp_path / "backups", ports=())
    assert not [f for f in backup.read_manifest(made.path)["files"] if "erase" in f["path"]]
    backup.restore_backup(made.path, data_dir=root / "data", replace_live=True)
    assert not erase.is_pending(root / "data")


def _call(base: str, method: str, body: dict | None = None, origin: str = "http://localhost:5173") -> tuple[int, dict]:
    req = urllib.request.Request(f"{base}/v1/data/erase", method=method, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "Origin": origin})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


def test_the_route_needs_the_confirmation_and_can_be_cancelled(root, monkeypatch):
    monkeypatch.setattr(srv, "_CORE", SaiCore(prefer_mock=True, development_mode=False))
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.SaiRuntimeHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        assert _call(base, "POST", {})[0] == 400
        assert _call(base, "POST", {"confirm": "ERASE_ALL"}, origin="https://evil.example")[0] == 403
        assert _call(base, "GET")[1]["pending"] is False
        assert _call(base, "POST", {"confirm": "ERASE_ALL"}) == (200, {"ok": True, "pending": True})
        assert _call(base, "GET")[1]["pending"] is True
        assert (root / "data/conversations/messages.jsonl").exists()
        assert _call(base, "DELETE") == (200, {"ok": True, "pending": False})
        assert not erase.is_pending(root / "data")
    finally:
        httpd.shutdown()
        httpd.server_close()
