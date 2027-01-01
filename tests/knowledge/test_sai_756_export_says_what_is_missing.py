"""An export is the person's backup: a file it lacks is named, and a copy that is there is not replaced."""

from __future__ import annotations

import ctypes
import hashlib
import io
import json
import os
import sys
import threading
import urllib.request
import zipfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import unquote

import pytest

from sai.attachments.store import AttachmentStore
from sai.knowledge import archive_export as archive_module
from sai.knowledge.archive_export import ArchiveExport, plan_paths
from sai.knowledge.ingestion import stored
from sai.knowledge.ingestion.collection import CollectionService
from sai.knowledge.ingestion.stored import CollectionBusy
from tests.knowledge.test_archive_export import _files, _in, _open, _put, _region
from tests.knowledge.test_archive_export import _start as _planned_export
from tests.knowledge.test_archive_export_requests import _two_imports
from tests.knowledge.test_intake_collection import post
from tests.knowledge.test_sai683_import_edges import ELSEWHERE, _brought, _held_by_another_program
from tests.knowledge.test_sai_705_personal_reimport import GOAL, NOTE, OTHER, _bring, _confirm
from tests.knowledge.test_sai_712_personal_always_leaves import _active
from tests.knowledge.test_sai_718_unreadable_collection_file import _forget, _path, _version
from tests.test_audit_corr_001 import _serve

LIST = "缺少的檔案.txt"


@pytest.fixture(autouse=True)
def _no_timer_left() -> Iterator[None]:
    timer = threading.Timer
    yield
    for thread in threading.enumerate():
        if isinstance(thread, timer) and isinstance(getattr(thread.function, "__self__", None), ArchiveExport):
            thread.cancel()


def _zip(base: str) -> tuple[dict[str, bytes], dict[str, Any] | None, str]:
    """The files of the downloaded ZIP, what its answer says is missing, and the name it is saved under."""
    request = urllib.request.Request(f"{base}/v1/library/archive.zip", headers={"Origin": "http://localhost:5173"})
    with urllib.request.urlopen(request, timeout=30) as response:
        told, saved_as = response.headers.get("X-Sai-Missing"), response.headers["Content-Disposition"]
        assert (told is None) == ("X-Sai-Missing" not in response.headers["Access-Control-Expose-Headers"])
        with zipfile.ZipFile(io.BytesIO(response.read())) as archive:
            files = {name: archive.read(name) for name in archive.namelist()}
    return files, json.loads(unquote(told)) if told else None, saved_as


@contextmanager
def _broken(path: Path) -> Iterator[None]:
    whole = path.read_bytes()
    path.write_bytes(b"\0" * len(whole))
    yield
    path.write_bytes(whole)


@contextmanager
def _held(path: Path) -> Iterator[None]:
    with pytest.MonkeyPatch.context() as patch:
        _held_by_another_program(patch, path)
        yield


@contextmanager
def _locked(path: Path) -> Iterator[None]:
    """A real Windows lock: open without sharing, so every other open of the file fails."""
    windows: Any = ctypes  # the type checker runs as Linux, where these names are missing
    kernel = windows.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.restype = windows.c_void_p
    handle = kernel.CreateFileW(str(path), 0x80000000, 0, None, 3, 0x80, None)
    assert handle not in (None, windows.c_void_p(-1).value), windows.get_last_error()
    try:
        with pytest.raises(PermissionError):
            path.read_bytes()
        yield
    finally:
        kernel.CloseHandle(windows.c_void_p(handle))


REAL_LOCK = pytest.param(
    _locked, marks=pytest.mark.skipif(sys.platform != "win32", reason="a Windows file lock"), id="locked"
)


