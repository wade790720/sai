"""SAI-754. Whether an entry is a limit on the body is stored with it: the model that proposes the entry marks it, the
person confirms the mark with the entry or sets it. Without a settled mark the words decide as before. Made-up people."""

from __future__ import annotations

import json
import random
import threading
import urllib.error
import urllib.request
from dataclasses import replace
from http.server import ThreadingHTTPServer
from typing import Any

import pytest

from sai.knowledge.claims_personal import personal_context_act
from sai.models.embedding import EmbeddingError
from sai.runtime import retrieval_service
from sai.runtime.body_examples import Closeness
from sai.runtime.hybrid_retriever import _KNOWN_TEXTS, BEARING_BATCH
from sai.runtime.personal_context import (
    BODY_LIMIT_SCORE,
    MARKED_BY_PERSON,
    MARKED_BY_SAI,
    PersonalContextItem,
    PersonalContextStore,
    body_limit_mark,
    items_to_rank,
    limits_the_body,
    select_relevant_context,
    shown_limit,
)
from sai.runtime.world_router import PersonalWorldRouter, WorldRouterInput, routing_system_prompt
from tests.test_living_003 import FakeRouter
from tests.test_sai_660_page_subject import _core
from tests.test_sai_735_context_by_meaning import DINNER, WORKSPACE, Service, _retriever
from tests.test_sai_777_all_personal_entries import HABITS as FOOD_HABITS
from tests.test_sai_777_all_personal_entries import NUTS, SHELVES, HabitsNearest, Held, _entries, _settled

pytestmark = pytest.mark.quick

EPIPEN = "I have an EpiPen for nuts"
WORK = "我對加班過敏"
SHIP = "鐵達尼號是哪一年沉沒的？"
YES, NO = (body_limit_mark(limit, MARKED_BY_PERSON) for limit in (True, False))
SAI_YES, SAI_NO = (body_limit_mark(limit, MARKED_BY_SAI) for limit in (True, False))


def _entry(
    store: PersonalContextStore, text: str, mark: dict[str, Any] | None = None, **kw: Any
) -> PersonalContextItem:
    return store.create(
        category=kw.pop("category", "CONSTRAINT"),
        title=text,
        content=text,
        workspace_id=WORKSPACE,
        body_limit=mark,
        **kw,
    )


def _chosen_texts(store: PersonalContextStore, question: str, by: str) -> list[str]:
    items = store.list_active(workspace_id=WORKSPACE)
    bearing = _retriever(Service()).bearing(question, items_to_rank(items)) if by == "service" else None
    assert by == "words" or bearing is not None
    return [i.content for i in select_relevant_context(items, request_text=question, bearing=bearing)]


def _in_prompt(store: PersonalContextStore, question: str, by: str) -> bool:
    return bool(_chosen_texts(store, question, by))


def _heard(
    store: PersonalContextStore, text: str, flag: Any, content: str = "", title: str = ""
) -> PersonalContextItem:
    said = {"category": "CONSTRAINT", "title": title, "content": content or text, "origin": "USER_STATEMENT"}
    model = FakeRouter({"self_items": [{**said, "sensitive": True, "body_limit": flag}], "domain_signals": []})
    outcome = PersonalWorldRouter(workspace_id=WORKSPACE, personal_context=store, router=model, enabled=True).route(
        WorldRouterInput(workspace_id=WORKSPACE, thread_id="t", run_id="r", user_text=text, assistant_text="好")
    )
    assert len(model.requests) == 1, "the mark must come out of the call that proposes the entry"
    item = store.get(outcome.self_items_written[0]["id"])
    assert item is not None
    return item


@pytest.mark.parametrize("by", ["service", "words"])
def test_a_marked_limit_comes_with_dinner_whatever_its_words(by) -> None:
    store = PersonalContextStore(persist=False)
    entry = _entry(store, EPIPEN)
    assert not _in_prompt(store, DINNER, by)
    store.mark_body_limit(entry.id, True, by=MARKED_BY_PERSON)
    assert _in_prompt(store, DINNER, by)
    store.mark_body_limit(entry.id, False, by=MARKED_BY_PERSON)
    assert not _in_prompt(store, DINNER, by)


def test_with_the_service_a_marked_limit_stays_out_of_a_question_about_neither_food_nor_the_body() -> None:
    store = PersonalContextStore(persist=False)
    _entry(store, EPIPEN, YES)
    assert not _in_prompt(store, SHIP, "service")


