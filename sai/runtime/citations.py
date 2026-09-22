"""Claim-level citation presentation (RUNTIME-CHAT-001).

Provenance stays structured (knowledge_basis / retrieval refs).
Citations are presentation: stable [S1] ids in the prompt, compact [1]
markers in the answer, never raw [SOURCE | title] leaking into prose.
"""

from __future__ import annotations

import re
from typing import Any, Optional

# Model-facing ids: [S1], [S2], …
CITE_TOKEN_RE = re.compile(r"\[S(\d+)\]", re.IGNORECASE)

# Display / legacy numeric markers the UI also understands.
DISPLAY_CITE_RE = re.compile(r"\[(\d+)\](?!\()")

# Internal RAG vocabulary that must never reach the reader.
INTERNAL_BRACKET_RE = re.compile(
    r"\[(?:SOURCE|EVIDENCE|CLAIM|CONCEPT|CASE|PRINCIPLE|RELATION)\s*\|\s*[^\]]*\]",
    re.IGNORECASE,
)

# Prose wrappers models invent around the old syntax.
LEGACY_ATTRIBUTION_RE = re.compile(
    r"(?:依據|根据|根據|來源|来源|From|According to|per)\s*[:：]?\s*"
    r"\[(?:SOURCE|EVIDENCE|CLAIM)\s*\|\s*[^\]]*\]\s*",
    re.IGNORECASE,
)

# Malformed leftovers: unclosed type-pipe brackets / source_ref::
MALFORMED_LEAK_RE = re.compile(
    r"\[(?:SOURCE|EVIDENCE|CLAIM|CONCEPT|CASE|PRINCIPLE)\s*\|[^\]]*$|"
    r"source_ref\s*::\S*|"
    r"\bsegment\.\w+",
    re.IGNORECASE | re.MULTILINE,
)

HUMAN_SOURCE_TYPES = {
    "SOURCE": "來源",
    "EVIDENCE": "證據",
    "CLAIM": "主張",
    "CONCEPT": "概念",
    "CASE": "案例",
    "PRINCIPLE": "原則",
}


def build_citation_catalog(
    items: list[Any],
    *,
    uri_by_source: Optional[dict[str, Optional[str]]] = None,
    kind_by_source: Optional[dict[str, Optional[str]]] = None,
) -> list[dict[str, Any]]:
    """Stable [S1]… catalog from retrieved Knowledge items for one turn.

    Does not invent sources — only what retrieval already returned.
    """
    uri_by_source = uri_by_source or {}
    kind_by_source = kind_by_source or {}
    catalog: list[dict[str, Any]] = []
    for index, item in enumerate(items, start=1):
        source_id = getattr(item, "source_id", None) or (
            item.get("source_id") if isinstance(item, dict) else None
        )
        obj_type = getattr(item, "type", None) or (
            item.get("type") if isinstance(item, dict) else "SOURCE"
        )
        title = getattr(item, "title", None) or (
            item.get("title") if isinstance(item, dict) else ""
        )
        excerpt = getattr(item, "excerpt", None) or (
            item.get("excerpt") if isinstance(item, dict) else ""
        )
        entry = {
            "cite_id": f"S{index}",
            "display_id": str(index),
            "id": str(index),
            "scope_id": getattr(item, "scope_id", None)
            or (item.get("scope_id") if isinstance(item, dict) else None),
            "bundle_id": getattr(item, "bundle_id", None)
            or (item.get("bundle_id") if isinstance(item, dict) else None),
            "object_id": getattr(item, "object_id", None)
            or (item.get("object_id") if isinstance(item, dict) else None),
            "source_ref": source_id,
            "source_id": source_id,
            "source_type": str(obj_type or "SOURCE"),
            "title": str(title or "").strip() or f"Source {index}",
            "snippet": str(excerpt or "").strip(),
            "url": uri_by_source.get(str(source_id)) if source_id else None,
            "provider": _provider_from_kind(kind_by_source.get(str(source_id)) if source_id else None),
            "source_kind": kind_by_source.get(str(source_id)) if source_id else None,
        }
        catalog.append(entry)
    return catalog


