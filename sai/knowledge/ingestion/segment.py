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
    """Split by markdown headings and paragraphs; preserve order. A code block stays whole.

    Not token or embedding chunking: the segments are stable ids
    (segment.NNNN) that future extractors can cite.

    `pages` (PDF): [start, end) of each page in `normalized`. A segment gets the
    page its first character is on. Pages are joined by a blank line, so a
    paragraph never spans two pages.
    """
    if not normalized.strip():
        return []

    lines = normalized.split("\n")
    sections: list[tuple[str | None, list[tuple[str, bool]]]] = []
    current_heading: str | None = None
    current_body: list[tuple[str, bool]] = []

    def flush() -> None:
        nonlocal current_body
        if any(line.strip() for line, _ in current_body) or current_heading is not None:
            sections.append((current_heading, current_body))
        current_body = []

    # PDF text has no Markdown fences, and a stray ``` must not join pages into one segment.
    code_lines = _in_code_block(normalized) if pages is None else [False] * len(lines)
    for line, code in zip(lines, code_lines):
        m = None if code else _HEADING.match(line)
        if m:
            flush()
            current_heading = m.group(2).strip()
            current_body = []
        else:
            current_body.append((line, code))
    flush()

    raw_segments: list[tuple[str | None, str]] = []
    for heading, body_lines in sections:
        paragraphs = _paragraphs(body_lines)
        if not paragraphs and heading:
            raw_segments.append((heading, heading))
        raw_segments += [(heading, para) for para in paragraphs]

    segments: list[SourceSegment] = []
    search_from = 0
    for ordinal, (heading, text) in enumerate(raw_segments, start=1):
        idx = normalized.find(text, search_from)
        if idx < 0:
            idx = normalized.find(text)
        if idx < 0:
            idx = search_from
            end = search_from
        else:
            end = idx + len(text)
            search_from = end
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


def _in_code_block(text: str) -> list[bool]:
    """True for each line of a code block, its fences included, read by the same rule refine uses."""
    from sai.runtime.refine_structure import run_spans  # sai.runtime imports this package at load time

    inside = [False] * (text.count("\n") + 1)
    for kind, first, end in run_spans(text):
        if kind == "code":
            inside[first:end] = [True] * (end - first)
    return inside


def _paragraphs(body: list[tuple[str, bool]]) -> list[str]:
    """A blank line ends a paragraph, except inside a code block."""
    paragraphs: list[list[str]] = [[]]
    for line, code in body:
        if line.strip() or code:
            paragraphs[-1].append(line)
        elif paragraphs[-1]:
            paragraphs.append([])
    return [text for text in ("\n".join(p).strip() for p in paragraphs) if text]


def _page_of(offset: int, pages: list[list[int]] | None) -> int | None:
    for number, (start, end) in enumerate(pages or [], start=1):
        if start <= offset < end:
            return number
    return None


def segmentation_meta() -> dict[str, str]:
    return {"segmentation_version": SEGMENTATION_VERSION}
