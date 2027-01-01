"""Each file has one row in the Library, 停用 stops at the file it was pressed on, and the screen says what it did
(ADR-159). The expected result is kept here by path and content, never from the links that the code reads."""

from __future__ import annotations

import io
import os
import random
from pathlib import Path
from typing import Any

import pytest
from pypdf import PdfReader, PdfWriter

import sai.knowledge.ingestion.collection as collections
from sai.knowledge.taken_away import ARRIVED_OFF, last_marks
from sai.runtime import refine
from sai.runtime.domain_candidate import DomainObservation, SupportKind
from tests.knowledge.test_auto_growth import drain, turn_on
from tests.knowledge.test_intake_collection import http, post, put
from tests.knowledge.test_sai725_sai_uses_it import add, server, sid_of
from tests.knowledge.test_sai725_taken_away import drive
from tests.knowledge.test_sai737_taken_away_paths import _pdf
from tests.knowledge.test_sai744_choice_sequences import OFF, World, world
from tests.knowledge.test_sai790_choices_under_paths import PATHS
from tests.knowledge.test_sai790_computer_versions import press
from tests.knowledge.test_sai793_personal_and_back import Files

__all__ = ["drive", "server", "world"]


class Rows(Files):
    """`Files`, with the rows of the list and the reach of 停用."""

    def do(self, step: str) -> None:
        what, *names = step.split()
        self.far: set[tuple[str, str]] = set()
        if what != OFF:
            super().do(step)
            return
        sid = self.rows()[int(names[0])]["id"] if len(names) == 1 else self.last(*names)
        own = {self.letter[one] for one, paths in self.at.items() if paths & self.at[sid]}
        before = self.live()
        super().do(step)
        order = list(self.letter)
        for one in before - self.live():
            later = {self.letter[sid] for sid in order[order.index(one) :] if self.at[sid] & self.at[one]}
            if self.letter[one] not in own and len(later) == 1:  # an older version goes with its file (ADR-155)
                self.far.add(("".join(sorted(self.at[one])), self.letter[one]))

    def listed(self, path: str) -> list[str]:
        """The contents that the list shows for this file. One that is out only since another file has its bytes has a
        row beside it."""
        marks = last_marks(self.core.library._stored_rows())
        return [
            self.letter[row["id"]]
            for row in self.rows()
            if self.at[row["id"]] == {path} and (row["active"] or marks.get(row["id"]) != ARRIVED_OFF)
        ]

    def check(self, done: list[str]) -> None:
        super().check(done)
        said = ", ".join(done)
        for path in PATHS:
            assert len(self.listed(path)) < 2, (said, path, "one file has two rows")
        active = [row["id"] for row in self.rows() if row["active"]]
        for sid in self.live():
            assert any(self.letter[one] == self.letter[sid] or self.at[one] & self.at[sid] for one in active), (
                said,
                self.at[sid],
                self.letter[sid],
                "in use without a row",
            )
        assert not self.far, (said, self.far, "停用 reached another file")


def run(world: World, steps: str) -> Rows:
    rows, done = Rows(world), steps.split(", ")
    for n, step in enumerate(done, 1):
        rows.do(step)
        rows.check(done[:n])
    return rows


def test_a_file_whose_earlier_version_is_a_copy_has_one_row(world: World) -> None:
    rows = run(world, "put R C, put Q A, put P A, put P B, put Q C, off Q C, on Q C")
    assert rows.listed("P") == ["B"] and rows.listed("Q") == ["C"]


def test_turning_off_a_copy_of_an_older_version_leaves_the_newer_one_in_use(world: World) -> None:
    rows = Rows(world)
    for step in ("put P A", "put P C", "put Q A", "off Q A"):
        rows.do(step)
    assert not rows.far
    assert {rows.letter[sid] for sid in rows.live()} == {"C"}
    rows.do("restart")
    assert {rows.letter[sid] for sid in rows.live()} == {"C"}


def test_turning_on_a_copy_of_an_older_version_leaves_the_newer_one_off(world: World) -> None:
    rows = Rows(world)
    for step in ("put P A", "put P C", "put Q A", "off P C", "on Q A"):
        rows.do(step)
    assert {rows.letter[sid] for sid in rows.live()} == {"A"}
    assert rows.listed("P") == ["C"] and rows.listed("Q") == ["A"]


@pytest.mark.parametrize(
    "steps",
    [
        "personal Q C, put Q A, put Q B, knowledge P C, put Q C, put R A",  # linked versions, and a copy beside them
        "put R C, put R A, personal P B, knowledge Q B, put Q C",
        "put Q A, put R C, put Q C, restart, put R A",  # the new version is a copy of the file beside it
        "put P C, put P C, put P C, put Q B, put P B, put Q C, put R A",  # the same version came in three times
        "put Q C, put R B, off R B, put R C, put R C, put R A",  # the second copy is in use, the first is off
    ],
)
def test_a_version_in_use_has_a_row_of_its_own(world: World, steps: str) -> None:
    rows = run(world, steps)
    assert rows.listed("Q") == ["C"] and rows.listed("R") == ["A"]


