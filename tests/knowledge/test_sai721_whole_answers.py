"""SAI-721 (ADR-156): the whole of what Sai answers and sends, not a chosen list. No request to a model carries what only a
Personal file gave, and every answer is the same as before once the file is called Knowledge again."""

from __future__ import annotations

import contextlib
import json
import re
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import quote

import pytest

from sai.knowledge import claim_check
from sai.knowledge.claims import ClaimError, ClaimStore
from sai.knowledge.ingestion import collection
from sai.knowledge.personal_only import personal_only
from sai.models.schema import ModelRequest
from sai.runtime import letter, weekly
from sai.runtime.local_dates import LocalDateError
from sai.runtime.routes import collections
from sai.runtime.world_router import WorldRouterInput
from tests.knowledge import test_handbook as books
from tests.knowledge import test_sai721_personal_names as names
from tests.knowledge.test_auto_growth import drain
from tests.knowledge.test_intake_collection import http, post
from tests.knowledge.test_library_reorg import _region
from tests.knowledge.test_sai721_texts_from_a_personal_file import stated
from tests.knowledge.test_sai725_sai_uses_it import add, in_use, server, sid_of
from tests.knowledge.test_sai725_taken_away import (
    NAME,
    PLAIN,
    QUOTE,
    SENDERS,
    TEXT,
    drive,
    pick,
    sent,
    start_again,
    take,
)
from tests.knowledge.test_sai_705_personal_reimport import _older_reader
from tests.test_living_003 import concept, proposal

__all__ = ["drive", "sent", "server"]

MARK, SHARED, OWN, OTHER_LINE = names.MARK, names.SHARED, names.OWN, names.OTHER_LINE
MINE = "客人願意付的錢比成本重要"
ROUTES = Path(letter.__file__).parent / "routes"
#: Not answers about the Library: an endless stream, and the state of this computer.
SKIPPED = ("/v1/events", "/v1/status", "/v1/providers", "/v1/cognition/jobs")


