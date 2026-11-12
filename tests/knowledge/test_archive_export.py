"""One-way originals folder and zip: <region>/<source folder>/<file>, one plan for both. No serial numbers."""

from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import sys
import threading
import urllib.request
import zipfile
from http.server import ThreadingHTTPServer
from pathlib import Path, PurePosixPath
from types import SimpleNamespace

import pytest

from sai.knowledge import archive_export as archive_module
from sai.knowledge.archive_export import (ArchiveExport, assign_names, default_archive_path, fits, plan_paths,
                                          sanitize_filename, units)
from sai.knowledge.library import Library
from sai.knowledge.models import Source, SourceKind
from sai.runtime.domain_candidate import DomainCandidateStore, DomainObservation, SupportKind
from sai.runtime.domain_placement import DomainPlacementStore, PlacementObservation

WS = "workspace.local-default"
OTHER = "workspace.other"


def _source(source_id: str, title: str, **kwargs) -> Source:
    return Source(id=source_id, source_kind=SourceKind.ARTICLE, title=title, **kwargs)


def _open(tmp_path: Path):
    library = Library(WS, root=tmp_path / "knowledge", staging_root=tmp_path / "staging",
                      domains=DomainCandidateStore(persist=False), placements=DomainPlacementStore(persist=False))
    blobs: dict[str, tuple[str, bytes]] = {}

    def read(source):
        return blobs.get(source.id)

    export = ArchiveExport(library, read)
    library.archive_export = export
    return library, export, blobs


def _region(library: Library, label: str) -> str:
    return library.domains.form_or_reinforce(workspace_id=library.workspace_id, label=label, observation=DomainObservation(
        support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref=f"form:{label}", explicit_user_named=True)).id


def _put(library: Library, source: Source, region: str) -> dict:
    """Region formation places the source; then the library records it (which exports)."""
    library.placements.record_or_reinforce(
        workspace_id=library.workspace_id, knowledge_ref=source.id, domain_ref=_region(library, region),
        observation=PlacementObservation(support_kind=SupportKind.SOURCE_GROUNDED_SIGNAL,
                                         observation_ref=f"source:{source.id}", reason="formation"))
    return library.add(source)


def _files(root: Path) -> dict[str, bytes]:
    found = {}
    for path in root.rglob("*"):
        if path.is_file() and not path.name.endswith(".sai-tmp"):
            found[path.relative_to(root).as_posix()] = path.read_bytes()
    return found


def test_export_is_off_until_turned_on_and_defaults_under_documents(tmp_path: Path):
    library, export, blobs = _open(tmp_path)
    blobs["s-a"] = ("note.pdf", b"%PDF-1.4 note")
    _put(library, _source("s-a", "筆記"), "Sai")
    assert export.status()["enabled"] is False
    assert export.status()["path_is_default"] is True
    assert export.status()["default_path"].endswith("Sai 檔案庫")
    assert Path(export.status()["default_path"]) == default_archive_path()
    assert not (tmp_path / "out").exists()


def test_a_region_move_moves_the_file_and_a_renamed_title_keeps_the_original_name(tmp_path: Path):
    library, export, blobs = _open(tmp_path)
    blobs["s-a"] = ("note.pdf", b"same-bytes")
    _put(library, _source("s-a", "舊名"), "Sai")
    root = tmp_path / "out"
    export.update(enabled=True, path=str(root))
    library.rename("s-a", "新名字")
    assert (root / "Sai" / "note.pdf").read_bytes() == b"same-bytes"
    assert not list((root / "Sai").glob("*新*"))
    library.move_to_region("s-a", _region(library, "Other"))
    assert (root / "Other" / "note.pdf").read_bytes() == b"same-bytes"
    assert not (root / "Sai").exists()


def test_a_source_with_no_bytes_is_a_markdown_header(tmp_path: Path):
    library, export, _blobs = _open(tmp_path)
    _put(library, _source("s-url", "一篇網頁", uri="https://example.com/a", retrieved_at="2026-01-02T03:04:05+00:00"), "Sai")
    root = tmp_path / "out"
    export.update(enabled=True, path=str(root))
    text = (root / "Sai" / "一篇網頁.md").read_text(encoding="utf-8")
    assert text == "來源：https://example.com/a\n匯入時間：2026-01-02T03:04:05+00:00\n"
    library.rename("s-url", "改名")
    assert (root / "Sai" / "改名.md").read_text(encoding="utf-8") == text
    assert not (root / "Sai" / "一篇網頁.md").exists()


def test_withdraw_removes_only_an_unedited_file_sai_wrote(tmp_path: Path):
    library, export, blobs = _open(tmp_path)
    blobs["s-a"] = ("a.txt", b"aaa")
    blobs["s-b"] = ("b.txt", b"bbb")
    _put(library, _source("s-a", "甲"), "Sai")
    _put(library, _source("s-b", "乙"), "Sai")
    root = tmp_path / "out"
    export.update(enabled=True, path=str(root))
    edited = root / "Sai" / "a.txt"
    edited.write_bytes(b"user")
    stray = root / "Sai" / "stray.txt"
    stray.write_text("leave", encoding="utf-8")
    export.sync()
    assert edited.read_bytes() == b"user"
    assert "Sai/a.txt" in export.status()["modified"]
    library.withdraw("s-a", reason="off")
    library.withdraw("s-b", reason="off")
    assert edited.read_bytes() == b"user"
    assert stray.read_text(encoding="utf-8") == "leave"
    assert not (root / "Sai" / "b.txt").exists()


def test_same_name_suffix_is_stable(tmp_path: Path):
    assert assign_names([("b", "note.txt"), ("a", "note.txt")]) == {"a": "note.txt", "b": "note (2).txt"}
    assert assign_names([("b", "note.txt"), ("a", "Note.txt")]) == {"a": "Note.txt", "b": "note (2).txt"}
    library, export, blobs = _open(tmp_path)
    blobs["b"] = ("note.txt", b"bee")
    blobs["a"] = ("note.txt", b"aye")
    _put(library, _source("b", "乙"), "Sai")
    _put(library, _source("a", "甲"), "Sai")
    root = tmp_path / "out"
    export.update(enabled=True, path=str(root))
    first = _files(root)
    export.sync()
    assert _files(root) == first
    assert first["Sai/note.txt"] == b"aye"
    assert first["Sai/note (2).txt"] == b"bee"


def test_names_cannot_leave_the_root(tmp_path: Path):
    library, export, blobs = _open(tmp_path)
    blobs["s-evil"] = (r"..\..\evil.txt", b"nope")
    _put(library, _source("s-evil", "壞"), r"..\..\outside")
    blobs["s-con"] = ("c.txt", b"c")
    _put(library, _source("s-con", "保留"), "CON")
    root = tmp_path / "out"
    export.update(enabled=True, path=str(root))
    files = _files(root)
    assert files
    root_r = root.resolve()
    for path in root.rglob("*"):
        path.resolve().relative_to(root_r)
    assert not (tmp_path / "evil.txt").exists()
    assert not (tmp_path / "outside").exists()
    assert all(".." not in Path(name).parts for name in files)
    folder = next(root.rglob("*CON*"))
    assert folder.is_dir()
    assert folder.name != "CON"
    long_library, long_export, long_blobs = _open(tmp_path / "long")
    long_blobs["s-long"] = ("x.txt", b"x")
    _put(long_library, _source("s-long", "長"), "A" * 300)
    long_root = tmp_path / "long-out"
    long_export.update(enabled=True, path=str(long_root))
    for path in long_root.rglob("*"):
        assert len(path.name) <= 80
        path.resolve().relative_to(long_root.resolve())


def test_a_symlink_inside_the_root_is_not_followed(tmp_path: Path):
    library, export, blobs = _open(tmp_path)
    blobs["s-a"] = ("a.txt", b"a")
    _put(library, _source("s-a", "甲"), "Sai")
    root = tmp_path / "out"
    outside = tmp_path / "outside"
    outside.mkdir()
    root.mkdir()
    try:
        (root / "Sai").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("this process cannot create a directory symlink")
    export.update(enabled=True, path=str(root))
    assert not any(outside.iterdir())
    assert export.status()["last_error"]


def test_a_folder_write_failure_does_not_fail_the_library_write(tmp_path: Path):
    library, export, blobs = _open(tmp_path)
    blocker = tmp_path / "not-a-folder"
    blocker.write_text("x", encoding="utf-8")
    export.update(enabled=True, path=str(blocker))
    blobs["s-a"] = ("a.txt", b"a")
    row = _put(library, _source("s-a", "甲"), "Sai")
    assert row is not None
    assert export.status()["last_error"]
    assert blocker.read_text(encoding="utf-8") == "x"