@pytest.mark.parametrize("since_start", [True, False], ids=["since the start", "while running"])
@pytest.mark.parametrize("fault", [REAL_LOCK, pytest.param(_held, id="held"), pytest.param(_broken, id="broken")])
def test_a_zip_without_a_file_says_so_and_the_next_one_has_it(
    tmp_path: Path, fault: Callable[[Path], Any], since_start: bool
) -> None:
    httpd, core, base = _serve(tmp_path)
    try:
        cid, _run = _active(core, NOTE)
        _active(core, OTHER)
        if since_start:
            _forget(core)
        core.collections._parsed.clear()
        with fault(_path(core, cid)):
            files, told, saved_as = _zip(base)
        whole, nothing, complete = _zip(base)
    finally:
        httpd.shutdown()
    listed = files.pop(LIST, b"").decode("utf-8-sig")
    assert list(files.values()) == [OTHER]
    assert "少了 1 份" in listed and "定價.txt" in listed and f"{cid}.json" in listed
    assert told == {"count": 1, "files": ["定價.txt"], "records": [f"{cid}.json"], "originals": 0}
    assert "incomplete" in saved_as
    assert sorted(whole.values()) == sorted([NOTE, OTHER]) and nothing is None and "incomplete" not in complete


@pytest.mark.parametrize("held_is", ["the older version", "a copy of the same bytes"])
def test_a_zip_with_every_current_original_is_complete(tmp_path: Path, held_is: str) -> None:
    httpd, core, base = _serve(tmp_path)
    try:
        if held_is == "the older version":
            cid = _version(core, NOTE)[0]
            _version(core, GOAL)
        else:
            cid = _active(core, GOAL)[0]
            _active(core, GOAL)
        _forget(core)
        with _held(_path(core, cid)):
            files, told, _saved_as = _zip(base)
    finally:
        httpd.shutdown()
    assert list(files.values()) == [GOAL] and told is None


def test_a_record_that_breaks_while_sai_runs_leaves_the_copy_as_it_is(tmp_path: Path) -> None:
    core, export, record, _free, before = _two_imports(tmp_path)
    root = tmp_path / "out"
    times = {rel: (root / rel).stat().st_mtime_ns for rel in before}
    with _broken(record):
        core.library.add(_in("s-new", "新的"))
        export.sync()
        after = _files(root)
        assert before.items() <= after.items() and len(after) == 3
        assert {rel: (root / rel).stat().st_mtime_ns for rel in before} == times
        assert export.status()["last_error"]["file"] == record.name
    export.sync()
    assert export.status()["last_error"] is None and before.items() <= _files(root).items()


def _each(state: dict[str, Any], entry: Any) -> dict[str, Any]:
    return state | {"files": {path: entry for path in state["files"]}}


#: What is left of an import record that parses. The last ones differ from a good record in one part.
PARSES: dict[str, Callable[[dict[str, Any]], Any]] = {
    "an empty object": lambda _state: {},
    "null": lambda _state: None,
    "a list": lambda _state: [],
    "no files": lambda state: {key: value for key, value in state.items() if key != "files"},
    "files is empty": lambda state: state | {"files": {}},
    "files is a list": lambda state: state | {"files": list(state["files"])},
    "a file is a text": lambda state: _each(state, "x"),
    "a file has no hash": lambda state: _each(state, {"size": 1}),
    "a hash is a number": lambda state: _each(state, {"sha": 7}),
    "items is a number": lambda state: state | {"items": 7},
    "no workspace": lambda state: state | {"workspace_id": None},
}


@contextmanager
def _lost(core: Any, cid: str, fault: str) -> Iterator[None]:
    record = _path(core, cid)
    state = json.loads(record.read_text(encoding="utf-8"))
    path = core.collections.blobs.blob_path(state["files"]["定價.txt"]["sha"]) if fault == "original gone" else record
    whole = path.read_bytes()
    if fault in PARSES:
        path.write_text(json.dumps(PARSES[fault](state)), encoding="utf-8")
    else:
        path.unlink()
    yield
    path.write_bytes(whole)


