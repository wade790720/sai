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

import contextvars
import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from sai.connectors.web.script_data import page_heading
from sai.knowledge.vector_index import BATCH, IndexItem, VectorIndex
from sai.models.base import LOOPBACK
from sai.models.call_log import call_scope
from sai.models.embedding import EmbeddingError
from sai.runtime import retrieval_service
from sai.runtime.knowledge_retriever import (
    DEFAULT_CHAR_BUDGET,
    DEFAULT_MAX_OBJECTS,
    DEFAULT_MAX_SOURCES,
    KnowledgeRetriever,
    Ranked,
    RetrievedKnowledgeItem,
    lead,
    question_tokens,
    to_passages,
    unasked_layout,
)
from sai.runtime.personal_context import (
    BODY_LIMIT_SCORE,
    DEFAULT_WORKSPACE_ID,
    PersonalContextCategory,
    PersonalContextItem,
    limits_the_body,
)

LEXICAL_TOP_N = 20
VECTOR_TOP_N = 20
RERANK_TOP_N = 20
RRF_K = 60
#: A passage enters the prompt only when the reranker scores it at least this. Measured with
#: scripts/library_retrieval_eval.py on Qwen3-Reranker-0.6B (its logit through a sigmoid,
#: 2026-12-24): support passages score near 0.99, others near 0.001, and floors from 0.1 to 0.7
#: keep 33 of 34 questions; at 0.5 about 80% of the passages kept come from a support document.
#: The scale belongs to the model: measure again before configuring another reranker.
RELEVANCE_MIN = 0.5
PASSAGE_CHARS = 1200
TURN_SYNC_ROWS = 2 * BATCH
PROBE = "probe"
PROVIDER_REST_SECONDS = 60
#: A chat turn waits at most this long to learn which Personal Context items bear on the question.
BEARING_SECONDS = 1.5
#: Texts of Personal Context in one embedding call.
BEARING_BATCH = 32
#: The cosine an item needs, and how far below the best item it may be. Chosen on
#: tests/fixtures/personal_context_tuning.yaml (2026-12-26, Qwen3-Embedding-0.6B). Of 35 wanted items 0.40 misses 4 with
#: 30 extra, 0.42 misses 5 with 26, and 0.44 misses 7 with 25. The second is the tightest that misses no more. Measure
#: again before another embedding model (scripts/context_selection_eval.py).
BEARS_MIN = 0.42
BEARS_BELOW_BEST = 0.08
_FACT_FOR = (
    "Instruct: Given a question a person asks, retrieve the facts about that person that a good answer must take into "
    "account\nQuery: {}"
)
#: What a request can be about. A limit on the body matters through the first two: what a person takes in and what the
#: body does. "Dinner" and "allergic to peanuts" are far apart, and both are close to the first.
_PARTS_OF_LIFE = (
    "想吃什麼、喝什麼或吃什麼藥",
    "想做運動、搬東西或其他要用身體的事",
    "想處理錢的事",
    "想安排時間或行程",
    "想寫東西或改文字",
    "想學一門知識，或問一件事實",
    "想處理工作或生意上的事",
    "想跟別人溝通或處理關係",
    "想買東西或挑選物品",
    "想修理東西或使用電腦",
    "想決定名字、顏色或設計",
)
#: How much closer than to the average part a question must be. On 82 questions labelled by part this misses 1 of 40
#: and is wrong for 13 of 124; from 0.025 to 0.03 nothing changes on the tuning set.
PART_MIN = 0.025
#: The same for a CONSTRAINT that no health word names ("my knee gives way"), before it counts as a limit on the body.
#: The lowest step of 0.005 at which at most 1 in 10 of the unrelated `limits` of the tuning set count. There it knows
#: 44 of 52 limits; 0.06 knows 46 and counts 6 of 36 unrelated ones, 0.09 knows 37 and counts none.
BODY_LIMIT_MIN = 0.075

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


def retrieval_notice(trace: Any) -> dict[str, str] | None:
    """What the chat turn shows, or None when this turn stays quiet."""
    if not isinstance(trace, dict) or trace.get("mode") != "lexical":
        return None
    reason = trace.get("cause") if trace.get("reason") == "provider_resting" else trace.get("reason")
    if reason not in VISIBLE_FALLBACK:
        return None
    return {"mode": "lexical", "reason": str(reason)}


class Retrieved(list):
    """The retrieved items, with how they were found: {mode, reason?, ...}."""

    def __init__(self, items: list[RetrievedKnowledgeItem], trace: dict[str, Any]) -> None:
        super().__init__(items)
        self.trace = trace


def passage(candidate: Any) -> str:
    title = page_heading(candidate.title or "")
    title = "" if title in candidate.text[:200] else title
    return f"{title}\n{candidate.text}".strip()[:PASSAGE_CHARS]


