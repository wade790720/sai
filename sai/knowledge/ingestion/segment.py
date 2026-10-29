"""Deterministic segmentation for future extraction provenance (not embeddings)."""

from __future__ import annotations

import re

from sai.knowledge.ingestion.models import SEGMENTATION_VERSION, SourceSegment
from sai.knowledge.ingestion.normalize import content_sha256

_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*$")


def segment_text(
    normalized: str,
    *,
    source_ref: str,
    pages: list[list[int]] | None = None,
) -> list[SourceSegment]:
    """Split by markdown headings and paragraphs; preserve order.

    This is NOT token/embedding chunking. Goal: stable, reviewable segments
    that future extractors can cite (segment.NNNN).

    `pages` (PDF): [start, end) of each page in `normalized`. A segment gets the
    page its first character is on. Pages are joined by a blank line, so a
    paragraph never spans two pages.
    """
    if not normalized.strip():
        return []

    lines = normalized.split("\n")
    # Build (heading, body_lines) sections; default heading None for preamble.
    sections: list[tuple[str | None, list[str]]] = []
    current_heading: str | None = None
    current_body: list[str] = []

    def flush() -> None:
        nonlocal current_body
        if any(line.strip() for line in current_body) or current_heading is not None:
            sections.append((current_heading, current_body))
        current_body = []

    for line in lines:
        m = _HEADING.match(line)
        if m:
            flush()
            current_heading = m.group(2).strip()
            current_body = []
        else:
            current_body.append(line)
    flush()

    # Flatten sections into paragraph segments under optional heading.
    raw_segments: list[tuple[str | None, str]] = []
    for heading, body_lines in sections:
        body = "\n".join(body_lines).strip()
        if not body and heading:
            # Heading-only section — keep as its own segment for traceability.
            raw_segments.append((heading, heading))
            continue
        if not body:
            continue
        paragraphs = re.split(r"\n\s*\n", body)
        for para in paragraphs:
            para = para.strip()
            if para:
                raw_segments.append((heading, para))

    # Map segments back to char ranges in the normalized string.
    segments: list[SourceSegment] = []
    search_from = 0
    for ordinal, (heading, text) in enumerate(raw_segments, start=1):
        idx = normalized.find(text, search_from)
        if idx < 0:
            # Fallback: search from start (should be rare with faithful splits).
            idx = normalized.find(text)
        if idx < 0:
            idx = search_from
            end = search_from
        else:
            end = idx + len(text)
            search_from = end
        # Ordinal ids are deterministic for the same normalized text, and they
        # restart per source on purpose: segment.0001 in two bundles must stay
        # distinguishable by scope and bundle, not by being globally unique.
        seg_id = f"segment.{ordinal:04d}"
        segments.append(
            SourceSegment(
                id=seg_id,
                ordinal=ordinal,
                text=text,
                heading=heading,
                char_start=idx,
                char_end=end,
                source_ref=source_ref,
                content_hash=content_sha256(text),
                page=_page_of(idx, pages) if end > idx else None,
            )
        )
    return segments


def _page_of(offset: int, pages: list[list[int]] | None) -> int | None:
    for number, (start, end) in enumerate(pages or [], start=1):
        if start <= offset < end:
            return number
    return None


def segmentation_meta() -> dict[str, str]:
    return {"segmentation_version": SEGMENTATION_VERSION}