@pytest.mark.parametrize("since_start", [True, False], ids=["since the start", "while running"])
@pytest.mark.parametrize("fault", [*PARSES, "record gone", "original gone"])
def test_a_source_whose_original_cannot_be_found_keeps_its_copy_and_is_named(
    tmp_path: Path, fault: str, since_start: bool
) -> None:
    root = tmp_path / "out"
    httpd, core, base = _serve(tmp_path)
    export = core.library.archive_export
    export.debounce = 0
    try:
        cid, _run = _active(core, NOTE)
        _active(core, OTHER)
        export.update(enabled=True, path=str(root))
        before = _files(root)
        assert sorted(before.values()) == sorted([NOTE, OTHER])
        with _lost(core, cid, fault):
            if since_start:
                _forget(core)
            core.collections._parsed.clear()
            export.sync()
            assert _files(root) == before
            blamed = "定價.txt" if fault == "original gone" else f"{cid}.json"
            assert export.status()["last_error"]["file"] == blamed
            files, told, saved_as = _zip(base)
        export.sync()
        assert _files(root) == before and export.status()["last_error"] is None
        assert _zip(base)[1] is None
    finally:
        httpd.shutdown()
    assert "定價.txt" in files.pop(LIST).decode("utf-8-sig") and list(files.values()) == [OTHER]
    records = [] if fault == "original gone" else [f"{cid}.json"]
    assert told == {"count": 1, "files": ["定價.txt"], "records": records, "originals": 1 - len(records)}
    assert "incomplete" in saved_as


@pytest.mark.parametrize("fault", ["files is empty", "an empty object", "record gone", "original gone"])
def test_a_lost_file_that_is_imported_again_completes_the_zip(tmp_path: Path, fault: str) -> None:
    httpd, core, base = _serve(tmp_path)
    try:
        cid, _run = _active(core, NOTE)
        with _lost(core, cid, fault):
            _forget(core)
            core.collections._parsed.clear()
            assert (_zip(base)[1] or {})["count"] == 1
            _active(core, NOTE)
            files, told, _saved_as = _zip(base)
    finally:
        httpd.shutdown()
    assert list(files.values()) == [NOTE] and told is None


@pytest.mark.parametrize("choice", ["deleted", "personal"])
@pytest.mark.parametrize("fault", ["record gone", "original gone", "an empty object"])
def test_a_source_the_person_took_away_leaves_the_folder_also_without_its_original(
    tmp_path: Path, fault: str, choice: str
) -> None:
    root = tmp_path / "out"
    httpd, core, base = _serve(tmp_path)
    export = core.library.archive_export
    export.debounce = 0
    try:
        cid, run = _active(core, NOTE)
        _active(core, OTHER)
        export.update(enabled=True, path=str(root))
        if choice == "personal":
            _confirm(base, cid, {"定價.txt": "personal"})
        with _lost(core, cid, fault):
            core.collections._parsed.clear()
            if choice == "deleted":
                core.library.delete(f"source.ingest.{run}")
            export.sync()
            assert list(_files(root).values()) == [OTHER] and export.status()["last_error"] is None
            files, told, _saved_as = _zip(base)
        assert list(files.values()) == [OTHER] and told is None
    finally:
        httpd.shutdown()


@pytest.mark.parametrize("choice", ["none", "personal", "deleted", "older one deleted", "turned off"])
def test_a_copy_whose_record_is_gone_goes_with_the_same_bytes_imported_again(tmp_path: Path, choice: str) -> None:
    root = tmp_path / "out"
    httpd, core, base = _serve(tmp_path)
    export = core.library.archive_export
    export.debounce = 0
    try:
        cid, run = _active(core, NOTE)
        _active(core, OTHER)
        export.update(enabled=True, path=str(root))
        _path(core, cid).unlink()
        core.collections._parsed.clear()
        _forget(core)
        export.sync()
        assert (
            sorted(_files(root).values()) == sorted([NOTE, OTHER])
            and export.status()["last_error"]["file"] == f"{cid}.json"
        )
        again, new = _active(core, NOTE)
        if choice == "personal":
            _confirm(base, again, {"定價.txt": "personal"})
        elif choice != "none":
            sid = f"source.ingest.{run if choice == 'older one deleted' else new}"
            what, body = ("deactivate", {}) if choice == "turned off" else ("delete", {"confirm": True})
            assert post(base, f"/v1/library/sources/{sid}/{what}", body)[0] == 200
        export.sync()
        files, told, _saved_as = _zip(base)
        out = core.library.taken_away([f"source.ingest.{one}" for one in (run, new)])
    finally:
        httpd.shutdown()
    kept = [NOTE, OTHER] if choice in ("none", "turned off") else [OTHER]
    assert sorted(_files(root).values()) == sorted(files.values()) == sorted(kept)
    assert told is None and export.status()["last_error"] is None
    assert len(out) == (0 if choice == "none" else 2)


