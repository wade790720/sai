"""An export that meets a stored original it cannot read: which copies stay, and what the person is told to do."""

from __future__ import annotations

import contextlib
import errno
import hashlib
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from sai.knowledge import archive_export, archive_original
from tests.knowledge.test_archive_export import _all_files, _Crash, _files, _in, _open, _put, _start, _sync_crashing
from tests.knowledge.test_sai683_import_edges import _held_by_another_program
from tests.knowledge.test_sai_705_personal_reimport import NOTE, _bring
from tests.knowledge.test_sai_718_unreadable_collection_file import _forget, _path
from tests.knowledge.test_sai_756_export_says_what_is_missing import _broken, _no_timer_left, _zip
from tests.test_audit_corr_001 import _serve

__all__ = ["_no_timer_left"]


@pytest.mark.parametrize("locked", ["s-a", "s-b"])
def test_sources_that_swap_paths_keep_both_copies_while_one_original_is_locked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, locked: str
) -> None:
    library, export, _blobs = _open(tmp_path)
    stored = {sid: tmp_path / hashlib.sha256(sid.encode()).hexdigest() for sid in ("s-a", "s-b")}
    for sid, path in stored.items():
        path.write_bytes(sid.encode())
    names = {"s-a": "x.txt", "s-b": "y.txt"}
    monkeypatch.setattr(export, "read_upload", lambda source: (names[source.id], stored[source.id]))
    for sid in stored:
        _put(library, _in(sid, sid), "R")
    root = tmp_path / "out"
    export.update(enabled=True, path=str(root))
    names.update({"s-a": "y.txt", "s-b": "x.txt"})
    real = Path.read_bytes

    def read_bytes(path: Path) -> bytes:
        if path == stored[locked]:
            raise PermissionError(13, "held by another program", str(path))
        return real(path)

    with monkeypatch.context() as held:
        held.setattr(Path, "read_bytes", read_bytes)
        export.sync()
        assert sorted(_files(root).values()) == [b"s-a", b"s-b"]
        status = export.status()
        assert (status["last_error"]["code"], status["last_error"]["file"], status["last_error"]["waits"]) == (
            "original",
            locked,
            True,
        )
        assert status["import_again"] == [] and status["blocked"] == []
    export.sync()
    assert _files(root) == {"R/y.txt": b"s-a", "R/x.txt": b"s-b"} and export.status()["last_error"] is None


_SWAPS = {
    "two": ({"a": "A/x.txt", "b": "B/x.txt"}, {"a": "B/x.txt", "b": "A/x.txt"}),
    "three": (
        {"a": "A/x.txt", "b": "B/x.txt", "c": "C/x.txt"},
        {"a": "B/x.txt", "b": "C/x.txt", "c": "A/x.txt"},
    ),
    "file and folder": ({"a": "A/x/y.txt", "b": "A/z"}, {"a": "A/z/y.txt", "b": "A/x"}),
}


def _all_there(root: Path, plan: dict[str, str]) -> bool:
    return {f"sai {sid}".encode() for sid in plan} <= set(_all_files(root).values())


@pytest.mark.parametrize("fault", [OSError(errno.ENOSPC, "disk full"), _Crash()], ids=["full disk", "crash"])
@pytest.mark.parametrize("case", _SWAPS)
def test_a_swap_keeps_every_copy_when_any_of_its_writes_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str, fault: BaseException
) -> None:
    before, after = _SWAPS[case]
    real, writes, failing = archive_export._temp_copy, 0, 0

    def write(folder: Path, data: bytes) -> Path:
        nonlocal writes
        writes += 1
        if writes == failing:
            real(folder, data[:2])
            raise fault
        return real(folder, data)

    while writes >= failing:
        failing += 1
        export, root = _start(tmp_path / str(failing), before)
        export.plan = dict(after)
        writes = 0
        with monkeypatch.context() as patch:
            patch.setattr(archive_export, "_temp_copy", write)
            with contextlib.suppress(_Crash):
                export.sync()
        assert _all_there(root, after), failing
        export.sync()
        assert _all_files(root) == {rel: f"sai {sid}".encode() for sid, rel in after.items()}
        assert (export.status()["last_error"], export.status()["blocked"]) == (None, [])
    assert failing > len(after)


@pytest.mark.parametrize("case", _SWAPS)
def test_a_crash_at_any_step_of_a_swap_leaves_every_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    before, after = _SWAPS[case]
    stop = steps = 1
    while steps >= stop - 1:
        export, root = _start(tmp_path / str(stop), before)
        export.plan = dict(after)
        steps = _sync_crashing(monkeypatch, export, stop)
        assert _all_there(root, after), stop
        export.sync()
        assert _all_there(root, after), stop
        stop += 1


@pytest.fixture
def exported(tmp_path: Path) -> Iterator[tuple[Any, str, Path, Path]]:
    """One document in the folder: (core, base url, its import record, the folder)."""
    httpd, core, base = _serve(tmp_path)
    core.library.archive_export.debounce = 0
    cid = _bring(base, {"甲/合約.txt": NOTE})[0]
    core.library.archive_export.update(enabled=True, path=str(tmp_path / "out"))
    yield core, base, _path(core, cid), tmp_path / "out"
    httpd.shutdown()


