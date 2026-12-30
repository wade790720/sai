"""SAI-760: equal text does not make two scans one file. Older imports from Google Drive kept no SHA-256."""

from __future__ import annotations

from typing import Any

import pytest

from sai.knowledge.ingestion import pipeline
from tests.knowledge.test_intake_collection import http, post
from tests.knowledge.test_sai725_sai_uses_it import server
from tests.knowledge.test_sai725_taken_away import CHOICES, FILE, drive, pick, reachable, start_again, take
from tests.knowledge.test_sai737_taken_away_paths import (
    OTHER_SCAN,
    SCAN,
    THIRD_SCAN,
    _by_hand,
    _older_pick,
    _take_book,
)
from tests.knowledge.test_sai779_possible_drive_copies import _asked
from tests.test_gdrive_connector import FakeDrive

__all__ = ["drive", "server"]

#: Another scan with the text and the size of SCAN.
TWIN = SCAN.replace(b"lease", b"bills")
OTHER = "1OtherScanOnDrive_00000000"
#: 停用, 刪除 and 撤回 on the page of the Drive scan. No screen calls a Drive file Personal.
ON_DRIVE = [how for how in CHOICES if how != "personal"]


def _scan_on_drive(base: str, drive: FakeDrive, body: bytes = SCAN, size: str | None = None) -> str:
    add = drive.add
    with pytest.MonkeyPatch.context() as at_time:
        at_time.setattr(drive, "add", lambda *a, **kw: add(*a, **{**kw, "modifiedTime": "2026-10-24T03:00:00.000Z"}))
        return _older_pick(base, drive, body, size=str(len(body)) if size is None else size, name="old.pdf")


def _state(base: str, sid: str) -> tuple[bool, bool]:
    page = http("GET", f"{base}/v1/library/sources/{sid}")[1]["source"]
    return page["active"], page["off"]


@pytest.mark.parametrize("how", CHOICES)
@pytest.mark.parametrize("known", ["picked again", "never picked again"])
def test_a_choice_on_a_file_reaches_the_older_drive_scan_only_when_it_is_that_file(
    server: Any, drive: FakeDrive, how: str, known: str
) -> None:
    core, base = server
    old = _scan_on_drive(base, drive)
    same_cid, same = _by_hand(base, SCAN)
    cid, other = _by_hand(base, OTHER_SCAN)
    if known == "picked again":
        assert pick(base)["status"] == "UNCHANGED"
    _take_book(server, how, cid, other)
    assert reachable(core) == {old, same}
    _take_book(server, how, same_cid, same)
    start_again(core)
    assert reachable(core) == set() and core.library.taken_away([old, same, other]) == {old, same, other}


@pytest.mark.parametrize("how", ON_DRIVE)
@pytest.mark.parametrize("known", ["picked again", "never picked again"])
def test_a_choice_on_the_older_drive_scan_takes_only_the_file_that_is_the_same(
    server: Any, drive: FakeDrive, how: str, known: str
) -> None:
    core, base = server
    old = _scan_on_drive(base, drive)
    _cid, same = _by_hand(base, SCAN)
    _cid, other = _by_hand(base, OTHER_SCAN, "visa.pdf")
    if known == "picked again":
        assert pick(base)["status"] == "UNCHANGED"
    assert _asked(base, old) == [], "Sai is sure"
    take(server, how, "", old)
    assert reachable(core) == {other} and core.library.taken_away([old, same]) == {old, same}
    start_again(core)
    assert reachable(core) == {other}


@pytest.mark.parametrize("how", ON_DRIVE)
def test_a_scan_with_the_text_of_an_older_drive_scan_that_was_taken_away_is_used(
    server: Any, drive: FakeDrive, how: str
) -> None:
    core, base = server
    old = _scan_on_drive(base, drive)
    take(server, how, "", old)
    _cid, other = _by_hand(base, OTHER_SCAN)
    assert reachable(core) == {other}
    start_again(core)
    assert reachable(core) == {other} and core.library.taken_away([old, other]) == {old}


@pytest.mark.parametrize("body", [SCAN, TWIN], ids=["the same scan", "one that Sai cannot tell apart"])
def test_what_may_be_the_scan_that_is_off_stays_off(server: Any, drive: FakeDrive, body: bytes) -> None:
    core, base = server
    old = _scan_on_drive(base, drive)
    take(server, "off", "", old)
    _cid, mine = _by_hand(base, body)
    assert reachable(core) == set() and _state(base, mine) == (False, True)


def test_a_scan_that_is_known_to_be_another_is_used_also_with_the_same_size(server: Any, drive: FakeDrive) -> None:
    core, base = server
    assert len(TWIN) == len(SCAN) and TWIN != SCAN
    old = _scan_on_drive(base, drive)
    assert pick(base)["status"] == "UNCHANGED"
    take(server, "off", "", old)
    _cid, twin = _by_hand(base, TWIN)
    assert reachable(core) == {twin}


@pytest.mark.parametrize("how", ["off", "deleted"])
@pytest.mark.parametrize("why", ["two files match", "no size was kept"])
@pytest.mark.parametrize("answer", ["the same file", "no answer"])
def test_when_sai_cannot_tell_the_person_says_which_file_leaves_with_the_older_drive_scan(
    server: Any, drive: FakeDrive, how: str, why: str, answer: str
) -> None:
    core, base = server
    old = _scan_on_drive(base, drive, size="" if why == "no size was kept" else None)
    _cid, one = _by_hand(base, SCAN)
    _cid, two = _by_hand(base, TWIN if why == "two files match" else OTHER_SCAN, "visa.pdf")
    assert _asked(base, old) == [one, two]
    same = [one] if answer == "the same file" else []
    step = "deactivate" if how == "off" else "delete"
    assert post(base, f"/v1/library/sources/{old}/{step}", {"confirm": True, "same": same})[0] == 200
    left = {two} if same else {one, two}
    assert reachable(core) == left
    start_again(core)
    assert reachable(core) == left and core.library.taken_away([old, one, two]) == {old, one, two} - left
    if how == "off" and same:
        assert post(base, f"/v1/knowledge/{old.removeprefix('source.ingest.')}/activate", {})[0] == 200
        assert reachable(core) == {old, one, two} and _asked(base, old) == []


def test_the_bytes_that_the_import_read_stay_tied_when_the_drive_file_has_others_now(
    server: Any, drive: FakeDrive
) -> None:
    """Drive has another file with the same text now, so the SHA-256 of the pick is not that of the import."""
    core, base = server
    old = _scan_on_drive(base, drive)
    drive.add(FILE, "application/pdf", OTHER_SCAN, name="old.pdf", size=str(len(OTHER_SCAN)))
    assert pick(base)["status"] == "UNCHANGED"
    cid, mine = _by_hand(base, SCAN)
    _take_book(server, "deleted", cid, mine)
    assert reachable(core) == set() and core.library.taken_away([old, mine]) == {old, mine}


def test_two_drive_files_with_one_text_picked_in_one_second_are_both_there(
    server: Any, drive: FakeDrive, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, base = server
    monkeypatch.setattr(pipeline, "_slug_run_id", lambda text, _explicit: f"ingest-20261230-101112-{text[:8]}")
    old = _scan_on_drive(base, drive, THIRD_SCAN)
    drive.add(OTHER, "application/pdf", OTHER_SCAN, name="visa on drive.pdf", size=str(len(OTHER_SCAN)))
    other = f"source.ingest.{pick(base, OTHER)['run_id']}"
    assert other == f"{old}-2" and reachable(core) == {old, other}
    take(server, "deleted", "", other)
    start_again(core)
    assert reachable(core) == {old}
