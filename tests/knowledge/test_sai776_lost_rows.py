"""What the person deleted, turned off or called Personal stays out when shelves.jsonl loses rows, or cannot be written
while they choose. The clock runs back and forth meanwhile."""

from __future__ import annotations

import random
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from itertools import count
from typing import Any

import pytest

from sai import changes
from sai.knowledge import library
from sai.knowledge.ingestion import collection, pipeline
from sai.knowledge.taken_away import left_out
from sai.runtime import server as srv
from sai.runtime.routes.collections import finish_withdrawals
from sai.runtime.staged_activation import activate_staged
from tests.knowledge.test_intake_collection import by_path, post
from tests.knowledge.test_library_reorg import _region
from tests.knowledge.test_sai725_sai_uses_it import add, in_use, server, sid_of
from tests.knowledge.test_sai725_taken_away import TEXT as IN_DRIVE
from tests.knowledge.test_sai725_taken_away import (
    _stop_after_the_first_file,
    _upload,
    drive,
    pick,
    pick_and_stop,
    reachable,
)
from tests.knowledge.test_sai_718_unreadable_collection_file import _forget

__all__ = ["drive", "server"]

WS = "workspace.local-default"
NAME, TEXT = "定價.txt", "一份虛構的定價筆記。\n"
NOON = datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc)


def start(core: Any) -> None:
    _forget(core)
    core.library.picked.clear()
    finish_withdrawals(core)
    activate_staged(core)


def confirm(base: str, cid: str, route: str) -> int:
    return int(post(base, f"/v1/collections/{cid}/confirm", {"routes": {NAME: route}})[0])


def delete(base: str, sid: str) -> None:
    assert post(base, f"/v1/library/sources/{sid}/delete", {"confirm": True})[0] == 200


def lose_last_rows(core: Any, lost: int) -> None:
    lines = core.library.file.read_bytes().splitlines(keepends=True)
    core.library.file.write_bytes(b"".join(lines[: len(lines) - lost]))


def hold_the_log(patch: pytest.MonkeyPatch) -> None:
    """Another program holds shelves.jsonl: no row can be added."""

    def held(*_args: Any, **_kw: Any) -> None:
        raise PermissionError(13, "held by another program", "shelves.jsonl")

    for module in ("library", "shelf_marks"):
        for name in ("append_jsonl_line", "append_jsonl_lines"):
            patch.setattr(f"sai.knowledge.{module}.{name}", held, raising=False)


# The log cannot be written


