"""ADR-149 against a small model. After any order of picks, changes on Drive, choices, copies from the computer, failed
writes and restarts, exactly the texts are in use that the rule allows: of a Google Drive file the person once took away,
the newest version only, and no text that is off, deleted or Personal. A mark that a version gets because another file has
its bytes says nothing about its own file."""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

import pytest

from sai.knowledge import library as library_module
from sai.knowledge.ingestion import collection, pipeline
from sai.runtime.routes import collections, gdrive
from sai.runtime.routes.collections import finish_withdrawals
from tests.knowledge.test_intake_collection import http, post
from tests.knowledge.test_sai725_sai_uses_it import add, in_use, server, sid_of
from tests.knowledge.test_sai725_taken_away import drive, pick, reachable, start_again
from tests.test_gdrive_connector import FakeDrive

__all__ = ["drive", "server"]

ON, OFF, DELETED, PERSONAL = "on", "off", "deleted", "personal"
#: A version that was never let in, because the person called its bytes Personal for another file. No list has it.
KEPT_OUT = "kept out"
#: Personal, and the choice of Knowledge that ended it has come: the file comes back with it (SAI-721).
BACK = "back"
FILES, LETTERS = "FG", "ABC"


@dataclass(eq=False)
class Text:
    """One version of a Drive file, or the copies from the computer with one content. A letter stands for bytes."""

    letter: str
    file: str = ""
    state: str = ON
    #: When it went off: the step, and 0 for the one the person pressed, 1 for what it took along.
    since: tuple[int, int] = (0, 1)
    pressed: bool = False
    #: Off only because another file has its bytes. That takes the place of no older version.
    foreign: bool = False

    @property
    def listed(self) -> bool:
        return self.state in (ON, OFF)


@dataclass
class File:
    versions: list[Text] = field(default_factory=list)
    said: str = ON
    #: The person turned it off, deleted it or called it Personal at some time.
    chosen: bool = False
    away: int = 0
    used: int = 0

    def newest(self) -> Text | None:
        listed = [one for one in self.versions if one.listed]
        while len(listed) > 1 and listed[-1].foreign:
            listed.pop()
        return listed[-1] if listed else None


