"""SAI-787, SAI-788. Nothing the person does in the dialog silences a limit by accident, every guard of the consent holds,
a long entry is read whole, and the first question after a start brings the limits. Made-up people, fake services."""

from __future__ import annotations

import math
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import tomllib

from sai.knowledge.claims import ClaimError
from sai.models.call_log import current_scope
from sai.models.embedding import Embedded
from sai.runtime import body_examples, hybrid_retriever, limit_marks, personal_context
from sai.runtime.body_examples import VECTORS, stored_vectors
from sai.runtime.hybrid_retriever import _KNOWN_TEXTS
from sai.runtime.personal_context import (
    MARKED_BY_PERSON,
    MARKED_BY_SAI,
    PersonalContextStore,
    body_limit_mark,
    claim_key,
    items_to_rank,
    select_relevant_context,
)
from tests.knowledge.test_claim_store_library import _serve
from tests.test_sai_660_page_subject import _core
from tests.test_sai_735_context_by_meaning import ASKS, DINNER, WORKSPACE, Service, _retriever
from tests.test_sai_787_limits_in_other_words import (
    BUDGET,
    MUM,
    NUTS,
    SAI_YES,
    FakeRouter,
    Near,
    _consent,
    _held,
    _marks,
    _run,
    _store,
)

pytestmark = pytest.mark.quick

OWN, CHILD, CHILD_IN_OTHER_WORDS = "對花生過敏", "女兒對花生過敏", "女兒吃到堅果臉會腫起來"


def _comes(store: PersonalContextStore, retriever: Any, question: str = DINNER) -> set[str]:
    items = store.list_active(workspace_id=WORKSPACE)
    bearing = retriever.bearing(question, items_to_rank(items)) if retriever else None
    return {i.content for i in select_relevant_context(items, request_text=question, bearing=bearing)}


@pytest.mark.parametrize("text", [OWN, CHILD, CHILD_IN_OTHER_WORDS, NUTS])
def test_a_box_without_a_tick_leaves_what_the_text_says_and_is_not_asked_again(tmp_path, text) -> None:
    store = _store(tmp_path, text)
    before = [_comes(store, retriever) for retriever in (None, _retriever(Near()))]
    (item,) = store.list_active(workspace_id=WORKSPACE)
    store.mark_body_limit(item.id, True, by=MARKED_BY_SAI)
    store.mark_body_limit(item.id, None, by=MARKED_BY_PERSON)
    again = PersonalContextStore(persist=True, persist_dir=tmp_path)
    assert _held(again) == {text: None}
    assert [_comes(again, retriever) for retriever in (None, _retriever(Near()))] == before
    assert before[1] == {text}
    assert limit_marks.to_confirm(again, WORKSPACE) == limit_marks.to_mark(again, WORKSPACE) == []


HOUSEMATE = "室友一碰到貓就喘"


@pytest.mark.parametrize("ticked", [True, False])
def test_a_tick_keeps_a_limit_of_another_person_that_only_sai_knows_and_no_tick_loses_it(ticked) -> None:
    """The service does not know this text either, so the dialog must say what a box without a tick costs."""
    store = _store(None, HOUSEMATE)
    (item,) = store.list_active(workspace_id=WORKSPACE)
    store.mark_body_limit(item.id, True, by=MARKED_BY_SAI)
    assert [_comes(store, r) for r in (None, _retriever(Near()))] == [{HOUSEMATE}] * 2
    assert [i.content for i in limit_marks.to_confirm(store, WORKSPACE)] == [HOUSEMATE]
    store.mark_body_limit(item.id, True if ticked else None, by=MARKED_BY_PERSON)
    assert [_comes(store, r) for r in (None, _retriever(Near()))] == [{HOUSEMATE} if ticked else set()] * 2


