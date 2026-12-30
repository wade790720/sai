"""Files from the computer with several versions, and other files with the same content (ADR-155). After any order of
imports, choices and restarts, exactly the texts are in use that the rule allows: of a file the person once took away,
the newest version only, and a file they never touched stays in use."""

from __future__ import annotations

import random

import pytest

from sai.knowledge.models import KnowledgeScope, KnowledgeScopeKind
from sai.runtime.routes.collections import _promote
from tests.knowledge.test_intake_collection import post
from tests.knowledge.test_sai725_sai_uses_it import add, server, sid_of
from tests.knowledge.test_sai725_taken_away import drive, reachable
from tests.knowledge.test_sai744_choice_sequences import (
    DELETED,
    FILES,
    KEPT_OUT,
    LETTERS,
    OFF,
    ON,
    PERSONAL,
    File,
    Rule,
    Text,
    World,
    world,
)
from tests.knowledge.test_sai_718_unreadable_collection_file import _path

__all__ = ["drive", "server", "world"]

A, B, C = "甲案先列成本。\n", "乙案先列客人。\n", "丙案先列時間。\n"


def put(world: World, path: str, text: str) -> tuple[str, str]:
    """(the collection, the source) of one file that comes in under this path, as from a chosen folder."""
    world.clock.seconds += 2
    cid, items = add(world.base, {path: text})
    return cid, sid_of(next(iter(items.values())))


def call(world: World, cid: str, route: str) -> None:
    world.clock.seconds += 2
    (path,) = (item["path"] for item in world.core.collections.get(cid, world.core.workspace_id)["items"])
    assert post(world.base, f"/v1/collections/{cid}/confirm", {"routes": {path: route}})[0] == 200
    if route == "knowledge":
        assert post(world.base, f"/v1/collections/{cid}/activate", {})[0] == 200


def press(world: World, sid: str, state: str) -> None:
    world.clock.seconds += 2
    assert world.press(sid, state) == 200


@pytest.mark.parametrize("restart", [False, True])
def test_bytes_called_personal_stay_out_after_the_record_of_the_choice_broke(world: World, restart: bool) -> None:
    cid, _first = put(world, "夾/一.txt", A)
    call(world, cid, "personal")
    _path(world.core, cid).write_bytes(b"\0" * 9)
    world.start()
    _cid, _again = put(world, "二.txt", A)
    _cid, other = put(world, "三.txt", B)
    if restart:
        world.start()
    assert reachable(world.core) == {other}


def test_a_choice_of_knowledge_ends_a_personal_whose_record_broke(world: World) -> None:
    cid, _first = put(world, "夾/一.txt", A)
    call(world, cid, "personal")
    _path(world.core, cid).write_bytes(b"\0" * 9)
    world.start()
    cid, again = put(world, "二.txt", A)
    call(world, cid, "knowledge")
    assert again in reachable(world.core)
    world.start()
    assert again in reachable(world.core)


def test_another_version_that_left_with_a_personal_one_is_not_personal_itself(world: World) -> None:
    put(world, "夾/一.txt", A)
    cid, _second = put(world, "夾/一.txt", B)
    call(world, cid, "personal")
    _path(world.core, cid).write_bytes(b"\0" * 9)
    world.start()
    _cid, first_again = put(world, "二.txt", A)
    _cid, second_again = put(world, "三.txt", B)
    assert reachable(world.core) == {first_again}, second_again


@pytest.mark.parametrize("where", ["drive", "computer"])
def test_a_file_edited_to_the_content_of_one_that_is_off_stays_off(world: World, where: str) -> None:
    world.begin()
    if where == "drive":
        world.do("pick F")
        off = world.versions["F"][0]
        text = world.text("A")
    else:
        text = A
        _cid, off = put(world, "別處/原稿.txt", text)
    press(world, off, OFF)
    _cid, first = put(world, "夾/一.txt", B)
    _cid, second = put(world, "夾/一.txt", text)
    listed = {row["id"] for row in world.core.library.list_sources()}
    assert reachable(world.core) == {first} and {first, second} & listed
    assert first in listed, "in use and on no list"
    world.start()
    assert reachable(world.core) == {first}
    _cid, third = put(world, "夾/一.txt", C)
    assert third in reachable(world.core) and second not in reachable(world.core)


def test_an_edited_file_stays_in_use_when_the_same_content_is_in_use_too(world: World) -> None:
    world.begin()
    world.do("pick F")
    press(world, world.versions["F"][0], OFF)
    _cid, copy = put(world, "別處/原稿.txt", world.text("A"))
    press(world, copy, ON)
    put(world, "夾/一.txt", B)
    _cid, second = put(world, "夾/一.txt", world.text("A"))
    assert second in reachable(world.core)


