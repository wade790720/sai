"""SAI-787, SAI-788. Nothing the person does in the dialog silences a limit by accident, every guard of the consent holds,
a long entry is read whole, and the first question after a start brings the limits. Made-up people, fake services."""

from __future__ import annotations

import math
import time
from types import SimpleNamespace
from typing import Any

import pytest

from sai.knowledge.claims import ClaimError
from sai.models.call_log import current_scope
from sai.models.embedding import Embedded
from sai.runtime import hybrid_retriever, limit_marks, personal_context
from sai.runtime.body_examples import stored_vectors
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


FILLER = "今天整理了書架，把小說和食譜分開放。" * 70


def test_a_long_entry_is_read_whole_and_a_limit_at_its_end_counts() -> None:
    store, router = _store(None, FILLER + NUTS), FakeRouter(_marks)
    assert len(FILLER) > limit_marks.PART_CHARS
    done = _run(store, router)
    assert (done["answered"], done["limits"]) == (1, 1)
    assert "".join(str(r.prompt) for r in router.requests).count(NUTS) >= 1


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
    assert store.take_limit_answers({item.id: ("the key of an older text", False)}) == []
    assert [i.body_limit for i in store.take_limit_answers({item.id: (claim_key(item), True)})] == [SAI_YES]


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
