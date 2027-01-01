"""The person can remove an import record that is damaged when nobody has the original file to import again."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from sai.knowledge import archive_original
from sai.knowledge.ingestion.damaged_records import remove_damaged
from sai.knowledge.ingestion.stored import PERSONAL
from tests.knowledge.test_archive_export import _files
from tests.knowledge.test_intake_collection import post
from tests.knowledge.test_sai683_import_edges import _held_by_another_program
from tests.knowledge.test_sai_705_personal_reimport import GOAL, NOTE, _bring, _confirm
from tests.knowledge.test_sai_718_unreadable_collection_file import _forget
from tests.knowledge.test_sai_756_export_says_what_is_missing import _no_timer_left
from tests.knowledge.test_sai_791_export_keeps_copies import exported
from tests.test_runtime_chat_003a import http

__all__ = ["_no_timer_left", "exported"]
ROUTE = "/v1/library/damaged-records"


def _damage(core: Any, record: Path) -> None:
    """A damaged file, and a start after that."""
    record.write_bytes(b"\0" * 50)
    _started(core)


def _started(core: Any) -> None:
    core.collections._parsed.clear()
    _forget(core)
    core.library.archive_export.sync()


def _remove(base: str, file: str, **body: Any) -> tuple[int, dict[str, Any]]:
    status, answer = post(base, ROUTE, {"file": file, "confirm": True, **body})
    return status, answer


def test_a_removed_record_ends_every_message_and_keeps_the_stored_original(exported: Any) -> None:
    core, base, record, root = exported
    export = core.library.archive_export
    _damage(core, record)
    assert export.status()["import_again"] == ["合約.txt"]
    listed = [{"file": record.name, "documents": ["合約.txt"]}]
    assert http("GET", base + ROUTE)[1]["records"] == listed
    assert _remove(base, record.name, confirm=False)[0] == 400
    assert http("GET", base + ROUTE)[1]["records"] == listed and export.status()["import_again"] == ["合約.txt"]

    assert _remove(base, record.name) == (200, {"ok": True, "records": []})
    for _ in ("now", "after a start"):
        assert (export.status()["import_again"], export.status()["last_error"]) == ([], None)
        library = http("GET", f"{base}/v1/library")[1]
        assert library["unread_files"] == [] and "合約" not in str(library["groups"])
        assert list(_files(root).values()) == [NOTE], "the exported copy can be the last one the person can open"
        _started(core)
    assert core.collections.blobs.blob_path(archive_original.sha(NOTE)).read_bytes() == NOTE
    [kept] = record.parent.glob(f"{record.stem}.damaged-*")
    assert kept.read_bytes() == b"\0" * 50
    assert _remove(base, record.name)[0] == 404

    _bring(base, {"甲/合約.txt": NOTE})
    export.sync()
    assert list(_files(root).values()) == [NOTE] and export.status()["last_error"] is None


def test_the_exported_copy_outlives_a_changed_path_and_a_start(exported: Any, tmp_path: Path) -> None:
    core, base, record, root = exported
    export = core.library.archive_export
    before = _files(root)
    _damage(core, record)
    export.update(enabled=False)
    assert _remove(base, record.name)[0] == 200
    for path in (root, tmp_path / "other", root):
        export.update(enabled=True, path=str(path))
        _started(core)
        assert _files(root) == before
        status = export.status()
        assert (status["last_error"], status["kept"], status["blocked"]) == (None, [], [])


def test_the_exported_copy_stays_when_its_folder_was_away_during_the_removal(exported: Any, tmp_path: Path) -> None:
    core, base, record, root = exported
    export, before, drive = core.library.archive_export, _files(root), tmp_path / "drive"
    drive.touch()
    away = root.rename(tmp_path / "away")
    export.update(path=str(drive / "out"))
    _damage(core, record)
    assert _remove(base, record.name)[0] == 200
    _started(core)
    drive.unlink()
    drive.mkdir()
    moved = away.rename(drive / "out")
    _started(core)
    assert _files(moved) == before and export.status()["last_error"] is None


def test_a_changed_file_imported_later_does_not_overwrite_the_copy_that_stayed(exported: Any) -> None:
    core, base, record, root = exported
    before = _files(root)
    _damage(core, record)
    assert _remove(base, record.name)[0] == 200
    _bring(base, {"甲/合約.txt": NOTE + b"one more line", "甲/附件.txt": NOTE + b"another"})
    core.library.archive_export.sync()
    assert _files(root) == {**before, "未歸屬/甲/附件.txt": NOTE + b"another"}
    status = core.library.archive_export.status()
    assert (status["blocked"], status["last_error"]) == (list(before), None)


def test_no_copy_goes_when_sai_cannot_write_that_it_lets_go_of_them(
    exported: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, _base, record, root = exported
    export, before = core.library.archive_export, _files(root)
    _damage(core, record)
    with monkeypatch.context() as full:
        full.setattr(export, "_save", lambda _state: (_ for _ in ()).throw(OSError(28, "disk full")))
        with pytest.raises(OSError):
            remove_damaged(core.collections, core.library, record.name)
    _started(core)
    assert _files(root) == before and export.status()["import_again"] == ["合約.txt"]


def test_removing_the_record_leaves_the_document_that_was_imported_again(exported: Any) -> None:
    core, base, record, root = exported
    _damage(core, record)
    _cid, items = _bring(base, {"甲/合約.txt": NOTE})
    assert _remove(base, record.name)[0] == 200
    again = f"source.ingest.{next(iter(items.values()))['run_id']}"
    assert core.library.head(again) is not None and core.library.taken_away([again]) == set()
    assert list(_files(root).values()) == [NOTE] and core.library.archive_export.status()["last_error"] is None


def test_only_a_damaged_record_can_be_removed(exported: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, base, record, _root = exported
    before = record.read_bytes()
    assert http("GET", base + ROUTE)[1]["records"] == [] and _remove(base, record.name)[0] == 404
    for name in ("", "col_none.json", f"../state/{record.name}"):
        assert _remove(base, name)[0] == 404
    with monkeypatch.context() as held:
        _held_by_another_program(held, record)
        _started(core)
        assert http("GET", base + ROUTE)[1]["records"] == []
        assert _remove(base, record.name)[0] == 503
    _started(core)
    assert record.read_bytes() == before and "合約" in str(http("GET", f"{base}/v1/library")[1]["groups"])


def test_bytes_called_personal_stay_personal_after_their_record_is_removed(exported: Any) -> None:
    core, base, _record, _root = exported
    cid = _bring(base, {"目標.txt": GOAL})[0]
    _confirm(base, cid, {"目標.txt": "personal"})
    sha = archive_original.sha(GOAL)
    assert core.library.choices(core.workspace_id).routes[sha] == PERSONAL
    _damage(core, core.collections._state_path(cid))
    told = core.library.choices(core.workspace_id).routes.get(sha)
    assert _remove(base, f"{cid}.json")[0] == 200
    assert core.library.choices(core.workspace_id).routes.get(sha) == told
    _started(core)
    assert core.library.choices(core.workspace_id).routes.get(sha) == told


def test_a_stop_after_the_rows_is_finished_by_the_next_press(exported: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, base, record, _root = exported
    _damage(core, record)
    with monkeypatch.context() as full:
        full.setattr(core.collections, "_save", lambda _state: (_ for _ in ()).throw(OSError(28, "disk full")))
        with pytest.raises(OSError):
            remove_damaged(core.collections, core.library, record.name)
    assert http("GET", base + ROUTE)[1]["records"] == [{"file": record.name, "documents": []}]
    assert _remove(base, record.name) == (200, {"ok": True, "records": []})
