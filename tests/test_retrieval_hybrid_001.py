"""RETRIEVAL-HYBRID-001. Hybrid retrieval finds a source by meaning, sends text
only under a Library retrieval grant, and otherwise answers exactly as the
lexical retriever does. The embedding provider here is a MOCK.
"""

from __future__ import annotations

import threading
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from sai.knowledge import library_jobs
from sai.knowledge.library_reorg import ReorgError
from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
from sai.models import embedding
from sai.models.embedding import Embedded, EmbeddingError, EmbeddingProvider, OpenAICompatibleEmbedding, Reranked
from sai.runtime import retrieval_service
from sai.runtime.core import SaiCore
from sai.runtime.hybrid_retriever import PROBE, RELEVANCE_MIN, HybridRetriever, retrieval_notice
from sai.runtime.knowledge_retriever import KnowledgeRetriever, Ranked, _Candidate
from sai.runtime.schema import SaiRequest
from tests.test_living_004r1 import WS, build_workspace

pytestmark = pytest.mark.quick

SOURCES = {
    "source.compost": ("Kestrel hot composting", "Members turn the pile every 3 days."),
    "source.shoes": ("Shoe rotation", "Replace running shoes every 600 to 800 km."),
    "source.nap": ("午睡長度", "午睡最好不要超過 20 分鐘。"),
}
MEANING = {"compost": 0, "composting": 0, "堆肥": 0, "pile": 0, "shoes": 1, "跑鞋": 1, "nap": 2, "午睡": 2}
ZH_COMPOST = "熱堆肥多久翻一次？"


class MockEmbedding(EmbeddingProvider):

    name, embedding_model, rerank_model, dim, host = "mock", "mock-embed", "mock-rerank", 4, "local"

    def __init__(self, fail: bool = False, code: str = "PROVIDER_ERROR", fingerprint: str = "") -> None:
        self.sent: list[str] = []
        self.fail = fail
        self.code = code
        self.fingerprint = fingerprint

    def _vector(self, text: str) -> list[float]:
        vec = [0.0, 0.0, 0.0, 0.01]
        for word, n in MEANING.items():
            if word in text.lower():
                vec[n] = 1.0
        return vec

    def embed(self, texts: list[str]) -> Embedded:
        self.sent += texts
        if self.fail:
            raise EmbeddingError("mock provider is down", code=self.code)
        return Embedded([self._vector(t) for t in texts], sum(len(t) for t in texts), self.fingerprint)

    def rerank(self, query: str, documents: list[str]) -> Reranked:
        self.sent += [query, *documents]
        if self.fail:
            raise EmbeddingError("mock provider is down", code=self.code)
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


def test_a_question_in_another_language_finds_the_source_by_meaning(tmp_path: Path) -> None:
    hybrid = _hybrid(tmp_path)
    assert hybrid.lexical.retrieve(request_text=ZH_COMPOST, workspace_id=WS) == []
    found = hybrid.retrieve(request_text=ZH_COMPOST, workspace_id=WS)
    assert _sources(found) == ["source.compost"]
    assert found[0].semantic_only and found[0].score >= RELEVANCE_MIN
    assert found.trace["mode"] == "hybrid"


