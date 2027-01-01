"""A start and the press before it follow one rule (ADR-158): after any order of imports, choices, deletes and starts,
another start changes no source, no row of the list and nothing that the chat uses. Only a file that came in while its
content was Personal, or a Google Drive file that left with a Personal, comes in then."""

from __future__ import annotations

import os
import random
from typing import Any

import pytest

from sai.knowledge.ingestion.stored import stored_collections
from tests.knowledge.test_sai725_sai_uses_it import add, server, sid_of
from tests.knowledge.test_sai725_taken_away import drive, reachable
from tests.knowledge.test_sai744_choice_sequences import DELETED, LETTERS, OFF, ON, World, world
from tests.knowledge.test_sai790_computer_versions import call

__all__ = ["drive", "server", "world"]

DRIVE, PLACES = "F", "PQRF"


class Starts:
    """One round. `letter` is the content of each source, `at` the path it came in under, F for the Drive file."""

    def __init__(self, world: World) -> None:
        world.begin()
        self.world, self.core = world, world.core
        self.letter: dict[str, str] = {}
        self.at: dict[str, str] = {}
        self.personal: set[str] = set()
        self.waits: set[str] = set()

    def came(self, sid: str, path: str, letter: str) -> None:
        if sid not in self.letter and letter in self.personal:
            self.waits.add(sid)
        self.letter.setdefault(sid, letter)
        self.at.setdefault(sid, path)

    def put(self, path: str, letter: str) -> str:
        self.world.clock.seconds += 2
        if path == DRIVE:
            self.world.letter[DRIVE] = letter
            self.world.pick(DRIVE)
            self.came(self.world.versions[DRIVE][-1], path, letter)
            return ""
        cid, items = add(self.world.base, {f"{path}{self.world.count}/檔.txt": self.world.text(letter)})
        self.came(sid_of(next(iter(items.values()))), path, letter)
        return cid

    def do(self, step: str) -> None:
        what, *names = step.split()
        if what == "restart":
            self.start(step)
        elif step == "no marks":  # as the choices from before SAI-776 are stored
            collections = self.core.collections
            for state in stored_collections(collections.root, self.core.workspace_id):
                if state.pop("confirmed_mark", None):
                    collections._save(state)
        elif what == "put":
            self.put(*names)
        elif what in ("personal", "knowledge"):
            call(self.world, self.put(*names), what)
            (self.personal.add if what == "personal" else self.personal.discard)(names[1])
        else:
            self.world.clock.seconds += 2
            row = next(row for row in self.rows() if [self.at[row["id"]], self.letter[row["id"]]] == names)
            self.world.press(row["id"], what)
        drive = {sid for sid, path in self.at.items() if path == DRIVE}
        if {self.letter[sid] for sid in drive} & self.personal:
            self.waits |= drive
        self.waits -= self.live()

    def live(self) -> set[str]:
        return self.world.live() & self.letter.keys()

    def rows(self) -> list[dict[str, Any]]:
        return [row for row in self.core.library.list_sources() if row["id"] in self.letter]

    def state(self) -> dict[str, Any]:
        rows, off = self.core.library._current_map(), self.core.library.off_ids()
        return {
            "live": self.live(),
            "here": {sid for sid in self.letter if not rows.get(sid, {"withdrawn": True}).get("withdrawn")},
            "off": off & self.letter.keys(),
            "list": {row["id"]: row["active"] for row in self.rows()},
            "chat": reachable(self.core) & self.letter.keys(),
        }

    def start(self, said: str) -> None:
        before, waits = self.state(), {sid for sid in self.waits if self.letter[sid] not in self.personal}
        self.world.start()
        after = self.state()
        new, gone = after["live"] - before["live"], before["live"] - after["live"]
        names = {sid: f"{path}:{self.letter[sid]}" for sid, path in self.at.items()}
        if not waits:
            changed = [key for key in before if before[key] != after[key]]
            assert not changed, (said, changed, {names[sid] for sid in new}, {names[sid] for sid in gone})
            return
        files = {self.at[sid] for sid in new | waits}
        assert new <= waits, (said, "came into use", {names[sid] for sid in new - waits})
        assert {self.at[sid] for sid in gone} <= files, (said, "left", {names[sid] for sid in gone})
        left = before["here"] - after["here"]
        assert not left, (said, "was taken out of the Library", {names[sid] for sid in left})

    def buttons(self) -> list[str]:
        out = [f"put {path} {letter}" for path in PLACES for letter in LETTERS for _ in range(2)]
        out += [f"personal {path} {letter}" for path in PLACES[:3] for letter in LETTERS]
        out += [f"knowledge {path} {letter}" for path in PLACES[:3] for letter in sorted(self.personal) for _ in "1234"]
        for row in self.rows():
            name = f"{self.at[row['id']]} {self.letter[row['id']]}"
            out += [f"{OFF} {name}"] * 2 + [f"{DELETED} {name}"] * 2 if row["active"] else [f"{ON} {name}"] * 3
        return [*out, "restart", "restart"]


@pytest.mark.parametrize(
    ("steps", "in_use"),
    [
        ("personal P A, knowledge P A, put F A, deleted P A, put P C, personal R A", ["P C"]),
        ("personal P A, knowledge P A, no marks, put F A, deleted P A, put P C, personal R A", ["P C"]),
        (
            (
                "put F B, put R B, put R C, put P C, deleted F B, put F B, put R A, deleted R A, personal Q C, personal Q C, "
                "personal R B, put R A"
            ),
            ["R A"],
        ),
        (
            (
                "put P C, personal R C, put Q C, put P C, put R A, put P A, personal P B, personal R A, personal R C, "
                "personal P C, knowledge P A, knowledge Q C"
            ),
            None,
        ),
    ],
)
def test_a_start_takes_out_no_file_that_the_press_left(world: World, steps: str, in_use: list[str] | None) -> None:
    starts = Starts(world)
    for step in steps.split(", "):
        starts.do(step)
    starts.start(steps)
    assert in_use is None or sorted(f"{starts.at[sid]} {starts.letter[sid]}" for sid in starts.live()) == in_use


#: The ticket ran 400 of them (SAI_ORDERS, SAI_SEED).
ROUNDS = int(os.environ.get("SAI_ORDERS", "4"))


def test_a_start_after_a_random_order_changes_nothing(world: World) -> None:
    first, failed = int(os.environ.get("SAI_SEED", "7930")), []
    for seed in range(first, first + ROUNDS):
        chance = random.Random(seed)
        starts, done = Starts(world), list[str]()
        try:
            for _step in range(12):
                done.append(chance.choice(starts.buttons()))
                starts.do(done[-1])
            for _again in range(2):
                done.append("restart")
                starts.do("restart")
        except AssertionError as exc:
            failed.append((seed, ", ".join(done), str(exc).splitlines()[0][-300:]))
    assert not failed, "\n".join(map(str, [f"{len(failed)} of {ROUNDS}", *failed]))