def test_a_file_that_comes_back_turned_off_has_one_row(world: World) -> None:
    for _try in range(5):  # the marks of its versions are written in the order of their ids, and those are random
        rows = Rows(world)
        for step in ("put P A", "put R B", "off P A", "personal P C", "knowledge Q C"):
            rows.do(step)
        assert len([row for row in rows.rows() if rows.at[row["id"]] == {"P"}]) == 1


def test_two_names_with_one_content_count_as_one_source(world: World) -> None:
    text = "兩個檔名，一份內容。\n"
    for route, paths in (("personal", ["先前/一.txt"]), ("knowledge", ["夾/一.txt", "夾/二.txt"])):
        cid, items = add(world.base, dict.fromkeys(paths, text))
        assert post(world.base, f"/v1/collections/{cid}/confirm", {"routes": dict.fromkeys(items, route)})[0] == 200
    status, body = post(world.base, f"/v1/collections/{cid}/activate", {})
    runs = {item["run_id"] for item in body["collection"]["items"] if item.get("run_id")}
    assert status == 200 and len(body["activated"]) == len(runs)
    summary = body["collection"]["summary"]
    assert summary["activated"] == len(runs) == sum(folder["activated"] for folder in summary["folders"])


def test_two_rows_with_two_texts_count_as_two_everywhere(world: World) -> None:
    """P changed after it came in, and Q has the earlier content of P."""
    rows, core = Rows(world), world.core
    core.auto_growth._queue_organize = lambda: None
    grant = turn_on(world.base)
    for step in ("put P A", "put P B"):
        rows.do(step)
        drain(core)
    region = core.domain_candidates.form_or_reinforce(
        workspace_id=core.workspace_id,
        label="定價",
        observation=DomainObservation(
            support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="form:定價", explicit_user_named=True
        ),
    ).id
    sent = core.router.providers["qwen"].calls
    asked = len(sent)
    rows.do("put Q A")
    first, old, copy = rows.last("P", "B"), rows.last("P", "A"), rows.last("Q", "A")
    for sid in (first, copy):
        core.library.move_to_region(sid, region)
    (group,) = (one for one in core.library.tree()["groups"] if one["region_id"] == region)
    assert group["count"] == 2 and {one["id"] for one in group["sources"]} == {first, copy}
    for ids in ([first, copy], [old, first, copy]):
        assert core.library.one_per_document(ids) == [first, copy]
    assert core.library.one_per_document([old, copy]) == [old]
    for query in (f"region_id={region}", f"source_ids={first},{copy}"):
        answer = http("GET", f"{world.base}/v1/library/handbook?{query}")[1]
        assert answer.get("error") != "too_few_sources", answer
    check = core.auto_growth._source_check()
    assert [check(sid) for sid in (first, copy, old)] == [None, None, "source_replaced"]

    drain(core)
    assert len(sent) == asked, "the same content was sent twice"
    refine.add_region_counts(core.library, [group])
    assert group["refined"] == {"done": 2, "total": 2}

    rows.do("put R A")
    assert core.auto_growth._source_check()(rows.last("R", "A")) == "same_content"
    for step in ("put S C", "put S A"):
        rows.do(step)
        drain(core)
    asked += 2  # C is new, and A is not
    last = rows.last("S", "A")
    assert len(sent) == asked and core.auto_growth._source_check()(last) is None
    assert last in {row["id"] for row in core.auto_growth._organize_rows(grant)}, "nobody asks for the region of S"
    assert core.auto_growth.source_view(last)["organize"]["state"] == "pending"


def test_a_copy_that_gets_a_row_later_is_refined_from_the_stored_answer(world: World) -> None:
    rows, core = Rows(world), world.core
    core.auto_growth._queue_organize = lambda: None
    turn_on(world.base)
    for step in ("put P A", "put Q A", "put P B"):
        rows.do(step)
        drain(core)
    assert len(core.router.providers["qwen"].calls) == 4, "A and B, each grown and refined once"
    view = core.auto_growth.source_view(rows.last("Q", "A"))
    assert [view[step]["state"] for step in ("growth", "refine")] == ["done", "done"]


def test_the_switch_never_sends_more_than_it_shows(world: World) -> None:
    rows, core = Rows(world), world.core
    core.auto_growth._queue_organize = lambda: None
    for step in ("put P A", "put Q B", "put Q A", "put R C", "put S B", "put S C"):
        rows.do(step)
    shown = core.auto_growth.preview()["backfill"]["calls"]
    turn_on(world.base, include="all")
    drain(core)
    assert len(core.router.providers["qwen"].calls) == 4 <= shown


