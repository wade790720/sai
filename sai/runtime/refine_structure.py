"""Count the structure a source keeps after ingestion, and decide whether it already has clear structure.

Counts come from the stored segments (what Sai keeps), not from the original file:

- headings: segments carry the nearest markdown heading in `heading`; the level (# count) is not stored.
  A heading counts once per change of `heading` along the segment order. The headings the HTML import writes
  over script data are not the author's chapters and do not count.
- list items, lists and tables: the list and table runs of `run_spans`, the same runs the as-is draft is cut
  into. Lines inside a code fence count as nothing. A list that ends a segment goes on in the next segment under
  the same heading when that segment opens with an item that would join it (a loose list).
- table rows: the lines of a table run minus the separator.

The refine gate (`skipped`) runs before any model call. `sentences` finds the sentences a key point can
be.
"""

from __future__ import annotations

import re
from functools import lru_cache
from itertools import groupby
from typing import Any

from sai.connectors.web.script_data import page_heading

LIST_ITEM = re.compile(r"^\s*(?:[-*+•]|(\d{1,3})[.)、])\s+\S")
CODE_FENCE = re.compile(r"^\s*(`{3,}(?=[^`]*$)|~{3,})")  # CommonMark: a backtick fence's info string holds no backtick
TABLE_LINE = re.compile(r"^\s*\|")
TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)*\|?\s*$")

_SENTENCE_END = re.compile(
    r"[。！？]+\**(?![。！？」』）)”’])"
    r"|[。！？]+[」』）)”’*_`]+(?=\s*(?:\n|$))"
    r"|(?<!\be\.g)(?<!\bi\.e)(?<!\bvs)(?<!\bMr)(?<!\bDr)(?<!\bMrs)(?<!\bMs)(?<!\bNo)(?<!\bSt)(?<!\bFig)(?<!\b[A-Z])(?<!\d)"
    r"[.!?]+[\"”’')*_`]*(?=\s+[^a-z\s]|\s*$)")
_OWN_LINE = re.compile(r"\s*(?:$|[-*+•]\s|\d{1,3}[.)、]\s|[|#>]|`{3}|~{3})")
#: A line at least this wide, and near the widest one, was broken by the page and goes on in the next line.
_WRAP_WIDTH = 40

#: has_clear_structure: at least this many headings ...
MIN_HEADINGS = 3
#: ... and between these many headings plus tables per 1000 characters of segment text.
#: Lists are left out: loose notes and chat logs carry bullet lists too. Finished files measured 1.45 to 5.93;
#: messy text written with date, speaker or agenda headings measured 11 to 49.
MIN_SECTIONS_PER_1K = 1.0
MAX_SECTIONS_PER_1K = 8.0
#: ... and at least this many body characters per heading. Finished files measured 182 and up; date, speaker
#: and agenda headings sit over a line or a short paragraph (18 to 85 measured).
MIN_BODY_PER_HEADING = 150


def _field(seg: Any, name: str) -> Any:
    return seg.get(name) if isinstance(seg, dict) else getattr(seg, name, None)


def structure_counts(segments: list[Any]) -> dict[str, Any]:
    """{chars, body_chars, segments, headings, lists, list_items, tables, table_rows} of one source's stored segments.

    body_chars leaves out heading-only segments (their text is the heading itself)."""
    headings = lists = items = tables = rows = chars = body = 0
    last_heading: Any = None
    open_list: str | None = None
    for seg in segments:
        text = str(_field(seg, "text") or "")
        heading = _field(seg, "heading")
        chars += len(text)
        if not (heading and text == heading):
            body += len(text)
        if heading and heading != last_heading:
            headings += page_heading(str(heading)) == str(heading)
            open_list = None
        last_heading = heading
        lines = text.split("\n")
        filled = [i for i, line in enumerate(lines) if line.strip()]
        if not filled:
            continue
        spans = run_spans(text)
        goes_on = False
        for kind, first, end in spans:
            if kind == "table":
                tables += 1
                rows += sum(1 for line in lines[first:end] if not TABLE_SEP.match(line))
            elif kind == "list":
                items += sum(1 for line in lines[first:end] if LIST_ITEM.match(line))
                goes_on = open_list is not None and first == filled[0] and not _starts_list(open_list, lines[first])
                lists += not goes_on
        tail = spans[-1] if spans and spans[-1][0] == "list" and spans[-1][2] - 1 == filled[-1] else None
        open_list = None if tail is None else open_list if goes_on and tail[1] == filled[0] else lines[tail[1]]
    return {"chars": chars, "body_chars": body, "segments": len(segments), "headings": headings, "lists": lists,
            "list_items": items, "tables": tables, "table_rows": rows}


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip())


