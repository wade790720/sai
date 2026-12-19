"""Hybrid retrieval over Workspace Knowledge: lexical and embedding candidates
fused by reciprocal rank, then reranked.

With no embedding provider, no Library grant, a provider the privacy setting
does not allow, an explicit selection, or a provider failure, `retrieve`
returns exactly what the lexical retriever returns and sends nothing. A
failure is quota_exhausted, missing_key, timeout, unreachable (Sai's own server
on this computer does not answer: it is being installed, starting or stopped),
host_unreachable (a server on another host does not answer), or provider_error.
"""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional

from sai.connectors.web.script_data import page_heading
from sai.knowledge.vector_index import BATCH, IndexItem, VectorIndex
from sai.models.embedding import Embedded
from sai.runtime import retrieval_service
from sai.runtime.knowledge_retriever import (
    DEFAULT_CHAR_BUDGET,
    DEFAULT_MAX_OBJECTS,
    DEFAULT_MAX_SOURCES,
    KnowledgeRetriever,
    Ranked,
    RetrievedKnowledgeItem,
    lead,
    to_passages,
)
from sai.runtime.personal_context import DEFAULT_WORKSPACE_ID

LEXICAL_TOP_N = 20
VECTOR_TOP_N = 20
RERANK_TOP_N = 20
RRF_K = 60
#: A passage enters the prompt only when the reranker scores it at least this. Measured with
#: scripts/library_retrieval_eval.py on Qwen3-Reranker-0.6B (its logit through a sigmoid,
#: 2026-11-14): support passages score near 0.99, others near 0.001, and floors from 0.1 to 0.7
#: keep 33 of 34 questions; at 0.5 about 83% of the passages kept come from a support document.
#: The scale belongs to the model: measure again before configuring another reranker.
RELEVANCE_MIN = 0.5
PASSAGE_CHARS = 1200
TURN_SYNC_ROWS = 2 * BATCH
PROBE = "probe"
PROVIDER_REST_SECONDS = 60

log = logging.getLogger(__name__)


VISIBLE_FALLBACK = frozenset({"quota_exhausted", "missing_key", "timeout", "unreachable", "host_unreachable"})

_ERROR_REASON = {
    "QUOTA_EXHAUSTED": "quota_exhausted",
    "NOT_CONFIGURED": "missing_key",
    "AUTH_FAILED": "missing_key",
    "TIMEOUT": "timeout",
    "NETWORK": "unreachable",
}


def fallback_reason(exc: BaseException) -> str:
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
    """The retrieved items, with how they were found: {mode, reason?, ...}.
    `matched_sources` is the Source of each best segment before any were joined."""

    def __init__(self, items: list[RetrievedKnowledgeItem], trace: dict[str, Any],
                 matched_sources: Optional[list[str]] = None) -> None:
        super().__init__(items)
        self.trace = trace
        self.matched_sources = matched_sources


def passage(candidate: Any) -> str:
    title = page_heading(candidate.title or "")
    title = "" if title in candidate.text[:200] else title
    return f"{title}\n{candidate.text}".strip()[:PASSAGE_CHARS]