@pytest.mark.parametrize("pressed", [0, -1], ids=["the first version", "the newest version"])
def test_only_the_newest_version_is_used_after_the_file_was_off(world: World, pressed: int) -> None:
    sids = [put(world, "夾/一.txt", text)[1] for text in (A, B)]
    _cid, other = put(world, "夾/別的.txt", C)
    press(world, sids[pressed], OFF)
    assert reachable(world.core) == {other}
    press(world, sids[pressed], ON)
    assert reachable(world.core) == {other, sids[-1]}
    world.start()
    assert reachable(world.core) == {other, sids[-1]}
    _cid, third = put(world, "夾/一.txt", "丁案先列地點。\n")
    assert reachable(world.core) == {other, third}
    _cid, old_bytes = put(world, "別處/舊的.txt", A)
    assert old_bytes not in reachable(world.core)


def test_the_next_start_takes_out_the_old_versions_that_an_earlier_sai_turned_on_again(world: World) -> None:
    sids = [put(world, "夾/一.txt", text)[1] for text in (A, B)]
    press(world, sids[0], OFF)
    world.core.library.set_off(sids, False)
    scope = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=world.core.workspace_id)
    for sid in sids:
        _promote(world.core, sid.removeprefix("source.ingest."), scope)
    world.core.knowledge.reload()
    assert reachable(world.core) == {*sids}
    world.start()
    assert reachable(world.core) == {sids[-1]}


def test_a_file_with_several_versions_that_was_never_taken_away_stays_as_it_is(world: World) -> None:
    sids = [put(world, "夾/一.txt", text)[1] for text in (A, B, C)]
    _cid, copy = put(world, "別處/舊的.txt", A)
    world.start()
    assert reachable(world.core) == {*sids, copy}


@pytest.mark.parametrize("what", [DELETED, OFF])
@pytest.mark.parametrize("which", [0, -1])
@pytest.mark.parametrize("paths", [("一.txt", "一.txt"), ("夾/一.txt", "別處/二.txt")], ids=["loose", "folders"])
def test_two_files_with_one_content_leave_together_after_personal_and_then_knowledge(
    world: World, what: str, which: int, paths: tuple[str, str]
) -> None:
    put(world, paths[0], A)
    cid, _sid = put(world, paths[1], A)
    call(world, cid, "personal")
    cid, last = put(world, paths[1], A)
    call(world, cid, "knowledge")
    world.start()
    used = sorted(reachable(world.core))
    assert last in used and len(used) > 1
    press(world, used[which], what)
    assert not reachable(world.core)
    world.start()
    assert not reachable(world.core)


def test_a_file_under_another_path_that_went_off_with_this_one_comes_back_with_it(world: World) -> None:
    """The person never touched the second file, and the Library has no row for it."""
    put(world, "夾/一.txt", A)
    _cid, copy = put(world, "別處/一.txt", A)
    _cid, newest = put(world, "夾/一.txt", B)
    press(world, newest, OFF)
    assert not reachable(world.core)
    press(world, newest, ON)
    assert reachable(world.core) == {newest, copy}
    world.start()
    assert reachable(world.core) == {newest, copy}


@pytest.mark.parametrize("copies", [1, 2])
def test_the_file_that_the_person_turned_off_itself_does_not_come_back_with_another_one(
    world: World, copies: int
) -> None:
    put(world, "夾/一.txt", A)
    old = [put(world, f"別處{n}/一.txt", A)[1] for n in range(copies)]
    _cid, newest = put(world, "夾/一.txt", B)
    press(world, old[-1], OFF)
    press(world, newest, ON)
    assert reachable(world.core) == {newest}
    press(world, newest, OFF)
    press(world, newest, ON)
    assert reachable(world.core) == {newest}, "it was off before"
    world.start()
    assert reachable(world.core) == {newest}


@pytest.mark.parametrize("pressed", ["file", "copy"])
def test_a_choice_on_either_of_two_files_and_back_leaves_both_in_use(world: World, pressed: str) -> None:
    first = put(world, "夾/一.txt", A)[1]
    _cid, copy = put(world, "別處/一.txt", A)
    sid = first if pressed == "file" else copy
    press(world, sid, OFF)
    press(world, sid, ON)
    assert reachable(world.core) == {first, copy}


