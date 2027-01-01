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
import hashlib
import logging
import math
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from sai.connectors.web.script_data import page_heading
from sai.knowledge.vector_index import BATCH, IndexItem, VectorIndex
from sai.models.base import LOOPBACK
from sai.models.call_log import call_scope
from sai.models.embedding import Embedded, EmbeddingError
from sai.runtime import retrieval_service
from sai.runtime.body_examples import ENTRIES, QUESTIONS, VECTORS, Closeness, Examples, closeness, stored_vectors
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
from sai.runtime.limit_places import Bearing, SureLimit
from sai.runtime.personal_context import (
    BODY_LIMIT_SCORE,
    CONFIRMED_STATUS,
    DEFAULT_WORKSPACE_ID,
    SAI_LIMIT_SCORE,
    PersonalContextCategory,
    PersonalContextItem,
    items_to_rank,
    known_limit,
    limit_text,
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
#: Texts of Personal Context in one embedding call. A question waits behind the call that is under way, and the server
#: embeds 4 at a time, so a larger one gains little.
BEARING_BATCH = 8
#: The newest limits, and then the newest of the other entries, are embedded in blocks of this many, so that no number of
#: old limits holds up a new entry.
BEARING_BLOCK = 200
#: How often the model files may change while one thread embeds the entries. A service whose every answer names other
#: files would keep it at work for ever.
FACTS_CHANGES = 3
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
#: How much closer to the examples of a part than to the rest a question must be (body_examples), and how far the weaker
#: of the two parts may be behind the other. Chosen on `tuning` of tests/fixtures/body_questions.yaml and
#: body_limits_and_questions_2.yaml (2026-12-30), where a missed limit counts for more than an extra entry: all 74
#: questions bring all their limits and 3 of 56 unrelated ones bring some. At 0.01 three miss, and at -0.005 six bring some.
#: The weaker part is at most 0.062 behind there, and 0.1 leaves room for other questions.
PART_MIN = 0.0
PART_BELOW_OTHER = 0.1
#: Examples in one embedding call: the texts are short, and a computer without a graphics card must answer in time.
EXAMPLES_BATCH = 16
#: How much closer to the examples of a limit than to the rest an entry must be before it counts as one with no mark, and
#: how far the weaker part may be behind the other for the limit to come with both. Chosen on `tuning` of the same two sets
#: of entries and on personal_context_tuning.yaml `limits` (2026-12-30): -0.01 knows every limit there, as 0.0 does but for
#: one, and -0.02 takes three more entries that are none. Limits that matter to both are at most
#: 0.065 apart, and one on beer stands 0.075 nearer to the body.
LIMIT_MIN = -0.01
LIMIT_PART_BELOW = 0.1
#: The stored vectors of the examples hold for the service when its own vector of the first one is this close.
SAME_MODEL = 0.99
#: The sha256 of that file. A damaged one is not used: a wrong vector could hide a limit, and embedding the examples again
#: only takes time. `python scripts/body_limit_eval.py examples` prints it.
VECTORS_SHA256 = "b43f214b5d8eb09b080b286dadab930ee9261fbebfbcedb1536cdd234f6502ca"
#: More limits of one standing than places: a limit of the kind that the question is farther from stands behind this many
#: more of the nearer kind for each 1.0 that it is farther. A question as near to both shares the places. One that is 0.08
#: nearer to a kind gives it all 8.
PLACES_BY_CLOSENESS = 100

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


def _plain_dot(left: list[float], right: list[float]) -> float:
    return sum(a * b for a, b in zip(left, right, strict=True))


#: Python 3.12 has a faster one, and a question compares itself with every entry.
_dot: Callable[[list[float], list[float]], float] = getattr(math, "sumprod", _plain_dot)


def _fact(item: PersonalContextItem) -> str:
    """The text of an entry that the service gets."""
    return f"{item.title}\n{limit_text(item)}"[:PASSAGE_CHARS]


def _order_to_embed(items: list[PersonalContextItem]) -> tuple[list[PersonalContextItem], list[PersonalContextItem]]:
    """All items in the order to embed them, and those of them most likely to be a limit on the body. The newest block of
    limits goes first, then the newest block of the rest (a model picks the category, so a limit can be filed anywhere),
    the older limits, and the older rest. Words miss some limits, so in a block those that neither a word nor the
    person names go first, then confirmed before unconfirmed, then newest first."""
    limits: list[tuple[int, bool, bool, int, PersonalContextItem]] = []
    rest: list[PersonalContextItem] = []
    for item in items:
        named = known_limit(item)
        can_be = item.persons_mark is None and item.category == PersonalContextCategory.CONSTRAINT.value
        if named or item.marked_a_limit or can_be:
            limits.append((len(limits) // BEARING_BLOCK, named, item.lifecycle != CONFIRMED_STATUS, len(limits), item))
        else:
            rest.append(item)
    first = [item for *_, item in sorted(limits, key=lambda limit: limit[:4])]
    n = BEARING_BLOCK
    return [*first[:n], *rest[:n], *first[n:], *rest[n:]], first


#: What every text is compared with, embedded once.
_KNOWN_TEXTS = tuple(text for examples in (QUESTIONS, ENTRIES) for group in examples for text in group)
_ENTRIES_FROM = sum(map(len, QUESTIONS))


def _whole_file() -> bool:
    try:
        return hashlib.sha256(VECTORS.read_bytes()).hexdigest() == VECTORS_SHA256
    except OSError:
        return False


def _stored_for(first: list[float]) -> list[list[float]]:
    """The stored vectors of _KNOWN_TEXTS when the model that made `first`, the one of the first text, made them too."""
    stored = stored_vectors(_KNOWN_TEXTS) if _whole_file() else []
    same = bool(stored) and len(stored[0]) == len(first) and _dot(stored[0], first) >= SAME_MODEL
    return stored if same else []


def _places(limits: list[tuple[str, int, float]], to_food: float) -> dict[str, float]:
    """The place of each limit of one standing, 0 first: (id, 1 only about food, -1 only about the body, 0 about both or
    neither, its cosine to the question). The nearer kind comes first, then what is about both, and the farther kind
    stands beside them, PLACES_BY_CLOSENESS back."""
    nearer = 1 if to_food >= 0 else -1
    ranked = sorted(limits, key=lambda limit: (limit[1] == nearer, limit[2]), reverse=True)
    ahead = [item_id for item_id, kind, _ in ranked if kind != -nearer]
    behind = [item_id for item_id, kind, _ in ranked if kind == -nearer]
    back = abs(to_food) * PLACES_BY_CLOSENESS
    return {**{i: float(n) for n, i in enumerate(ahead)}, **{i: n + back for n, i in enumerate(behind)}}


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
        entries: Callable[[], list[PersonalContextItem]] | None = None,
    ) -> None:
        self.lexical = lexical
        self.embedder = embedder
        self.index_root = Path(index_root)
        self.permit = permit
        self.service = service
        self.may_install = may_install
        self.entries = entries
        self._indexes: dict[str, VectorIndex] = {}
        self._index_lock = threading.Lock()
        self._build_lock = threading.Lock()
        self._resting_until = 0.0
        self._fallback_reason: str | None = None
        #: The vector of each Personal Context text and how the text leans (_leaning), in memory only. With the vectors of
        #: _KNOWN_TEXTS and the name of the model files that made them all, they change under _facts_ready only.
        self._facts: dict[str, tuple[list[float], Closeness]] = {}
        self._known: list[list[float]] = []
        self._facts_by = ""
        self._facts_changes = 0
        #: The texts to embed, in order, and whether a thread is at it. One thread at a time, so no text is sent twice.
        self._wanted: list[str] = []
        self._embedding = False
        self._facts_ready = threading.Condition()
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

    def bearing(self, question: str, items: list[PersonalContextItem]) -> Bearing | None:
        """The Personal Context items judged by meaning, by id: the cosine of one that bears on the question, 0 for one
        that does not, and for a limit on the body BODY_LIMIT_SCORE (SAI_LIMIT_SCORE when only Sai's mark brings it as
        one) and up to 1 more by its place among them. Words decide about an item that is not in it (its vector is not
        made yet), and about every item when it is None. `items` come newest first. It comes within BEARING_SECONDS. The
        items go to a service on this computer only, under the person's retrieval grant (ADR-139). What the examples of
        both kinds know is in Bearing.sure only, and changes none of these scores (ADR-160).
        """
        until = time.monotonic() + BEARING_SECONDS
        question = question.strip()
        if (
            len(question) > PASSAGE_CHARS
        ):  # a long paste would take longer than the turn waits; the request is at an end
            question = f"{question[: PASSAGE_CHARS // 2]}\n{question[-PASSAGE_CHARS // 2 :]}"
        if not question or not self._may_read(items):
            return None
        ordered, limits = _order_to_embed(items)
        mine = self._want(ordered)
        asked: list[Embedded] = []
        ended = threading.Event()

        def ask() -> None:
            try:
                self._embed_facts(mine, question, asked)
            except PermissionError:
                pass
            except (EmbeddingError, OSError) as exc:
                # The message can hold the service's answer, and that can hold an item.
                log.warning("personal context is chosen by words: %s", getattr(exc, "code", type(exc).__name__))
                self._facts_resting_until = time.monotonic() + PROVIDER_REST_SECONDS
            finally:
                with self._facts_ready:
                    ended.set()
                    self._facts_ready.notify_all()

        threading.Thread(target=contextvars.copy_context().run, args=(ask,), daemon=True).start()
        # Another thread that embeds the entries can have a long way to go, so then only the limits are worth the wait.
        return self._judge(items, asked, dict.fromkeys(map(_fact, limits)), mine, ended, until)

    def _may_read(self, items: list[PersonalContextItem]) -> bool:
        return bool(
            items
            and self.embedder is not None
            and self.embedder.host in LOOPBACK
            and time.monotonic() >= self._facts_resting_until
            and not self.permit(0)
        )

    def warm(self) -> None:
        """Embed the Personal Context items ahead, so the first question after a start is decided by meaning too. A
        question that comes meanwhile is decided by the vectors made so far, and by words for the rest."""
        items = items_to_rank(self.entries()) if self.entries else []
        if not self._may_read(items):
            return
        try:
            self._embed_facts(self._want(_order_to_embed(items)[0]))
        except PermissionError:
            pass
        except (EmbeddingError, OSError) as exc:
            log.warning("personal context was not embedded ahead: %s", getattr(exc, "code", type(exc).__name__))

    def _want(self, items: list[PersonalContextItem]) -> bool:
        """Say which items need a vector, the first ones first. True hands the embedding to the caller, and False means
        that another thread is at it and goes on with these."""
        with self._facts_ready:
            self._wanted = list(dict.fromkeys(map(_fact, items)))
            known = set(self._wanted)
            self._facts = {t: fact for t, fact in self._facts.items() if t in known}
            mine = not self._embedding
            self._embedding = True
            return mine

    def _embed_facts(self, mine: bool, question: str = "", asked: list[Embedded] | None = None) -> None:
        """Embed the question, and all that is wanted when that is `mine`. A first turn that is too slow still leaves
        the vectors for the next one."""
        more, changes = mine, self._facts_changes
        try:
            with call_scope(stage="personal_context"):
                more = more and self._embed_next()
                if asked is not None:
                    made = self._embed([_FACT_FOR.format(question)])
                    with self._facts_ready:
                        self._adopt(made.fingerprint)
                        asked.append(made)
                        self._facts_ready.notify_all()
                while more and self._facts_changes - changes <= FACTS_CHANGES:
                    more = self._embed_next()
        finally:
            if more:
                with self._facts_ready:
                    self._embedding = False
                    self._facts_ready.notify_all()

    def _embed_next(self) -> bool:
        """Embed the next wanted texts. False: there are none, and the embedding is free for another thread."""
        with self._facts_ready:
            texts = [t for t in self._wanted if t not in self._facts]
            if texts and self.entries:  # the person can delete an entry while the others are embedded
                kept = set(map(_fact, items_to_rank(self.entries())))
                texts = [t for t in texts if t in kept]
            known = len(self._known)
            # The first one alone says whether the stored vectors are of this model, so the rest need not be sent.
            examples = _KNOWN_TEXTS[known:][: EXAMPLES_BATCH if known else 1]
            texts = texts[:BEARING_BATCH]
            if not texts:
                self._embedding = False
                return False
        made = self._embed(list(examples or texts))
        with self._facts_ready:
            self._adopt(made.fingerprint)
            if known == len(self._known):  # fewer when these vectors come from other model files than the examples did
                if examples:
                    self._known += made.vectors if known else _stored_for(made.vectors[0]) or made.vectors
                else:
                    self._facts.update((t, (v, self._leaning(v))) for t, v in zip(texts, made.vectors, strict=True))
            self._facts_ready.notify_all()
        return True

    def _judge(
        self,
        items: list[PersonalContextItem],
        asked: list[Embedded],
        limits: dict[str, None],
        mine: bool,
        ended: threading.Event,
        until: float,
    ) -> Bearing | None:
        """What bearing gives, from the vectors that are there in time, those of the limits first."""
        near: dict[str, float] = {}
        leanings: dict[str, Closeness] = {}
        about, to_food, about_both = (False, False), 0.0, False
        waiting = list(dict.fromkeys((*limits, *map(_fact, items))))
        while waiting and time.monotonic() < until:
            with self._facts_ready:
                same_files = bool(asked) and asked[0].fingerprint == self._facts_by
                found = {t: self._facts[t] for t in waiting if t in self._facts} if same_files else {}
                if not found:
                    nobody = not self._embedding if asked else ended.is_set()
                    if nobody or (asked and not mine and not any(t in limits for t in waiting)):
                        break
                    self._facts_ready.wait(until - time.monotonic())
                    continue
                about, to_food, about_both = self._asks_about(asked[0].vectors[0])
            for text, (vector, leaning) in found.items():
                if time.monotonic() > until:
                    break
                near[text], leanings[text] = _dot(asked[0].vectors[0], vector), leaning
            waiting = [t for t in waiting if t not in near]
        judged = [i for i in items if _fact(i) in near]
        if not judged:
            return None
        best = max(
            (near[_fact(i)] for i in judged if i.category != PersonalContextCategory.LANGUAGE.value), default=0.0
        )
        bears = Bearing()
        standings: dict[tuple[bool, bool], list[tuple[str, int, float]]] = {}
        for item in judged:
            cosine = near[_fact(item)]
            takes_in, uses_body, _ = leaning = leanings[_fact(item)]
            own = cosine >= max(BEARS_MIN, best - BEARS_BELOW_BEST)
            bears[item.id] = cosine if own else 0.0
            says_so = max(takes_in, uses_body) >= LIMIT_MIN
            sure = known_limit(item) or (item.persons_mark is None and says_so)
            only_food = says_so and takes_in - uses_body > LIMIT_PART_BELOW
            only_body = says_so and uses_body - takes_in > LIMIT_PART_BELOW
            if any(about) or about_both:
                both = leaning.nearest_to_both
                if sure or (item.persons_mark is None and both):
                    named, clear = known_limit(item), only_food or only_body
                    bears.sure.append(
                        SureLimit(bool(item.persons_mark), named, clear, cosine, takes_in - uses_body, both, item.id)
                    )
            if not (sure or item.marked_a_limit):
                continue
            if own or (about[0] and not only_body) or (about[1] and not only_food):
                kind = only_food - only_body if any(about) else 0
                standings.setdefault((sure, known_limit(item)), []).append((item.id, kind, cosine))
        for (sure, _known), limits_of_it in standings.items():
            for item_id, place in _places(limits_of_it, to_food).items():
                bears[item_id] = (BODY_LIMIT_SCORE if sure else SAI_LIMIT_SCORE) + 1 / (1 + place)
        bears.about_both = about_both or all(about)
        bears.sure.sort(key=lambda x: x.surety, reverse=True)
        return bears

    def _asks_about(self, vector: list[float]) -> tuple[tuple[bool, bool], float, bool]:
        """Whether a question is about taking something in, whether it is about using the body, how much closer it is to
        the first than to the second, and whether it is nearest to the examples of both."""
        takes_in, uses_body, _ = close = self._closeness(vector, QUESTIONS, 0)
        most = max(takes_in, uses_body)
        needed = most - PART_BELOW_OTHER if most > PART_MIN else math.inf
        return (takes_in >= needed, uses_body >= needed), takes_in - uses_body, close.nearest_to_both

    def _leaning(self, vector: list[float]) -> Closeness:
        """How much closer an entry is to a limit on what the person takes in, and on using the body, than to neither."""
        return self._closeness(vector, ENTRIES, _ENTRIES_FROM)

    def _closeness(self, vector: list[float], examples: Examples, first: int) -> Closeness:
        return closeness(lambda n: _dot(vector, self._known[first + n]), examples)

    def _embed(self, texts: list[str]) -> Embedded:
        self._pay(sum(len(t) for t in texts))
        return self.embedder.embed(texts)

    def _adopt(self, fingerprint: str) -> None:
        """Vectors of other model files do not compare."""
        if fingerprint != self._facts_by:
            self._facts, self._known, self._facts_by = {}, [], fingerprint
            self._facts_changes += 1
