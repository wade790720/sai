"""Runtime Knowledge Retriever (MVP-003, corrected FOUNDATION-CORR-001).

Bridges Workspace Knowledge into ContextAssembler with deterministic lexical
scoring and no knowledge of any model provider.

Scope-safe identity (FOUNDATION-CORR-001 §5/§6/§7): K-003A restarts segment
numbering per ingestion run, so an object_id such as "segment.0001" recurs
across bundles and scopes. Every candidate carries (scope_id, bundle_id,
object_id).
"""

from __future__ import annotations

import re
import threading
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from itertools import combinations, groupby
from typing import Any, Callable

from sai.connectors.web.script_data import page_heading
from sai.knowledge.independence import document_root
from sai.knowledge.ingestion.models import IngestionSourceType
from sai.knowledge.models import KnowledgeBase, Source
from sai.knowledge.source_alias import SourceAliasError, SourceAliasStore
from sai.knowledge.workspace_store import WorkspaceKnowledgeStore, default_workspace_root
from sai.runtime.lexical_bridge import expand_tokens, fold_script, has_knowledge_seeking_intent, straddle_bigrams
from sai.runtime.lexical_bridge import scoring_tokens as _scoring_tokens
from sai.runtime.personal_context import DEFAULT_WORKSPACE_ID

DEFAULT_MAX_OBJECTS = 8
DEFAULT_MAX_SOURCES = 5
DEFAULT_CHAR_BUDGET = 1500
WINDOW_SHARE = 50
MAX_CHAR_BUDGET = 8000
_MIN_PHRASE_LEN = 4
_TRUNCATION_MARKER = "[truncated]"
_KNOWLEDGE_SEEKING_FALLBACK_COUNT = 2
#: LIVING-004R.1: one matching term passes only when it is at least half of the
#: question's content words or names the item, so one common word ("help") in
#: unrelated text does not.
_SINGLE_TERM_COVERAGE = 0.5
#: A web page or a list is stored as many segments of a few characters. Below this
#: length, neighbours under one heading share a place in the prompt.
_PASSAGE_MIN_CHARS = 200
#: At the same score, a passage shorter than this that shares no word with the question ranks last.
_THIN_CHARS = 10
#: Text that stands word for word on this many web pages, under as many headings, is page layout ("得分 0 / 10").
_LAYOUT_REPEATS = 5
#: Puts a section that is only page layout below every other match (the lowest scores 1) and keeps the order among such sections.
_LAYOUT_WEIGHT = 0.01
#: A counter at zero ("0 / 10"). Any other digit in repeated text states a fact: opening hours, a price. Chinese
#: numerals are not looked for, because ordinary words and labels hold them too ("下一題").
_ZERO_COUNTER = re.compile(r"(?<!\d)0\s*/\s*\d+")
#: LIVING-004R.2: Chinese function words and bigrams, dropped for this
#: retriever's scoring only. Without them "我們的預算" matched any text with 我們 or 們的.
_CJK_FUNCTION_TOKENS = frozenset(fold_script(w) for w in (
    "什麼 為什 麼樣 怎麼 怎樣 哪裡 哪個 哪些 這個 那個 這些 那些 這樣 那樣 這是 那是 "
    "我們 你們 他們 她們 們的 我的 你的 他的 她的 的是 是不 不是 是什 可以 應該 一下 一個 一些 "
    "已經 還是 或是 就是 但是 因為 所以 如果 然後 還有 以及 有沒 沒有 是否 是多 多少 嗎 呢 吧 啊 "
    "的 了 是 在 和 與 也 都 就 而 及 或 我 你 他 她 它".split()
))


def _retrieval_tokens(text: str) -> set[str]:
    return _scoring_tokens(text) - _CJK_FUNCTION_TOKENS - straddle_bigrams(text)


def question_tokens(request_text: str) -> set[str]:
    return expand_tokens(_retrieval_tokens(request_text or ""), request_text or "")


