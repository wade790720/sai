"""One-way originals folder and zip: <region>/<source folder>/<file>, one plan for both. No serial numbers."""

from __future__ import annotations

import hashlib
import io
import json
import threading
import urllib.request
import zipfile
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from sai.knowledge.archive_export import ArchiveExport, assign_names, default_archive_path, plan_paths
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


def test_plan_keeps_long_paths_under_the_limit_by_dropping_deep_levels():
    deep = "/".join(["L" * 60] * 6)
    paths = plan_paths([("s1", "dom_a", deep, "x" * 76 + ".txt")], {"dom_a": "R" * 300})
    rel = paths["s1"]
    assert len(rel) <= 200
    assert rel == "R" * 60 + "/" + "x" * 76 + ".txt"
    shallow = plan_paths([("s1", "dom_a", deep, "f.txt")], {"dom_a": "R"})["s1"]
    assert shallow == "R/" + "/".join(["L" * 60] * 3) + "/f.txt"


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