class HybridRetriever:
    def __init__(self, lexical: KnowledgeRetriever, *, embedder: Any, index_root: Path,
                 permit: Callable[[int], Optional[str]], service: Any = None,
                 may_install: Callable[[], bool] = lambda: False) -> None:
        self.lexical = lexical
        self.embedder = embedder
        self.index_root = Path(index_root)
        self.permit = permit
        self.service = service
        self.may_install = may_install
        self._indexes: dict[str, VectorIndex] = {}
        self._index_lock = threading.Lock()
        self._build_lock = threading.Lock()
        self._resting_until = 0.0
        self._fallback_reason: Optional[str] = None

    def index(self, workspace_id: str) -> VectorIndex:
        e = self.embedder
        key = f"{workspace_id}|{e.name}|{e.embedding_model}|{e.dim}"
        with self._index_lock:
            if key not in self._indexes:
                self._indexes[key] = VectorIndex(self.index_root / workspace_id, provider=e.name,
                                                 model=e.embedding_model, dim=e.dim)
                self._indexes[key].drop_others()
            return self._indexes[key]

    def _items(self, candidates: Any) -> list[IndexItem]:
        return [IndexItem(key=(c.bundle_id, c.object_id), source_id=c.source_id, text=passage(c)) for c in candidates]

    def _embed_paid(self, texts: list[str]) -> Embedded:
        reason = self.permit(sum(len(t) for t in texts))
        if reason:
            raise PermissionError(reason)
        return self.embedder.embed(texts)

    def _sync(self, workspace_id: str, items: list[IndexItem], limit: Optional[int] = None) -> dict[str, Any]:
        index, stopped, embedded = self.index(workspace_id), None, None
        try:
            if limit is None:  # a build learns which model files answer before it decides which rows to keep
                index.adopt(self._embed_paid([PROBE]).fingerprint)
                index.take_emptied()  # this build embeds what that adopt dropped
            embedded = index.sync(items, self._embed_paid, limit=limit).embedded
        except PermissionError as exc:
            stopped = str(exc)
        return {"rows": len(index), "embedded": embedded, "pending": len(index.missing(items)), "stopped": stopped}

    def build(self, workspace_id: str = DEFAULT_WORKSPACE_ID) -> dict[str, Any]:
        """Embed every passage that is not in the index yet. Safe to call again.
        A provider error stops it and keeps the rows done so far."""
        if self.embedder is None:
            return {"rows": 0, "embedded": 0, "pending": 0, "stopped": "no_embedding_provider"}
        with self._build_lock:
            try:
                return self._sync(workspace_id, self._items(self.lexical.candidates(workspace_id)))
            except Exception as exc:
                log.warning("vector index build stopped: %s", exc)
                return {"rows": len(self.index(workspace_id)), "embedded": None, "pending": None,
                        "stopped": "provider_error"}

    def fallback_notice(self) -> Optional[str]:
        """Why turns are on words until hybrid retrieval works again, or None."""
        if self._fallback_reason == "unreachable" and self.service is not None and self.service.answers():
            self._fallback_reason, self._resting_until = None, 0.0
        return self._fallback_reason

    def consented(self) -> bool:
        return self.permit(0) is None

    def status(self, workspace_id: str = DEFAULT_WORKSPACE_ID) -> dict[str, Any]:
        """What a build would send, and what is indexed now. Sends nothing."""
        if self.embedder is None:
            return {"rows": 0, "pending": 0, "passages": 0, "chars": 0}
        index, items = self.index(workspace_id), self._items(self.lexical.candidates(workspace_id))
        return {"rows": len(index), "pending": len(index.missing(items)), "passages": len(items),
                "chars": sum(len(i.text) for i in items)}

    def retrieve(
        self,
        *,
        request_text: str,
        workspace_id: str = DEFAULT_WORKSPACE_ID,
        explicit_ids: Optional[list[str]] = None,
        explicit_refs: Optional[list[dict[str, Any]]] = None,
        lead_sources: frozenset[str] = frozenset(),
        max_objects: int = DEFAULT_MAX_OBJECTS,
        max_sources: int = DEFAULT_MAX_SOURCES,
        char_budget: int = DEFAULT_CHAR_BUDGET,
    ) -> Retrieved:
        ranked = self.lexical.rank(request_text=request_text, workspace_id=workspace_id,
                                   explicit_ids=explicit_ids, explicit_refs=explicit_refs)
        limits: dict[str, Any] = {"max_objects": max_objects, "max_sources": max_sources, "char_budget": char_budget}

        def passages(found: list[Ranked]) -> list[Ranked]:
            return lead(to_passages(found, request_text), lead_sources, **limits)

        def lexical(reason: str) -> Retrieved:
            trace: dict[str, Any] = {"mode": "lexical", "reason": reason}
            if reason == "provider_resting" and self._fallback_reason:
                trace["cause"] = self._fallback_reason
            return Retrieved(
                self.lexical.select(passages(ranked), **limits),
                trace,
                [i.source_id for i in self.lexical.select(ranked, **limits, join=False) if i.source_id],
            )

        if explicit_ids or explicit_refs:
            return lexical("explicit_selection")
        if time.monotonic() < self._resting_until:
            return lexical("provider_resting")
        try:
            reranked = self.reranked(request_text, workspace_id, ranked)
        except Exception as exc:
            log.warning("hybrid retrieval fell back to lexical: %s", exc)
            self._resting_until = time.monotonic() + PROVIDER_REST_SECONDS
            reason = fallback_reason(exc)
            if self.service is not None and reason in ("unreachable", "provider_error"):
                reason = self.service.ensure(self.consented, self.may_install) or reason
            elif reason == "unreachable":
                reason = "host_unreachable"
            self._fallback_reason = reason if reason in VISIBLE_FALLBACK else None
            return lexical(reason)
        if isinstance(reranked, str):
            return lexical(reranked)
        scored, pending = reranked
        kept = [r for r in scored if r.score >= RELEVANCE_MIN]
        self._fallback_reason = None
        matched = [i.source_id for i in self.lexical.select(kept, **limits, join=False) if i.source_id]
        return Retrieved(
            self.lexical.select(passages(kept), **limits),
            {
                "mode": "hybrid",
                "pool": len(scored),
                "kept": len(kept),
                "top_score": round(scored[0].score, 3) if scored else None,
                "pending": pending,
            },
            matched,
        )

    def reranked(self, request_text: str, workspace_id: str, ranked: list[Ranked]) -> tuple[list[Ranked], int] | str:
        """Every pooled candidate with its reranker score, best first, before the
        relevance floor, and the count of passages not embedded yet. A string is
        the reason hybrid retrieval did not run."""
        question = (request_text or "").strip()
        if self.embedder is None:
            return "no_embedding_provider"
        if not question:
            return "empty_question"
        reason = self.permit(0)
        if reason:
            return reason
        candidates = {(c.bundle_id, c.object_id): c for c in self.lexical.candidates(workspace_id)}
        if not candidates:
            return "empty_library"
        index, items = self.index(workspace_id), self._items(candidates.values())
        if self._build_lock.acquire(blocking=False):
            try:
                stopped = self._sync(workspace_id, items, limit=TURN_SYNC_ROWS)["stopped"]
            finally:
                self._build_lock.release()
            if stopped:
                return stopped
        reason = self.permit(len(question))
        if reason:
            return reason
        asked = self.embedder.embed([question])
        hits = index.search(asked.vectors[0], VECTOR_TOP_N, asked.fingerprint)
        pending = len(index.missing(items))
        # Other model files emptied the index (the server repaired itself): embed the library again as a start
        # would. Only with no build running, since a running build listed its passages before the rows went.
        if self._build_lock.acquire(blocking=False):
            emptied = index.take_emptied()
            self._build_lock.release()
            if emptied:
                retrieval_service.prepare(self, workspace_id)

        fused: dict[tuple, float] = {}
        lexical_by_key = {(r.candidate.bundle_id, r.candidate.object_id): r for r in ranked}
        for rank, key in enumerate(list(lexical_by_key)[:LEXICAL_TOP_N]):
            fused[key] = fused.get(key, 0.0) + 1.0 / (RRF_K + rank + 1)
        for rank, (key, _cosine) in enumerate(hits):
            if key in candidates:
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
