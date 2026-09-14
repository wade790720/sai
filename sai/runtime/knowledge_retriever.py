"""Runtime Knowledge Retriever (MVP-003).

Bridges Workspace Knowledge (sai.knowledge) into ContextAssembler. Provider-
neutral — this module has never heard of Qwen/OpenAI/Anthropic and must not:
Knowledge -> KnowledgeRetriever -> ContextAssembler -> ModelRouter -> provider.

No embeddings, no vector DB, no extra model call — deterministic lexical
scoring only (token overlap + exact-phrase bonus + title match bonus),
same discipline as sai.runtime.personal_context's selector.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from sai.knowledge.models import KnowledgeBase, Source
from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
from sai.runtime.personal_context import DEFAULT_WORKSPACE_ID

_TOKEN_RE = re.compile(r"[\w一-鿿]+")

DEFAULT_MAX_OBJECTS = 8
DEFAULT_MAX_SOURCES = 5
DEFAULT_CHAR_BUDGET = 1500
_MIN_PHRASE_LEN = 4  # substrings shorter than this are too generic to bonus


def _tokenize(text: str) -> set[str]:
    return {t.lower() for t in _TOKEN_RE.findall(text or "")}


@dataclass
class RetrievedKnowledgeItem:
    """One bounded, safe retrieval result — excerpt is bounded model input,
    never the full document."""

    object_id: str
    source_id: Optional[str]
    type: str
    title: str
    excerpt: str
    score: float
    bundle_id: Optional[str] = None


@dataclass
class _Candidate:
    object_id: str
    source_id: Optional[str]
    type: str
    title: str
    text: str
    bundle_id: Optional[str]


def _candidates_from_object(obj: KnowledgeBase, bundle_id: str) -> Optional[_Candidate]:
    """Build a scorable candidate from any KnowledgeBase object's text-bearing
    fields. Sources are handled separately (their text lives in segments)."""
    t = obj.type.value
    if t == "CONCEPT":
        text = f"{getattr(obj, 'canonical_name', '')} {getattr(obj, 'description', '') or ''}"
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
    return _Candidate(object_id=obj.id, source_id=source_id, type=t, title=title, text=text, bundle_id=bundle_id)


def _score(candidate_text: str, candidate_title: str, request_text: str, request_tokens: set[str]) -> float:
    cand_tokens = _tokenize(f"{candidate_title} {candidate_text}")
    score = float(len(request_tokens & cand_tokens))

    req_norm = (request_text or "").strip().lower()
    cand_norm = candidate_text.lower()
    if req_norm and len(req_norm) >= _MIN_PHRASE_LEN and req_norm in cand_norm:
        score += 5.0  # exact phrase bonus — the whole request appears verbatim

    title_tokens = _tokenize(candidate_title)
    if request_tokens & title_tokens:
        score += 2.0  # title/concept match bonus

    return score


class KnowledgeRetriever:
    """Deterministic, explainable, bounded retrieval over one Workspace scope."""

    def __init__(self, store: Optional[WorkspaceKnowledgeStore] = None) -> None:
        self.store = store or WorkspaceKnowledgeStore()

    def retrieve(
        self,
        *,
        request_text: str,
        workspace_id: str = DEFAULT_WORKSPACE_ID,
        explicit_ids: Optional[list[str]] = None,
        max_objects: int = DEFAULT_MAX_OBJECTS,
        max_sources: int = DEFAULT_MAX_SOURCES,
        char_budget: int = DEFAULT_CHAR_BUDGET,
    ) -> list[RetrievedKnowledgeItem]:
        candidates: list[_Candidate] = []
        for bundle in self.store.list_bundles(scope_id=workspace_id):
            for source in bundle.sources:
                for seg in self.store.get_segments(source.id):
                    candidates.append(
                        _Candidate(
                            object_id=seg.id,
                            source_id=source.id,
                            type="SOURCE",
                            title=seg.heading or source.title,
                            text=seg.text,
                            bundle_id=bundle.id,
                        )
                    )
            for obj in bundle.all_objects():
                if isinstance(obj, Source):
                    continue  # Sources are represented via their segments above
                cand = _candidates_from_object(obj, bundle.id)
                if cand is not None:
                    candidates.append(cand)

        if not candidates:
            return []

        request_tokens = _tokenize(request_text)
        explicit = set(explicit_ids or [])

        scored: list[tuple[float, bool, _Candidate]] = []
        for c in candidates:
            is_explicit = c.object_id in explicit
            s = _score(c.text, c.title, request_text, request_tokens)
            if is_explicit or s > 0:
                scored.append((s, is_explicit, c))

        # Explicit selections first (guaranteed within budget), then by score desc.
        scored.sort(key=lambda t: (t[1], t[0]), reverse=True)

        selected: list[RetrievedKnowledgeItem] = []
        used_chars = 0
        used_sources: set[str] = set()
        for score, is_explicit, c in scored:
            if len(selected) >= max_objects:
                break
            if c.source_id and c.source_id not in used_sources and len(used_sources) >= max_sources:
                continue
            excerpt = c.text if len(c.text) <= char_budget else c.text[: char_budget].rsplit(" ", 1)[0]
            item_len = len(c.title) + len(excerpt)
            if selected and used_chars + item_len > char_budget:
                if is_explicit:
                    pass  # explicit selections are still guaranteed inclusion within reason
                else:
                    continue
            selected.append(
                RetrievedKnowledgeItem(
                    object_id=c.object_id,
                    source_id=c.source_id,
                    type=c.type,
                    title=c.title,
                    excerpt=excerpt,
                    score=score,
                    bundle_id=c.bundle_id,
                )
            )
            used_chars += item_len
            if c.source_id:
                used_sources.add(c.source_id)

        return selected