class World(names.Shown):
    """`Shown`, and what Sai and the person wrote about the two files in one region."""

    def __init__(self, server: Any, patch: pytest.MonkeyPatch) -> None:
        super().__init__(server, patch)
        self.patch = patch
        self.region = _region(self.core, "開店").id
        _cid, self.third = self.read({"排班.txt": f"{PLAIN}{OTHER_LINE}。\n"}, ["排班表"], "每個人每週都排兩天休息")
        for sid in (self.sid, self.other, self.third):
            assert self.core.library.move_to_region(sid, self.region)
        self.core.library.rename(self.sid, f"{MARK}的筆記")
        self.summarise()
        self.correct("最後才寫價錢", MINE)
        self.handbook = self.write_handbook()

    def model(self) -> Any:
        return self.core.router.providers["qwen"]

    def summarise(self) -> None:
        logic = [
            stated(QUOTE, (self.sid, QUOTE)),
            stated("最後才寫價錢", (self.sid, "最後才寫價錢")),
            stated(OTHER_LINE, (self.other, OTHER_LINE)),
        ]
        answer = {"summary": f"{MARK}那份說先問客人。", "logic": logic, "stances": [], "conflicts": []}
        self.core.router.providers["qwen"].grown = json.dumps(answer, ensure_ascii=False)
        status, body = post(self.base, "/v1/essence", {"region_id": self.region, "language": "zh-TW"})
        assert status == 200 and body["ok"], body

    def correct(self, text: str, mine: str) -> None:
        claims = self.get("/v1/claims?scope=library&status=all")["claims"]
        claim = next(row for row in claims if row["text"] == text)
        assert (
            post(self.base, f"/v1/claims/{claim['id']}/correct", {"version": claim["version"], "text": mine})[0] == 200
        )

    def write_handbook(self) -> str:
        model = self.core.router.providers["qwen"]
        writer = self.core.router.providers["qwen"] = books.Writer()
        writer.body, writer.questions, writer.rules = f"# 手冊\n\n- {MARK}那份先問客人。\n", ["客人怎麼說？"], {}
        try:
            return str(books.made(self.base, [self.sid, self.other])["id"])
        finally:
            self.core.router.providers["qwen"] = model

    def paths(self) -> list[str]:
        """Every GET path that the routes name, and the page of each thing the Library holds."""
        found: set[str] = set()
        for file in ROUTES.glob("*.py"):
            found.update(re.findall(r'"(/v1/[a-z0-9/_.-]+[a-z0-9])"', file.read_text(encoding="utf-8")))
        fixed = sorted(path for path in found if not path.startswith(SKIPPED) and not path.endswith(".zip"))
        region, both = self.region, f"{self.sid},{self.other}"
        return [
            *fixed,
            *(f"/v1/library/sources/{sid}{part}" for sid in (self.sid, self.other) for part in ("", "/refine")),
            *(f"/v1/essence?{of}&language=zh-TW" for of in (f"region_id={region}", f"source_ids={both}")),
            *(f"/v1/library/handbook?{of}" for of in (f"region_id={region}", f"source_ids={both}")),
            f"/v1/library/handbook/{self.handbook}",
            f"/v1/versions/region:{region}?language=zh-TW",
            f"/v1/claims?region_id={region}",
            "/v1/claims?scope=library&status=all",
            f"/v1/claims/support-check?region_id={region}",
            f"/v1/knowledge/search?q={quote(MARK)}",
            f"/v1/knowledge/search?q={quote('先列成本')}",
            *(f"/v1/world/districts/{one.id}" for one in self.regions()),
        ]

    def regions(self) -> list[Any]:
        return list(self.core.domain_candidates.list_active(workspace_id=self.core.workspace_id, limit=99))

    def answers(self) -> dict[str, Any]:
        self.known: set[str] = getattr(self, "known", {str(row["id"]) for row in self.changes()})
        assert {row["kind"] for row in self.changes() if row["id"] not in self.known} <= ADDED
        out = {}
        for path in self.paths():
            status, body = http("GET", self.base + path)
            out[path] = {"status": status, "body": _steady(body, self.known)}
        return out


#: What the choices themselves leave: the note of the file in 關於你, the second import, and the numbers that count them.
LEFT_OUT = {"counts", "numbers", "self_items", "self_item_count", "has_material", "document"}
LEFT_OUT |= {"generated_at", "elapsed_ms", "latency_ms"}
ADDED = {"personal_context_changed", "source_imported", "source_activated"}


def _steady(value: Any, known: set[str]) -> Any:
    """An answer without the time it was made, without `LEFT_OUT`, and of the change log only the `known` rows."""
    if isinstance(value, dict):
        return {key: _steady(one, known) for key, one in value.items() if key not in LEFT_OUT}
    if isinstance(value, list):
        ids = [str(one.get("id")) if isinstance(one, dict) else "" for one in value]
        rows = zip(ids, value, strict=True)
        return [_steady(one, known) for sid, one in rows if not sid.startswith("chg_") or sid in known]
    return value


@pytest.fixture
def world(server: Any, monkeypatch: pytest.MonkeyPatch) -> World:
    return World(server, monkeypatch)


def differs(before: Any, after: Any, at: str = "") -> list[str]:
    if isinstance(before, dict) and isinstance(after, dict):
        return [d for key in sorted({*before, *after}) for d in differs(before.get(key), after.get(key), f"{at}.{key}")]
    if isinstance(before, list) and isinstance(after, list) and len(before) == len(after):
        return [
            d for n, (one, two) in enumerate(zip(before, after, strict=True)) for d in differs(one, two, f"{at}[{n}]")
        ]
    return [] if before == after else [f"{at}: {str(before)[:200]} -> {str(after)[:200]}"]


def told(before: Any, after: Any) -> str:
    return "\n".join(differs(before, after))


