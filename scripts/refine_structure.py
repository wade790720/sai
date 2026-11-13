"""SAI-418: count the structure a source keeps after ingestion, and decide whether it already has clear structure.

Counts come from the stored segments (what Sai keeps), not from the original file:

- headings: segments carry the nearest markdown heading in `heading`; the level (# count) is not stored.
  A heading counts once per change of `heading` along the segment order.
- list items and lists: lines in segment text that start with -, *, +, •, "1." / "1)" / "1、".
  A list is a run of such lines with no other non-empty line between them.
- tables: a run of 2 or more lines starting with | that holds a separator row (|---|).
  Rows are the lines of that run minus the separator.

SAI-419 moves `structure_counts` and `has_clear_structure` into the product code unchanged.
"""

from __future__ import annotations

import re
from typing import Any

LIST_ITEM = re.compile(r"^\s*(?:[-*+•]|\d{1,3}[.)、])\s+\S")
TABLE_LINE = re.compile(r"^\s*\|")
TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)*\|?\s*$")

#: has_clear_structure: at least this many headings ...
MIN_HEADINGS = 3
#: ... and at least this many headings plus tables per 1000 characters of segment text.
#: Lists are left out: loose notes and chat logs carry bullet lists too.
MIN_SECTIONS_PER_1K = 1.0


def _field(seg: Any, name: str) -> Any:
    return seg.get(name) if isinstance(seg, dict) else getattr(seg, name, None)


def structure_counts(segments: list[Any]) -> dict[str, Any]:
    """{chars, segments, headings, lists, list_items, tables, table_rows} of one source's stored segments."""
    headings = lists = items = tables = rows = chars = 0
    last_heading: Any = None
    in_list = False  # carried across segments: a loose list (blank line between items) is one list
    for seg in segments:
        text = str(_field(seg, "text") or "")
        heading = _field(seg, "heading")
        chars += len(text)
        if heading and heading != last_heading:
            headings += 1
            in_list = False
        last_heading = heading
        run: list[str] = []
        for line in text.split("\n") + [""]:
            if TABLE_LINE.match(line):
                run.append(line)
                in_list = False
                continue
            if run:
                if len(run) >= 2 and any(TABLE_SEP.match(r) for r in run):
                    tables += 1
                    rows += sum(1 for r in run if not TABLE_SEP.match(r))
                run = []
            if LIST_ITEM.match(line):
                items += 1
                if not in_list:
                    lists += 1
                in_list = True
            elif line.strip():
                in_list = False
    return {"chars": chars, "segments": len(segments), "headings": headings, "lists": lists,
            "list_items": items, "tables": tables, "table_rows": rows}


def sections_per_1k(counts: dict[str, Any]) -> float:
    """Headings plus tables per 1000 characters of segment text."""
    return round((counts["headings"] + counts["tables"]) * 1000 / max(counts["chars"], 1), 2)


def has_clear_structure(segments: list[Any]) -> bool:
    """True when the source is already a finished, structured document: refine then keeps its sections."""
    counts = structure_counts(segments)
    return counts["headings"] >= MIN_HEADINGS and sections_per_1k(counts) >= MIN_SECTIONS_PER_1K


def _self_check() -> None:
    segs = [
        {"text": "標題", "heading": "標題"},
        {"text": "- 一\n- 二\n\n說明\n1. 甲", "heading": "標題"},
        {"text": "| a | b |\n|---|---|\n| 1 | 2 |\n| 3 | 4 |", "heading": "表"},
    ]
    got = structure_counts(segs)
    assert (got["headings"], got["lists"], got["list_items"], got["tables"], got["table_rows"]) == (2, 2, 3, 1, 3), got


_self_check()
