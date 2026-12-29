"""SAI-779: when Sai cannot tell whether an older PDF from Google Drive is the file a person takes away, it asks."""

from __future__ import annotations

from typing import Any

import pytest

from sai.connectors.gdrive import adapter
from sai.runtime.routes.collections import turn_on as use_again
from tests.knowledge.test_intake_collection import http, post
from tests.knowledge.test_sai725_sai_uses_it import server
from tests.knowledge.test_sai725_taken_away import CHOICES, FILE, drive, pick, reachable, start_again
from tests.knowledge.test_sai737_taken_away_paths import (
    NUMBERED,
    OLDER,
    _by_hand,
    _older_pick,
    _pdf,
    _read_before,
    _take_book,
)
from tests.test_gdrive_connector import FakeDrive

__all__ = ["drive", "server"]


def _asked(base: str, sid: str) -> list[str]:
    status, body = http("GET", f"{base}/v1/library/sources/{sid}")
    assert status == 200
    return [copy["id"] for copy in body["source"]["maybe_copies"]]


def _say_same(server: Any, sid: str, *copies: str) -> int:
    """The person ticks these while they press 停用, then turns the document on again."""
    core, base = server
    status, _body = post(base, f"/v1/library/sources/{sid}/deactivate", {"same": list(copies)})
    if status == 200:
        use_again(core, sid)
    return int(status)


def _spaced(monkeypatch: pytest.MonkeyPatch, base: str, drive: FakeDrive, size: str | None = None) -> str:
    """An older import of NUMBERED whose reader put a space after each character."""
    with monkeypatch.context() as before:
        before.setattr(adapter, "pdf_text", lambda _data: " ".join("Blue whale pricing"))
        return _older_pick(base, drive, size=str(len(NUMBERED)) if size is None else size)


@pytest.mark.parametrize("how", CHOICES)
@pytest.mark.parametrize("answer", ["the same file", "no answer"])
def test_the_person_says_whether_an_older_drive_pdf_leaves_too(
    server: Any, drive: FakeDrive, monkeypatch: pytest.MonkeyPatch, how: str, answer: str
) -> None:
    core, base = server
    old = _spaced(monkeypatch, base, drive)
    cid, mine = _by_hand(base)
    calls = len(drive.calls)
    assert _asked(base, mine) == [old]
    if answer == "the same file":
        assert _say_same(server, mine, old) == 200
    _take_book(server, how, cid, mine)
    left = set() if answer == "the same file" else {old}
    assert reachable(core) == left
    assert core.library.taken_away([old, mine]) == {old, mine} - left
    start_again(core)
    assert reachable(core) == left and len(drive.calls) == calls


@pytest.mark.parametrize("version", OLDER)
def test_a_real_older_reading_that_does_not_match_is_asked_about(
    server: Any, drive: FakeDrive, monkeypatch: pytest.MonkeyPatch, version: str
) -> None:
    core, base = server
    body, old = _read_before(base, drive, monkeypatch, "zh-gaps", version)
    cid, mine = _by_hand(base, body)
    assert _asked(base, mine) == [old] and _say_same(server, mine, old) == 200
    _take_book(server, "deleted", cid, mine)
    assert reachable(core) == set()


def test_nothing_is_asked_when_sai_is_sure(server: Any, drive: FakeDrive) -> None:
    core, base = server
    _older_pick(base, drive, size=str(len(NUMBERED)))
    cid, mine = _by_hand(base)
    assert _asked(base, mine) == []
    _take_book(server, "deleted", cid, mine)
    assert reachable(core) == set()


