"""One-way originals folder and zip: <region>/<source folder>/<file>, one plan for both.

Sai never renames or moves anything in the folder. It deletes or overwrites a file only while the
file's hash equals the ledger hash for that path; every other file is the person's.
"""

from __future__ import annotations

import io
import json
import os
import random
import shutil
import threading
import urllib.request
import zipfile
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

from sai.knowledge import archive_export as archive_module
from sai.knowledge.archive_export import (ArchiveExport, assign_names, fits, plan_paths, sanitize_filename,
                                          units)
from sai.knowledge.library import Library
from sai.knowledge.models import Source, SourceKind
from sai.runtime.domain_candidate import DomainCandidateStore, DomainObservation, SupportKind
from sai.runtime.domain_placement import DomainPlacementStore, PlacementObservation

WS = "workspace.local-default"
OTHER = "workspace.other"


@pytest.fixture(autouse=True)
def _guard_default_folder(tmp_path_factory, monkeypatch):
    """The default folder is the person's real Documents folder: every test here points it at a guard."""
    guard = tmp_path_factory.mktemp("guard") / "Sai 檔案庫"
    monkeypatch.setattr(archive_module, "default_archive_path", lambda: guard)
    yield
    assert not guard.exists()


@pytest.fixture(autouse=True)
def _never_moves(monkeypatch):
    """Inside an export folder (named `out` here) the only replace or rename is Sai's own temporary
    file onto its target. Nothing else is renamed or moved."""
    real_replace, real_rename = os.replace, os.rename

    def checked(real):
        def move(src, dst):
            if "out" in Path(dst).parts or "out" in Path(src).parts:
                assert archive_module._TEMP_NAME.match(Path(src).name), (src, dst)
                assert Path(src).parent == Path(dst).parent, (src, dst)
            return real(src, dst)
        return move

    monkeypatch.setattr(os, "replace", checked(real_replace))
    monkeypatch.setattr(os, "rename", checked(real_rename))
    monkeypatch.setattr(shutil, "move", lambda *a: pytest.fail("shutil.move"))
    monkeypatch.setattr(Path, "rename", lambda *a: pytest.fail("Path.rename"))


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
        if path.is_file():
            found[path.relative_to(root).as_posix()] = path.read_bytes()
    return found


