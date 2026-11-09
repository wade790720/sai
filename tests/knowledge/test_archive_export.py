"""One-way originals folder and zip. The shelf never stores a serial."""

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

from sai.knowledge.archive_export import ArchiveExport, assign_names, default_archive_path
from sai.knowledge.library import Library
from sai.knowledge.models import Source, SourceKind

WS = "workspace.local-default"
OTHER = "workspace.other"


def _source(source_id: str, title: str, **kwargs) -> Source:
    return Source(id=source_id, source_kind=SourceKind.ARTICLE, title=title, **kwargs)


def _open(tmp_path: Path):
    library = Library(WS, root=tmp_path / "knowledge", staging_root=tmp_path / "staging")
    blobs: dict[str, tuple[str, bytes]] = {}

    def read(source):
        return blobs.get(source.id)

    export = ArchiveExport(library, read)
    library.archive_export = export
    return library, export, blobs


def _files(root: Path) -> dict[str, bytes]:
    found = {}
    for path in root.rglob("*"):
        if path.is_file() and not path.name.endswith(".sai-tmp"):
            found[path.relative_to(root).as_posix()] = path.read_bytes()
    return found


def test_export_is_off_until_turned_on_and_defaults_under_documents(tmp_path: Path):
    library, export, blobs = _open(tmp_path)
    blobs["s-a"] = ("note.pdf", b"%PDF-1.4 note")
    library.shelve(_source("s-a", "筆記"), domain="Sai", topic="甲")
    assert export.status()["enabled"] is False
    assert export.status()["path_is_default"] is True
    assert export.status()["default_path"].endswith("Sai 檔案庫")
    assert Path(export.status()["default_path"]) == default_archive_path()
    assert not (tmp_path / "out").exists()


def test_bytes_match_the_original_and_serials_follow_topic_order(tmp_path: Path):
    library, export, blobs = _open(tmp_path)
    blobs["s-a"] = ("商業.pdf", b"plan-a")
    blobs["s-b"] = ("架構.pdf", b"plan-b")
    library.shelve(_source("s-a", "商業"), domain="Sai", topic="商業策略")
    library.shelve(_source("s-b", "架構"), domain="Sai", topic="整體架構")
    root = tmp_path / "out"
    export.update(enabled=True, path=str(root))
    library.set_order(kind="topics", domain="Sai", ids=["商業策略", "整體架構"])
    files = _files(root)
    assert files["01_Sai/01_商業策略/商業.pdf"] == b"plan-a"
    assert files["01_Sai/02_整體架構/架構.pdf"] == b"plan-b"
    assert hashlib.sha256(files["01_Sai/01_商業策略/商業.pdf"]).hexdigest() == hashlib.sha256(b"plan-a").hexdigest()
    library.set_order(kind="topics", domain="Sai", ids=["整體架構", "商業策略"])
    files = _files(root)
    assert files["01_Sai/01_整體架構/架構.pdf"] == b"plan-b"
    assert files["01_Sai/02_商業策略/商業.pdf"] == b"plan-a"
    assert "01_Sai/01_商業策略/商業.pdf" not in files
    for row in library.file.read_text(encoding="utf-8").splitlines():
        assert "serial" not in row


def test_reordering_renames_the_folder_and_keeps_a_file_sai_did_not_write(tmp_path: Path):
    library, export, blobs = _open(tmp_path)
    blobs["s-a"] = ("a.txt", b"a")
    blobs["s-b"] = ("b.txt", b"b")
    library.shelve(_source("s-a", "甲"), domain="Sai", topic="甲")
    library.shelve(_source("s-b", "乙"), domain="Sai", topic="乙")
    root = tmp_path / "out"
    export.update(enabled=True, path=str(root))
    library.set_order(kind="topics", domain="Sai", ids=["甲", "乙"])
    note = root / "01_Sai" / "01_甲" / "mine.txt"
    note.write_text("keep", encoding="utf-8")
    library.set_order(kind="topics", domain="Sai", ids=["乙", "甲"])
    assert (root / "01_Sai" / "02_甲" / "mine.txt").read_text(encoding="utf-8") == "keep"
    assert (root / "01_Sai" / "02_甲" / "a.txt").read_bytes() == b"a"
    assert not (root / "01_Sai" / "01_甲").exists()


def test_reshelve_moves_a_file_and_a_renamed_title_keeps_the_original_name(tmp_path: Path):
    library, export, blobs = _open(tmp_path)
    blobs["s-a"] = ("note.pdf", b"same-bytes")
    library.shelve(_source("s-a", "舊名"), domain="Sai", topic="甲")
    root = tmp_path / "out"
    export.update(enabled=True, path=str(root))
    library.rename("s-a", "新名字")
    assert (root / "01_Sai" / "01_甲" / "note.pdf").read_bytes() == b"same-bytes"
    assert not list((root / "01_Sai" / "01_甲").glob("*新*"))
    library.reshelve("s-a", domain="Sai", topic="乙")
    assert (root / "01_Sai" / "01_乙" / "note.pdf").read_bytes() == b"same-bytes"
    assert not (root / "01_Sai" / "01_甲").exists()


def test_a_source_with_no_bytes_is_a_markdown_header(tmp_path: Path):
    library, export, _blobs = _open(tmp_path)
    library.shelve(
        _source("s-url", "一篇網頁", uri="https://example.com/a", retrieved_at="2026-01-02T03:04:05+00:00"),
        domain="Sai", topic="網址",
    )
    root = tmp_path / "out"
    export.update(enabled=True, path=str(root))
    text = (root / "01_Sai" / "01_網址" / "一篇網頁.md").read_text(encoding="utf-8")
    assert text == "來源：https://example.com/a\n匯入時間：2026-01-02T03:04:05+00:00\n"
    library.rename("s-url", "改名")
    assert (root / "01_Sai" / "01_網址" / "改名.md").read_text(encoding="utf-8") == text
    assert not (root / "01_Sai" / "01_網址" / "一篇網頁.md").exists()