@pytest.mark.parametrize("answer", [True, False])
def test_a_box_without_a_tick_in_an_older_window_changes_no_answer_of_the_person(answer) -> None:
    store = _store(None, NUTS)
    (item,) = store.list_active(workspace_id=WORKSPACE)
    store.mark_body_limit(item.id, answer, by=MARKED_BY_PERSON)
    store.mark_body_limit(item.id, None, by=MARKED_BY_PERSON)
    assert _held(store) == {NUTS: body_limit_mark(answer, MARKED_BY_PERSON)}


def test_an_entry_that_the_words_name_is_not_in_the_list_to_confirm() -> None:
    store = _store(None, OWN, CHILD, NUTS)
    for item in store.list_active(workspace_id=WORKSPACE):
        store.mark_body_limit(item.id, True, by=MARKED_BY_SAI)
    assert [i.content for i in limit_marks.to_confirm(store, WORKSPACE)] == [NUTS]


def test_the_route_takes_back_only_the_mark_of_sai(tmp_path, monkeypatch) -> None:
    import httpx

    core = _core(tmp_path, {"source.a": ("Notes", "Water the plants.")})
    item = core.personal_context.create(category="CONSTRAINT", title="", content=NUTS, workspace_id=core.workspace_id)
    core.personal_context.mark_body_limit(item.id, True, by=MARKED_BY_SAI)
    httpd, base = _serve(monkeypatch, core)
    try:
        url = f"{base}/v1/context/{item.id}"
        assert httpx.patch(url, json={"body_limit": None}).json()["item"]["body_limit"] is None
        assert httpx.patch(url, json={"body_limit": "no"}).status_code == 400
        assert httpx.patch(url, json={"body_limit": False}).json()["item"]["body_limit"]["by"] == MARKED_BY_PERSON
        assert httpx.patch(url, json={"body_limit": None}).json()["item"]["body_limit"]["limit"] is False
    finally:
        httpd.shutdown()


@pytest.mark.parametrize("name", ["purpose", "provider", "egress_host", "models", "scope"])
def test_a_consent_that_differs_in_one_point_sends_nothing(name) -> None:
    store, router = _store(), FakeRouter(_marks)
    body = _consent(store, router)
    body["consent"][name] = ["another"] if name == "models" else "another"
    with pytest.raises(ClaimError):
        limit_marks.start(store, router, WORKSPACE, body)
    assert router.requests == []


def test_an_answer_of_another_service_is_not_taken() -> None:
    store = _store()
    assert _run(store, FakeRouter(_marks, answers_as="another"))["state"] == "failed"
    assert set(_held(store).values()) == {None}


class TwoModels(FakeRouter):
    """The first model is out of quota, and `meanwhile` happens before the second one is asked."""

    def __init__(self, meanwhile: Any) -> None:
        super().__init__(_marks)
        self.meanwhile = meanwhile
        self.providers = {"fakeprov": SimpleNamespace(base_url="https://one.example/v1", model="m1")}

    def model_chain(self, _provider: str, _capability: str | None = None) -> list[str]:
        return ["m1", "m2"]

    def generate_request(self, request: Any, task_type: Any = None, **kw: Any) -> Any:
        answer = super().generate_request(request, task_type, **kw)
        if kw["model"] == "m1":
            answer.status, answer.error, answer.error_code = "error", "used up", "QUOTA_EXHAUSTED"
            self.meanwhile(self)
        return answer


def test_an_entry_deleted_between_two_models_does_not_go_to_the_second() -> None:
    store = _store()
    mum = next(i for i in store.list_active(workspace_id=WORKSPACE) if i.content == MUM)
    router = TwoModels(lambda _router: store.deactivate(mum.id))
    assert _run(store, router)["answered"] == 2
    assert MUM in router.requests[0].prompt
    assert router.calls[-1]["model"] == "m2" and MUM not in router.requests[-1].prompt


def test_a_service_that_moves_to_another_host_during_a_run_gets_nothing_more() -> None:
    store = _store()
    router = TwoModels(lambda r: setattr(r.providers["fakeprov"], "base_url", "https://two.example/v1"))
    ended = _run(store, router)
    assert (ended["state"], ended["error"], len(router.requests)) == ("failed", "host_changed", 1)
    assert set(_held(store).values()) == {None}


