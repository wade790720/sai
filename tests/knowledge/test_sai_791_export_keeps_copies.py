"""An export that meets a stored original it cannot read: which copies stay, and what the person is told to do."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from sai.knowledge import archive_original
from tests.knowledge.test_archive_export import _files, _in, _open, _put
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
        assert locked in status["last_error"] and "再試" in status["last_error"]
        assert status["import_again"] == [] and status["blocked"] == []
    export.sync()
    assert _files(root) == {"R/y.txt": b"s-a", "R/x.txt": b"s-b"} and export.status()["last_error"] == ""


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
    assert record.name in status["last_error"] and "再試" not in status["last_error"]
    _bring(base, {"甲/合約.txt": NOTE})
    export.sync()
    assert export.status()["import_again"] == [] and "重新匯入" in export.status()["last_error"]
    assert _zip(base)[1] is None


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
    assert (status["import_again"], status["last_error"]) == ([], "") and list(_files(root).values()) == [NOTE]


def test_a_record_that_another_program_holds_asks_for_nothing(exported: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, _base, record, _root = exported
    export = core.library.archive_export
    with monkeypatch.context() as held:
        _held_by_another_program(held, record)
        core.collections._parsed.clear()
        _forget(core)
        export.sync()
        status = export.status()
        assert status["import_again"] == [] and "再試" in status["last_error"]
    with _broken(record):
        core.collections._parsed.clear()
        export.sync()
        assert export.status()["import_again"] == ["合約.txt"]
    export.sync()
    assert (export.status()["import_again"], export.status()["last_error"]) == ([], "")


def test_an_original_that_is_gone_asks_for_a_new_import(exported: Any) -> None:
    core, base, _record, _root = exported
    export = core.library.archive_export
    core.collections.blobs.blob_path(archive_original.sha(NOTE)).unlink()
    export.sync()
    assert export.status()["import_again"] == ["合約.txt"]
    _bring(base, {"甲/合約.txt": NOTE})
    export.sync()
    assert (export.status()["import_again"], export.status()["last_error"]) == ([], "")


def test_a_ledger_from_before_this_list_still_loads(exported: Any) -> None:
    core, _base, _record, root = exported
    export = core.library.archive_export
    row = json.loads(export.ledger_path.read_text(encoding="utf-8"))
    del row["import_again"]
    export.ledger_path.write_text(json.dumps(row), encoding="utf-8")
    assert export.status()["import_again"] == [] and export.status()["enabled"] is True
    export.sync()
    assert list(_files(root).values()) == [NOTE]
