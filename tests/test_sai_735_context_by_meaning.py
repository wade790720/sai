"""SAI-735. Personal Context items are chosen by what they mean, through the retrieval service on this computer and only
under the person's grant (ADR-139). Without it words decide, and a limit on the body still comes. The service is a fake."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from sai.models.embedding import Embedded, EmbeddingError
from sai.runtime import hybrid_retriever
from sai.runtime.hybrid_retriever import _PARTS_OF_LIFE, HybridRetriever
from sai.runtime.knowledge_retriever import KnowledgeRetriever
from sai.runtime.personal_context import (
    DEFAULT_CHAR_BUDGET,
    DEFAULT_SELECTION_LIMIT,
    PersonalContextItem,
    PersonalContextStore,
    items_to_rank,
    select_relevant_context,
)
from sai.runtime.schema import SaiRequest
from sai.runtime.session import ConversationSession
from tests.test_sai_660_page_subject import _core

pytestmark = pytest.mark.quick

WORKSPACE = "workspace.local-default"
DINNER = "晚餐想煮點什麼，給我三道菜"
PEANUTS = "對花生過敏"
#: Axis 0 is what a person takes in, axis 1 using the body, axis 11 the shop.
AXIS = {"晚餐": 0, "花生": 0, "搬": 1, "膝蓋": 1, "店": 11, "生意": 11}


class Service:
    name, embedding_model, rerank_model, dim, host = "fake", "fake-embed", "fake-rerank", 12, "127.0.0.1"

    def __init__(self, host: str = "127.0.0.1", error: Exception | None = None, seconds: float = 0) -> None:
        self.host, self.error, self.seconds = host, error, seconds
        self.sent: list[str] = []
        self.fingerprint = "one"

    def embed(self, texts: list[str]) -> Embedded:
        self.sent += texts
        time.sleep(self.seconds)
        if self.error:
            raise self.error
        return Embedded([self._vector(t) for t in texts], len(texts), self.fingerprint)

    def _vector(self, text: str) -> list[float]:
        vector = [0.0] * self.dim
        if text in _PARTS_OF_LIFE:
            vector[_PARTS_OF_LIFE.index(text)] = 1.0
        # The question asked for facts stays away from the two parts of life, as the real model keeps them apart.
        elif text.startswith("Instruct") and "店" not in text and "生意" not in text:
            return vector
        else:
            for word, axis in AXIS.items():
                vector[axis] = 1.0 if word in text else vector[axis]
        return vector


def _store(*rows: tuple[str, str]) -> PersonalContextStore:
    store = PersonalContextStore(persist=False)
    for category, content in rows:
        store.create(category=category, title=content[:4], content=content, workspace_id=WORKSPACE)
    return store


def _retriever(service: Service, permit=lambda _tokens: None) -> HybridRetriever:
    return HybridRetriever(KnowledgeRetriever(), embedder=service, index_root=Path("unused"), permit=permit)


def _chosen(
    store: PersonalContextStore, question: str, retriever: HybridRetriever | None = None
) -> list[PersonalContextItem]:
    items = store.list_active(workspace_id=WORKSPACE)
    if retriever is None:
        return select_relevant_context(items, request_text=question)
    bearing = retriever.bearing(question, items_to_rank(items))
    return select_relevant_context(items, request_text=question, bearing=bearing)


def _texts(items: list[PersonalContextItem]) -> list[str]:
    return [i.content for i in items]


SHELF = (("CONSTRAINT", PEANUTS), ("CONSTRAINT", "膝蓋受過傷"), ("GOAL", "把店的生意做穩"))


def test_the_allergy_comes_with_dinner_and_the_injury_and_the_shop_do_not() -> None:
    service = Service()
    assert _texts(_chosen(_store(*SHELF), DINNER, _retriever(service))) == [PEANUTS]
    assert any(PEANUTS in sent for sent in service.sent)


def test_the_injury_comes_with_lifting_and_a_question_about_neither_brings_no_limit() -> None:
    retriever = _retriever(Service())
    assert _texts(_chosen(_store(*SHELF), "這箱書我自己搬可以嗎", retriever)) == ["膝蓋受過傷"]
    assert _texts(_chosen(_store(*SHELF), "店面的燈要換哪一種", retriever)) == ["把店的生意做穩"]


def test_the_chat_prompt_holds_the_limit_and_the_service_got_no_guess(tmp_path) -> None:
    core = _core(tmp_path, {"source.a": ("Notes", "Water the plants.")})
    store = core.assembler.personal_context
    assert store is not None
    workspace = core.assembler.workspace_id
    store.create(category="CONSTRAINT", title="飲食", content=PEANUTS, workspace_id=workspace)
    guess = store.create(
        category="CONSTRAINT", title="猜測", content="晚餐不能吃花生糖", workspace_id=workspace, origin="INFERRED"
    )
    service = Service()
    retriever = _retriever(service)
    retriever.index_root = tmp_path / "index"
    core.assembler.hybrid_retriever = retriever
    prompt = str(core.assembler.assemble(SaiRequest(input=DINNER), ConversationSession()))
    assert PEANUTS in prompt
    assert guess.content not in prompt
    assert any(PEANUTS in sent for sent in service.sent)
    assert not any(guess.content in sent for sent in service.sent)


@pytest.mark.parametrize(
    ("host", "permit"),
    [("127.0.0.1", lambda _t: "no_grant"), ("retrieval.sai.example", lambda _t: None), ("10.0.0.5", lambda _t: None)],
)
def test_without_a_grant_or_on_another_host_nothing_is_sent_and_the_allergy_still_comes(host, permit) -> None:
    service = Service(host)
    assert PEANUTS in _texts(_chosen(_store(*SHELF), DINNER, _retriever(service, permit)))
    assert service.sent == []


def test_a_revoke_stops_the_next_request() -> None:
    service, answers = Service(), iter([None, None, "no_grant"])
    retriever = _retriever(service, lambda _t: next(answers, "no_grant"))
    # The check before the call and the first request pass; the question itself is not sent.
    assert retriever.bearing(DINNER, items_to_rank(_store(*SHELF).list_active(workspace_id=WORKSPACE))) is None
    assert service.sent and not any(DINNER in sent for sent in service.sent)


@pytest.mark.parametrize("error", [EmbeddingError("down"), OSError("refused")])
def test_a_service_that_is_down_is_left_alone_for_a_minute_and_words_decide(error) -> None:
    service = Service(error=error)
    retriever = _retriever(service)
    assert PEANUTS in _texts(_chosen(_store(*SHELF), DINNER, retriever))
    asked = len(service.sent)
    assert PEANUTS in _texts(_chosen(_store(*SHELF), DINNER, retriever))
    assert len(service.sent) == asked


def test_a_slow_service_holds_a_turn_no_longer_than_the_limit(monkeypatch) -> None:
    monkeypatch.setattr(hybrid_retriever, "BEARING_SECONDS", 0.05)
    started = time.monotonic()
    assert PEANUTS in _texts(_chosen(_store(*SHELF), DINNER, _retriever(Service(seconds=1))))
    assert time.monotonic() - started < 0.8


def test_an_item_is_sent_once_until_the_model_files_change() -> None:
    service = Service()
    retriever, store = _retriever(service), _store(*SHELF)
    _chosen(store, DINNER, retriever)
    _chosen(store, "午餐呢", retriever)
    assert sum(PEANUTS in sent for sent in service.sent) == 1
    service.fingerprint = "two"
    _chosen(store, DINNER, retriever)  # learns that the files changed; words decide this turn
    assert _texts(_chosen(store, DINNER, retriever)) == [PEANUTS]
    assert sum(PEANUTS in sent for sent in service.sent) == 2


def test_by_words_a_shared_function_word_brings_nothing() -> None:
    store = _store(("INTEREST", "Podcasts on the history of design"), ("GOAL", "我們的店要開第二家"))
    assert _chosen(store, "What is the capital of France?") == []
    assert _chosen(store, "我們的宇宙多大？") == []
    assert _texts(_chosen(store, "design history")) == ["Podcasts on the history of design"]


def test_the_language_place_goes_to_the_item_that_fits_and_not_to_the_one_that_names_the_language() -> None:
    store = _store(("LANGUAGE", "信件草稿用英文寫"), ("LANGUAGE", "回答一律用繁體中文"))
    drafts, answers = store.list_active(workspace_id=WORKSPACE)
    drafts.updated_at, answers.updated_at = "2026-12-01T00:00:00Z", "2026-12-02T00:00:00Z"
    assert _chosen(store, "幫我寫一封信件草稿")[0].content == "信件草稿用英文寫"
    assert _chosen(store, "How do I say this in 英文?")[0].content == "回答一律用繁體中文"


def test_eight_items_and_1200_characters_hold_with_many_limits() -> None:
    store = _store(*(("CONSTRAINT", f"對第{n}種花生過敏" + "，" * 200) for n in range(12)))
    chosen = _chosen(store, DINNER, _retriever(Service()))
    assert 0 < len(chosen) <= DEFAULT_SELECTION_LIMIT
    assert sum(len(i.title) + len(i.content) for i in chosen) <= DEFAULT_CHAR_BUDGET