def test_relative_path_is_refused(tmp_path: Path):
    _library, export, _blobs = _open(tmp_path)
    with pytest.raises(ValueError):
        export.update(path="Sai 檔案庫")


def test_zip_matches_the_folder_and_omits_withdrawn_and_other_workspaces(tmp_path: Path):
    library, export, blobs = _open(tmp_path)
    blobs["s-a"] = ("a.txt", b"aaa")
    blobs["s-b"] = ("b.txt", b"bbb")
    _put(library, _source("s-a", "甲"), "Sai")
    _put(library, _source("s-b", "乙"), "Sai")
    root = tmp_path / "out"
    export.update(enabled=True, path=str(root))
    library.withdraw("s-b", reason="off")
    other = Library(OTHER, root=tmp_path / "other-knowledge", staging_root=tmp_path / "other-staging")
    other.add(_source("s-z", "別處"))
    with zipfile.ZipFile(io.BytesIO(export.zip_bytes())) as archive:
        names = archive.namelist()
        assert names == ["Sai/a.txt"]
        assert archive.read("Sai/a.txt") == b"aaa"
    assert _files(root) == {"Sai/a.txt": b"aaa"}


def test_http_toggle_stays_off_and_zip_is_this_workspace(monkeypatch, tmp_path: Path):
    from sai.runtime import server as srv
    from sai.runtime.core import SaiCore
    from tests.test_runtime_settings_002 import _post

    core = SaiCore(prefer_mock=True, development_mode=True, workspace_id=WS, persist_knowledge=True)
    monkeypatch.setattr(srv, "_CORE", core)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.SaiRuntimeHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        status, body = _post(f"{base}/v1/library/archive", {})
        assert status == 200 and body["enabled"] is False and body["path_is_default"] is True
        status, turned = _post(f"{base}/v1/library/archive", {"enabled": True, "path": str(tmp_path / "out")})
        assert status == 200 and turned["enabled"] is True and turned["last_error"] == ""
        status, refused = _post(f"{base}/v1/library/archive", {"path": "not-absolute"})
        assert status == 400 and refused["error"] == "path"
        status, refused = _post(f"{base}/v1/library/archive", {"enabled": "false"})
        assert status == 400 and refused["error"] == "enabled"
        status, refused = _post(f"{base}/v1/library/archive", {"dismiss_interrupted": "x"})
        assert status == 400 and refused["error"] == "dismiss_interrupted"
        status, refused = _post(f"{base}/v1/library/archive", {"dismiss_interrupted": [str(tmp_path / "unknown")]})
        assert status == 400 and refused["error"] == "dismiss_interrupted"
        export = core.library.archive_export
        state = export._load()
        state["orphans"][str(tmp_path / "gone" / ".sai-move-0123abcd-0")] = "A"
        export._save(state)
        status, body = _post(f"{base}/v1/library/archive", {})
        assert [item["state"] for item in body["interrupted"]] == ["waiting"]
        status, body = _post(f"{base}/v1/library/archive",
                             {"dismiss_interrupted": [str(tmp_path / "gone" / ".sai-move-0123abcd-0")]})
        assert status == 200 and body["interrupted"] == [] and "上次搬移" not in body["last_error"]
        request = urllib.request.Request(f"{base}/v1/library/archive.zip", headers={"Origin": "http://localhost:5173"})
        with urllib.request.urlopen(request, timeout=30) as response:
            payload = response.read()
            assert response.status == 200
        assert payload[:2] == b"PK"
        assert json.loads((core.library.file.parent / "archive.json").read_text(encoding="utf-8"))["v"] == 1
    finally:
        httpd.shutdown()


# --- SAI-398: the plan, <region>/<source folder>/<file> ---


def _in(source_id: str, title: str, folder: str = "") -> Source:
    meta = {"collection_path": f"{folder}/{source_id}.txt"} if folder else {}
    return _source(source_id, title, metadata=meta)


def _snapshot(root: Path, export: ArchiveExport) -> tuple[dict[str, bytes], str]:
    return _files(root), export.ledger_path.read_text(encoding="utf-8")


def test_plan_names_are_safe_on_windows_and_keep_folder_levels():
    names = {"dom_a": 'A<b>:"c"|?*', "dom_b": "trail. ", "dom_c": "NUL", "dom_d": "x/y\\z", "dom_e": "COM1"}
    paths = plan_paths([
        ("s1", "dom_a", "", "f.txt"),
        ("s2", "dom_b", "", "f.txt"),
        ("s3", "dom_c", "", "f.txt"),
        ("s4", "dom_d", "", "f.txt"),
        ("s5", "dom_e", "lpt1/AUX/./../ok.", "f.txt"),
        ("s6", None, "a/b/c", "f.txt"),
        ("s7", None, "a\\b", "g.txt"),
    ], names)
    assert paths == {
        "s1": "A_b___c____/f.txt",
        "s2": "trail/f.txt",
        "s3": "_NUL/f.txt",
        "s4": "x_y_z/f.txt",
        "s5": "_COM1/_lpt1/_AUX/ok/f.txt",
        "s6": "未歸屬/a/b/c/f.txt",
        "s7": "未歸屬/a/b/g.txt",
    }


def test_plan_measures_utf16_units_with_the_root_and_drops_deep_levels():
    deep = "/".join(["L" * 60] * 6)
    rel = plan_paths([("s1", "dom_a", deep, "x" * 76 + ".txt")], {"dom_a": "R" * 300})["s1"]
    assert rel == "R" * 60 + "/" + "L" * 60 + "/" + "x" * 76 + ".txt"
    assert plan_paths([("s1", "dom_a", deep, "f.txt")], {"dom_a": "R"})["s1"] == "R/" + "/".join(["L" * 60] * 3) + "/f.txt"
    emoji = "/".join(["\U0001F600" * 60] * 4)
    levels = []
    for root_units in (0, 40, 80):
        rel = plan_paths([("s1", "dom_a", emoji, "\U0001F600" * 20 + ".txt")], {"dom_a": "\U0001F600" * 10},
                         root_units)["s1"]
        assert fits(root_units, rel)
        assert root_units + 1 + units(rel) <= 259
        levels.append(rel.count("/") - 1)
    assert levels == [1, 1, 0]  # a 60-emoji level is 120 UTF-16 units, not 60
    assert units("\U0001F600") == 2


def test_a_path_that_cannot_fit_under_the_root_is_an_error_not_a_partial_write(tmp_path: Path):
    pad = 190 - units(str(tmp_path.absolute())) - 1
    if pad < 1:
        pytest.skip("the temporary folder is already too deep")
    library, export, blobs = _open(tmp_path)
    blobs["s-long"] = ("y" * 76 + ".txt", b"long")
    blobs["s-ok"] = ("a.txt", b"ok")
    _put(library, _in("s-long", "長"), "R" * 60)
    _put(library, _in("s-ok", "短"), "S")
    root = tmp_path / ("d" * pad)
    export.update(enabled=True, path=str(root))
    assert "路徑太長" in export.status()["last_error"]
    assert _files(root) == {"S/a.txt": b"ok"}


def test_reserved_device_names_are_checked_before_the_first_dot():
    names = {"dom_1": "CON.txt", "dom_2": "COM\u00b9", "dom_3": "conin$", "dom_4": "CONOUT$.log", "dom_5": "Console"}
    paths = plan_paths([
        ("s1", "dom_1", "aux.txt/lpt\u00b2.d", "nul.tar.gz"),
        ("s2", "dom_2", "", "con.tar.gz"),
        ("s3", "dom_3", "", "CONIN$"),
        ("s4", "dom_4", "", "prn .txt"),
        ("s5", "dom_5", "", "con_ok.txt"),
    ], names)
    assert paths == {
        "s1": "_CON.txt/_aux.txt/_lpt\u00b2.d/nul.tar.gz",
        "s2": "_COM\u00b9/con.tar.gz",
        "s3": "_conin$/CONIN$",
        "s4": "_CONOUT$.log/prn .txt",
        "s5": "Console/con_ok.txt",
    }
    assert [sanitize_filename(n) for n in ("nul.tar.gz", "con.tar.gz", "CONIN$", "prn .txt", "AUX")] == [
        "_nul.tar.gz", "_con.tar.gz", "_CONIN$", "_prn.txt", "_AUX"]
    assert [sanitize_filename(n) for n in ("COM0.txt", "lpt0", "COM10.txt")] == ["_COM0.txt", "_lpt0", "COM10.txt"]


def test_a_very_long_extension_is_cut_to_the_file_limit():
    name = sanitize_filename("a." + "e" * 120)
    assert len(name) == 80 and name.startswith("a.e")