def test_a_stop_between_two_models_asks_no_second_one() -> None:
    store = _store()
    router = TwoModels(lambda _router: limit_marks.cancel(store, limit_marks._runs[store].id))
    ended = _run(store, router)
    assert (ended["state"], len(router.requests)) == ("cancelled", 1)
    assert set(_held(store).values()) == {None}


FILLER = "今天整理了書架，把小說和食譜分開放。" * 70


def test_a_long_entry_is_read_whole_and_a_limit_at_its_end_counts() -> None:
    store, router = _store(None, FILLER + NUTS), FakeRouter(_marks)
    assert len(FILLER) > limit_marks.WHOLE_CHARS
    done = _run(store, router)
    assert (done["answered"], done["limits"]) == (1, 1)
    assert "".join(str(r.prompt) for r in router.requests).count(NUTS) >= 1


@pytest.mark.parametrize("after", ["", FILLER])
@pytest.mark.parametrize("by_person", [False, True])
@pytest.mark.parametrize("limit", [NUTS, OWN])
def test_the_prompt_gets_the_part_of_a_long_entry_that_states_the_limit(limit, by_person, after) -> None:
    store = _store(None, f"{FILLER}第 3 頁，{limit}。{after}")
    _store_other(store)
    if limit == NUTS:
        assert _run(store, FakeRouter(_marks))["limits"] == 1
        (item,) = limit_marks.to_confirm(store, WORKSPACE)
        if by_person:
            store.mark_body_limit(item.id, True, by=MARKED_BY_PERSON)
    for question in (DINNER, "店面的燈要換哪一種"):
        items = store.list_active(workspace_id=WORKSPACE)
        chosen = select_relevant_context(items, request_text=question)
        assert any(limit in i.content for i in chosen)
        assert sum(len(i.title) + len(i.content) for i in chosen) <= 1200
    assert any(limit in text for text in _comes(store, _retriever(Near())))


@pytest.mark.parametrize("at", [900, 1000, 1100, 1300, 3000])
@pytest.mark.parametrize("limit", [NUTS, MUM])
def test_a_limit_anywhere_in_a_long_entry_comes_once_it_is_marked(limit, at) -> None:
    """The model gives no mark for a limit of another person (MUM). The dialog tells the person to mark it by hand."""
    store = _store(None, f"{(FILLER * 3)[:at]}{limit}。{FILLER}")
    _store_other(store)
    _run(store, FakeRouter(_marks))
    (item,) = [i for i in store.list_active(workspace_id=WORKSPACE) if limit in i.content]
    assert item.marked_a_limit is (limit == NUTS)
    store.mark_body_limit(item.id, True, by=MARKED_BY_PERSON)
    assert any(limit in text for text in _comes(store, None))


def test_a_long_entry_about_food_with_an_injury_at_its_end_comes_with_a_question_about_the_body() -> None:
    store = _store(None, f"花生{FILLER * 2}膝蓋受過傷")
    assert len(_comes(store, _retriever(Near()), "這箱書我自己搬可以嗎")) == 1


def _store_other(store: PersonalContextStore) -> None:
    """An allergy of 550 characters, which leaves a long entry about half of the room."""
    text = "對蝦子過敏" + "，" * 545
    store.create(category="CONSTRAINT", title="蝦子", content=text, workspace_id=WORKSPACE)


def test_an_edited_long_entry_is_not_cut_at_the_place_of_the_older_text() -> None:
    store = _store(None, FILLER + NUTS)
    _run(store, FakeRouter(_marks))
    (item,) = store.list_active(workspace_id=WORKSPACE)
    changed = store.update_supersede(item.id, content=NUTS + FILLER)
    assert personal_context.limit_text(changed) == NUTS + FILLER


@pytest.mark.parametrize("length", [1190, 1200, 1201, 2200, 2201, 5000])
def test_the_parts_hold_every_character_and_a_sentence_at_a_cut_whole(length) -> None:
    text = "".join(chr(0x4E00 + n) for n in range(length))
    item = _store(None, text).list_active(workspace_id=WORKSPACE)[0]
    parts = limit_marks._parts(item)
    sentences = {text[at : at + 100] for at in range(length - 99)}
    assert all(any(s in part for part in parts) for s in sentences)


