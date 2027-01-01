"""What a crash leaves in the export folder goes with the next sync, and the last error is a code and no sentence."""

from __future__ import annotations

import errno
import json
import os
from pathlib import Path

import pytest

from sai.knowledge import archive_export
from sai.knowledge.archive_ledger import disk_error
from tests.knowledge.test_archive_export import _CRASH_CASES, _all_files, _Crash, _start
from tests.knowledge.test_sai_791_export_keeps_copies import _SWAPS

_CASES = {**_SWAPS, **{name: _CRASH_CASES[name] for name in ("region", "withdraw")}}


def _folders(root: Path) -> set[str]:
    return {path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_dir()}


def _is_exactly(root: Path, plan: dict[str, str]) -> None:
    assert _all_files(root) == {rel: f"sai {sid}".encode() for sid, rel in plan.items()}
    parents = {Path(rel).parents[n].as_posix() for rel in plan.values() for n in range(len(Path(rel).parents) - 1)}
    assert _folders(root) == parents


def _crash_at(monkeypatch: pytest.MonkeyPatch, export: archive_export.ArchiveExport, stop: int) -> bool:
    """A sync that ends right after step `stop` on the disk. False: it had fewer steps."""
    steps = 0

    def counted(real):
        def call(*args, **kwargs):
            nonlocal steps
            result = real(*args, **kwargs)
            steps += 1
            if steps == stop:
                raise _Crash
            return result

        return call

    with monkeypatch.context() as patch:
        for name in ("link", "replace", "mkdir", "rmdir", "unlink", "fsync"):
            patch.setattr(os, name, counted(getattr(os, name)))
        try:
            export.sync()
        except _Crash:
            return True
    return False


@pytest.mark.parametrize("case", _CASES)
def test_after_a_crash_at_any_step_the_next_sync_leaves_no_empty_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    before, after = _CASES[case]
    stop, crashed = 0, True
    while crashed:
        stop += 1
        export, root = _start(tmp_path / str(stop), before)
        export.plan = dict(after)
        crashed = _crash_at(monkeypatch, export, stop)
        export.sync()
        _is_exactly(root, after)
        assert export.status()["blocked"] == [], stop
    assert stop > 5


@pytest.mark.parametrize("stop", [1, 2, 3, 4, 5, 6])
def test_a_crash_before_the_first_file_of_a_new_folder_blocks_no_later_plan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stop: int
) -> None:
    export, root = _start(tmp_path, {"a": "A/a.txt"})
    export.plan = {"a": "A/a.txt", "b": "B/F/b.txt"}
    assert _crash_at(monkeypatch, export, stop)
    written = (root / "B/F/b.txt").exists()
    export.plan = {"a": "A/a.txt", "b": "B" if not written else "C/b.txt"}
    export.sync()
    if not written:
        _is_exactly(root, export.plan)
    assert not [path for path in root.rglob(".~sai-*")]