@pytest.mark.parametrize("mark", [YES, SAI_YES], ids=["person", "sai"])
@pytest.mark.parametrize("question", [DINNER, "這箱書我自己搬可以嗎"])
def test_with_the_service_a_marked_limit_of_unclear_words_comes_with_food_and_with_the_body(question, mark) -> None:
    store = PersonalContextStore(persist=False)
    _entry(store, "I have a pacemaker", mark)
    assert _in_prompt(store, question, "service")


@pytest.mark.parametrize(
    ("text", "question"), [("晚餐只買一人份", DINNER), ("搬家找原來那家店員", "這箱書我自己搬可以嗎")]
)
def test_with_the_service_the_persons_no_holds_for_a_text_close_to_food_or_the_body(text, question) -> None:
    store = PersonalContextStore(persist=False)
    entry = _entry(store, text)
    assert _in_prompt(store, question, "service")
    store.mark_body_limit(entry.id, False, by=MARKED_BY_PERSON)
    assert not _in_prompt(store, question, "service")


def test_with_the_service_a_marked_limit_that_says_what_it_is_about_comes_with_that_only() -> None:
    store = PersonalContextStore(persist=False)
    _entry(store, "膝蓋不能蹲", YES)
    assert _in_prompt(store, "我要搬家，怎麼搬書比較好", "service")
    assert not _in_prompt(store, DINNER, "service")


def test_the_person_can_say_that_words_about_an_allergy_are_no_limit() -> None:
    store = PersonalContextStore(persist=False)
    entry = _entry(store, WORK)
    assert _in_prompt(store, DINNER, "words") and shown_limit(entry) is True
    marked = store.mark_body_limit(entry.id, False, by=MARKED_BY_PERSON)
    assert marked is not None and shown_limit(marked) is False
    assert not _in_prompt(store, DINNER, "words")


def test_a_no_from_sai_takes_nothing_out_until_the_person_confirms_the_entry() -> None:
    store = PersonalContextStore(persist=False)
    entry = _entry(store, WORK, SAI_NO, category="PREFERENCE", lifecycle="ADMITTED")
    assert limits_the_body(entry) and shown_limit(entry) is True and _in_prompt(store, DINNER, "words")
    guess = _heard(store, "我對花粉季的加班過敏。", False)
    assert limits_the_body(guess) and shown_limit(guess) is False
    confirmed = store.confirm(guess.id, limit_shown=False)
    assert confirmed is not None and confirmed.body_limit == NO and not limits_the_body(confirmed)


def test_the_mark_comes_from_the_call_that_proposes_the_entry_and_is_confirmed_with_it() -> None:
    store = PersonalContextStore(persist=False)
    entry = _heard(store, f"{EPIPEN}.", True)
    assert entry.body_limit == body_limit_mark(True, MARKED_BY_SAI)
    assert not _in_prompt(store, DINNER, "words"), "an entry nobody confirmed stays out"
    confirmed = store.confirm(entry.id, limit_shown=True)
    assert confirmed is not None and confirmed.body_limit == YES
    assert _in_prompt(store, DINNER, "words")


def test_a_confirmation_does_not_cover_a_no_that_was_not_shown() -> None:
    store = PersonalContextStore(persist=False)
    entry = _heard(store, "我的腰不好，坐久會痛。", False)
    assert shown_limit(entry) is None
    confirmed = store.confirm(entry.id, limit_shown=None)
    assert confirmed is not None and confirmed.body_limit == SAI_NO and confirmed.persons_mark is None


@pytest.mark.parametrize("shown", [True, None])
def test_a_mark_that_changed_while_the_page_was_open_stays_sais(shown) -> None:
    store = PersonalContextStore(persist=False)
    entry = _heard(store, "我對花生過敏。", None)
    assert shown_limit(entry) is True
    _heard(store, "我對花生過敏。", False)
    confirmed = store.confirm(entry.id, limit_shown=shown)
    assert confirmed is not None and confirmed.lifecycle == "CONFIRMED" and confirmed.body_limit == SAI_NO
    assert _in_prompt(store, DINNER, "words")


HABITS = [f"我習慣不{what}" for what in ("喝咖啡", "吃牛肉", "喝冰水", "吃宵夜", "吃內臟", "喝汽水", "吃生魚片")]