class Rule:
    def __init__(self) -> None:
        self.files = {name: File() for name in FILES}
        self.copies: dict[str, Text] = {}
        self.personal: set[str] = set()
        self.knowledge: dict[str, int] = {}
        self.step = 0

    def texts(self) -> list[Text]:
        return [*self.copies.values(), *(one for file in self.files.values() for one in file.versions)]

    def document(self, pressed: Text) -> list[Text]:
        found = [pressed]
        for one in found:
            found += [
                other
                for other in self.texts()
                if other.listed
                and other not in found
                and (other.letter == one.letter or (one.file and other.file == one.file))
            ]
        return found

    def _use(self, text: Text) -> None:
        text.state, text.foreign = ON, False
        if text.file:
            self.files[text.file].used = self.step

    def take(self, pressed: Text, state: str) -> None:
        document = self.document(pressed)
        for one in document:
            if state == PERSONAL and not one.file and one is not pressed and one.letter in self.knowledge:
                continue  # the person called this copy Knowledge
            if state != OFF or one.state == ON:
                one.since, one.pressed = (self.step, int(one is not pressed)), True
            one.state, one.foreign = DELETED if state == PERSONAL else state, False
        for name in {one.file for one in document} - {""}:
            file = self.files[name]
            file.said, file.chosen, file.away = state, True, self.step

    def turn_on(self, pressed: Text) -> None:
        document = self.document(pressed)
        chosen = [file for name in {one.file for one in document} - {""} if (file := self.files[name]).chosen]
        newest = [file.newest() for file in chosen]
        back = [one for one in document if one.state == OFF]
        for file, last in zip(chosen, newest, strict=True):
            assert last is not None
            older = [one for one in file.versions[: file.versions.index(last)] if one.listed]
            old = {one.letter for one in older} - {last.letter}
            along = [one for one in newest if one and one.pressed and one.since[1] and one.since[0] > file.used]
            back = [
                one
                for one in back
                if one not in older and (one.letter not in old or one in (pressed, last) or one in along)
            ]
        for one in back:
            self._use(one)
            if one.file:
                self.files[one.file].said = ON
        self._replace_older()

    def add_copy(self, letter: str) -> None:
        if (copy := self.copies.get(letter)) and copy.state in (ON, OFF, PERSONAL):
            return
        self.copies[letter] = Text(letter, state=OFF if self._bytes_are_off(letter) else ON, since=(self.step, 1))

    def _bytes_are_off(self, letter: str) -> bool:
        states = {one.state for one in self.texts() if one.letter == letter and one.listed}
        return states == {OFF}

    def call_personal(self, letter: str) -> None:
        self.take(self.copies[letter], PERSONAL)
        self.copies[letter].state = PERSONAL
        self.personal.add(letter)
        self.knowledge.pop(letter, None)

    def call_knowledge(self, letter: str) -> None:
        self.copies[letter] = Text(letter)
        self.personal.discard(letter)
        self.knowledge[letter] = self.step
        for file in self.files.values():
            let_in = {one.letter for one in file.versions if one.state != KEPT_OUT}
            if file.said == PERSONAL and letter in let_in and self.personal.isdisjoint(let_in):
                file.said = BACK
        if back := "".join(name for name, file in self.files.items() if file.said == BACK):
            self.settle(back, start=True)

    def settle(self, names: str = "", *, start: bool = False) -> None:
        """A pick of the file as it is, or a start. A start takes no bytes into use that the person deleted since."""
        start, names = start or not names, names or FILES
        for file in map(self.files.__getitem__, names):
            last = file.versions[-1] if file.versions else None
            if start and last and self._deleted_since(last):
                continue
            if last and last.letter not in self.personal and (file.said == BACK or last.state == KEPT_OUT):
                file.versions.pop()
                back = file.said == BACK
                file.said = ON if back else file.said
                self._arrive(file, last)
                if back and last.state == OFF:  # turned off with its bytes, after it was let in again
                    file.said, last.foreign = OFF, False
        self._replace_older(names)

    def _deleted_since(self, last: Text) -> bool:
        gone = [one for one in self.texts() if one.letter == last.letter and one.state == DELETED]
        return any(one.since[0] > last.since[0] for one in gone)

    def _replace_older(self, names: str = FILES) -> None:
        for file in map(self.files.__getitem__, names):
            for one in file.versions if file.chosen else ():
                if one.state == ON and one is not file.newest():
                    one.state, one.since = OFF, (self.step, 1)

    def pick(self, name: str, letter: str, *, lost: bool = False) -> None:
        file = self.files[name]
        if not file.versions or letter != file.versions[-1].letter or lost:
            self._arrive(file, Text(letter, name))
        self.settle(name)

    def _arrive(self, file: File, text: Text) -> None:
        letters = {one.letter for one in file.versions if one.state != KEPT_OUT}
        if file.said in (DELETED, PERSONAL):
            later = any(self.knowledge.get(one, 0) > file.away for one in {*letters, text.letter})
            if later and self.personal.isdisjoint(letters):
                file.said = ON
        if file.said == DELETED and self.personal & {*letters, text.letter}:
            file.said = PERSONAL
        own = file.chosen and any(one.listed and one.letter == text.letter for one in file.versions)
        text.since = (self.step, 1)
        if file.said in (DELETED, PERSONAL):
            text.state = file.said
        elif text.letter in self.personal:
            text.state = KEPT_OUT
        elif file.said == OFF or (not own and self._bytes_are_off(text.letter)):
            text.state, text.foreign = OFF, file.said != OFF
        else:
            file.said = ON
            self._use(text)
        file.versions.append(text)