def test_a_crash_in_one_folder_takes_no_empty_folder_of_another(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    export, _root = _start(tmp_path, {"a": "A/a.txt"})
    export.plan = {"a": "A/a.txt", "b": "P/Q/b.txt"}
    assert _crash_at(monkeypatch, export, 2)
    other = tmp_path / "other"
    (other / "P/Q").mkdir(parents=True)
    export.plan = {"a": "A/a.txt"}
    export.update(path=str(other))
    assert _folders(other) == {"A", "P", "P/Q"}


@pytest.mark.parametrize("kept", [True, False], ids=["the copy could not go", "the document left since"])
def test_a_copy_written_in_one_folder_takes_no_empty_folder_of_another(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kept: bool
) -> None:
    export, root = _start(tmp_path, {"a": "A/a.txt", "b": "P/b.txt"})
    if kept:
        export.plan = {"a": "A/a.txt"}
        with monkeypatch.context() as held:
            held.setattr(Path, "unlink", lambda *_a, **_k: (_ for _ in ()).throw(PermissionError(13, "in use")))
            export.sync()
        assert (root / "P/b.txt").exists()
    export.plan = {"a": "A/a.txt"}
    other = tmp_path / "other"
    (other / "P").mkdir(parents=True)
    export.update(path=str(other))
    assert _folders(other) == {"A", "P"} and _all_files(other) == {"A/a.txt": b"sai a"}


def test_a_folder_that_moved_with_its_copies_is_still_the_one_sai_keeps(tmp_path: Path) -> None:
    export, root = _start(tmp_path, {"a": "A/a.txt", "b": "P/b.txt"})
    export.update(enabled=False)
    moved = root.rename(tmp_path / "moved")
    export.plan = {"a": "A/a.txt"}
    export.update(enabled=True, path=str(moved))
    _is_exactly(moved, export.plan)


def test_a_document_that_left_while_the_new_folder_was_away_leaves_it_too(tmp_path: Path) -> None:
    export, root = _start(tmp_path, {"a": "A/a.txt", "b": "P/b.txt"})
    away, drive = root.rename(tmp_path / "away"), tmp_path / "drive"
    drive.touch()  # no folder can be reached or made in it, as on a drive that is not there
    export.update(path=str(drive / "out"))
    export.plan = {"a": "A/a.txt"}
    export.sync()
    assert export.status()["last_error"] is not None
    drive.unlink()
    drive.mkdir()
    moved = away.rename(drive / "out")
    export.sync()
    _is_exactly(moved, export.plan)
    assert (export.status()["last_error"], export.status()["kept"]) == (None, [])


def test_a_new_folder_that_was_away_keeps_the_empty_folders_of_the_person(tmp_path: Path) -> None:
    export, _root = _start(tmp_path, {"a": "A/a.txt", "b": "P/b.txt"})
    drive = tmp_path / "drive"
    drive.touch()
    export.update(path=str(drive / "out"))
    export.plan = {"a": "A/a.txt"}
    export.sync()
    drive.unlink()
    (drive / "out/P").mkdir(parents=True)
    export.sync()
    assert _folders(drive / "out") == {"A", "P"}


def test_a_crash_leaves_the_empty_folder_the_person_made_above_a_new_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stop, crashed = 0, True
    while crashed:
        stop += 1
        export, root = _start(tmp_path / str(stop), {"a": "A/a.txt"})
        (root / "P").mkdir()
        export.plan = {"a": "A/a.txt", "b": "P/Q/R/b.txt"}
        crashed = _crash_at(monkeypatch, export, stop)
        if (root / "P/Q/R/b.txt").exists():
            break
        export.plan = {"a": "A/a.txt"}
        export.sync()
        assert _folders(root) == {"A", "P"}, stop
    assert stop > 3


def _deep(tmp_path: Path, room: int) -> Path:
    """A base whose export folder leaves `room` units for a path in it."""
    used = archive_export.units(str(tmp_path.absolute()))
    pad = 259 - room - used - len("/") - len("/out") - 1
    if pad < 1 or pad > 200:
        pytest.skip("the temporary folder does not fit this test")
    return tmp_path / ("d" * pad)


@pytest.mark.parametrize("name", ["v1." + "長" * 30, "x" * 40 + ".txt"], ids=["no real extension", "an extension"])
def test_a_swap_under_a_very_long_folder_ends(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    before = {"a": f"A/{name}", "b": f"B/{name}"}
    after = {"a": before["b"], "b": before["a"]}
    stop, crashed = 0, True
    while crashed:
        folder = tmp_path / str(stop + 100)
        folder.mkdir()
        base = _deep(folder, len(before["a"]))
        stop += 1
        export, root = _start(base, before)
        _is_exactly(root, before)
        export.plan = dict(after)
        crashed = _crash_at(monkeypatch, export, stop)
        if stop % 2:  # the plan goes back, so no later swap has a use for the copy in the root
            export.plan = dict(before)
            export.sync()
            recorded = {row["rel"] for row in export._load()["entries"].values()}
            assert {path.name for path in root.iterdir() if path.is_file()} <= recorded, stop
            continue
        export.sync()
        _is_exactly(root, after)
        assert (export.status()["blocked"], export.status()["last_error"]) == ([], None), stop


def test_a_ledger_with_a_sentence_still_loads_and_the_next_sync_replaces_it(tmp_path: Path) -> None:
    export, _root = _start(tmp_path, {"a": "A/a.txt"})
    row = json.loads(export.ledger_path.read_text(encoding="utf-8"))
    del row["making"]
    export.ledger_path.write_text(json.dumps({**row, "last_error": "檔案庫路徑不是資料夾"}), encoding="utf-8")
    status = export.status()
    assert status["enabled"] is True and status["last_error"] == {"code": "old"}
    export.sync()
    assert export.status()["last_error"] is None


@pytest.mark.parametrize(("number", "code"), [(errno.ENOSPC, "full"), (errno.EACCES, "denied"), (errno.EIO, "disk")])
def test_a_disk_error_is_told_without_the_text_of_windows(tmp_path: Path, number: int, code: str) -> None:
    told = disk_error(OSError(number, "存取被拒。"), "A/a.txt")
    assert told == {"code": code, "file": "A/a.txt", "detail": errno.errorcode[number]}


def test_the_last_error_counts_the_problems_and_names_the_first(tmp_path: Path) -> None:
    export, root = _start(tmp_path, {})
    export.plan = {"a": "A/a.txt", "b": "B/" + "b" * 300}
    export.sync()
    (root / "A/a.txt").unlink()
    assert export.status()["last_error"] == {"code": "path_long", "file": "B/" + "b" * 300, "count": 1}