def _dot(left: list[float], right: list[float]) -> float:
    return sum(a * b for a, b in zip(left, right, strict=True))


class HybridRetriever:
    def __init__(
        self,
        lexical: KnowledgeRetriever,
        *,
        embedder: Any,
        index_root: Path,
        permit: Callable[[int], str | None],
        service: Any = None,
        may_install: Callable[[], bool] = lambda: False,
    ) -> None:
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
        self._fallback_reason: str | None = None
        #: The vector of each Personal Context text and part of life, in memory only, and the model files that made them.
        self._facts: dict[str, list[float]] = {}
        self._facts_by = ""
        self._facts_lock = threading.Lock()
        self._facts_resting_until = 0.0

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

    def _pay(self, chars: int) -> None:
        reason = self.permit(chars)
        if reason:
            raise PermissionError(reason)

    def live(self, workspace_id: str) -> set[tuple]:
        """The key of each passage that may be sent now. A list of passages read earlier can hold text that the person
        took away since, so every request asks this last."""
        return {(c.bundle_id, c.object_id) for c in self.lexical.candidates(workspace_id)}

    def _sync(self, workspace_id: str, items: list[IndexItem], limit: int | None = None) -> dict[str, Any]:
        index, stopped, embedded = self.index(workspace_id), None, None

        def in_use(batch: list[IndexItem]) -> list[IndexItem]:
            self._pay(sum(len(i.text) for i in batch))
            live = self.live(workspace_id)
            return [i for i in batch if i.key in live]

        try:
            if limit is None:  # a build learns which model files answer before it decides which rows to keep
                self._pay(len(PROBE))
                index.adopt(self.embedder.embed([PROBE]).fingerprint)
                index.take_emptied()  # this build embeds what that adopt dropped
            embedded = index.sync(items, self.embedder.embed, limit=limit, in_use=in_use).embedded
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

    def fallback_notice(self) -> str | None:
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
        lead_sources: frozenset[str] = frozenset(),
        max_objects: int = DEFAULT_MAX_OBJECTS,
        max_sources: int = DEFAULT_MAX_SOURCES,
        char_budget: int = DEFAULT_CHAR_BUDGET,
    ) -> Retrieved:
        ranked = self.lexical.rank(request_text=request_text, workspace_id=workspace_id)
        limits: dict[str, Any] = {"max_objects": max_objects, "max_sources": max_sources, "char_budget": char_budget}

        def passages(found: list[Ranked]) -> list[Ranked]:
            live = self.live(workspace_id)  # `found` can be as old as a model that did not answer in time
            found = [r for r in found if (r.candidate.bundle_id, r.candidate.object_id) in live]
            return lead(to_passages(found, request_text), lead_sources, **limits)

        def lexical(reason: str) -> Retrieved:
            trace: dict[str, Any] = {"mode": "lexical", "reason": reason}
            if reason == "provider_resting" and self._fallback_reason:
                trace["cause"] = self._fallback_reason
            return Retrieved(self.lexical.select(passages(ranked), **limits), trace)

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
        return Retrieved(
            self.lexical.select(passages(kept), **limits),
            {
                "mode": "hybrid",
                "pool": len(scored),
                "kept": len(kept),
                "top_score": round(scored[0].score, 3) if scored else None,
                "pending": pending,
            },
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
        asked_for = question_tokens(question)
        layout = {key for key, c in candidates.items() if unasked_layout(c, asked_for)}
        hits = index.search(asked.vectors[0], VECTOR_TOP_N + len(layout), asked.fingerprint)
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

        def split(keys: list[tuple], n: int) -> tuple[list[tuple], list[tuple]]:
            """The first n of the text and the first n of page layout, so neither takes a place of the other."""
            return [k for k in keys if k not in layout][:n], [k for k in keys if k in layout][:n]

        # Page layout joins only from the nearest VECTOR_TOP_N, so a question with none there gets none.
        nearest = [key for n, (key, _cosine) in enumerate(hits) if n < VECTOR_TOP_N or key not in layout]
        for keys, n in ((list(lexical_by_key), LEXICAL_TOP_N), (nearest, VECTOR_TOP_N)):
            for group in split(keys, n):
                for rank, key in enumerate(group):
                    if key in candidates:
                        fused[key] = fused.get(key, 0.0) + 1.0 / (RRF_K + rank + 1)
        text, labels = split(sorted(fused, key=lambda k: -fused[k]), RERANK_TOP_N)
        pool = text + labels
        if not pool:
            return [], pending
        passages = [passage(candidates[k]) for k in pool]
        reason = self.permit(len(question) + sum(len(p) for p in passages))
        if reason:
            return reason
        live = self.live(workspace_id)
        pool = [k for k in pool if k in live]
        if not pool:
            return [], pending
        with call_scope(stage="rerank"):
            scores = self.embedder.rerank(question, [passage(candidates[k]) for k in pool]).scores
        out: list[Ranked] = []
        for i, score in scores:
            found = lexical_by_key.get(pool[i])
            if pool[i] in layout:  # the reranker scores the heading: keep page layout, after all real text
                score = min(score, RELEVANCE_MIN)
            out.append(
                Ranked(
                    candidates[pool[i]], score, alias_only=bool(found and found.alias_only), semantic_only=found is None
                )
            )
        return sorted(out, key=lambda r: -r.score), pending

    def bearing(self, question: str, items: list[PersonalContextItem]) -> dict[str, float] | None:
        """The Personal Context items that bear on the question, by id, with their cosine, and BODY_LIMIT_SCORE more for a
        limit on the body. None means that words decide this turn, and it comes within BEARING_SECONDS. The items go to
        a service on this computer only, under the person's retrieval grant (ADR-139)."""
        question = question.strip()
        if (
            len(question) > PASSAGE_CHARS
        ):  # a long paste would take longer than the turn waits; the request is at an end
            question = f"{question[: PASSAGE_CHARS // 2]}\n{question[-PASSAGE_CHARS // 2 :]}"
        if (
            not question
            or not items
            or self.embedder is None
            or self.embedder.host not in LOOPBACK
            or time.monotonic() < self._facts_resting_until
            or self.permit(0)
            or not self._facts_lock.acquire(blocking=False)
        ):
            return None
        found: list[dict[str, float]] = []
        until = time.monotonic() + BEARING_SECONDS

        def ask() -> None:
            try:
                bears = self._bearing(question, items, until)
                if bears is not None:
                    found.append(bears)
            except PermissionError:
                pass
            except (EmbeddingError, OSError) as exc:
                # The message can hold the service's answer, and that can hold an item.
                log.warning("personal context is chosen by words: %s", getattr(exc, "code", type(exc).__name__))
                self._facts_resting_until = time.monotonic() + PROVIDER_REST_SECONDS
            finally:
                self._facts_lock.release()

        asking = threading.Thread(target=contextvars.copy_context().run, args=(ask,), daemon=True)
        asking.start()
        asking.join(BEARING_SECONDS)
        return found[0] if found else None

    def _bearing(self, question: str, items: list[PersonalContextItem], until: float) -> dict[str, float] | None:
        texts = {i.id: f"{i.title}\n{i.content}"[:PASSAGE_CHARS] for i in items}
        known = dict.fromkeys((*_PARTS_OF_LIFE, *texts.values()))
        self._facts = {t: v for t, v in self._facts.items() if t in known}
        missing = [t for t in known if t not in self._facts]
        with call_scope(stage="personal_context"):
            # A first turn that is too slow still leaves the vectors for the next one.
            for at in range(0, len(missing), BEARING_BATCH):
                batch = missing[at : at + BEARING_BATCH]
                self._facts.update(zip(batch, self._facts_from(batch), strict=True))
            if time.monotonic() > until:
                return None
            asked, plain = self._facts_from([_FACT_FOR.format(question), question])
        if not known.keys() <= self._facts.keys():
            return None
        near = {key: _dot(asked, self._facts[text]) for key, text in texts.items()}
        best = max((near[i.id] for i in items if i.category != PersonalContextCategory.LANGUAGE.value), default=0.0)
        bears = {key: c for key, c in near.items() if c >= max(BEARS_MIN, best - BEARS_BELOW_BEST)}
        about = self._leaning(plain)
        for item in items:
            takes_in, uses_body = self._leaning(self._facts[texts[item.id]])
            limit = limits_the_body(item) or (
                item.category == PersonalContextCategory.CONSTRAINT.value and max(takes_in, uses_body) >= BODY_LIMIT_MIN
            )
            if limit and (item.id in bears or about[uses_body > takes_in] >= PART_MIN):
                bears[item.id] = BODY_LIMIT_SCORE + near[item.id]
        return bears

    def _leaning(self, vector: list[float]) -> tuple[float, float]:
        """How much closer a text is to taking something in, and to using the body, than to the average part of life."""
        parts = [_dot(vector, self._facts[part]) for part in _PARTS_OF_LIFE]
        average = sum(parts) / len(parts)
        return parts[0] - average, parts[1] - average

    def _facts_from(self, texts: list[str]) -> list[list[float]]:
        self._pay(sum(len(t) for t in texts))
        made = self.embedder.embed(texts)
        if made.fingerprint != self._facts_by:  # vectors of other model files do not compare
            self._facts.clear()
            self._facts_by = made.fingerprint
        return made.vectors
