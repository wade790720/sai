"""SAI-777. Every entry of 關於你 is a candidate for an answer, for a merge and for the star map, however many newer ones
there are. The people and the retrieval service are made up."""

from __future__ import annotations

import itertools
import threading
import time

import pytest

from sai.models.embedding import Embedded
from sai.runtime import hybrid_retriever, personal_context
from sai.runtime.domain_candidate import DomainCandidateStore, DomainObservation, SupportKind
from sai.runtime.domain_formation import DomainFormationService
from sai.runtime.domain_signal import DomainSignalStore
from sai.runtime.hybrid_retriever import _KNOWN_TEXTS
from sai.runtime.personal_context import (
    BODY_LIMIT_SCORE,
    PersonalContextItem,
    PersonalContextStore,
    select_relevant_context,
)
from sai.runtime.schema import SaiRequest
from sai.runtime.session import ConversationSession
from sai.runtime.world_graph import PersonalWorldGraphService
from sai.runtime.world_router import PersonalWorldRouter, WorldRouterInput
from tests.test_living_003 import FakeRouter
from tests.test_sai_660_page_subject import _core
from tests.test_sai_735_context_by_meaning import DINNER, PEANUTS, WORKSPACE, Service, _retriever

pytestmark = pytest.mark.quick


SECONDS = itertools.count()


def _later() -> str:
    n = next(SECONDS)
    return f"2026-01-01T{n // 3600:02d}:{n // 60 % 60:02d}:{n % 60:02d}+00:00"


@pytest.fixture(autouse=True)
def _a_second_apart(monkeypatch):
    monkeypatch.setattr(personal_context, "_utcnow", _later)


def _newer(store: PersonalContextStore, count: int, origin: str, workspace: str = WORKSPACE) -> None:
    for n in range(count):
        store.create(
            category="PREFERENCE",
            title=f"擺設 {n}",
            content=f"書架第 {n} 格放小說",
            origin=origin,
            workspace_id=workspace,
        )


def _region(store: DomainCandidateStore, label: str) -> str:
    formed = store.form_or_reinforce(
        workspace_id=WORKSPACE,
        label=label,
        observation=DomainObservation(SupportKind.EXPLICIT_USER_NAMED, "run", explicit_user_named=True),
    )
    assert formed is not None
    formed.updated_at = _later()
    return formed.id


@pytest.mark.parametrize("by", ["service", "words"])
@pytest.mark.parametrize("origin", ["INFERRED", "DECLARED"])
@pytest.mark.parametrize("newer", [199, 200, 1000])
def test_the_allergy_reaches_the_prompt_after_any_number_of_newer_entries(
    tmp_path, monkeypatch, newer, origin, by
) -> None:
    monkeypatch.setattr(hybrid_retriever, "BEARING_SECONDS", 30)
    core = _core(tmp_path, {"source.a": ("Notes", "Water the plants.")})
    store = core.assembler.personal_context
    assert store is not None
    workspace = core.assembler.workspace_id
    store.create(category="CONSTRAINT", title="飲食", content=PEANUTS, workspace_id=workspace)
    _newer(store, newer, origin, workspace)
    service = Service()
    if by == "service":
        core.assembler.hybrid_retriever = _retriever(service)
        core.assembler.hybrid_retriever.index_root = tmp_path / "index"
    prompt = str(core.assembler.assemble(SaiRequest(input=DINNER), ConversationSession()))
    assert PEANUTS in prompt
    assert any(PEANUTS in sent for sent in service.sent) == (by == "service")
    if origin == "INFERRED":
        assert "書架第" not in prompt and not any("書架第" in sent for sent in service.sent)


