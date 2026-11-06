"""RETRIEVAL-HYBRID-001. Hybrid retrieval finds a source by meaning, sends text
only under a Library retrieval grant, and otherwise answers exactly as the
lexical retriever does. The embedding provider here is a MOCK.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import httpx
import pytest

from sai.knowledge import library_jobs
from sai.knowledge.library_reorg import ReorgError
from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
from sai.models import embedding
from sai.models.embedding import Embedded, EmbeddingError, EmbeddingProvider, OpenAICompatibleEmbedding, Reranked
from sai.runtime.core import SaiCore
from sai.runtime.hybrid_retriever import RELEVANCE_MIN, HybridRetriever
from sai.runtime.knowledge_retriever import KnowledgeRetriever
from sai.runtime.schema import SaiRequest
from tests.test_living_004r1 import WS, build_workspace

pytestmark = pytest.mark.quick

SOURCES = {
    "source.compost": ("Kestrel hot composting", "Members turn the pile every 3 days."),
    "source.shoes": ("Shoe rotation", "Replace running shoes every 600 to 800 km."),
    "source.nap": ("午睡長度", "午睡最好不要超過 20 分鐘。"),
}
#: MOCK meaning: words that share a number mean the same thing.
MEANING = {"compost": 0, "composting": 0, "堆肥": 0, "pile": 0, "shoes": 1, "跑鞋": 1, "nap": 2, "午睡": 2}
ZH_COMPOST = "熱堆肥多久翻一次？"


class MockEmbedding(EmbeddingProvider):
    """MOCK. One dimension per meaning in MEANING; records every text it is given."""

    name, embedding_model, rerank_model, dim, host = "mock", "mock-embed", "mock-rerank", 4, "local"

    def __init__(self, fail: bool = False) -> None:
        self.sent: list[str] = []
        self.fail = fail

    def _vector(self, text: str) -> list[float]:
        vec = [0.0, 0.0, 0.0, 0.01]
        for word, n in MEANING.items():
            if word in text.lower():
                vec[n] = 1.0
        return vec

    def embed(self, texts: list[str]) -> Embedded:
        self.sent += texts
        if self.fail:
            raise EmbeddingError("mock provider is down")
        return Embedded([self._vector(t) for t in texts], sum(len(t) for t in texts))

    def rerank(self, query: str, documents: list[str]) -> Reranked:
        self.sent += [query, *documents]
        q = self._vector(query)
        scores = [(i, 0.9 if any(a and b for a, b in zip(q[:3], self._vector(d)[:3])) else 0.05)
                  for i, d in enumerate(documents)]
        return Reranked(sorted(scores, key=lambda s: -s[1]), 0)


def _hybrid(tmp_path: Path, *, embedder=None, permit=lambda tokens: None) -> HybridRetriever:
    store = WorkspaceKnowledgeStore(persist_dir=build_workspace(tmp_path / "ws", concepts=[], sources=SOURCES))
    return HybridRetriever(KnowledgeRetriever(store), embedder=embedder or MockEmbedding(),
                           index_root=tmp_path / "vector_index", permit=permit)


def _sources(items) -> list[str]:
    return [i.source_id for i in items]


# ------------------------------------------------------------------ retrieval

def test_a_question_in_another_language_finds_the_source_by_meaning(tmp_path: Path) -> None:
    hybrid = _hybrid(tmp_path)
    assert hybrid.lexical.retrieve(request_text=ZH_COMPOST, workspace_id=WS) == []
    found = hybrid.retrieve(request_text=ZH_COMPOST, workspace_id=WS)
    assert _sources(found) == ["source.compost"]
    assert found[0].semantic_only and found[0].score >= RELEVANCE_MIN
    assert found.trace["mode"] == "hybrid"


def test_a_word_match_that_the_reranker_calls_irrelevant_stays_out(tmp_path: Path) -> None:
    found = _hybrid(tmp_path).retrieve(request_text="How many days until the invoice is due?", workspace_id=WS)
    assert found == [] and found.trace == {"mode": "hybrid", "pool": 3, "kept": 0, "top_score": 0.05, "pending": 0}


def test_a_lexical_hit_keeps_its_flags_and_is_not_semantic_only(tmp_path: Path) -> None:
    found = _hybrid(tmp_path).retrieve(request_text="running shoes", workspace_id=WS)
    assert _sources(found) == ["source.shoes"] and not found[0].semantic_only and found[0].strong


@pytest.mark.parametrize("reason", ["no_grant", "provider_not_allowed", "token_budget", "engine_changed"])
def test_without_permission_the_answer_is_the_lexical_one_and_nothing_is_sent(tmp_path: Path, reason: str) -> None:
    embedder = MockEmbedding()
    hybrid = _hybrid(tmp_path, embedder=embedder, permit=lambda tokens: reason)
    for question in (ZH_COMPOST, "running shoes"):
        found = hybrid.retrieve(request_text=question, workspace_id=WS)
        assert found == hybrid.lexical.retrieve(request_text=question, workspace_id=WS)
        assert found.trace == {"mode": "lexical", "reason": reason}
    assert embedder.sent == []
    assert not (tmp_path / "vector_index").exists()


def test_no_embedding_provider_is_lexical(tmp_path: Path) -> None:
    hybrid = _hybrid(tmp_path)
    hybrid.embedder = None
    found = hybrid.retrieve(request_text="running shoes", workspace_id=WS)
    assert _sources(found) == ["source.shoes"] and found.trace["reason"] == "no_embedding_provider"


def test_a_provider_error_falls_back_to_lexical(tmp_path: Path) -> None:
    found = _hybrid(tmp_path, embedder=MockEmbedding(fail=True)).retrieve(request_text="running shoes", workspace_id=WS)
    assert _sources(found) == ["source.shoes"] and found.trace == {"mode": "lexical", "reason": "provider_error"}


def test_after_a_provider_error_the_next_turns_do_not_wait_on_it(tmp_path: Path, monkeypatch) -> None:
    embedder = MockEmbedding(fail=True)
    hybrid = _hybrid(tmp_path, embedder=embedder)
    hybrid.retrieve(request_text="running shoes", workspace_id=WS)
    tried = len(embedder.sent)
    found = hybrid.retrieve(request_text="running shoes", workspace_id=WS)
    assert _sources(found) == ["source.shoes"] and found.trace == {"mode": "lexical", "reason": "provider_resting"}
    assert len(embedder.sent) == tried
    embedder.fail = False
    monkeypatch.setattr(hybrid, "_resting_until", 0.0)  # the rest is over
    assert hybrid.retrieve(request_text="running shoes", workspace_id=WS).trace["mode"] == "hybrid"


def test_an_explicit_selection_stays_lexical(tmp_path: Path) -> None:
    embedder = MockEmbedding()
    found = _hybrid(tmp_path, embedder=embedder).retrieve(
        request_text=ZH_COMPOST, workspace_id=WS, explicit_refs=[{"bundle_id": "bundle.eval", "object_id": "segment.0001"}])
    assert _sources(found) == ["source.shoes"] and found.trace["reason"] == "explicit_selection"
    assert embedder.sent == []


def test_every_charge_is_made_before_the_text_goes_out(tmp_path: Path) -> None:
    embedder, charged = MockEmbedding(), []

    def permit(tokens: int):
        charged.append((tokens, len(embedder.sent)))
        return None

    _hybrid(tmp_path, embedder=embedder, permit=permit).retrieve(request_text=ZH_COMPOST, workspace_id=WS)
    passages = sum(len(t) for t in embedder.sent[:3])
    # the index build, the question, then the question with the passages to rank
    assert charged == [(passages, 0), (len(ZH_COMPOST), 3), (len(ZH_COMPOST) + passages, 4)]


def test_the_trace_says_how_much_of_the_library_is_not_indexed_yet(tmp_path: Path, monkeypatch) -> None:
    from sai.runtime import hybrid_retriever

    monkeypatch.setattr(hybrid_retriever, "TURN_SYNC_ROWS", 1)  # a turn embeds only so many new passages
    hybrid = _hybrid(tmp_path)
    assert hybrid.retrieve(request_text=ZH_COMPOST, workspace_id=WS).trace["pending"] == 2
    with hybrid._build_lock:  # a build is running: the turn does not sync, and says what is missing
        assert hybrid.retrieve(request_text=ZH_COMPOST, workspace_id=WS).trace["pending"] == 2
    monkeypatch.setattr(hybrid_retriever, "TURN_SYNC_ROWS", 20)
    assert hybrid.retrieve(request_text=ZH_COMPOST, workspace_id=WS).trace["pending"] == 0


def test_the_index_is_built_once_and_follows_the_library(tmp_path: Path) -> None:
    embedder = MockEmbedding()
    hybrid = _hybrid(tmp_path, embedder=embedder)
    assert hybrid.status(WS) == {"rows": 0, "pending": 3, "passages": 3, "chars": hybrid.status(WS)["chars"]}
    assert hybrid.build(WS) == {"rows": 3, "embedded": 3, "pending": 0, "stopped": None}
    assert hybrid.build(WS)["embedded"] == 0
    assert len(embedder.sent) == 3


# ------------------------------------------------------------------ grant and runtime

def _core(tmp_path: Path, embedder: MockEmbedding) -> SaiCore:
    store = WorkspaceKnowledgeStore(persist_dir=build_workspace(tmp_path / "ws", concepts=[], sources=SOURCES))
    core = SaiCore(prefer_mock=True, development_mode=True, growth_enabled=False, knowledge=store,
                   workspace_id=WS, hybrid_retrieval=True)
    core.assembler.hybrid_retriever.embedder = embedder
    core.assembler.hybrid_retriever.index_root = tmp_path / "vector_index"
    return core


def _grant(core: SaiCore, **options) -> dict:
    preview = core.library_jobs.retrieval_preview()
    consent = {k: preview[k] for k in ("purpose", "provider", "models", "egress_host")}
    return core.library_jobs.grant(consent=consent, **options)


def _retrieval_of(core: SaiCore, question: str) -> tuple[dict, list[str]]:
    response = core.handle(SaiRequest(input=question))
    assert response.text  # the turn answers (the MOCK chat provider marks it degraded)
    summary = core.run_summary(response.run_id)
    return summary["retrieval"], summary["knowledge_sources_used"]


def test_with_the_flag_off_a_turn_has_no_retrieval_trace_and_no_index(tmp_path: Path) -> None:
    store = WorkspaceKnowledgeStore(persist_dir=build_workspace(tmp_path / "ws", concepts=[], sources=SOURCES))
    core = SaiCore(prefer_mock=True, development_mode=True, growth_enabled=False, knowledge=store, workspace_id=WS)
    assert core.assembler.hybrid_retriever is None
    response = core.handle(SaiRequest(input="我的資料裡，running shoes 多久要換？"))
    summary = core.run_summary(response.run_id)
    assert summary["knowledge_sources_used"] == ["source.shoes"] and "retrieval" not in summary
    assert not list(tmp_path.rglob("vector_index"))
    with pytest.raises(ReorgError):
        core.library_jobs.retrieval_preview()


def test_a_domain_report_reads_the_library_by_words_and_sends_no_text(tmp_path: Path) -> None:
    # A report's consent names its own providers, not the retrieval host.
    embedder = MockEmbedding()
    core = _core(tmp_path, embedder)
    _grant(core)
    found = core.domain_reports.retrieve(f"{ZH_COMPOST} running shoes", WS)
    assert _sources(found) == ["source.shoes"] and embedder.sent == []


def test_a_turn_without_a_grant_answers_and_sends_no_text(tmp_path: Path) -> None:
    embedder = MockEmbedding()
    core = _core(tmp_path, embedder)
    trace, sources = _retrieval_of(core, "我的資料裡，running shoes 多久要換？")
    assert trace == {"mode": "lexical", "reason": "no_grant"} and sources == ["source.shoes"]
    assert embedder.sent == []


def test_a_turn_under_a_grant_uses_hybrid_retrieval(tmp_path: Path) -> None:
    embedder = MockEmbedding()
    core = _core(tmp_path, embedder)
    grant = _grant(core)
    assert grant["purpose"] == "library_retrieval" and grant["egress_host"] == "local" and grant["v"] == 1
    trace, sources = _retrieval_of(core, f"我的資料裡，{ZH_COMPOST}")
    assert trace["mode"] == "hybrid" and sources == ["source.compost"]
    used = core.library_jobs.retrieval_preview()["grant"]
    assert used["used_calls"] == 3 and used["used_tokens_est"] > 0


def test_a_provider_the_privacy_setting_does_not_allow_sends_no_text(tmp_path: Path) -> None:
    embedder = MockEmbedding()
    embedder.name = "qwen"  # a cloud provider that is up and has a grant
    core = _core(tmp_path, embedder)
    core.router.providers["qwen"] = core.router.providers["mock"]
    _grant(core)
    assert core.library_jobs.retrieval_permit(1) is None
    core.router.config["privacy_preference"]["balanced"]["allow"] = ["mock", "local_openai_compatible", "hermes"]
    trace, _sources_used = _retrieval_of(core, f"我的資料裡，{ZH_COMPOST}")
    assert trace == {"mode": "lexical", "reason": "provider_not_allowed"}
    assert embedder.sent == []


def test_a_question_with_no_first_person_word_stays_lexical_and_sends_no_text(tmp_path: Path) -> None:
    # The gate of such a turn is lexical in this step; a hybrid call there would send text for nothing.
    embedder = MockEmbedding()
    core = _core(tmp_path, embedder)
    _grant(core)
    response = core.handle(SaiRequest(input="How often to replace running shoes?"))
    summary = core.run_summary(response.run_id)
    assert summary["question_type"] == "WORLD" and summary["knowledge_sources_used"] == ["source.shoes"]
    assert "retrieval" not in summary
    core.assembler.relate_catalog(ZH_COMPOST)
    assert embedder.sent == []


def test_a_new_grant_replaces_the_earlier_one_so_a_revoke_stops_retrieval(tmp_path: Path) -> None:
    core = _core(tmp_path, MockEmbedding())
    first, second = _grant(core), _grant(core, max_tokens=1000)
    assert core.library_jobs.get_grant(first["id"])["revoked_at"]
    assert core.library_jobs.retrieval_preview()["grant"]["id"] == second["id"]
    core.library_jobs.revoke(second["id"])
    assert core.library_jobs.retrieval_permit(1) == "no_grant"


def test_hybrid_passages_come_before_unreserved_highlights_in_the_catalogue(tmp_path: Path) -> None:
    from sai.runtime.context import HYBRID_CATALOG_LIFT, rank_catalog

    passages = [(0.9 + HYBRID_CATALOG_LIFT, {"cite_id": f"S{n}"}) for n in range(1, 4)]
    highlights = [(1.0, {"cite_id": f"H{n}"}) for n in range(1, 8)]
    ids = [e["cite_id"] for e in rank_catalog(passages, highlights)]
    assert {"S1", "S2", "S3"} <= set(ids) and len(ids) == 8 and {"H1", "H2"} <= set(ids)


def test_a_revoked_or_expired_or_spent_grant_stops_paying(tmp_path: Path, monkeypatch) -> None:
    core = _core(tmp_path, MockEmbedding())
    jobs = core.library_jobs
    assert jobs.retrieval_permit(10) == "no_grant"
    small = _grant(core, max_tokens=25)
    assert jobs.retrieval_permit(20) is None
    assert jobs.retrieval_permit(20) == "token_budget"
    jobs.revoke(small["id"])
    assert jobs.retrieval_permit(1) == "no_grant"
    _grant(core, ttl_hours=1)
    assert jobs.retrieval_permit(1) is None
    later = library_jobs._now() + timedelta(hours=2)
    monkeypatch.setattr(library_jobs, "_now", lambda: later)
    assert jobs.retrieval_permit(1) == "no_grant"


def test_a_grant_is_for_the_service_the_owner_saw(tmp_path: Path) -> None:
    core = _core(tmp_path, MockEmbedding())
    preview = core.library_jobs.retrieval_preview()
    assert preview["scope"]["passages"] == 3 and preview["grant"] is None
    with pytest.raises(ReorgError) as wrong:
        core.library_jobs.grant(consent={"purpose": "library_retrieval", "provider": "mock",
                                         "models": ["another-model", "mock-rerank"], "egress_host": "local"})
    assert wrong.value.args[0] == "consent_mismatch"
    _grant(core)
    core.assembler.hybrid_retriever.embedder.embedding_model = "mock-embed-2"
    assert core.library_jobs.retrieval_permit(1) == "engine_changed"


@pytest.mark.parametrize("options", [{}, {"ttl_hours": 10_000}])
def test_a_retrieval_grant_lasts_thirty_days_by_default_and_at_most(tmp_path: Path, options: dict) -> None:
    core = _core(tmp_path, MockEmbedding())
    grant = _grant(core, **options)
    lasts = library_jobs.datetime.fromisoformat(grant["expires_at"]) - library_jobs._now()
    assert timedelta(days=29, hours=23) < lasts <= timedelta(days=30)


# ------------------------------------------------------------------ provider adapter

class _Client:
    def __init__(self, replies: dict, seen: list) -> None:
        self.replies, self.seen = replies, seen

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        return None

    def post(self, url, json, headers):
        self.seen.append((url, json))
        status, body = self.replies[url.rsplit("/", 1)[-1]]
        return httpx.Response(status, json=body)


def _adapter(replies: dict, seen: list, calls: list) -> OpenAICompatibleEmbedding:
    return OpenAICompatibleEmbedding(
        name="qwen", base_url="https://example.test/compatible-mode/v1", api_key="k", embedding_model="embed-x",
        dim=2, rerank_model="rerank-x", rerank_url="https://example.test/compatible-api/v1/reranks",
        http_client_factory=lambda timeout: _Client(replies, seen), on_call=lambda *row: calls.append(row[:2] + row[3:]))


def test_the_adapter_sends_the_openai_shape_and_reads_the_answer() -> None:
    seen, calls = [], []
    adapter = _adapter({
        "embeddings": (200, {"data": [{"index": 1, "embedding": [0, 1]}, {"index": 0, "embedding": [1, 0]}],
                             "usage": {"total_tokens": 7}}),
        "reranks": (200, {"results": [{"index": 1, "relevance_score": 0.2}, {"index": 0, "relevance_score": 0.8}],
                          "usage": {"total_tokens": 9}}),
    }, seen, calls)
    assert adapter.host == "example.test"
    assert adapter.embed(["a", "b"]) == Embedded([[1.0, 0.0], [0.0, 1.0]], 7)
    assert adapter.rerank("q", ["a", "b"]) == Reranked([(0, 0.8), (1, 0.2)], 9)
    assert seen == [
        ("https://example.test/compatible-mode/v1/embeddings",
         {"model": "embed-x", "input": ["a", "b"], "dimensions": 2, "encoding_format": "float"}),
        ("https://example.test/compatible-api/v1/reranks",
         {"model": "rerank-x", "query": "q", "documents": ["a", "b"], "top_n": 2}),
    ]
    assert calls == [("embed-x", True, 7), ("rerank-x", True, 9)]


class _Router:
    def __init__(self, retrieval: dict, key: str = "k") -> None:
        self.config = {"retrieval": retrieval}
        self.providers = {"qwen": type("P", (), {"base_url": "https://example.test/compatible-mode/v1", "api_key": key})()}


RETRIEVAL = {"provider": "qwen", "embedding_model": "e", "rerank_model": "r", "rerank_path": "/compatible-api/v1/reranks"}


def test_the_configured_provider_uses_the_chat_provider_key_and_host() -> None:
    adapter = embedding.from_router(_Router(RETRIEVAL))
    assert (adapter.name, adapter.host, adapter.dim) == ("qwen", "example.test", 512)
    assert adapter.rerank_url == "https://example.test/compatible-api/v1/reranks"


@pytest.mark.parametrize("router", [
    _Router(RETRIEVAL, key=""),  # no key
    _Router({}),  # not configured
    _Router({**RETRIEVAL, "rerank_path": "https://elsewhere.test/reranks"}),  # the reranker on another host
    _Router({**RETRIEVAL, "rerank_path": "http://example.test/reranks"}),  # or without TLS
])
def test_no_provider_without_a_key_or_with_a_reranker_somewhere_else(router) -> None:
    assert embedding.from_router(router) is None


@pytest.mark.parametrize("reply", [(500, {"error": "down"}), (200, {"data": [{"index": 0, "embedding": [1]}]})])
def test_a_bad_answer_is_an_embedding_error(reply) -> None:
    calls: list = []
    with pytest.raises(EmbeddingError):
        _adapter({"embeddings": reply}, [], calls).embed(["a"])
    assert calls[0][0] == "embed-x"
