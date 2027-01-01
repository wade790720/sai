"""Files from the computer with several versions, and other files with the same content (ADR-155). After any order of
imports, choices and restarts, exactly the texts are in use that the rule allows: of a file the person once took away,
the newest version only, and a file they never touched stays in use."""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Any

import pytest

from sai.knowledge.models import KnowledgeScope, KnowledgeScopeKind
from sai.runtime.routes.collections import _promote
from tests.knowledge.test_intake_collection import post
from tests.knowledge.test_sai725_sai_uses_it import add, server, sid_of
from tests.knowledge.test_sai725_taken_away import drive, reachable
from tests.knowledge.test_sai744_choice_sequences import (
    BACK,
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
    """They come back as the files they were (ADR-156)."""
    _cid, first = put(world, paths[0], A)
    cid, second = put(world, paths[1], A)
    call(world, cid, "personal")
    cid, _again = put(world, paths[1], A)
    call(world, cid, "knowledge")
    world.start()
    assert reachable(world.core) == {first, second}
    press(world, (first, second)[which], what)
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


def test_a_deleted_version_is_in_no_answer_when_a_later_one_comes_into_use(world: World) -> None:
    """The later one came in while its content was Personal, so the delete did not reach it."""
    cid, _first = put(world, "別處/一.txt", B)
    call(world, cid, "personal")
    _cid, old = put(world, "夾/一.txt", A)
    _cid, later = put(world, "夾/一.txt", B)
    press(world, old, DELETED)
    cid, _again = put(world, "再來/一.txt", B)
    call(world, cid, "knowledge")
    world.start()
    assert later in reachable(world.core) and old not in reachable(world.core)


def test_an_earlier_content_called_knowledge_at_its_own_path_is_the_newest_version(world: World) -> None:
    cid, first = put(world, "夾/一.txt", A)
    call(world, cid, "personal")
    _cid, second = put(world, "夾/一.txt", B)
    cid, _again = put(world, "夾/一.txt", A)
    call(world, cid, "knowledge")
    for _ in range(2):
        assert reachable(world.core) == {first}
        listed = {row["id"] for row in world.core.library.list_sources() if row["active"]}
        assert listed == {first}, second
        world.start()


PATHS = "PQ"


@dataclass(eq=False)
class Version(Text):
    """What came in under a path. `line`: the versions that Sai links share it. `copy`: another file had these bytes, so
    Sai linked it to that one, and only its path says that it is a version here."""

    line: str = ""
    copy: bool = False
    #: It came back with an import under a path of its own. Without other versions it is the file at that path.
    moved: bool = False


class PathRule(Rule):
    """`Rule` with files from the computer that have versions. Each path is in `files` too, with a number."""

    def __init__(self) -> None:
        super().__init__()
        self.replaced: set[int] = set()
        self.withdrawn_for: dict[int, str] = {}
        self.kept: list[Text] = []  # an id is of one Text only while that Text exists
        self.presses: dict[int, Text] = {}
        self.was_used: set[int] = set()
        self.deleted: dict[str, int] = {}  # the step of the last 刪除 of these bytes
        self.came: set[int] = set()  # in the Library at some time
        self.arrived: set[int] = set()  # off since they came in: that says nothing new about their file
        #: The file that a choice of Knowledge brings back under its old id.
        self.returned: Text | None = None
        #: The step of the last 停用 that took each content out, until something ends it (ADR-155 point 7).
        self.off: dict[str, int] = {}
        self.on: dict[str, int] = {}  # and of the last 重新啟用 of each file

    def _use(self, text: Text) -> None:
        super()._use(text)
        self.off.pop(text.letter, None)
        self.arrived.discard(id(text))
        self.was_used.add(id(text))
        self.kept.append(text)

    @staticmethod
    def ours(one: Text) -> bool:
        return one.file[:1] not in FILES if one.file else True

    def paths(self) -> list[File]:
        return [file for name, file in self.files.items() if name not in FILES]

    @staticmethod
    def linked(one: Text, other: Text) -> bool:
        """Whether Sai links the two as versions of one file."""
        return bool(one.file) and one.file == other.file and getattr(one, "line", "") == getattr(other, "line", "")

    def at_path(self, file: File) -> list[Text]:
        """The versions of the file that is at this path now."""

        def away(one: Text) -> bool:
            others = [other for other in file.versions if other is not one and self.linked(one, other)]
            others = [other for other in others if other.listed or id(other) in self.came]
            return isinstance(one, Version) and one.moved and not others

        return [one for one in file.versions if one.listed and not away(one)]

    def newest(self, file: File) -> Text | None:
        """The version that may be in use. A copy that repeats it is no newer one, and one that is off for the bytes of
        another file takes no place."""
        listed = self.at_path(file)

        def repeated() -> bool:
            return len(listed) > 1 and getattr(listed[-1], "copy", False) and listed[-1].letter == listed[-2].letter

        while repeated():
            listed.pop()
        while len(listed) > 1 and listed[-1].foreign:
            listed.pop()
        while repeated():
            listed.pop()
        return listed[-1] if listed else None

    def older(self, file: File) -> list[Text]:
        last, listed = self.newest(file), self.at_path(file)
        return listed[: listed.index(last)] if last else []

    def document(self, pressed: Text) -> list[Text]:
        """A version from the computer that is off only for the bytes of another file does not take its file along."""
        found = [pressed]
        for one in found:
            alone = one is not pressed and one.foreign and one.file and self.ours(one)
            found += [
                other
                for other in self.texts()
                if other.listed
                and other not in found
                and (other.letter == one.letter or (not alone and self.linked(one, other)))
            ]
        return found

    def deleted_with(self, pressed: Text) -> list[Text]:
        """The versions of this file and every copy of their content, a Drive file whole. Not the versions of another
        file from the computer that only the links between copies tie to this one."""
        file = self.files.get(pressed.file)
        own = [one for one in self.texts() if one is pressed or (file and one in self.at_path(file))]
        document = list(own)
        for version in own:
            document += [one for one in self.document(version) if one not in document]
        mine = {one.letter for one in own}
        drive = {one.file for one in document if one.file and not self.ours(one) and one.letter in mine}
        return [one for one in document if one in own or one.letter in mine or one.file in drive]

    def _held_off(self, text: Text) -> bool:
        """Whether a 停用 holds on this content, with no copy in use and no later 重新啟用 on the file that gets it."""
        same = [one for one in self.texts() if one.letter == text.letter and one is not text]
        press = self.off.get(text.letter)
        return press is not None and self.on.get(text.file, 0) <= press and not any(one.state == ON for one in same)

    def _bytes_are_off(self, letter: str) -> bool:
        return super()._bytes_are_off(letter) or self._held_off(Text(letter))

    def take(self, pressed: Text, state: str) -> None:
        document = self.document(pressed) if state != DELETED else self.deleted_with(pressed)
        if state == OFF:  # no newer version of another file that only a copy ties to this one (ADR-159)
            document = [one for one in document if one in self.deleted_with(pressed)]
        self.presses[self.step] = pressed
        stay = [
            one
            for one in document
            if state == PERSONAL and self.ours(one) and one.letter in self.knowledge.keys() - {pressed.letter}
        ]
        keep = {id(one): (one.state, one.since, one.pressed, one.foreign) for one in stay}
        with pytest.MonkeyPatch.context() as only:
            only.setattr(self, "document", lambda _pressed: document)
            super().take(pressed, state)
        for one in stay:
            one.state, one.since, one.pressed, one.foreign = keep[id(one)]
        for one in document:
            if one not in stay:
                if state == DELETED:
                    self.deleted[one.letter] = self.step
                self.withdrawn_for[id(one)] = state
                self.kept.append(one)
                self.arrived.discard(id(one))
                self.replaced.discard(id(one))
                if state == PERSONAL and self.ours(one):
                    one.state = PERSONAL
        listed = {one.letter for one in self.texts() if one.listed}
        if state == OFF:
            self.off.update({one.letter: self.step for one in document if one.pressed})
        elif state == DELETED:
            self.off = {letter: step for letter, step in self.off.items() if letter in listed}
        self._replace_older()

    def turn_on(self, pressed: Text) -> None:
        reach = self.deleted_with(pressed)  # no file that only a copy ties to this one (ADR-159)
        document = [one for one in self.document(pressed) if one in reach]
        files = [self.files[name] for name in {one.file for one in document} - {""}]
        back = [one for one in document if one.state == OFF]
        went: list[tuple[Text, list[Text]]] = []
        for file in (file for file in files if self.taken(file)):
            last = self.newest(file)
            if last is None:
                continue
            older = self.older(file)
            old = {one.letter for one in older} - {last.letter}
            newest = [one for other in files if other.chosen and (one := self.newest(other)) and not self.ours(one)]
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
            if last.state == OFF and last not in back and last in document:
                back = [one for one in back if one not in along]
        for one in back:
            self._use(one)
            self.replaced.discard(id(one))
            if one.file:
                self.files[one.file].said = ON
                self.on[one.file] = self.step
        self._replace_older()

    def taken(self, file: File) -> bool:
        """Of a file from the computer only the versions that are still there tell it."""
        if file not in self.paths():
            return file.chosen
        return any(id(one) in self.withdrawn_for for one in self.at_path(file))

    def _replace_older(self, names: str = FILES) -> None:
        super()._replace_older(names)
        for file in self.paths():
            for one in self.older(file) if self.taken(file) else ():
                if one.state == ON:
                    one.state, one.since = OFF, (self.step, 1)
                    self.replaced.add(id(one))
                    self.withdrawn_for.setdefault(id(one), OFF)
                    self.kept.append(one)

    def call_knowledge(self, letter: str) -> None:
        """What left as Personal comes back as the file it was, each version to the Library and the newest one to use.
        Bytes that were never in use come in as a new copy."""
        copy, returned = self.copies.get(letter), self.returned
        if any(one.letter == letter and one.state == PERSONAL for one in self.texts()):
            self.off.pop(letter, None)
        for file in self.paths():
            file.said = ON  # `Rule` reads this of a Drive file
        super().call_knowledge(letter)
        self._drive_back(letter)
        self.copies.pop(letter)
        if copy:
            self.copies[letter] = copy
        if isinstance(returned, Version):
            returned.moved = True
        gone = [one for one in self.texts() if self.ours(one) and one.state == PERSONAL]
        gone = [one for one in gone if one.letter == letter or self._ended(one)]
        back = [one for one in gone if id(one) in self.was_used]  # the others wait for the next start
        for one in back:
            one.state, one.since, one.foreign = KEPT_OUT, (self.step, 1), False
        for one in back:
            self._arrives(one, self.files.get(one.file), returns=True)
        self._replace_older()
        if returned is None:
            new = Text(letter, state=KEPT_OUT, since=(self.step, 1))
            self._arrives(new)
            self.copies[letter] = copy if copy and copy.state == ON else new

    def _drive_back(self, letter: str) -> None:
        """A Drive file that left with a file from the computer, for the bytes of one version, comes back with it."""
        documents = [{o.letter for o in self.paths_texts() if self.linked(one, o)} for one in self.paths_texts()]
        for name, file in self.files.items():
            mine = {one.letter for one in file.versions if one.state != KEPT_OUT}
            wide = mine.union(*(letters for letters in documents if letters & mine))
            used = any(id(one) in self.was_used for one in file.versions)  # else it was off, and is again
            if used and name in FILES and file.said == PERSONAL and letter in wide and self.personal.isdisjoint(wide):
                file.said = BACK
                self.settle(name, start=True)

    def paths_texts(self) -> list[Text]:
        return [one for file in self.paths() for one in file.versions]

    def _ended(self, gone: Text) -> bool:
        """Whether a choice of Knowledge ended this Personal: it names bytes of the file, or of
        another one with these bytes, and none of them is Personal."""
        kept = [one for one in self.paths_texts() if one.state != KEPT_OUT]
        documents = [{o.letter for o in kept if self.linked(one, o)} for one in kept]
        letters = {gone.letter, *(o.letter for o in kept if self.linked(gone, o))}
        letters |= {letter for document in documents if gone.letter in document for letter in document}
        later = any(self.knowledge.get(letter, 0) > gone.since[0] for letter in letters)
        return later and self.personal.isdisjoint(letters)

    def settle(self, names: str = "", *, start: bool = False) -> None:
        """`Rule.settle`. A start also lets in what came from the computer while its bytes were Personal and that was
        never in use. A choice of Knowledge asks for the start of some Drive files only, by name."""
        if not names:
            for file in self.paths():
                for one in file.versions:
                    self._let_in(file, one)
            for letter, one in list(self.copies.items()):
                waits = one.state == PERSONAL and id(one) not in self.was_used and self._ended(one)
                if waits and not self._bytes_deleted_since(letter):
                    self.copies[letter] = Text(letter, state=KEPT_OUT)
                    self.add_copy(letter)
        super().settle(names, start=start)

    def _let_in(self, file: File, one: Text) -> None:
        known = self.knowledge.get(one.letter, 0)
        waits = one.state == PERSONAL and id(one) not in self.was_used and self._ended(one)
        if not waits and (one.state != KEPT_OUT or known <= one.since[0] or one.letter in self.personal):
            return
        if not self._bytes_deleted_since(one.letter):
            self.come_in(file, one, returns=waits)

    def _bytes_deleted_since(self, letter: str) -> bool:
        return self.deleted.get(letter, 0) > self.knowledge.get(letter, 0)

    def _joined(self, letter: str) -> list[Text]:
        """The document that a copy with these bytes joins: the first file that has them, and all copies of it."""
        start = next(
            (o for o in self.paths_texts() if o.listed and o.letter == letter and not getattr(o, "copy", 0)), None
        )
        return self._line(start) if start else []

    def _line(self, start: Text) -> list[Text]:
        first = [one for one in self.paths_texts() if one.listed and self.linked(start, one)]
        letters = {one.letter for one in first}
        others = [*self.copies.values(), *(one for one in self.paths_texts() if getattr(one, "copy", False))]
        return [*first, *(one for one in others if one.listed and one.letter in letters)]

    def add_copy(self, letter: str) -> None:
        """A copy joins the document of the first file with its content, and stays off when nothing in it is in use."""
        before, joined = self.copies.get(letter), self._joined(letter)
        joined = joined or [one for one in self.texts() if self.ours(one) and one.letter == letter and one.listed]
        if before and before.state == PERSONAL and letter not in self.personal:
            before = self.copies.pop(letter)
        if letter in self.personal and before is None:
            self.copies[letter] = Text(letter, state=PERSONAL, since=(self.step, 1))
            return
        super().add_copy(letter)
        if before and before.state == OFF and not self._bytes_are_off(letter):
            self.copies[letter] = Text(letter, since=(self.step, 1))
        alone = joined and not any(one.state == ON for one in joined if one is not before)
        if alone and self.copies[letter] is not before:
            self.copies[letter].state = OFF
        if self.copies[letter].state == ON:
            self._use(self.copies[letter])

    def come_in(self, file: File, text: Text, *, returns: bool = False) -> None:
        text.since, text.foreign, text.state = (self.step, 1), False, KEPT_OUT
        if text.letter not in self.personal:
            self._arrives(text, file, returns=returns)
            self._replace_older()

    def _arrives(self, text: Text, file: File | None = None, *, returns: bool = False) -> None:
        """In use, or off with its file or with its bytes. Its file decides when the person once took that away and it
        had these bytes before, and the document that it joins decides before other files do. Of one that `returns` after
        Personal the file was turned off earlier, so that is no longer the last choice (ADR-156)."""
        self.came.add(id(text))
        before = file.versions[: file.versions.index(text)] if file else []
        here = self.at_path(file) if file else []
        before = [one for one in before if one in here or (one.listed and self.linked(one, text))]
        repeats = bool(before) and getattr(text, "copy", False) and before[-1].letter == text.letter
        said = next((one for one in reversed(before) if id(one) not in self.arrived and not returns), None)
        file_off = not repeats and said is not None and said.state == OFF and id(said) not in self.replaced
        own = [] if repeats else [one for one in before if one.letter == text.letter]
        document = self._joined(text.letter) if getattr(text, "copy", True) else self._line(text)
        same = [one for one in self.texts() if one.listed and one.letter == text.letter and one is not text]
        same = [one for one in same if not (returns and one.state == OFF and id(one) in self.replaced)]
        if not any(one.state == ON for one in document):
            same = [one for one in same if one in document] or same
        off = any(one not in own for one in same) and all(one.state == OFF for one in same)
        if file_off or self._held_off(text) or (off and not (own and file and self.taken(file))):
            text.state, text.foreign = OFF, bool(file) and not file_off
            self.arrived.add(id(text))
            self.kept.append(text)
        else:
            self._use(text)


class PathWorld(World):
    """`World` with files that come in again under one path, and every press is on one source only."""

    rule: PathRule

    def begin(self) -> None:
        super().begin()
        self.rule = PathRule()
        self.root: dict[str, str] = {}

    def linked_as(self, item: dict[str, Any]) -> None:
        """Which document Sai put this source in."""
        sid, first = sid_of(item), str(item.get("same_bytes_as") or item.get("revision_of") or "")
        self.root.setdefault(sid, self.root.get(first, first) or sid)

    def add(self, letter: str) -> tuple[str, str]:
        cid, name = super().add(letter)
        (item,) = self.core.collections.get(cid, self.core.workspace_id)["items"]
        self.linked_as(item)
        return cid, name

    def one_document(self, one: Text) -> bool:
        """Whether Sai linked all that a choice on this one reaches. A file that came in while another one with its bytes
        was Personal shares only the bytes, and the rule has no word for that; test_sai790_choices_under_paths has it."""
        roots: dict[str, set[str]] = {}
        for text in self.rule.document(one):
            if self.rule.ours(text):
                file = self.rule.files.get(text.file)
                sids = [self.versions[text.file][file.versions.index(text)]] if file else self.copies[text.letter]
                roots.setdefault(text.letter, set()).update(self.root[sid] for sid in sids)
        return all(len(found) == 1 for found in roots.values())

    def bring(self, path: str, letter: str) -> None:
        name = f"{path}{self.count}/檔.txt"
        _cid, items = add(self.base, {name: self.text(letter)})
        (item,) = items.values()
        self.linked_as(item)
        before = item.get("revision_of")
        file = next((one for one in self.versions if one[0] == path), "") or f"{path}{len(self.rule.paths())}"
        versions, sids = self.rule.files.setdefault(file, File()).versions, self.versions.setdefault(file, [])
        line = str(getattr(versions[sids.index(before)], "line", "")) if before in sids else sid_of(item)
        text = Version(letter, file, line=line, copy=bool(item.get("same_bytes_as")))
        sids.append(sid_of(item))
        self.rule.files[file].versions.append(text)
        self.rule.come_in(self.rule.files[file], text)

    def confirm(self, letter: str, route: str) -> None:
        """A file that left as Personal comes back under the id it had (ADR-156)."""
        gone = {
            self.versions[name][n]: one
            for name, file in self.rule.files.items()
            if name not in FILES
            for n, one in enumerate(file.versions)
            if one.letter == letter and one.state == PERSONAL
        }
        copy = self.rule.copies.get(letter)
        gone |= dict.fromkeys(self.copies.get(letter, ()), copy) if copy and copy.state == PERSONAL else {}
        cid, name = self.add(letter)
        status, body = post(self.base, f"/v1/collections/{cid}/confirm", {"routes": {name: route}})
        assert status == 200, body
        if route == "knowledge":
            assert post(self.base, f"/v1/collections/{cid}/activate", {})[0] == 200
            (item,) = self.core.collections.get(cid, self.core.workspace_id)["items"]
            self.rule.returned = gone.get(sid_of(item))
            self.copies[letter][-1:] = [] if self.rule.returned else [sid_of(item)]

    def sids(self, one: Text) -> list[str]:
        """Not a copy that waits for the next start: no list has it."""
        stored = {row["source_id"] for row in self.core.library._stored_rows()}
        return [sid for sid in super().sids(one) if sid in stored]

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
        out += [
            f"personal {letter}" for letter, one in self.rule.copies.items() if one.listed and self.one_document(one)
        ]
        for one in self.rule.texts():
            file = self.rule.files.get(one.file)
            if not one.listed or (file and one in self.rule.older(file)) or not self.one_document(one):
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
            for n, one in enumerate(file.versions):  # of one content that came in twice in a row, either may be in use
                if (
                    n
                    and self.rule.ours(one)
                    and one.letter == file.versions[n - 1].letter
                    and ON in states[n - 1 : n + 1]
                ):
                    states[n - 1 : n + 1] = [ON, ON]
                    used[n - 1 : n + 1] = [any(used[n - 1 : n + 1])] * 2
            assert used == [state == ON for state in states], (done, name, states, used)
        copies = {letter for letter, sids in self.copies.items() if live.intersection(sids)}
        assert copies == {letter for letter, one in self.rule.copies.items() if one.state == ON}, done
        late = {row["source_id"] for row in library._stored_rows() if row.get("reason") == "arrived_off"}
        for sids in self.copies.values() if done[-1].endswith("restart") else ():  # a start lets the kept ones in
            together = {sid in live for sid in sids if library._visible(sid) and sid not in late}
            assert len(together) < 2, (done, "copies apart")
        listed = {row["id"]: row for row in library.list_sources()}
        for sid in live:
            there = [*library.document_ids(sid), *(one["id"] for one in library.revisions(sid))]
            shown = [listed[one] for one in there if one in listed]
            assert any(row["active"] for row in shown), (done, sid, "in use and on no list")


@pytest.fixture
def paths(world: World) -> PathWorld:
    return PathWorld((world.core, world.base), world.drive, world.patch, world.clock, world.ledgers)


NAMED = {
    "a version that a start lets in after a newer one": "put Q A, add A, personal A, put Q A, put Q B, knowledge A, "
    "restart, restart",
    "a copy of a version that is off for a Drive file leaves alone": "pick F, change F C, pick F, off F2, put Q B, "
    "put Q C, add C, off C, deleted C, restart",
    "a Drive file that left for an old version": "put Q A, put Q C, pick F, add C, personal C, knowledge C, restart",
    "a press after bytes of another file came in": "put P B, add C, off C, put P C, off P0.1, on P0.1, restart, on C",
    "such a file with a copy": "put P B, add C, off C, put P C, put Q B, off Q1.1, on Q1.1, restart",
    "turned off and on, then a change": "put P A, put P B, off P0.2, on P0.2, put P C, restart",
    "the first version again after it was on again": "put P A, off P0.1, on P0.1, put P B, put P A, restart",
    "old bytes under another path": "put P A, put P B, off P0.2, on P0.2, put Q A, restart, on Q1.1, put Q C",
    "the bytes of a Drive file that is off": "pick F, off F, put P B, put P A, restart, put P C, restart, on F",
    "a first version with the bytes of a file that is off": "pick F, off F, put P A, put P B, restart",
    "turned on at the file whose bytes it has": "pick F, off F, put P B, put P A, on P0.2, off P0.2, on P0.2, restart",
    "one version Personal, the other Knowledge": "put P A, add A, knowledge A, put P B, add B, personal B, put P C, restart",
    "Personal, then Knowledge": "put P A, put P B, add B, personal B, knowledge B, restart, knowledge A, restart, put P C",
    "deleted, then another file at the path": "put P A, put P B, deleted P0.2, put P A, put P C, restart",
    "a copy that left with the file": "put P A, add A, put P B, off P0.2, on P0.2, restart, on A, restart",
    "a file under another path that nobody touched": "put P A, put Q A, put P B, off P0.2, on P0.2, restart",
    "a version that came in while the file was off": "put P A, put Q A, put P B, off P0.2, put P C, on P0.3, restart",
    "old bytes that a Drive file in use has": "pick F, put Q A, off Q0.1, put Q B, put P B, on P1.1, put P A, restart",
    "a copy whose own file stays off": "pick F, put Q B, put Q A, change F C, pick F, add C, add B, off Q0.2, on C",
    "a copy joins a file that is off": "put P B, off P0.1, pick F, put P A, restart, put Q A, restart",
    "a deleted Drive file whose bytes an edit has": "pick F, off F, put P B, put P A, deleted F1, restart, put P C, restart",
    "never taken away": "put P A, put P B, put Q A, put P C, put P A, restart",
    "the same bytes twice, then off and on": "put P A, put P A, put P C, off P0.3, on P0.3, restart",
    "the same bytes twice, a change while it is off": "put P A, put P A, off P0.1, put P C, on P0.3, restart",
    "the same bytes twice, a change after it is on again": "put P A, put P A, off P0.1, on P0.1, put P C, restart",
    "two files with the same changes": "put P A, put P C, put Q A, put Q C, off P0.2, on P0.2, restart",
    "a change to the bytes of another file": "put Q B, put P A, put P B, off P1.2, on P1.2, restart, put Q C, restart",
    "the older version of such a file": "put Q B, put P A, put P B, off P1.1, on Q0.1, restart",
    "a version that came in while the file was Personal": (
        "put P A, add A, personal A, put P B, knowledge A, restart, put P C, restart"
    ),
    "both versions come back": "put P A, put P B, add B, personal B, knowledge B, restart, put P C, off P0.3, on P0.3",
    "back, and off meanwhile in another file": (
        "put P A, put P B, add A, personal A, put Q B, off Q1.1, knowledge A, restart"
    ),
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