def test_a_long_entry_that_was_read_in_part_gets_no_mark_and_is_asked_again(monkeypatch) -> None:
    monkeypatch.setattr(limit_marks, "BATCH", 1)
    store = _store(None, FILLER + BUDGET)
    still, calls = limit_marks._still, []

    def gone_once(*args: Any) -> list[Any]:
        calls.append(args)
        return [] if len(calls) == 3 else still(*args)  # the second part finds the entry changed

    monkeypatch.setattr(limit_marks, "_still", gone_once)
    assert _run(store, FakeRouter(_marks))["answered"] == 0
    assert len(limit_marks.to_mark(store, WORKSPACE)) == 1


def test_a_stop_after_the_last_answer_keeps_the_marks_out(monkeypatch) -> None:
    store, whole = _store(), limit_marks._whole

    def stopped(marks: list[bool | None]) -> bool | None:
        limit_marks.cancel(store, limit_marks._runs[store].id)
        return whole(marks)

    monkeypatch.setattr(limit_marks, "_whole", stopped)
    assert _run(store, FakeRouter(_marks))["state"] == "cancelled"
    assert set(_held(store).values()) == {None}


def test_an_answer_about_another_text_is_not_written() -> None:
    store = _store(None, NUTS)
    (item,) = store.list_active(workspace_id=WORKSPACE)
    assert store.take_limit_answers({item.id: ("the key of an older text", False, 0)}) == []
    assert [i.body_limit for i in store.take_limit_answers({item.id: (claim_key(item), True, 0)})] == [SAI_YES]


def test_each_call_is_in_the_call_log_under_the_run() -> None:
    seen = []

    class Logged(FakeRouter):
        def generate_request(self, request: Any, task_type: Any = None, **kw: Any) -> Any:
            seen.append((current_scope().run_id, task_type))
            return super().generate_request(request, task_type, **kw)

    ended = _run(_store(), Logged(_marks))
    assert seen == [(f"limit-marks-{ended['id']}", limit_marks.PURPOSE)]


def _unit(first: int, *parts: float) -> list[float]:
    """A vector with these closenesses to three groups of examples, and the rest of its length elsewhere."""
    vector = [0.0] * Service.dim
    vector[first : first + 3] = parts
    vector[10 if first else 9] = math.sqrt(1 - sum(p * p for p in parts))
    return vector


class Placed(Service):
    """Texts at given closenesses: `about` to the examples of food, the body and the rest."""

    def __init__(self, about: dict[str, tuple[float, float, float]]) -> None:
        super().__init__()
        self.about = about

    def _vector(self, text: str) -> list[float]:
        for part, close in self.about.items():
            if part in text and text not in _KNOWN_TEXTS:
                return _unit(ASKS if text.startswith("Instruct") else 0, *close)
        return super()._vector(text)


FOOD, BOTH_NEAR, BOTH_FAR = "明天請客", "週末兩天", "整理院子"
QUESTION_PLACES = {FOOD: (0.6, 0.2, 0.3), BOTH_NEAR: (0.51, 0.6, 0.3), BOTH_FAR: (0.49, 0.6, 0.3)}


@pytest.mark.parametrize(
    ("entry", "question", "comes"),
    [
        ((0.2, 0.6, 0.3), FOOD, False),  # clearly only about the body
        ((0.51, 0.6, 0.3), FOOD, True),  # not clearly only about the body
        ((0.49, 0.6, 0.3), FOOD, False),
        ((0.6, 0.2, 0.3), BOTH_NEAR, True),  # the question touches both
        ((0.6, 0.2, 0.3), BOTH_FAR, False),
    ],
)
def test_a_limit_or_a_question_that_is_not_clearly_of_one_kind_counts_for_both(entry, question, comes) -> None:
    store = _store(None, "甲條目")
    retriever = _retriever(Placed({**QUESTION_PLACES, "甲條目": entry}))
    assert (_comes(store, retriever, question) == {"甲條目"}) is comes