def test_a_personal_choice_holds_while_the_shelf_log_cannot_be_written(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, base = server
    cid, items = add(base, {NAME: TEXT})
    sid = sid_of(items[NAME])
    with monkeypatch.context() as patch:
        hold_the_log(patch)
        assert confirm(base, cid, "personal") == 503
        assert core.library.taken_away([sid]) == {sid} and reachable(core) == set()
    start(core)
    assert core.library.taken_away([sid]) == {sid} and in_use(core) == set()
    assert core.collections.get(cid, WS)["status"] == "CONFIRMED"


def test_personal_takes_an_older_version_along_whose_import_row_was_not_written(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, base = server
    with monkeypatch.context() as patch:
        hold_the_log(patch)
        add(base, {f"筆記/{NAME}": "舊的一版。\n"})
    cid, items = add(base, {f"筆記/{NAME}": TEXT})
    assert post(base, f"/v1/collections/{cid}/confirm", {"routes": dict.fromkeys(items, "personal")})[0] == 200
    for _ in range(2):
        assert reachable(core) == set()
        start(core)


def test_a_personal_choice_without_its_row_beats_an_earlier_knowledge_and_gives_way_to_a_later_one(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, base = server
    cids = [add(base, {NAME: TEXT})[0] for _ in range(3)]
    assert confirm(base, cids[0], "knowledge") == 200
    with monkeypatch.context() as patch:
        hold_the_log(patch)
        assert confirm(base, cids[1], "personal") == 503
    start(core)
    assert in_use(core) == set()
    assert confirm(base, cids[2], "knowledge") == 200
    start(core)
    assert in_use(core), "the person took it back"


def test_a_knowledge_choice_that_cannot_be_ordered_is_asked_for_again(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, base = server
    cid, items = add(base, {NAME: TEXT})
    sid = sid_of(items[NAME])
    core.library.withdraw(sid, reason="deleted")
    with monkeypatch.context() as patch:
        hold_the_log(patch)
        assert confirm(base, cid, "knowledge") == 503
    assert core.collections.get(cid, WS)["status"] == "INVENTORIED"
    assert core.library.taken_away([sid]) == {sid}
    assert confirm(base, cid, "knowledge") == 200
    assert left_out(core.library, [sid]) == {}


@pytest.mark.parametrize("already_out", [False, True])
def test_a_split_saved_without_its_place_is_asked_for_again_and_then_counts(
    server: Any, monkeypatch: pytest.MonkeyPatch, already_out: bool
) -> None:
    core, base = server
    roster = "一份虛構的班表。\n"
    earlier, _items = add(base, {"班表.txt": roster})
    assert post(base, f"/v1/collections/{earlier}/confirm", {"routes": {"班表.txt": "personal"}})[0] == 200
    if already_out:
        assert confirm(base, add(base, {NAME: TEXT})[0], "personal") == 200
    cid, items = add(base, {NAME: TEXT, "班表.txt": roster})
    split = {"routes": {NAME: "personal", "班表.txt": "knowledge"}}
    with monkeypatch.context() as patch:
        hold_the_log(patch)
        assert post(base, f"/v1/collections/{cid}/confirm", split)[0] == 503
        assert sid_of(items[NAME]) not in in_use(core)
        assert post(base, f"/v1/collections/{cid}/confirm", split)[0] == 503
    assert post(base, f"/v1/collections/{cid}/confirm", split)[0] == 200
    start(core)
    assert in_use(core) == {sid_of(items["班表.txt"])}


def test_a_moment_without_the_shelf_log_does_not_keep_a_file_out(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, base = server
    cids = [add(base, {NAME: TEXT})[0] for _ in range(2)]
    with monkeypatch.context() as patch:
        hold_the_log(patch)
        assert confirm(base, cids[0], "personal") == 503
    assert confirm(base, cids[1], "knowledge") == 200
    _forget(core)

    def unreadable() -> dict[str, int]:
        raise PermissionError(13, "held by another program", "shelves.jsonl")

    with monkeypatch.context() as patch:
        patch.setattr(core.library.marks, "places", unreadable)
        assert core.library.leaving(WS), "nobody can tell which choice is the later one"
    assert core.library.leaving(WS) == frozenset()


def test_an_import_goes_on_while_the_shelf_log_cannot_be_written(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, base = server
    sid = sid_of(add(base, {NAME: TEXT})[1][NAME])
    with monkeypatch.context() as patch:
        hold_the_log(patch)
        cid = _upload(base, {"1.txt": "另一份。\n", "2.txt": TEXT})
    _stop_after_the_first_file(core, monkeypatch, cid)
    delete(base, sid)
    start(core)
    items = by_path(core.collections.get(cid, WS))
    assert reachable(core) == {sid_of(items["1.txt"])}


# The log lost rows


@pytest.mark.parametrize("lost", range(5))
def test_personal_wins_after_the_place_of_an_earlier_knowledge_choice_was_lost(server: Any, lost: int) -> None:
    core, base = server
    (first, items), (second, _items) = add(base, {NAME: TEXT}), add(base, {NAME: TEXT})
    add(base, {"別的.txt": "別的筆記。\n"})
    assert confirm(base, first, "knowledge") == 200
    lose_last_rows(core, lost)
    assert confirm(base, second, "personal") == 200
    start(core)
    assert sid_of(items[NAME]) not in reachable(core)


@pytest.mark.parametrize("lost", range(5))
def test_a_delete_holds_after_the_place_of_an_earlier_knowledge_choice_was_lost(
    server: Any, monkeypatch: pytest.MonkeyPatch, lost: int
) -> None:
    core, base = server
    cid, items = add(base, {NAME: TEXT})
    sid = sid_of(items[NAME])
    assert confirm(base, cid, "knowledge") == 200
    lose_last_rows(core, lost)
    waiting = _upload(base, {"1.txt": "另一份。\n", "2.txt": TEXT})
    _stop_after_the_first_file(core, monkeypatch, waiting)
    delete(base, sid)
    assert core.library.taken_away([sid]) == {sid}
    start(core)
    assert reachable(core) == {sid_of(by_path(core.collections.get(waiting, WS))["1.txt"])}
    assert post(base, f"/v1/knowledge/{items[NAME]['run_id']}/activate", {})[0] == 409


@pytest.mark.parametrize("bad", range(4))
def test_a_delete_holds_after_earlier_rows_became_unreadable(
    server: Any, monkeypatch: pytest.MonkeyPatch, bad: int
) -> None:
    core, base = server
    sid = sid_of(add(base, {NAME: TEXT})[1][NAME])
    waiting = _upload(base, {"1.txt": "另一份。\n", "2.txt": TEXT})
    _stop_after_the_first_file(core, monkeypatch, waiting)
    delete(base, sid)
    lines = core.library.file.read_bytes().splitlines(keepends=True)
    lines[:bad] = [b"\0" * (len(line) - 1) + b"\n" for line in lines[:bad]]
    core.library.file.write_bytes(b"".join(lines))
    start(core)
    assert reachable(core) == {sid_of(by_path(core.collections.get(waiting, WS))["1.txt"])}


def test_writing_a_lost_personal_choice_again_does_not_bring_back_what_was_chosen_beside_it(server: Any) -> None:
    core, base = server
    cid, items = add(base, {NAME: TEXT, "班表.txt": "一份虛構的班表。\n"})
    routes = {NAME: "personal", "班表.txt": "knowledge"}
    assert post(base, f"/v1/collections/{cid}/confirm", {"routes": routes})[0] == 200
    lines = core.library.file.read_bytes().splitlines(keepends=True)
    core.library.file.write_bytes(b"".join(line for line in lines if b'"mark"' not in line))
    roster = sid_of(items["班表.txt"])
    delete(base, roster)
    other, _items = add(base, {"別的.txt": "別的筆記。\n"})
    assert post(base, f"/v1/collections/{other}/confirm", {"routes": {"別的.txt": "knowledge"}})[0] == 200
    assert core.library.taken_away([roster, sid_of(items[NAME])]) == {roster, sid_of(items[NAME])}


# Readers of the order


def test_a_drive_file_picked_again_after_its_delete_comes_in_when_a_start_finishes_the_import(
    server: Any, drive: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, base = server
    delete(base, sid_of(add(base, {NAME: IN_DRIVE})[1][NAME]))
    sid = pick_and_stop(base, monkeypatch)
    start(core)
    assert sid in reachable(core)


def test_a_copy_of_a_version_that_is_still_leaving_stays_out(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """The older version is Personal, so the newer one leaves with it, and its row is not written yet."""
    core, base = server
    first, items = add(base, {f"筆記/{NAME}": TEXT})
    newer = add(base, {f"筆記/{NAME}": f"{TEXT}第二版多了一行。\n"})[1][NAME]
    assert sid_of(newer) in core.library.document_ids(sid_of(items[NAME]))
    waiting = _upload(base, {"1.txt": "另一份。\n", "2.txt": f"{TEXT}第二版多了一行。\n"})
    _stop_after_the_first_file(core, monkeypatch, waiting)
    with monkeypatch.context() as patch:
        hold_the_log(patch)
        assert confirm(base, first, "personal") == 503
    _forget(core)
    activate_staged(core)
    copy = sid_of(by_path(core.collections.get(waiting, WS))["2.txt"])
    assert copy not in in_use(core)


def test_a_source_is_shown_in_the_region_it_was_put_in_last(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from sai.runtime import domain_placement

    core, base = server
    sid = sid_of(add(base, {NAME: TEXT})[1][NAME])
    earlier, later = _region(core, "開店"), _region(core, "排班")
    for region, at in ((earlier, NOON), (later, NOON - timedelta(minutes=2))):
        monkeypatch.setattr(domain_placement, "_utcnow", lambda at=at: at.isoformat())
        core.domain_placements.attach(workspace_id=WS, knowledge_ref=sid, domain_ref=region.id)
    assert core.library.region_index().primary[sid] == later.id


@pytest.mark.parametrize("lost", [0, 1])
@pytest.mark.parametrize(("act", "reason"), [("delete", "deleted"), ("deactivate", "turned_off")])
def test_one_lost_row_of_a_choice_about_two_copies_does_not_bring_the_document_back(
    server: Any, act: str, reason: str, lost: int
) -> None:
    core, base = server
    copies = [sid_of(add(base, {NAME: TEXT})[1][NAME]) for _ in range(2)]
    assert post(base, f"/v1/library/sources/{copies[1]}/{act}", {"confirm": True})[0] == 200
    lines = core.library.file.read_bytes().splitlines(keepends=True)
    rows = [n for n, line in enumerate(lines) if f'"reason": "{reason}"'.encode() in line]
    assert len(rows) == 2
    del lines[rows[lost]]
    core.library.file.write_bytes(b"".join(lines))
    start(core)
    assert not reachable(core) & {*copies}
    assert core.library.taken_away(copies) == {*copies}


# Any order of choices, any loss


TEXTS = (IN_DRIVE, "開店的第二份筆記寫排班。\n")


class Play:
    """One random life of two documents with the same few texts, and what the person last said about each."""

    def __init__(self, server: Any, patch: pytest.MonkeyPatch, seed: int, *, clock_steps: bool, damage: bool) -> None:
        """Needs the `drive` fixture."""
        self.core, self.base = server
        self.patch, self.random, self.times = patch, random.Random(seed), random.Random(seed + 1)
        self.clock_steps, self.damage = clock_steps, damage
        self.ledgers = srv._gdrive_adapter(self.core)._cache.dir
        self.names = count()
        self.label: dict[str, str] = {}
        self.text: dict[str, str] = {}
        self.open: list[str] = []  # collections whose split is not confirmed
        self.text_of: dict[str, str] = {}
        self.waiting: list[tuple[str, str, int]] = []
        #: (step, choice, text or source id), in the order the person made them.
        self.said: list[tuple[int, str, str]] = []
        self.step = 0
        self.trace: list[tuple[str, list[str]]] = []

    def tick(self) -> None:
        self.step += 1
        minutes = self.times.randint(-600, 600) if self.clock_steps else self.step
        at = (NOON + timedelta(minutes=minutes)).isoformat(timespec="seconds")
        for module, name in ((library, "_now"), (collection, "_now"), (changes, "_now"), (pipeline, "_now_iso")):
            self.patch.setattr(module, name, lambda: at)

    def know(self, sid: str, text: str) -> None:
        if sid not in self.label:
            self.label[sid], self.text[sid] = f"copy {next(self.names)}", text

    def add(self) -> str:
        text = self.random.choice(TEXTS)
        cid, items = add(self.base, {NAME: text})
        self.know(sid_of(items[NAME]), text)
        self.open.append(cid)
        self.text_of[cid] = text
        return "add"

    def add_and_stop(self) -> str:
        text, n = self.random.choice(TEXTS), next(self.names)
        cid = _upload(self.base, {"1.txt": f"填充 {n}。\n", NAME: text})
        _stop_after_the_first_file(self.core, self.patch, cid)
        self.waiting.append((cid, text, self.step))
        return "add and stop"

    def pick(self) -> str:
        stop = self.random.random() < 0.5
        sid = pick_and_stop(self.base, self.patch) if stop else f"source.ingest.{pick(self.base)['run_id']}"
        self.know(sid, TEXTS[0])
        return f"pick, stop {stop}"

    def confirm(self) -> str:
        if not self.open:
            return "-"
        cid = self.open.pop(self.random.randrange(len(self.open)))
        route = self.random.choice(["personal", "knowledge"])
        assert confirm(self.base, cid, route) == 200
        self.said.append((self.step, route, self.text_of[cid]))
        if route == "knowledge":
            post(self.base, f"/v1/collections/{cid}/activate", {})
        return f"{route} {TEXTS.index(self.text_of[cid])}"

    def personal_while_held(self) -> str:
        if not self.open:
            return "-"
        cid = self.open.pop(self.random.randrange(len(self.open)))
        with self.patch.context() as patch:
            hold_the_log(patch)
            confirm(self.base, cid, "personal")
        self.said.append((self.step, "personal", self.text_of[cid]))
        return f"personal while held {TEXTS.index(self.text_of[cid])}"

    def source(self, act: str, path: str, body: dict[str, Any]) -> str:
        known = sorted(self.label, key=lambda sid: self.label[sid])
        if not known:
            return "-"
        sid = self.random.choice(known)
        before = self.rows()
        status, _body = post(self.base, path.format(sid=sid, run=sid.removeprefix("source.ingest.")), body)
        for row in self.rows()[len(before) :]:
            if row.get("reason") in ("deleted", "turned_off", "turned_on"):
                self.said.append((self.step, str(row["reason"]), str(row["source_id"])))
        return f"{act} {self.label[sid]} {status}"

    def rows(self) -> list[dict[str, Any]]:
        return list(self.core.library._stored_rows())

    def delete(self) -> str:
        return self.source("delete", "/v1/library/sources/{sid}/delete", {"confirm": True})

    def turn_off(self) -> str:
        return self.source("off", "/v1/library/sources/{sid}/deactivate", {})

    def turn_on(self) -> str:
        return self.source("on", "/v1/knowledge/{run}/activate", {})

    def lose_rows(self) -> str:
        """Loses rows of sources, and the marks between them, so main loses the same ones."""
        log = self.core.library.file
        if self.random.random() < 0.1:
            for ledger in self.ledgers.glob("*.import.json"):
                ledger.write_bytes(b"\0" * ledger.stat().st_size)
            return "unreadable ledger"
        lines = log.read_bytes().splitlines(keepends=True) if log.exists() else []
        at = [n for n, line in enumerate(lines) if b'"mark"' not in line and line.strip(b"\0\n")]
        if not at:
            return "-"
        first = self.random.randrange(len(at))
        last = min(first + self.random.randint(1, 3), len(at))
        begin, end = at[first], at[last] if last < len(at) else len(lines)
        way = self.random.choice(["tail", "middle", "unreadable"])
        if way == "tail":
            lines = lines[:begin]
        elif way == "middle":
            del lines[begin:end]
        else:
            lines[begin:end] = [b"\0" * (len(line) - 1) + b"\n" for line in lines[begin:end]]
        log.write_bytes(b"".join(lines))
        return f"{way} {first} to {last}"

    def start(self) -> str:
        start(self.core)
        for cid, text, _step in self.waiting:
            for path, item in by_path(self.core.collections.get(cid, WS)).items():
                if item.get("run_id") and path == NAME:
                    self.know(sid_of(item), text)
        return "start"

    def must_be_out(self) -> set[str]:
        """The sources that the last readable choice took away, from the test's own record of what was said."""
        held = {(str(row.get("reason")), str(row["source_id"])) for row in self.rows()}
        out = set()
        for sid, text in self.text.items():
            split = [(step, what) for step, what, about in self.said if about == text]
            if split and split[-1][1] == "personal":
                out.add(sid)
            knowledge = max((step for step, what in split if what == "knowledge"), default=-1)
            mine = [(step, what) for step, what, about in self.said if about == sid and (what, sid) in held]
            deleted = [step for step, what in mine if what == "deleted"]
            if deleted and deleted[-1] > knowledge:
                out.add(sid)
            if (switched := [what for _step, what in mine if what != "deleted"]) and switched[-1] == "turned_off":
                out.add(sid)
        return out

    def run(self, steps: int) -> list[tuple[str, list[str]]]:
        acts: list[Callable[[], str]] = [
            self.add, self.add, self.add_and_stop, self.pick, self.confirm, self.confirm, self.personal_while_held,
            self.delete, self.delete, self.turn_off, self.turn_on, self.start,
        ]  # fmt: skip
        self.tick()
        self.add()
        for _ in range(steps):
            self.tick()
            did = self.random.choice([*acts, self.lose_rows, self.lose_rows] if self.damage else acts)()
            if self.damage and did.startswith(("tail", "middle", "unreadable")):
                self.random.choice([lambda: "", self.start])()
            self.look(did)
        self.start()
        self.look("last start")
        return self.trace

    def look(self, did: str) -> None:
        reached = reachable(self.core) & self.label.keys()
        self.trace.append((did, sorted(self.label[sid] for sid in reached)))
        assert not reached & self.must_be_out(), self.trace


#: One of these fails when a lost Personal choice counts as the first, or a lost Knowledge choice as the last.
SEEDS = [4, 14, 33, 59, 75, 87]


@pytest.mark.parametrize("seed", SEEDS)
def test_nothing_the_person_took_away_comes_back_whatever_the_log_lost(
    server: Any, drive: Any, monkeypatch: pytest.MonkeyPatch, seed: int
) -> None:
    Play(server, monkeypatch, seed, clock_steps=True, damage=True).run(14)