@dataclass
class RetrievedKnowledgeItem:
    """One bounded retrieval result. The excerpt is bounded model input, never
    the full document. Identity is (scope_id, bundle_id, object_id) together,
    never object_id alone."""

    scope_id: str
    bundle_id: str | None
    object_id: str
    source_id: str | None
    type: str
    title: str
    excerpt: str
    score: float
    #: OQ-034.3: retrieved only because its Source's alias matched. It may
    #: inform the answer; it is not growth material.
    alias_only: bool = False
    #: Shares no word with the question: found by meaning only, or added
    #: because the question was asked on its source's page. Like alias_only,
    #: it is not growth material.
    semantic_only: bool = False
    #: Each segment of a joined excerpt as {id, start in the excerpt}. Empty when nothing was joined.
    segments: tuple[dict[str, Any], ...] = ()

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
    bundle_id: str | None
    object_id: str
    source_id: str | None
    type: str
    title: str
    text: str
    names: str = ""
    #: Place of a segment in its Source. None without a heading of its own.
    position: int | None = None
    segments: tuple[dict[str, Any], ...] = ()
    #: The text of its whole section when that section is page layout (_mark_layout), else empty.
    layout: str = ""


@dataclass(frozen=True)
class _Indexed:
    """One candidate with what scoring reads from it."""

    candidate: _Candidate
    #: Scoring tokens of the heading and the text.
    tokens: frozenset[str]
    #: Scoring tokens of the heading and the other names of the item.
    name_tokens: frozenset[str]
    #: The text folded and lowercased, for the whole-question match.
    folded: str
    #: The Sources this text came from. It leaves retrieval when all of them are withdrawn.
    refs: frozenset[str]


@dataclass
class Ranked:
    """One candidate with its retrieval score, before the prompt budget."""

    candidate: _Candidate
    score: float
    alias_only: bool = False
    semantic_only: bool = False


def _candidates_from_object(obj: KnowledgeBase, *, scope_id: str, bundle_id: str) -> _Candidate | None:
    t = obj.type.value
    names = ""
    if t == "CONCEPT":
        names = " ".join(a for a in (getattr(obj, "aliases", None) or []) if isinstance(a, str))
        text = f"{getattr(obj, 'canonical_name', '')} {names} {getattr(obj, 'description', '') or ''}"
        title = getattr(obj, "canonical_name", obj.id)
        source_id = (getattr(obj, "source_refs", None) or [None])[0]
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


def _score(entry: _Indexed, phrase: str, request_tokens: set[str], content_count: int) -> tuple[float, bool]:
    """Return (score, relevant). `phrase` is the folded, lowercased question."""
    matched = len(request_tokens & entry.tokens)
    score = float(matched)
    whole = len(phrase) >= _MIN_PHRASE_LEN and phrase in entry.folded
    if whole:
        score += 5.0
    title_hit = not request_tokens.isdisjoint(entry.name_tokens)
    if title_hit:
        score += 2.0
    return score, _relevant(matched, title_hit or whole, content_count)


def _relevant(matched: int, names_it: bool, content_count: int) -> bool:
    """LIVING-004R.1: two matching terms, a term that names the item, or a term
    that is most of the question. Candidate Recall's MIN_SCORE 2 would drop a
    one-word technical question ("Kubernetes")."""
    if matched >= 2 or (matched and names_it):
        return True
    return matched == 1 and content_count > 0 and 1 / content_count >= _SINGLE_TERM_COVERAGE


def _mark_layout(pages: list[tuple[str | None, list[_Candidate]]]) -> None:
    """Mark the sections of these web pages, each with its document root, whose every segment is page layout.
    One segment of their own keeps a list or a note out. So does a section of one segment, because a short
    fact (a password) can repeat too."""
    repeats = Counter(c.text for _, page in pages for c in page)
    places = defaultdict(set)
    for document, c in ((document, c) for document, page in pages for c in page):
        if repeats[c.text] >= _LAYOUT_REPEATS and not re.search(r"\d", _ZERO_COUNTER.sub("", c.text)):
            places[c.text].add((document, c.title))
    layout = {text for text, found in places.items() if min(map(len, map(set, zip(*found)))) >= _LAYOUT_REPEATS}
    for _, page in pages:
        for _, group in groupby(page, key=lambda c: c.title):
            section = list(group)
            if len(section) > 1 and all(c.text in layout for c in section):
                text = "\n".join(c.text for c in section)
                for c in section:
                    c.layout = text