def test_a_read_in_the_middle_of_an_import_leaves_no_second_row(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    """The folder copy plans from its own thread, between the shelf row and the save of the collection."""
    text = {"夾/一.txt": "讀在匯入中間。\n"}
    cid, _items = add(world.base, text)
    library, collections = world.core.library, world.core.collections
    collections._state_path(cid).write_bytes(b"\0" * 50)
    collections._parsed.clear()
    saved = collections._kept.saved
    monkeypatch.setattr(collections._kept, "saved", lambda state: (library.list_sources(), saved(state)))
    add(world.base, text)
    assert len(library.list_sources()) == 1


def test_the_page_of_a_file_that_is_off_names_the_one_with_its_text(world: World) -> None:
    body = _pdf(["Blue whale pricing", "Ask the guest", "Write the price"])
    again, saved = PdfWriter(), io.BytesIO()
    again.append(PdfReader(io.BytesIO(body)))
    again.add_metadata({"/Producer": "saved again"})
    again.write(saved)
    sids = []
    for name, data in (("甲.pdf", body), ("乙.pdf", saved.getvalue())):
        cid = post(world.base, "/v1/collections", {"name": "", "loose_is_new": True})[1]["collection"]["id"]
        assert put(world.base, cid, name, data)[0] == 201
        (item,) = post(world.base, f"/v1/collections/{cid}/inventory", {})[1]["collection"]["items"]
        sids.append(sid_of(item))

    def named(sid: str) -> list[str]:
        return [one["id"] for one in http("GET", f"{world.base}/v1/library/sources/{sid}")[1]["source"]["same_text"]]

    first, second = sids
    assert first != second and {first, second} <= world.live() and not named(first)
    press(world, first, OFF)
    assert second in world.live() and first not in world.live()
    assert named(first) == [second] and not named(second)
    press(world, second, OFF)
    assert not named(first)


def test_an_import_while_the_shelf_log_is_held_says_which_file(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    log, read = world.core.library.file, Path.read_bytes
    run(world, "put P A")
    cid = post(world.base, "/v1/collections", {"name": "", "loose_is_new": True})[1]["collection"]["id"]
    assert put(world.base, cid, "夾/新.txt", "另一個程式正在用紀錄檔。\n".encode())[0] == 201

    def held(path: Path) -> bytes:
        if path == log:
            raise PermissionError(13, "held", str(path))
        return read(path)

    with monkeypatch.context() as only:
        only.setattr(Path, "read_bytes", held)
        status, body = post(world.base, f"/v1/collections/{cid}/inventory", {})
    assert (status, body["error"], body["files"]) == (503, "collection_busy", [log.name])
    status, body = post(world.base, f"/v1/collections/{cid}/inventory", {})
    assert status == 200 and body["collection"]["summary"]["activated"] == 1


@pytest.mark.parametrize("backwards", [False, True])
@pytest.mark.parametrize(
    "steps",
    ["put P A, personal P A, personal R B, put P B, put Q A, knowledge R A, knowledge R B, restart"],
)
def test_files_that_wait_for_the_next_start_come_in_as_they_were_added(
    world: World, monkeypatch: pytest.MonkeyPatch, steps: str, backwards: bool
) -> None:
    real = collections.stored_collections

    def by_id(root: Path, workspace_id: str) -> Any:
        """The ids are random, so the files are read in any order."""
        return iter(sorted(real(root, workspace_id), key=lambda one: one["created_at"], reverse=backwards))

    monkeypatch.setattr(collections, "stored_collections", by_id)
    rows = run(world, steps)
    assert {("".join(sorted(rows.at[sid])), rows.letter[sid]) for sid in rows.live()} == {("P", "B"), ("R", "B")}


def test_a_clock_that_was_set_back_changes_no_order_of_the_files_that_wait(world: World) -> None:
    """Q came in after P B, and the time of its import is before it."""
    rows = Rows(world)
    for step in ("put P A", "personal P A", "personal R B", "put P B", "put Q A", "knowledge R A", "knowledge R B"):
        world.clock.seconds -= 5 * (step == "put Q A")
        rows.do(step)
    rows.do("restart")
    assert {("".join(sorted(rows.at[sid])), rows.letter[sid]) for sid in rows.live()} == {("P", "B"), ("R", "B")}


#: The ticket ran 400 of them (SAI_ORDERS, SAI_SEED).
ROUNDS = int(os.environ.get("SAI_ORDERS", "4"))


def test_a_random_order_keeps_one_row_for_each_file(world: World) -> None:
    first, failed = int(os.environ.get("SAI_SEED", "8000")), []
    for seed in range(first, first + ROUNDS):
        chance = random.Random(seed)
        rows, done = Rows(world), list[str]()
        try:
            for _step in range(10):
                done.append(chance.choice(rows.buttons(presses=seed % 4 > 0)))
                rows.do(done[-1])
                rows.check(done)
            rows.do("restart")
            rows.check([*done, "restart"])
        except AssertionError as exc:
            failed.append((seed, ", ".join(done), str(exc).splitlines()[0][-300:]))
    assert not failed, "\n".join(map(str, [f"{len(failed)} of {ROUNDS}", *failed]))
