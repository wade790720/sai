"""A changed Google Drive file takes the place of its older version, and what the person turned off, deleted or called
Personal stays so when a new version arrives (SAI-744)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any

import pytest

from sai.knowledge import library as library_module
from sai.knowledge import taken_away
from sai.knowledge.ingestion import pipeline
from sai.knowledge.ingestion.stored import Choices
from sai.knowledge.taken_away import left_out
from sai.runtime.routes import gdrive
from sai.runtime.routes.collections import finish_withdrawals
from tests.knowledge.test_auto_growth import drain, turn_on
from tests.knowledge.test_intake_collection import http, post
from tests.knowledge.test_sai725_sai_uses_it import add, in_use, server, sid_of, source
from tests.knowledge.test_sai725_taken_away import (
    CHOICES,
    FILE,
    NAME,
    QUOTE,
    TEXT,
    Sent,
    drive,
    pick,
    pick_and_stop,
    reachable,
    sent,
    start_again,
    take,
)
from tests.knowledge.test_sai776_lost_rows import hold_the_log
from tests.test_gdrive_connector import FakeDrive

__all__ = ["drive", "sent", "server"]

NEW, THIRD = "藍鯨定價改過了。\n先寫價錢，再問客人。\n", "藍鯨定價又改過了。\n只問客人。\n"


def change(drive: FakeDrive, text: str) -> None:
    drive.add(FILE, "text/plain", text.encode(), name=NAME)


def picked(base: str) -> str:
    return f"source.ingest.{pick(base)['run_id']}"


def listed(core: Any) -> list[tuple[str, bool]]:
    return [(row["id"], row["off"]) for row in core.library.list_sources()]


def switch(base: str, sid: str, on: bool) -> None:
    path = (
        f"/v1/knowledge/{sid.removeprefix('source.ingest.')}/activate"
        if on
        else f"/v1/library/sources/{sid}/deactivate"
    )
    status, body = post(base, path, {})
    assert status == 200, body


def test_the_answer_tells_a_first_pick_a_new_version_and_no_change_apart(server: Any, drive: FakeDrive) -> None:
    _core, base = server
    first = pick(base)
    assert (first["status"], first["revision_of"]) == ("STAGED", None)
    assert pick(base)["status"] == "UNCHANGED"
    change(drive, NEW)
    second = pick(base)
    assert (second["status"], second["revision_of"]) == ("STAGED", f"source.ingest.{first['run_id']}")
    assert (second["state"], second["activated"]) == ("active", True)
    assert pick(base)["status"] == "UNCHANGED"


@pytest.mark.parametrize("pressed", ["old", "new"])
def test_turning_a_changed_file_on_again_uses_only_its_new_version(server: Any, drive: FakeDrive, pressed: str) -> None:
    core, base = server
    old = picked(base)
    switch(base, old, on=False)
    change(drive, NEW)
    new = picked(base)
    assert listed(core) == [(new, True)] and reachable(core) == set()
    assert [(row["id"], row["revision"]) for row in source(base, new)["revisions"]] == [(old, 1), (new, 2)]
    assert (source(base, old)["newer"], source(base, new)["newer"]) == (new, None)

    switch(base, {"old": old, "new": new}[pressed], on=True)

    for _ in range(2):
        assert reachable(core) == {new} and listed(core) == [(new, False)]
        start_again(core)
    assert core.library._text(old), "the older text is kept"
    assert pick(base)["state"] == "active"
    change(drive, THIRD)
    third = pick(base)
    assert (third["state"], third["activated"]) == ("active", True)


def test_a_file_changed_before_it_was_turned_off_comes_back_with_its_new_version_only(
    server: Any, drive: FakeDrive
) -> None:
    core, base = server
    old = picked(base)
    change(drive, NEW)
    new = picked(base)
    assert listed(core) == [(old, False), (new, False)] and in_use(core) == {old, new}, "as before"
    switch(base, new, on=False)
    assert listed(core) == [(new, True)] and in_use(core) == set()
    switch(base, new, on=True)
    assert listed(core) == [(new, False)] and in_use(core) == {new}


def test_a_copy_of_the_old_text_from_the_computer_comes_back_only_when_the_person_asks_for_it(
    server: Any, drive: FakeDrive
) -> None:
    core, base = server
    copy = sid_of(add(base, {NAME: TEXT})[1][NAME])
    old = picked(base)
    switch(base, old, on=False)
    change(drive, NEW)
    new = picked(base)
    switch(base, new, on=True)
    assert in_use(core) == {new} and sorted(listed(core)) == sorted([(copy, True), (new, False)])
    change(drive, THIRD)
    third = picked(base)
    assert in_use(core) == {third}, "the copy that is off holds no version back"
    switch(base, copy, on=True)
    assert copy in in_use(core) and old not in in_use(core)


@pytest.mark.parametrize("how", CHOICES)
@pytest.mark.parametrize("stopped", [False, True], ids=["finished", "stopped"])
def test_a_choice_holds_for_the_version_that_comes_after_it(
    server: Any, drive: FakeDrive, monkeypatch: pytest.MonkeyPatch, how: str, stopped: bool
) -> None:
    core, base = server
    cid, _items = add(base, {NAME: TEXT})
    take(server, how, cid, picked(base))
    change(drive, NEW)
    if stopped:
        new = pick_and_stop(base, monkeypatch)
    else:
        got = pick(base)
        new = f"source.ingest.{got['run_id']}"
        assert (got["state"], got["activated"]) == ("deleted" if how == "withdrawn" else how, False)
    for _ in range(2):
        start_again(core)
        assert reachable(core) == set() and core.library.taken_away([new]) == {new}
    assert pick(base)["state"] == ("deleted" if how == "withdrawn" else how)
    assert bool(listed(core)) is (how == "off")
    rows = core.library.file.read_bytes()
    finish_withdrawals(core)
    start_again(core)
    assert core.library.file.read_bytes() == rows


def test_a_version_whose_shelf_row_was_not_written_is_still_the_older_one(
    server: Any, drive: FakeDrive, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, base = server
    with monkeypatch.context() as full_disk:
        full_disk.setattr(core.library, "on_promoted", None)
        picked(base)
    change(drive, NEW)
    new = picked(base)
    switch(base, new, on=False)
    switch(base, new, on=True)
    assert in_use(core) == {new} and listed(core) == [(new, False)]


def test_no_model_reads_the_replaced_version_when_growth_runs(server: Any, drive: FakeDrive, sent: Sent) -> None:
    core, base = server
    old = picked(base)
    switch(base, old, on=False)
    switch(base, old, on=True)
    change(drive, NEW)
    middle = picked(base)
    change(drive, THIRD)
    new = picked(base)
    turn_on(base, include="all")
    drain(core)
    assert [core.auto_growth._source_check()(sid) for sid in (old, middle, new)] == ["source_replaced"] * 2 + [None]
    assert any("又改過了" in prompt for prompt in sent)
    assert not any(QUOTE in prompt or "定價改過了" in prompt for prompt in sent)


@pytest.mark.parametrize("name", [NAME, "另一個名字.txt"])
def test_the_content_of_an_older_version_from_the_computer_stays_off_and_names_the_newest(
    server: Any, drive: FakeDrive, name: str
) -> None:
    core, base = server
    switch(base, picked(base), on=False)
    change(drive, NEW)
    new = picked(base)
    before = add(base, {f"先加入-{name}": TEXT})[1][f"先加入-{name}"]
    assert (before["off"], before["newest"]) == (True, None), "the whole document is off"
    switch(base, new, on=True)
    item = add(base, {name: TEXT})[1][name]
    assert (item["off"], item["newest"]) == (True, new)
    start_again(core)
    assert in_use(core) == {new}
    assert "off" not in add(base, {f"新的-{name}": NEW})[1][f"新的-{name}"]


def test_versions_that_main_left_in_use_together_end_with_the_newest_at_the_next_start(
    server: Any, drive: FakeDrive, monkeypatch: pytest.MonkeyPatch
) -> None:
    """重新啟用 used to put every version in use."""
    core, base = server
    old = picked(base)
    switch(base, old, on=False)
    switch(base, old, on=True)
    change(drive, NEW)
    with monkeypatch.context() as before:
        before.setattr(gdrive, "archive_off", lambda _core: None)
        new = picked(base)
    assert in_use(core) == {old, new}
    start_again(core)
    assert in_use(core) == {new}
    rows = core.library.file.read_bytes()
    start_again(core)
    assert core.library.file.read_bytes() == rows


@pytest.mark.parametrize("how", ["off", "deleted", "personal"])
@pytest.mark.parametrize("stopped", [False, True], ids=["finished", "stopped"])
def test_a_new_version_with_the_bytes_of_another_file_says_nothing_about_the_drive_file(
    server: Any, drive: FakeDrive, monkeypatch: pytest.MonkeyPatch, how: str, stopped: bool
) -> None:
    """A picked file with deleted bytes is used, because the pick is newer than the delete (ADR-138 point 7). It is the
    start after a pick that stopped that keeps it out."""
    core, base = server
    cid, items = add(base, {NAME: NEW})
    old = picked(base)
    change(drive, NEW)
    if stopped:
        new = pick_and_stop(base, monkeypatch)
        take(server, how, cid, sid_of(items[NAME]))
    else:
        take(server, how, cid, sid_of(items[NAME]))
        got = pick(base)
        new = f"source.ingest.{got['run_id']}"
        assert got["state"] == ("active" if how == "deleted" else how)
        assert got["same_as_off"] is (how == "off")
    left = {old, new} if how == "deleted" and not stopped else {old}
    for _ in range(2):
        assert reachable(core) == left and {sid for sid, off in listed(core) if not off} == left
        start_again(core)
    change(drive, THIRD)
    assert reachable(core) | {picked(base)} == reachable(core) > left


def test_a_file_that_is_off_is_not_said_to_be_off_because_of_another(server: Any, drive: FakeDrive) -> None:
    _core, base = server
    assert pick(base)["same_as_off"] is False
    switch(base, f"source.ingest.{pick(base)['run_id']}", on=False)
    change(drive, NEW)
    got = pick(base)
    assert (got["state"], got["same_as_off"]) == ("off", False)


def test_a_file_whose_shelf_row_was_not_written_stays_off_after_a_change(
    server: Any, drive: FakeDrive, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, base = server
    with monkeypatch.context() as full_disk:
        full_disk.setattr(core.library, "on_promoted", None)
        old = picked(base)
    switch(base, old, on=False)
    change(drive, NEW)
    assert pick(base)["state"] == "off" and reachable(core) == set()


def as_main_wrote(core: Any) -> None:
    """The shelf log without what main did not write yet: marks, `copies` and a reason for a mark on arrival."""
    rows = [json.loads(line) for line in core.library.file.read_text(encoding="utf-8").splitlines()]
    for row in rows:
        row.pop("copies", None)
        if row.get("reason") == "arrived_off":
            row["reason"] = "turned_off"
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows if row.get("source_id"))
    core.library.file.write_text(text, encoding="utf-8")


def lose_import_row(core: Any, sid: str) -> None:
    lines = core.library.file.read_text(encoding="utf-8").splitlines(keepends=True)
    kept = [line for line in lines if not (json.loads(line).get("source_id") == sid and "off" not in json.loads(line))]
    assert len(kept) == len(lines) - 1
    core.library.file.write_text("".join(kept), encoding="utf-8")


@pytest.mark.parametrize("pressed", ["alone", "the file", "its copy"])
@pytest.mark.parametrize("made_by", ["main", "now"])
def test_a_file_turned_off_whose_import_row_is_lost_stays_off_after_a_change(
    server: Any, drive: FakeDrive, pressed: str, made_by: str
) -> None:
    core, base = server
    old = picked(base)
    copy = "" if pressed == "alone" else sid_of(add(base, {NAME: TEXT})[1][NAME])
    switch(base, copy if pressed == "its copy" else old, on=False)
    lose_import_row(core, old)
    if made_by == "main":
        as_main_wrote(core)
    start_again(core)
    change(drive, NEW)
    got = pick(base)
    assert (got["state"], got["same_as_off"]) == ("off", False)
    start_again(core)
    assert in_use(core) == set()


@pytest.mark.parametrize("wrong", ["the new version", "another file"])
def test_a_wrong_clock_changes_no_order_that_the_shelf_log_tells(
    server: Any, drive: FakeDrive, monkeypatch: pytest.MonkeyPatch, wrong: str
) -> None:
    """The versions name none before them, as main imported them."""
    core, base = server
    monkeypatch.setattr(taken_away, "_versions_before", lambda _source, _find: [])
    if wrong == "another file":
        drive.add("1Zzother00001Abcdefghij", "text/plain", "別的檔案。\n".encode(), name="別的.txt")
        with monkeypatch.context() as patch:
            patch.setattr(Later, "minutes", 480)
            patch.setattr(pipeline, "datetime", Later)
            pick(base, "1Zzother00001Abcdefghij")
    old = picked(base)
    if wrong == "the new version":
        switch(base, old, on=False)
    change(drive, NEW)
    with monkeypatch.context() as patch:
        patch.setattr(Later, "minutes", -60 if wrong == "the new version" else 5)
        patch.setattr(pipeline, "datetime", Later)
        new = picked(base)
    if wrong == "another file":
        lose_import_row(core, new)
        switch(base, new, on=False)
    switch(base, new, on=True)
    assert in_use(core) & {old, new} == {new}


class Later(datetime):
    minutes = 5

    @classmethod
    def now(cls, tz: Any = None) -> Later:
        return super().now(tz) + timedelta(minutes=cls.minutes)


@pytest.mark.parametrize("start", [True, False], ids=["after a start", "at once"])
@pytest.mark.parametrize("lost", ["the first", "both"])
def test_a_version_without_an_import_row_stands_where_it_came_in(
    server: Any, drive: FakeDrive, monkeypatch: pytest.MonkeyPatch, lost: str, start: bool
) -> None:
    """Its first row comes with 停用, after the rows of newer versions, and the old text then took the new one's place."""
    core, base = server
    old = picked(base)
    lose_import_row(core, old)
    change(drive, NEW)
    monkeypatch.setattr(taken_away, "_versions_before", lambda _source, _find: [])  # as main imported them
    with monkeypatch.context() as patch:
        patch.setattr(gdrive, "archive_off", lambda _core: None)
        patch.setattr(pipeline, "datetime", Later)
        new = picked(base)
    if lost == "both":
        lose_import_row(core, new)
    if start:
        start_again(core)
    switch(base, new, on=False)
    switch(base, old, on=True)
    assert in_use(core) == {new}
    start_again(core)
    assert in_use(core) == {new}


