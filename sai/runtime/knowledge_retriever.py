"""Runtime Knowledge Retriever (MVP-003, corrected FOUNDATION-CORR-001).

Bridges Workspace Knowledge (sai.knowledge) into ContextAssembler. Provider-
neutral — this module has never heard of Qwen/OpenAI/Anthropic and must not:
Knowledge -> KnowledgeRetriever -> ContextAssembler -> ModelRouter -> provider.

No embeddings, no vector DB, no extra model call — deterministic lexical
scoring only (token overlap + exact-phrase bonus + title match bonus), same
discipline as sai.runtime.personal_context's selector.

Scope-safe identity (FOUNDATION-CORR-001 §5/§6/§7): a bare object_id like
"segment.0001" is never treated as globally unique — K-003A restarts segment
numbering per ingestion run, so the same id legitimately recurs across
bundles and across scopes. Every candidate carries (scope_id, bundle_id,
object_id); explicit selection either supplies a scoped ref or is rejected
outright if a bare id is ambiguous within the current retrieval scope.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Optional

from sai.errors import AmbiguousReferenceError
from sai.knowledge.models import KnowledgeBase, Source
from sai.knowledge.source_alias import SourceAliasError, SourceAliasStore
from sai.knowledge.workspace_store import WorkspaceKnowledgeStore, default_workspace_root
from sai.runtime.lexical_bridge import expand_tokens, fold_script, has_knowledge_seeking_intent
from sai.runtime.lexical_bridge import scoring_tokens as _scoring_tokens
from sai.runtime.lexical_bridge import straddle_bigrams
from sai.runtime.personal_context import DEFAULT_WORKSPACE_ID


DEFAULT_MAX_OBJECTS = 8
DEFAULT_MAX_SOURCES = 5
DEFAULT_CHAR_BUDGET = 1500
_MIN_PHRASE_LEN = 4  # substrings shorter than this are too generic to bonus
_TRUNCATION_MARKER = "[truncated]"
_KNOWLEDGE_SEEKING_FALLBACK_COUNT = 2
#: LIVING-004R.1: a single matching term passes only when it IS the question
#: (at least half of its content words) — or when it names the item (title,
#: heading, a Concept's aliases); see _relevant(). One common word buried in
#: unrelated text ("help", "change") no longer does.
_SINGLE_TERM_COVERAGE = 0.5
#: LIVING-004R.2: zh function-word bigrams/characters — the CJK counterpart of
#: EN_STOPWORDS, for this retriever's scoring only (shared scoring_tokens is
#: unchanged). Without it "我們的預算" matched any text with 我們/們的.
_CJK_FUNCTION_TOKENS = frozenset(fold_script(w) for w in (
    "什麼 為什 麼樣 怎麼 怎樣 哪裡 哪個 哪些 這個 那個 這些 那些 這樣 那樣 這是 那是 "
    "我們 你們 他們 她們 們的 我的 你的 他的 她的 的是 是不 不是 是什 可以 應該 一下 一個 一些 "
    "已經 還是 或是 就是 但是 因為 所以 如果 然後 還有 以及 有沒 沒有 是否 是多 多少 嗎 呢 吧 啊 "
    "的 了 是 在 和 與 也 都 就 而 及 或 我 你 他 她 它".split()
))


def _retrieval_tokens(text: str) -> set[str]:
    return _scoring_tokens(text) - _CJK_FUNCTION_TOKENS - straddle_bigrams(text)


_WORLD_SCORE_MIN = 2.0
_WORLD_SINGLE_TOKEN_SCORE_MIN = 1.0
_SOURCE_GROWN_ORIGINS = frozenset({"SOURCE", "SOURCE_GROUNDED"})


@dataclass(frozen=True)
class WorldRelevance:
    admitted: bool
    score: float
    title_hit: bool
    coverage: float
    reason: str


def world_relevance_gate(
    question: str,
    *,
    title: str,
    body: str,
    names: str = "",
    alias_hit: bool = False,
) -> WorldRelevance:
    q_tokens = _retrieval_tokens(question)
    if not q_tokens:
        return WorldRelevance(False, 0.0, False, 0.0, "empty_question")
    title_hit = bool(q_tokens & _retrieval_tokens(f"{title} {names}")) or alias_hit
    matched = q_tokens & _retrieval_tokens(f"{title} {names} {body}")
    coverage = len(matched) / len(q_tokens)
    score = _score(body, title, question, q_tokens, names, len(q_tokens))[0]
    if alias_hit:
        score += 2.0
    high_coverage = len(matched) * 3 >= len(q_tokens) * 2
    threshold = _WORLD_SINGLE_TOKEN_SCORE_MIN if len(q_tokens) == 1 else _WORLD_SCORE_MIN
    admitted = score >= threshold and (title_hit or high_coverage)
    if admitted and title_hit:
        reason = "title"
    elif admitted:
        reason = "coverage"
    elif score < threshold:
        reason = "below_score"
    else:
        reason = "low_coverage"
    return WorldRelevance(admitted, score, title_hit, coverage, reason)


def in_world_library_scope(item: "RetrievedKnowledgeItem") -> bool:
    if item.type == "SOURCE":
        return True
    if item.source_id:
        return True
    return (item.provenance_origin or "") in _SOURCE_GROWN_ORIGINS




@dataclass
class RetrievedKnowledgeItem:
    """One bounded, safe retrieval result — excerpt is bounded model input,
    never the full document. Identity is scope-safe: (scope_id, bundle_id,
    object_id) together, never object_id alone."""

    scope_id: str
    bundle_id: Optional[str]
    object_id: str
    source_id: Optional[str]
    type: str
    title: str
    excerpt: str
    score: float
    #: OQ-034.3: retrieved only because its Source's alias matched — no lexical
    #: signal of its own. It may inform the answer; it is not growth material.
    alias_only: bool = False
    #: RUNTIME-ANSWER-THEN-RELATE-001 §5: a strong hit names the item (title,
    #: heading, Concept alias, human Source alias) or matches 2+ content words.
    #: A pass on single-term coverage alone is relevant but not strong.
    #: Never changes relevance, ranking or the citation catalog.
    strong: bool = False
    names: str = ""
    provenance_origin: str = ""
    #: Hybrid retrieval found it by meaning; it shares no word with the question.
    #: Like alias_only it may inform the answer and is not growth material.
    semantic_only: bool = False

    def to_ref(self) -> dict[str, Any]:
        return {
            "scope_id": self.scope_id,
            "bundle_id": self.bundle_id,
            "object_id": self.object_id,
            "source_id": self.source_id,
        }


@dataclass
class _Candidate:
    scope_id: str
    bundle_id: Optional[str]
    object_id: str
    source_id: Optional[str]
    type: str
    title: str
    text: str
    #: Other names that identify the item (a Concept's governed `aliases`).
    names: str = ""
    #: LIVING-004R.2: every content token of a human alias of this Source is in
    #: the request (any order). Marks the Source as a candidate, not each segment as support.
    alias_hit: bool = False


@dataclass
class Ranked:
    """One candidate with its retrieval score, before the prompt budget."""

    candidate: _Candidate
    score: float
    explicit: bool = False
    alias_only: bool = False
    strong: bool = False
    semantic_only: bool = False


def _candidates_from_object(obj: KnowledgeBase, *, scope_id: str, bundle_id: str) -> Optional[_Candidate]:
    """Build a scorable candidate from any KnowledgeBase object's text-bearing
    fields. Sources are handled separately (their text lives in segments)."""
    t = obj.type.value
    names = ""
    if t == "CONCEPT":
        # LIVING-004R.1: the Concept model's own `aliases` (e.g. its Chinese
        # name) — an existing, governed field; nothing is inferred or invented.
        names = " ".join(a for a in (getattr(obj, "aliases", None) or []) if isinstance(a, str))
        text = f"{getattr(obj, 'canonical_name', '')} {names} {getattr(obj, 'description', '') or ''}"
        title = getattr(obj, "canonical_name", obj.id)
        source_id = (getattr(obj, "source_refs", None) or [None])[0]
    elif t == "CLAIM":
        text = getattr(obj, "statement", "")
        title = text[:80]
        source_id = None
    elif t == "EVIDENCE":
        text = getattr(obj, "summary", "")
        title = text[:80]
        source_id = getattr(obj, "source_ref", None)
    elif t == "CASE":
        title = getattr(obj, "title", obj.id)
        text = f"{title} {getattr(obj, 'summary', '')}"
        source_id = (getattr(obj, "source_refs", None) or [None])[0]
    elif t == "PRINCIPLE":
        title = getattr(obj, "name", obj.id)
        text = f"{title} {getattr(obj, 'statement', '')}"
        source_id = None
    else:
        return None
    if not text.strip():
        return None
    return _Candidate(
        scope_id=scope_id, bundle_id=bundle_id, object_id=obj.id, source_id=source_id,
        type=t, title=title, text=text, names=names,
    )


def _score(
    candidate_text: str,
    candidate_title: str,
    request_text: str,
    request_tokens: set[str],
    names: str = "",
    content_count: int = 0,
) -> tuple[float, bool, bool]:
    """(score, relevant, strong). Scoring tokens drop English stopwords (LIVING-004R's
    shared list) — the stored text, quotes and ids are never touched."""
    cand_tokens = _retrieval_tokens(f"{candidate_title} {candidate_text}")
    matched = request_tokens & cand_tokens
    score = float(len(matched))

    req_norm = fold_script(request_text).strip().lower()
    cand_norm = fold_script(candidate_text).lower()
    phrase = bool(req_norm and len(req_norm) >= _MIN_PHRASE_LEN and req_norm in cand_norm)
    if phrase:
        score += 5.0  # exact phrase bonus — the whole request appears verbatim

    title_hit = bool(request_tokens & _retrieval_tokens(f"{candidate_title} {names}"))
    if title_hit:
        score += 2.0  # title/concept match bonus

    relevant = _relevant(len(matched), title_hit or phrase, content_count)
    return score, relevant, relevant and (title_hit or len(matched) >= 2)


def _relevant(matched: int, names_it: bool, content_count: int) -> bool:
    """LIVING-004R.1 threshold — not Candidate Recall's MIN_SCORE 2, which would
    drop a one-word technical question ("Kubernetes"). Two matching terms, or a
    term that names the item, or a term that is most of the question."""
    if matched >= 2 or (matched and names_it):
        return True
    return matched == 1 and content_count > 0 and 1 / content_count >= _SINGLE_TERM_COVERAGE


def _truncate_to_budget(title: str, text: str, remaining_budget: int) -> str:
    """Budget measures title + excerpt only — the `[TYPE | title]` wrapper and
    block separators _format_knowledge() adds are small fixed per-item
    overhead, not counted here (documented policy, FOUNDATION-CORR-001 §8).

    Guarantees len(title) + len(result) <= remaining_budget in every case,
    including when remaining_budget is smaller than the marker itself.
    """
    available = max(0, remaining_budget - len(title))
    if available <= 0:
        return ""
    if len(text) <= available:
        return text
    if available <= len(_TRUNCATION_MARKER):
        return _TRUNCATION_MARKER[:available]
    cut = available - len(_TRUNCATION_MARKER)
    head = text[:cut].rsplit(" ", 1)[0] if cut > 0 else ""
    return head + _TRUNCATION_MARKER


class KnowledgeRetriever:
    """Deterministic, explainable, bounded retrieval over one Workspace scope."""

    def __init__(
        self,
        store: Optional[WorkspaceKnowledgeStore] = None,
        aliases: Optional[SourceAliasStore] = None,
    ) -> None:
        self.store = store or WorkspaceKnowledgeStore()
        if aliases is None:
            # F1: aliases come from the same SAI_ROOT as the Knowledge they name. An
            # in-memory or custom-root knowledge store gets an empty, in-memory alias store.
            same_root = bool(self.store.stats().get("persistent")) and (
                self.store.root.resolve() == default_workspace_root().resolve())
            aliases = SourceAliasStore(persist=same_root)
        self.aliases = aliases

    def _alias_hit(self, workspace_id: str, source_id: str, request_tokens: set[str]) -> bool:
        """LIVING-004R.2: the request contains every content token of one active
        human alias, in any order (an unordered token-subset match, not a phrase
        match). One shared bigram of a longer alias is not a match, and an alias
        of only function words never matches. Scoring only."""
        try:
            rows = self.aliases.list_for_source(workspace_id=workspace_id, source_id=source_id)
        except SourceAliasError:
            return False  # an id the alias store refuses cannot carry an alias
        for row in rows:
            tokens = _retrieval_tokens(row.alias)
            if tokens and tokens <= request_tokens:
                return True
        return False

    def candidates(self, workspace_id: str = DEFAULT_WORKSPACE_ID,
                   base_tokens: frozenset[str] | set[str] = frozenset()) -> list[_Candidate]:
        """Everything retrievable in one Workspace: each Source segment and each
        text-bearing Knowledge object. `base_tokens` marks human-alias hits."""
        candidates: list[_Candidate] = []
        for bundle in self.store.list_bundles(scope_id=workspace_id):
            for source in bundle.sources:
                alias_hit = bool(base_tokens) and self._alias_hit(workspace_id, source.id, set(base_tokens))
                # AUDIT-CORR-001 F08: the candidate below is stamped with
                # this bundle's id, so the segments must come from THIS
                # bundle. Fetching by (scope, source) alone attached another
                # bundle's text and labelled it with this bundle's provenance.
                for seg in self.store.get_segments(
                    source.id, scope_id=workspace_id, bundle_id=bundle.id
                ):
                    candidates.append(
                        _Candidate(
                            scope_id=workspace_id,
                            bundle_id=bundle.id,
                            object_id=seg.id,
                            source_id=source.id,
                            type="SOURCE",
                            title=seg.heading or source.title,
                            text=seg.text,
                            alias_hit=alias_hit,
                        )
                    )
            for obj in bundle.all_objects():
                if isinstance(obj, Source):
                    continue  # Sources are represented via their segments above
                cand = _candidates_from_object(obj, scope_id=workspace_id, bundle_id=bundle.id)
                if cand is not None:
                    candidates.append(cand)
        return candidates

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
    ) -> list[RetrievedKnowledgeItem]:
        ranked = self.rank(request_text=request_text, workspace_id=workspace_id,
                           explicit_ids=explicit_ids, explicit_refs=explicit_refs)
        return self.select(ranked, max_objects=max_objects, max_sources=max_sources, char_budget=char_budget)

    def rank(
        self,
        *,
        request_text: str,
        workspace_id: str = DEFAULT_WORKSPACE_ID,
        explicit_ids: Optional[list[str]] = None,
        explicit_refs: Optional[list[dict[str, Any]]] = None,
    ) -> list[Ranked]:
        """Every explicit or lexically relevant candidate, best first, before any budget."""
        base_tokens = _retrieval_tokens(request_text or "")
        request_tokens = expand_tokens(base_tokens, request_text or "")
        candidates = self.candidates(workspace_id, base_tokens)

        # --- resolve explicit selections: scope-safe, ambiguity is rejected,
        # never silently widened to "all matches" (FOUNDATION-CORR-001 §7). ---
        explicit_keys: set[tuple[Optional[str], str]] = set()  # (bundle_id, object_id)

        for ref in explicit_refs or []:
            oid = ref.get("object_id")
            bid = ref.get("bundle_id")
            sid = ref.get("scope_id")
            if sid is not None and sid != workspace_id:
                continue  # targets a different scope — not resolvable here, not an error
            if bid is not None:
                matches = [c for c in candidates if c.object_id == oid and c.bundle_id == bid]
            else:
                matches = [c for c in candidates if c.object_id == oid]
                if len(matches) > 1:
                    raise AmbiguousReferenceError(
                        f"ambiguous knowledge ref object_id={oid!r} (no bundle_id given) matched "
                        f"{len(matches)} candidates in scope {workspace_id!r} — supply bundle_id"
                    )
            explicit_keys.update((m.bundle_id, m.object_id) for m in matches)

        for oid in explicit_ids or []:
            matches = [c for c in candidates if c.object_id == oid]
            if len(matches) > 1:
                raise AmbiguousReferenceError(
                    f"ambiguous bare knowledge id {oid!r} matched {len(matches)} candidates in "
                    f"scope {workspace_id!r} — use a scoped ref {{bundle_id, object_id}} instead"
                )
            explicit_keys.update((m.bundle_id, m.object_id) for m in matches)

        ranked: list[Ranked] = []
        for c in candidates:
            is_explicit = (c.bundle_id, c.object_id) in explicit_keys
            s, relevant, is_strong = _score(c.text, c.title, request_text, request_tokens, c.names, len(base_tokens))
            alias_only = False
            if c.alias_hit:
                alias_only = not (relevant or is_explicit)
                s, relevant, is_strong = s + 2.0, True, True  # same weight as the title/names bonus
            if is_explicit or relevant:
                ranked.append(Ranked(c, s, explicit=is_explicit, alias_only=alias_only, strong=is_strong))

        # Explicit selections first (guaranteed priority — but not unlimited
        # size, see the budget loop in select), then by score desc.
        ranked.sort(key=lambda r: (r.explicit, r.score), reverse=True)

        if not ranked and has_knowledge_seeking_intent(request_text) and candidates:
            # Smallest deterministic cross-language bridge (§14): the request
            # explicitly asks about workspace knowledge in general (any
            # language) but shares no lexical signal with the stored text.
            # Surface a small, bounded, recency-ordered slice rather than
            # nothing — still fully generic, still subject to the same budget.
            bundles = self.store.list_bundles(scope_id=workspace_id)
            newest_bundle = max(bundles, key=lambda b: b.created_at or "", default=None)
            if newest_bundle is not None:
                fallback = [c for c in candidates if c.bundle_id == newest_bundle.id][
                    :_KNOWLEDGE_SEEKING_FALLBACK_COUNT
                ]
                ranked = [Ranked(c, 0.0) for c in fallback]
        return ranked

    @staticmethod
    def select(
        ranked: list[Ranked],
        *,
        max_objects: int = DEFAULT_MAX_OBJECTS,
        max_sources: int = DEFAULT_MAX_SOURCES,
        char_budget: int = DEFAULT_CHAR_BUDGET,
    ) -> list[RetrievedKnowledgeItem]:
        """The first ranked candidates that fit the object, source and character limits."""
        selected: list[RetrievedKnowledgeItem] = []
        used_chars = 0
        used_sources: set[str] = set()
        for r in ranked:
            c = r.candidate
            if len(selected) >= max_objects:
                break
            if c.source_id and c.source_id not in used_sources and len(used_sources) >= max_sources:
                continue
            remaining = char_budget - used_chars
            if remaining <= 0:
                break  # hard stop — explicit or not, budget is a real ceiling
            # Clamp the title itself too — a pathological oversized title must
            # not be the one exception to the hard budget invariant.
            title = c.title if len(c.title) <= remaining else c.title[:remaining]
            excerpt = _truncate_to_budget(title, c.text, remaining)
            item_len = len(title) + len(excerpt)
            selected.append(
                RetrievedKnowledgeItem(
                    scope_id=c.scope_id,
                    bundle_id=c.bundle_id,
                    object_id=c.object_id,
                    source_id=c.source_id,
                    type=c.type,
                    title=title,
                    excerpt=excerpt,
                    score=r.score,
                    alias_only=r.alias_only,
                    strong=r.strong,
                    names=c.names,
                    semantic_only=r.semantic_only,
                )
            )
            used_chars += item_len
            if c.source_id:
                used_sources.add(c.source_id)

        return selected