def test_withdraw_removes_only_an_unedited_file_sai_wrote(tmp_path: Path):
    library, export, blobs = _open(tmp_path)
    blobs["s-a"] = ("a.txt", b"aaa")
    blobs["s-b"] = ("b.txt", b"bbb")
    library.shelve(_source("s-a", "甲"), domain="Sai", topic="甲")
    library.shelve(_source("s-b", "乙"), domain="Sai", topic="甲")
    root = tmp_path / "out"
    export.update(enabled=True, path=str(root))
    edited = root / "01_Sai" / "01_甲" / "a.txt"
    edited.write_bytes(b"user")
    stray = root / "01_Sai" / "01_甲" / "stray.txt"
    stray.write_text("leave", encoding="utf-8")
    export.sync()
    assert edited.read_bytes() == b"user"
    assert "01_Sai/01_甲/a.txt" in export.status()["modified"]
    library.withdraw("s-a", reason="off")
    library.withdraw("s-b", reason="off")
    assert edited.read_bytes() == b"user"
    assert stray.read_text(encoding="utf-8") == "leave"
    assert not (root / "01_Sai" / "01_甲" / "b.txt").exists()


def test_same_name_suffix_is_stable(tmp_path: Path):
    assert assign_names([("b", "note.txt"), ("a", "note.txt")]) == {"a": "note.txt", "b": "note (2).txt"}
    assert assign_names([("b", "note.txt"), ("a", "Note.txt")]) == {"a": "Note.txt", "b": "note (2).txt"}
    library, export, blobs = _open(tmp_path)
    blobs["b"] = ("note.txt", b"bee")
    blobs["a"] = ("note.txt", b"aye")
    library.shelve(_source("b", "乙"), domain="Sai", topic="甲")
    library.shelve(_source("a", "甲"), domain="Sai", topic="甲")
    root = tmp_path / "out"
    export.update(enabled=True, path=str(root))
    first = _files(root)
    export.sync()
    assert _files(root) == first
    assert first["01_Sai/01_甲/note.txt"] == b"aye"
    assert first["01_Sai/01_甲/note (2).txt"] == b"bee"


def test_names_cannot_leave_the_root(tmp_path: Path):
    library, export, blobs = _open(tmp_path)
    blobs["s-evil"] = (r"..\..\evil.txt", b"nope")
    library.shelve(_source("s-evil", "壞"), domain=r"..\..\outside", topic="CON")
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
    long_library.shelve(_source("s-long", "長"), domain="A" * 300, topic="B" * 300)
    long_root = tmp_path / "long-out"
    long_export.update(enabled=True, path=str(long_root))
    for path in long_root.rglob("*"):
        assert len(path.name) <= 80
        path.resolve().relative_to(long_root.resolve())


def test_a_symlink_inside_the_root_is_not_followed(tmp_path: Path):
    library, export, blobs = _open(tmp_path)
    blobs["s-a"] = ("a.txt", b"a")
    library.shelve(_source("s-a", "甲"), domain="Sai", topic="甲")
    root = tmp_path / "out"
    outside = tmp_path / "outside"
    outside.mkdir()
    root.mkdir()
    try:
        (root / "01_Sai").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("this process cannot create a directory symlink")
    export.update(enabled=True, path=str(root))
    assert not any(outside.iterdir())
    assert export.status()["last_error"]


def test_a_folder_write_failure_does_not_fail_shelve(tmp_path: Path):
    library, export, blobs = _open(tmp_path)
    blocker = tmp_path / "not-a-folder"
    blocker.write_text("x", encoding="utf-8")
    export.update(enabled=True, path=str(blocker))
    blobs["s-a"] = ("a.txt", b"a")
    row = library.shelve(_source("s-a", "甲"), domain="Sai", topic="甲")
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
    library.shelve(_source("s-a", "甲"), domain="Sai", topic="甲")
    library.shelve(_source("s-b", "乙"), domain="Sai", topic="甲")
    root = tmp_path / "out"
    export.update(enabled=True, path=str(root))
    library.withdraw("s-b", reason="off")
    other = Library(OTHER, root=tmp_path / "other-knowledge", staging_root=tmp_path / "other-staging")
    other.shelve(_source("s-z", "別處"), domain="Sai", topic="甲")
    with zipfile.ZipFile(io.BytesIO(export.zip_bytes())) as archive:
        names = archive.namelist()
        assert names == ["01_Sai/01_甲/a.txt"]
        assert archive.read("01_Sai/01_甲/a.txt") == b"aaa"
    assert _files(root) == {"01_Sai/01_甲/a.txt": b"aaa"}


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


def test_a_direct_source_sits_in_the_domain_folder(tmp_path: Path):
    library, export, blobs = _open(tmp_path)
    blobs["s-a"] = ("loose.txt", b"loose")
    library.shelve(_source("s-a", "散"), domain="Sai", topic="甲")
    root = tmp_path / "out"
    export.update(enabled=True, path=str(root))
    library.reshelve("s-a", domain="Sai", topic="")
    assert (root / "01_Sai" / "loose.txt").read_bytes() == b"loose"
    assert not (root / "01_Sai" / "01_甲").exists()