def test_the_router_is_shown_the_entry_and_the_region_the_turn_is_about_however_old() -> None:
    store = PersonalContextStore(persist=False)
    store.create(category="GOAL", title="陶藝開課", content="想開一門陶藝課", workspace_id=WORKSPACE)
    _newer(store, 300, "DECLARED")
    regions = DomainCandidateStore(persist=False)
    _region(regions, "陶藝教學")
    for n in range(300):
        _region(regions, f"擺設{n}")
    model = FakeRouter({"self_items": [], "domain_signals": []})
    PersonalWorldRouter(
        workspace_id=WORKSPACE, personal_context=store, domain_candidates=regions, router=model, enabled=True
    ).route(
        WorldRouterInput(
            workspace_id=WORKSPACE, thread_id="t", run_id="r", user_text="我的陶藝課要怎麼排", assistant_text="好"
        )
    )
    lines = model.requests[0].prompt.splitlines()
    assert "- 陶藝開課" in lines and "- 陶藝教學" in lines


def test_a_new_topic_joins_the_oldest_region_and_is_supported_by_the_oldest_entry() -> None:
    store = PersonalContextStore(persist=False)
    old = store.create(category="GOAL", title="陶藝開課", content="想開一門陶藝課", workspace_id=WORKSPACE)
    _newer(store, 600, "DECLARED")
    regions, signals = DomainCandidateStore(persist=False), DomainSignalStore(persist=False)
    _region(regions, "陶藝釉藥配方")
    for n in range(600):
        _region(regions, f"擺設{n}")
    formation = DomainFormationService(
        workspace_id=WORKSPACE, personal_context=store, domain_signals=signals, domain_candidates=regions
    )
    assert formation.existing_domain_label("陶藝釉藥配方筆記") == "陶藝釉藥配方"
    signal = signals.record(workspace_id=WORKSPACE, label="陶藝", origin="INFERRED", reason="", run_id="other")
    assert formation._matching_self_ref(signal) == old.id


def test_the_lists_that_name_no_limit_give_everything() -> None:
    store, signals = PersonalContextStore(persist=False), DomainSignalStore(persist=False)
    _newer(store, 201, "DECLARED")
    for n in range(51):
        signals.record(workspace_id=WORKSPACE, label=f"擺設{n}", origin="INFERRED", reason="", run_id=f"r{n}")
    assert len(store.list_by_category("PREFERENCE", workspace_id=WORKSPACE)) == 201
    assert len(signals.list_recent(workspace_id=WORKSPACE)) == 51


def test_other_model_files_lead_to_other_leanings() -> None:
    """How a text leans is kept between questions, and holds only for the model files that made its vector."""
    store = PersonalContextStore(persist=False)
    store.create(category="CONSTRAINT", title="", content="手腕一轉就痛", workspace_id=WORKSPACE)
    items = store.list_active(workspace_id=WORKSPACE)

    class OtherFiles(Service):
        def _vector(self, text: str) -> list[float]:
            return super()._vector(text.replace("手腕", "晚餐") if self.fingerprint == "two" else text)

    service = OtherFiles()
    retriever = _retriever(service)
    assert not any((retriever.bearing(DINNER, items) or {}).values())
    service.fingerprint = "two"
    retriever.bearing(DINNER, items)  # learns that the files changed; words decide this turn
    assert retriever.bearing(DINNER, items)


def test_the_star_map_holds_every_entry_and_every_region() -> None:
    store, regions = PersonalContextStore(persist=False), DomainCandidateStore(persist=False)
    _newer(store, 1001, "DECLARED")
    for n in range(501):
        _region(regions, f"擺設{n}")
    graph = PersonalWorldGraphService(workspace_id=WORKSPACE, personal_context=store, domain_candidates=regions).build()
    assert (len(graph["self_items"]), len(graph["domains"])) == (1001, 501)
    assert len(regions.list_all(workspace_id=WORKSPACE)) == 501


#: A limit that no health word names, so only its closeness to eating brings it.
NUTS = "吃到堅果喉嚨會腫起來，花生也是"
#: Before main cut the list off at the newest 200 entries, a question was decided by meaning after so many texts.
MAINS_TEXTS = len(_KNOWN_TEXTS) + 200