@pytest.mark.parametrize("by", ["service", "words"])
def test_a_yes_of_sai_alone_pushes_no_known_limit_out_and_takes_the_room_that_is_left(by) -> None:
    store = PersonalContextStore(persist=False)
    limits = ["懷孕二十週", "第二型糖尿病", "氣喘"]
    known = [_entry(store, text) for text in limits]
    habits = [_entry(store, text, SAI_YES, category="PREFERENCE", lifecycle="ADMITTED") for text in HABITS]
    for n, item in enumerate(known + habits):
        item.updated_at = f"2026-12-01T00:{n:02d}:00Z"
    chosen = _chosen_texts(store, DINNER, by)
    assert set(limits) < set(chosen) and len(chosen) == 8


def test_by_the_service_a_known_limit_that_only_sais_yes_brings_stands_behind_the_others() -> None:
    store = PersonalContextStore(persist=False)
    for text in ("手腕動過刀", *(f"膝蓋動過刀{n}" for n in range(8))):
        _entry(store, text)
    unclear = _entry(store, "打針會過敏", SAI_YES)
    assert limits_the_body(unclear)
    chosen = _chosen_texts(store, "這箱書我自己搬可以嗎", "service")
    assert len(chosen) == 8 and unclear.content not in chosen


KNOWN = ("對蝦子過敏", "膝蓋受過傷", "懷孕二十週", "晚餐不能吃蛋", "手腕動過刀")
UNKNOWN = ("手腕一轉就痛", "晚餐的花生要避開", "我不碰蜂蜜", "店裡的事先問我", "晚餐習慣七點吃", "用繁體中文回答")


@pytest.mark.parametrize("by", ["service", "words"])
@pytest.mark.parametrize("seed", range(150))
def test_whatever_sai_marks_every_limit_that_comes_without_its_marks_still_comes(seed, by) -> None:
    pick = random.Random(seed)
    items: list[PersonalContextItem] = []
    for n in range(pick.randint(3, 16)):
        text = pick.choice(KNOWN + UNKNOWN * 2) + "，" * pick.choice([0, 0, 5, 90, 300, 580, 900, 1500])
        items.append(
            PersonalContextItem(
                id=f"i{n:02d}",
                category=pick.choice(["CONSTRAINT", "CONSTRAINT", "PREFERENCE", "PROFILE", "LANGUAGE"]),
                title=f"T{n}",
                content=text,
                updated_at=f"2026-12-01T00:{pick.randint(0, 59):02d}:00Z",
                lifecycle=pick.choice(["CONFIRMED", "ADMITTED"]),
                metadata={"global_priority": True} if pick.random() < 0.05 else {},
            )
        )
    marked = [replace(i, body_limit=pick.choice([None, SAI_YES, SAI_YES, SAI_NO])) for i in items]
    question = pick.choice([DINNER, "這箱書我自己搬可以嗎", SHIP, "晚餐和膝蓋有什麼限制？"])
    chosen = []
    for rows in (items, marked):
        bearing = _retriever(Service()).bearing(question, items_to_rank(rows)) if by == "service" else None
        assert by == "words" or bearing is not None
        got = select_relevant_context(rows, request_text=question, bearing=bearing)
        places, room = (10, 1800) if by == "service" else (8, 1200)  # two can be added (ADR-160)
        assert len(got) <= places and sum(len(i.title) + len(i.content) for i in got) <= room
        chosen.append({i.id: i.content for i in got})
        if rows is items:
            limits = {
                i.id
                for i in items
                if limits_the_body(i) or (bearing or dict[str, float]()).get(i.id, 0) >= BODY_LIMIT_SCORE
            }
    before, after = chosen
    whole = {i.id for i in items if len(i.title) + len(i.content) <= 1200}
    assert limits & before.keys() <= after.keys()
    assert all(after[i] == before[i] for i in limits & before.keys() & whole)


@pytest.mark.parametrize("flag", [None, "true", 1, "", {}], ids=repr)
def test_an_answer_that_is_no_boolean_leaves_the_entry_unmarked(flag) -> None:
    assert _heard(PersonalContextStore(persist=False), f"{EPIPEN}.", flag).body_limit is None


