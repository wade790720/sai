"""A file called 個人 leaves as a whole, 知識 brings the whole file back, and the screen offers nothing that fails
(ADR-158). The expected result is kept here by path and content, never from the links that the code reads."""

from __future__ import annotations

import os
import random
from typing import Any

import pytest

from sai.knowledge.ingestion import collection
from sai.runtime.routes import collections
from tests.knowledge.test_intake_collection import http, post
from tests.knowledge.test_sai725_sai_uses_it import server
from tests.knowledge.test_sai725_taken_away import drive
from tests.knowledge.test_sai744_choice_sequences import DELETED, LETTERS, OFF, ON, World, world
from tests.knowledge.test_sai790_choices_under_paths import PATHS, Paths
from tests.knowledge.test_sai790_computer_versions import call

__all__ = ["drive", "server", "world"]


class Files(Paths):
    """`came`: each content that was in the Library at each path and that no 刪除 took."""

    def __init__(self, world: World) -> None:
        super().__init__(world)
        self.reports: list[tuple[str, str, str]] = []
        self.said: set[str] = set()  # the reports where the choice was made: it is made once
        self.came: set[tuple[str, str]] = set()
        self.waits: set[tuple[str, str]] = set()  # came in while its content was Personal: the next start lets it in
        self.known: set[str] = set()  # the last word on this content was 知識, so it stays in use
        self.left_path: str | None = None
        self.turned_on: str | None = None

    def put(self, path: str, letter: str) -> str:
        cid = super().put(path, letter)
        self.reports.append((cid, path, letter))
        return cid

    def do(self, step: str) -> None:
        what, *names = step.split()
        self.turned_on = None
        if what != "restart":
            self.left_path = names[0] if what == "personal" else None
        else:
            self.waits.clear()
        if what == "put" and names[1] in self.personal:
            self.waits.add((names[0], names[1]))
        if what == "again":
            self.again(int(names[0]))
            return
        sid = ""
        if what in (ON, OFF, DELETED):
            sid = self.rows()[int(names[0])]["id"] if len(names) == 1 else self.last(*names)
        shown = self.visible()
        super().do(step)
        if what in ("personal", "knowledge"):
            self.said.add(self.reports[-1][0])
            (self.known.add if what == "knowledge" else self.known.discard)(names[1])
        if what == ON:
            self.turned_on = sid
        elif what == DELETED:
            gone = shown - self.visible()
            self.came -= {(path, self.letter[one]) for one in gone for path in self.at[one]}

    def again(self, n: int) -> None:
        """知識 on the report of an earlier import: no file comes in."""
        self.step += 1
        cid, path, letter = self.reports[n]
        shown = {self.letter[sid] for sid in self.visible()}
        if letter in self.personal or letter not in shown:  # this choice is later than the 停用 below its Personal
            self.off.pop(letter, None)
        self.said.add(cid)
        call(self.world, cid, "knowledge")
        self.personal.discard(letter)
        self.known.add(letter)
        view = http("GET", f"{self.world.base}/v1/collections/{cid}")[1]["collection"]
        (item,) = view["items"]
        sid = f"source.ingest.{item['run_id']}"
        self.letter.setdefault(sid, letter)
        self.at.setdefault(sid, set()).add(path)
        said = item.get("off") or item.get("deleted") or item.get("same_bytes_as")
        assert sid in self.live() or said, (self.reports[n], "the report does not say why it is not in use")

    def visible(self) -> set[str]:
        rows = self.core.library._current_map()
        return self.live() | {sid for sid in self.letter if sid in rows and not rows[sid].get("withdrawn")}

    def page(self, sid: str) -> dict[str, Any]:
        status, body = http("GET", f"{self.world.base}/v1/library/sources/{sid}")
        return body["source"] if status == 200 else {}

    def offers(self, sid: str) -> bool:
        """Whether the page shows 重新啟用 (SourceStatus.tsx)."""
        page = self.page(sid)
        return bool(page) and not page.get("personal") and (not page.get("newer") or bool(page.get("beside")))

    def buttons(self, presses: bool) -> list[str]:
        out = [one for one in super().buttons(presses) if not one.startswith(f"{ON} ")]
        rows = self.rows() if presses else []
        out += [f"{ON} {n}" for n, row in enumerate(rows) if not row["active"] and self.offers(row["id"])] * 4
        return out + [f"again {n}" for n, report in enumerate(self.reports) if report[0] not in self.said] * 2

    def check(self, done: list[str]) -> None:
        said = ", ".join(done)
        live = self.live()
        assert not {self.letter[sid] for sid in live} & self.personal, (said, "Personal")
        if not done[-1].startswith("again"):
            super().check(done)
        if self.left_path:
            kept = {self.letter[sid] for sid in live if self.at[sid] == {self.left_path}} - self.known
            assert not kept, (said, "an earlier version of the Personal file is in use", kept)
        if self.turned_on:
            assert self.letter[self.turned_on] in {self.letter[sid] for sid in live}, (said, "did not come into use")
        here = {(path, self.letter[sid]) for sid in self.visible() for path in self.at[sid]}
        self.came |= here
        if not self.personal:
            lost = self.came - here - self.waits
            assert not lost, (said, "did not come back", lost)