class Held(Service):
    """Answers questions, and holds the call that would take the embedded entries over `most` until it is let go."""

    def __init__(self, most: int = MAINS_TEXTS) -> None:
        super().__init__()
        self.most, self.embedded = most, 0
        self.full, self.go = threading.Event(), threading.Event()

    def embed(self, texts: list[str]) -> Embedded:
        if not texts[0].startswith("Instruct"):
            if self.embedded + len(texts) > self.most:
                self.full.set()
                assert self.go.wait(30)
            self.embedded += len(texts)
        return super().embed(texts)


def _entries(*rows: tuple[str, str], lifecycle: str = "CONFIRMED") -> list[PersonalContextItem]:
    store = PersonalContextStore(persist=False)
    for category, content in rows:
        store.create(category=category, title="", content=content, workspace_id=WORKSPACE, lifecycle=lifecycle)
    return store.list_active(workspace_id=WORKSPACE)


def _contents(items: list[PersonalContextItem], question: str, bearing: dict[str, float] | None) -> list[str]:
    return [i.content for i in select_relevant_context(items, request_text=question, bearing=bearing)]


SHELVES = [("PREFERENCE", f"書架第 {n} 格放小說") for n in range(1000)]
OLD_LIMITS = [("CONSTRAINT", f"出門第 {n} 步先鎖門") for n in range(600)]


@pytest.mark.parametrize("old", [SHELVES, OLD_LIMITS], ids=["other entries", "confirmed limits"])
def test_a_limit_no_word_names_comes_after_no_more_texts_than_when_only_200_entries_counted(old) -> None:
    newer = _entries(*SHELVES[:199])
    items = [*newer, *_entries(("CONSTRAINT", NUTS), lifecycle="ADMITTED"), *_entries(*old)]
    service = Held()
    retriever = _retriever(service)
    try:
        retriever.bearing(DINNER, items)
        assert service.full.wait(30)
        assert NUTS in _contents(items, DINNER, retriever.bearing(DINNER, items))
    finally:
        service.go.set()


def test_among_the_newest_limits_the_confirmed_one_that_no_word_names_is_embedded_first() -> None:
    known = _entries(*(("CONSTRAINT", f"對第 {n} 種花生過敏") for n in range(99)))
    unconfirmed = _entries(*OLD_LIMITS[:100], lifecycle="ADMITTED")
    service = Held(most=len(_KNOWN_TEXTS) + hybrid_retriever.BEARING_BATCH)
    try:
        _retriever(service).bearing(DINNER, [*known, *unconfirmed, *_entries(("CONSTRAINT", NUTS))])
        assert any(NUTS in sent for sent in service.sent)
    finally:
        service.go.set()


def test_a_first_question_that_runs_out_of_time_is_judged_by_what_is_embedded_and_by_words_for_the_rest() -> None:
    items = _entries(*SHELVES[:100], ("PROFILE", "爬山要帶水"), *SHELVES[100:400], ("CONSTRAINT", NUTS))
    service = Held(most=len(_KNOWN_TEXTS) + 49)
    started = time.monotonic()
    bearing = _retriever(service).bearing("晚餐後爬山", items)
    waited = time.monotonic() - started
    service.go.set()
    assert bearing is not None and 0 < len(bearing) < len(items)
    assert _contents(items, "晚餐後爬山", bearing)[:2] == [NUTS, "爬山要帶水"]
    assert waited < hybrid_retriever.BEARING_SECONDS + 1


def test_a_limit_added_while_the_others_are_embedded_does_not_wait_for_them(monkeypatch) -> None:
    items = _entries(*SHELVES[:400])
    service = Held(most=len(_KNOWN_TEXTS) + 49)
    retriever = _retriever(service)
    monkeypatch.setattr(hybrid_retriever, "BEARING_SECONDS", 0.2)
    retriever.bearing(DINNER, items)
    assert service.full.wait(30)
    monkeypatch.setattr(hybrid_retriever, "BEARING_SECONDS", 30)
    items = [*_entries(("CONSTRAINT", NUTS)), *items]
    threading.Timer(0.2, service.go.set).start()
    assert NUTS in _contents(items, DINNER, retriever.bearing(DINNER, items))