def test_a_deduplicated_name_stays_within_the_limit():
    long = "N" * 70
    folders = plan_paths([("s1", "dom_a", "", "a.txt"), ("s2", "dom_b", "", "a.txt")], {"dom_a": long, "dom_b": long})
    second = folders["s2"].split("/")[0]
    assert len(second) == 60 and second.endswith(" (2)")
    stem = "f" * 76
    names = assign_names([("a", stem + ".txt"), ("b", stem + ".txt")])
    assert len(names["b"]) == 80 and names["b"].endswith(" (2).txt")


def test_plan_same_region_names_and_unplaced_do_not_merge():
    names = {"dom_old": "設計", "dom_new": "設計", "dom_u": "未歸屬", "dom_case": "DESIGN", "dom_low": "design"}
    paths = plan_paths([
        ("s1", "dom_old", "", "a.txt"),
        ("s2", "dom_new", "", "a.txt"),
        ("s3", "dom_u", "", "a.txt"),
        ("s4", None, "", "a.txt"),
        ("s5", "dom_case", "", "a.txt"),
        ("s6", "dom_low", "", "a.txt"),
    ], names)
    assert paths == {
        "s1": "設計/a.txt",
        "s2": "設計 (2)/a.txt",
        "s3": "未歸屬 (2)/a.txt",
        "s4": "未歸屬/a.txt",
        "s5": "DESIGN/a.txt",
        "s6": "design (2)/a.txt",
    }


def test_plan_two_sources_on_one_path_both_survive_and_are_stable():
    entries = [("s2", None, "Notes", "a.txt"), ("s1", None, "notes", "A.txt"), ("s3", None, "", "notes")]
    first = plan_paths(entries, {})
    assert first == {"s1": "未歸屬/notes/A.txt", "s2": "未歸屬/notes/a (2).txt", "s3": "未歸屬/notes (2)"}
    assert plan_paths(list(reversed(entries)), {}) == first
    assert len({rel.lower() for rel in first.values()}) == 3


def test_layout_is_region_then_source_folder_and_zip_reads_the_same_plan(tmp_path: Path):
    library, export, blobs = _open(tmp_path)
    blobs["s-a"] = ("a.txt", b"aaa")
    blobs["s-b"] = ("b.txt", b"bbb")
    blobs["s-c"] = ("c.txt", b"ccc")
    _put(library, _in("s-a", "甲", "inbox/2026"), "Sai")
    _put(library, _in("s-b", "乙"), "Sai")
    library.add(_in("s-c", "丙", "loose"))
    root = tmp_path / "out"
    export.update(enabled=True, path=str(root))
    files = _files(root)
    assert files == {"Sai/inbox/2026/a.txt": b"aaa", "Sai/b.txt": b"bbb", "未歸屬/loose/c.txt": b"ccc"}
    with zipfile.ZipFile(io.BytesIO(export.zip_bytes())) as archive:
        assert {name: archive.read(name) for name in archive.namelist()} == files


def test_rename_and_move_carry_files_and_never_overwrite_an_edit_and_a_second_sync_is_a_no_op(tmp_path: Path):
    library, export, blobs = _open(tmp_path)
    for sid in ("s-a", "s-b", "s-c"):
        blobs[sid] = (f"{sid}.txt", sid.encode())
    _put(library, _in("s-a", "甲", "inbox"), "Sai")
    _put(library, _in("s-b", "乙", "inbox"), "Sai")
    _put(library, _in("s-c", "丙"), "Other")
    root = tmp_path / "out"
    export.update(enabled=True, path=str(root))
    (root / "Sai" / "inbox" / "s-b.txt").write_bytes(b"user edit")
    (root / "Sai" / "mine.txt").write_bytes(b"user file")
    sai = library.region_index().primary["s-a"]
    library.domains.set_display_name(sai, name="Sai 新名")
    export.sync()
    assert _files(root) == {"Sai 新名/inbox/s-a.txt": b"s-a", "Sai 新名/inbox/s-b.txt": b"user edit",
                            "Sai 新名/mine.txt": b"user file", "Other/s-c.txt": b"s-c"}
    assert export.status()["modified"] == ["Sai 新名/inbox/s-b.txt"]
    library.move_to_region("s-b", _region(library, "Other"))
    library.move_to_region("s-a", _region(library, "Other"))
    files = _files(root)
    assert files == {"Other/inbox/s-a.txt": b"s-a", "Other/inbox/s-b.txt": b"user edit",
                     "Sai 新名/mine.txt": b"user file", "Other/s-c.txt": b"s-c"}
    assert not (root / "Sai 新名" / "inbox").exists()
    assert export.status()["modified"] == ["Other/inbox/s-b.txt"]
    before = _snapshot(root, export)
    export.sync()
    assert _snapshot(root, export) == before


def test_a_folder_from_the_numbered_layout_converts_without_duplicates(tmp_path: Path):
    library, export, blobs = _open(tmp_path)
    blobs["s-a"] = ("a.txt", b"aaa")
    blobs["s-b"] = ("b.txt", b"bbb")
    blobs["s-c"] = ("c.txt", b"ccc")
    _put(library, _in("s-a", "甲", "inbox"), "Sai")
    _put(library, _in("s-b", "乙"), "Sai")
    library.add(_in("s-c", "丙"))
    root = tmp_path / "out"
    old = {"s-a": ("01_Sai/a.txt", b"aaa"), "s-b": ("01_Sai/b.txt", b"user edit"), "s-c": ("02_未歸屬/c.txt", b"ccc")}
    for rel, data in old.values():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(data)
    ledger = {"v": 1, "enabled": True, "path": str(root), "last_error": "", "held": [],
              "entries": {sid: {"rel": rel, "sha256": hashlib.sha256(b"bbb" if sid == "s-b" else data).hexdigest()}
                          for sid, (rel, data) in old.items()}}
    export.ledger_path.parent.mkdir(parents=True, exist_ok=True)
    export.ledger_path.write_text(json.dumps(ledger, ensure_ascii=False), encoding="utf-8")
    export.sync()
    assert _files(root) == {"Sai/inbox/a.txt": b"aaa", "Sai/b.txt": b"user edit", "未歸屬/c.txt": b"ccc"}
    assert sorted(p.name for p in root.iterdir()) == ["Sai", "未歸屬"]
    saved = json.loads(export.ledger_path.read_text(encoding="utf-8"))
    assert saved["v"] == 1
    assert {sid: row["rel"] for sid, row in saved["entries"].items()} == {
        "s-a": "Sai/inbox/a.txt", "s-b": "Sai/b.txt", "s-c": "未歸屬/c.txt"}
    assert export.status()["modified"] == ["Sai/b.txt"]


def test_one_sync_converges_when_a_file_moves_into_a_path_another_file_leaves(tmp_path: Path):
    library, export, blobs = _open(tmp_path)
    blobs["s-1"] = ("a.txt", b"same")
    blobs["s-2"] = ("a.txt", b"same")
    _put(library, _in("s-1", "一"), "R1")
    _put(library, _in("s-2", "二"), "R2")
    root = tmp_path / "out"
    export.update(enabled=True, path=str(root))
    assert _files(root) == {"R1/a.txt": b"same", "R2/a.txt": b"same"}
    library.move_to_region("s-1", _region(library, "R2"))
    assert _files(root) == {"R2/a.txt": b"same", "R2/a (2).txt": b"same"}
    ledger = json.loads(export.ledger_path.read_text(encoding="utf-8"))["entries"]
    assert {sid: row["rel"] for sid, row in ledger.items()} == {"s-1": "R2/a.txt", "s-2": "R2/a (2).txt"}
    before = _snapshot(root, export)
    export.sync()
    assert _snapshot(root, export) == before


def test_one_sync_converges_when_files_swap_paths(tmp_path: Path):
    library, export, blobs = _open(tmp_path)
    blobs["s-1"] = ("a.txt", b"one")
    blobs["s-2"] = ("a.txt", b"two")
    _put(library, _in("s-1", "一"), "R1")
    _put(library, _in("s-2", "二"), "R2")
    root = tmp_path / "out"
    export.update(enabled=True, path=str(root))
    export.update(enabled=False)
    library.move_to_region("s-1", _region(library, "R2"))
    library.move_to_region("s-2", _region(library, "R1"))
    export.update(enabled=True)
    assert _files(root) == {"R2/a.txt": b"one", "R1/a.txt": b"two"}
    assert export.status()["last_error"] == ""
    before = _snapshot(root, export)
    export.sync()
    assert _snapshot(root, export) == before


def _edited_regions(tmp_path: Path):
    library, export, blobs = _open(tmp_path)
    blobs["s-a"] = ("a.txt", b"aaa")
    blobs["s-b"] = ("b.txt", b"bbb")
    _put(library, _in("s-a", "甲"), "A")
    _put(library, _in("s-b", "乙"), "BB")
    root = tmp_path / "out"
    export.update(enabled=True, path=str(root))
    (root / "A" / "a.txt").write_bytes(b"edited")
    (root / "A" / "mine.txt").write_bytes(b"mine")
    index = library.region_index()
    library.domains.set_display_name(index.primary["s-a"], name="A2")
    library.domains.set_display_name(index.primary["s-b"], name="BB2")
    return library, export, root