def _stale_again_newer(core: Any) -> list[str]:
    """定價.txt loses its import record, is imported again, and then gets a newer version. The source ids in that order."""
    cid, stale = _version(core, NOTE)
    _path(core, cid).unlink()
    core.collections._parsed.clear()
    _forget(core)
    return [f"source.ingest.{run}" for run in (stale, _version(core, NOTE)[1], _version(core, GOAL)[1])]


@pytest.mark.parametrize("other_record", ["readable", "broken since the start"])
@pytest.mark.parametrize("choice", ["delete", "deactivate"])
def test_taking_a_stale_copy_away_leaves_the_newer_version_in_use(
    tmp_path: Path, choice: str, other_record: str
) -> None:
    root = tmp_path / "out"
    httpd, core, base = _serve(tmp_path)
    export = core.library.archive_export
    export.debounce = 0
    try:
        other = _active(core, OTHER)[0]
        ids = _stale_again_newer(core)
        export.update(enabled=True, path=str(root))
        if other_record != "readable":
            _path(core, other).write_bytes(b"")
            _forget(core)
        assert post(base, f"/v1/library/sources/{ids[0]}/{choice}", {"confirm": True})[0] == 200
        export.sync()
        assert core.library.taken_away(ids) == set(ids[:2])
        assert GOAL in _files(root).values() and GOAL in _zip(base)[0].values()
        if choice == "deactivate":
            assert core.library._active_ids().intersection(ids) == {ids[2]}
            run = ids[0].removeprefix("source.ingest.")
            assert post(base, f"/v1/knowledge/{run}/activate", {"confirm": True})[0] == 200
            assert core.library.taken_away(ids) == {ids[1]}, "the newer version took the place of the older one"
            assert core.library._active_ids().intersection(ids) == {ids[0], ids[2]}
        else:
            assert NOTE not in _files(root).values()
    finally:
        httpd.shutdown()


@pytest.mark.parametrize("since_start", [True, False], ids=["since the start", "while running"])
def test_a_copy_whose_record_cannot_be_read_for_a_while_stays_beside_the_same_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, since_start: bool
) -> None:
    monkeypatch.setattr(CollectionService, "_prior_copies", lambda *_args: {})  # as imports from before the link
    root = tmp_path / "out"
    httpd, core, _base = _serve(tmp_path)
    export = core.library.archive_export
    export.debounce = 0
    try:
        cid, _run = _active(core, NOTE)
        _active(core, NOTE)
        export.update(enabled=True, path=str(root))
        before = _files(root)
        assert list(before.values()) == [NOTE, NOTE]
        with _broken(_path(core, cid)):
            if since_start:
                _forget(core)
            core.collections._parsed.clear()
            export.sync()
            assert _files(root) == before
            assert export.status()["last_error"]["file"] == f"{cid}.json" and export._again is not None
        export.sync()
        assert _files(root) == before and export.status()["last_error"] is None
    finally:
        httpd.shutdown()


def test_a_copy_whose_record_is_gone_stays_until_the_same_bytes_are_really_in_the_folder(tmp_path: Path) -> None:
    root = tmp_path / "out"
    httpd, core, _base = _serve(tmp_path)
    export = core.library.archive_export
    export.debounce = 0
    try:
        cid, _run = _active(core, NOTE)
        export.update(enabled=True, path=str(root))
        with _broken(_path(core, cid)):
            _forget(core)
            core.collections._parsed.clear()
            _active(core, NOTE)
            export.sync()
            old, new = root / "未歸屬/定價.txt", root / "未歸屬/定價 (2).txt"
            assert old.read_bytes() == new.read_bytes() == NOTE
        _path(core, cid).unlink()
        core.collections._parsed.clear()
        _forget(core)
        new.write_bytes(b"changed by the person")
        export.sync()
        assert old.read_bytes() == NOTE
    finally:
        httpd.shutdown()


def test_a_lost_file_that_has_a_newer_version_by_now_is_not_missing(tmp_path: Path) -> None:
    httpd, core, base = _serve(tmp_path)
    export = core.library.archive_export
    export.debounce = 0
    try:
        _stale_again_newer(core)
        export.update(enabled=True, path=str(tmp_path / "out"))
        files, told, _saved_as = _zip(base)
    finally:
        httpd.shutdown()
    assert list(files.values()) == [GOAL] and told is None
    assert export.status()["last_error"] is None