def test_every_answer_is_the_same_after_the_return(world: World) -> None:
    before = world.answers()
    take(world.server, "personal", world.cid, world.sid)
    assert told(before, world.answers())
    world.call_it_knowledge()
    assert told(before, world.answers()) == ""
    start_again(world.core)
    assert told(before, world.answers()) == ""
    assert world.core.library.move_to_region(world.sid, world.region)  # by hand, as it was
    claims = f"/v1/claims?region_id={world.region}"
    assert told(before[claims], world.answers()[claims]) == ""


def test_a_second_choice_ends_the_same_way(world: World) -> None:
    take(world.server, "personal", world.cid, world.sid)
    world.call_it_knowledge()
    cid, _items = add(world.base, {NAME: TEXT})  # the person picks the file again to make the choice
    before, used = world.answers(), in_use(world.core)
    take(world.server, "personal", cid, world.sid)
    assert world.sid not in in_use(world.core)
    world.call_it_knowledge()
    assert in_use(world.core) == used
    assert told(before, world.answers()) == ""


def test_a_stop_after_the_choice_is_finished_by_the_next_start(world: World) -> None:
    before = world.answers()
    take(world.server, "personal", world.cid, world.sid)
    again, _items = add(world.base, {NAME: TEXT})
    assert post(world.base, f"/v1/collections/{again}/confirm", {"routes": {NAME: "knowledge"}})[0] == 200
    start_again(world.core)
    assert told(before, world.answers()) == ""


def test_every_copy_comes_back_with_the_file(world: World) -> None:
    _cid, items = add(world.base, {f"{MARK}的另一份.txt": TEXT})
    copy = sid_of(items[f"{MARK}的另一份.txt"])
    before, used = world.answers(), in_use(world.core)
    assert copy in used
    take(world.server, "personal", world.cid, world.sid)
    assert {copy, world.sid}.isdisjoint(in_use(world.core))
    world.call_it_knowledge()
    assert in_use(world.core) == used
    assert told(before, world.answers()) == ""


def test_an_earlier_version_leaves_and_comes_back_with_the_later_one(server: Any) -> None:
    """The person makes the choice for the bytes of the later version alone. Both are in the Library again, and answers
    use the newest one, as after 停用 (ADR-155)."""
    core, base = server
    ids = []
    for text in ("第一版。\n", "第二版。\n"):
        cid, items = add(base, {"店/定價.txt": f"{TEXT}{text}"}, loose=False)
        assert post(base, f"/v1/collections/{cid}/release", {})[0] == 200
        path, item = next(iter(items.items()))
        ids.append(sid_of(item))
    used, page = in_use(core), http("GET", f"{base}/v1/library/sources/{ids[0]}")
    assert set(ids) <= used and page[0] == 200
    routes = {path: "personal"}
    assert post(base, f"/v1/collections/{cid}/confirm", {"routes": routes})[0] == 200
    assert in_use(core).isdisjoint(ids)
    again, _items = add(base, {"店/定價.txt": f"{TEXT}第二版。\n"}, loose=False)
    assert post(base, f"/v1/collections/{again}/confirm", {"routes": {path: "knowledge"}})[0] == 200
    assert post(base, f"/v1/collections/{again}/activate", {})[0] == 200
    assert in_use(core) == used - {ids[0]}
    now = http("GET", f"{base}/v1/library/sources/{ids[0]}")
    assert (now[0], now[1]["source"]["title"]) == (page[0], page[1]["source"]["title"])
    assert now[1]["source"].keys() == page[1]["source"].keys() and now[1]["source"]["off"]


