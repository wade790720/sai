"""Which of two things came later is read from the order they were written, never from a clock or a file time. Each
test turns the clock back between two steps, and sets the times itself."""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
import yaml

from sai import changes
from sai.jsonl_store import read_jsonl_safe
from sai.knowledge import auto_growth, library
from sai.knowledge.ingestion import collection
from sai.knowledge.loader import load_knowledge_bundle
from sai.knowledge.models import Concept
from sai.knowledge.standing_grant import renewed_row
from sai.knowledge.taken_away import left_out
from sai.knowledge.workspace_store import safe_scope_dir
from sai.runtime import domain_placement, letter
from sai.runtime.domain_placement import DomainPlacementStore, PlacementObservation
from sai.runtime.routes.collections import finish_withdrawals
from sai.runtime.staged_activation import activate_staged
from tests.knowledge.test_auto_growth import drain, turn_on
from tests.knowledge.test_intake_collection import by_path, post
from tests.knowledge.test_sai725_sai_uses_it import add, in_use, server, sid_of
from tests.knowledge.test_sai725_taken_away import _stop_after_the_first_file, _upload, drive, pick

__all__ = ["drive", "server"]

WS = "workspace.local-default"
NAME, TEXT = "定價.txt", "一份虛構的定價筆記。\n"
NOON = datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc)
BACK = NOON - timedelta(minutes=2)


def clock(patch: pytest.MonkeyPatch, at: datetime) -> None:
    for module in (library, collection, changes, domain_placement):
        name = "_utcnow" if module is domain_placement else "_now"
        patch.setattr(module, name, lambda: at.isoformat(timespec="seconds"))


# Concepts of a source that is activated again


class Grown:
    """A source in use that got 20 concepts after its import."""

    def __init__(self, server: Any) -> None:
        self.core, self.base = server
        self.cid, items = add(self.base, {NAME: TEXT})
        self.item = items[NAME]
        self.run, self.sid = str(self.item["run_id"]), sid_of(self.item)
        self.live = safe_scope_dir(self.core.knowledge.root, WS) / f"bundle.workspace.{self.run}.yaml"
        self.staged = self.core.collections.staging_root / self.run / "staged_bundle.yaml"
        bundle = load_knowledge_bundle(self.live)
        bundle.concepts += [
            Concept(id=f"concept.later{n}", canonical_name=f"後來加的 {n}", source_refs=[self.sid]) for n in range(20)
        ]
        self.live.write_text(yaml.safe_dump(bundle.model_dump(mode="json"), allow_unicode=True), encoding="utf-8")
        self.core.knowledge.reload()

    def file_times(self, *, live_older: bool) -> None:
        for path, at in ((self.live, NOON), (self.staged, NOON + timedelta(seconds=2 if live_older else -2))):
            os.utime(path, (at.timestamp(), at.timestamp()))

    def lose_the_mark(self) -> None:
        state = self.core.collections._load(self.cid, WS)
        for item in state["items"]:
            item["activated"] = False
        self.core.collections._save(state)

    def without_reading_ids(self, *paths: Path) -> None:
        for path in paths:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
            for source in data["sources"]:
                source["metadata"].pop("reading_id", None)
            path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")

    def start(self) -> None:
        assert activate_staged(self.core) is True

    def press(self) -> None:
        assert post(self.base, f"/v1/library/sources/{self.sid}/deactivate", {})[0] == 200
        archived = self.live.with_name(self.live.name + ".archived")
        os.utime(archived, (BACK.timestamp(), BACK.timestamp()))
        assert post(self.base, f"/v1/knowledge/{self.run}/activate", {})[0] == 200

    def concepts(self) -> int:
        self.core.knowledge.reload()
        return sum(len(b.concepts) for b in self.core.knowledge.list_bundles(scope_id=WS))


@pytest.mark.parametrize("stored", ["with the reading", "from before the reading had a name"])
@pytest.mark.parametrize(
    ("marked", "live_older"),
    [(False, False), (False, True), (True, True)],
    ids=["mark lost, times kept", "mark lost, times lost", "marked, times lost"],
)
def test_a_start_keeps_every_concept_whatever_the_file_times(
    server: Any, marked: bool, live_older: bool, stored: str
) -> None:
    grown = Grown(server)
    if stored != "with the reading":
        grown.without_reading_ids(grown.live, grown.staged)
    if not marked:
        grown.lose_the_mark()
    grown.file_times(live_older=live_older)
    assert grown.concepts() == 20
    grown.start()
    assert grown.concepts() == 20