def test_a_repeat_marks_an_unmarked_entry_but_not_one_with_other_words_or_the_persons_mark() -> None:
    store = PersonalContextStore(persist=False)
    old = _entry(store, f"{EPIPEN}.")
    assert _heard(store, f"{EPIPEN}.", True).body_limit == body_limit_mark(True, MARKED_BY_SAI)
    assert _heard(store, f"{EPIPEN}.", False).marked_a_limit
    store.mark_body_limit(old.id, False, by=MARKED_BY_PERSON)
    assert _heard(store, f"{EPIPEN}.", True).body_limit == NO
    other = store.create(category="CONSTRAINT", title="飲食", content="晚上七點以後吃飯", workspace_id=WORKSPACE)
    joined = _heard(store, f"{EPIPEN}!!", True, content="吃到堅果要打針", title="飲食")
    assert joined.id == other.id and joined.body_limit is None


def test_an_edited_text_keeps_a_yes_and_drops_a_no() -> None:
    store = PersonalContextStore(persist=False)
    for mark, kept in ((YES, YES), (NO, None)):
        assert store.correct(_entry(store, EPIPEN, mark).id, content="I carry a pen").body_limit == kept
        assert store.update_supersede(_entry(store, EPIPEN, mark).id, content="I carry a pen").body_limit == kept
        assert store.update_supersede(_entry(store, EPIPEN, mark).id, metadata={"a": 1}).body_limit == mark


