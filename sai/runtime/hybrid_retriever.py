"""Hybrid retrieval over Workspace Knowledge: lexical candidates plus embedding
candidates, fused, then reranked.

    question -> lexical rank ----\\
                                  +-> reciprocal rank fusion -> rerank -> relevance floor -> prompt budget
    question -> vector search ---/

The lexical retriever stays as it is and is the fallback: with no embedding
provider, no Library grant, a provider the privacy setting does not allow, an
explicit selection, or a provider failure, `retrieve` returns exactly what the
lexical retriever returns and sends nothing. A failure is quota_exhausted,
missing_key, timeout, unreachable (Sai's own server on this computer does not answer,
or it is starting), host_unreachable (a server on another host does not answer),
not_installed (Sai's own server cannot run on this computer), or provider_error.

Provider-neutral like the lexical retriever: the embedding provider and the
grant check are passed in.
"""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional

from sai.knowledge.vector_index import BATCH, IndexItem, VectorIndex
from sai.runtime.knowledge_retriever import (
    DEFAULT_CHAR_BUDGET,
    DEFAULT_MAX_OBJECTS,
    DEFAULT_MAX_SOURCES,
    KnowledgeRetriever,
    Ranked,
    RetrievedKnowledgeItem,
)
from sai.runtime.personal_context import DEFAULT_WORKSPACE_ID

#: Candidates each side gives to the fusion, and passages the reranker reads.
LEXICAL_TOP_N = 20
VECTOR_TOP_N = 20
RERANK_TOP_N = 20
#: Reciprocal rank fusion constant (the usual value; a larger one flattens the ranks).
RRF_K = 60
#: A passage enters the prompt only when the reranker scores it at least this. Measured with
#: scripts/library_retrieval_eval.py on Qwen3-Reranker-0.6B (its logit through a sigmoid,
#: 2026-11-14): support passages score near 0.99, others near 0.001, and floors from 0.1 to 0.7
#: keep 33 of 34 questions; at 0.5 about 83% of the passages kept come from a support document.
#: The scale belongs to the model: measure again before configuring another reranker.
RELEVANCE_MIN = 0.5
#: Characters of one passage sent to the embedder and to the reranker.
#: shortcut: a longer segment is judged by its first 1,200 characters; when a library
#: holds such segments (a PDF with no paragraph breaks), index them in windows.
PASSAGE_CHARS = 1200
#: New or changed passages a chat turn may embed before it searches. A full build runs apart.
TURN_SYNC_ROWS = 2 * BATCH
#: After a provider error, turns stay lexical this long instead of waiting on it again.
PROVIDER_REST_SECONDS = 60

log = logging.getLogger(__name__)


#: Reasons a person can act on. Other lexical reasons stay off the chat turn and the library status.
VISIBLE_FALLBACK = frozenset({"quota_exhausted", "missing_key", "timeout", "unreachable", "host_unreachable",
                              "not_installed"})

_ERROR_REASON = {
    "QUOTA_EXHAUSTED": "quota_exhausted",
    "NOT_CONFIGURED": "missing_key",
    "AUTH_FAILED": "missing_key",
    "TIMEOUT": "timeout",
    "NETWORK": "unreachable",
}


def fallback_reason(exc: BaseException) -> str:
    """Map a provider exception onto a retrieval reason. Classification happened at the HTTP boundary."""
    code = getattr(exc, "code", None)
    if isinstance(code, str):
        return _ERROR_REASON.get(code, "provider_error")
    return "provider_error"


def retrieval_notice(trace: Any) -> Optional[dict[str, str]]:
    """What the chat turn shows, or None when this turn stays quiet."""
    if not isinstance(trace, dict) or trace.get("mode") != "lexical":
        return None
    reason = trace.get("cause") if trace.get("reason") == "provider_resting" else trace.get("reason")
    if reason not in VISIBLE_FALLBACK:
        return None
    return {"mode": "lexical", "reason": str(reason)}


class Retrieved(list):
    """The retrieved items, with how they were found: {mode, reason?, ...}."""

    trace: dict[str, Any]

    def __init__(self, items: list[RetrievedKnowledgeItem], trace: dict[str, Any]) -> None:
        super().__init__(items)
        self.trace = trace


def passage(candidate: Any) -> str:
    title = candidate.title if candidate.title and candidate.title not in candidate.text[:200] else ""
    return f"{title}\n{candidate.text}".strip()[:PASSAGE_CHARS]