@pytest.mark.parametrize("again", ["甲/合約.txt", "合約.txt", "乙/報價.txt", "乙/合約.txt"])
@pytest.mark.parametrize("newer", [False, True])
def test_a_lost_file_is_only_there_again_under_its_own_name_and_folder(tmp_path: Path, again: str, newer: bool) -> None:
    """Two documents can start from the same bytes, such as one template."""
    root = tmp_path / "out"
    httpd, core, base = _serve(tmp_path)
    export = core.library.archive_export
    export.debounce = 0
    try:
        cid = _bring(base, {"甲/合約.txt": NOTE})[0]
        export.update(enabled=True, path=str(root))
        _path(core, cid).unlink()
        core.collections._parsed.clear()
        _forget(core)
        for data in (NOTE, GOAL)[: 1 + newer]:
            _bring(base, {again: data})
            export.sync()
        kept = [rel for rel, data in _files(root).items() if data == NOTE and "合約" in rel and "甲" in rel]
        told = _zip(base)[1]
        error = export.status()["last_error"]
    finally:
        httpd.shutdown()
    if again.startswith("乙"):
        assert kept and "合約.txt" in str(told) and error["file"] == f"{cid}.json"
    else:
        assert told is None and error is None


def test_a_lost_run_is_read_once_and_one_staged_later_is_seen(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    staged = tmp_path / "staged"
    read: list[str] = []
    real = stored.staged_sha

    def counted(manifest: Path) -> str | None:
        read.append(manifest.parent.name)
        return real(manifest)

    monkeypatch.setattr(stored, "staged_sha", counted)
    kept = stored.KeptFiles(tmp_path, lambda: staged)
    expected: dict[str, str] = {}
    for sha in ("a" * 64, "b" * 64):
        run = f"{stored.new_collection_id('ws')}-1"
        (staged / run).mkdir(parents=True)
        manifest = {"source": {"original_path": f"blobs/{sha}"}}
        (staged / run / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        os.utime(staged, (1, 1))  # both came within one tick of the clock
        expected[run] = sha
        read.clear()
        assert kept.held("ws") == expected and run in read
        read.clear()
        assert kept.held("ws") == expected and read == []


def test_a_damaged_original_that_another_program_reads_is_replaced_when_it_is_free(tmp_path: Path) -> None:
    store = AttachmentStore(root=tmp_path)
    sha = hashlib.sha256(NOTE).hexdigest()
    blob = store.blob_path(sha)
    blob.parent.mkdir(parents=True)
    blob.write_bytes(b"damaged")
    temp, handle = store.open_temp()
    with handle:
        handle.write(NOTE)
    reader = blob.open("rb")
    threading.Timer(0.1, reader.close).start()
    assert store.finalize(temp, sha) and blob.read_bytes() == NOTE


def test_a_run_without_a_record_is_not_held_for_another_workspace(tmp_path: Path) -> None:
    httpd, core, _base = _serve(tmp_path)
    try:
        cid = _brought(core, ELSEWHERE, "定價.txt", NOTE)
        _path(core, cid).unlink()
        _forget(core)
        assert core.library.held(core.workspace_id) == {}
        assert set(core.library.held(ELSEWHERE).values()) == {hashlib.sha256(NOTE).hexdigest()}
    finally:
        httpd.shutdown()


@pytest.mark.parametrize("damage", [b"", b"\0" * len(NOTE)], ids=["empty", "same size"])
def test_a_damaged_original_replaces_no_copy_and_the_same_file_imported_again_repairs_it(
    tmp_path: Path, damage: bytes
) -> None:
    root = tmp_path / "out"
    httpd, core, base = _serve(tmp_path)
    export = core.library.archive_export
    export.debounce = 0
    try:
        _cid, run = _active(core, NOTE)
        _active(core, OTHER)
        export.update(enabled=True, path=str(root))
        before = _files(root)
        core.collections.blobs.blob_path(hashlib.sha256(NOTE).hexdigest()).write_bytes(damage)
        core.library.placements.attach(
            workspace_id=core.workspace_id,
            knowledge_ref=f"source.ingest.{run}",
            domain_ref=_region(core.library, "R"),
        )
        export.sync()
        assert _files(root) == before and export.status()["last_error"]["file"] == "定價.txt"
        files, told, saved_as = _zip(base)
        _active(core, NOTE)
        export.sync()
        assert _files(root).items() >= {"R/定價.txt": NOTE}.items() and len(_files(root)) == 2
        assert export.status()["last_error"] is None and _zip(base)[1] is None
    finally:
        httpd.shutdown()
    assert "定價.txt" in files.pop(LIST).decode("utf-8-sig") and list(files.values()) == [OTHER]
    assert told == {"count": 1, "files": ["定價.txt"], "records": [], "originals": 1} and "incomplete" in saved_as


def test_sources_that_swap_paths_keep_the_copy_of_a_damaged_original(tmp_path: Path) -> None:
    library, export, _blobs = _open(tmp_path)
    stored = {sid: tmp_path / hashlib.sha256(sid.encode()).hexdigest() for sid in ("s-a", "s-b")}
    for sid, path in stored.items():
        path.write_bytes(sid.encode())
    names = {"s-a": "x.txt", "s-b": "y.txt"}
    export.read_upload = lambda source: (names[source.id], stored[source.id])
    for sid in stored:
        _put(library, _in(sid, sid), "R")
    root = tmp_path / "out"
    export.update(enabled=True, path=str(root))
    names = {"s-a": "y.txt", "s-b": "x.txt"}
    stored["s-a"].write_bytes(b"")
    export.sync()
    assert _files(root) == {"R/x.txt": b"s-a", "R/x (2).txt": b"s-b"} and export.status()["last_error"]["file"] == "s-a"


@pytest.mark.skipif(sys.platform != "win32", reason="a Windows file lock")
def test_a_zip_without_a_locked_original_has_the_other_files_and_names_it(tmp_path: Path) -> None:
    httpd, core, base = _serve(tmp_path)
    try:
        _active(core, NOTE)
        _active(core, OTHER)
        with _locked(core.collections.blobs.blob_path(hashlib.sha256(NOTE).hexdigest())):
            files, told, saved_as = _zip(base)
        whole, nothing, _complete = _zip(base)
    finally:
        httpd.shutdown()
    assert "定價.txt" in files.pop(LIST).decode("utf-8-sig") and list(files.values()) == [OTHER]
    assert told == {"count": 1, "files": ["定價.txt"], "records": [], "originals": 1} and "incomplete" in saved_as
    assert sorted(whole.values()) == sorted([NOTE, OTHER]) and nothing is None


def test_a_record_that_is_readable_again_in_the_middle_of_a_sync_leaves_its_copy_in_place(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, export, record, _free, before = _two_imports(tmp_path)
    held = (
        f"source.ingest.{next(run for run in core.collections.held(core.workspace_id) if run.startswith(record.stem))}"
    )
    monkeypatch.setattr(core.library, "hidden_rows", lambda: {held: {}})
    export.sync()
    assert _files(tmp_path / "out") == before and export.status()["last_error"] is None


def _timers(monkeypatch: pytest.MonkeyPatch) -> list[Callable[[], None]]:
    asked: list[Callable[[], None]] = []

    def timer(_after: float, ask: Callable[[], None]) -> SimpleNamespace:
        asked.append(ask)
        return SimpleNamespace(start=lambda: None)

    monkeypatch.setattr(archive_module.threading, "Timer", timer)
    return asked


@pytest.mark.parametrize(
    "stopped",
    [REAL_LOCK, pytest.param(None, id="unexpected error")],
)
def test_a_sync_that_stops_says_so_and_is_tried_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stopped: Callable[[Path], Any] | None
) -> None:
    library, export, blobs = _open(tmp_path)
    root = tmp_path / "out"
    export.update(enabled=True, path=str(root))
    blobs["s-a"] = ("a.txt", b"aaa")
    _put(library, _in("s-a", "甲"), "R")
    asked = _timers(monkeypatch)
    if stopped is None:
        with monkeypatch.context() as fails:
            fails.setattr(export, "_planned", None)
            export.sync()
    else:
        with stopped(export.ledger_path):
            export.sync()
    assert export.status()["last_error"] and len(asked) == 1
    asked[0]()
    if export._worker is not None:
        export._worker.join(10)
    assert _files(root) == {"R/a.txt": b"aaa"} and export.status()["last_error"] is None


@pytest.mark.parametrize("fault", ["no folder can be made", "a file is there", "no file can be written"])
def test_the_folder_is_filled_by_itself_when_it_can_be_used_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    library, export, blobs = _open(tmp_path)
    blobs["s-a"] = ("a.txt", b"aaa")
    _put(library, _in("s-a", "甲"), "R")
    asked = _timers(monkeypatch)
    drive = tmp_path / "drive"
    root = drive / "out" if fault == "no folder can be made" else drive
    with monkeypatch.context() as away:
        if fault == "no file can be written":

            def refused(*_args: Any) -> bool:
                raise PermissionError(13, "read-only")

            away.setattr(archive_module, "_create", refused)
        else:
            drive.write_bytes(b"")
        export.update(enabled=True, path=str(root))
    assert export.status()["last_error"]
    if drive.is_file():
        drive.unlink()
    assert len(asked) == 1
    asked[0]()
    if export._worker is not None:
        export._worker.join(10)
    assert _files(root) == {"R/a.txt": b"aaa"} and export.status()["last_error"] is None
    assert len(asked) == 1


@pytest.mark.parametrize(
    ("held", "free"),
    [
        (("附件.txt", ""), ("b.txt", "附件.txt")),
        (("a.txt", "附件"), ("附件", "")),
        (("a.txt", "附件/深"), ("深", "附件")),
        (("a.txt", "Inbox"), ("a.txt", "INBOX")),
    ],
    ids=["file on its folder", "folder on its name", "deeper folder on its name", "other case"],
)
def test_a_source_whose_place_a_held_copy_takes_is_written_beside_it(
    tmp_path: Path, held: tuple[str, str], free: tuple[str, str]
) -> None:
    library, export, _blobs = _open(tmp_path)
    names = {"s-held": held[0], "s-free": free[0]}
    busy: set[str] = set()

    def read(source: Any) -> tuple[str, bytes]:
        if source.id in busy:
            raise CollectionBusy("col_x.json")
        return names[source.id], source.id.encode()

    export.read_upload = read
    _put(library, _in("s-held", "甲", held[1]), "R")
    root = tmp_path / "out"
    export.update(enabled=True, path=str(root))
    before = _files(root)
    busy.add("s-held")
    _put(library, _in("s-free", "乙", free[1]), "R")
    export.sync()
    during = _files(root)
    assert before.items() <= during.items() and sorted(during.values()) == [b"s-free", b"s-held"]
    busy.clear()
    export.sync()
    assert sorted(_files(root).values()) == [b"s-free", b"s-held"] and export.status()["blocked"] == []


def test_a_copy_is_not_given_up_for_a_path_that_stays_taken(tmp_path: Path) -> None:
    before = {"held": "R/F", "a": "R/a.txt", "b": "R/b.txt", "c": "S/x.txt", "d": "T/x.txt"}
    export, root = _planned_export(tmp_path, before)
    export.library.hidden_rows = lambda: {"held": {}}
    export.plan = {"a": "R/F/a.txt", "b": "R/a.txt", "c": "T/x.txt", "d": "S/x.txt"}
    export.sync()
    assert _files(root) == {
        "R/F": b"sai held",
        "R/a.txt": b"sai a",
        "R/b.txt": b"sai b",
        "S/x.txt": b"sai d",
        "T/x.txt": b"sai c",
    }


def test_paths_that_stay_change_nothing_else_in_the_plan() -> None:
    entries = [("a", "r", "F", "x.txt"), ("b", "r", "F", "x.txt"), ("c", None, "", "y.txt")]
    free = plan_paths(entries, {"r": "R"})
    assert free == {"a": "R/F/x.txt", "b": "R/F/x (2).txt", "c": "未歸屬/y.txt"}
    assert plan_paths(entries, {"r": "R"}, 0, ["S/x.txt"]) == free
    assert plan_paths(entries, {"r": "R"}, 0, ["R/F/x.txt"])["a"] == "R/F/x (2).txt"