def run(world: World, steps: str) -> Files:
    files, done = Files(world), steps.split(", ")
    for n, step in enumerate(done, 1):
        files.do(step)
        files.check(done[:n])
    return files


def test_the_earlier_content_of_a_personal_file_is_not_used_and_comes_back(world: World) -> None:
    files = run(world, "put P B, put Q A, put Q B, personal Q B")
    assert not files.live()
    files.do("knowledge Q B")
    assert {files.letter[sid] for sid in files.live()} == {"B"}
    older = files.last("Q", "A")
    assert files.page(older)["off"] and files.letter[files.page(older)["newer"]] == "B"
    files.do("restart")
    files.check(["restart"])
    assert files.page(older)["off"] and not files.offers(older)


@pytest.mark.parametrize("back", ["knowledge P B", "knowledge Q B"])
def test_a_file_that_came_in_since_keeps_no_version_of_another_file_away(world: World, back: str) -> None:
    files = run(world, f"put P A, put P B, personal P B, put R A, {back}")
    assert {files.last("P", "A"), files.last("R", "A")} <= files.visible()


def test_a_source_that_took_the_place_of_a_file_keeps_it_away(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    """Until SAI-721 a choice of Knowledge brought a file back as a new source."""
    files = run(world, "put P A, personal P A")
    old = files.last("P", "A")
    with monkeypatch.context() as before:
        before.setattr(collection, "known_as", lambda *_args: None)
        before.setattr(collections, "comes_with", lambda *_args: [])
        files.do("knowledge Q A")
    for step in ("put R C", "knowledge Q A"):
        files.do(step)
        assert files.last("Q", "A") in files.live() and old not in files.visible(), step


@pytest.mark.parametrize(
    "steps",
    [
        "put Q A, off 0, put R A, personal Q A, knowledge Q A",
        "put Q A, off 0, put R A, personal Q B, knowledge Q B",
        "put Q A, off 0, put R A, personal Q B, knowledge R B",
    ],
)
def test_a_copy_that_came_in_off_is_listed_again_and_can_be_turned_on(world: World, steps: str) -> None:
    files = run(world, steps)
    copy = files.last("R", "A")
    assert files.core.library._visible(copy)
    if copy in files.live():
        return
    if files.offers(copy):
        files.do("on R A")
        assert copy in files.live()
    else:  # the earlier version of a file whose newest one is in use
        assert files.page(copy)["newer"] in files.live()


def test_knowledge_on_an_earlier_report_says_that_the_source_was_deleted(world: World) -> None:
    files = run(world, "put P A, deleted 0")
    cid = files.reports[0][0]
    (path,) = (item["path"] for item in world.core.collections.get(cid, world.core.workspace_id)["items"])
    for step, body in (("confirm", {"routes": {path: "knowledge"}}), ("activate", {})):
        status, answer = post(world.base, f"/v1/collections/{cid}/{step}", body)
        assert status == 200
        assert [item.get("deleted") for item in answer["collection"]["items"]] == [True], step
    assert not files.live()
    files.do("put P A")
    assert {files.letter[sid] for sid in files.live()} == {"A"}


@pytest.mark.parametrize(
    ("steps", "used"),
    [
        ("personal R C, personal R A, knowledge R A, put R C, knowledge P C, again 3", {"C"}),
        ("personal Q A, put P A, knowledge P A, again 1", {"A"}),
    ],
)
def test_knowledge_on_the_report_of_a_file_that_waits_uses_it_or_says_why(
    world: World, steps: str, used: set[str]
) -> None:
    files = run(world, steps)  # `again` checks the report
    assert {files.letter[sid] for sid in files.live()} == used


def test_the_page_of_a_copy_whose_content_is_personal_offers_no_press_that_fails(world: World) -> None:
    files = run(world, "personal P A, put Q A")
    copy = files.last("Q", "A")
    page = files.page(copy)
    assert page["personal"] and not page["off"]
    status, body = post(world.base, f"/v1/knowledge/{copy.removeprefix('source.ingest.')}/activate", {})
    assert (status, body["error"]) == (409, "taken_away")
    files.do("knowledge P A")
    assert not files.page(copy).get("personal")


#: The ticket ran 400 of them (SAI_ORDERS, SAI_SEED).
ROUNDS = int(os.environ.get("SAI_ORDERS", "4"))


def test_a_random_order_leaves_and_brings_back_whole_files(world: World) -> None:
    first, failed = int(os.environ.get("SAI_SEED", "7930")), []
    for seed in range(first, first + ROUNDS):
        chance = random.Random(seed)
        files, done = Files(world), list[str]()
        try:
            for _step in range(10):
                done.append(chance.choice(files.buttons(presses=seed % 3 > 0)))
                files.do(done[-1])
                files.check(done)
            for letter in LETTERS:
                if letter in files.personal:
                    done.append(f"knowledge {chance.choice(PATHS)} {letter}")
                    files.do(done[-1])
                    files.check(done)
            files.do("restart")
            files.check([*done, "restart"])
        except AssertionError as exc:
            failed.append((seed, ", ".join(done), str(exc).splitlines()[0][-300:]))
    assert not failed, "\n".join(map(str, [f"{len(failed)} of {ROUNDS}", *failed]))