@pytest.mark.skipif(sys.platform != "win32", reason="an open handle blocks a rename only on Windows")
def test_a_file_held_open_turns_the_batch_back_and_keeps_the_edit_listed(tmp_path: Path):
    _library, export, root = _edited_regions(tmp_path)
    with (root / "BB" / "b.txt").open("rb"):
        export.sync()
        status = export.status()
        assert status["last_error"]
        assert not list(root.glob(".sai-move-*"))
        assert _files(root) == {"A/a.txt": b"edited", "A/mine.txt": b"mine", "BB/b.txt": b"bbb"}
        assert status["modified"] == ["A/a.txt"]
    export.sync()
    assert _files(root) == {"A2/a.txt": b"edited", "A2/mine.txt": b"mine", "BB2/b.txt": b"bbb"}
    assert export.status()["modified"] == ["A2/a.txt"]
    assert export.status()["last_error"] == ""


def test_a_failed_placement_stays_journaled_and_finishes_on_the_next_sync(tmp_path: Path, monkeypatch):
    _library, export, root = _edited_regions(tmp_path)
    real = Path.rename

    def refuse(self, target):
        if "BB2" in Path(target).parts:
            raise PermissionError(5, "held open")
        return real(self, target)

    monkeypatch.setattr(Path, "rename", refuse)
    export.sync()
    status = export.status()
    assert status["last_error"] and status["modified"] == ["A2/a.txt"]
    assert json.loads(export.ledger_path.read_text(encoding="utf-8"))["moving"]["rows"]
    monkeypatch.setattr(Path, "rename", real)
    export.sync()
    assert _files(root) == {"A2/a.txt": b"edited", "A2/mine.txt": b"mine", "BB2/b.txt": b"bbb"}
    assert export.status()["modified"] == ["A2/a.txt"]
    assert export.status()["last_error"] == ""


def test_last_error_counts_every_problem(tmp_path: Path, monkeypatch):
    library, export, blobs = _open(tmp_path)
    for sid in ("s-1", "s-2", "s-3"):
        blobs[sid] = (f"{sid}.txt", sid.encode())
        _put(library, _in(sid, sid), "R")
    monkeypatch.setattr(archive_module, "_write", lambda *a, **k: (_ for _ in ()).throw(PermissionError("denied")))
    export.update(enabled=True, path=str(tmp_path / "out"))
    assert export.status()["last_error"] == "共 3 個問題，第一個：denied"


def test_a_damaged_ledger_stops_export_visibly_and_is_kept(tmp_path: Path):
    library, export, blobs = _open(tmp_path)
    blobs["s-a"] = ("a.txt", b"aaa")
    _put(library, _in("s-a", "甲"), "A")
    root = tmp_path / "out"
    export.update(enabled=True, path=str(root))
    (root / "A" / "a.txt").write_bytes(b"edited")
    export.ledger_path.write_text('{"v": 1, "enabled": tr', encoding="utf-8")
    status = export.status()
    assert status["enabled"] is False and "無法讀取" in status["last_error"]
    copies = list(export.ledger_path.parent.glob("archive.damaged-*.json"))
    assert [c.read_text(encoding="utf-8") for c in copies] == ['{"v": 1, "enabled": tr']
    export.sync()
    assert (root / "A" / "a.txt").read_bytes() == b"edited"
    export.update(enabled=True, path=str(root))
    assert (root / "A" / "a.txt").read_bytes() == b"edited"
    assert export.status()["blocked"] == ["A/a.txt"]


def test_a_half_written_temp_file_is_removed_on_the_next_sync(tmp_path: Path):
    library, export, blobs = _open(tmp_path)
    blobs["s-a"] = ("a.txt", b"aaa")
    _put(library, _in("s-a", "甲"), "A")
    root = tmp_path / "out"
    export.update(enabled=True, path=str(root))
    (root / "A" / "a.txt.sai-tmp").write_bytes(b"half")
    (root / "A" / "keep.tmp").write_bytes(b"person")
    export.sync()
    assert _files(root) == {"A/a.txt": b"aaa", "A/keep.tmp": b"person"}


# --- Crash matrix: every rename and every os.replace (the ledger's and each file write's) is a step; a crash may
# land before any of them, so also between a temporary write and its replace.
#
# The default run sweeps every single-crash point and samples the second-crash sweep (every third pair) and the
# crash-plus-interference sweep (every second crash point). SAI_TEST_EXHAUSTIVE=1 runs all of both.

EXHAUSTIVE = os.environ.get("SAI_TEST_EXHAUSTIVE") == "1"


class _Crash(BaseException):
    pass


class _PlanExport(ArchiveExport):
    """The export with a fixed plan, so a matrix case is a pair of layouts and no library work."""

    def __init__(self, base: Path) -> None:
        super().__init__(SimpleNamespace(file=base / "lib" / "shelves.jsonl"), lambda _source: None)
        self.plan: dict[str, str] = {}
        self.version = 0

    def _planned(self, root_units: int = 0) -> list[tuple[str, str, bytes]]:
        return [(sid, rel, _bytes(sid, self.version)) for sid, rel in sorted(self.plan.items())]


def _bytes(sid: str, version: int) -> bytes:
    return f"{sid} v{version}".encode()


_PLANS = {
    "two": ({"s-a": "A/s-a.txt", "s-b": "B/s-b.txt"}, {"s-a": "A2/s-a.txt", "s-b": "B2/s-b.txt"}),
    "three": ({"s-a": "A/s-a.txt", "s-b": "B/s-b.txt", "s-c": "C/s-c.txt"},
              {"s-a": "A2/s-a.txt", "s-b": "B2/s-b.txt", "s-c": "C2/s-c.txt"}),
    "chain2": ({"s-a": "A/s-a.txt", "s-b": "B/s-b.txt"}, {"s-a": "B/s-a.txt", "s-b": "C/s-b.txt"}),
    "chain3": ({"s-a": "A/s-a.txt", "s-b": "B/s-b.txt", "s-c": "C/s-c.txt"},
               {"s-a": "B/s-a.txt", "s-b": "C/s-b.txt", "s-c": "D/s-c.txt"}),
    "swap": ({"s-a": "A/s-a.txt", "s-b": "B/s-b.txt"}, {"s-a": "B/s-a.txt", "s-b": "A/s-b.txt"}),
    "cycle3": ({"s-a": "A/s-a.txt", "s-b": "B/s-b.txt", "s-c": "C/s-c.txt"},
               {"s-a": "B/s-a.txt", "s-b": "C/s-b.txt", "s-c": "A/s-c.txt"}),
    "rename_and_file": ({"s-a": "A/s-a.txt", "s-b": "B/s-b.txt", "s-c": "B/s-c.txt"},
                        {"s-a": "A2/s-a.txt", "s-b": "B/s-b.txt", "s-c": "C/s-c.txt"}),
}


def _sync_crashing(export: ArchiveExport, crash_at: int) -> bool:
    """One sync that raises before step `crash_at`. True when the crash fired."""
    count = [0]
    real_rename, real_replace = Path.rename, os.replace

    def step() -> None:
        count[0] += 1
        if count[0] == crash_at:
            raise _Crash()

    def rename(self, target):
        step()
        return real_rename(self, target)

    def replace(src, dst):
        step()
        return real_replace(src, dst)

    Path.rename, os.replace = rename, replace
    try:
        export.sync()
    except _Crash:
        return True
    finally:
        Path.rename, os.replace = real_rename, real_replace
    return False


def _listing(root: Path, export: ArchiveExport) -> tuple:
    return (sorted((p.relative_to(root).as_posix(), p.read_bytes(), p.stat().st_mtime_ns)
                   for p in root.rglob("*") if p.is_file()), export.ledger_path.read_bytes())


