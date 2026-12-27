"""The part of a source a model is shown around a quote (support.model_prompt).

A condition or a doubt often stands outside the quote's own clause: behind a semicolon, on the line above in PDF text,
in a heading, or in a sentence near by. `passage` gives in square brackets the headings the quote stands under, outermost
first, and the line above its list with the bullets it is nested in; then up to two sentences before the quote, its own
sentence and the one after it, all from one section. A semicolon and a single line break end no sentence here, and a code
block counts as one. It is at most MAX_NAMES + MAX_BEFORE + the quote + MAX_AFTER characters and the brackets; "…" marks
a side that was cut inside a sentence.

A Markdown heading holds until the next one of its level or a higher one. A bold line, a line with a colon above
paragraphs and a short line above a blank or a much longer line are read as headings too. They may be part of the text, so
they do not stop the sentences before them from being shown.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from functools import cached_property
from hashlib import sha1
from itertools import accumulate, pairwise
from typing import Any

from sai.cognition.grounding import find_quote, flatten
from sai.runtime.refine_structure import _width, run_spans

MAX_BEFORE, MAX_AFTER, MAX_HEADING, MAX_NAMES = 600, 300, 120, 400
_ITEM = r"[ \t]*(?:[-*+•·]|\d{1,3}[.)、])[ \t]*(?=\S)"
_ITEM_LINE = re.compile(_ITEM)
#: A dot after a word of one or two letters (Dr. e.g. vs.) ends no sentence.
_END = re.compile(rf"[。！？!?]+[」』”’）)\"']*|(?<!\b[A-Za-z])(?<!\b[A-Za-z][A-Za-z])\.(?=\s)|\n\s*\n|\n(?={_ITEM})")
_CLOSED = re.compile(r"[。！？!?.][」』”’）)\"'\s]*\Z")
_WORDS = re.compile(r"[^\W\d_]{2}")
_MARKDOWN = re.compile(r"(#{1,6})\s(.+)")
_BOLD = re.compile(r"^(\*\*|__)[^\n*_。]{2,80}\1[：:]?(?=[ \t]*$)", re.MULTILINE)
_COLON = re.compile(r"^(?:(?<!\n)|(?<=\n\n))(?![-*+•·|>#\d])[^\n。！？!?；;：:]{2,40}[：:](?=\n\n)", re.MULTILINE)
_ALONE = re.compile(
    r"^(?:(?<!\n)|(?<=\n\n)|(?<=[。！？!?.]\n))(?![-*+•·|>#_\d])[^\n。！？!?.，,、；;：:]{2,30}(?=\n)", re.MULTILINE
)
_MARKS = re.compile(r"\A#+\s|\*\*|__")
#: The levels below the six of Markdown.
_LONE_LEVEL, _BOLD_LEVEL, _COLON_LEVEL = 7, 8, 9
#: How far above a list item the lines it stands under are looked for.
_LIST_REACH = 2000
#: Where a quote stands, by a digest of the text, the segment and the quote. A quote with other punctuation takes about
#: 50 ms to find in 100,000 characters, and a region check looks every quote up again before each call. It holds no text,
#: so nothing of a deleted source stays here.
_PLACES: dict[bytes, tuple[int, int] | None] = {}
_MOST_PLACES = 4096


def _field(segment: Any, name: str) -> Any:
    return segment.get(name) if isinstance(segment, dict) else getattr(segment, name, None)


@dataclass(frozen=True)
class Headed:
    """The text of a source with each heading on a line of its own and a blank line between paragraphs."""

    text: str
    #: (start, end, level) of each Markdown heading.
    marked: tuple[tuple[int, int, int], ...] = ()
    #: (start, end) of each code block.
    code: tuple[tuple[int, int], ...] = ()
    #: (start, end) of each segment, by id.
    segments: dict[str, tuple[int, int]] | None = None

    @cached_property
    def _digest(self) -> bytes:
        return sha1(self.text.encode("utf-8", "surrogatepass"), usedforsecurity=False).digest()

    @cached_property
    def _flat(self) -> tuple[str, list[int]]:
        return flatten(self.text)

    @cached_property
    def _outline(self) -> tuple[list[int], list[tuple[tuple[int, int], ...]]]:
        """(the end of each heading, the headings that hold from there on), in order."""
        found = list(self.marked)
        for pattern, level in ((_ALONE, _LONE_LEVEL), (_BOLD, _BOLD_LEVEL), (_COLON, _COLON_LEVEL)):
            for m in pattern.finditer(self.text):
                if (level != _LONE_LEVEL or self._alone(*m.span())) and (
                    level != _COLON_LEVEL or not self._leads(m.end())
                ):
                    found.append((m.start(), m.end(), level))
        coded = self._in_code([start for start, _end, _level in found])
        found = sorted(row for row, inside in zip(found, coded) if not inside)
        ends, chains = [], []
        holds: dict[int, tuple[int, int]] = {}
        for start, end, level in found:
            if level < _LONE_LEVEL:
                holds = {k: at for k, at in holds.items() if k < level}
            elif level < _COLON_LEVEL:
                holds.pop(_COLON_LEVEL, None)
            holds[level] = (start, end)
            ends.append(end)
            chains.append(tuple(sorted(holds.values())))
        return ends, chains

    def _alone(self, start: int, end: int) -> bool:
        """Whether the short line is no part of a sentence that a PDF broke over lines: it has words, and a blank line or a
        much longer line follows. Lines broken at one width are about as long as each other."""
        line, below = self.text[start:end], self.text[end + 1 : end + 1 + _LIST_REACH].split("\n", 1)[0]
        return bool(_WORDS.search(line)) and (not below.strip() or _width(line) < 0.6 * _width(below))

    def _leads(self, end: int) -> bool:
        """Whether a list or a code block starts below `end`."""
        below = self.text[end : end + 40].lstrip()
        return bool(_ITEM_LINE.match(below)) or below.startswith(("```", "~~~"))

    def _in_code(self, places: list[int]) -> list[bool]:
        starts = [start for start, _end in self.code]
        near = [bisect_right(starts, at) - 1 for at in places]
        return [n >= 0 and at < self.code[n][1] for n, at in zip(near, places)]

    def find(self, quote: str, segment_id: str | None = None) -> tuple[int, int] | None:
        """(start, end) of `quote`: its first place in the cited segment, else in the whole text."""
        cited = (self.segments or {}).get(segment_id or "")
        key = sha1(repr((self._digest, cited, quote)).encode("utf-8", "surrogatepass"), usedforsecurity=False).digest()
        if key not in _PLACES:
            if len(_PLACES) >= _MOST_PLACES:
                _PLACES.clear()
            near = find_quote(self.text[slice(*cited)], quote, flatten) if cited else None
            if near and cited:
                _PLACES[key] = (cited[0] + near[0], cited[0] + near[1])
            else:
                _PLACES[key] = find_quote(self.text, quote, lambda _text: self._flat)
        return _PLACES[key]


def _coded(text: str) -> list[tuple[int, int]]:
    """The code blocks of `text`, as line numbers, end exclusive."""
    return [(a, b) for kind, a, b in run_spans(text) if kind == "code"] if "```" in text or "~~~" in text else []


def _levels(markdown: str) -> list[tuple[str, int]]:
    """(words, level) of each heading line outside a code block."""
    lines = markdown.split("\n")
    for first, end in _coded(markdown):
        lines[first:end] = [""] * (end - first)
    return [(m.group(2).strip(), len(m.group(1))) for line in lines if line[:1] == "#" and (m := _MARKDOWN.match(line))]


def headed(segments: Sequence[Any], markdown: str = "") -> Headed:
    """The stored segments of a source as one text. They keep a heading apart from its text and without its level, which
    is read from `markdown`, the text they were cut from. Without it every heading has the same level."""
    levels = iter(_levels(markdown))
    parts: list[str] = []
    marked: list[tuple[int, int, int]] = []
    code: list[tuple[int, int]] = []
    places: dict[str, tuple[int, int]] = {}
    size, last = 0, None

    def add(part: str) -> int:
        nonlocal size
        at = size
        parts.append(part)
        size += len(part) + 2
        return at

    for segment in segments:
        heading, text = _field(segment, "heading"), str(_field(segment, "text") or "").strip()
        if heading and heading != last:
            at = add(f"## {heading}")
            level = next((level for words, level in levels if words == heading), 1)
            marked.append((at, at + len(heading) + 3, level))
        last = heading
        if text and text != heading:
            at = add(text)
            places[str(_field(segment, "id"))] = (at, at + len(text))
            if _field(segment, "page") is None and (blocks := _coded(text)):  # PDF text has no code blocks
                lines = list(accumulate((len(line) + 1 for line in text.split("\n")), initial=at))
                code += [(lines[first], lines[end] - 1) for first, end in blocks]
    return Headed("\n\n".join(parts), tuple(marked), tuple(code), places)


def headed_markdown(text: str) -> Headed:
    """`text` as the Library would keep it."""
    from sai.knowledge.ingestion.normalize import normalize_text
    from sai.knowledge.ingestion.segment import segment_text

    kept = normalize_text(text)
    return headed(segment_text(kept, source_ref=""), kept)


def _indent(row: str) -> int:
    return len(row) - len(row.lstrip(" \t"))


def _rows_above(text: str, line: int, low: int) -> Iterator[tuple[int, str]]:
    """(start, line) of each line above the one that starts at `line`, nearest first."""
    reach = max(low, line - _LIST_REACH)
    while line > reach:
        start = max(low, text.rfind("\n", low, line - 1) + 1)
        yield start, text[start : line - 1].rstrip()
        line = start


def _above(text: str, line: int, low: int) -> list[tuple[int, str]]:
    """(start, words) of what the list item or the code block that starts at `line` stands under, outermost first: the
    bullets it is nested in, and the last sentence above the list."""
    out: list[tuple[int, str]] = []
    indent = _indent(text[line : line + _LIST_REACH])
    lead: tuple[int, str] | None = None
    kept: tuple[int, str] | None = None  # `lead` without the indented lines above it: they may belong to another list
    lead_indent, whole = 0, False  # whole: the start of the sentence in `lead` is found
    for start, row in _rows_above(text, line, low):
        if not row:
            if lead:
                break
            continue
        if lead and not (kept or lead_indent) and _indent(row):
            kept = lead
        if item := _ITEM_LINE.match(row):
            rest = f" {lead[1]}" if lead else ""
            if _indent(row) < indent:
                indent = _indent(row)
                out.append((start, row[item.end() :] + rest))
            elif kept or (lead and lead[1].endswith(("：", ":"))):
                lead = kept or lead
                break
            lead, kept, whole = None, None, False  # the lines right under an item are the rest of that item
        elif lead and (whole or _CLOSED.search(row)):
            if not _indent(row):  # an indented line may still belong to a bullet further up
                break
            whole = True
        elif lead or _indent(row) <= indent:
            if row.lstrip().startswith(("|", "#", "```", "~~~")):
                break
            cut = max((m.end() for m in _END.finditer(row) if m.end() < len(row)), default=0)
            lead = (start + cut, f"{row[cut:].strip()} {lead[1]}" if lead else row[cut:].strip())
            whole, lead_indent = cut > 0, _indent(row)
    return [*([lead] if lead else []), *reversed(out)]


def _short(name: str, room: int) -> str:
    """Both ends of a long name: a condition may stand at either."""
    return name if len(name) <= room else f"{name[: room // 2]}…{name[1 - room // 2 :]}"


def _named(names: list[str], room: int) -> str:
    return f"[{' › '.join(_short(name, room) for name in names)}] " if names else ""


def passage(source: Headed, quote: str, segment_id: str | None = None) -> str | None:
    """What a model is shown around `quote`, or None when the quote is not in `source`."""
    found = source.find(quote, segment_id)
    if found is None:
        return None
    at, end = found
    text = source.text
    n = bisect_right([stop for _start, stop, _level in source.marked], at)
    top = source.marked[n - 1][1] if n else 0
    below = next((start for start, _stop, _level in source.marked[n:] if start >= end), len(text))

    low, high = max(top, at - MAX_BEFORE), min(below, end + MAX_AFTER)
    code = [(a, b) for a, b in source.code if a < high and b > low]

    def cuts(first: int, last: int) -> list[int]:
        return [m.end() for m in _END.finditer(text, first, last) if not any(a < m.end() < b for a, b in code)]

    edges = [low, *cuts(low, at)]
    before = [a for a, b in pairwise(edges) if _WORDS.search(text[a:b])]
    start = (before[-2:] or edges[-1:])[0]
    ends = [*cuts(end, high), high]
    own = end if _CLOSED.search(text[at:end]) else ends[0]
    stop = next((e for e in ends if e > own and _WORDS.search(text[own:e])), own)
    left = "…" if start == low > top else ""
    right = "…" if stop == high < below else ""

    line = next((a for a, b in code if a <= at < b), text.rfind("\n", 0, at) + 1)
    listed = any(a == line for a, _b in code) or _ITEM_LINE.match(text[line : line + _LIST_REACH])
    lead = [name for place, name in (_above(text, line, top) if listed else []) if place < start]
    heading_ends, chains = source._outline
    under = bisect_right(heading_ends, at)
    titles = [_MARKS.sub("", text[a:b]).strip() for a, b in (chains[under - 1] if under else ()) if a < start]
    room = min(MAX_HEADING, MAX_NAMES // max(1, len(titles) + len(lead)))
    return _named(titles, room) + _named(lead, room) + left + text[start:stop].strip() + right


__all__ = ["MAX_AFTER", "MAX_BEFORE", "MAX_HEADING", "MAX_NAMES", "Headed", "headed", "headed_markdown", "passage"]