def _provider_from_kind(kind: Optional[str]) -> Optional[str]:
    if not kind:
        return None
    k = str(kind).lower()
    if "youtube" in k:
        return "YouTube"
    if "notion" in k:
        return "Notion"
    if "web" in k or "url" in k:
        return "Web"
    if "notebook" in k:
        return "NotebookLM"
    return kind


def format_knowledge_for_prompt(catalog: list[dict[str, Any]]) -> str:
    """Workspace Knowledge block: stable ids, no [SOURCE | title] prose bait."""
    if not catalog:
        return ""
    lines = [
        "Workspace Knowledge (bounded evidence retrieved for this request — "
        "distinct from your own general knowledge). Each item has a citation id "
        "like [S1]. When a specific claim is supported by an item, place that "
        "id immediately after the claim (e.g. …路徑。 [S1]). "
        "Never paste internal type-pipe brackets into your answer, do not invent "
        "ids, do not cite material that is not listed here, and do not attach a "
        "citation to your own inference merely because related sources are present:"
    ]
    for entry in catalog:
        cite = entry["cite_id"]
        title = entry["title"]
        snippet = entry.get("snippet") or ""
        lines.append(f"[{cite}] {title}")
        if snippet:
            lines.append(snippet)
    return "\n".join(lines)


def strip_internal_syntax(text: str) -> str:
    """Remove leaked RAG brackets and malformed fragments from user-facing text."""
    if not text:
        return text
    cleaned = LEGACY_ATTRIBUTION_RE.sub("", text)
    cleaned = INTERNAL_BRACKET_RE.sub("", cleaned)
    cleaned = MALFORMED_LEAK_RE.sub("", cleaned)
    # Collapse awkward double spaces left by removals; keep newlines.
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    cleaned = re.sub(r" *\n", "\n", cleaned)
    return cleaned.strip()


def finalize_citations(
    text: str,
    catalog: list[dict[str, Any]],
) -> tuple[str, list[dict[str, Any]], list[str]]:
    """Map [S#] markers onto display [n], drop fabricated ids, strip leaks.

    Returns (display_text, citations_used, rejected_ids).
    Citations reuse catalog entries — no duplicate provenance storage.
    """
    raw = text or ""
    by_cite = {str(e["cite_id"]).upper(): e for e in catalog}
    by_display = {str(e["display_id"]): e for e in catalog}
    used_keys: list[str] = []
    rejected: list[str] = []

    def _resolve_s(match: re.Match[str]) -> str:
        num = match.group(1)
        key = f"S{num}".upper()
        if key not in by_cite:
            rejected.append(key)
            return ""  # fabricated — drop, do not show
        if key not in used_keys:
            used_keys.append(key)
        display = by_cite[key]["display_id"]
        return f"[{display}]"

    # First rewrite valid [S#] → [n]; drop unknown.
    rewritten = CITE_TOKEN_RE.sub(_resolve_s, raw)

    # Numeric [n] the model might emit directly: keep only catalog members as
    # citations; leave other bracketed numbers alone (years, footnotes, etc.).
    def _resolve_n(match: re.Match[str]) -> str:
        num = match.group(1)
        if num not in by_display:
            return match.group(0)
        key = f"S{num}".upper()
        if key in by_cite and key not in used_keys:
            used_keys.append(key)
        return f"[{num}]"

    rewritten = DISPLAY_CITE_RE.sub(_resolve_n, rewritten)
    cleaned = strip_internal_syntax(rewritten)

    citations: list[dict[str, Any]] = []
    for key in used_keys:
        entry = dict(by_cite[key])
        # Presentation fields for the UI popover.
        entry["label"] = HUMAN_SOURCE_TYPES.get(
            str(entry.get("source_type") or "").upper(), "來源"
        )
        citations.append(entry)

    return cleaned, citations, rejected


def contains_internal_syntax(text: str) -> bool:
    if not text:
        return False
    if INTERNAL_BRACKET_RE.search(text):
        return True
    if LEGACY_ATTRIBUTION_RE.search(text):
        return True
    lower = text.lower()
    return "[source |" in lower or "[evidence |" in lower


__all__ = [
    "HUMAN_SOURCE_TYPES",
    "build_citation_catalog",
    "format_knowledge_for_prompt",
    "strip_internal_syntax",
    "finalize_citations",
    "contains_internal_syntax",
]