class HybridRetriever:
    def __init__(self, lexical: KnowledgeRetriever, *, embedder: Any, index_root: Path,
                 permit: Callable[[int], Optional[str]], service: Any = None) -> None:
        self.lexical = lexical
        #: sai.models.embedding.EmbeddingProvider, or None (no provider configured).
        self.embedder = embedder
        self.index_root = Path(index_root)
        #: permit(tokens) charges the Library grant before text is sent. It returns
        #: None when the call may go out, else the reason it may not. permit(0) only
        #: asks whether a usable grant exists; it charges nothing.
        self.permit = permit
        #: sai.runtime.retrieval_service.RetrievalService for Sai's own server on this computer, else None.
        self.service = service
        self._indexes: dict[str, VectorIndex] = {}
        self._index_lock = threading.Lock()
        self._build_lock = threading.Lock()
        self._resting_until = 0.0
        #: The last quota, missing-key, or timeout failure, until a turn retrieves with mode hybrid.
        self._fallback_reason: Optional[str] = None

    # -- index --------------------------------------------------------------
    def index(self, workspace_id: str) -> VectorIndex:
        e = self.embedder
        key = f"{workspace_id}|{e.name}|{e.embedding_model}|{e.dim}"
        with self._index_lock:  # two first turns must not open two copies of one file
            if key not in self._indexes:
                self._indexes[key] = VectorIndex(self.index_root / workspace_id, provider=e.name,
                                                 model=e.embedding_model, dim=e.dim)
                self._indexes[key].drop_others()  # a changed model or dimension leaves no old folder
            return self._indexes[key]

    def _items(self, candidates: Any) -> list[IndexItem]:
        return [IndexItem(key=(c.bundle_id, c.object_id), source_id=c.source_id, text=passage(c)) for c in candidates]

    def _embed_paid(self, texts: list[str]) -> list[list[float]]:
        reason = self.permit(sum(len(t) for t in texts))
        if reason:
            raise PermissionError(reason)
        return self.embedder.embed(texts).vectors

    def _sync(self, workspace_id: str, items: list[IndexItem], limit: Optional[int] = None) -> dict[str, Any]:
        index, stopped, embedded = self.index(workspace_id), None, None
        try:
            embedded = index.sync(items, self._embed_paid, limit=limit).embedded
        except PermissionError as exc:
            stopped = str(exc)
        return {"rows": len(index), "embedded": embedded, "pending": len(index.missing(items)), "stopped": stopped}

    def build(self, workspace_id: str = DEFAULT_WORKSPACE_ID) -> dict[str, Any]:
        """Embed every passage that is not in the index yet. Safe to call again:
        it embeds only what is missing. A provider error stops it; the rows done so far stay."""
        if self.embedder is None:
            return {"rows": 0, "embedded": 0, "pending": 0, "stopped": "no_embedding_provider"}
        with self._build_lock:
            try:
                return self._sync(workspace_id, self._items(self.lexical.candidates(workspace_id)))
            except Exception as exc:  # noqa: BLE001 — reported to the caller, never raised into a thread
                log.warning("vector index build stopped: %s", exc)
                return {"rows": len(self.index(workspace_id)), "embedded": None, "pending": None,
                        "stopped": "provider_error"}

    def fallback_notice(self) -> Optional[str]:
        """Why turns are on words until hybrid retrieval works again, or None."""
        if self.service is not None:
            if self.service.missing():
                return "not_installed"
            if self._fallback_reason == "not_installed":
                self._fallback_reason = None  # its Python was installed since that turn
        return self._fallback_reason

    def status(self, workspace_id: str = DEFAULT_WORKSPACE_ID) -> dict[str, Any]:
        """What a build would send, and what is indexed now. Sends nothing."""
        if self.embedder is None:
            return {"rows": 0, "pending": 0, "passages": 0, "chars": 0}
        index, items = self.index(workspace_id), self._items(self.lexical.candidates(workspace_id))
        return {"rows": len(index), "pending": len(index.missing(items)), "passages": len(items),
                "chars": sum(len(i.text) for i in items)}

    # -- retrieval ----------------------------------------------------------
    def retrieve(
        self,
        *,
        request_text: str,
        workspace_id: str = DEFAULT_WORKSPACE_ID,
        explicit_ids: Optional[list[str]] = None,
        explicit_refs: Optional[list[dict[str, Any]]] = None,
        max_objects: int = DEFAULT_MAX_OBJECTS,
        max_sources: int = DEFAULT_MAX_SOURCES,
        char_budget: int = DEFAULT_CHAR_BUDGET,
    ) -> Retrieved:
        ranked = self.lexical.rank(request_text=request_text, workspace_id=workspace_id,
                                   explicit_ids=explicit_ids, explicit_refs=explicit_refs)
        limits = {"max_objects": max_objects, "max_sources": max_sources, "char_budget": char_budget}

        def lexical(reason: str) -> Retrieved:
            trace: dict[str, Any] = {"mode": "lexical", "reason": reason}
            # provider_resting is the rest itself. The notice still needs the failure that started it.
            if reason == "provider_resting" and self._fallback_reason:
                trace["cause"] = self._fallback_reason
            return Retrieved(self.lexical.select(ranked, **limits), trace)

        if explicit_ids or explicit_refs:
            return lexical("explicit_selection")
        if time.monotonic() < self._resting_until:
            return lexical("provider_resting")
        try:
            scored = self.reranked(request_text, workspace_id, ranked)
        except Exception as exc:  # noqa: BLE001 — a failed provider must not fail the turn
            log.warning("hybrid retrieval fell back to lexical: %s", exc)
            self._resting_until = time.monotonic() + PROVIDER_REST_SECONDS
            reason = fallback_reason(exc)
            if self.service is not None and reason in ("unreachable", "provider_error"):
                # Nothing answers (its starter exited, or it crashed) or it is still loading: start it if needed.
                reason = self.service.ensure() or reason
            elif reason == "unreachable":
                reason = "host_unreachable"  # a server on another host: no local start or restart of Sai helps
            self._fallback_reason = reason if reason in VISIBLE_FALLBACK else None
            return lexical(reason)
        if isinstance(scored, str):
            return lexical(scored)
        scored, pending = scored
        kept = [r for r in scored if r.score >= RELEVANCE_MIN]
        self._fallback_reason = None
        return Retrieved(self.lexical.select(kept, **limits), {
            "mode": "hybrid", "pool": len(scored), "kept": len(kept),
            "top_score": round(scored[0].score, 3) if scored else None,
            # Passages not in the index yet: this turn searched only a part of the library by meaning.
            "pending": pending,
        })

    def reranked(self, request_text: str, workspace_id: str, ranked: list[Ranked]) -> tuple[list[Ranked], int] | str:
        """(every pooled candidate with the reranker's score, best first, before the relevance
        floor; the passages not embedded yet). A string is the reason hybrid retrieval did not run."""
        question = (request_text or "").strip()
        if self.embedder is None:
            return "no_embedding_provider"
        if not question:
            return "empty_question"
        # Without a usable grant nothing below may run: it opens the index and hashes every
        # passage, and no grant is the usual state until a person gives one.
        reason = self.permit(0)
        if reason:
            return reason
        candidates = {(c.bundle_id, c.object_id): c for c in self.lexical.candidates(workspace_id)}
        if not candidates:
            return "empty_library"
        index, items = self.index(workspace_id), self._items(candidates.values())
        if self._build_lock.acquire(blocking=False):  # a running build already does this
            try:
                stopped = self._sync(workspace_id, items, limit=TURN_SYNC_ROWS)["stopped"]
            finally:
                self._build_lock.release()
            if stopped:
                return stopped
        pending = len(index.missing(items))
        reason = self.permit(len(question))
        if reason:
            return reason
        hits = index.search(self.embedder.embed([question]).vectors[0], VECTOR_TOP_N)

        fused: dict[tuple, float] = {}
        lexical_by_key = {(r.candidate.bundle_id, r.candidate.object_id): r for r in ranked}
        for rank, key in enumerate(list(lexical_by_key)[:LEXICAL_TOP_N]):
            fused[key] = fused.get(key, 0.0) + 1.0 / (RRF_K + rank + 1)
        for rank, (key, _cosine) in enumerate(hits):
            if key in candidates:  # a row whose passage left the library is skipped
                fused[key] = fused.get(key, 0.0) + 1.0 / (RRF_K + rank + 1)
        pool = sorted(fused, key=lambda k: -fused[k])[:RERANK_TOP_N]
        if not pool:
            return [], pending
        passages = [passage(candidates[k]) for k in pool]
        reason = self.permit(len(question) + sum(len(p) for p in passages))
        if reason:
            return reason
        out: list[Ranked] = []
        for i, score in self.embedder.rerank(question, passages).scores:
            found = lexical_by_key.get(pool[i])
            out.append(Ranked(candidates[pool[i]], score, alias_only=bool(found and found.alias_only),
                              semantic_only=found is None))
        return out, pending