def test_a_reading_that_a_newer_one_replaced_comes_back_to_the_library_only(server: Any) -> None:
    core, base = server
    page = {f"{MARK}.html": f"<h1>{MARK}</h1><p>{QUOTE}。</p>"}
    cid, items = add(base, page)
    _older_reader(core, items[f"{MARK}.html"])
    assert post(base, f"/v1/collections/{cid}/reread", {})[1]["reread"]
    assert post(base, f"/v1/collections/{cid}/release", {})[0] == 200
    used, listed = in_use(core), http("GET", f"{base}/v1/library")
    for route in ("personal", "knowledge"):
        again, _items = add(base, page)
        assert post(base, f"/v1/collections/{again}/confirm", {"routes": dict.fromkeys(page, route)})[0] == 200
    assert post(base, f"/v1/collections/{again}/activate", {})[0] == 200
    assert in_use(core) == used
    assert {one["id"] for one in _sources(listed)} <= {one["id"] for one in _sources(http("GET", f"{base}/v1/library"))}


def _sources(answer: Any) -> list[Any]:
    return [one for group in answer[1]["groups"] for one in group["sources"]]


def test_a_copy_that_another_program_holds_comes_back_at_the_next_start(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    _cid, items = add(world.base, {f"{MARK}的另一份.txt": TEXT})
    held, real, used = items[f"{MARK}的另一份.txt"]["run_id"], collections._promote, in_use(world.core)
    take(world.server, "personal", world.cid, world.sid)

    def promote(core: Any, run_id: str, scope: Any) -> Any:
        if run_id == held:
            raise PermissionError(13, "held by another program")
        return real(core, run_id, scope)

    with monkeypatch.context() as patch:
        patch.setattr(collections, "_promote", promote)
        again, _items = add(world.base, {NAME: TEXT})
        assert post(world.base, f"/v1/collections/{again}/confirm", {"routes": {NAME: "knowledge"}})[0] == 200
        status, body = post(world.base, f"/v1/collections/{again}/activate", {})
        assert (status, body["activated"], len(body["failed"])) == (200, [], 1)
    start_again(world.core)
    assert in_use(world.core) == used


def test_a_file_that_came_back_under_a_new_id_before_this_rule_keeps_that_one(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    take(world.server, "personal", world.cid, world.sid)
    with monkeypatch.context() as before:
        before.setattr(collection, "known_as", lambda *_args: None)
        before.setattr(collections, "comes_with", lambda *_args: [])
        world.call_it_knowledge()
    used = in_use(world.core)
    assert world.sid not in used
    cid, items = add(world.base, {"排班二.txt": f"{PLAIN}{OTHER_LINE}。第二份。\n"})
    assert in_use(world.core) == used | {sid_of(items["排班二.txt"])}
    for route in ("personal", "knowledge"):
        cid, _items = add(world.base, {NAME: TEXT})
        assert post(world.base, f"/v1/collections/{cid}/confirm", {"routes": {NAME: route}})[0] == 200
    assert post(world.base, f"/v1/collections/{cid}/activate", {})[0] == 200
    assert world.sid not in in_use(world.core)
    assert used <= in_use(world.core)


@pytest.mark.parametrize("how", ["deleted", "off"])
def test_a_file_taken_away_under_its_new_id_does_not_come_back_under_its_old_one(
    world: World, monkeypatch: pytest.MonkeyPatch, sent: list[str], how: str
) -> None:
    """A library in which a file came back under a new id before this rule. The person then deletes it or turns it off."""
    core = world.core
    take(world.server, "personal", world.cid, world.sid)
    without = in_use(core)
    with monkeypatch.context() as before:
        before.setattr(collection, "known_as", lambda *_args: None)
        before.setattr(collections, "comes_with", lambda *_args: [])
        world.call_it_knowledge()
    (new,) = in_use(core) - without
    take(world.server, how, "", new)
    start_again(core)
    _cid, items = add(world.base, {"排班二.txt": f"{PLAIN}{OTHER_LINE}。第二份。\n"})
    assert in_use(core) - core.library.withdrawn_ids(core.workspace_id) == without | {sid_of(items["排班二.txt"])}
    sent.clear()
    post(world.base, "/v1/chat", {"input": "藍鯨定價法先問客人什麼？", "provider": "qwen"})
    assert sent and not any("先問客人願意付" in prompt for prompt in sent)


def test_a_file_whose_first_import_lost_its_folder_comes_back_from_the_new_import(world: World) -> None:
    take(world.server, "personal", world.cid, world.sid)
    without = in_use(world.core)
    shutil.rmtree(world.core.collections.staging_root / world.sid.removeprefix("source.ingest."))
    cid, _items = add(world.base, {NAME: TEXT})
    assert post(world.base, f"/v1/collections/{cid}/confirm", {"routes": {NAME: "knowledge"}})[0] == 200
    status, answer = post(world.base, f"/v1/collections/{cid}/activate", {})
    assert (status, answer["failed"], len(answer["activated"])) == (200, [], 1)
    used = in_use(world.core)
    assert len(used - without) == 1 and world.sid not in used
    start_again(world.core)
    assert in_use(world.core) == used


def near(text: str) -> list[str]:
    """Each place that names the Personal file or repeats its words."""
    return re.findall(f".{{0,60}}(?:{MARK}|{names.LINE}|最後才寫價錢).{{0,40}}", text)


#: 關於你 keeps the note of the file, because the person sent it there (ADR-156).
NOTED = ("/v1/self/document", "/v1/context")


def test_no_answer_holds_a_quote_of_the_personal_file(world: World) -> None:
    take(world.server, "personal", world.cid, world.sid)
    said = {path: json.dumps(body, ensure_ascii=False) for path, body in world.answers().items()}
    assert {path: found for path, text in said.items() if path not in NOTED and (found := near(text))} == {}


def _question(world: World) -> None:
    world.model().grown = "好。"  # the next question carries this answer
    for ask in ("成本表和小店定價有什麼關係？", f"{MARK}定價法是什麼？", "定價先列成本嗎？"):
        assert post(world.base, "/v1/chat", {"input": ask, "provider": "qwen"})[0] == 200


def _page_left_open(world: World) -> None:
    """A question typed on the page of the concept, which was open before the choice."""
    world.model().grown = "好。"
    about = {"type": "concept", "id": world.only, "label": f"{MARK}定價法", "metadata": {"source_ids": [world.sid]}}
    assert (
        post(world.base, "/v1/chat", {"input": "這是什麼？", "provider": "qwen", "selected_context": about})[0] == 200
    )


def _new_file(world: World) -> None:
    world.model().grown = json.dumps(proposal(concepts=[concept("房租占比")]))
    add(world.base, {"房租.txt": f"成本表和小店定價都先看房租，{MARK[1:]}也是。\n"})
    drain(world.core)  # the concepts, then the refined document


def _organise(world: World) -> None:
    world.core.growth.enabled = False
    add(world.base, {"房租.txt": "成本表和小店定價都先看房租。\n"})
    SENDERS["organise"](world.core, world.base, [])


def _written_from_both(sender: str) -> Callable[[World], None]:
    def write(world: World) -> None:
        world.model().grown = "# 手冊\n\n一段話。\n"  # the later steps carry this answer
        SENDERS[sender](world.core, world.base, [world.other, world.third])

    return write


def _claims(world: World) -> None:
    store, route = ClaimStore.for_library(world.core.library), ("qwen", None)
    shown = claim_check.preview(store, world.core.router, route, world.region)
    consent = {key: shown[key] for key in ("purpose", "provider", "egress_host", "models", "scope")}
    with contextlib.suppress(ClaimError):  # the fake answer holds no label
        claim_check.run(store, world.core.router, route, {"region_id": world.region, "consent": consent})


def _weekly(world: World) -> None:
    world.model().grown = "{}"
    with contextlib.suppress(LocalDateError):  # the fake answer is no summary
        weekly.write_summary(world.core, None)


def _letter(world: World) -> None:
    def write(system: str, prompt: str) -> tuple[str, str, dict[str, Any]]:
        world.model().generate_request(ModelRequest(system=system, prompt=prompt))
        return "{}", "", {}

    letter.LetterStore().path.unlink(missing_ok=True)
    world.patch.setattr(letter, "router_writer", lambda _router: write)
    world.get("/v1/letter/today")


def _routing(world: World) -> None:
    """The step after a chat turn that asks what the person said about themselves."""
    world.core.world.enabled, world.core.world.router = True, world.core.router
    said = {"user_text": "我想先把定價的做法想清楚再開店", "assistant_text": "好。"}
    ids = {"workspace_id": world.core.workspace_id, "run_id": "run_1", "thread_id": "thread_1"}
    world.core.world.route(WorldRouterInput(**ids, **said))


def _portrait(world: World) -> None:
    body = {"title": "開店", "content": "我想開一家小店"}
    assert post(world.base, "/v1/context", body)[0] == 200
    world.core.portrait.refresh("open", "zh-TW")
    world.core.portrait.wait()


SENDING: dict[str, Callable[[World], None]] = {
    "question": _question,
    "a page left open": _page_left_open,
    "chat about a source": lambda world: SENDERS["chat"](world.core, world.base, [world.sid, world.other]),
    "index": lambda world: SENDERS["index"](world.core, world.base, []),
    "new file": _new_file,
    "organise": _organise,
    "essence": _written_from_both("essence"),
    "handbook": _written_from_both("handbook"),
    "claims": _claims,
    "weekly summary": _weekly,
    "letter": _letter,
    "routing": _routing,
    "portrait": _portrait,
}


@pytest.mark.parametrize("sender", SENDING)
def test_no_request_holds_what_only_a_personal_file_gave(world: World, sent: list[str], sender: str) -> None:
    take(world.server, "personal", world.cid, world.sid)
    start_again(world.core)
    sent.clear()
    SENDING[sender](world)
    assert sent
    assert near("\n".join(sent).replace(f"{MARK}定價法是什麼？", "")) == []  # what the person typed


def test_a_concept_of_the_person_is_still_in_the_chat_and_in_the_reading(world: World, sent: list[str]) -> None:
    """Nit 6 of the second review: only a Personal file gave 小店定價 a source, and the person proposed it."""
    take(world.server, "personal", world.cid, world.sid)
    assert world.names()[world.own] == OWN
    sent.clear()
    _question(world)
    assert any(f"{OWN}: {OWN}" in prompt for prompt in sent)
    sent.clear()
    _new_file(world)
    assert any(OWN in prompt.partition("SOURCE (activated")[0] for prompt in sent if "EXISTING KNOWLEDGE" in prompt)


def test_a_changed_version_is_a_new_file_and_the_first_one_still_comes_back(world: World) -> None:
    before = world.answers()
    take(world.server, "personal", world.cid, world.sid)
    assert personal_only(world.core.library).sources == {world.sid}
    _cid, items = add(world.base, {NAME: f"{TEXT}補一行。\n"})
    changed = sid_of(items[NAME])
    during = json.dumps(world.get("/v1/claims?scope=library&status=all"), ensure_ascii=False)
    assert QUOTE not in during and changed != world.sid
    world.call_it_knowledge()
    after = world.answers()
    for path in ("/v1/essence", "/v1/claims?region_id=", "/v1/versions", f"/v1/library/handbook/{world.handbook}"):
        same = {key: body for key, body in before.items() if key.startswith(path)}
        assert differs(same, {key: after[key] for key in same}) == []


def test_a_copy_from_google_drive_leaves_and_comes_back_with_the_file(world: World, drive: Any) -> None:
    copy = f"source.ingest.{pick(world.base)['run_id']}"
    world.core.growth.enabled = False
    before = world.answers()
    assert copy in json.dumps(before)
    take(world.server, "personal", world.cid, world.sid)
    assert copy in personal_only(world.core.library).sources
    world.call_it_knowledge()
    assert told(before, world.answers()) == ""
    start_again(world.core)
    assert told(before, world.answers()) == ""