def _settled(retriever: hybrid_retriever.HybridRetriever) -> None:
    until = time.monotonic() + 30
    while retriever._embedding:
        assert time.monotonic() < until, "the embedding does not end"
        time.sleep(0.01)


def test_questions_at_the_same_time_send_each_entry_once_and_get_the_same_answer(monkeypatch) -> None:
    monkeypatch.setattr(hybrid_retriever, "BEARING_SECONDS", 30)
    items = _entries(*SHELVES[:300], ("CONSTRAINT", NUTS))
    service = Service(seconds=0.002)
    retriever = _retriever(service)
    got: list[list[str]] = []
    threads = [
        threading.Thread(target=lambda: got.append(_contents(items, DINNER, retriever.bearing(DINNER, items))))
        for _ in range(6)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    _settled(retriever)
    assert got == [[NUTS]] * 6
    assert sum("書架第" in t or NUTS in t for t in service.sent) == len(items)


def test_model_files_that_change_while_the_entries_are_embedded_leave_no_old_vector(monkeypatch) -> None:
    monkeypatch.setattr(hybrid_retriever, "BEARING_SECONDS", 30)
    items = _entries(*SHELVES[:300], ("CONSTRAINT", NUTS))

    class Changes(Service):
        def embed(self, texts: list[str]) -> Embedded:
            self.fingerprint = "one" if len(self.sent) < 150 else "two"
            return super().embed(texts)

        def _vector(self, text: str) -> list[float]:
            vector = super()._vector(text)
            return vector if self.fingerprint == "one" else vector[1:] + vector[:1]

    service = Changes()
    retriever = _retriever(service)
    retriever.bearing(DINNER, items)
    _settled(retriever)
    assert _contents(items, DINNER, retriever.bearing(DINNER, items)) == [NUTS]
    assert sum("書架第" in t or NUTS in t for t in service.sent) <= 2 * len(items)


def test_a_question_is_not_compared_with_vectors_that_other_model_files_made(monkeypatch) -> None:
    class Changes(Held):
        def _vector(self, text: str) -> list[float]:
            vector = super()._vector(text)
            return vector if self.fingerprint == "one" else vector[1:] + vector[:1]

    items = _entries(*OLD_LIMITS[:8], ("CONSTRAINT", "手腕一轉就痛"))
    service = Changes(most=len(_KNOWN_TEXTS) + 8)
    retriever = _retriever(service)
    monkeypatch.setattr(hybrid_retriever, "BEARING_SECONDS", 0.3)
    retriever.bearing(DINNER, items)
    assert service.full.wait(30)
    monkeypatch.setattr(hybrid_retriever, "BEARING_SECONDS", 2)

    def change() -> None:
        service.fingerprint = "two"
        service.go.set()

    threading.Timer(0.3, change).start()
    assert _contents(items, DINNER, retriever.bearing(DINNER, items)) == []


def test_a_service_that_names_other_files_every_time_is_not_asked_without_end(monkeypatch) -> None:
    monkeypatch.setattr(hybrid_retriever, "BEARING_SECONDS", 0.5)

    class Restless(Service):
        def embed(self, texts: list[str]) -> Embedded:
            self.fingerprint = f"{len(self.sent)}"
            return super().embed(texts)

    service = Restless()
    retriever = _retriever(service)
    items = _entries(*SHELVES[:300], ("CONSTRAINT", PEANUTS))
    assert _contents(items, DINNER, retriever.bearing(DINNER, items)) == [PEANUTS]
    _settled(retriever)
    assert len(service.sent) < len(items)


def test_limits_judged_by_meaning_keep_their_places_beside_entries_that_are_not_judged_yet() -> None:
    items = _entries(*(("CONSTRAINT", f"第 {n} 種堅果要避開") for n in range(8)), ("GOAL", "晚餐菜單想煮三道新菜"))
    limits = {i.id: BODY_LIMIT_SCORE + 0.5 for i in items if i.category == "CONSTRAINT"}
    chosen = select_relevant_context(items, request_text=DINNER, bearing=limits)
    assert {i.id for i in chosen} == limits.keys()
    unjudged = _entries(("PROFILE", PEANUTS), ("GOAL", "書架要整理"))
    assert _contents(unjudged, DINNER, {unjudged[0].id: 0.0}) == [PEANUTS]


def test_a_limit_far_from_the_words_of_the_question_is_whole_or_left_out() -> None:
    class Opposite(Service):
        def _vector(self, text: str) -> list[float]:
            vector = super()._vector(text)
            return [-1.0, *vector[1:]] if text.startswith("Instruct") else vector

    limits = [f"對{food}過敏" + "，" * 700 for food in ("花生", "花生醬")]
    items = _entries(*(("CONSTRAINT", limit) for limit in limits))
    chosen = _contents(items, DINNER, _retriever(Opposite()).bearing(DINNER, items))
    assert len(chosen) == 1 and chosen[0] in limits


HABITS = [("CONSTRAINT", f"晚餐不吃第 {n} 種菜") for n in range(18)]


class HabitsNearest(Held):
    """The real service finds a food habit nearer to a question about dinner than an allergy."""

    def _vector(self, text: str) -> list[float]:
        vector = super()._vector(text)
        if text.startswith("Instruct") or "晚餐不吃" in text:
            vector[0] = vector[11] = 1.0
        return vector


def test_while_a_part_is_embedded_food_habits_leave_a_place_to_the_allergy_that_words_name() -> None:
    items = _entries(*SHELVES[:100], ("CONSTRAINT", PEANUTS), *OLD_LIMITS[:100], *HABITS)
    service = HabitsNearest(most=len(_KNOWN_TEXTS) + 3 * hybrid_retriever.BEARING_BATCH)
    try:
        chosen = _contents(items, DINNER, _retriever(service).bearing(DINNER, items))
        assert service.full.wait(30) and not any(PEANUTS in sent for sent in service.sent)
        assert PEANUTS in chosen
    finally:
        service.go.set()


def test_older_food_habits_leave_a_place_to_the_new_allergy_when_everything_is_embedded(monkeypatch) -> None:
    monkeypatch.setattr(hybrid_retriever, "BEARING_SECONDS", 30)
    items = _entries(*HABITS, *SHELVES[:300], ("CONSTRAINT", PEANUTS))
    bearing = _retriever(HabitsNearest(most=1000)).bearing(DINNER, items)
    assert bearing is not None
    assert PEANUTS in _contents(items, DINNER, bearing)


def test_an_injury_that_the_service_finds_beside_the_question_takes_no_place_of_a_food_habit(monkeypatch) -> None:
    monkeypatch.setattr(hybrid_retriever, "BEARING_SECONDS", 30)
    items = _entries(*HABITS, ("CONSTRAINT", "膝蓋受過傷"))
    for question in (DINNER, "晚餐有什麼限制？"):
        chosen = _contents(items, question, _retriever(HabitsNearest()).bearing(question, items))
        assert len(chosen) == 8 and "膝蓋受過傷" not in chosen


def test_a_new_limit_filed_as_something_else_does_not_wait_for_old_limits() -> None:
    items = _entries(*OLD_LIMITS, *SHELVES[:100], ("PROFILE", NUTS), *SHELVES[100:199])
    service = Held(most=MAINS_TEXTS + 200)
    try:
        _retriever(service).bearing(DINNER, items)
        until = time.monotonic() + 30
        while not (sent := any(NUTS in text for text in service.sent)) and not service.full.is_set():
            assert time.monotonic() < until
            time.sleep(0.01)
        assert sent
    finally:
        service.go.set()