def _all_files(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def _leftovers(root: Path) -> list[Path]:
    return [p for p in root.rglob("*") if p.name.startswith(".sai-move-") or p.name.endswith(".sai-tmp")]


def _folder(rel: str) -> str:
    return rel.split("/")[0]


def _start(base: Path, before: dict[str, str]) -> tuple[_PlanExport, Path, dict[str, str]]:
    """Export `before`, then in EVERY folder edit one Sai file and add one file of the person's."""
    export = _PlanExport(base)
    root = base / "out"
    export.plan = before
    export.update(enabled=True, path=str(root))
    edited: dict[str, str] = {}
    for folder in sorted({_folder(rel) for rel in before.values()}):
        sid = max(sid for sid, rel in before.items() if _folder(rel) == folder)
        edited[folder] = sid
        (root / before[sid]).write_bytes(b"edited " + sid.encode())
        (root / folder / f"mine-{folder}.txt").write_bytes(b"mine " + folder.encode())
    return export, root, edited


def _where_mine_goes(before: dict[str, str], after: dict[str, str], folder: str) -> str:
    """A folder whose Sai files all move to one new folder is renamed, the person's file with it."""
    targets = {_folder(after[sid]) for sid, rel in before.items() if _folder(rel) == folder}
    return targets.pop() if len(targets) == 1 else folder


def _matrix_case(base: Path, before: dict[str, str], after: dict[str, str], crashes: list[int]) -> list[bool]:
    export, root, edited = _start(base, before)
    export.plan, export.version = after, 1
    fired = [_sync_crashing(export, n) for n in crashes]
    export.sync()
    case = f"crashes={crashes}"
    files = _all_files(root)
    assert not _leftovers(root), case
    for folder, sid in edited.items():
        assert [rel for rel, data in files.items() if data == b"edited " + sid.encode()] == [after[sid]], case
        want = f"{_where_mine_goes(before, after, folder)}/mine-{folder}.txt"
        assert [rel for rel, data in files.items() if data == b"mine " + folder.encode()] == [want], case
    status = export.status()
    assert sorted(status["modified"]) == sorted(after[sid] for sid in edited.values()), case
    assert status["blocked"] == [] and status["last_error"] == "", case
    saved = json.loads(export.ledger_path.read_text(encoding="utf-8"))
    assert saved["moving"] == {}, case
    mine = {rel for rel in files if PurePosixPath(rel).name.startswith("mine-")}
    assert {row["rel"] for row in saved["entries"].values()} == set(files) - mine, case
    assert all(files[rel] == _bytes(sid, 1) for sid, rel in after.items() if sid not in edited.values()), case
    before_listing = _listing(root, export)
    export.sync()
    assert _listing(root, export) == before_listing, case
    return fired


@pytest.mark.slow
@pytest.mark.parametrize("plan", sorted(_PLANS))
def test_a_crash_at_any_step_converges_in_one_clean_sync(tmp_path: Path, plan: str):
    before, after = _PLANS[plan]
    n = 1
    while _matrix_case(tmp_path / str(n), before, after, [n])[0]:
        n += 1
    assert n > 4


@pytest.mark.slow
@pytest.mark.parametrize("plan", sorted(_PLANS))
def test_a_second_crash_during_recovery_still_converges(tmp_path: Path, plan: str):
    """Every pair with SAI_TEST_EXHAUSTIVE=1; otherwise every third pair (a fixed sample, both crashes fire)."""
    before, after = _PLANS[plan]
    stride = 1 if EXHAUSTIVE else 3
    cases = 0
    first = 1
    while True:
        second = 1 + (first % stride)
        while True:
            fired = _matrix_case(tmp_path / f"{first}-{second}", before, after, [first, second])
            if not fired[0] or not fired[1]:
                break
            cases += 1
            second += stride
        if not fired[0]:
            break
        first += 1
    assert cases >= 4


def _interfered_case(base: Path, before: dict[str, str], after: dict[str, str], crash: int, folder: str,
                     remove: bool) -> bool:
    """A crash, then the person renames (or removes) `folder` if it is still there, then two syncs."""
    export, root, edited = _start(base, before)
    export.plan, export.version = after, 1
    fired = _sync_crashing(export, crash)
    target = root / folder
    if target.is_dir():
        if remove:
            shutil.rmtree(target)
        else:
            target.rename(root / "person-moved-it")
    export.sync()
    export.sync()
    case = f"crash={crash} folder={folder} remove={remove}"
    if json.loads(export.ledger_path.read_text(encoding="utf-8"))["moving"]:
        # Fail closed: Sai could not prove what the person's change left, so it stopped and listed the rows.
        status = export.status()
        assert "已停止同步" in status["last_error"], case
        assert any(item["state"] == "stopped" for item in status["interrupted"]), case
        export.update(enabled=False)  # the way out the message names
        export.update(enabled=True)
        assert "已停止同步" not in export.status()["last_error"], case
    files = _all_files(root)
    # A half-written temp the person carried into their own folder is theirs now; Sai does not reach into it.
    assert not [p for p in _leftovers(root) if "person-moved-it" not in p.relative_to(root).parts], case
    files = {rel: data for rel, data in files.items() if not rel.endswith(".sai-tmp")}
    # Likewise a marker inside a placed folder the person then moved away: Sai cannot locate that folder.
    assert not [rel for rel in files if rel.endswith(".sai-batch") and "person-moved-it" not in rel.split("/")], case
    assert json.loads(export.ledger_path.read_text(encoding="utf-8"))["moving"] == {}, case
    status = export.status()
    assert status["blocked"] == [], case
    assert all(item["state"] in ("moved", "missing") for item in status["interrupted"]), case
    for sid, rel in after.items():
        assert files[rel] in (_bytes(sid, 1), b"edited " + sid.encode()), case
    if not remove:
        for name in [b"edited " + sid.encode() for sid in edited.values()] + [b"mine " + f.encode() for f in edited]:
            assert sum(data == name for data in files.values()) == 1, case
    before_listing = _listing(root, export)
    export.sync()
    assert _listing(root, export) == before_listing, case
    return fired


@pytest.mark.slow
@pytest.mark.parametrize("plan", sorted(_PLANS))
def test_the_person_moving_or_removing_a_folder_mid_batch_never_strands_a_file(tmp_path: Path, plan: str):
    """Every crash point with SAI_TEST_EXHAUSTIVE=1; otherwise every second one, offset per folder and variant."""
    before, after = _PLANS[plan]
    stride = 1 if EXHAUSTIVE else 2
    cases = 0
    for remove in (False, True):
        for index, folder in enumerate(sorted({_folder(rel) for rel in before.values()})):
            n = 1 + (index + remove) % stride
            while _interfered_case(tmp_path / f"{remove:d}-{folder}-{n}", before, after, n, folder, remove):
                cases += 1
                n += stride
    assert cases >= 8


def _crash_after(export: ArchiveExport, staged: int) -> None:
    """One sync that stops right after its `staged`-th rename into a staging name, before the ledger write."""
    real = Path.rename
    count = [0]

    def rename(self, target):
        result = real(self, target)
        if Path(target).name.startswith(".sai-move-"):
            count[0] += 1
            if count[0] == staged:
                raise _Crash()
        return result

    Path.rename = rename
    try:
        with pytest.raises(_Crash):
            export.sync()
    finally:
        Path.rename = real


def test_a_moved_away_source_turns_the_batch_back_and_nothing_is_stranded(tmp_path: Path):
    """Reviewer repro 1: chain A->B, B->C, C->D; crash after A is staged; the person renames C."""
    before, after = _PLANS["chain3"]
    export, root, _edited = _start(tmp_path, before)
    export.plan, export.version = after, 1
    _crash_after(export, 1)
    (root / "C").rename(root / "person-moved-it")
    export.sync()
    export.sync()
    assert not _leftovers(root)
    assert json.loads(export.ledger_path.read_text(encoding="utf-8"))["moving"] == {}
    assert export.status()["last_error"] == ""
    assert _all_files(root) == {
        "B/s-a.txt": b"edited s-a", "B/mine-A.txt": b"mine A",
        "C/s-b.txt": b"edited s-b", "C/mine-B.txt": b"mine B",
        "D/s-c.txt": _bytes("s-c", 1),
        "person-moved-it/s-c.txt": b"edited s-c", "person-moved-it/mine-C.txt": b"mine C",
    }


def test_changing_the_folder_or_turning_off_releases_an_unfinished_batch_visibly(tmp_path: Path):
    """Reviewer repro 2: a swap stopped after one folder is staged; then a new folder, off, on."""
    before, after = _PLANS["swap"]
    export, root, _edited = _start(tmp_path, before)
    export.plan, export.version = after, 1
    _crash_after(export, 1)
    new_root = tmp_path / "new-out"
    export.update(path=str(new_root))
    export.update(enabled=False)
    export.update(enabled=True)
    saved = json.loads(export.ledger_path.read_text(encoding="utf-8"))
    assert saved["moving"] == {} and saved["orphans"] == {}
    assert _all_files(new_root) == {"B/s-a.txt": _bytes("s-a", 1), "A/s-b.txt": _bytes("s-b", 1)}
    assert not _leftovers(root)
    assert _all_files(root) == {"搬移中斷/A/s-a.txt": b"edited s-a", "搬移中斷/A/mine-A.txt": b"mine A",
                                "B/s-b.txt": b"edited s-b", "B/mine-B.txt": b"mine B"}
    status = export.status()
    assert _listed(status) == [str(root / "搬移中斷" / "A")]
    assert "搬移中斷" in status["last_error"] and str(root / "搬移中斷" / "A") in status["last_error"]
    shutil.rmtree(root / "搬移中斷")
    assert export.status()["last_error"] == ""


def test_turning_off_releases_a_stopped_batch_and_turning_on_starts_clean(tmp_path: Path):
    before, after = _PLANS["two"]
    export, root, _edited = _start(tmp_path, before)
    export.plan, export.version = after, 1
    _crash_after(export, 2)
    (root / "A2").mkdir()
    (root / "A2" / "person.txt").write_bytes(b"person")
    export.sync()
    assert "已停止同步" in export.status()["last_error"]
    export.sync()
    assert "已停止同步" in export.status()["last_error"]
    export.update(enabled=False)
    assert json.loads(export.ledger_path.read_text(encoding="utf-8"))["moving"] == {}
    assert _all_files(root) == {"搬移中斷/A/s-a.txt": b"edited s-a", "搬移中斷/A/mine-A.txt": b"mine A",
                                "搬移中斷/B/s-b.txt": b"edited s-b", "搬移中斷/B/mine-B.txt": b"mine B",
                                "A2/person.txt": b"person"}
    assert "搬移中斷" in export.status()["last_error"]
    export.update(enabled=True)
    files = _all_files(root)
    assert files["A2/s-a.txt"] == _bytes("s-a", 1) and files["B2/s-b.txt"] == _bytes("s-b", 1)
    assert files["A2/person.txt"] == b"person" and not _leftovers(root)
    assert "已停止同步" not in export.status()["last_error"]


def test_a_staged_folder_from_an_older_version_becomes_visible(tmp_path: Path):
    library, export, blobs = _open(tmp_path)
    blobs["s-a"] = ("a.txt", b"aaa")
    _put(library, _in("s-a", "甲"), "A")
    root = tmp_path / "out"
    export.update(enabled=True, path=str(root))
    (root / ".sai-move-0").mkdir()
    (root / ".sai-move-0" / "kept.txt").write_bytes(b"kept")
    export.sync()
    assert _files(root) == {"A/a.txt": b"aaa", "搬移中斷/sai-move-0/kept.txt": b"kept"}
    assert _listed(export.status()) == [str(root / "搬移中斷" / "sai-move-0")]
    export.update(enabled=True)
    assert _files(root)["A/a.txt"] == b"aaa"


def _journal_ledger(root: Path, rows: list[dict]) -> dict:
    return {"v": 1, "enabled": True, "path": str(root), "last_error": "", "held": [],
            "entries": {"s-a": {"rel": "A/a.txt", "sha256": hashlib.sha256(b"aaa").hexdigest()}},
            "moving": {"direction": "forward", "rows": rows}}


def test_an_unreadable_journal_row_stops_export_visibly_and_keeps_names(tmp_path: Path):
    """A journal row without `entries` is damage, not an empty journal; the staged file keeps its name."""
    library, export, blobs = _open(tmp_path)
    blobs["s-a"] = ("a.txt", b"aaa")
    _put(library, _in("s-a", "甲"), "A")
    root = tmp_path / "out"
    export.update(enabled=True, path=str(root))
    (root / "A" / "a.txt").rename(root / ".sai-move-0123abcd-0")
    ledger = _journal_ledger(root, [{"tmp": ".sai-move-0123abcd-0", "src": "A/a.txt", "dst": "B/a.txt", "state": "staged"}])
    export.ledger_path.write_text(json.dumps(ledger, ensure_ascii=False), encoding="utf-8")
    status = export.status()
    assert status["enabled"] is False and "無法讀取" in status["last_error"]
    assert status["path"] == str(root) and status["path_is_default"] is False
    assert list(export.ledger_path.parent.glob("archive.damaged-*.json"))
    export.update(enabled=True)
    assert _files(root) == {"A/a.txt": b"aaa", "搬移中斷/a.txt": b"aaa"}
    assert _listed(export.status()) == [str(root / "搬移中斷" / "a.txt")]


def test_a_torn_ledger_keeps_the_chosen_folder_and_the_staged_names(tmp_path: Path):
    library, export, blobs = _open(tmp_path)
    blobs["s-a"] = ("a.txt", b"aaa")
    _put(library, _in("s-a", "甲"), "A")
    root = tmp_path / "out"
    export.update(enabled=True, path=str(root))
    (root / "A" / "a.txt").rename(root / ".sai-move-0123abcd-0")
    (root / ".sai-move-mine").mkdir()
    text = json.dumps(_journal_ledger(root, [{"tmp": ".sai-move-0123abcd-0", "src": "A/a.txt", "dst": "B/a.txt",
                                              "state": "staged", "entries": {"s-a": "B/a.txt"}}]), ensure_ascii=False)
    export.ledger_path.write_text(text[:-12], encoding="utf-8")
    status = export.status()
    assert status["enabled"] is False and status["path"] == str(root) and status["needs_path"] is False
    export.update(enabled=True)
    assert _files(root) == {"A/a.txt": b"aaa", "搬移中斷/a.txt": b"aaa"}
    assert (root / ".sai-move-mine").is_dir()


def test_a_torn_ledger_without_a_readable_folder_asks_for_one(tmp_path: Path, monkeypatch):
    fallback = tmp_path / "default-must-stay-empty"
    monkeypatch.setattr(archive_module, "default_archive_path", lambda: fallback)
    _library, export, _blobs = _open(tmp_path)
    export.ledger_path.parent.mkdir(parents=True, exist_ok=True)
    export.ledger_path.write_text('{"v": 1, "enabled": tr', encoding="utf-8")
    assert export.status()["needs_path"] is True
    status = export.update(enabled=True)
    assert status["enabled"] is False and "重新選擇" in status["last_error"]
    assert not fallback.exists()
    assert export.update(enabled=True, path=str(tmp_path / "chosen"))["enabled"] is True


def test_sai_temp_files_are_cleaned_and_the_person_s_look_alikes_are_not(tmp_path: Path):
    library, export, blobs = _open(tmp_path)
    blobs["s-a"] = ("a.txt", b"aaa")
    _put(library, _in("s-a", "甲"), "A")
    root = tmp_path / "out"
    export.update(enabled=True, path=str(root))
    leftover = export.ledger_path.with_name("archive.99999.tmp")
    leftover.write_text("{", encoding="utf-8")
    (root / "A" / "notes.sai-tmp").write_bytes(b"person")
    (root / "A" / "empty-mine").mkdir()
    (root / "mine-empty").mkdir()
    (root / ".sai-move-mine").mkdir()
    (root / ".sai-move-mine" / "x.txt").write_bytes(b"x")
    library.domains.set_display_name(library.region_index().primary["s-a"], name="A2")
    export.sync()
    assert not leftover.exists()
    assert _all_files(root) == {"A2/a.txt": b"aaa", "A2/notes.sai-tmp": b"person", ".sai-move-mine/x.txt": b"x"}
    assert (root / "A2" / "empty-mine").is_dir() and (root / "mine-empty").is_dir()


def test_ledger_and_file_writes_are_forced_to_disk_before_replace(tmp_path: Path, monkeypatch):
    synced: list[int] = []
    real = os.fsync
    monkeypatch.setattr(archive_module.os, "fsync", lambda fd: (synced.append(fd), real(fd)))
    library, export, blobs = _open(tmp_path)
    blobs["s-a"] = ("a.txt", b"aaa")
    _put(library, _in("s-a", "甲"), "A")
    calls: list[str] = []
    real_replace = os.replace

    def replace(src, dst):
        calls.append(f"{len(synced)}:{Path(dst).name}")
        return real_replace(src, dst)

    monkeypatch.setattr(archive_module.os, "replace", replace)
    export.update(enabled=True, path=str(tmp_path / "out"))
    assert any(call.endswith(":a.txt") for call in calls) and any(call.endswith(":archive.json") for call in calls)
    assert all(int(call.split(":")[0]) >= index + 1 for index, call in enumerate(calls))


def test_an_unreachable_old_root_keeps_the_staged_items_until_it_returns(tmp_path: Path):
    """Review-5 repro: the old root disappears (an unplugged drive) while a batch is pending."""
    before, after = _PLANS["swap"]
    export, root, _edited = _start(tmp_path, before)
    export.plan, export.version = after, 1
    _crash_after(export, 1)
    unplugged = tmp_path / "out-unplugged"  # the export root is gone; the ledger beside the library stays
    root.rename(unplugged)
    new_root = tmp_path / "other"
    status = export.update(path=str(new_root))
    saved = json.loads(export.ledger_path.read_text(encoding="utf-8"))
    assert saved["moving"] == {} and len(saved["orphans"]) == 2
    assert len(status["interrupted"]) == 2 and "無法移動" in status["last_error"]
    export.sync()
    assert len(json.loads(export.ledger_path.read_text(encoding="utf-8"))["orphans"]) == 2
    unplugged.rename(root)
    export.update(path=str(root))
    status = _dismiss_missing(export, 1)  # row B never staged; with the root away Sai could not know
    saved = json.loads(export.ledger_path.read_text(encoding="utf-8"))
    assert saved["orphans"] == {} and not _leftovers(root)
    files = _all_files(root)
    assert files["搬移中斷/A/s-a.txt"] == b"edited s-a" and files["搬移中斷/A/mine-A.txt"] == b"mine A"
    assert files["B/s-b.txt"] == b"edited s-b" and files["B/mine-B.txt"] == b"mine B"
    assert _listed(status) == [str(root / "搬移中斷" / "A")] and "搬移中斷" in status["last_error"]


def test_an_orphan_waiting_for_its_root_is_picked_up_by_a_sync_while_export_is_off(tmp_path: Path):
    before, after = _PLANS["swap"]
    export, root, _edited = _start(tmp_path, before)
    export.plan, export.version = after, 1
    _crash_after(export, 1)
    root.rename(tmp_path / "away")
    export.update(enabled=False)
    assert len(json.loads(export.ledger_path.read_text(encoding="utf-8"))["orphans"]) == 2
    (tmp_path / "away").rename(root)
    export.sync()
    _dismiss_missing(export, 1)
    assert json.loads(export.ledger_path.read_text(encoding="utf-8"))["orphans"] == {}
    assert _all_files(root)["搬移中斷/A/s-a.txt"] == b"edited s-a" and not _leftovers(root)


def test_a_failed_move_into_interrupted_is_plain_and_retried(tmp_path: Path, monkeypatch):
    before, after = _PLANS["swap"]
    export, root, _edited = _start(tmp_path, before)
    export.plan, export.version = after, 1
    _crash_after(export, 1)
    real = Path.rename

    def refuse(self, target):
        if "搬移中斷" in Path(target).parts:
            raise PermissionError(5, "Access is denied", str(self))
        return real(self, target)

    monkeypatch.setattr(Path, "rename", refuse)
    status = export.update(enabled=False)
    assert "Access" not in status["last_error"] and "WinError" not in status["last_error"]
    assert "重新開啟匯出時再試" in status["last_error"]
    assert len(json.loads(export.ledger_path.read_text(encoding="utf-8"))["orphans"]) == 1  # the one staged row
    monkeypatch.setattr(Path, "rename", real)
    export.update(enabled=True)
    assert json.loads(export.ledger_path.read_text(encoding="utf-8"))["orphans"] == {}
    assert _all_files(root)["搬移中斷/A/s-a.txt"] == b"edited s-a"


def test_a_reused_interrupted_name_is_listed_once(tmp_path: Path):
    root = tmp_path / "out"
    (root / ".sai-move-0123abcd-0").mkdir(parents=True)
    dest = str(root / "搬移中斷" / "A")
    state = {"orphans": {str(root / ".sai-move-0123abcd-0"): "A"}, "interrupted": [dest]}
    archive_module._uncover(state, [])
    assert state == {"orphans": {}, "interrupted": [dest]}


def test_the_stop_message_names_the_way_out(tmp_path: Path):
    before, after = _PLANS["two"]
    export, root, _edited = _start(tmp_path, before)
    export.plan, export.version = after, 1
    _crash_after(export, 2)
    (root / "A2").mkdir()
    export.sync()
    error = export.status()["last_error"]
    assert "已停止同步" in error and "關閉再開啟匯出" in error and "選擇另一個資料夾" in error


@pytest.mark.parametrize("calls", [
    [{"path": ""}, {"enabled": True}],
    [{"enabled": True, "path": "   "}],
    [{"path": "   "}, {"enabled": True, "path": ""}],
])
def test_a_blank_path_does_not_clear_needs_path(tmp_path: Path, monkeypatch, calls):
    fallback = tmp_path / "default-must-stay-empty"
    monkeypatch.setattr(archive_module, "default_archive_path", lambda: fallback)
    _library, export, _blobs = _open(tmp_path)
    export.ledger_path.parent.mkdir(parents=True, exist_ok=True)
    export.ledger_path.write_text('{"v": 1, "enabled": tr', encoding="utf-8")
    status = export.status()
    assert status["needs_path"] is True and status["path"] == "" and status["path_is_default"] is False
    for call in calls:
        status = export.update(**call)
    assert status["enabled"] is False and status["needs_path"] is True and status["path"] == ""
    assert not fallback.exists()
    status = export.update(enabled=True, path=str(tmp_path / "chosen"))
    assert status["enabled"] is True and status["needs_path"] is False and status["path"] == str(tmp_path / "chosen")


@pytest.mark.parametrize("gone", ["root", "parent"])
def test_turning_export_on_does_not_recreate_a_missing_root_with_staged_items_waiting(tmp_path: Path, gone: str):
    """Review-6 repro: off while the root is away, then on with the same path."""
    before, after = _PLANS["swap"]
    export, _root, _edited = _start(tmp_path / "keep", before)
    root = tmp_path / "drive" / "out"
    export.ledger_path.unlink()
    export.update(enabled=True, path=str(root))
    for folder in ("A", "B"):
        (root / folder / f"mine-{folder}.txt").write_bytes(b"mine " + folder.encode())
    export.plan, export.version = after, 1
    _crash_after(export, 1)
    moved = root if gone == "root" else root.parent
    moved.rename(tmp_path / "away")
    export.update(enabled=False)
    status = export.update(enabled=True)
    saved = json.loads(export.ledger_path.read_text(encoding="utf-8"))
    assert len(saved["orphans"]) == 2 and not root.exists()
    assert "找不到匯出資料夾" in status["last_error"] and "選擇另一個資料夾" in status["last_error"]
    assert len(status["interrupted"]) == 2
    (tmp_path / "away").rename(moved)
    export.sync()
    _dismiss_missing(export, 1)
    assert json.loads(export.ledger_path.read_text(encoding="utf-8"))["orphans"] == {}
    files = _all_files(root)
    assert files["搬移中斷/A/s-a.txt"] == b"s-a v0" and files["搬移中斷/A/mine-A.txt"] == b"mine A"
    assert not _leftovers(root)


def test_a_pending_journal_does_not_recreate_a_missing_root(tmp_path: Path):
    """p3b: a sync with export on and the root missing must not read the journal as finished."""
    before, after = _PLANS["swap"]
    export, root, _edited = _start(tmp_path, before)
    export.plan, export.version = after, 1
    _crash_after(export, 1)
    root.rename(tmp_path / "away")
    export.sync()
    saved = json.loads(export.ledger_path.read_text(encoding="utf-8"))
    assert saved["moving"]["rows"] and not root.exists()
    assert "找不到匯出資料夾" in export.status()["last_error"]
    (tmp_path / "away").rename(root)
    export.sync()
    assert json.loads(export.ledger_path.read_text(encoding="utf-8"))["moving"] == {}
    files = _all_files(root)
    assert files["B/s-a.txt"] == b"edited s-a" and files["A/s-b.txt"] == b"edited s-b"
    assert files["B/mine-A.txt"] == b"mine A" and files["A/mine-B.txt"] == b"mine B" and not _leftovers(root)


# --- Review 7: a waiting row leaves the record only when Sai moved it or the person dismissed it.


def _listed(status: dict) -> list[str]:
    return [item["path"] for item in status["interrupted"]]


def _dismiss_missing(export: ArchiveExport, count: int) -> dict:
    missing = [item["path"] for item in export.status()["interrupted"] if item["state"] == "missing"]
    assert len(missing) == count, export.status()["interrupted"]
    return export.update(dismiss_interrupted=missing)


def _unrecorded(export: ArchiveExport, folders: list[Path], person: list[bytes], final: dict[bytes, Path]) -> list[str]:
    """Person files that are in none of: their final place, a 搬移中斷 folder, a listed item (by its staging name)."""
    listed = {Path(item["path"]).name for item in export.status()["interrupted"]}
    lost = []
    for folder in folders:
        for path in (folder.rglob("*") if folder.exists() else []):
            if not path.is_file() or path.read_bytes() not in person:
                continue
            data = path.read_bytes()
            if final.get(data) == path or "搬移中斷" in path.parts or listed & {p.name for p in path.parents}:
                continue
            lost.append(str(path))
    return lost


def _away_case(tmp_path: Path) -> tuple[_PlanExport, Path, Path]:
    """Swap stopped after A is staged (before the ledger write); then the export root is renamed to `away`."""
    before, after = _PLANS["swap"]
    export, root, _edited = _start(tmp_path, before)
    export.plan, export.version = after, 1
    _crash_after(export, 1)
    away = tmp_path / "away"
    root.rename(away)
    return export, root, away


_PERSON = [b"edited s-a", b"mine A", b"edited s-b", b"mine B"]


def _kept(away: Path) -> dict[bytes, Path]:
    """B was never staged: its files sit unchanged in the folder the person moved."""
    return {b"edited s-b": away / "B" / "s-b.txt", b"mine B": away / "B" / "mine-B.txt"}


def _identity(monkeypatch, identity: str) -> None:
    """Model a drive without folder ids (FAT, some network drives) or one that reuses an id for a new folder."""
    if identity == "none":
        monkeypatch.setattr(archive_module, "_dir_id", lambda _path: None)
    elif identity == "reused":
        monkeypatch.setattr(archive_module, "_dir_id", lambda _path: [1, 1])


@pytest.mark.parametrize("identity", ["real", "none", "reused"])
@pytest.mark.parametrize("sequence", ["off-then-sync", "off-made-on", "new-path-made-back", "on-made-sync"])
def test_a_person_made_empty_folder_at_the_old_root_never_drops_the_record(tmp_path: Path, monkeypatch,
                                                                         sequence: str, identity: str):
    _identity(monkeypatch, identity)
    export, root, away = _away_case(tmp_path)
    other = tmp_path / "other"
    if sequence == "off-then-sync":
        root.mkdir()
        export.update(enabled=False)
        export.sync()
    elif sequence == "off-made-on":
        export.update(enabled=False)
        root.mkdir()
        export.update(enabled=True)
    elif sequence == "new-path-made-back":
        export.update(path=str(other))
        root.mkdir()
        export.update(path=str(root))
    else:
        root.mkdir()
        export.sync()
        status = export.status()
        assert "已停止同步" in status["last_error"]
        assert json.loads(export.ledger_path.read_text(encoding="utf-8"))["moving"]["rows"]
        # The stopped journal lists its rows, as the stop message says.
        assert {Path(item["path"]).name for item in status["interrupted"] if item["state"] == "stopped"}
        assert not _unrecorded(export, [away, root], _PERSON, _kept(away))
        export.update(path=str(other))
    status = export.status()
    names = {Path(item["path"]).name for item in status["interrupted"]}
    assert any(name.endswith("-0") for name in names), status["interrupted"]
    assert "上次搬移沒有完成" in status["last_error"]
    assert not _unrecorded(export, [away, root, other], _PERSON, _kept(away))
    status = export.update(path=str(away), enabled=True)  # the person points Sai at the moved folder
    files = _all_files(away)
    assert files["搬移中斷/A/s-a.txt"] == b"edited s-a" and files["搬移中斷/A/mine-A.txt"] == b"mine A"
    assert not _leftovers(away)
    _dismiss_missing(export, 1)
    assert json.loads(export.ledger_path.read_text(encoding="utf-8"))["orphans"] == {}
    assert not _unrecorded(export, [away, root, other], _PERSON, _kept(away))


def test_the_old_root_coming_back_with_other_contents_keeps_the_row_listed(tmp_path: Path):
    export, root, away = _away_case(tmp_path)
    export.update(enabled=False)
    root.mkdir()
    (root / "other.txt").write_bytes(b"person")
    export.sync()
    export.update(enabled=True)
    status = export.status()
    assert {item["state"] for item in status["interrupted"]} == {"missing"} and len(status["interrupted"]) == 2
    assert "找不到：" in status["last_error"]
    assert (root / "other.txt").read_bytes() == b"person"
    assert not _unrecorded(export, [away, root], _PERSON, _kept(away))


def test_a_new_path_inside_or_around_the_missing_old_root_does_not_recreate_it(tmp_path: Path):
    export, root, away = _away_case(tmp_path)
    status = export.update(path=str(root / "sub"))
    assert not root.exists() and "找不到匯出資料夾" in status["last_error"]
    status = export.update(path=str(root.parent))
    assert not root.exists()
    assert not _unrecorded(export, [away, root.parent], _PERSON, _kept(away))


def test_a_region_named_like_the_missing_old_root_does_not_recreate_it(tmp_path: Path):
    before, after = _PLANS["swap"]
    export = _PlanExport(tmp_path)
    drive = tmp_path / "drive"
    old = drive / "A"
    export.plan = before
    export.update(enabled=True, path=str(old))
    (old / "A" / "s-a.txt").write_bytes(b"edited s-a")
    export.plan, export.version = after, 1
    _crash_after(export, 1)
    away = tmp_path / "away"
    old.rename(away)
    status = export.update(path=str(drive))  # the plan writes drive/A/s-b.txt, the old root's own path
    assert not old.exists()
    assert "還在等待的資料夾" in status["last_error"]
    assert not _unrecorded(export, [away, drive], [b"edited s-a"], {})


def test_choosing_the_moved_folder_claims_its_staged_item(tmp_path: Path):
    export, root, away = _away_case(tmp_path)
    export.update(enabled=False)
    export.update(path=str(away), enabled=True)
    files = _all_files(away)
    assert files["搬移中斷/A/s-a.txt"] == b"edited s-a" and files["搬移中斷/A/mine-A.txt"] == b"mine A"
    assert not _leftovers(away) and not root.exists()
    assert not _unrecorded(export, [away], _PERSON, _kept(away))
    # Row B never staged; its old root is gone, so it waits until the person dismisses it.
    assert [item["state"] for item in export.status()["interrupted"]] == ["moved", "waiting"]


@pytest.mark.parametrize("identity", ["none", "reused"])
def test_an_unprovable_folder_identity_stops_the_batch_and_keeps_every_row(tmp_path: Path, monkeypatch,
                                                                         identity: str):
    """Review-8 repro: with no folder id or a reused one, a new empty folder is not read as a finished move."""
    _identity(monkeypatch, identity)
    export, root, away = _away_case(tmp_path)
    root.mkdir()
    export.sync()
    export.sync()
    saved = json.loads(export.ledger_path.read_text(encoding="utf-8"))
    assert len(saved["moving"]["rows"]) == 2
    status = export.status()
    assert "已停止同步" in status["last_error"]
    assert sorted(item["state"] for item in status["interrupted"]) == ["stopped", "stopped"]
    assert not _unrecorded(export, [away, root], _PERSON, _kept(away))
    export.update(enabled=False)
    assert len(json.loads(export.ledger_path.read_text(encoding="utf-8"))["orphans"]) == 2
    export.update(path=str(away), enabled=True)
    assert _all_files(away)["搬移中斷/A/s-a.txt"] == b"edited s-a"
    assert not _unrecorded(export, [away, root], _PERSON, _kept(away))


def test_a_staged_folder_carries_a_marker_only_while_its_batch_is_open(tmp_path: Path):
    before, after = _PLANS["two"]
    export, root, _edited = _start(tmp_path, before)
    export.plan, export.version = after, 1
    _crash_after(export, 2)
    first, second = sorted(root.glob(".sai-move-*"))
    assert (first / ".sai-batch").read_text(encoding="utf-8") == first.name
    assert not (second / ".sai-batch").exists()  # the crash came right after its rename; recovery stamps it
    export.sync()
    assert not [p for p in root.rglob(".sai-batch")] and not _leftovers(root)


def test_a_dismissed_row_s_staging_folder_is_adopted_from_the_chosen_folder(tmp_path: Path):
    export, root, away = _away_case(tmp_path)
    export.update(enabled=False)
    status = export.status()
    export.update(dismiss_interrupted=[item["path"] for item in status["interrupted"]])
    assert export.status()["interrupted"] == []
    status = export.update(path=str(away), enabled=True)
    files = _all_files(away)
    adopted = [rel for rel, data in files.items() if data == b"edited s-a"]
    assert len(adopted) == 1 and adopted[0].startswith("搬移中斷/sai-move-")
    assert [item["state"] for item in status["interrupted"]] == ["moved"] and not _leftovers(away)
    # With away as the export folder the swap runs there: B's files are now in their final place.
    assert not _unrecorded(export, [away], _PERSON, {b"edited s-b": away / "A" / "s-b.txt",
                                                     b"mine B": away / "A" / "mine-B.txt"})


@pytest.mark.parametrize("bad", ["", "relative/.sai-move-0123abcd-0", "C:/nowhere/.sai-move-0123abcd-0"])
def test_dismiss_takes_only_a_listed_absolute_path(tmp_path: Path, bad: str):
    export, _root, _away = _away_case(tmp_path)
    export.update(enabled=False)
    before = export.ledger_path.read_bytes()
    with pytest.raises(ValueError):
        export.update(dismiss_interrupted=[bad])
    assert export.ledger_path.read_bytes() == before