def test_turning_a_source_on_again_after_the_clock_went_back_keeps_every_concept(server: Any) -> None:
    grown = Grown(server)
    grown.press()
    assert grown.concepts() == 20


@pytest.mark.parametrize("stored", ["with the reading", "from before the reading had a name"])
@pytest.mark.parametrize("live_older", [True, False])
def test_a_source_that_was_read_again_has_only_what_the_new_reading_gave(
    server: Any, live_older: bool, stored: str
) -> None:
    grown = Grown(server)
    if stored != "with the reading":
        grown.without_reading_ids(grown.live)
    (grown.staged.parent / "manifest.json").unlink()  # a folder that a stop left half written is read again
    state = grown.core.collections._load(grown.cid, WS)
    state["status"] = "OPEN"
    grown.core.collections._save(state)
    grown.core.collections.inventory(grown.cid, WS)
    grown.lose_the_mark()
    grown.file_times(live_older=live_older)
    grown.start()
    assert grown.concepts() == 0


# The person's choices about a file


def test_a_drive_file_turned_off_and_then_deleted_is_deleted(
    server: Any, drive: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, base = server
    sid = f"source.ingest.{pick(base)['run_id']}"
    clock(monkeypatch, NOON)
    core.library.set_off([sid], True)
    clock(monkeypatch, BACK)
    core.library.withdraw(sid, reason="deleted")
    finish_withdrawals(core)
    assert core.library.taken_away([sid]) == {sid} and core.library.list_sources() == []
    assert core.library.off_ids() == set()


ROUTES = [("personal", "knowledge", True), ("knowledge", "personal", False)]


@pytest.mark.parametrize(("first", "second", "used"), ROUTES, ids=["knowledge last", "personal last"])
def test_the_last_route_for_a_file_wins_after_the_clock_went_back(
    server: Any, monkeypatch: pytest.MonkeyPatch, first: str, second: str, used: bool
) -> None:
    core, base = server
    cids = [add(base, {NAME: TEXT})[0] for _ in range(2)]
    for cid, route, at in zip(cids, (first, second), (NOON, BACK), strict=True):
        clock(monkeypatch, at)
        assert post(base, f"/v1/collections/{cid}/confirm", {"routes": {NAME: route}})[0] == 200
    activate_staged(core)
    assert bool(in_use(core)) is used
    [sha] = core.collections._kept.choices(WS).routes
    assert core.collections._kept.choices(WS).routes[sha] == second


@pytest.mark.parametrize("added_last", [True, False])
@pytest.mark.parametrize("stored", ["today", "without a place"])
def test_a_start_knows_a_file_added_after_its_delete_from_one_deleted_since(
    server: Any, monkeypatch: pytest.MonkeyPatch, added_last: bool, stored: str
) -> None:
    core, base = server
    sid = sid_of(add(base, {NAME: TEXT})[1][NAME])

    def delete() -> None:
        assert post(base, f"/v1/library/sources/{sid}/delete", {"confirm": True})[0] == 200

    clock(monkeypatch, NOON)
    if added_last:
        delete()
        clock(monkeypatch, BACK)
    cid = _upload(base, {"1.txt": "另一份。\n", "2.txt": TEXT})
    _stop_after_the_first_file(core, monkeypatch, cid)
    if not added_last:
        clock(monkeypatch, BACK)
        delete()
    if stored != "today":
        state = core.collections._load(cid, WS)
        assert state.pop("added_mark") in core.library.marks.places()
        core.collections._save(state)
    activate_staged(core)
    second = sid_of(by_path(core.collections.get(cid, WS))["2.txt"])
    assert (second in in_use(core)) is (added_last and stored == "today"), "with no order to read, less is used"


def test_a_delete_ends_only_with_a_later_choice_of_knowledge(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, base = server
    cid, items = add(base, {NAME: TEXT})
    sid = sid_of(items[NAME])
    clock(monkeypatch, NOON)
    core.library.withdraw(sid, reason="deleted")
    clock(monkeypatch, BACK)
    assert post(base, f"/v1/collections/{cid}/confirm", {"routes": {NAME: "knowledge"}})[0] == 200
    assert left_out(core.library, [sid]) == {}

    state = core.collections._load(cid, WS)
    assert state.pop("confirmed_mark") in core.library.marks.places()
    state["confirmed_at"] = (NOON + timedelta(days=1)).isoformat()
    core.collections._save(state)
    assert core.library.taken_away([sid]) == {sid}, "a choice from before its place was kept ends no delete"
    clock(monkeypatch, NOON)
    core.library.withdraw(sid, reason="deleted")
    assert core.library.taken_away([sid]) == {sid}


def test_places_given_at_the_same_time_are_all_different_and_the_rows_are_no_damage(server: Any) -> None:
    core, base = server
    sid = sid_of(add(base, {NAME: TEXT})[1][NAME])
    marks = core.library.marks
    before = len(read_jsonl_safe(core.library.file)[0])

    def step(n: int) -> str:
        if n % 2:
            return str(marks.new())
        core.library.rename(sid, f"名字 {n}")
        return ""

    with ThreadPoolExecutor(8) as pool:
        made = [mark for mark in pool.map(step, range(40)) if mark]
    places = {marks.places()[mark] for mark in made}
    assert len(places) == 20 and min(places) > before
    last = marks.new()
    assert marks.places()[last] == before + 41
    assert core.library.skipped_lines() == 0
    rows = [row for row in read_jsonl_safe(core.library.file)[0] if row.get("mark")]
    assert all(row["v"] and row["workspace_id"] == WS for row in rows)


# The daily letter


def _change(patch: pytest.MonkeyPatch, at: datetime, name: str) -> str:
    clock(patch, at)
    row = changes.record_change(changes.SOURCE_PLACED, subject_kind="source", subject_id=name, summary=name)
    assert row is not None
    return str(row["id"])


def _letters(prompts: list[str]) -> Callable[..., dict[str, Any]]:
    def writer(_system: str, prompt: str) -> tuple[str, str, dict[str, Any]]:
        prompts.append(prompt)
        ref = next(r["id"] for r in changes.ChangeLogStore().query(tenant_id=WS)["changes"] if r["id"] in prompt)
        sentence = {"text": "放好了一份。", "refs": [ref]}
        body = {"paragraphs": [[sentence]], "insight": None, "questions": [sentence]}
        return json.dumps(body, ensure_ascii=False), "", {}

    def write(now: datetime) -> dict[str, Any]:
        return letter.today_letter(
            tenant_id=WS, offset_minutes=0, writer=writer, context=[], tally=lambda _a, _b: {}, now=now
        )

    return write


def test_a_change_made_after_the_clock_went_back_is_in_the_next_letter_once(monkeypatch: pytest.MonkeyPatch) -> None:
    prompts: list[str] = []
    write = _letters(prompts)
    first = _change(monkeypatch, NOON, "FIRST")
    ahead = _change(monkeypatch, NOON + timedelta(hours=1), "AHEAD")
    assert write(NOON + timedelta(seconds=5))["total"] == 2
    back = _change(monkeypatch, BACK, "BACK")
    second = write(NOON + timedelta(days=1))
    assert (second["status"], second["total"], "last_change_id" in second) == ("written", 1, False)
    letter.answer_question(tenant_id=WS, date=NOON.date().isoformat(), index=0, text="好", context_store=_Notes())
    last = _change(monkeypatch, NOON + timedelta(days=1, hours=1), "LAST")
    assert write(NOON + timedelta(days=2))["total"] == 1
    for one in (first, ahead, back, last):
        assert sum(one in prompt for prompt in prompts) == 1


class _Notes:
    def create(self, **_kw: Any) -> Any:
        return type("Note", (), {"id": "pc_1"})()


def test_a_letter_from_before_the_last_change_was_kept_still_ends_by_its_time(monkeypatch: pytest.MonkeyPatch) -> None:
    prompts: list[str] = []
    write = _letters(prompts)
    first = _change(monkeypatch, NOON, "FIRST")
    write(NOON + timedelta(seconds=5))
    path = letter.LetterStore().path
    row = json.loads(path.read_text(encoding="utf-8"))
    assert row.pop("last_change_id") == first
    path.write_text(json.dumps(row) + "\n", encoding="utf-8")
    later = _change(monkeypatch, NOON + timedelta(hours=1), "LATER")
    assert write(NOON + timedelta(days=1))["total"] == 1
    assert [first in prompts[1], later in prompts[1]] == [False, True]


# The token cap of the standing grant


@pytest.mark.parametrize("named", [True, False], ids=["with a period", "from before a send had one"])
def test_tokens_sent_after_the_clock_went_back_count_in_this_period(
    server: Any, monkeypatch: pytest.MonkeyPatch, named: bool
) -> None:
    core, base = server
    auto = core.auto_growth
    monkeypatch.setattr(auto_growth, "_now", lambda: NOON)
    turn_on(base)

    def send(name: str, at: datetime) -> None:
        monkeypatch.setattr(auto_growth, "_now", lambda: at)
        grant = auto.grant()
        period = {"period": grant["period_started_at"]} if named else {}
        auto._write("send", {"id": name, "item": "growth:x", "grant_id": grant["id"], "tokens": 100, **period})

    send("a", BACK)
    assert auto.used_tokens() == 100, "the first period"
    renewed = NOON + timedelta(days=29)
    core.library_jobs._append(core.library_jobs.grants_file, renewed_row(auto.grant(), now=renewed))
    assert auto.used_tokens() == 0
    send("b", renewed + timedelta(seconds=1))
    send("c", renewed - timedelta(minutes=2))
    auto.settle("c", 40)
    assert auto.used_tokens() == 140


def test_a_real_send_names_its_period(server: Any) -> None:
    core, base = server
    turn_on(base)
    add(base, {NAME: TEXT})
    drain(core)
    sends = [row for row in read_jsonl_safe(core.auto_growth.file)[0] if row["type"] == "send"]
    grant = core.auto_growth.grant()
    assert sends and {row["period"] for row in sends} == {grant["period_started_at"]}
    assert core.auto_growth.used_tokens() > 0


# The region the person put a source in last


@pytest.mark.parametrize("reread", [False, True], ids=["in memory", "read from the log"])
def test_the_region_the_person_chose_last_is_the_last_one_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reread: bool
) -> None:
    store = DomainPlacementStore(persist_dir=tmp_path)

    def order() -> list[str]:
        ranks = (DomainPlacementStore(persist_dir=tmp_path) if reread else store).owner_order()
        names = {p.id: p.domain_ref for p in store.list_all(workspace_id=WS)}
        return [names[pid] for pid in sorted(ranks, key=ranks.__getitem__)]

    def attach(region: str, at: datetime) -> Any:
        clock(monkeypatch, at)
        return store.attach(workspace_id=WS, knowledge_ref="source.1", domain_ref=region)

    def sai_sees(region: str, at: datetime) -> None:
        clock(monkeypatch, at)
        store.record_or_reinforce(
            workspace_id=WS,
            knowledge_ref="source.1",
            domain_ref=region,
            observation=PlacementObservation(
                support_kind=domain_placement.SupportKind.SOURCE_GROUNDED_SIGNAL, observation_ref=f"run:{at}"
            ),
        )

    first = attach("a", NOON)
    attach("b", BACK)
    assert order() == ["a", "b"]
    sai_sees("a", NOON + timedelta(hours=1))
    sai_sees("c", NOON + timedelta(hours=1))
    assert order() == ["a", "b"], "what Sai saw is no choice of the person"
    attach("a", NOON)
    assert order() == ["b", "a"], "the same second as the first time"
    store.detach(first.id)
    attach("b", BACK)
    assert order() == ["a", "b"]


@pytest.mark.parametrize("first_is_off", [True, False])
def test_a_new_copy_joins_the_document_that_was_added_first(
    server: Any, monkeypatch: pytest.MonkeyPatch, first_is_off: bool
) -> None:
    """Two documents with the same bytes: the second was added while the first was deleted, and the first came back."""
    core, base = server
    clock(monkeypatch, NOON)
    _cid, items = add(base, {NAME: TEXT})
    first = sid_of(items[NAME])
    assert post(base, f"/v1/library/sources/{first}/delete", {"confirm": True})[0] == 200
    clock(monkeypatch, BACK)
    second = sid_of(add(base, {NAME: TEXT})[1][NAME])
    core.library.set_off([first if first_is_off else second], True)
    assert core.library.document_root(second) != core.library.document_root(first)
    core.library._append(first, by="owner", reason="restored", off=first_is_off)
    third = sid_of(add(base, {NAME: TEXT})[1][NAME])
    assert core.library.document_root(third) == core.library.document_root(first)
    assert (third in in_use(core)) is not first_is_off