@pytest.mark.parametrize("made_by", ["main", "now"])
def test_a_mark_set_on_arrival_for_another_file_says_nothing_about_the_next_version(
    server: Any, drive: FakeDrive, monkeypatch: pytest.MonkeyPatch, made_by: str
) -> None:
    core, base = server
    copy = sid_of(add(base, {NAME: TEXT})[1][NAME])
    switch(base, copy, on=False)
    pressed = library_module._now()
    later = (datetime.fromisoformat(pressed) + timedelta(seconds=30)).isoformat()
    monkeypatch.setattr(library_module, "_now", lambda: later)
    assert pick(base)["same_as_off"] is True
    if made_by == "main":
        as_main_wrote(core)
    change(drive, NEW)
    new = picked(base)
    assert in_use(core) == {new}


@pytest.mark.parametrize(("minutes", "ended"), [(5, True), (-5, False)], ids=["later", "earlier"])
def test_the_time_orders_a_knowledge_from_before_choices_had_a_place(
    server: Any, drive: FakeDrive, monkeypatch: pytest.MonkeyPatch, minutes: int, ended: bool
) -> None:
    core, base = server
    cid, _items = add(base, {NAME: TEXT})
    old = picked(base)
    take(server, "personal", cid, old)
    said = core.library.choices(core.workspace_id)
    at = datetime.fromisoformat(core.library._current_map()[old]["at"]) + timedelta(minutes=minutes)
    ((sha, _route),) = said.routes.items()
    monkeypatch.setattr(
        core.library, "choices", lambda _ws: Choices({sha: "knowledge"}, said.held, {sha: 0}, {sha: at})
    )
    assert left_out(core.library, [old]) == ({} if ended else {old: "personal"})