@pytest.mark.parametrize(
    "why", ["another size", "no size", "its bytes are known", "a text file", "no PDF here", "deleted before"]
)
def test_a_drive_file_that_is_no_open_question_is_not_asked_about(
    server: Any, drive: FakeDrive, monkeypatch: pytest.MonkeyPatch, why: str
) -> None:
    _core, base = server
    other = _pdf(["Blue whale pricing", "Ask the guest", "Write the prize"])
    assert len(other) == len(NUMBERED)
    if why == "no PDF here":
        _spaced(monkeypatch, base, drive)
        _cid, note = _by_hand(base, b"x" * len(NUMBERED), "note.txt")
        assert _asked(base, note) == []
        return
    if why in ("another size", "no size"):
        _spaced(monkeypatch, base, drive, size="7" if why == "another size" else "")
    elif why == "its bytes are known":
        drive.add(FILE, "application/pdf", other, name="other.pdf", size=str(len(other)))
        pick(base)
    elif why == "a text file":
        _older_pick(base, drive, b"x" * len(NUMBERED), size=str(len(NUMBERED)), mime="text/plain", name="x.txt")
    else:
        old = _spaced(monkeypatch, base, drive)
        assert post(base, f"/v1/library/sources/{old}/delete", {"confirm": True})[0] == 200
    _cid, mine = _by_hand(base)
    assert _asked(base, mine) == []