def test_a_deleted_drive_file_takes_only_the_version_with_its_bytes_along(world: World) -> None:
    """The Drive file is off, and an edit gave a file from the computer its content. That edit was never in use."""
    world.begin()
    world.do("pick F")
    press(world, world.versions["F"][0], OFF)
    _cid, first = put(world, "夾/一.txt", B)
    _cid, second = put(world, "夾/一.txt", world.text("A"))
    press(world, world.versions["F"][0], DELETED)
    assert reachable(world.core) == {first}
    assert world.core.library.taken_away([first, second]) == {second}
    world.start()
    assert reachable(world.core) == {first}
    _cid, third = put(world, "夾/一.txt", C)
    assert third in reachable(world.core)


PATHS = "PQ"


class PathRule(Rule):
    """`Rule` with files from the computer that have versions. Each file is in `files` too, under its path and a
    number: a path starts a new file when all its versions are gone."""

    def __init__(self) -> None:
        super().__init__()
        self.replaced: set[int] = set()
        self.withdrawn_for: dict[int, str] = {}
        self.kept: list[Text] = []  # an id is of one Text only while that Text exists
        self.presses: dict[int, Text] = {}

    @staticmethod
    def ours(one: Text) -> bool:
        return one.file[:1] not in FILES if one.file else True

    def paths(self) -> list[File]:
        return [file for name, file in self.files.items() if name not in FILES]

    def document(self, pressed: Text) -> list[Text]:
        """A version from the computer that is off only for the bytes of another file does not take its file along. One
        that waits for the next start after Personal and then Knowledge is in the document too."""
        found = [pressed]
        for one in found:
            alone = one is not pressed and one.foreign and one.file and self.ours(one)
            found += [
                other
                for other in self.texts()
                if (other.listed or (other.state == KEPT_OUT and other.letter not in self.personal))
                and other not in found
                and (other.letter == one.letter or (not alone and one.file and other.file == one.file))
            ]
        return found

    def take(self, pressed: Text, state: str) -> None:
        document = self.document(pressed)
        self.presses[self.step] = pressed
        stay = [
            one
            for one in document
            if state == PERSONAL and self.ours(one) and one.letter in self.knowledge.keys() - {pressed.letter}
        ]
        keep = {id(one): (one.state, one.since, one.pressed, one.foreign) for one in stay}
        super().take(pressed, state)
        for one in stay:
            one.state, one.since, one.pressed, one.foreign = keep[id(one)]
        for one in document:
            if one not in stay:
                self.withdrawn_for[id(one)] = state
                self.kept.append(one)
                self.replaced.discard(id(one))
                if state == PERSONAL and one.file and self.ours(one):
                    one.state = PERSONAL

    def turn_on(self, pressed: Text) -> None:
        document = self.document(pressed)
        files = [self.files[name] for name in {one.file for one in document} - {""}]
        back = [one for one in document if one.state == OFF]
        went: list[tuple[Text, list[Text]]] = []
        for file in (file for file in files if self.taken(file)):
            last = file.newest()
            assert last is not None
            older = [one for one in file.versions[: file.versions.index(last)] if one.listed]
            old = {one.letter for one in older} - {last.letter}
            newest = [one for other in files if other.chosen and (one := other.newest()) and not self.ours(one)]
            along = [one for one in newest if one.pressed and one.since[1] and one.since[0] > file.used]
            if file in self.paths():
                along = [
                    one
                    for one in document
                    if one.state == OFF and one.pressed and one.since[1] and one.since[0] > file.used
                    if (first := self.presses.get(one.since[0]))  # none: a newer version took its place
                    and (first in file.versions or first.letter != one.letter)
                ]
            copies = [one for one in document if self.ours(one) and one.letter == pressed.letter]
            mine = [pressed, *(copies if self.ours(pressed) else ())]
            back = [one for one in back if one not in older and (one.letter not in old or one in (*mine, last, *along))]
            went.append((last, [one for one in along if one.letter in old and one not in (*mine, last)]))
        for last, along in went:
            if last.state == OFF and last not in back:
                back = [one for one in back if one not in along]
        for one in back:
            self._use(one)
            self.replaced.discard(id(one))
            if one.file:
                self.files[one.file].said = ON
        self._replace_older()

    def taken(self, file: File) -> bool:
        """Of a file from the computer only the versions that are still there tell it."""
        if file not in self.paths():
            return file.chosen
        return any(id(one) in self.withdrawn_for for one in file.versions if one.listed)

    def _replace_older(self, names: str = FILES) -> None:
        super()._replace_older(names)
        for file in self.paths():
            for one in file.versions if self.taken(file) else ():
                if one.state == ON and one is not file.newest():
                    one.state, one.since = OFF, (self.step, 1)
                    self.replaced.add(id(one))

    def settle(self, names: str = "") -> None:
        if not names:
            for file in self.paths():
                for one in file.versions:
                    self._come_back(file, one)
        super().settle(names)

    def _come_back(self, file: File, one: Text) -> None:
        """What was Personal and is Knowledge since comes in at the next start."""
        known = self.knowledge.get(one.letter, 0)
        if one.state not in (PERSONAL, KEPT_OUT) or known <= one.since[0] or one.letter in self.personal:
            return
        if not any(
            other.letter == one.letter
            and other.state == DELETED
            and self.withdrawn_for.get(id(other)) == DELETED
            and other.since[0] > known
            for other in self.texts()
        ):
            self.come_in(file, one)

    def add_copy(self, letter: str) -> None:
        """A copy joins the document of the first file with its content, and stays off when nothing in it is in use."""
        before = self.copies.get(letter)
        joined = next((f for f in self.paths() if any(v.listed and v.letter == letter for v in f.versions)), None)
        super().add_copy(letter)
        if before and before.state == OFF and not self._bytes_are_off(letter):
            self.copies[letter] = Text(letter, since=(self.step, 1))
        if joined and self.copies[letter] is not before:
            copies = [one for v in joined.versions if v.letter != letter and (one := self.copies.get(v.letter))]
            if not any(one.state == ON for one in [*joined.versions, *copies]):
                self.copies[letter].state = OFF

    def come_in(self, file: File, text: Text) -> None:
        before = file.versions[: file.versions.index(text)]
        said = next((one for one in reversed(before) if one.listed and not one.foreign), None)
        file_off = said is not None and said.state == OFF and id(said) not in self.replaced
        own = self.taken(file) and any(one.listed and one.letter == text.letter for one in before)
        text.since, text.foreign, text.state = (self.step, 1), False, KEPT_OUT
        if text.letter in self.personal:
            return
        if file_off or (not own and self._bytes_are_off(text.letter)):
            text.state, text.foreign = OFF, not file_off
        else:
            self._use(text)
        self._replace_older()