@pytest.mark.parametrize("how", ["off", "deleted", "used"])
def test_a_pick_while_the_shelf_log_is_held_names_the_file_to_wait_for(
    server: Any, drive: FakeDrive, monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    """`used`: the older version of a file that was turned on again has still to get its mark."""
    core, base = server
    old = picked(base)
    if how == "deleted":
        core.library.delete(old)
    else:
        switch(base, old, on=False)
    if how == "used":
        switch(base, old, on=True)
    change(drive, NEW)
    with monkeypatch.context() as patch:
        hold_the_log(patch)
        status, body = post(base, "/v1/connectors/gdrive/import", {"file_id": FILE})
    assert (status, body["error"], body["file"]) == (503, "collection_busy", "shelves.jsonl")
    assert pick(base)["state"] == {"off": "off", "deleted": "deleted", "used": "active"}[how]
    assert len(reachable(core)) == (how == "used")


def test_an_import_record_from_before_versions_were_named_still_loads(
    server: Any, drive: FakeDrive, tmp_path: Any
) -> None:
    _core, base = server
    old = picked(base)
    ledger = tmp_path / "gdrive" / f"{FILE}.import.json"
    record = json.loads(ledger.read_text(encoding="utf-8"))
    record.pop("revision_of", None)
    ledger.write_text(json.dumps(record), encoding="utf-8")
    assert http("GET", f"{base}/v1/connectors/gdrive/status")[1]["imports"][0]["state"] == "active"
    assert pick(base)["status"] == "UNCHANGED"
    change(drive, NEW)
    assert pick(base)["revision_of"] == old
