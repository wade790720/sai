"""Claim-level citation presentation (RUNTIME-CHAT-001).

Provenance stays structured (knowledge_basis / retrieval refs).
Citations are presentation: stable [S1] ids in the prompt, compact [1]
markers in the answer, never raw [SOURCE | title] leaking into prose.
"""

from __future__ import annotations

import re
from typing import Any, Optional

from sai.runtime.epistemics import group_independence, profile_for_source
from sai.runtime.safe_source import safe_title, safe_url

# Model-facing ids: [S1], [S2], …
# Models sometimes write the marker with full-width brackets (【S1】 / ［S1］) —
# the same citation; left raw it would leak an internal id (RUNTIME-CHAT-003D smoke).
CITE_TOKEN_RE = re.compile(r"[\[【［]S(\d+)[\]】］]", re.IGNORECASE)

# Display / legacy numeric markers the UI also understands.
DISPLAY_CITE_RE = re.compile(r"\[(\d+)\](?!\()")

# RUNTIME-CHAT-001.2: a bare [n] the MODEL writes is not a citation — only the
# [S#] ids this turn handed it are. A bare [n] is an earlier answer's display
# marker copied back from history (or a guess); binding it to whatever source
# n is now would cite the wrong thing. 1-3 digits, so a year like [2024] stays.
BARE_MARKER_RE = re.compile(r"[ \t]*\[(\d{1,3})\](?![(:])")

# Code the model writes keeps its brackets: markers are only read outside it.
_CODE_RE = re.compile(r"```[\s\S]*?```|`[^`\n]*`")


def outside_code(text: str, fn) -> str:
    """Apply `fn` to the prose between code fences / inline code only."""
    out, last = [], 0
    for m in _CODE_RE.finditer(text):
        out.append(fn(text[last:m.start()]))
        out.append(m.group(0))
        last = m.end()
    out.append(fn(text[last:]))
    return "".join(out)


def strip_display_markers(text: str) -> str:
    """An earlier answer as conversation, without its [n] markers (those
    pointed at that turn's sources, which this turn does not have)."""
    return outside_code(text or "", lambda seg: BARE_MARKER_RE.sub("", seg))

# Internal RAG vocabulary that must never reach the reader.
INTERNAL_BRACKET_RE = re.compile(
    r"\[(?:SOURCE|EVIDENCE|CLAIM|CONCEPT|CASE|PRINCIPLE|RELATION)\s*\|\s*[^\]]*\]",
    re.IGNORECASE,
)