class PathWorld(World):
    """`World` with files that come in again under one path, and every press is on one source only."""

    rule: PathRule

    def begin(self) -> None:
        super().begin()
        self.rule = PathRule()

    def bring(self, path: str, letter: str) -> None:
        name = f"{path}{self.count}/檔.txt"
        _cid, items = add(self.base, {name: self.text(letter)})
        (item,) = items.values()
        sid = sid_of(item)
        if item.get("same_bytes_as"):
            self.copies.setdefault(letter, []).append(sid)
            self.rule.add_copy(letter)
            return
        before = item.get("revision_of")
        file = next((one for one, sids in self.versions.items() if before in sids), "")
        if not file:
            file = f"{path}{len(self.rule.paths())}"
            self.rule.files[file], self.versions[file] = File(), []
        text = Text(letter, file)
        self.versions[file].append(sid)
        self.rule.files[file].versions.append(text)
        self.rule.come_in(self.rule.files[file], text)

    def named(self, name: str) -> Text:
        file, _, number = name.partition(".")
        return self.rule.files[file].versions[int(number) - 1] if number else super().named(name)

    def do(self, step: str) -> None:
        what, *names = step.split()
        if what == "put":
            self.clock.seconds += 2
            self.rule.step += 1
            self.bring(*names)
        elif what in (ON, OFF, DELETED):
            self.clock.seconds += 2
            self.rule.step += 1
            one = self.named(names[0])
            assert self.press(self.sids(one)[0], what) == 200, step
            self.rule.turn_on(one) if what == ON else self.rule.take(one, what)
        else:
            super().do(step)

    def buttons(self) -> list[str]:
        out = [f"put {path} {letter}" for path in PATHS for letter in LETTERS for _ in range(2)]
        out += [f"add {letter}" for letter in LETTERS] + ["pick F", "pick F", "restart", "restart"]
        out += [f"change F {letter}" for letter in LETTERS]
        out += [f"knowledge {letter}" for letter in sorted(self.rule.personal) for _ in range(4)]
        out += [f"knowledge {letter}" for letter, one in self.rule.copies.items() if one.state == ON]
        out += [f"personal {letter}" for letter, one in self.rule.copies.items() if one.listed]
        for one in self.rule.texts():
            file = self.rule.files.get(one.file)
            if not one.listed or (file and not one.foreign and one is not file.newest()):
                continue
            name = one.letter
            if file:
                number = file.versions.index(one) + 1
                name = f"{one.file}.{number}" if self.rule.ours(one) else f"{one.file}{number}"
            out += [f"on {name}"] * 3 if one.state == OFF else [f"off {name}"] * 2
            out.append(f"deleted {name}")
        return out

    def check(self, done: list[str]) -> None:
        library = self.core.library
        live = self.live() - self.before
        assert reachable(self.core) - self.before == live, done
        for name, file in self.rule.files.items():
            used = [sid in live for sid in self.versions[name]]
            states = [one.state for one in file.versions]
            assert used == [state == ON for state in states], (done, name, states)
        copies = {letter for letter, sids in self.copies.items() if live.intersection(sids)}
        assert copies == {letter for letter, one in self.rule.copies.items() if one.state == ON}, done
        late = {row["source_id"] for row in library._stored_rows() if row.get("reason") == "arrived_off"}
        for sids in self.copies.values() if done[-1].endswith("restart") else ():  # a start lets the kept ones in
            together = {sid in live for sid in sids if library._visible(sid) and sid not in late}
            assert len(together) < 2, (done, "copies apart")
        listed = {row["id"]: row for row in library.list_sources()}
        for sid in live:
            shown = [listed[one] for one in library.document_ids(sid) if one in listed]
            assert any(row["active"] for row in shown), (done, sid, "in use and on no list")