def _starts_list(first: str, line: str) -> bool:
    a, b = LIST_ITEM.match(first), LIST_ITEM.match(line)
    return _indent(line) <= _indent(first) and bool(a and a.group(1)) != bool(b and b.group(1))


def run_spans(text: str) -> list[tuple[str, int, int]]:
    """The code, list and table runs of one segment text, in order: [("code" | "list" | "table", first, end)] as
    line indexes of the text split on newlines, end exclusive. A table span holds only its | lines; a list span may
    hold blank lines between items; a code span runs from its opening fence through its closing one (to the end of
    the text when none closes it).

    Lines inside a code fence are code, never a list or table. Otherwise the reading of structure_counts: a table is
    2 or more | lines holding a separator row; a list is a run of list-item lines with no other non-empty line
    between them (blank lines do not break it), and a numbered item after a bulleted one (or the reverse) at the
    indentation of the list's first item or less starts a new list; a deeper item is nested and stays in the list.
    A line whose ``` is followed by another backtick is an inline span, not a fence. A fence closes only on a fence of
    the same character at least as long as the opening one. | lines that make no table are no run."""
    lines = text.split("\n")
    out: list[tuple[str, int, int]] = []
    table: list[int] = []
    items: list[int] = []
    fence: tuple[str, int] | None = None

    def close_items() -> None:
        if items:
            out.append(("list", items[0], items[-1] + 1))
            items.clear()

    def close_table() -> None:
        if len(table) >= 2 and any(TABLE_SEP.match(lines[r]) for r in table):
            out.append(("table", table[0], table[-1] + 1))
        table.clear()

    for i, line in enumerate(lines + [""]):
        if fence is not None:
            run = line.strip()
            if i == len(lines) or (len(run) >= len(fence[0]) and not run.strip(fence[0][0])):
                out.append(("code", fence[1], min(i + 1, len(lines))))
                fence = None
            continue
        opening = CODE_FENCE.match(line)
        if opening:
            close_items()
            close_table()
            fence = (opening.group(1), i)
            continue
        if TABLE_LINE.match(line):
            close_items()
            table.append(i)
            continue
        if table:
            close_table()
        item = LIST_ITEM.match(line)
        if item:
            if items and _starts_list(lines[items[0]], line):
                close_items()
            items.append(i)
        elif line.strip():
            close_items()
    close_items()
    return out


def _width(line: str) -> int:
    return sum(2 if ch > "\u2e7f" else 1 for ch in line.strip())


@lru_cache(maxsize=4096)
def sentences(text: str) -> tuple[tuple[int, int], ...]:
    """[start, end) of each sentence. A line break ends one unless the page broke the line."""
    lines = text.split("\n")
    widest = max(map(_width, lines))
    cuts = {0, len(text)} | {m.end() for m in _SENTENCE_END.finditer(text)}
    at = 0
    for line, after in zip(lines, lines[1:]):
        at += len(line) + 1
        wrapped = _width(line) >= max(_WRAP_WIDTH, 0.6 * widest) and not re.match(r"\s*[|#]", line)
        if not wrapped or _OWN_LINE.match(after):
            cuts.add(at)
    spans = []
    ordered = sorted(cuts)
    for start, end in zip(ordered, ordered[1:]):
        body = text[start:end]
        if body.strip():
            spans.append((start + len(body) - len(body.lstrip()), start + len(body.rstrip())))
    return tuple(spans)