# Bare or pipe-tagged internal type labels (live leak: "…尚未經你確認）[CONCEPT]" —
# the model shortened the Candidate block's "[CONCEPT | status=… | title]" into
# a citation). Upper case only, and only Sai's own knowledge / candidate /
# memory vocabulary, so "[Concept]" or "[GOAL]" a person writes are left alone.
BARE_TYPE_RE = re.compile(
    # the spaces before it go too; never an index like a[CASE] in code
    r"[ \t]*(?<![\w\]])\[\s*(?:SOURCE|EVIDENCE|CLAIM|CONCEPT|CASE|PRINCIPLE|RELATION|REINFORCEMENT|GALAXY_PROMOTION|"
    r"PATTERN|PROCEDURE|CANDIDATE|status=[A-Z_]+)(?:\s*[|,:]\s*[^\]\n]{0,160})?\s*\]"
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

# RUNTIME-CHAT-002-VERIFY-001: Read-Now's internal vocabulary. The prompt no
# longer contains it, but a thread can still hold older answers that do, and a
# model copies them. Rewritten into plain words rather than deleted, so the
# sentence around them still reads.
READ_LABELS = (
    (re.compile(r"\bstatus\s*=\s*METADATA_ONLY\b", re.I), "只取得標題與頻道"),
    (re.compile(r"\bstatus\s*=\s*(?:READ|FAILED)\b", re.I), ""),
    (re.compile(r"\bauthority\s*=\s*[A-Z_]+\b"), ""),
    (re.compile(r"\bverification\s*=\s*[A-Z_]+\b"), ""),
    (re.compile(r"\bMETADATA_ONLY\b"), "只取得標題與頻道"),
    (re.compile(r"「?READ-NOW SOURCES」?"), "本次讀取的連結"),
)


def humanize_read_labels(text: str) -> str:
    for pattern, words in READ_LABELS:
        text = pattern.sub(words, text)
    return text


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
    metadata_by_source: Optional[dict[str, Optional[dict[str, Any]]]] = None,
    start: int = 1,
) -> list[dict[str, Any]]:
    """Stable [S1]… catalog from retrieved Knowledge items for one turn.

    `start` lets Read-Now sources (RUNTIME-CHAT-002) take [S1]… first.

    Does not invent sources — only what retrieval already returned.

    KNOWLEDGE-TRUST-001: each entry also carries an epistemic profile
    (authority / verification_state / independence_key / source_label),
    derived read-only from `metadata_by_source` (Source.metadata, which
    already carries transcript_authority, NotebookLM's synthesis flag, and
    the SourceEnvelope's provider:external_id). Citation presence itself is
    never treated as evidence of authority.
    """
    uri_by_source = uri_by_source or {}
    kind_by_source = kind_by_source or {}
    metadata_by_source = metadata_by_source or {}
    catalog: list[dict[str, Any]] = []
    for index, item in enumerate(items, start=start):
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
        source_kind = kind_by_source.get(str(source_id)) if source_id else None
        profile = profile_for_source(
            metadata=metadata_by_source.get(str(source_id)) if source_id else None,
            source_kind=source_kind,
            source_id=source_id,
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
            "title": safe_title(title) or f"Source {index}",
            "snippet": str(excerpt or "").strip(),
            # SEC-SOURCE-PATH-001: a locally ingested Source's uri is its
            # absolute path — provenance, kept on the Source; never a link.
            "url": safe_url(uri_by_source.get(str(source_id))) if source_id else None,
            "provider": _provider_from_kind(source_kind),
            "source_kind": source_kind,
            # KNOWLEDGE-TRUST-001 — separate from relevance/citation presence.
            "authority": profile.authority.value,
            "verification_state": profile.verification_state.value,
            "independence_key": profile.independence_key,
            "source_label": profile.source_label,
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
    """Workspace Knowledge block: stable ids, no [SOURCE | title] prose bait.

    KNOWLEDGE-TRUST-001: retrieval put these items here because they are
    RELEVANT, not because they are verified. "Evidence" was dropped from the
    header — that word alone was licensing the model to treat a stored note
    the same as a checked fact. Each item now carries its own compact
    authority/verification tag, and items sharing one independence_key are
    flagged as one source, not several.
    """
    if not catalog:
        return ""
    groups = group_independence(catalog)
    cite_to_group = {cid: key for key, cids in groups.items() for cid in cids}
    lines = [
        "Workspace Knowledge (bounded material retrieved for this request because it is "
        "RELEVANT — retrieval relevance is not authority or verification). Each item has "
        "a citation id like [S1] and a compact tag {authority=…, verification=…}. "
        "authority=PLATFORM_VERIFIED means an official verified path; USER_SUPPLIED means "
        "a person supplied or stored it, not externally checked; MODEL_DERIVED means a "
        "model transcribed/extracted it, not a human; UNOFFICIAL/UNKNOWN mean weaker or no "
        "authority signal. verification=VERIFIED requires that explicit authority — never "
        "infer VERIFIED from a URL or from the citation itself existing. "
        "When a specific claim is directly supported by an item, place its id immediately "
        "after the claim (e.g. …路徑。 [S1]); phrase the claim according to its tag (e.g. an "
        "UNVERIFIED item is 'this source says…', not established fact). "
        "Items tagged with the same group=Gn are variants/copies of ONE source — do not "
        "describe them as multiple independent sources or as cross-corroboration. "
        "Never paste internal type-pipe brackets into your answer, do not invent ids, do "
        "not cite material that is not listed here, and do not attach a citation to your "
        "own inference merely because related sources are present:"
    ]
    group_ids = {key: f"G{i}" for i, key in enumerate(groups, start=1)}
    for entry in catalog:
        cite = entry["cite_id"]
        title = entry["title"]
        snippet = entry.get("snippet") or ""
        tag = f"{{authority={entry.get('authority')}, verification={entry.get('verification_state')}"
        group_key = cite_to_group.get(cite)
        if group_key:
            tag += f", group={group_ids[group_key]}"
        tag += "}"
        lines.append(f"[{cite}] {title} {tag}")
        if snippet:
            lines.append(snippet)
    return "\n".join(lines)


def strip_internal_syntax(text: str) -> str:
    """Remove leaked RAG brackets and malformed fragments from user-facing text."""
    if not text:
        return text
    cleaned = LEGACY_ATTRIBUTION_RE.sub("", text)
    cleaned = INTERNAL_BRACKET_RE.sub("", cleaned)
    cleaned = BARE_TYPE_RE.sub("", cleaned)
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

    RUNTIME-CHAT-001.2: `catalog` is THIS turn's catalog only, and only the
    [S#] ids it defines can become citations. A bare [n] from the model is
    removed (reported in rejected as "[n]"), never bound to source n.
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

    def _drop_bare(seg: str) -> str:
        def rm(match: re.Match[str]) -> str:
            rejected.append(f"[{match.group(1)}]")
            return ""
        return BARE_MARKER_RE.sub(rm, seg)

    # Bare [n] first (so none survives to look like a citation), then the
    # valid [S#] → [n]; unknown [S#] dropped. Code is left untouched.
    rewritten = outside_code(raw, _drop_bare)
    rewritten = outside_code(rewritten, lambda seg: CITE_TOKEN_RE.sub(_resolve_s, seg))

    cleaned = strip_internal_syntax(humanize_read_labels(rewritten))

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
    if INTERNAL_BRACKET_RE.search(text) or BARE_TYPE_RE.search(text):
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
    "humanize_read_labels",
    "finalize_citations",
    "contains_internal_syntax",
]