def test_only_a_copy_in_question_can_be_called_the_same_and_twice_is_once(
    server: Any, drive: FakeDrive, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, base = server
    old = _spaced(monkeypatch, base, drive)
    _cid, mine = _by_hand(base)
    _cid, else_ = _by_hand(base, _pdf(["Another document"]), "else.pdf")
    for step in ("delete", "deactivate"):
        for same in ([else_], [old, else_], "all"):
            asked = post(base, f"/v1/library/sources/{mine}/{step}", {"confirm": True, "same": same})
            assert (asked[0], asked[1]["error"]) == (409, "copies_changed")
    assert reachable(core) == {old, mine, else_} and _asked(base, mine) == [old], "a refused request takes nothing out"
    assert _say_same(server, "source.none", old) == 404
    assert _say_same(server, mine, old) == 200 and _say_same(server, mine, old) == 200
    rows = [row for row in core.library._stored_rows() if row.get("reason") == "same_file"]
    assert [(row["v"], row["source_id"], row["by"]) for row in rows] == [(2, old, "sai")]
    assert reachable(core) == {old, mine, else_}


@pytest.mark.parametrize("step", ["delete", "deactivate"])
def test_the_ticked_copies_leave_with_the_request_and_a_request_that_fails_keeps_no_answer(
    server: Any, drive: FakeDrive, monkeypatch: pytest.MonkeyPatch, step: str
) -> None:
    core, base = server
    old = _spaced(monkeypatch, base, drive)
    _cid, mine = _by_hand(base)
    url, body = f"/v1/library/sources/{mine}/{step}", {"confirm": True, "same": [old]}
    rows = core.library.file.read_bytes()
    with monkeypatch.context() as full_disk:

        def refuse(*_a: Any, **_kw: Any) -> None:
            raise OSError("disk full")

        full_disk.setattr(core.library, "_append", refuse)
        full_disk.setattr(core.library, "set_off", refuse)
        assert post(base, url, body)[0] >= 500
    assert core.library.file.read_bytes() == rows and _asked(base, mine) == [old]
    assert reachable(core) == {old, mine}
    status, answer = post(base, url, body)
    assert status == 200 and (step == "deactivate" or set(answer["deleted"]) == {old, mine})
    assert reachable(core) == set() and core.library.taken_away([old, mine]) == {old, mine}
    start_again(core)
    assert reachable(core) == set()


@pytest.mark.parametrize("written", [0, 1, 2])
@pytest.mark.parametrize("ticked", [True, False], ids=["a ticked copy", "a copy Sai is sure of"])
def test_the_first_row_of_a_delete_is_the_whole_delete(
    server: Any, drive: FakeDrive, monkeypatch: pytest.MonkeyPatch, ticked: bool, written: int
) -> None:
    core, base = server
    old = _spaced(monkeypatch, base, drive) if ticked else _older_pick(base, drive, size=str(len(NUMBERED)))
    _cid, mine = _by_hand(base)
    url, body = f"/v1/library/sources/{mine}/delete", {"confirm": True, "same": [old] if ticked else []}
    real, left = core.library._append, iter(range(written))

    def full(*args: Any, **kw: Any) -> Any:
        if next(left, None) is None:
            raise OSError("disk full")
        return real(*args, **kw)

    synced: list[set[str]] = []
    monkeypatch.setattr(
        core.library, "_unpublish_archive", lambda: synced.append(core.library.withdrawn_ids(core.workspace_id))
    )
    with monkeypatch.context() as disk:
        disk.setattr(core.library, "_append", full)
        assert (post(base, url, body)[0] >= 500) is (ticked or written < 2)
    out = {old, mine} if written else set()
    assert core.library.taken_away([old, mine]) == out and reachable(core) == {old, mine} - out
    assert synced == [out], "the folder copy follows what was written"
    start_again(core)
    status, answer = post(base, url, body)
    assert (status, answer["already_deleted"]) == (200, bool(written))
    assert reachable(core) == set() and core.library.taken_away([old, mine]) == {old, mine}


def test_turning_on_again_brings_back_the_copy_the_person_called_the_same(
    server: Any, drive: FakeDrive, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, base = server
    old = _spaced(monkeypatch, base, drive)
    cid, mine = _by_hand(base)
    assert _say_same(server, mine, old) == 200
    _take_book(server, "off", cid, mine)
    use_again(core, mine)
    assert reachable(core) == {old, mine}


@pytest.mark.parametrize("kept", ["its SHA-256", "its size and time"])
def test_an_unchanged_drive_pdf_that_another_pypdf_reads_differently_is_not_stored_again(
    server: Any, drive: FakeDrive, monkeypatch: pytest.MonkeyPatch, kept: str
) -> None:
    core, base = server
    meta = {"size": str(len(NUMBERED)), "modifiedTime": "2026-10-24T03:00:00.000Z"}
    monkeypatch.setattr(adapter, "pdf_text", lambda _data: "B l u e whale pricing")
    if kept == "its SHA-256":
        drive.add(FILE, "application/pdf", NUMBERED, name="book.pdf", **meta)
        first = pick(base)["run_id"]
    else:
        real = drive.add
        monkeypatch.setattr(drive, "add", lambda *a, **kw: real(*a, **{**kw, **meta}))
        first = _older_pick(base, drive).removeprefix("source.ingest.")
    monkeypatch.setattr(adapter, "pdf_text", lambda _data: "Blue whale pricing")
    again = pick(base)
    assert (again["status"], again["run_id"]) == ("UNCHANGED", first)
    assert reachable(core) == {f"source.ingest.{first}"}
    _cid, mine = _by_hand(base)
    assert _asked(base, mine) == [], "the second pick told Sai which bytes the older import holds"


@pytest.mark.parametrize("changed", ["the bytes", "the time"])
def test_a_changed_drive_pdf_of_the_same_size_is_a_new_version(
    server: Any, drive: FakeDrive, monkeypatch: pytest.MonkeyPatch, changed: str
) -> None:
    _core, base = server
    other = _pdf(["Blue whale pricing", "Ask the guest", "Write the prize"])
    if changed == "the bytes":
        drive.add(FILE, "application/pdf", NUMBERED, name="book.pdf", size=str(len(NUMBERED)), modifiedTime="t1")
        first = pick(base)["run_id"]
    else:
        real = drive.add
        with monkeypatch.context() as before:
            before.setattr(drive, "add", lambda *a, **kw: real(*a, **{**kw, "modifiedTime": "t1"}))
            first = _older_pick(base, drive, size=str(len(NUMBERED))).removeprefix("source.ingest.")
    later = "t1" if changed == "the bytes" else "t2"
    drive.add(FILE, "application/pdf", other, name="book.pdf", size=str(len(other)), modifiedTime=later)
    again = pick(base)
    assert again["run_id"] != first and again["revision_of"] == f"source.ingest.{first}"