def test_when_there_is_no_room_the_limits_of_the_clearer_kind_go_first() -> None:
    clear, unclear = [f"甲{n}" for n in range(4)], [f"乙{n}" for n in range(8)]
    store = _store(None, *unclear, *clear)
    retriever = _retriever(Placed({**QUESTION_PLACES, "甲": (0.6, 0.2, 0.3), "乙": (0.6, 0.59, 0.3)}))
    came = _comes(store, retriever, FOOD)
    assert len(came) == 8 and set(clear) <= came


LEANS_BODY, LEANS_LITTLE, AS_NEAR = "週末爬山", "一週菜單", "兩天露營"
LEANINGS = {LEANS_BODY: (0.51, 0.6, 0.3), LEANS_LITTLE: (0.55, 0.6, 0.3), AS_NEAR: (0.6, 0.6, 0.3)}


@pytest.mark.parametrize(
    ("question", "each", "body", "food"),
    [
        (LEANS_BODY, 5, 5, 3),
        (LEANS_BODY, 8, 8, 0),
        (LEANS_BODY, 10, 8, 0),
        (LEANS_LITTLE, 5, 5, 3),
        (LEANS_LITTLE, 8, 6, 2),
        (AS_NEAR, 5, 4, 4),
        (AS_NEAR, 8, 4, 4),
        (AS_NEAR, 10, 4, 4),
        (FOOD, 10, 0, 8),
    ],
)
@pytest.mark.parametrize("mark", [None, SAI_YES, body_limit_mark(True, MARKED_BY_PERSON)])
def test_more_limits_than_places_bring_those_of_the_kind_the_question_is_nearest_to(
    question, each, body, food, mark
) -> None:
    store = PersonalContextStore(persist=False)
    for n in range(each):
        for text in (f"膝{n}", f"食{n}"):
            store.create(category="CONSTRAINT", title="", content=text, body_limit=mark, workspace_id=WORKSPACE)
    places = {**QUESTION_PLACES, **LEANINGS, "膝": (0.2, 0.6, 0.3), "食": (0.6, 0.2, 0.3)}
    came = _comes(store, _retriever(Placed(places)), question)
    assert (sum("膝" in t for t in came), sum("食" in t for t in came)) == (body, food)


def test_the_places_are_counted_among_limits_of_the_same_standing() -> None:
    """Entries that only look like a limit on the body are nearest to the question, and take no place of the marked ones."""
    store = PersonalContextStore(persist=False)
    for text in [*(f"像{n}" for n in range(6)), *(f"膝{n}" for n in range(5)), *(f"食{n}" for n in range(5))]:
        mark = None if "像" in text else body_limit_mark(True, MARKED_BY_PERSON)
        store.create(category="CONSTRAINT", title="", content=text, body_limit=mark, workspace_id=WORKSPACE)
    places = {**LEANINGS, "膝": (0.2, 0.6, 0.3), "食": (0.6, 0.2, 0.3), "像": (0.1, 0.7, 0.3)}
    came = _comes(store, _retriever(Placed(places)), LEANS_LITTLE)
    assert sorted(t[0] for t in came) == ["膝"] * 5 + ["食"] * 3


def test_limits_that_are_marked_or_named_go_before_entries_that_only_look_like_one() -> None:
    store = PersonalContextStore(persist=False)
    confirmed, named = [f"食{n}" for n in range(3)], [f"對第{n}種東西過敏" for n in range(3)]
    for n, text in enumerate([*confirmed, *named, *(f"像{n}" for n in range(10))]):
        mark = body_limit_mark(True, MARKED_BY_PERSON) if n < len(confirmed) else None
        store.create(category="CONSTRAINT", title="", content=text, body_limit=mark, workspace_id=WORKSPACE)
    limit, looks = (0.4, 0.6, 0.3), (0.6, 0.2, 0.3)  # of the farther kind, and of the kind the question is about
    places = {**LEANINGS, "食": limit, "對第": limit, "像": looks}
    came = _comes(store, _retriever(Placed({**places, LEANS_BODY: (0.6, 0.55, 0.3)})), LEANS_BODY)
    assert len(came) == 8 and {*confirmed, *named} <= came