def test_after_the_model_files_change_the_next_turn_embeds_the_library_again(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(retrieval_service, "prepare", lambda retriever, workspace_id: None)
    hybrid = _hybrid(tmp_path)
    hybrid.build(WS)
    hybrid.embedder = MockEmbedding(fingerprint="repaired")
    first = hybrid.retrieve(request_text=ZH_COMPOST, workspace_id=WS)
    assert first == [], "no vector of the old files is searched"
    assert first.trace["pending"] == 3, "the turn counts what the new files have not embedded yet"
    assert _sources(hybrid.retrieve(request_text=ZH_COMPOST, workspace_id=WS)) == ["source.compost"]
    assert len(hybrid.embedder.sent) > 2, "the second turn embedded the passages again"


def test_a_turn_that_finds_other_model_files_starts_one_background_build(tmp_path: Path, monkeypatch) -> None:
    started: list[str] = []
    monkeypatch.setattr(retrieval_service, "prepare", lambda retriever, workspace_id: started.append(workspace_id))
    hybrid = _hybrid(tmp_path)
    hybrid.build(WS)
    hybrid.embedder = MockEmbedding(fingerprint="repaired")
    hybrid.retrieve(request_text=ZH_COMPOST, workspace_id=WS)
    assert started == [WS], "the emptied index is built again in the background, not 20 passages a turn"
    hybrid.retrieve(request_text=ZH_COMPOST, workspace_id=WS)
    assert started == [WS], "a turn on the same files starts no build"


def test_a_change_seen_while_a_build_runs_starts_one_build_once_it_ends(tmp_path: Path, monkeypatch) -> None:
    started: list[str] = []
    monkeypatch.setattr(retrieval_service, "prepare", lambda retriever, workspace_id: started.append(workspace_id))
    hybrid = _hybrid(tmp_path)
    hybrid.build(WS)
    hybrid.embedder = MockEmbedding(fingerprint="repaired")
    with hybrid._build_lock:
        hybrid.retrieve(request_text=ZH_COMPOST, workspace_id=WS)
    assert started == [], "no second build while one runs"
    hybrid.retrieve(request_text=ZH_COMPOST, workspace_id=WS)
    assert started == [WS], "the running build kept none of the emptied rows, so the next turn starts one"
    hybrid.retrieve(request_text=ZH_COMPOST, workspace_id=WS)
    assert started == [WS]


def test_two_turns_that_find_other_model_files_start_one_build(tmp_path: Path, monkeypatch) -> None:
    started: list[str] = []
    monkeypatch.setattr(retrieval_service, "prepare", lambda retriever, workspace_id: started.append(workspace_id))
    hybrid = _hybrid(tmp_path)
    hybrid.build(WS)
    hybrid.embedder = MockEmbedding(fingerprint="repaired")
    both_asked = threading.Barrier(2, timeout=10)
    embed = hybrid.embedder.embed

    def embed_question_together(texts: list[str]) -> Embedded:
        """Both turns embed the question before either searches, so both see the old files go."""
        if texts == [ZH_COMPOST]:
            both_asked.wait()
        return embed(texts)

    hybrid.embedder.embed = embed_question_together
    turns = [threading.Thread(target=hybrid.reranked, args=(ZH_COMPOST, WS, [])) for _ in range(2)]
    for turn in turns:
        turn.start()
    for turn in turns:
        turn.join(10)
    assert started == [WS]


def test_the_background_build_after_a_model_change_embeds_the_whole_library(tmp_path: Path, monkeypatch) -> None:
    builds: list[dict] = []
    monkeypatch.setattr(retrieval_service, "threading", SimpleNamespace(Thread=_Inline))
    hybrid = _hybrid(tmp_path)
    hybrid.build(WS)
    monkeypatch.setattr(
        hybrid, "build", lambda workspace_id: builds.append(HybridRetriever.build(hybrid, workspace_id))
    )
    hybrid.embedder = MockEmbedding(fingerprint="repaired")
    hybrid.retrieve(request_text=ZH_COMPOST, workspace_id=WS)
    assert builds == [{"rows": 3, "embedded": 3, "pending": 0, "stopped": None}]


class _Inline:
    """threading.Thread that runs its target on start(), so the build ends before the turn returns."""

    def __init__(self, target, **_kwargs) -> None:
        self.target = target

    def start(self) -> None:
        self.target()


def test_a_build_after_the_model_files_change_embeds_the_whole_library_again(tmp_path: Path) -> None:
    _hybrid(tmp_path, embedder=MockEmbedding(fingerprint="damaged")).build(WS)
    restarted = _hybrid(tmp_path, embedder=MockEmbedding(fingerprint="repaired"))
    assert restarted.build(WS) == {"rows": 3, "embedded": 3, "pending": 0, "stopped": None}


def test_a_word_match_that_the_reranker_calls_irrelevant_stays_out(tmp_path: Path) -> None:
    found = _hybrid(tmp_path).retrieve(request_text="How many days until the invoice is due?", workspace_id=WS)
    assert found == [] and found.trace == {"mode": "hybrid", "pool": 3, "kept": 0, "top_score": 0.05, "pending": 0}


def test_a_lexical_hit_is_not_semantic_only(tmp_path: Path) -> None:
    found = _hybrid(tmp_path).retrieve(request_text="running shoes", workspace_id=WS)
    assert _sources(found) == ["source.shoes"] and not found[0].semantic_only


def test_short_segments_under_one_heading_take_one_place_and_stay_out_of_growth(tmp_path: Path, monkeypatch) -> None:
    hybrid = _hybrid(tmp_path)
    parts = [_Candidate(WS, "b", f"segment.{n}", "source.compost", "SOURCE", "Hot pile", text, position=n)
             for n, text in enumerate(["Compost list", "0 / 0", "Turn the pile"])]
    monkeypatch.setattr(hybrid, "reranked", lambda *a: (
        [Ranked(parts[0], 0.9), Ranked(parts[2], 0.8, semantic_only=True), Ranked(parts[1], 0.7, semantic_only=True)], 0))
    found = hybrid.retrieve(request_text="compost", workspace_id=WS)
    assert [i.excerpt for i in found] == ["Compost list\n0 / 0\nTurn the pile"]
    assert found[0].semantic_only and found[0].score == 0.9


@pytest.mark.parametrize("reason", ["no_grant", "cost_budget", "token_budget", "engine_changed"])
def test_without_permission_the_answer_is_the_lexical_one_and_nothing_is_sent(tmp_path: Path, reason: str, monkeypatch) -> None:
    embedder = MockEmbedding()
    hybrid = _hybrid(tmp_path, embedder=embedder, permit=lambda tokens: reason)
    touched = []
    monkeypatch.setattr(hybrid, "index", lambda workspace_id: touched.append("index"))
    monkeypatch.setattr(hybrid, "_items", lambda candidates: touched.append("hash"))
    for question in (ZH_COMPOST, "running shoes"):
        found = hybrid.retrieve(request_text=question, workspace_id=WS)
        assert found == hybrid.lexical.retrieve(request_text=question, workspace_id=WS)
        assert found.trace == {"mode": "lexical", "reason": reason}
    assert embedder.sent == [] and touched == []
    assert not (tmp_path / "vector_index").exists()


def test_no_embedding_provider_is_lexical(tmp_path: Path) -> None:
    hybrid = _hybrid(tmp_path)
    hybrid.embedder = None
    found = hybrid.retrieve(request_text="running shoes", workspace_id=WS)
    assert _sources(found) == ["source.shoes"] and found.trace["reason"] == "no_embedding_provider"


def test_a_provider_error_falls_back_to_lexical(tmp_path: Path) -> None:
    found = _hybrid(tmp_path, embedder=MockEmbedding(fail=True)).retrieve(request_text="running shoes", workspace_id=WS)
    assert _sources(found) == ["source.shoes"] and found.trace == {"mode": "lexical", "reason": "provider_error"}
    assert retrieval_notice(found.trace) is None


def _http_embedder(post) -> OpenAICompatibleEmbedding:
    class Client:
        def __init__(self, timeout: float = 10) -> None:
            self.timeout = timeout

        def __enter__(self):
            return self

        def __exit__(self, *args) -> bool:
            return False

        def post(self, url, json=None, headers=None):
            return post(url, json, headers)

    return OpenAICompatibleEmbedding(
        name="local_retrieval", base_url="https://retrieval.example/v1", api_key="test-key",
        embedding_model="embed-x", dim=4, rerank_model="rerank-x",
        rerank_url="https://retrieval.example/v1/reranks", timeout=10,
        http_client_factory=Client,
    )


def test_quota_missing_key_timeout_and_a_stopped_server_are_named_and_a_hybrid_turn_is_not(tmp_path: Path) -> None:
    def timed_out(url, body, headers):
        raise httpx.TimeoutException("timed out")

    def refused(url, body, headers):
        raise httpx.ConnectError("connection refused")

    cases = [
        (lambda url, body, headers: httpx.Response(
            403, json={"error": {"code": "AllocationQuota.FreeTierOnly", "message": "Free allocated quota exceeded."}}),
         "quota_exhausted"),
        (lambda url, body, headers: httpx.Response(
            401, json={"error": {"code": "invalid_api_key", "message": "Incorrect API key provided."}}),
         "missing_key"),
        (timed_out, "timeout"),
        (refused, "host_unreachable"),
    ]
    for post, reason in cases:
        found = _hybrid(tmp_path, embedder=_http_embedder(post)).retrieve(request_text="running shoes", workspace_id=WS)
        assert _sources(found) == ["source.shoes"]
        assert found.trace == {"mode": "lexical", "reason": reason}
        assert retrieval_notice(found.trace) == {"mode": "lexical", "reason": reason}

    embedder = MockEmbedding()
    hybrid = _hybrid(tmp_path, embedder=embedder)
    found = hybrid.retrieve(request_text="running shoes", workspace_id=WS)
    assert found.trace["mode"] == "hybrid" and retrieval_notice(found.trace) is None and hybrid.fallback_notice() is None
    picked = hybrid.retrieve(
        request_text=ZH_COMPOST, workspace_id=WS, explicit_refs=[{"bundle_id": "bundle.eval", "object_id": "segment.0001"}])
    assert picked.trace["reason"] == "explicit_selection" and retrieval_notice(picked.trace) is None


def test_while_the_provider_rests_the_notice_keeps_the_quota_reason(tmp_path: Path) -> None:
    posts = {"n": 0}

    def post(url, body, headers):
        posts["n"] += 1
        return httpx.Response(403, json={"error": {"code": "AllocationQuota.FreeTierOnly", "message": "quota"}})

    hybrid = _hybrid(tmp_path, embedder=_http_embedder(post))
    hybrid.retrieve(request_text="running shoes", workspace_id=WS)
    found = hybrid.retrieve(request_text="running shoes", workspace_id=WS)
    assert found.trace["reason"] == "provider_resting" and found.trace["cause"] == "quota_exhausted"
    assert retrieval_notice(found.trace) == {"mode": "lexical", "reason": "quota_exhausted"}
    assert posts["n"] == 1 and hybrid.fallback_notice() == "quota_exhausted"


def test_a_later_hybrid_turn_clears_the_notice(tmp_path: Path, monkeypatch) -> None:
    embedder = MockEmbedding(fail=True, code="TIMEOUT")
    hybrid = _hybrid(tmp_path, embedder=embedder)
    assert hybrid.retrieve(request_text="running shoes", workspace_id=WS).trace["reason"] == "timeout"
    embedder.fail = False
    monkeypatch.setattr(hybrid, "_resting_until", 0.0)
    assert hybrid.retrieve(request_text="running shoes", workspace_id=WS).trace["mode"] == "hybrid"
    assert hybrid.fallback_notice() is None


def test_after_a_provider_error_the_next_turns_do_not_wait_on_it(tmp_path: Path, monkeypatch) -> None:
    embedder = MockEmbedding(fail=True)
    hybrid = _hybrid(tmp_path, embedder=embedder)
    hybrid.retrieve(request_text="running shoes", workspace_id=WS)
    tried = len(embedder.sent)
    found = hybrid.retrieve(request_text="running shoes", workspace_id=WS)
    assert _sources(found) == ["source.shoes"] and found.trace == {"mode": "lexical", "reason": "provider_resting"}
    assert len(embedder.sent) == tried
    embedder.fail = False
    monkeypatch.setattr(hybrid, "_resting_until", 0.0)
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
    assert charged == [(0, 0), (passages, 0), (len(ZH_COMPOST), 3), (len(ZH_COMPOST) + passages, 4)]


def test_the_trace_says_how_much_of_the_library_is_not_indexed_yet(tmp_path: Path, monkeypatch) -> None:
    from sai.runtime import hybrid_retriever

    monkeypatch.setattr(hybrid_retriever, "TURN_SYNC_ROWS", 1)
    hybrid = _hybrid(tmp_path)
    assert hybrid.retrieve(request_text=ZH_COMPOST, workspace_id=WS).trace["pending"] == 2
    with hybrid._build_lock:
        assert hybrid.retrieve(request_text=ZH_COMPOST, workspace_id=WS).trace["pending"] == 2
    monkeypatch.setattr(hybrid_retriever, "TURN_SYNC_ROWS", 20)
    assert hybrid.retrieve(request_text=ZH_COMPOST, workspace_id=WS).trace["pending"] == 0


def test_the_index_is_built_once_and_follows_the_library(tmp_path: Path) -> None:
    embedder = MockEmbedding()
    hybrid = _hybrid(tmp_path, embedder=embedder)
    assert hybrid.status(WS) == {"rows": 0, "pending": 3, "passages": 3, "chars": hybrid.status(WS)["chars"]}
    assert hybrid.build(WS) == {"rows": 3, "embedded": 3, "pending": 0, "stopped": None}
    assert hybrid.build(WS)["embedded"] == 0
    assert len([t for t in embedder.sent if t != PROBE]) == 3, "each passage once"
    assert embedder.sent.count(PROBE) == 2, "each build learns which model files answer"


def _core(tmp_path: Path, embedder: MockEmbedding) -> SaiCore:
    store = WorkspaceKnowledgeStore(persist_dir=build_workspace(tmp_path / "ws", concepts=[], sources=SOURCES))
    core = SaiCore(prefer_mock=True, development_mode=True, growth_enabled=False, knowledge=store,
                   workspace_id=WS)
    core.assembler.hybrid_retriever.embedder = embedder
    core.assembler.hybrid_retriever.index_root = tmp_path / "vector_index"
    return core


def _grant(core: SaiCore, **options) -> dict:
    preview = core.library_jobs.retrieval_preview()
    consent = {k: preview[k] for k in ("purpose", "provider", "models", "egress_host")}
    return core.library_jobs.grant(consent=consent, **options)


def _retrieval_of(core: SaiCore, question: str) -> tuple[dict, list[str]]:
    response = core.handle(SaiRequest(input=question))
    assert response.text
    summary = core.run_summary(response.run_id)
    return summary["retrieval"], summary["knowledge_sources_used"]


def test_with_no_embedding_provider_a_turn_is_lexical_and_makes_no_index(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("SAI_RETRIEVAL_PROVIDER", "nowhere")
    store = WorkspaceKnowledgeStore(persist_dir=build_workspace(tmp_path / "ws", concepts=[], sources=SOURCES))
    core = SaiCore(prefer_mock=True, development_mode=True, growth_enabled=False, knowledge=store, workspace_id=WS)
    response = core.handle(SaiRequest(input="How often to replace running shoes?"))
    summary = core.run_summary(response.run_id)
    assert summary["knowledge_sources_used"] == ["source.shoes"]
    assert summary["retrieval"].items() >= {"mode": "lexical", "reason": "no_embedding_provider"}.items()
    assert not list(tmp_path.rglob("vector_index"))
    with pytest.raises(ReorgError):
        core.library_jobs.retrieval_preview()


def test_a_turn_without_a_grant_answers_and_sends_no_text(tmp_path: Path) -> None:
    embedder = MockEmbedding()
    core = _core(tmp_path, embedder)
    trace, sources = _retrieval_of(core, "我的資料裡，running shoes 多久要換？")
    assert trace.items() >= {"mode": "lexical", "reason": "no_grant"}.items() and sources == ["source.shoes"]
    assert embedder.sent == []


def test_a_failed_turn_names_the_reason_on_the_reply_and_the_library_status(tmp_path: Path) -> None:
    embedder = MockEmbedding(fail=True, code="TIMEOUT")
    core = _core(tmp_path, embedder)
    _grant(core)
    response, thread = core.chat(SaiRequest(input="running shoes"), client_turn_id="ctid-425-timeout")
    notice = {"mode": "lexical", "reason": "timeout"}
    assert response.metadata["retrieval"] == notice
    assert core.run_summary(response.run_id)["retrieval"]["reason"] == "timeout"
    saved = core.conversations.list_messages(thread["id"], workspace_id=WS)[-1]
    assert saved.metadata["retrieval"] == notice
    preview = core.library_jobs.retrieval_preview()
    assert preview["fallback"] == "timeout" and preview["problem"] is None
    again, _thread = core.chat(SaiRequest(input="running shoes"), client_turn_id="ctid-425-timeout")
    assert again.metadata["retrieval"] == notice


def test_a_hybrid_turn_adds_no_retrieval_notice(tmp_path: Path) -> None:
    embedder = MockEmbedding()
    core = _core(tmp_path, embedder)
    _grant(core)
    response, thread = core.chat(SaiRequest(input="running shoes"))
    assert "retrieval" not in response.metadata
    assert core.run_summary(response.run_id)["retrieval"]["mode"] == "hybrid"
    saved = core.conversations.list_messages(thread["id"], workspace_id=WS)[-1]
    assert "retrieval" not in saved.metadata
    assert core.library_jobs.retrieval_preview()["fallback"] is None
    picked = core.handle(SaiRequest(
        input=ZH_COMPOST, metadata={"selected_knowledge_refs": [{"bundle_id": "bundle.eval", "object_id": "segment.0001"}]}))
    assert "retrieval" not in picked.metadata
    assert core.run_summary(picked.run_id)["retrieval"]["reason"] == "explicit_selection"


def test_a_turn_under_a_grant_uses_hybrid_retrieval(tmp_path: Path) -> None:
    embedder = MockEmbedding()
    core = _core(tmp_path, embedder)
    grant = _grant(core)
    assert grant["purpose"] == "library_retrieval" and grant["egress_host"] == "local" and grant["v"] == 2
    trace, sources = _retrieval_of(core, f"我的資料裡，{ZH_COMPOST}")
    assert trace["mode"] == "hybrid" and sources == ["source.compost"]
    used = core.library_jobs.retrieval_preview()["grant"]
    assert used["used_calls"] == 3 and used["used_tokens_est"] > 0


@pytest.mark.parametrize("question", [ZH_COMPOST, f"我的資料裡，{ZH_COMPOST}"])
def test_a_question_uses_hybrid_retrieval_whether_or_not_it_says_i(tmp_path: Path, question: str) -> None:
    core = _core(tmp_path, MockEmbedding())
    _grant(core)
    trace, sources = _retrieval_of(core, question)
    assert trace["mode"] == "hybrid" and sources == ["source.compost"]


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


def test_using_a_grant_adds_no_row_and_does_not_read_the_grant_file_again(tmp_path: Path, monkeypatch) -> None:
    core = _core(tmp_path, MockEmbedding())
    jobs = core.library_jobs
    _grant(core)
    rows = jobs.grants_file.read_text(encoding="utf-8").count("\n")
    reads = []
    real = library_jobs.read_jsonl_safe
    monkeypatch.setattr(library_jobs, "read_jsonl_safe", lambda path: reads.append(path) or real(path))
    assert jobs.retrieval_permit(0) is None
    for _ in range(50):
        assert jobs.retrieval_permit(10) is None
    assert jobs.grants_file.read_text(encoding="utf-8").count("\n") == rows
    assert len(reads) <= 1
    used = jobs.retrieval_preview()["grant"]
    assert (used["used_calls"], used["used_tokens_est"]) == (50, 500)


def test_a_preview_that_read_the_use_file_before_a_permit_wrote_it_keeps_the_newer_use(
    tmp_path: Path, monkeypatch
) -> None:
    """SAI-620 S17: the preview reads the old use, a permit writes 10 tokens, then the preview stores what it read."""
    core = _core(tmp_path, MockEmbedding())
    jobs = core.library_jobs
    _grant(core)
    jobs._retrieval_used = None
    read, go = threading.Event(), threading.Event()
    real = Path.read_text

    def slow_read(path: Path, *args, **kwargs) -> str:
        try:
            return real(path, *args, **kwargs)
        finally:
            if path == jobs.retrieval_use_file and not read.is_set():
                read.set()
                go.wait(5)

    monkeypatch.setattr(Path, "read_text", slow_read)
    preview = threading.Thread(target=jobs.retrieval_preview)
    preview.start()
    assert read.wait(5)
    permit = threading.Thread(target=jobs.retrieval_permit, args=(10,))
    permit.start()
    permit.join(0.5)
    go.set()
    preview.join(5)
    permit.join(5)
    assert jobs.retrieval_preview()["grant"]["used_tokens_est"] == 10


def test_the_use_of_a_grant_survives_a_restart(tmp_path: Path) -> None:
    core = _core(tmp_path, MockEmbedding())
    _grant(core, max_tokens=100)
    assert core.library_jobs.retrieval_permit(60) is None
    again = _core(tmp_path, MockEmbedding())
    assert again.library_jobs.retrieval_preview()["grant"]["used_calls"] == 1
    assert again.library_jobs.retrieval_permit(60) == "token_budget"


def test_a_grant_row_written_before_the_use_file_keeps_its_use(tmp_path: Path) -> None:
    core = _core(tmp_path, MockEmbedding())
    jobs = core.library_jobs
    grant = _grant(core, max_tokens=100)
    old = {**grant, "v": 1, "used_calls": 4, "used_tokens_est": 70}
    jobs._append(jobs.grants_file, old)
    again = _core(tmp_path, MockEmbedding())
    assert again.library_jobs.retrieval_preview()["grant"]["used_tokens_est"] == 70
    assert again.library_jobs.retrieval_permit(40) == "token_budget"
    assert again.library_jobs.retrieval_permit(20) is None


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


def test_the_preview_says_why_a_given_consent_no_longer_works(tmp_path: Path, monkeypatch) -> None:
    core = _core(tmp_path, MockEmbedding())
    jobs = core.library_jobs
    assert jobs.retrieval_preview()["problem"] is None
    grant = _grant(core, max_tokens=10, ttl_hours=1)
    assert jobs.retrieval_preview()["problem"] is None
    assert jobs.retrieval_permit(10) is None
    assert jobs.retrieval_preview()["problem"] == "token_budget"
    core.assembler.hybrid_retriever.embedder.embedding_model = "mock-embed-2"
    assert jobs.retrieval_preview()["problem"] == "engine_changed"
    core.assembler.hybrid_retriever.embedder.embedding_model = "mock-embed"
    later = library_jobs._now() + timedelta(hours=2)
    monkeypatch.setattr(library_jobs, "_now", lambda: later)
    preview = jobs.retrieval_preview()
    assert preview["grant"] is None and preview["problem"] == "grant_expired"
    jobs.revoke(grant["id"])
    assert jobs.retrieval_preview()["problem"] is None


@pytest.mark.parametrize("options", [{}, {"ttl_hours": 10_000}])
def test_a_retrieval_grant_lasts_thirty_days_by_default_and_at_most(tmp_path: Path, options: dict) -> None:
    core = _core(tmp_path, MockEmbedding())
    grant = _grant(core, **options)
    lasts = library_jobs.datetime.fromisoformat(grant["expires_at"]) - library_jobs._now()
    assert timedelta(days=29, hours=23) < lasts <= timedelta(days=30)


def test_the_grant_is_made_and_revoked_through_the_owner_routes(tmp_path: Path, monkeypatch) -> None:
    import json
    import threading
    import urllib.error
    import urllib.request
    from http.server import ThreadingHTTPServer

    from sai.runtime import server as srv

    embedder = MockEmbedding()
    core = _core(tmp_path, embedder)
    monkeypatch.setattr(srv, "_CORE", core)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.SaiRuntimeHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"

    def call(method: str, path: str, body=None) -> tuple[int, dict]:
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(base + path, data=data, method=method,
                                         headers={"Content-Type": "application/json"} if data is not None else {})
        try:
            with urllib.request.urlopen(request, timeout=10) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read() or b"{}")

    try:
        status, view = call("GET", "/v1/library/retrieval")
        assert status == 200 and view["grant"] is None and view["scope"]["passages"] == 3
        consent = {k: view[k] for k in ("purpose", "provider", "models", "egress_host")}
        assert call("POST", "/v1/library/grants", {"consent": {**consent, "egress_host": "elsewhere"}})[0] == 409
        status, made = call("POST", "/v1/library/grants", {"consent": consent})
        assert status == 201 and call("GET", "/v1/library/retrieval")[1]["grant"]["id"] == made["grant"]["id"]
        status, revoked = call("POST", f"/v1/library/grants/{made['grant']['id']}/revoke", {})
        assert status == 200 and revoked["grant"]["revoked_at"]
        assert call("GET", "/v1/library/retrieval")[1]["grant"] is None
        assert core.library_jobs.retrieval_permit(1) == "no_grant"
    finally:
        httpd.shutdown()
        httpd.server_close()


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
    adapter = _adapter(
        {
            "embeddings": (
                200,
                {
                    "data": [{"index": 1, "embedding": [0, 1]}, {"index": 0, "embedding": [1, 0]}],
                    "fingerprint": "f1",
                    "usage": {"total_tokens": 7},
                },
            ),
            "reranks": (
                200,
                {
                    "results": [{"index": 1, "relevance_score": 0.2}, {"index": 0, "relevance_score": 0.8}],
                    "usage": {"total_tokens": 9},
                },
            ),
        },
        seen,
        calls,
    )
    assert adapter.host == "example.test"
    assert adapter.embed(["a", "b"]) == Embedded([[1.0, 0.0], [0.0, 1.0]], 7, "f1")
    assert adapter.rerank("q", ["a", "b"]) == Reranked([(0, 0.8), (1, 0.2)], 9)
    assert seen == [
        ("https://example.test/compatible-mode/v1/embeddings",
         {"model": "embed-x", "input": ["a", "b"], "dimensions": 2, "encoding_format": "float"}),
        ("https://example.test/compatible-api/v1/reranks",
         {"model": "rerank-x", "query": "q", "documents": ["a", "b"], "top_n": 2}),
    ]
    assert calls == [("embed-x", True, 7), ("rerank-x", True, 9)]


class _Router:
    def __init__(self, engine: dict) -> None:
        self.config = {"retrieval": {"provider": "own", "engines": {"own": engine}}}


RETRIEVAL = {"base_url": "https://example.test/v1", "embedding_model": "e", "rerank_model": "r",
             "rerank_path": "/compatible-api/v1/reranks"}


def test_the_configured_engine_is_sais_own_server_at_its_base_url(monkeypatch) -> None:
    monkeypatch.delenv("SAI_RETRIEVAL_BASE_URL", raising=False)
    adapter = embedding.from_router(_Router(RETRIEVAL))
    assert (adapter.name, adapter.host, adapter.dim) == ("own", "example.test", 512)
    assert adapter.rerank_url == "https://example.test/compatible-api/v1/reranks"


@pytest.mark.parametrize("router", [
    _Router({k: v for k, v in RETRIEVAL.items() if k != "base_url"}),
    _Router({}),
    _Router({**RETRIEVAL, "rerank_path": "https://elsewhere.test/reranks"}),
    _Router({**RETRIEVAL, "rerank_path": "http://example.test/reranks"}),
])
def test_no_provider_without_a_server_or_with_a_reranker_somewhere_else(router, monkeypatch) -> None:
    monkeypatch.delenv("SAI_RETRIEVAL_BASE_URL", raising=False)
    assert embedding.from_router(router) is None


@pytest.mark.parametrize("reply", [(500, {"error": "down"}), (200, {"data": [{"index": 0, "embedding": [1]}]})])
def test_a_bad_answer_is_an_embedding_error(reply) -> None:
    calls: list = []
    with pytest.raises(EmbeddingError):
        _adapter({"embeddings": reply}, [], calls).embed(["a"])
    assert calls[0][0] == "embed-x"