@pytest.mark.parametrize("since_start", [False, True], ids=["while running", "since the start"])
def test_a_damaged_record_asks_for_a_new_import_and_the_request_ends_with_it(exported: Any, since_start: bool) -> None:
    core, base, record, root = exported
    export = core.library.archive_export
    record.write_bytes(b"\0" * 50)
    core.collections._parsed.clear()
    if since_start:
        _forget(core)
    export.sync()
    status = export.status()
    assert status["import_again"] == ["合約.txt"] and list(_files(root).values()) == [NOTE]
    assert status["last_error"]["file"] == record.name and status["last_error"]["waits"] is False
    _bring(base, {"甲/合約.txt": NOTE})
    export.sync()
    assert export.status()["import_again"] == [] and [*_files(root).values()] == [NOTE] * (1 + since_start)
    # While Sai runs it still knows the path of the damaged one, which is then an older version that nobody misses.
    assert bool((export.status()["last_error"] or {}).get("again")) == since_start
    assert _zip(base)[1] is None


@pytest.mark.parametrize("since_start", [False, True], ids=["while running", "since the start"])
def test_the_copy_of_a_damaged_record_stays_when_the_file_comes_in_changed(exported: Any, since_start: bool) -> None:
    """The new version is no second copy of the damaged one, so the person is still asked for that one."""
    core, base, record, root = exported
    export, changed = core.library.archive_export, NOTE + b" v2"
    export.sync()
    record.write_bytes(b"\0" * 50)
    core.collections._parsed.clear()
    if since_start:
        _forget(core)
    _bring(base, {"甲/合約.txt": changed})
    for _again in range(2):
        export.sync()
        status = export.status()
        assert sorted(_files(root).values()) == sorted([NOTE, changed])
        assert status["import_again"] == ["合約.txt"]
        assert (status["last_error"]["file"], status["last_error"]["again"]) == (record.name, False)
    _bring(base, {"甲/合約.txt": NOTE})
    export.sync()
    assert export.status()["import_again"] == [] and NOTE in _files(root).values()


@pytest.mark.parametrize("name", ["甲/合約.txt", "合約.txt"], ids=["with its folder", "the file alone"])
def test_after_a_start_the_unchanged_file_ends_the_request_and_a_changed_one_does_not(exported: Any, name: str) -> None:
    core, base, record, _root = exported
    export = core.library.archive_export
    record.write_bytes(b"\0" * 50)
    core.collections._parsed.clear()
    _forget(core)
    _bring(base, {name: NOTE + b"one more line"})
    export.sync()
    assert export.status()["import_again"] == ["合約.txt"]
    _bring(base, {name: NOTE})
    export.sync()
    assert export.status()["import_again"] == []


def test_deleting_the_document_and_importing_it_again_ends_every_message(exported: Any) -> None:
    core, base, record, root = exported
    export = core.library.archive_export
    record.write_bytes(b"\0" * 50)
    core.collections._parsed.clear()
    export.sync()
    [source_id] = core.library._current_map()
    assert core.library.delete(source_id)
    _bring(base, {"甲/合約.txt": NOTE})
    export.sync()
    status = export.status()
    assert (status["import_again"], status["last_error"]) == ([], None) and list(_files(root).values()) == [NOTE]


def test_a_record_that_another_program_holds_asks_for_nothing(exported: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, _base, record, _root = exported
    export = core.library.archive_export
    with monkeypatch.context() as held:
        _held_by_another_program(held, record)
        core.collections._parsed.clear()
        _forget(core)
        export.sync()
        status = export.status()
        assert status["import_again"] == [] and status["last_error"]["waits"] is True
    with _broken(record):
        core.collections._parsed.clear()
        export.sync()
        assert export.status()["import_again"] == ["合約.txt"]
    export.sync()
    assert (export.status()["import_again"], export.status()["last_error"]) == ([], None)


def test_an_original_that_is_gone_asks_for_a_new_import(exported: Any) -> None:
    core, base, _record, _root = exported
    export = core.library.archive_export
    core.collections.blobs.blob_path(archive_original.sha(NOTE)).unlink()
    export.sync()
    assert export.status()["import_again"] == ["合約.txt"]
    _bring(base, {"甲/合約.txt": NOTE})
    export.sync()
    assert (export.status()["import_again"], export.status()["last_error"]) == ([], None)


def test_a_ledger_from_before_this_list_still_loads(exported: Any) -> None:
    core, _base, _record, root = exported
    export = core.library.archive_export
    row = json.loads(export.ledger_path.read_text(encoding="utf-8"))
    del row["import_again"]
    export.ledger_path.write_text(json.dumps(row), encoding="utf-8")
    assert export.status()["import_again"] == [] and export.status()["enabled"] is True
    export.sync()
    assert list(_files(root).values()) == [NOTE]