def test_the_first_question_brings_the_limit_from_a_slow_service_with_nothing_warmed(monkeypatch) -> None:
    service = Near(seconds=0.25)
    monkeypatch.setattr(hybrid_retriever, "stored_vectors", lambda texts: [service._vector(t) for t in texts])
    assert _comes(_store(None, NUTS, BUDGET), _retriever(service)) == {NUTS}
    assert sum(text in _KNOWN_TEXTS for text in service.sent) == 1


def test_the_stored_vectors_are_those_of_the_examples_and_serve_no_other_model() -> None:
    stored = stored_vectors(_KNOWN_TEXTS)
    assert len(stored) == len(_KNOWN_TEXTS), "run: python scripts/body_limit_eval.py examples"
    assert all(abs(math.sqrt(sum(x * x for x in v)) - 1) < 0.01 for v in stored)
    assert stored_vectors([*_KNOWN_TEXTS[:-1], "another"]) == []
    assert hybrid_retriever._stored_for(stored[0]) == stored
    assert hybrid_retriever._stored_for(stored[1]) == hybrid_retriever._stored_for([1.0]) == []


@pytest.mark.parametrize("damage", ["missing", "empty", "short", "one vector changed", "longer"])
def test_a_damaged_file_of_vectors_costs_time_and_no_limit(damage, monkeypatch, tmp_path) -> None:
    raw, first = VECTORS.read_bytes(), stored_vectors(_KNOWN_TEXTS)[0]
    made = {
        "empty": b"",
        "short": raw[:-1],
        "one vector changed": raw[:-2048] + raw[32 : 32 + 2048],
        "longer": raw + b"0" * 10,
    }
    broken = tmp_path / "broken.vectors"
    if damage in made:
        broken.write_bytes(made[damage])
    monkeypatch.setattr(hybrid_retriever, "VECTORS", broken)
    monkeypatch.setattr(body_examples, "VECTORS", broken)
    assert hybrid_retriever._stored_for(first) == []
    service = Near()
    assert _comes(_store(None, NUTS, BUDGET), _retriever(service)) == {NUTS}
    assert sum(text in _KNOWN_TEXTS for text in service.sent) == len(_KNOWN_TEXTS)


def test_an_installed_package_holds_the_vectors() -> None:
    root = Path(__file__).resolve().parents[1]
    packaged = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["setuptools"][
        "package-data"
    ]
    assert VECTORS in [file for pattern in packaged["sai"] for file in (root / "sai").glob(pattern)]


def test_an_entry_is_not_compared_with_examples_of_other_model_files() -> None:
    """The files change while the examples are embedded. The vectors of the older files are then gone, and no entry is
    judged with a part of the examples."""

    class Changing(Near):
        def embed(self, texts: list[str]) -> Embedded:
            made = super().embed(texts)
            if NUTS in "".join(texts) and self.fingerprint == "one":
                self.fingerprint = "two"
                return Embedded(made.vectors, made.tokens, "two")
            return made

    retriever, store = _retriever(Changing()), _store(None, NUTS, BUDGET)
    _comes(store, retriever)
    until = time.monotonic() + 5
    while retriever._embedding and time.monotonic() < until:
        time.sleep(0.01)
    assert len(retriever._known) == len(_KNOWN_TEXTS)
    assert _comes(store, retriever) == {NUTS}


def test_a_write_that_fails_says_so(monkeypatch, tmp_path) -> None:
    def short(*_a: Any) -> bool:
        raise OSError("short write")

    store = _store(tmp_path)
    monkeypatch.setattr(personal_context, "append_jsonl_lines", short)
    assert _run(store, FakeRouter(_marks))["error"] == "not_saved"