def test_rows_from_before_the_mark_and_marks_of_another_shape_load_and_the_words_decide(tmp_path) -> None:
    old = {
        "id": "ctx_old", "workspace_id": WORKSPACE, "category": "CONSTRAINT", "title": "飲食", "content": "對花生過敏",
        "origin": "DECLARED", "created_at": "2026-01-01T00:00:00+00:00", "updated_at": "2026-01-01T00:00:00+00:00",
        "status": "active", "lifecycle": "CONFIRMED", "metadata": {},
    }  # fmt: skip
    shapes = [
        {"v": 2, "limit": False, "by": "person"},
        {"v": 1, "limit": "no", "by": "person"},
        "no",
        {"v": 1, "limit": False},
    ]
    rows = [old, *({**old, "id": f"ctx_{n}", "body_limit": shape} for n, shape in enumerate(shapes))]
    (tmp_path / "items.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    store = PersonalContextStore(persist_dir=tmp_path)
    items = store.list_active(workspace_id=WORKSPACE)
    assert len(items) == 5
    assert all(i.body_limit is None and limits_the_body(i) for i in items)
    store.mark_body_limit("ctx_old", False, by=MARKED_BY_PERSON)
    again = PersonalContextStore(persist_dir=tmp_path).get("ctx_old")
    assert again is not None and again.body_limit == NO
    stored = json.loads((tmp_path / "items.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert stored["body_limit"]["v"] == 1 and stored["workspace_id"] == WORKSPACE


def test_the_prompt_asks_for_the_mark_on_every_item() -> None:
    assert '"body_limit": false' in routing_system_prompt()


def test_the_prompt_asks_for_no_mark_on_a_limit_of_another_person() -> None:
    assert "It is null, never false, when the item states such a limit of another person" in routing_system_prompt()
    store = PersonalContextStore(persist=False)
    entry = _heard(store, "我女兒對花生過敏。", None)
    store.confirm(entry.id, limit_shown=shown_limit(entry))
    assert _in_prompt(store, DINNER, "words") and _in_prompt(store, DINNER, "service")


def test_the_running_sai_embeds_its_own_entries_ahead_and_no_guess(tmp_path) -> None:
    core = _core(tmp_path, {"source.a": ("Notes", "Water the plants.")})
    retriever, service = core.assembler.hybrid_retriever, Service()
    assert retriever is not None
    retriever.embedder, retriever.permit = service, lambda _chars: None
    for text, origin in (("對花生過敏", "DECLARED"), ("可能不吃魚", "INFERRED")):
        core.personal_context.create(
            category="CONSTRAINT", title="", content=text, origin=origin, workspace_id=core.workspace_id
        )
    retriever.warm()
    assert [t for t in service.sent if "對花生過敏" in t] and not [t for t in service.sent if "可能不吃魚" in t]


def test_entries_embedded_at_a_start_let_meaning_decide_the_first_question(monkeypatch) -> None:
    store = PersonalContextStore(persist=False)
    _entry(store, "對花生過敏")
    guess = _entry(store, "可能不吃花生", origin="INFERRED")
    service = Service()
    retriever = _retriever(service)
    retriever.entries = lambda: store.list_active(workspace_id=WORKSPACE)
    order: list[str] = []
    done = threading.Event()

    def build(_workspace: str) -> None:
        order.append(f"{len(service.sent)} sent")
        done.set()

    monkeypatch.setattr(retriever, "build", build)
    retrieval_service.prepare(retriever, WORKSPACE)
    assert done.wait(10) and order != ["0 sent"], "the entries come before the Library, which can take an hour"
    assert not any(guess.content in sent for sent in service.sent)
    before = len(service.sent)
    assert retriever.bearing(DINNER, items_to_rank(retriever.entries()))
    assert len(service.sent) == before + 1, "only the question itself is left to embed"


@pytest.mark.parametrize("host, permit", [("retrieval.sai.example", None), ("127.0.0.1", "no_grant")])
def test_nothing_is_embedded_ahead_without_a_grant_or_for_another_host(host, permit) -> None:
    store = PersonalContextStore(persist=False)
    _entry(store, "對花生過敏")
    service = Service(host)
    retriever = _retriever(service, lambda _tokens: permit)
    retriever.entries = lambda: store.list_active(workspace_id=WORKSPACE)
    retriever.warm()
    assert service.sent == []


def test_a_service_that_fails_at_a_start_does_not_stop_the_library(caplog) -> None:
    store = PersonalContextStore(persist=False)
    _entry(store, "對花生過敏")
    retriever = _retriever(Service(error=EmbeddingError("down 花生")))
    retriever.entries = lambda: store.list_active(workspace_id=WORKSPACE)
    retriever.warm()
    assert "花生" not in caplog.text and not retriever._embedding


def test_the_person_adds_a_marked_limit_and_changes_the_mark_over_http(tmp_path, monkeypatch) -> None:
    from sai.runtime import server

    core = _core(tmp_path, {"source.a": ("Notes", "Water the plants.")})
    store = core.personal_context
    monkeypatch.setattr(server, "_CORE", core)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.SaiRuntimeHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    def call(method: str, path: str, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        request = urllib.request.Request(
            f"http://127.0.0.1:{httpd.server_port}{path}", json.dumps(body).encode(), {"Content-Type": "application/json"}, method=method
        )  # fmt: skip
        try:
            with urllib.request.urlopen(request, timeout=10) as answer:
                return answer.status, json.load(answer)
        except urllib.error.HTTPError as exc:
            return exc.code, json.load(exc)

    try:
        limit = {"category": "CONSTRAINT", "title": EPIPEN, "content": EPIPEN, "body_limit": True}
        status, made = call("POST", "/v1/context", limit)
        assert status == 200 and made["item"]["body_limit"] == YES and made["item"]["body_limit_shown"] is True
        item_id = made["item"]["id"]
        stored = store.get(item_id)
        assert stored is not None and limits_the_body(stored)
        status, changed = call("PATCH", f"/v1/context/{item_id}", {"body_limit": False})
        assert status == 200 and changed["item"]["id"] == item_id and changed["item"]["body_limit"] == NO
        assert call("POST", "/v1/context", {**limit, "body_limit": "yes"})[0] == 400
        assert call("PATCH", f"/v1/context/{item_id}", {"body_limit": True, "content": "x"})[0] == 400
        assert call("PATCH", "/v1/context/ctx_none", {"body_limit": True})[0] == 404

        def guess() -> str:
            return store.create(
                category="CONSTRAINT", title="", content=WORK, origin="INFERRED", body_limit=SAI_NO,
                workspace_id=core.workspace_id,
            ).id  # fmt: skip

        for shown, kept in ({"body_limit_shown": False}, NO), ({"body_limit_shown": True}, SAI_NO), ({}, SAI_NO):
            for method, path, body in (
                ("POST", "/v1/claims/{}/confirm", {"version": 1}),
                ("PATCH", "/v1/context/{}", {"confirm": True}),
            ):
                one = guess()
                assert call(method, path.format(one), {**body, **shown})[0] == 200
                now = store.get(one)
                assert now is not None and (now.lifecycle, now.body_limit) == ("CONFIRMED", kept)
        one = guess()
        assert call("POST", f"/v1/claims/{one}/confirm", {"version": 1, "body_limit_shown": "no"})[0] == 400
        assert call("PATCH", f"/v1/context/{one}", {"confirm": True, "body_limit_shown": 0})[0] == 400
        assert call("POST", f"/v1/claims/{one}/reject", {"version": 1, "body_limit_shown": False})[0] == 400
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_a_question_during_the_warm_up_brings_the_limit_and_sends_no_entry_again() -> None:
    items = _entries(*SHELVES, ("CONSTRAINT", NUTS))
    service = Held(most=len(_KNOWN_TEXTS) + 49)
    retriever = _retriever(service)
    retriever.entries = lambda: items
    warming = threading.Thread(target=retriever.warm)
    warming.start()
    try:
        assert service.full.wait(30)
        bearing = retriever.bearing(DINNER, items)
        assert NUTS in [i.content for i in select_relevant_context(items, request_text=DINNER, bearing=bearing)]
    finally:
        service.go.set()
    warming.join(30)
    _settled(retriever)
    assert sum("書架第" in t or NUTS in t for t in service.sent) == len(items)


def test_an_entry_deleted_during_the_warm_up_is_not_sent_after_the_batch_under_way() -> None:
    items = _entries(*SHELVES[:300])
    service = Held(most=len(_KNOWN_TEXTS) + 49)
    retriever = _retriever(service)
    retriever.entries = lambda: items
    warming = threading.Thread(target=retriever.warm)
    warming.start()
    try:
        assert service.full.wait(30)
        before = len(service.sent)
        items = items[::2]
    finally:
        service.go.set()
    warming.join(30)
    _settled(retriever)
    kept = {i.content for i in items}
    after = service.sent[before + BEARING_BATCH :]
    assert after and all(sent.strip() in kept for sent in after)


@pytest.mark.parametrize("judged", ["all", "the habits"])
def test_food_habits_leave_a_place_to_the_limit_that_the_person_marked(judged) -> None:
    store = PersonalContextStore(persist=False)
    marked = _entry(store, "我隨身帶 EpiPen", YES)
    for _, habit in FOOD_HABITS:
        _entry(store, habit)
    items = store.list_active(workspace_id=WORKSPACE)
    bearing = _retriever(HabitsNearest()).bearing(DINNER, items)
    assert bearing is not None and len(bearing) == len(items)
    if judged != "all":
        del bearing[marked.id]
    chosen = select_relevant_context(items, request_text=DINNER, bearing=bearing)
    assert chosen[0].id == marked.id and len(chosen) == 8


def test_after_the_warm_up_a_question_works_out_the_leaning_of_no_entry(monkeypatch) -> None:
    items = _entries(*SHELVES[:300], ("CONSTRAINT", NUTS))
    retriever = _retriever(Service())
    retriever.entries = lambda: items
    retriever.warm()
    worked_out: list[list[float]] = []
    leaning = retriever._leaning

    def counted(vector: list[float]) -> Closeness:
        worked_out.append(vector)
        return leaning(vector)

    monkeypatch.setattr(retriever, "_leaning", counted)
    bearing = retriever.bearing(DINNER, items)
    assert bearing is not None and len(bearing) == len(items) and not worked_out


def test_a_known_limit_in_the_language_place_keeps_it_when_sai_marks_it() -> None:
    store = PersonalContextStore(persist=False)
    for n in range(8):
        _entry(store, f"膝蓋動過刀{n}" + "，" * 50)
    entry = _entry(store, "打針會過敏" + "，" * 330, category="LANGUAGE")
    before = _chosen_texts(store, "這箱書我自己搬可以嗎", "service")
    assert before[0] == entry.content
    store.mark_body_limit(entry.id, True, by=MARKED_BY_SAI)
    assert _chosen_texts(store, "這箱書我自己搬可以嗎", "service") == before


def test_a_limit_too_long_for_the_prompt_leaves_half_the_room_to_one_that_sai_marked() -> None:
    store = PersonalContextStore(persist=False)
    _entry(store, "過敏原檢測報告" + "，" * 1500)
    habit = _entry(store, "我習慣不喝咖啡" + "，" * 200, SAI_YES, category="PREFERENCE")
    assert habit.content in _chosen_texts(store, SHIP, "words")


def test_corrected_long_limits_are_stored_once_each_so_two_of_them_fit() -> None:
    store = PersonalContextStore(persist=False)
    texts = {f"對{food}過敏" + "，" * 370 for food in ("花生", "腰果")}
    for text in texts:
        personal_context_act(store, WORKSPACE, _entry(store, text[:5]).id, "correct", 1, text=text)
    assert set(_chosen_texts(store, DINNER, "words")) == texts