def unasked_layout(c: _Candidate, request_tokens: set[str]) -> bool:
    """True for page layout that shares no word with the question: only its heading matched. The whole section
    is compared, so a question that names one line keeps the list whole. A bare number is not a word, so
    "10 分鐘" does not ask for "得分 0 / 10"."""
    return bool(c.layout) and not {t for t in request_tokens if not t.isdigit()} & _retrieval_tokens(c.layout)


def _thin(c: _Candidate, request_tokens: set[str]) -> bool:
    """True for a heading match with almost no text under it. The few characters
    can still be the answer (a password), so this only breaks a tie."""
    return c.text == c.title or (len(c.text) < _THIN_CHARS and not request_tokens & _retrieval_tokens(c.text))


def _group_short(run: list[Ranked]) -> list[list[Ranked]]:
    """Split neighbouring segments into groups of at least _PASSAGE_MIN_CHARS.
    A short rest joins the group before it unless it matches better, because the
    end of a long group can be cut at the character limit."""
    groups: list[list[Ranked]] = []
    size = _PASSAGE_MIN_CHARS
    for r in run:
        if size >= _PASSAGE_MIN_CHARS:
            groups.append([])
            size = 0
        groups[-1].append(r)
        size += len(r.candidate.text)
    if len(groups) > 1 and size < _PASSAGE_MIN_CHARS and (
            max(r.score for r in groups[-1]) <= max(r.score for r in groups[-2])):
        rest = groups.pop()
        groups[-1] += rest
    return groups


def to_passages(ranked: list[Ranked], request_text: str) -> list[Ranked]:
    """Matches as prompt passages, best first. Neighbouring segments
    under one heading are joined while they are short, and rank as their best
    one. Records of a page's script data stay apart by a blank line. Alias-only
    matches, text without a heading and Knowledge objects stay as they are."""
    request_tokens = question_tokens(request_text)
    order = {id(r): i for i, r in enumerate(ranked)}
    keyed, segments = [], []
    for r in ranked:
        if r.alias_only or r.candidate.position is None:
            keyed.append(((-r.score, False, order[id(r)]), r))
        else:
            segments.append(r)
    segments.sort(key=lambda r: (r.candidate.bundle_id or "", r.candidate.source_id or "", r.candidate.position))

    runs: list[list[Ranked]] = []
    expected = None
    for r in segments:
        c = r.candidate
        section = (c.bundle_id, c.source_id, c.title)
        if (*section, c.position) != expected:
            runs.append([])
        runs[-1].append(r)
        expected = (*section, c.position + 1)

    for group in (g for run in runs for g in _group_short(run)):
        best = min(group, key=lambda r: order[id(r)])
        c = best.candidate
        if len(group) > 1:
            text, parts = "", []
            apart = "\n" if page_heading(c.title) == c.title else "\n\n"
            for r in group:
                text += apart if text else ""
                parts.append({"id": r.candidate.object_id, "start": len(text)})
                text += r.candidate.text
            c = replace(group[0].candidate, text=text, segments=tuple(parts))
        keyed.append(
            (
                (-best.score, _thin(c, request_tokens), order[id(best)]),
                replace(best, candidate=c, semantic_only=any(r.semantic_only for r in group)),
            )
        )
    return [r for _, r in sorted(keyed, key=lambda pair: pair[0])]


