"""The part of a source a model is shown around a quote (support.model_prompt).

A condition or a doubt often stands outside the quote's own clause: behind a semicolon, on the line above in PDF text,
in the heading, or in a sentence near by. `passage` gives the heading above the quote in square brackets, up to two
sentences before the quote, its own sentence and the one after it, all from one section. A semicolon and a single line
break end no sentence here. It is at most 2 * MAX_HEADING + MAX_BEFORE + the quote + MAX_AFTER characters; "…" marks a side
that was cut inside a sentence.

The heading is the nearest Markdown heading above the quote, or the line ending in a colon that its list stands under.
In a text without Markdown headings a short line that stands alone is taken for one; it may be part of a sentence, so it
does not stop the sentences before it from being shown.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from functools import lru_cache
from hashlib import sha1
from itertools import pairwise

from sai.cognition.grounding import find_quote

MAX_BEFORE, MAX_AFTER, MAX_HEADING = 600, 300, 120
_ITEM = r"[ \t]*(?:[-*+•·]|\d{1,3}[.)、])[ \t]*(?=\S)"
_END = re.compile(rf"[。！？!?]+[」』”’）)\"']*|\.(?=\s)|\n\s*\n|\n(?={_ITEM})")
_CLOSED = re.compile(r"[。！？!?.][」』”’）)\"'\s]*\Z")
_WORDS = re.compile(r"[^\W\d_]{2}")
_HEADING = re.compile(r"^#{1,6}[ \t]+(\S.*)$", re.MULTILINE)
_ALONE = re.compile(r"(?:\A|(?<=\n\n)|(?<=[。！？!?.]\n))(?![-*+•·|>\d])([^\n。！？!?.，,、；;：:]{2,30})(?=\n)")
_LIST_ABOVE = re.compile(rf"(?:\A|\n)([^\n]*[：:])[ \t]*\n(?:\s*\n)?(?:{_ITEM}[^\n]*\n\s*)*\Z")
#: How far above a list item its lead line is looked for.
_LIST_REACH = 2000
#: The passages already read, by the text's digest and the quote. A quote with other punctuation takes about 50 ms to find
#: in 100,000 characters, and a region check looks every quote up again before each call.
_SEEN: dict[tuple[bytes, str], tuple[str | None]] = {}
_MOST_SEEN = 4096


@lru_cache(maxsize=4)  # many quotes of one long source are looked up in a row
def _headings(text: str) -> tuple[bool, tuple[tuple[int, int, str], ...]]:
    """Whether the text marks its headings, and (start, end, words) of each, in order."""
    marked = bool(_HEADING.search(text))
    found = (_HEADING if marked else _ALONE).finditer(text)
    return marked, tuple((m.start(), m.end(), m.group(1).strip()) for m in found)


@lru_cache(maxsize=8)
def _digest(text: str) -> bytes:
    return sha1(text.encode("utf-8", "surrogatepass"), usedforsecurity=False).digest()


def _lead(text: str, line: int, low: int) -> str:
    """The line ending in a colon above the list whose item starts at `line`."""
    found = re.match(_ITEM, text[line : line + 20]) and _LIST_ABOVE.search(text[max(low, line - _LIST_REACH) : line])
    return found.group(1).strip() if found else ""


def passage(text: str, quote: str) -> str | None:
    """What a model is shown around `quote`, or None when the quote is not in `text`."""
    key = (_digest(text), quote)
    if (seen := _SEEN.get(key)) is None:
        if len(_SEEN) >= _MOST_SEEN:
            _SEEN.clear()
        seen = _SEEN[key] = (_read(text, quote),)
    return seen[0]


def _read(text: str, quote: str) -> str | None:
    found = find_quote(text, quote)
    if found is None:
        return None
    at, end = found
    marked, headings = _headings(text)
    n = bisect_right([stop for _start, stop, _words in headings], at)
    title = headings[n - 1][2] if n else ""
    top = headings[n - 1][1] if n and marked else 0
    below = next((start for start, _stop, _words in headings[n:] if marked and start >= end), len(text))

    low, high = max(top, at - MAX_BEFORE), min(below, end + MAX_AFTER)
    cuts = [low, *(m.end() for m in _END.finditer(text, low, at))]
    before = [a for a, b in pairwise(cuts) if _WORDS.search(text[a:b])]
    start = (before[-2:] or cuts[-1:])[0]
    ends = [m.end() for m in _END.finditer(text, end, high)] + [high]
    own = end if _CLOSED.search(text[at:end]) else ends[0]
    stop = next((e for e in ends if e > own and _WORDS.search(text[own:e])), own)
    shown = text[start:stop].strip()
    left = "…" if start == low > top else ""
    right = "…" if stop == high < below else ""
    lead = _lead(text, text.rfind("\n", 0, at) + 1, top)
    names = [name[:MAX_HEADING] for name in (title, lead) if name and name not in shown]
    return "".join(f"[{name}] " for name in names) + left + shown + right


__all__ = ["MAX_AFTER", "MAX_BEFORE", "MAX_HEADING", "passage"]