def sections_per_1k(counts: dict[str, Any]) -> float:
    """Headings plus tables per 1000 characters of segment text."""
    return round((counts["headings"] + counts["tables"]) * 1000 / max(counts["chars"], 1), 2)


def body_per_heading(counts: dict[str, Any]) -> float:
    """Body characters per heading (all body characters when there is no heading)."""
    return round(counts["body_chars"] / max(counts["headings"], 1), 1)


def has_clear_structure(segments: list[Any]) -> bool:
    """True when the source is already a finished, structured document: refine then skips it."""
    counts = structure_counts(segments)
    return (counts["headings"] >= MIN_HEADINGS and MIN_SECTIONS_PER_1K <= sections_per_1k(counts) <= MAX_SECTIONS_PER_1K
            and body_per_heading(counts) >= MIN_BODY_PER_HEADING)


def outline(segments: list[Any]) -> list[dict[str, Any]]:
    """The source's own headings in order, each pointing at the first segment under it. No model.

    The text is the stored heading, copied as is, so there is nothing to check against a quote."""
    out: list[dict[str, Any]] = []
    last: Any = None
    for seg in segments:
        heading = _field(seg, "heading")
        if heading and heading != last:
            out.append({"text": str(heading), "segment_id": _field(seg, "id"), "page": _field(seg, "page")})
        last = heading
    return out


def heading_runs(segments: list[Any]) -> list[tuple[Any, list[Any]]]:
    """[(heading or None, its segments)] in order. A run ends where `heading` changes, so the same subheading in two
    chapters is two runs; the runs that have a heading are the entries of `outline`."""
    return [(heading, list(members)) for heading, members in groupby(segments, lambda s: _field(s, "heading") or None)]


def skipped(segments: list[Any]) -> dict[str, Any] | None:
    """The refine answer for a source that already has clear structure: no draft, no model call. None otherwise."""
    if not has_clear_structure(segments):
        return None
    counts = structure_counts(segments)
    return {
        "mode": "skipped",
        "reason": "clear_structure",
        "rule": {"headings": counts["headings"], "tables": counts["tables"], "chars": counts["chars"],
                 "sections_per_1k": sections_per_1k(counts), "body_per_heading": body_per_heading(counts),
                 "min_headings": MIN_HEADINGS, "min_sections_per_1k": MIN_SECTIONS_PER_1K,
                 "max_sections_per_1k": MAX_SECTIONS_PER_1K,
                 "min_body_per_heading": MIN_BODY_PER_HEADING},
        "outline": outline(segments),
        "calls": [],
    }


def _self_check() -> None:
    segs = [
        {"id": "segment.0001", "text": "標題", "heading": "標題"},
        {"text": "- 一\n- 二\n\n說明\n1. 甲", "heading": "標題"},
        {"text": "| a | b |\n|---|---|\n| 1 | 2 |\n| 3 | 4 |", "heading": "表"},
    ]
    got = structure_counts(segs)
    assert (got["headings"], got["lists"], got["list_items"], got["tables"], got["table_rows"]) == (2, 2, 3, 1, 3), got
    assert [o["text"] for o in outline(segs)] == ["標題", "表"]
    got_runs = run_spans("- 一\n- 二\n\n說明\n1. 甲\n| a |\n|---|")
    assert [(k, b - a) for k, a, b in got_runs] == [("list", 2), ("list", 1), ("table", 2)], got_runs
    assert run_spans("```\n- a\n| b |\n|---|\n```\n- c\n\n1. d") == [("code", 0, 5), ("list", 5, 6), ("list", 7, 8)]


_self_check()