def char_budget_for(context_window: int | None) -> int:
    """Chat retrieval characters for a model that takes `context_window` tokens.
    An unknown or small window keeps DEFAULT_CHAR_BUDGET."""
    if not context_window:
        return DEFAULT_CHAR_BUDGET
    return max(DEFAULT_CHAR_BUDGET, min(MAX_CHAR_BUDGET, int(context_window) // WINDOW_SHARE))


def _truncate_to_budget(title: str, text: str, remaining_budget: int) -> str:
    """The budget counts title and excerpt only; the `[TYPE | title]` wrapper and
    separators format_knowledge_for_prompt() adds are not counted (FOUNDATION-CORR-001 §8).
    len(title) + len(result) <= remaining_budget holds even below the marker length.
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


def lead(
    passages: list[Ranked],
    subject: frozenset[str],
    *,
    char_budget: int = DEFAULT_CHAR_BUDGET,
    max_objects: int = DEFAULT_MAX_OBJECTS,
    max_sources: int = DEFAULT_MAX_SOURCES,
) -> list[Ranked]:
    """`passages` with the scored passages of the page's `subject` sources first, each group in its
    own order. While another source scored too, the others keep what they need of at least half of
    `char_budget`, one object and one source, so an off-page answer still fits, and the subject's
    lead takes the rest; a passage that would overflow that share is cut to it, and the subject's
    passages after it follow the others."""
    mine = [p for p in passages if p.candidate.source_id in subject and p.score > 0]
    if not mine:
        return passages
    rest = [p for p in passages if not (p.candidate.source_id in subject and p.score > 0)]
    if not any(p.score > 0 for p in rest):
        return mine + rest
    need = sum(len(p.candidate.title) + len(p.candidate.text) for p in mine)
    others = KnowledgeRetriever.select(
        rest,
        max_objects=max_objects - 1,
        max_sources=max_sources - 1,
        char_budget=char_budget - min(char_budget // 2, need),
        # Unjoined: the final select() places each passage with its own title before joining.
        join=False,
    )
    share = char_budget - sum(len(i.title) + len(i.excerpt) for i in others)
    first: list[Ranked] = []
    later: list[Ranked] = []
    seen: set[str | None] = set()
    for p in mine:
        c = p.candidate
        room = share - sum(len(f.candidate.title) + len(f.candidate.text) for f in first)
        if (
            later
            or len(first) >= max_objects - 1
            or (c.source_id not in seen and len(seen) >= max_sources - 1)
            or room <= len(c.title) + len(_TRUNCATION_MARKER)
        ):
            later.append(p)
            continue
        if len(c.title) + len(c.text) > room:
            cut = _truncate_to_budget(c.title, c.text, room)
            kept = len(cut) - len(_TRUNCATION_MARKER)
            c = replace(c, text=cut, segments=tuple(s for s in c.segments if s["start"] < kept))
            p = replace(p, candidate=c)
        first.append(p)
        seen.add(c.source_id)
    return first + rest + later


def _as_ranked(item: RetrievedKnowledgeItem) -> Ranked:
    """A selected item back as a candidate, so select() can place it again under a smaller budget."""
    c = _Candidate(
        scope_id=item.scope_id,
        bundle_id=item.bundle_id,
        object_id=item.object_id,
        source_id=item.source_id,
        type=item.type,
        title=item.title,
        text=item.excerpt,
        segments=item.segments,
    )
    return Ranked(c, item.score, alias_only=item.alias_only, semantic_only=item.semantic_only)


@dataclass(frozen=True)
class _Span:
    """Where a chosen passage sits: its section (bundle, source, heading) and segment positions [start, end).
    `whole` is False when its text was cut, so nothing may follow it."""

    section: tuple[str | None, str | None, str]
    start: int
    end: int
    whole: bool

    def joins(self, other: _Span) -> bool:
        return self.section == other.section and (
            (self.end == other.start and self.whole) or (other.end == self.start and other.whole)
        )


def _joined(
    kept: RetrievedKnowledgeItem, kept_span: _Span, new: RetrievedKnowledgeItem, new_span: _Span
) -> tuple[RetrievedKnowledgeItem, _Span]:
    """`kept` and its neighbour `new` as one item in source order, in `kept`'s place."""
    first, second = (kept, new) if kept_span.start < new_span.start else (new, kept)
    apart = "\n" if page_heading(kept.title) == kept.title else "\n\n"
    shift = len(first.excerpt) + len(apart)
    item = replace(
        kept,
        object_id=first.object_id,
        excerpt=first.excerpt + apart + second.excerpt,
        score=max(kept.score, new.score),
        segments=_parts(first) + tuple({**s, "start": s["start"] + shift} for s in _parts(second)),
    )
    later = new_span if new_span.start > kept_span.start else kept_span
    start, end = min(kept_span.start, new_span.start), max(kept_span.end, new_span.end)
    return item, _Span(kept_span.section, start, end, later.whole)


def _parts(item: RetrievedKnowledgeItem) -> tuple[dict[str, Any], ...]:
    return item.segments or ({"id": item.object_id, "start": 0},)


def _coalesce(items: list[RetrievedKnowledgeItem], spans: list[_Span | None]) -> None:
    """Join chosen neighbours in place until no two touch, each joined item in the earlier place. A matched
    passage and a discovery-only one stay apart, so the matched one keeps its support."""
    for i, j in combinations(range(len(items)), 2):
        a, b = spans[i], spans[j]
        if a and b and a.joins(b) and items[i].semantic_only == items[j].semantic_only:
            items[i], spans[i] = _joined(items[i], a, items[j], b)
            del items[j], spans[j]
            return _coalesce(items, spans)


class KnowledgeRetriever:
    """Deterministic, bounded lexical retrieval over one Workspace scope."""

    def __init__(
        self,
        store: WorkspaceKnowledgeStore | None = None,
        aliases: SourceAliasStore | None = None,
    ) -> None:
        self.store = store or WorkspaceKnowledgeStore()
        if aliases is None:
            # F1: aliases come from the same SAI_ROOT as the Knowledge they name. An
            # in-memory or custom-root knowledge store gets an in-memory alias store.
            same_root = bool(self.store.stats().get("persistent")) and (
                self.store.root.resolve() == default_workspace_root().resolve())
            aliases = SourceAliasStore(persist=same_root)
        self.aliases = aliases
        self.withdrawn: Callable[[str], set[str]] | None = None
        self._index: dict[str, tuple[int, list[_Indexed]]] = {}
        self._index_lock = threading.Lock()

    def _alias_hit(self, workspace_id: str, source_id: str, request_tokens: set[str]) -> bool:
        """LIVING-004R.2: True when the request holds every content token of one
        active human alias, in any order. One shared bigram of a longer alias
        does not match, and an alias of only function words never matches."""
        try:
            rows = self.aliases.list_for_source(workspace_id=workspace_id, source_id=source_id)
        except SourceAliasError:
            return False
        for row in rows:
            tokens = _retrieval_tokens(row.alias)
            if tokens and tokens <= request_tokens:
                return True
        return False

    def _indexed(self, workspace_id: str) -> list[_Indexed]:
        """Every candidate of one Workspace with its scoring tokens. Built once per store
        generation: tokenizing the Library takes seconds, and its text changes only on a load or a merge."""
        with self._index_lock:
            # Read before the bundles: a load during the build leaves an older number here, so the next call rebuilds.
            generation = self.store.generation
            held = self._index.get(workspace_id)
            if held is None or held[0] != generation:
                held = (generation, self._build_index(workspace_id))
                self._index[workspace_id] = held
            return held[1]

    def _build_index(self, workspace_id: str) -> list[_Indexed]:
        shared: dict[str, str] = {}

        def tokens(text: str) -> frozenset[str]:
            # One string object per distinct token: passages repeat the same bigrams.
            return frozenset(shared.setdefault(t, t) for t in _retrieval_tokens(text))

        def indexed(c: _Candidate, refs: frozenset[str]) -> _Indexed:
            heading = page_heading(c.title)
            return _Indexed(
                c, tokens(f"{heading} {c.text}"), tokens(f"{heading} {c.names}"), fold_script(c.text).lower(), refs
            )

        entries: list[_Indexed] = []
        # Withdrawn pages count too: a withdrawal does not rebuild the index, and their layout text is still layout.
        pages: list[tuple[str | None, list[_Candidate]]] = []
        for bundle in self.store.list_bundles(scope_id=workspace_id, include_leaving=True):
            for source in bundle.sources:
                first = len(entries)
                # AUDIT-CORR-001 F08: fetch by bundle too. Fetching by (scope,
                # source) alone labelled another bundle's text with this bundle's id.
                for position, seg in enumerate(self.store.get_segments(
                    source.id, scope_id=workspace_id, bundle_id=bundle.id
                )):
                    entries.append(
                        indexed(
                            _Candidate(
                                scope_id=workspace_id,
                                bundle_id=bundle.id,
                                object_id=seg.id,
                                source_id=source.id,
                                type="SOURCE",
                                title=seg.heading or source.title,
                                text=seg.text,
                                position=position if seg.heading else None,
                            ),
                            frozenset((source.id,)),
                        )
                    )
                if source.metadata.get("source_type") == IngestionSourceType.HTML.value:
                    sections = [e.candidate for e in entries[first:] if e.candidate.position is not None]
                    pages.append((document_root(source.metadata, source.id), sections))
            for obj in bundle.all_objects():
                if isinstance(obj, Source):
                    continue
                cand = _candidates_from_object(obj, scope_id=workspace_id, bundle_id=bundle.id)
                if cand is not None:
                    entries.append(indexed(cand, frozenset(getattr(obj, "source_refs", None) or ())))
        _mark_layout(pages)
        return entries

    def _live(self, workspace_id: str) -> list[_Indexed]:
        """The indexed candidates minus withdrawn text. A withdrawal changes without a store load, so it is read per call."""
        entries = self._indexed(workspace_id)
        gone = self.withdrawn(workspace_id) if self.withdrawn is not None else set()
        if not gone:
            return entries
        return [e for e in entries if not (e.refs and e.refs <= gone)]

    def candidates(self, workspace_id: str = DEFAULT_WORKSPACE_ID) -> list[_Candidate]:
        """Everything retrievable in one Workspace: each Source segment and each
        text-bearing Knowledge object. The candidates are shared between calls: copy one to change it."""
        return [e.candidate for e in self._live(workspace_id)]

    def retrieve(
        self,
        *,
        request_text: str,
        workspace_id: str = DEFAULT_WORKSPACE_ID,
        lead_sources: frozenset[str] = frozenset(),
        max_objects: int = DEFAULT_MAX_OBJECTS,
        max_sources: int = DEFAULT_MAX_SOURCES,
        char_budget: int = DEFAULT_CHAR_BUDGET,
    ) -> list[RetrievedKnowledgeItem]:
        ranked = self.rank(request_text=request_text, workspace_id=workspace_id)
        passages = lead(
            to_passages(ranked, request_text),
            lead_sources,
            char_budget=char_budget,
            max_objects=max_objects,
            max_sources=max_sources,
        )
        return self.select(passages, max_objects=max_objects, max_sources=max_sources, char_budget=char_budget)

    def with_subject(
        self,
        items: list[RetrievedKnowledgeItem],
        workspace_id: str,
        source_id: str,
        *,
        char_budget: int,
        max_objects: int = DEFAULT_MAX_OBJECTS,
        max_sources: int = DEFAULT_MAX_SOURCES,
    ) -> list[RetrievedKnowledgeItem]:
        """`items` led by the page's `source_id`, scored or not: its scored passages, then its passages
        with text beyond the heading from the start, unscored ones as `semantic_only` (ADR-071 C3: they
        did not match the question, so they are discovery, not support). While another source scored,
        the others are placed first within what is left after the page's share (at most half of
        `char_budget`, one object and one source), and the page then takes everything they left."""
        mine = [i for i in items if i.source_id == source_id and i.score > 0]
        others = [_as_ranked(i) for i in items if i.source_id != source_id]
        shown = {(i.bundle_id, s["id"]) for i in mine for s in i.segments} | {(i.bundle_id, i.object_id) for i in mine}
        pool = [_as_ranked(i) for i in mine] + [
            Ranked(c, 0.0, semantic_only=True)
            for c in self.candidates(workspace_id)
            if c.source_id == source_id
            and (c.bundle_id, c.object_id) not in shown
            and c.text.strip() not in ("", c.title.strip())
        ]

        def page(objects: int, chars: int) -> list[RetrievedKnowledgeItem]:
            return self.select(pool, max_objects=objects, max_sources=1, char_budget=chars)

        def used(selected: list[RetrievedKnowledgeItem]) -> int:
            return sum(len(i.title) + len(i.excerpt) for i in selected)

        if any(r.score > 0 for r in others):
            share = min(char_budget // 2, sum(len(r.candidate.title) + len(r.candidate.text) for r in pool))
            rest = self.select(
                others, max_objects=max_objects - 1, max_sources=max_sources - 1, char_budget=char_budget - share
            )
            subject = page(max_objects - len(rest), char_budget - used(rest))
        else:
            subject = page(max_objects, char_budget)
            rest = self.select(
                others,
                max_objects=max_objects - len(subject),
                max_sources=max_sources - 1,
                char_budget=char_budget - used(subject),
            )
        return subject + rest if subject else items

    def rank(self, *, request_text: str, workspace_id: str = DEFAULT_WORKSPACE_ID) -> list[Ranked]:
        """Every lexically relevant candidate, best first, before any budget."""
        base_tokens = _retrieval_tokens(request_text or "")
        request_tokens = expand_tokens(base_tokens, request_text or "")
        phrase = fold_script(request_text).strip().lower()
        entries = self._live(workspace_id)
        # An alias changes without a store load, so its hit is read per call, once per Source.
        alias_hits: dict[str | None, bool] = {}

        ranked: list[Ranked] = []
        for entry in entries:
            c = entry.candidate
            s, relevant = _score(entry, phrase, request_tokens, len(base_tokens))
            alias_only = False
            if base_tokens and c.type == "SOURCE":
                if c.source_id not in alias_hits:
                    alias_hits[c.source_id] = self._alias_hit(workspace_id, c.source_id or "", base_tokens)
                if alias_hits[c.source_id]:
                    alias_only = not relevant
                    s, relevant = s + 2.0, True
            if unasked_layout(c, request_tokens):
                s *= _LAYOUT_WEIGHT
            if relevant:
                ranked.append(Ranked(c, s, alias_only=alias_only))

        ranked.sort(key=lambda r: r.score, reverse=True)

        if not ranked and has_knowledge_seeking_intent(request_text) and entries:
            # FOUNDATION-CORR-001 §14: a request about workspace knowledge in
            # general that shares no token with it gets the newest bundle's
            # first candidates instead of nothing.
            bundles = self.store.list_bundles(scope_id=workspace_id)
            newest_bundle = max(bundles, key=lambda b: b.created_at or "", default=None)
            if newest_bundle is not None:
                fallback = [e.candidate for e in entries if e.candidate.bundle_id == newest_bundle.id][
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
        join: bool = True,
    ) -> list[RetrievedKnowledgeItem]:
        """The first ranked candidates that fit the object, source and character limits. With `join`, chosen
        passages that are neighbours under one heading become one item, so one stretch of a source gets one
        citation number."""
        selected: list[RetrievedKnowledgeItem] = []
        spans: list[_Span | None] = []
        used_chars = 0
        used_sources: set[str] = set()
        for r in ranked:
            c = r.candidate
            if len(selected) >= max_objects:
                break
            if c.source_id and c.source_id not in used_sources and len(used_sources) >= max_sources:
                continue
            if not c.text.strip():
                continue
            remaining = char_budget - used_chars
            # With room for the heading at most, the item would be a numbered source the model saw no text of.
            if len(c.title) + len(c.text) > remaining and remaining <= len(c.title) + len(_TRUNCATION_MARKER):
                break
            excerpt = _truncate_to_budget(c.title, c.text, remaining)
            item_len = len(c.title) + len(excerpt)
            sent = len(excerpt) if excerpt == c.text else len(excerpt) - len(_TRUNCATION_MARKER)
            item = RetrievedKnowledgeItem(
                scope_id=c.scope_id,
                bundle_id=c.bundle_id,
                object_id=c.object_id,
                source_id=c.source_id,
                type=c.type,
                title=c.title,
                excerpt=excerpt,
                score=r.score,
                alias_only=r.alias_only,
                semantic_only=r.semantic_only,
                segments=tuple(s for s in c.segments if s["start"] < sent),
            )
            span = None
            if join and sent > 0 and c.position is not None and not r.alias_only:
                whole = excerpt == c.text and not c.text.endswith(_TRUNCATION_MARKER)
                end = c.position + max(1, len(c.segments))
                span = _Span((c.bundle_id, c.source_id, c.title), c.position, end, whole)
            selected.append(item)
            spans.append(span)
            _coalesce(selected, spans)
            used_chars += item_len
            if c.source_id:
                used_sources.add(c.source_id)

        return selected