@pytest.fixture
def paths(world: World) -> PathWorld:
    return PathWorld((world.core, world.base), world.drive, world.patch, world.clock, world.ledgers)


NAMED = {
    "turned off and on, then a change": "put P A, put P B, off P0.2, on P0.2, put P C, restart",
    "the first version again after it was on again": "put P A, off P0.1, on P0.1, put P B, put P A, restart",
    "old bytes under another path": "put P A, put P B, off P0.2, on P0.2, put Q A, restart, on A, put Q C",
    "the bytes of a Drive file that is off": "pick F, off F, put P B, put P A, restart, put P C, restart, on F",
    "a first version with the bytes of a file that is off": "pick F, off F, put P A, put P B, restart",
    "turned on at the file whose bytes it has": "pick F, off F, put P B, put P A, on P0.2, off P0.2, on P0.2, restart",
    "one version Personal, the other Knowledge": "put P A, add A, knowledge A, put P B, add B, personal B, put P C, restart",
    "Personal, then Knowledge": "put P A, put P B, add B, personal B, knowledge B, restart, knowledge A, restart, put P C",
    "deleted, then another file at the path": "put P A, put P B, deleted P0.2, put P A, put P C, restart",
    "a copy that left with the file": "put P A, add A, put P B, off P0.2, on P0.2, restart, on A, restart",
    "a file under another path that nobody touched": "put P A, put Q A, put P B, off P0.2, on P0.2, restart",
    "a version that came in while the file was off": "put P A, put Q A, put P B, off P0.2, put P C, on P0.3, restart",
    "old bytes that a Drive file in use has": "pick F, put Q A, off Q0.1, put Q B, put P B, on B, put P A, restart",
    "a copy whose own file stays off": "pick F, put Q B, put Q A, change F C, pick F, add C, add B, off Q0.2, on C",
    "a copy joins a file that is off": "put P B, off P0.1, pick F, put P A, restart, put Q A, restart",
    "a deleted Drive file whose bytes an edit has": "pick F, off F, put P B, put P A, deleted F1, restart, put P C, restart",
    "never taken away": "put P A, put P B, put Q A, put P C, put P A, restart",
}


def test_each_named_order_leaves_in_use_what_the_rule_allows(paths: PathWorld) -> None:
    for name, steps in NAMED.items():
        run(paths, name, steps.split(", "))


def run(world: PathWorld, name: str, steps: list[str]) -> None:
    world.begin()
    for n, step in enumerate(steps, 1):
        world.do(step)
        world.check([name, *steps[:n]])


#: The ticket ran 200 more, each with a seed of its own.
ROUNDS = 4


def test_a_random_order_leaves_in_use_what_the_rule_allows(paths: PathWorld) -> None:
    chance = random.Random(790)
    for _ in range(ROUNDS):
        paths.begin()
        done: list[str] = []
        for _step in range(13):
            done.append(chance.choice(paths.buttons()))
            paths.do(done[-1])
            paths.check([", ".join(done)])
        paths.do("restart")
        paths.check([", ".join([*done, "restart"])])