class World:
    """The same steps in a running Sai with a fake Google Drive."""

    def __init__(self, server: Any, drive: FakeDrive, patch: pytest.MonkeyPatch, clock: Any, ledgers: Any) -> None:
        (self.core, self.base), self.drive, self.patch, self.clock, self.ledgers = server, drive, patch, clock, ledgers
        self.count = 0

    def begin(self) -> None:
        self.count += 1
        self.rule = Rule()
        self.letter = dict.fromkeys(FILES, "A")
        self.versions: dict[str, list[str]] = {name: [] for name in FILES}
        self.copies: dict[str, list[str]] = {}
        self.before = self.live()

    def live(self) -> set[str]:
        return in_use(self.core) - self.core.library.all_taken_away()

    def text(self, letter: str) -> str:
        return f"第{self.count}份藍鯨定價，寫法{letter}。\n先列成本，再列客人。\n"

    def add(self, letter: str) -> tuple[str, str]:
        name = f"{letter}{self.count}-{self.clock.seconds}.txt"
        cid, items = add(self.base, {name: self.text(letter)})
        self.copies.setdefault(letter, []).append(sid_of(items[name]))
        return cid, name

    def confirm(self, letter: str, route: str) -> None:
        cid, name = self.add(letter)
        status, body = post(self.base, f"/v1/collections/{cid}/confirm", {"routes": {name: route}})
        assert status == 200, body
        if route == "knowledge":
            assert post(self.base, f"/v1/collections/{cid}/activate", {})[0] == 200

    def drive_id(self, name: str) -> str:
        return f"1Sequence{name}{self.count:05d}Abcdefghij"

    def put(self, name: str) -> str:
        text = self.text(self.letter[name]).encode()
        self.drive.add(self.drive_id(name), "text/plain", text, name=f"藍鯨{name}{self.count}.txt")
        return self.drive_id(name)

    def pick(self, name: str) -> None:
        got = pick(self.base, self.put(name))
        if got["status"] != "UNCHANGED":
            self.versions[name].append(f"source.ingest.{got['run_id']}")

    def stop_a_pick(self, name: str) -> None:
        file_id = self.put(name)
        with self.patch.context() as stopped:
            stopped.setattr(gdrive, "keep_choice", None)
            assert post(self.base, "/v1/connectors/gdrive/import", {"file_id": file_id})[0] >= 500
        imports = http("GET", f"{self.base}/v1/connectors/gdrive/status")[1]["imports"]
        sid = f"source.ingest.{next(one for one in imports if one['external_id'] == file_id)['run_id']}"
        if sid not in self.versions[name]:
            self.versions[name].append(sid)
        self.start()

    def press(self, sid: str, state: str) -> int:
        run = sid.removeprefix("source.ingest.")
        path, body = {
            ON: (f"/v1/knowledge/{run}/activate", {}),
            OFF: (f"/v1/library/sources/{sid}/deactivate", {}),
            DELETED: (f"/v1/library/sources/{sid}/delete", {"confirm": True}),
        }[state]
        return int(post(self.base, path, body)[0])

    def fail_a_press(self, sid: str, state: str, written: int) -> None:
        """The disk is full after some rows. Sai starts again, and the person presses once more."""
        real, rows = self.core.library._append, iter(range(written))

        def full(*args: Any, **kw: Any) -> Any:
            if next(rows, None) is None:
                raise OSError("disk full")
            return real(*args, **kw)

        with self.patch.context() as disk:
            disk.setattr(self.core.library, "_append", full)
            self.press(sid, state)
        self.start()

    def sids(self, one: Text) -> list[str]:
        """The sources that show the button the person presses. After Personal and then Knowledge, Sai can list two copies
        from the computer that it does not tie to each other, so the person presses it on each."""
        if one.file:
            return [self.versions[one.file][self.rule.files[one.file].versions.index(one)]]
        off = self.core.library.off_ids()
        shown = [sid for sid in self.copies[one.letter] if self.core.library._visible(sid)]
        return [sid for sid in reversed(shown) if (sid in off) is (one.state == OFF)]

    def named(self, name: str) -> Text:
        """`F` is the version of that file that may be in use, `F1` its first one, and `A` the copy with that content."""
        if name in self.rule.copies:
            return self.rule.copies[name]
        file = self.rule.files[name[0]]
        one = file.versions[int(name[1:]) - 1] if name[1:] else file.newest()
        assert one is not None
        return one

    def do(self, step: str) -> None:
        self.clock.seconds += 2
        self.rule.step += 1
        what, *names = step.split()
        name = names[0] if names else ""
        if what == "change":
            self.letter[name] = names[1]
        elif what == "pick":
            self.pick(name)
            self.rule.pick(name, self.letter[name])
        elif what == "lose":
            (self.ledgers / f"{self.drive_id(name)}.import.json").unlink(missing_ok=True)
            self.pick(name)
            self.rule.pick(name, self.letter[name], lost=True)
        elif what == "stop":
            self.stop_a_pick(name)
            self.rule.pick(name, self.letter[name])
            self.rule.settle()
        elif what == "restart":
            self.start()
            self.rule.settle()
        elif what == "add":
            self.add(name)
            self.rule.add_copy(name)
        elif what in (PERSONAL, "knowledge"):
            self.confirm(name, what)
            (self.rule.call_personal if what == PERSONAL else self.rule.call_knowledge)(name)
        else:
            one = self.named(name)
            sid = self.sids(one)[0]
            if len(names) > 1:
                self.fail_a_press(sid, what, int(names[1]))
                if what == DELETED and int(names[1]):  # the first row is the whole delete
                    self.rule.take(one, what)
                self.rule.settle()
            assert self.press(sid, what) == 200, step
            while not one.file and (left := self.sids(one)):
                assert self.press(left[0], what) == 200, step
            self.rule.turn_on(one) if what == ON else self.rule.take(one, what)

    def buttons(self) -> list[str]:
        """What a person can do now. Of a file they once took away, the list shows the version that may be in use, and
        newer ones that are off for the bytes of another file."""
        out = [f"pick {name}" for name in FILES for _ in range(4)] + ["restart", "restart"]
        out += [f"{what} {name}" for what in ("lose", "stop") for name in FILES if self.rule.files[name].versions]
        out += [f"change {name} {letter}" for name in FILES for letter in LETTERS]
        out += [f"add {letter}" for letter in LETTERS]
        out += [f"knowledge {letter}" for letter in sorted(self.rule.personal) for _ in range(4)]
        out += [f"knowledge {letter}" for letter, one in self.rule.copies.items() if one.state == ON for _ in range(2)]
        for one in self.rule.texts():
            file = self.rule.files.get(one.file)
            if not one.listed or (file and file.chosen and not one.foreign and one is not file.newest()):
                continue
            name = one.letter
            if one.file:
                name = f"{one.file}{self.rule.files[one.file].versions.index(one) + 1}"
            else:
                out.append(f"personal {name}")
            if one.state == OFF:
                out += [f"on {name}"] * 3 + [f"deleted {name}"]
            else:
                out += [f"off {name}", f"off {name}", f"deleted {name}"]
                out += [f"{what} {name} {rows}" for what in (OFF, DELETED) for rows in range(2)]
        return out

    def start(self) -> None:
        finish_withdrawals(self.core)
        start_again(self.core)

    def check(self, done: list[str]) -> None:
        library = self.core.library
        live = self.live() - self.before
        assert reachable(self.core) - self.before == live, done
        for name, file in self.rule.files.items():
            used = [sid in live for sid in self.versions[name]]
            assert used == [one.state == ON for one in file.versions], (
                done,
                name,
                [one.state for one in file.versions],
            )
        copies = {letter for letter, sids in self.copies.items() if live.intersection(sids)}
        assert copies == {letter for letter, one in self.rule.copies.items() if one.state == ON}, done
        listed = {row["id"] for row in library.list_sources()}
        for sid in live:
            shown = {one for one in library.document_ids(sid) if library._text(one) == library._text(sid)}
            assert shown & listed, (done, sid, "in use and on no list")