def _all_files(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def _in(source_id: str, title: str, folder: str = "") -> Source:
    meta = {"collection_path": f"{folder}/{source_id}.txt"} if folder else {}
    return _source(source_id, title, metadata=meta)


def _snapshot(root: Path, export: ArchiveExport) -> tuple[dict[str, bytes], str]:
    return _all_files(root), export.ledger_path.read_text(encoding="utf-8")


# --- Settings, names and the zip ---


def test_export_is_off_until_turned_on_and_defaults_under_documents(tmp_path: Path):
    library, export, blobs = _open(tmp_path)
    blobs["s-a"] = ("note.pdf", b"%PDF-1.4 note")
    _put(library, _source("s-a", "筆記"), "Sai")
    status = export.status()
    assert status["enabled"] is False and status["path_is_default"] is True
    assert Path(status["default_path"]) == archive_module.default_archive_path()
    assert status["kept"] == [] and status["modified"] == [] and status["blocked"] == []
    assert not (tmp_path / "out").exists()


def test_the_real_default_is_documents_plus_the_archive_name(monkeypatch):
    monkeypatch.undo()
    assert archive_module.default_archive_path() == Path.home() / "Documents" / "Sai 檔案庫"


def test_a_region_move_writes_a_new_copy_and_removes_the_unchanged_old_one(tmp_path: Path):
    library, export, blobs = _open(tmp_path)
    blobs["s-a"] = ("note.pdf", b"same-bytes")
    _put(library, _source("s-a", "舊名"), "Sai")
    root = tmp_path / "out"
    export.update(enabled=True, path=str(root))
    library.rename("s-a", "新名字")
    assert _files(root) == {"Sai/note.pdf": b"same-bytes"}
    library.move_to_region("s-a", _region(library, "Other"))
    assert _files(root) == {"Other/note.pdf": b"same-bytes"}
    assert not (root / "Sai").exists()
    assert export.status()["kept"] == []


def test_a_source_with_no_bytes_is_a_markdown_header(tmp_path: Path):
    library, export, _blobs = _open(tmp_path)
    _put(library, _source("s-url", "一篇網頁", uri="https://example.com/a", retrieved_at="2026-01-02T03:04:05+00:00"), "Sai")
    root = tmp_path / "out"
    export.update(enabled=True, path=str(root))
    text = (root / "Sai" / "一篇網頁.md").read_text(encoding="utf-8")
    assert text == "來源：https://example.com/a\n匯入時間：2026-01-02T03:04:05+00:00\n"
    library.rename("s-url", "改名")
    assert _files(root) == {"Sai/改名.md": text.encode("utf-8")}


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
    (root / "Sai" / "stray.txt").write_text("leave", encoding="utf-8")
    export.sync()
    assert export.status()["modified"] == ["Sai/a.txt"]
    library.withdraw("s-a", reason="off")
    library.withdraw("s-b", reason="off")
    assert _files(root) == {"Sai/a.txt": b"user", "Sai/stray.txt": b"leave"}
    status = export.status()
    assert status["kept"] == ["Sai/a.txt"] and status["modified"] == []
    edited.unlink()
    export.sync()
    assert export.status()["kept"] == []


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
    first = _snapshot(root, export)
    export.sync()
    assert _snapshot(root, export) == first
    assert first[0] == {"Sai/note.txt": b"aye", "Sai/note (2).txt": b"bee"}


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
    assert folder.is_dir() and folder.name != "CON"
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
        assert archive.namelist() == ["Sai/a.txt"]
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
        assert body["kept"] == []
        status, turned = _post(f"{base}/v1/library/archive", {"enabled": True, "path": str(tmp_path / "out")})
        assert status == 200 and turned["enabled"] is True and turned["last_error"] == ""
        status, refused = _post(f"{base}/v1/library/archive", {"path": "not-absolute"})
        assert status == 400 and refused["error"] == "path"
        request = urllib.request.Request(f"{base}/v1/library/archive.zip", headers={"Origin": "http://localhost:5173"})
        with urllib.request.urlopen(request, timeout=30) as response:
            payload = response.read()
            assert response.status == 200
        assert payload[:2] == b"PK"
        assert json.loads((core.library.file.parent / "archive.json").read_text(encoding="utf-8"))["v"] == 1
    finally:
        httpd.shutdown()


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
    names = {"dom_1": "CON.txt", "dom_2": "COM¹", "dom_3": "conin$", "dom_4": "CONOUT$.log", "dom_5": "Console"}
    paths = plan_paths([
        ("s1", "dom_1", "aux.txt/lpt².d", "nul.tar.gz"),
        ("s2", "dom_2", "", "con.tar.gz"),
        ("s3", "dom_3", "", "CONIN$"),
        ("s4", "dom_4", "", "prn .txt"),
        ("s5", "dom_5", "", "con_ok.txt"),
    ], names)
    assert paths == {
        "s1": "_CON.txt/_aux.txt/_lpt².d/nul.tar.gz",
        "s2": "_COM¹/con.tar.gz",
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


# --- Layout changes: write the new copy, record it, delete the old copy only if it is still Sai's ---


def test_a_region_rename_keeps_edited_and_added_files_where_they_are_and_lists_them(tmp_path: Path):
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
    library.domains.set_display_name(library.region_index().primary["s-a"], name="Sai 新名")
    export.sync()
    assert _files(root) == {"Sai 新名/inbox/s-a.txt": b"s-a", "Sai 新名/inbox/s-b.txt": b"s-b",
                            "Sai/inbox/s-b.txt": b"user edit", "Sai/mine.txt": b"user file",
                            "Other/s-c.txt": b"s-c"}
    status = export.status()
    assert status["kept"] == ["Sai/inbox/s-b.txt"] and status["modified"] == []
    before = _snapshot(root, export)
    export.sync()
    assert _snapshot(root, export) == before


def test_an_edit_at_the_current_path_is_never_overwritten_when_the_original_changes(tmp_path: Path):
    library, export, blobs = _open(tmp_path)
    blobs["s-a"] = ("a.txt", b"v1")
    blobs["s-b"] = ("b.txt", b"v1")
    _put(library, _in("s-a", "甲"), "Sai")
    _put(library, _in("s-b", "乙"), "Sai")
    root = tmp_path / "out"
    export.update(enabled=True, path=str(root))
    (root / "Sai" / "a.txt").write_bytes(b"mine")
    blobs["s-a"] = ("a.txt", b"v2")
    blobs["s-b"] = ("b.txt", b"v2")
    export.sync()
    assert _files(root) == {"Sai/a.txt": b"mine", "Sai/b.txt": b"v2"}
    assert export.status()["modified"] == ["Sai/a.txt"]


def test_a_new_source_does_not_overwrite_a_file_sai_never_wrote(tmp_path: Path):
    library, export, blobs = _open(tmp_path)
    root = tmp_path / "out"
    (root / "Sai").mkdir(parents=True)
    (root / "Sai" / "a.txt").write_bytes(b"person")
    export.update(enabled=True, path=str(root))
    blobs["s-a"] = ("a.txt", b"sai")
    _put(library, _in("s-a", "甲"), "Sai")
    assert _files(root) == {"Sai/a.txt": b"person"}
    assert export.status()["blocked"] == ["Sai/a.txt"]


def test_files_that_swap_paths_converge_in_one_sync(tmp_path: Path):
    library, export, blobs = _open(tmp_path)
    blobs["s-a"] = ("x.txt", b"a")
    blobs["s-b"] = ("x.txt", b"b")
    _put(library, _in("s-a", "甲"), "A")
    _put(library, _in("s-b", "乙"), "B")
    root = tmp_path / "out"
    export.update(enabled=True, path=str(root))
    library.move_to_region("s-a", _region(library, "B"))
    library.move_to_region("s-b", _region(library, "A"))
    assert _files(root) == {"A/x.txt": b"b", "B/x.txt": b"a"}
    before = _snapshot(root, export)
    export.sync()
    assert _snapshot(root, export) == before


def test_the_numbered_layout_of_an_older_ledger_converts_without_duplicates(tmp_path: Path):
    library, export, blobs = _open(tmp_path)
    blobs["s-a"] = ("a.txt", b"aaa")
    blobs["s-b"] = ("b.txt", b"bbb")
    root = tmp_path / "out"
    (root / "01_Sai").mkdir(parents=True)
    (root / "01_Sai" / "a.txt").write_bytes(b"aaa")
    (root / "01_Sai" / "b.txt").write_bytes(b"person changed b")
    sha = archive_module._sha
    # The ledger as the released version wrote it: no cleanup, no kept, no needs_path.
    export.ledger_path.parent.mkdir(parents=True, exist_ok=True)
    export.ledger_path.write_text(json.dumps({
        "v": 1, "enabled": True, "path": str(root), "last_error": "", "held": [],
        "entries": {"s-a": {"rel": "01_Sai/a.txt", "sha256": sha(b"aaa")},
                    "s-b": {"rel": "01_Sai/b.txt", "sha256": sha(b"bbb")}}}), encoding="utf-8")
    _put(library, _in("s-a", "甲"), "Sai")
    _put(library, _in("s-b", "乙"), "Sai")
    assert _files(root) == {"Sai/a.txt": b"aaa", "Sai/b.txt": b"bbb", "01_Sai/b.txt": b"person changed b"}
    assert export.status()["kept"] == ["01_Sai/b.txt"]


def test_an_old_folder_is_removed_only_when_empty(tmp_path: Path):
    library, export, blobs = _open(tmp_path)
    blobs["s-a"] = ("a.txt", b"aaa")
    _put(library, _in("s-a", "甲", "deep/er"), "Sai")
    root = tmp_path / "out"
    export.update(enabled=True, path=str(root))
    (root / "Sai" / "deep" / "mine").mkdir()
    (root / "elsewhere").mkdir()
    library.move_to_region("s-a", _region(library, "Other"))
    assert not (root / "Sai" / "deep" / "er").exists()
    assert (root / "Sai" / "deep" / "mine").is_dir() and (root / "elsewhere").is_dir()


# --- Crash safety: each write, delete and ledger write is a stop point ---


class _Crash(BaseException):
    pass


class _PlanExport(ArchiveExport):
    """The export with a fixed plan, so a case is a pair of layouts and no library work."""

    def __init__(self, base: Path) -> None:
        super().__init__(SimpleNamespace(file=base / "lib" / "shelves.jsonl"), lambda _source: None)
        self.plan: dict[str, str] = {}
        self.data: dict[str, bytes] = {}

    def _planned(self, root_units: int = 0) -> list[tuple[str, str, archive_module._Original]]:
        return [(sid, rel, archive_module._Original.of(self.data.get(sid, f"sai {sid}".encode())))
                for sid, rel in sorted(self.plan.items())]


def _start(base: Path, plan: dict[str, str]) -> tuple[_PlanExport, Path]:
    export = _PlanExport(base)
    export.plan = dict(plan)
    root = base / "out"
    export.update(enabled=True, path=str(root))
    return export, root


def _sync_crashing(monkeypatch, export: ArchiveExport, stop: int) -> int:
    """Sync, raising after the `stop`-th completed change to the disk (a link, a replace or a delete,
    so every file write, delete and ledger write). Returns the steps done."""
    steps = [0]

    def counted(real):
        def call(*a, **k):
            result = real(*a, **k)
            steps[0] += 1
            if steps[0] == stop:
                raise _Crash()
            return result
        return call

    with monkeypatch.context() as patch:
        patch.setattr(os, "link", counted(os.link))
        patch.setattr(os, "replace", counted(os.replace))
        patch.setattr(Path, "unlink", counted(Path.unlink))
        try:
            export.sync()
        except _Crash:
            pass
    return steps[0]


# Each case: the layout before, the layout after, and what the person did in between.
_CRASH_CASES = {
    "region": ({"a": "R/F/a.txt", "b": "R/F/b.txt", "c": "R/c.txt"},
               {"a": "S/F/a.txt", "b": "S/F/b.txt", "c": "S/c.txt"}),
    "folder": ({"a": "R/F/a.txt", "b": "R/F/b.txt"}, {"a": "R/G/a.txt", "b": "R/G/b.txt"}),
    "swap": ({"a": "A/x.txt", "b": "B/x.txt"}, {"a": "B/x.txt", "b": "A/x.txt"}),
    # The person's edit is on a file that stays, so both swapped copies are Sai's.
    "swap-unedited": ({"0": "0/k.txt", "a": "A/x.txt", "b": "B/x.txt"},
                      {"0": "0/k.txt", "a": "B/x.txt", "b": "A/x.txt"}),
    "chain": ({"a": "A/x.txt", "b": "B/x.txt", "c": "C/x.txt"}, {"a": "B/x.txt", "b": "C/x.txt", "c": "D/x.txt"}),
    "withdraw": ({"a": "A/x.txt", "b": "A/y.txt"}, {}),
}


def _person(root: Path, before: dict[str, str]) -> dict[str, bytes]:
    """The person edits the first exported file and adds a file in every folder."""
    mine: dict[str, bytes] = {}
    first = sorted(before.values())[0]
    mine[first] = b"person edit"
    for rel in before.values():
        folder = rel.rsplit("/", 1)[0]
        mine[f"{folder}/person.txt"] = b"person added"
    for rel, data in mine.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(data)
    return mine


def _check(root: Path, export: _PlanExport, mine: dict[str, bytes]) -> None:
    files = _all_files(root)
    for rel, data in mine.items():
        assert files.get(rel) == data, rel
    status = export.status()
    for sid, rel in export.plan.items():
        expected = export.data.get(sid, f"sai {sid}".encode())
        assert files.get(rel) == expected or rel in status["blocked"] + status["modified"], sid
    ledger = json.loads(export.ledger_path.read_text(encoding="utf-8"))
    sai = {row["rel"] for row in ledger["entries"].values()}
    assert set(files) <= set(mine) | sai, "a copy nobody records"
    assert ledger["cleanup"] == []
    before = _snapshot(root, export)
    export.sync()
    assert _snapshot(root, export) == before


def _crash_case(base: Path, monkeypatch, case: str, stop: int) -> int:
    before, after = _CRASH_CASES[case]
    export, root = _start(base, before)
    mine = _person(root, before)
    export.plan = dict(after)
    steps = _sync_crashing(monkeypatch, export, stop)
    export.sync()
    _check(root, export, mine)
    return steps


@pytest.mark.slow
def test_the_crash_matrix_is_small_and_every_stop_converges(tmp_path: Path, monkeypatch):
    sizes = {}
    for case in _CRASH_CASES:
        total = _crash_case(tmp_path / case / "clean", monkeypatch, case, stop=0)
        for stop in range(1, total + 1):
            _crash_case(tmp_path / case / str(stop), monkeypatch, case, stop)
        sizes[case] = total
    # The whole matrix: one stop point per link, replace and delete of each case.
    assert sum(sizes.values()) <= 80, sizes


def test_a_crash_while_writing_leaves_a_temp_file_that_the_next_sync_removes(tmp_path: Path, monkeypatch):
    export, root = _start(tmp_path, {"a": "A/a.txt"})
    export.plan = {"a": "B/a.txt"}
    with monkeypatch.context() as patch:
        patch.setattr(archive_module.os, "fsync", lambda fd: (_ for _ in ()).throw(_Crash()))
        with pytest.raises(_Crash):
            export.sync()
    assert [p.name for p in (root / "B").iterdir() if archive_module._TEMP_NAME.match(p.name)]
    export.sync()
    assert _all_files(root) == {"B/a.txt": b"sai a"}


# --- Property: random layout changes with person edits and additions in every folder ---


def _random_plan(rng: random.Random, plan: dict[str, str], next_id: list[int]) -> dict[str, str]:
    plan = dict(plan)
    kind = rng.choice(["region", "folder", "chain", "swap", "withdraw", "add"])
    sids = sorted(plan)
    if kind == "region" and plan:
        old = rng.choice(sorted({rel.split("/")[0] for rel in plan.values()}))
        new = rng.choice(["R0", "R1", "R2", "R3", "R4"])
        moved = {sid: new + rel[len(old):] for sid, rel in plan.items() if rel.split("/")[0] == old}
        others = {sid: rel for sid, rel in plan.items() if sid not in moved}
        if new == old or {rel.lower() for rel in moved.values()} & {rel.lower() for rel in others.values()}:
            return plan
        plan = {**others, **moved}
    elif kind == "folder" and plan:
        sid = rng.choice(sids)
        parts = plan[sid].split("/")
        folder = "/".join(parts[:-1])
        new = rng.choice(["F0", "F1", "F1/G"])
        for other, rel in list(plan.items()):
            if rel.rsplit("/", 1)[0] == folder:
                plan[other] = f"{parts[0]}/{new}/{rel.rsplit('/', 1)[1]}"
    elif kind == "chain" and len(plan) >= 2:
        chain = rng.sample(sids, min(len(sids), rng.randint(2, 3)))
        paths = [plan[sid] for sid in chain]
        for sid, rel in zip(chain, paths[1:]):
            plan[sid] = rel
        plan[chain[-1]] = f"R{rng.randint(0, 4)}/F{rng.randint(0, 1)}/n{next_id[0]}.txt"
        next_id[0] += 1
    elif kind == "swap" and len(plan) >= 2:
        a, b = rng.sample(sids, 2)
        plan[a], plan[b] = plan[b], plan[a]
    elif kind == "withdraw" and plan:
        plan.pop(rng.choice(sids))
    else:
        plan[f"s{next_id[0]}"] = f"R{rng.randint(0, 4)}/F{rng.randint(0, 1)}/n{next_id[0]}.txt"
        next_id[0] += 1
    if len({rel.lower() for rel in plan.values()}) != len(plan):
        return {}  # never reached with these moves; a plan always has distinct paths
    return plan


def _person_acts(rng: random.Random, root: Path, export: _PlanExport, mine: dict[str, bytes], round_: int) -> None:
    ledger = json.loads(export.ledger_path.read_text(encoding="utf-8"))["entries"]
    for row in ledger.values():
        if rng.random() < 0.3:
            mine[row["rel"]] = f"edit {round_} {row['rel']}".encode()
    for folder in sorted({p.parent for p in root.rglob("*") if p.is_file()}):
        rel = (folder / f"person{round_}.txt").relative_to(root).as_posix()
        mine[rel] = b"added"
    # Sometimes the person takes a name a source may want later.
    guess = f"R{rng.randint(0, 4)}/F{rng.randint(0, 1)}/n{rng.randint(0, 12)}.txt"
    if not (root / guess).exists():
        mine[guess] = b"taken"
    # The same name in other case: on Windows it blocks the target, elsewhere it is a separate file.
    variant = f"R{rng.randint(0, 4)}/F{rng.randint(0, 1)}/N{rng.randint(0, 12)}.TXT"
    if not (root / variant).exists() and variant.lower() not in {key.lower() for key in mine}:
        mine[variant] = b"case variant"
    if ledger:
        # A copy with exactly Sai's bytes, and names that look like Sai's temporary files.
        rel = rng.choice(sorted(row["rel"] for row in ledger.values()))
        folder = rel.rsplit("/", 1)[0]
        if (root / rel).is_file():
            mine[f"{folder}/copy{round_}.txt"] = (root / rel).read_bytes()
        mine[f"{rel}.sai-tmp"] = b"look-alike"
        mine[f"{folder}/~sai-0123abcd.tmp"] = b"look-alike"
    for rel, data in mine.items():
        path = root / rel
        if not path.exists() or path.read_bytes() != data:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)


@pytest.mark.slow
@pytest.mark.parametrize("seed", range(40))
def test_random_layout_changes_never_touch_a_person_file(tmp_path: Path, seed: int):
    rng = random.Random(seed)
    plan = {f"s{i}": f"R{i % 3}/F{i % 2}/n{i}.txt" for i in range(6)}
    export, root = _start(tmp_path, plan)
    mine: dict[str, bytes] = {}
    next_id = [6]
    for round_ in range(6):
        _person_acts(rng, root, export, mine, round_)
        new = _random_plan(rng, export.plan, next_id)
        export.plan = new or export.plan
        if rng.random() < 0.3 and export.plan:
            export.data[rng.choice(sorted(export.plan))] = f"changed {round_}".encode()
        export.sync()
        _check(root, export, mine)


# --- Restore: an older copy of the folder comes back ---


def test_putting_back_an_older_copy_of_the_folder_loses_no_person_file(tmp_path: Path):
    export, root = _start(tmp_path, {"a": "R/a.txt", "b": "R/b.txt", "c": "R/F/c.txt"})
    (root / "R" / "a.txt").write_bytes(b"person edit")
    (root / "R" / "mine.txt").write_bytes(b"person added")
    backup = tmp_path / "backup"
    shutil.copytree(root, backup)
    export.plan = {"a": "S/a.txt", "b": "S/b.txt", "c": "S/F/c.txt"}
    export.sync()
    assert _all_files(root) == {"S/a.txt": b"sai a", "S/b.txt": b"sai b", "S/F/c.txt": b"sai c",
                                "R/a.txt": b"person edit", "R/mine.txt": b"person added"}
    (root / "S" / "b.txt").write_bytes(b"person edit at the new path")
    shutil.copytree(backup / "R", root / "R", dirs_exist_ok=True)
    export.sync()
    files = _all_files(root)
    assert files == {"S/a.txt": b"sai a", "S/b.txt": b"person edit at the new path", "S/F/c.txt": b"sai c",
                     "R/a.txt": b"person edit", "R/mine.txt": b"person added",
                     "R/b.txt": b"sai b", "R/F/c.txt": b"sai c"}  # the restored copies are the person's now
    # The whole folder replaced by the older copy: missing files are written again, the rest is the person's.
    shutil.rmtree(root)
    shutil.copytree(backup, root)
    export.sync()
    assert _all_files(root) == {"S/a.txt": b"sai a", "S/b.txt": b"sai b", "S/F/c.txt": b"sai c",
                                "R/a.txt": b"person edit", "R/mine.txt": b"person added",
                                "R/b.txt": b"sai b", "R/F/c.txt": b"sai c"}
    before = _snapshot(root, export)
    export.sync()
    assert _snapshot(root, export) == before


# --- The ledger ---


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


def test_an_empty_ledger_never_deletes_or_overwrites(tmp_path: Path):
    export, root = _start(tmp_path, {"a": "A/a.txt", "b": "A/b.txt"})
    (root / "A" / "b.txt").write_bytes(b"person")
    export.ledger_path.write_text("not json", encoding="utf-8")
    export.plan = {"a": "B/a.txt", "b": "A/b.txt"}
    export.data["b"] = b"new bytes"
    export.update(enabled=True, path=str(root))
    assert _all_files(root) == {"A/a.txt": b"sai a", "A/b.txt": b"person", "B/a.txt": b"sai a"}
    assert export.status()["blocked"] == ["A/b.txt"]


def test_a_torn_ledger_keeps_the_chosen_folder(tmp_path: Path):
    export, root = _start(tmp_path, {"a": "A/a.txt"})
    text = export.ledger_path.read_text(encoding="utf-8")
    export.ledger_path.write_text(text[: text.index('"path"') + 8 + len(json.dumps(str(root)))] + ", ", encoding="utf-8")
    status = export.status()
    assert status["enabled"] is False and status["path"] == str(root) and status["needs_path"] is False


def test_a_torn_ledger_without_a_readable_folder_asks_for_one(tmp_path: Path):
    _library, export, _blobs = _open(tmp_path)
    export.ledger_path.parent.mkdir(parents=True, exist_ok=True)
    export.ledger_path.write_text('{"v": 1, "enabled": tr', encoding="utf-8")
    assert export.status()["needs_path"] is True
    status = export.update(enabled=True)
    assert status["enabled"] is False and "重新選擇" in status["last_error"]
    assert export.update(enabled=True, path="")["enabled"] is False
    assert export.update(enabled=True, path=str(tmp_path / "chosen"))["enabled"] is True


def test_sai_temp_files_are_cleaned_and_the_person_s_look_alikes_are_not(tmp_path: Path):
    export, root = _start(tmp_path, {"a": "A/a.txt"})
    leftover = export.ledger_path.with_name("archive.99999.tmp")
    leftover.write_text("{", encoding="utf-8")
    (root / "A" / ".~sai-0123abcd.tmp").write_bytes(b"half")
    look_alikes = {"A/a.txt.sai-tmp": b"person", "A/notes.sai-tmp": b"person", "A/~sai-0123abcd.tmp": b"person",
                   "A/.~sai-0123abcd.tmp.txt": b"person", "A/.~sai-0123ABCDE.tmp": b"person"}
    for rel, data in look_alikes.items():
        (root / rel).write_bytes(data)
    (root / "A" / "empty-mine").mkdir()
    (root / "mine-empty").mkdir()
    export.plan = {"a": "A2/a.txt"}
    export.sync()
    assert not leftover.exists()
    assert _all_files(root) == {"A2/a.txt": b"sai a", **look_alikes}
    assert (root / "A" / "empty-mine").is_dir() and (root / "mine-empty").is_dir()


def test_no_planned_name_is_a_temporary_name():
    for name in (".~sai-0123abcd.tmp", "..~sai-0123abcd.tmp", " .~sai-0123abcd.tmp"):
        assert not archive_module._TEMP_NAME.match(sanitize_filename(name))
    name = ".~sai-0123abcd.tmp"
    rel = plan_paths([("s1", "dom_a", name, sanitize_filename(name))], {"dom_a": name})["s1"]
    assert not any(archive_module._TEMP_NAME.match(part) for part in rel.split("/"))


def test_a_source_named_like_another_s_temp_keeps_the_person_s_edit(tmp_path: Path):
    export, root = _start(tmp_path, {"a": "F/x.txt", "b": "F/x.txt.sai-tmp"})
    (root / "F" / "x.txt.sai-tmp").write_bytes(b"person edit")
    export.sync()
    export.sync()
    assert _all_files(root) == {"F/x.txt": b"sai a", "F/x.txt.sai-tmp": b"person edit"}
    assert export.status()["modified"] == ["F/x.txt.sai-tmp"]


def test_a_person_s_file_named_like_a_temp_survives_the_first_export(tmp_path: Path):
    root = tmp_path / "out"
    (root / "F").mkdir(parents=True)
    (root / "F" / "x.txt.sai-tmp").write_bytes(b"person")
    _start(tmp_path, {"a": "F/x.txt"})
    assert _all_files(root) == {"F/x.txt": b"sai a", "F/x.txt.sai-tmp": b"person"}


def test_an_edit_made_while_sai_writes_the_new_bytes_is_kept(tmp_path: Path, monkeypatch):
    export, root = _start(tmp_path, {"a": "A/a.txt"})
    export.data["a"] = b"v2"
    real = archive_module._temp_copy

    def person_edits_meanwhile(folder, data):
        tmp = real(folder, data)
        (root / "A" / "a.txt").write_bytes(b"person")
        return tmp

    monkeypatch.setattr(archive_module, "_temp_copy", person_edits_meanwhile)
    export.sync()
    assert _all_files(root) == {"A/a.txt": b"person"}
    assert export.status()["modified"] == ["A/a.txt"]


@pytest.mark.parametrize("links", [True, False])
def test_a_file_the_person_creates_while_sai_writes_is_never_replaced(tmp_path: Path, monkeypatch, links: bool):
    if not links and os.name != "nt":
        pytest.skip("only Windows rename refuses an existing target; the POSIX fallback checks first")
    export, root = _start(tmp_path, {"a": "A/a.txt"})
    export.plan = {"a": "A/a.txt", "b": "A/b.txt"}
    real = archive_module._temp_copy

    def person_creates_meanwhile(folder, data):
        tmp = real(folder, data)
        (root / "A" / "b.txt").write_bytes(b"person")
        return tmp

    monkeypatch.setattr(archive_module, "_temp_copy", person_creates_meanwhile)
    if not links:  # a folder without hard links falls back to a rename that refuses an existing target
        monkeypatch.setattr(os, "link", lambda *a: (_ for _ in ()).throw(OSError("no hard links")))
    export.sync()
    assert _all_files(root) == {"A/a.txt": b"sai a", "A/b.txt": b"person"}
    assert export.status()["blocked"] == ["A/b.txt"]


def test_a_folder_without_hard_links_still_gets_its_files(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(os, "link", lambda *a: (_ for _ in ()).throw(OSError("no hard links")))
    _export, root = _start(tmp_path, {"a": "A/a.txt"})
    assert _all_files(root) == {"A/a.txt": b"sai a"}


def test_ledger_and_file_writes_are_forced_to_disk_before_replace(tmp_path: Path, monkeypatch):
    synced: list[int] = []
    real = os.fsync
    monkeypatch.setattr(os, "fsync", lambda fd: (synced.append(fd), real(fd)))
    calls: list[str] = []

    def record(real_call):
        def call(src, dst):
            calls.append(f"{len(synced)}:{Path(dst).name}")
            return real_call(src, dst)
        return call

    monkeypatch.setattr(os, "replace", record(os.replace))
    monkeypatch.setattr(os, "link", record(os.link))
    _start(tmp_path, {"a": "A/a.txt"})
    assert any(call.endswith(":a.txt") for call in calls) and any(call.endswith(":archive.json") for call in calls)
    assert all(int(call.split(":")[0]) >= index + 1 for index, call in enumerate(calls))


def test_a_sync_that_changes_nothing_writes_nothing(tmp_path: Path, monkeypatch):
    export, root = _start(tmp_path, {"a": "A/a.txt", "b": "B/b.txt"})
    writes: list[str] = []
    monkeypatch.setattr(archive_module, "_replace_durably", lambda tmp, data, dest: writes.append(str(dest)))
    monkeypatch.setattr(archive_module, "_temp_copy", lambda folder, data: writes.append(str(folder)))
    export.sync()
    assert writes == []


# --- Region and placement writes outside the library ---


def _core_with_source(tmp_path: Path):
    """A real SaiCore, so the test covers the wiring: one source in region 舊名, export on, no wait."""
    from sai.runtime.core import SaiCore

    core = SaiCore(prefer_mock=True, development_mode=True, workspace_id=WS, persist_knowledge=True)
    export = core.library.archive_export
    export.debounce = 0
    export.read_upload = lambda source: ("a.txt", b"aaa") if source.id == "s-a" else None
    region = _region(core.library, "舊名")
    _put(core.library, _source("s-a", "甲"), "舊名")
    return core, export, region


def _settle(export: ArchiveExport) -> None:
    worker = export._worker
    if worker is not None:
        worker.join(10)
    assert export._worker is None


def test_a_region_rename_alone_updates_the_folder(tmp_path: Path):
    core, export, region = _core_with_source(tmp_path)
    root = tmp_path / "out"
    export.update(enabled=True, path=str(root))
    assert _files(root) == {"舊名/a.txt": b"aaa"}
    core.domain_candidates.rename(region, new_label="新名")
    _settle(export)
    assert _files(root) == {"新名/a.txt": b"aaa"}  # the old copy was unchanged, so it is gone
    core.domain_candidates.set_display_name(region, name="顯示名")
    _settle(export)
    assert _files(root) == {"顯示名/a.txt": b"aaa"}


def test_attach_detach_and_reject_outside_the_library_update_the_folder(tmp_path: Path):
    core, export, region = _core_with_source(tmp_path)
    root = tmp_path / "out"
    export.update(enabled=True, path=str(root))
    other = _region(core.library, "別區")
    placement = core.domain_placements.attach(workspace_id=WS, knowledge_ref="s-a", domain_ref=other)
    _settle(export)
    assert _files(root) == {"別區/a.txt": b"aaa"}
    core.domain_placements.detach(placement.id)
    _settle(export)
    assert _files(root) == {"舊名/a.txt": b"aaa"}
    core.domain_candidates.reject(region)
    _settle(export)
    assert _files(root) == {f"{archive_module.UNPLACED}/a.txt": b"aaa"}


def _hold_the_debounce(monkeypatch) -> threading.Event:
    """The debounce wait lasts until the returned event is set, so a slow machine cannot outrun it."""
    gate = threading.Event()
    monkeypatch.setattr(archive_module, "time", SimpleNamespace(sleep=lambda _seconds: gate.wait(10)))
    return gate


def test_a_burst_of_writes_runs_one_sync(tmp_path: Path, monkeypatch):
    core, export, region = _core_with_source(tmp_path)
    export.update(enabled=True, path=str(tmp_path / "out"))
    gate = _hold_the_debounce(monkeypatch)
    runs = []
    real = export._sync_locked
    monkeypatch.setattr(export, "_sync_locked", lambda: (runs.append(1), real()))
    for n in range(20):
        core.domain_candidates.set_display_name(region, name=f"名{n}")
    gate.set()
    _settle(export)
    assert len(runs) == 1
    assert _files(tmp_path / "out") == {"名19/a.txt": b"aaa"}


def test_a_library_write_answers_a_waiting_request(tmp_path: Path, monkeypatch):
    core, export, region = _core_with_source(tmp_path)
    export.update(enabled=True, path=str(tmp_path / "out"))
    gate = _hold_the_debounce(monkeypatch)
    runs = []
    real = export._sync_locked
    monkeypatch.setattr(export, "_sync_locked", lambda: (runs.append(1), real()))
    core.library.move_to_region("s-a", _region(core.library, "別區"))  # syncs now; its placement writes ask too
    assert export._worker is not None  # a request is waiting
    gate.set()
    _settle(export)
    assert len(runs) == 1


def test_a_failed_sync_never_fails_the_region_write(tmp_path: Path, monkeypatch):
    core, export, region = _core_with_source(tmp_path)
    export.update(enabled=True, path=str(tmp_path / "out"))

    def broken():
        raise RuntimeError("disk")

    monkeypatch.setattr(export, "_sync_locked", broken)
    assert core.domain_candidates.rename(region, new_label="新名").label == "新名"
    _settle(export)
    assert export.status()["last_error"]


def test_a_listener_error_never_fails_the_store_write():
    domains, placements = DomainCandidateStore(persist=False), DomainPlacementStore(persist=False)
    domains.on_change = placements.on_change = lambda: 1 / 0
    region = domains.form_or_reinforce(workspace_id=WS, label="甲", observation=DomainObservation(
        support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="x", explicit_user_named=True))
    assert placements.attach(workspace_id=WS, knowledge_ref="s-a", domain_ref=region.id).lifecycle


def test_without_an_export_folder_region_writes_start_no_sync(tmp_path: Path):
    core, export, region = _core_with_source(tmp_path)
    core.domain_candidates.rename(region, new_label="新名")
    assert export._worker is None and not export.ledger_path.exists()


def _placed_concept(core, refs: list[str]):
    """A concept in region 定價 that cites `refs`: the cited sources take that region."""
    from sai.cognition.candidates import CandidateKind, KnowledgeCandidate
    from sai.cognition.universe import UniverseRef

    concept = core.growth.candidates.append(KnowledgeCandidate(
        kind=CandidateKind.CONCEPT, owner=UniverseRef.for_workspace(WS), title="概念", source_refs=refs))
    core.domain_placements.attach(workspace_id=WS, knowledge_ref=concept.id, domain_ref=_region(core.library, "定價"))
    return concept


def _core_with_unplaced_source(tmp_path: Path):
    from sai.runtime.core import SaiCore

    core = SaiCore(prefer_mock=True, development_mode=True, workspace_id=WS, persist_knowledge=True)
    export = core.library.archive_export
    export.debounce = 0
    export.read_upload = lambda source: (f"{source.id}.txt", source.id.encode())
    core.library.add(_source("s-a", "甲"))
    core.library.add(_source("s-b", "乙"))
    root = tmp_path / "out"
    export.update(enabled=True, path=str(root))
    return core, export, root


def test_rejecting_a_placed_concept_moves_the_sources_it_cited(tmp_path: Path):
    from sai.cognition.candidates import reject_candidate

    core, export, root = _core_with_unplaced_source(tmp_path)
    concept = _placed_concept(core, ["s-a"])
    _settle(export)
    assert _files(root) == {"定價/s-a.txt": b"s-a", f"{archive_module.UNPLACED}/s-b.txt": b"s-b"}
    reject_candidate(core.growth.candidates, concept.id, rejected_by="owner")
    _settle(export)
    assert _files(root) == {f"{archive_module.UNPLACED}/s-a.txt": b"s-a", f"{archive_module.UNPLACED}/s-b.txt": b"s-b"}


def test_a_placed_concept_that_cites_one_more_source_moves_it(tmp_path: Path):
    core, export, root = _core_with_unplaced_source(tmp_path)
    concept = _placed_concept(core, ["s-a"])
    _settle(export)
    core.growth.candidates.append(concept.model_copy(update={"source_refs": ["s-a", "s-b"]}))
    _settle(export)
    assert _files(root) == {"定價/s-a.txt": b"s-a", "定價/s-b.txt": b"s-b"}


def test_a_reload_after_reset_or_restore_asks_for_a_sync(tmp_path: Path):
    core, export, region = _core_with_source(tmp_path)
    asked = []
    core.domain_candidates.on_change = core.domain_placements.on_change = lambda: asked.append(1)
    core.domain_candidates.reload_from_disk()
    core.domain_placements.reload_from_disk()
    assert len(asked) == 2


def test_startup_asks_for_one_sync(monkeypatch):
    """A change made in the last debounce before exit, or a stale folder after a restore, catches up."""
    from sai.runtime.core import SaiCore

    asked = []
    monkeypatch.setattr(ArchiveExport, "request_sync", lambda self: asked.append(self))
    core = SaiCore(prefer_mock=True, development_mode=True, workspace_id=WS, persist_knowledge=True)
    assert asked == [core.library.archive_export]


# --- A sync with nothing to do reads no original and hashes no copy ---


def _open_on_disk(tmp_path: Path, count: int = 3):
    """Originals as files, the way collection blobs are handed over; export on and synced once."""
    library, export, _blobs = _open(tmp_path)
    originals = tmp_path / "originals"
    originals.mkdir()
    for n in range(count):
        (originals / f"s{n}").write_bytes(f"original {n}".encode())
        _put(library, _source(f"s{n}", f"題{n}"), "區")
    export.read_upload = lambda source: (f"{source.id}.txt", originals / source.id)
    root = tmp_path / "out"
    export.update(enabled=True, path=str(root))
    return library, export, root, originals


def _forbid_reads(monkeypatch, originals: Path) -> None:
    real = Path.read_bytes
    monkeypatch.setattr(Path, "read_bytes", lambda self: pytest.fail(f"read {self}") if self.parent == originals
                        else real(self))
    monkeypatch.setattr(archive_module, "_sha", lambda data: pytest.fail("hash"))
    monkeypatch.setattr(archive_module, "_sha_file", lambda path: pytest.fail(f"hash {path}"))


def test_a_sync_with_nothing_changed_reads_and_hashes_nothing(tmp_path: Path, monkeypatch):
    _library, export, root, originals = _open_on_disk(tmp_path)
    assert _files(root) == {f"區/s{n}.txt": f"original {n}".encode() for n in range(3)}
    _forbid_reads(monkeypatch, originals)
    export.sync()
    assert export.status()["last_error"] == ""
    assert _files(root) == {f"區/s{n}.txt": f"original {n}".encode() for n in range(3)}


def test_an_edited_copy_is_still_found_and_kept(tmp_path: Path):
    """The quick check only skips work. A copy the person changed is hashed, kept and listed."""
    _library, export, root, originals = _open_on_disk(tmp_path)
    (root / "區" / "s1.txt").write_bytes(b"mine")
    export.sync()
    assert export.status()["modified"] == ["區/s1.txt"]
    (originals / "s1-new").write_bytes(b"original 1, revised")
    export.read_upload = lambda source: (f"{source.id}.txt", originals / ("s1-new" if source.id == "s1" else source.id))
    export.sync()
    assert (root / "區" / "s1.txt").read_bytes() == b"mine"  # its hash is not the ledger's: never overwritten
    assert export.status()["modified"] == ["區/s1.txt"]


def test_a_new_original_replaces_the_unchanged_copy(tmp_path: Path):
    _library, export, root, originals = _open_on_disk(tmp_path)
    (originals / "s0-new").write_bytes(b"revised")
    export.read_upload = lambda source: (f"{source.id}.txt", originals / ("s0-new" if source.id == "s0" else source.id))
    export.sync()
    assert (root / "區" / "s0.txt").read_bytes() == b"revised"


def test_a_ledger_row_from_before_the_quick_check_still_loads(tmp_path: Path, monkeypatch):
    """Rows written before `src` and `stat` existed load, are hashed once, then get them."""
    _library, export, root, originals = _open_on_disk(tmp_path)
    ledger = json.loads(export.ledger_path.read_text(encoding="utf-8"))
    ledger["entries"] = {sid: {"rel": row["rel"], "sha256": row["sha256"]} for sid, row in ledger["entries"].items()}
    export.ledger_path.write_text(json.dumps(ledger), encoding="utf-8")
    export.sync()
    rows = json.loads(export.ledger_path.read_text(encoding="utf-8"))["entries"]
    assert all(set(row) == {"rel", "sha256", "src", "stat"} for row in rows.values())
    _forbid_reads(monkeypatch, originals)
    export.sync()
    assert _files(root) == {f"區/s{n}.txt": f"original {n}".encode() for n in range(3)}


def test_added_evidence_that_keeps_the_region_runs_no_sync(tmp_path: Path, monkeypatch):
    core, export, region = _core_with_source(tmp_path)
    export.update(enabled=True, path=str(tmp_path / "out"))
    runs = []
    real = export._sync_locked
    monkeypatch.setattr(export, "_sync_locked", lambda: (runs.append(1), real()))
    core.domain_placements.record_or_reinforce(
        workspace_id=WS, knowledge_ref="s-a", domain_ref=region,
        observation=PlacementObservation(support_kind=SupportKind.SOURCE_GROUNDED_SIGNAL,
                                         observation_ref="turn:more", reason="chat"))
    _settle(export)
    assert runs == []
    core.domain_candidates.rename(region, new_label="新名")  # a write that does move the folder still syncs
    _settle(export)
    assert runs == [1]
    assert _files(tmp_path / "out") == {"新名/a.txt": b"aaa"}


def test_one_edited_copy_does_not_turn_the_evidence_skip_off(tmp_path: Path, monkeypatch):
    """An edited copy stays held until the person acts; added evidence still runs no sync."""
    core, export, region = _core_with_source(tmp_path)
    root = tmp_path / "out"
    export.update(enabled=True, path=str(root))
    (root / "舊名" / "a.txt").write_bytes(b"mine")
    export.sync()
    assert export.status()["modified"] == ["舊名/a.txt"]
    runs = []
    real = export._sync_locked
    monkeypatch.setattr(export, "_sync_locked", lambda: (runs.append(1), real()))
    core.domain_placements.record_or_reinforce(
        workspace_id=WS, knowledge_ref="s-a", domain_ref=region,
        observation=PlacementObservation(support_kind=SupportKind.SOURCE_GROUNDED_SIGNAL,
                                         observation_ref="turn:more", reason="chat"))
    _settle(export)
    assert runs == []
    assert (root / "舊名" / "a.txt").read_bytes() == b"mine"


def test_an_occupied_path_keeps_requested_syncs_running(tmp_path: Path):
    """An occupied path can clear without a library write, so the next request still syncs."""
    core, export, _region_id = _core_with_source(tmp_path)
    root = tmp_path / "out"
    (root / "舊名").mkdir(parents=True)
    (root / "舊名" / "a.txt").write_bytes(b"the person's")
    export.update(enabled=True, path=str(root))
    assert export.status()["blocked"] == ["舊名/a.txt"]
    assert export._regions_used is None


def test_a_region_rename_writes_the_ledger_once_per_round(tmp_path: Path, monkeypatch):
    """Moving a region's copies writes the ledger once before the old copies go and once after, not per source."""
    library, export, root, _originals = _open_on_disk(tmp_path, count=6)
    writes = []
    real = archive_module._replace_durably
    monkeypatch.setattr(archive_module, "_replace_durably",
                        lambda tmp, data, dest: (writes.append(dest.name), real(tmp, data, dest)))
    region = next(iter(library.region_index().names))
    library.domains.rename(region, new_label="新區")
    export.sync()
    assert _files(root) == {f"新區/s{n}.txt": f"original {n}".encode() for n in range(6)}
    assert writes.count("archive.json") == 2


class _Crash(BaseException):
    """Not an Exception, so `sync` cannot catch it, like a killed process."""


def test_a_crash_mid_round_leaves_at_most_save_every_copies_the_ledger_does_not_name(tmp_path: Path, monkeypatch):
    """The ledger is saved every `_SAVE_EVERY` new copies, so a crash strands at most that many."""
    library, export, root, _originals = _open_on_disk(tmp_path, count=11)
    monkeypatch.setattr(archive_module, "_SAVE_EVERY", 4)
    real, created = archive_module._create, []

    def create(dest: Path, data: bytes) -> bool:
        if len(created) == 10:
            raise _Crash  # the process dies: nothing after this point runs
        created.append(dest.relative_to(root).as_posix())
        return real(dest, data)

    monkeypatch.setattr(archive_module, "_create", create)
    library.domains.rename(next(iter(library.region_index().names)), new_label="新區")
    with pytest.raises(_Crash):
        export.sync()
    named = {row["rel"] for row in json.loads(export.ledger_path.read_text(encoding="utf-8"))["entries"].values()}
    assert len(created) == 10
    assert len([rel for rel in created if rel not in named]) <= 4
