"""Files from the computer that come in under one path again and again, with choices made at that path (ADR-155, ADR-156).
No model says which version is used. After each step nothing that is Personal is in use, a file the person once took away
uses one content only, and a file they kept is there."""

from __future__ import annotations

import random
from typing import Any

import pytest

from sai.knowledge.taken_away import newer_version, once_taken_away
from tests.knowledge.test_sai725_sai_uses_it import add, server, sid_of
from tests.knowledge.test_sai725_taken_away import drive, reachable
from tests.knowledge.test_sai744_choice_sequences import DELETED, LETTERS, OFF, ON, World, world
from tests.knowledge.test_sai790_computer_versions import call, press

__all__ = ["drive", "server", "world"]

PATHS = "PQR"


class Paths:
    """One round: `letter` is the content of each source and `at` its paths."""

    def __init__(self, world: World) -> None:
        world.begin()
        self.world, self.core = world, world.core
        self.letter: dict[str, str] = {}
        self.at: dict[str, set[str]] = {}
        self.personal: set[str] = set()
        self.used: set[str] = set()
        self.pressed = False

    def put(self, path: str, letter: str) -> str:
        self.world.clock.seconds += 2
        cid, items = add(self.world.base, {f"{path}{self.world.count}/檔.txt": self.world.text(letter)})
        sid = sid_of(next(iter(items.values())))
        self.letter[sid] = letter
        self.at.setdefault(sid, set()).add(path)
        return cid

    def do(self, step: str) -> None:
        what, *names = step.split()
        if what == "restart":
            self.world.start()
        elif what == "put":
            self.put(*names)
        elif what in ("personal", "knowledge"):
            path, letter = names
            cid = self.put(path, letter)
            call(self.world, cid, what)
            (item,) = self.core.collections.get(cid, self.core.workspace_id)["items"]
            self.at.setdefault(sid_of(item), set()).add(path)
            (self.personal.add if what == "personal" else self.personal.discard)(letter)
        else:
            self.pressed = True
            press(self.world, self.rows()[int(names[0])]["id"], what)

    def rows(self) -> list[dict[str, Any]]:
        return [row for row in self.core.library.list_sources() if row["id"] in self.letter]

    def buttons(self, presses: bool) -> list[str]:
        out = [f"{what} {path} {letter}" for path in PATHS for letter in LETTERS for what in ("put", "put", "personal")]
        out += [f"knowledge {path} {letter}" for path in PATHS for letter in sorted(self.personal) for _ in range(4)]
        for n, row in enumerate(self.rows() if presses else ()):
            out += [f"{OFF} {n}"] * 3 + [f"{DELETED} {n}"] if row["active"] else [f"{ON} {n}"] * 4
        return [*out, "restart", "restart"]

    def check(self, done: list[str]) -> None:
        library = self.core.library
        live = {sid for sid in self.world.live() if sid in self.letter}
        self.used |= live
        said = ", ".join(done)
        assert {sid for sid in reachable(self.core) if sid in self.letter} == live, said
        assert not {self.letter[sid] for sid in live} & self.personal, said
        rows = {row["id"]: row for row in library.list_sources()}
        for sid in live:
            assert any(rows[one]["active"] for one in library.document_ids(sid) if one in rows), (
                said,
                sid,
                "on no list",
            )
        away = once_taken_away(library)
        for path in PATHS:
            here = {sid for sid, paths in self.at.items() if paths == {path} and library._visible(sid)}
            if here & away:
                assert len({self.letter[sid] for sid in here & live}) < 2, (said, path, "two versions of one file")
        what, *names = done[-1].split()
        if not self.pressed:
            if what in ("put", "knowledge") and names[1] not in self.personal:
                mine = [sid for sid, letter in self.letter.items() if letter == names[1]]
                mine += [newer for sid in mine if (newer := newer_version(library, sid))]
                files = set[str]().union(*map(library.document_ids, mine))
                assert files & (live | rows.keys()), (said, "lost")  # else in the list as 已停用
            if not self.personal and what == "restart":
                shown = {self.letter[sid] for sid in live}  # a second file with one content may stay away
                gone = {sid for sid in self.used if not library._visible(sid) and self.letter[sid] not in shown}
                assert not gone, (said, "did not come back")


NAMED = [
    (
        "personal P A, put P C, put Q A, put R A, put Q B, knowledge Q A, personal R B, knowledge P B, restart, "
        "personal R B"
    ),
    (
        "put R A, personal R C, knowledge R C, put P C, personal Q A, knowledge P A, put Q C, put R B, put R B, "
        "personal R C, personal R B, knowledge P B, restart"
    ),
    "put Q C, put Q B, put R C, personal P B, put Q C, put Q A, put P C, knowledge P B, restart",
    "put Q A, put Q C, personal R C, put P A, knowledge R C, personal R C, knowledge R C, put Q B, restart",
    "personal R C, personal P B, personal P A, knowledge P C, knowledge Q A, personal P B, restart",
    "put Q C, personal R B, personal R A, knowledge Q A, knowledge Q B, personal R C, restart",
    "put P B, put P A, put P A, personal R A, put Q C, knowledge Q A, personal R B, restart",
    "put Q A, put Q C, put P C, personal R A, knowledge R A, restart",
    "put Q A, put Q C, put P C, personal R A, put R C, knowledge R A, restart",
    "personal Q A, knowledge Q A, put Q B, personal Q A, knowledge Q A, restart",
    "put P C, personal Q C, put Q A, knowledge Q C, restart",
    "put P A, put P B, personal P A, knowledge P A, restart, put P C, restart",
    "put P A, personal P A, knowledge Q A, put Q C, put P B, restart",
    "put P A, personal P A, put P B, knowledge P A, restart, put P B, restart",
]


def run(world: World, steps: list[str]) -> None:
    paths = Paths(world)
    for n, step in enumerate(steps, 1):
        paths.do(step)
        paths.check(steps[:n])


@pytest.mark.parametrize("steps", NAMED)
def test_a_choice_at_the_path_of_a_file(world: World, steps: str) -> None:
    run(world, steps.split(", "))


#: The ticket ran more, on seeds of their own.
ROUNDS = 6


def test_a_random_order_of_choices_at_paths(world: World) -> None:
    chance = random.Random(7902)
    for n in range(ROUNDS):
        paths = Paths(world)
        done: list[str] = []
        for _step in range(12):
            done.append(chance.choice(paths.buttons(presses=n % 2 == 1)))
            paths.do(done[-1])
            paths.check(done)
        for step in [*(f"knowledge P {letter}" for letter in sorted(paths.personal)), "restart"]:
            done.append(step)
            paths.do(step)
            paths.check(done)