@pytest.fixture
def world(server: Any, drive: FakeDrive, monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> World:
    class Clock(datetime):
        """Stamps hold whole seconds and order the choices, so each step gets its own."""

        seconds = 0

        @classmethod
        def now(cls, tz: Any = None) -> Clock:
            return super().now(tz) + timedelta(seconds=cls.seconds)

    for module in (library_module, collection, pipeline):
        monkeypatch.setattr(module, "datetime", Clock)
    return World(server, drive, monkeypatch, Clock, tmp_path / "gdrive")


NAMED = {
    "an earlier Knowledge, then Personal and a start": (
        "pick F, add B, change F B, pick F, knowledge B, add A, personal A, restart, pick F, change F C, pick F"
    ),
    "an earlier Knowledge for the bytes that come next": (
        "add C, knowledge C, add A, pick F, personal A, change F C, pick F, restart"
    ),
    "a Knowledge that leaves another version Personal": (
        "add A, pick F, change F B, pick F, personal A, knowledge B, restart, pick F, knowledge A, restart"
    ),
    "Personal reaches a file through another one": (
        "add A, knowledge A, pick F, pick G, change G B, pick G, add B, personal B, restart, pick F, knowledge A, pick F"
    ),
    "a change after turning on again": "pick F, off F, change F B, pick F, on F, change F C, pick F, restart",
    "turned on before the change": "pick F, off F, on F, change F B, pick F, change F C, pick F, restart",
    "old bytes from the computer": "pick F, off F, change F B, pick F, on F, add A, restart, add A",
    "old bytes before turning on": "pick F, off F, change F B, pick F, add A, on F, restart",
    "a deleted file with a lost ledger": "pick F, deleted F, change F B, lose F, restart",
    "a deleted file after a pick that stops": "pick F, deleted F, change F B, stop F, change F C, pick F",
    "Knowledge ends an inherited Personal": (
        "add A, pick F, personal A, change F B, pick F, knowledge A, pick F, change F C, pick F, restart"
    ),
    "Personal reaches a second version": "add A, pick F, change F B, pick F, personal A, knowledge A, restart, pick F",
    "deleted, then other bytes and the first again": (
        "pick F, deleted F, change F B, pick F, change F A, pick F, restart"
    ),
    "the first bytes again": "pick F, off F, on F, change F B, pick F, change F A, pick F, add A, restart",
    "never taken away": "pick F, change F B, pick F, change F C, pick F, add A, restart",
    "a copy the person turned on": (
        "add A, pick F, off F, change F B, pick F, on F, on A, change F C, pick F, restart"
    ),
    "a deleted file whose bytes come back from the computer": "pick F, deleted F, add A, personal A, knowledge A, restart",
    "the bytes of a file that is off": (
        "add B, off B, pick F, change F B, pick F, restart, change F C, pick F, restart, on B, off F"
    ),
    "a first version with the bytes of a file that is off": "add A, off A, pick F, change F B, pick F, restart, on F1",
    "the bytes of a Personal file": (
        "add B, personal B, pick F, change F B, pick F, restart, change F C, pick F, restart"
    ),
    "the bytes of a Personal file, then Knowledge": "add B, personal B, pick F, change F B, pick F, knowledge B, restart",
    "the bytes of a deleted file": "add B, deleted B, pick F, change F B, pick F, restart, change F C, pick F",
    "other bytes that are off, for a file turned on again": (
        "add B, off B, pick F, off F, on F, change F B, pick F, restart, change F C, pick F"
    ),
    "other bytes that are off, after a pick that stops": "add B, off B, pick F, off F, on F, change F B, stop F, restart",
    "other bytes that are off, turned on": "add B, off B, pick F, off F, on F, change F B, pick F, on F2, restart, off F",
    "other bytes that are off, turned on at the other file": (
        "pick G, off G, change F B, pick F, off F, on F, change F A, pick F, on G, restart"
    ),
    "a second file that went along": "pick F, pick G, change G B, pick G, off G, on G, restart, off F, on G",
    "a second file that was off before": "pick F, off F, pick G, change G B, pick G, off G, on G, restart",
    "a second file that came in off": "pick G, off G1, pick F, change G B, add B, pick G, off B, on B, restart, on F",
    "a second file, from the page of the copy": "add A, pick F, pick G, change G B, pick G, off A, on G, restart",
    "a delete whose second row fails": "add A, pick F, change F B, pick F, pick G, deleted A 1, restart",
    "a delete of a copy tied to a replaced version, whose second row fails": (
        "pick F, off F, change F B, pick F, change F C, add C, pick F, deleted C 1, change G A, pick G"
    ),
}


def run(world: World, name: str, steps: list[str]) -> None:
    world.begin()
    for n, step in enumerate(steps, 1):
        world.do(step)
        world.check([name, *steps[:n]])


def test_each_named_order_of_choices_leaves_in_use_what_the_rule_allows(world: World) -> None:
    for name, steps in NAMED.items():
        run(world, name, steps.split(", "))


@pytest.mark.parametrize("taken", ["pick F, deleted F", "add A, pick F, personal A"], ids=["deleted", "personal"])
def test_a_choice_that_a_new_version_takes_over_is_no_later_choice_about_the_persons_own_file(
    world: World, taken: str
) -> None:
    world.begin()
    for step in taken.split(", "):
        world.do(step)
    world.clock.seconds += 2
    with world.patch.context() as held:
        held.setattr(collections, "promote_bundle", locked)
        world.add("B")
    for step in ("change F B", "pick F", "restart", "restart"):
        world.do(step)
    assert world.live() - world.before == set(world.copies["B"])


def test_a_copy_called_knowledge_comes_in_after_a_stop_although_the_drive_file_with_its_bytes_became_personal(
    world: World,
) -> None:
    world.begin()
    for step in ("add B", "knowledge B", "add A", "pick F", "change F B", "pick F"):
        world.do(step)
    with world.patch.context() as held:
        held.setattr(collections, "promote_bundle", locked)
        world.add("B")
    for step in ("personal A", "restart", "restart"):
        world.do(step)
        world.check([step])
    assert world.live() - world.before == set(world.copies["B"])


def locked(*_args: Any, **_kw: Any) -> None:
    raise OSError("another program holds the file")


#: The ticket ran 600.
ROUNDS = 4


def test_a_random_order_of_choices_leaves_in_use_what_the_rule_allows(world: World) -> None:
    chance = random.Random(744)
    for _ in range(ROUNDS):
        world.begin()
        done: list[str] = []
        for _step in range(13):
            done.append(chance.choice(world.buttons()))
            world.do(done[-1])
            world.check([", ".join(done)])
        world.do("restart")
        world.check([", ".join([*done, "restart"])])
