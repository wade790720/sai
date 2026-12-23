"""The body of a handbook as ordered passages, and the sentences of the sources each passage quotes.

The model writes the body without any citation. Afterwards a second call names, for each passage, the sentences it rests
on. This module decides what of that may be kept: a quote counts only when it stands character for character in one
stored segment of the source it names, as whole sentences with their end marks. A near match and a piece of a sentence
are refused, never repaired.

What this proves: the named source holds these whole sentences. It says nothing about whether the passage follows from
them, and no rule on characters can: a whole sentence can be a question, an example or an item of a list of mistakes.
So a quote carries its context and the line that introduces it, and the reader judges.

Whether a line goes on with the sentence above it is judged from its shape. A wrapped line that looks like a list item,
a heading or a table row counts as a new start, so there a stored quote can be the first or the second half of a
sentence. Only the opened original is sure to show the other half.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator
from typing import Any

from sai.cognition.grounding import MAX_QUOTE_CHARS, figures, framing
from sai.runtime.understand import _field

SOURCE, PERSON = "source", "person"
#: What a passage is marked with: it quotes a source, it quotes the person, Sai wrote it or some of it, nobody checked.
QUOTES, SAI, UNCHECKED = {SOURCE: "quotes_source", PERSON: "quotes_person"}, "sai", "unchecked"
COVERS = ("all", "part", "none")
#: Passages that state nothing of their own: Sai's own arrangement.
STRUCTURE = frozenset({"heading", "rule", "table_head"})
MAX_QUOTES = 6
#: The least a quote must say (`weight`).
MIN_QUOTE_WEIGHT = 6
#: What `runs` counts as copied: a CJK character weighs 3, a word 4.
COPIED_WEIGHT = 24
_WORD = re.compile(r"[\u3400-\u9fff]|\d+(?:[.,]\d+)*|[^\W\d_\u3400-\u9fff]+")

_FENCE = re.compile(r"\s*(```|~~~)")
_KINDS = (
    ("heading", re.compile(r"\s{0,3}#{1,6}\s+\S")),
    ("rule", re.compile(r"\s{0,3}([-*_])(?:\s*\1){2,}\s*$")),
    ("table", re.compile(r"\s*\|")),
    ("quote", re.compile(r"\s*>")),
    ("list", re.compile(r"\s*(?:[-*+]|\d+[.)])\s+\S")),
)
_TABLE_LINE = re.compile(r"\s*\|?(?:\s*:?-+:?\s*\|)+\s*(?::?-+:?\s*)?$")
_LIST_NUMBER = re.compile(r"^\s*(?:#{1,6}\s*)?\d+[.)、](?!\d)", re.MULTILINE)
_DIGITS = {**{ch: n for n, ch in enumerate("零一二三四五六七八九")}, "〇": 0, "兩": 2, "两": 2}
_UNITS = {"十": 10, "百": 100, "千": 1_000, "萬": 10_000, "万": 10_000, "億": 100_000_000, "亿": 100_000_000}
_FIGURE = "0123456789" + "".join([*_DIGITS, *_UNITS])
_NUMERALS = re.compile(f"[{''.join([*_DIGITS, *_UNITS])}]+")
_PLACE = re.compile(r"第\s*\d+(?:[.,]\d+)*")
#: After a numeral these make it a quantity: time, money, share and size, and with 2 or more also a count of things.
_SIZE = re.compile(
    r"\s*[多餘幾]?(?:分之|個半?[月年小鐘星禮]|[年月天日週周歲季元塊倍成折坪]|小時|分鐘|秒|美元|公[斤里尺分克噸]|[%％])"
)
_COUNT = re.compile(r"\s*[多餘幾]?[個大位人名次件家間場頁步項點種類句字份組層級樓期張本台輛筆通封條章回遍段篇杯]")
#: A citation mark a model adds on its own: [3], [S1, S2], 【4†source】. The body carries none. Inline code comes
#: first and is kept: an index in it is no citation.
_MARK = re.compile(
    r"(?P<code>(?P<ticks>`+)(?!`).*?(?<!`)(?P=ticks)(?!`))"
    r"|[ \t]*(?:\[\^?S?\d+(?:\s*[,、–-]\s*S?\d+)*\](?![(:\[])|【\d[^】\n]*†[^】\n]*】)"
)
#: The marks that end a sentence, and those around one that carry no words. A semicolon, a tab and a table bar end none.
_ENDS, _OPENERS, _CLOSERS, _MARKUP = (
    "。！？!?.",
    "「『（(《〈【[“‘\"'",
    "」』）)》〉】]”’\"'",
    "*_`~#>•·●■◆-+ \u3000\u00a0\u2009\u200a\u202f",
)
#: The end marks after a quote: not the ! of a picture, and after a blank line only a question or exclamation mark that
#: stands alone.
_END_MARKS = re.compile(
    rf"([{re.escape(_MARKUP + _CLOSERS)}]*)(?:[。！？?.]|!(?!\[))+|\s+[！？!?]+(?=[^\S\n]*$)", re.MULTILINE
)
#: A line break a sentence may run over, and what begins a line of its own.
_BREAK = r"(?:[^\S\n]*\n[^\S\n]*)?"
_ITEM = re.compile(
    r"\s*(?:[-*+](?=\s)|[•·●■◆|]|#(?=[#\s])|\d+[.)、](?!\d)|[①-⑳]|[（(]?[一二三四五六七八九十]+[)）、](?![一二三四五六七八九十]))"
)
_LABEL = re.compile(r"\s*(?:[（(]?[\d一二三四五六七八九十]+[)）.、]|[①-⑳])\s*")
_FIRST = re.compile(r"\s*[（(]?(?:1|一|①)(?![\d一二三四五六七八九十])")
#: A line that is one remark in brackets: （答案：…）.
_ASIDE = re.compile(r"\s*[（(](?:[^（()）]|[（(][^（()）]*[）)])*[）)]\s*")
#: A word before a point that does not end the sentence: one letter (U.S., e.g.), a short number (1.) or a word of this
#: list. shortcut: another abbreviation before a capital letter (Capt. Lee) ends one, add it here when it turns up.
_SHORT = re.compile(
    r"(?<![^\W_])(?:[a-z]|\d{1,2}|mrs?|ms|dr|prof|st|jr|sr|al|no|nos|vs|etc|cf|fig|eq|vol|ch|sec|pp|eds?|approx|est|dept"
    r"|inc|ltd|co|corp|bros|jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec)$",
    re.IGNORECASE,
)
_PAUSE = re.compile("[，。；,;]")
#: The most characters of context served before and after a quote.
MAX_CONTEXT = 400
#: The most parts of a lead_in, each at most MAX_CONTEXT characters: the two outermost and those nearest to the quote.
MAX_LEAD_IN = 10


def _kind(line: str) -> str:
    return next((name for name, pattern in _KINDS if pattern.match(line)), "text")


def clean_body(text: str) -> str:
    """The answer as Markdown: without a code fence around the whole of it, and without citation marks."""
    body = text.strip()
    whole = re.fullmatch(r"```(?:markdown|md)?[ \t]*\n(.*)\n```", body, re.DOTALL)
    if whole and "```" not in whole[1]:
        body = whole[1].strip()
    out, code = [], False
    for line in body.splitlines():
        if _FENCE.match(line):
            code = not code
        out.append(line if code else _MARK.sub(lambda mark: mark["code"] or "", line))
    return "\n".join(out)


def split(body: str) -> list[dict[str, Any]]:
    """[{id, block, kind, text}] in order. A list item and a table row are passages of their own, so one invented row
    is not covered by a quote for the row above it. Passages of one Markdown block share its number."""
    out: list[dict[str, Any]] = []
    fence, fresh, block = "", True, 0
    for line in body.splitlines():
        if fence:
            out[-1]["text"] += "\n" + line
            if line.strip().startswith(fence):
                fence, fresh = "", True
            continue
        if not line.strip():
            fresh = True
            continue
        opened = _FENCE.match(line)
        kind = "code" if opened else _kind(line)
        if fresh or opened or kind in STRUCTURE:
            block += 1
            fresh = True
        if kind == "table" and _TABLE_LINE.match(line) and not fresh:
            out[-1]["text"] += "\n" + line
            out[-1]["kind"] = "table_head"
        elif fresh or kind in ("list", "table"):
            out.append({"id": f"p{len(out) + 1}", "block": block, "kind": kind, "text": line})
        else:
            out[-1]["text"] += "\n" + line
        fence = opened[1] if opened else ""
        fresh = kind in STRUCTURE
    return out


def join(passages: list[dict[str, Any]]) -> str:
    """The body the passages were split from."""
    out = ""
    for before, passage in zip([None, *passages], passages):
        gap = "" if before is None else "\n" if before["block"] == passage["block"] else "\n\n"
        out += gap + passage["text"]
    return out


def _width(line: str) -> int:
    return sum(2 if ord(ch) > 0x2E7F else 1 for ch in line)


def _goes_on(text: str, at: int) -> bool:
    """Whether the sentence before the line break at `at` may go on after it, as in a PDF, a subtitle or a wrapped text.

    Not after an end mark, a colon, a heading or a blank line, nor before an item. Else it may after a page break, after
    a line with a comma or a stop in it, and after a line that is not much shorter than the next. A line all in brackets
    is a remark: it has ended, and the line before it is looked at.
    That last rule is a guess on widths. A title as long as the next line reads as going on, and a true quote is
    refused. A much shorter line reads as ended, and a sentence can be cut there.
    """
    before, rest = text[:at].rstrip(), text[at:].lstrip()
    line = before.rsplit("\n", 1)[-1]
    while _ASIDE.fullmatch(line):
        before = before[: -len(line)].rstrip()
        line = before.rsplit("\n", 1)[-1]
    gap = text[len(before) : len(text) - len(rest)]
    said = before.rstrip(_MARKUP + _CLOSERS)
    if not said or not rest or said[-1] in "：:" or re.match(r"#+\s", line) or "\n\n" in gap or _ITEM.match(rest):
        return False
    if _ends(text, len(said) - 1):
        return False
    return "\f" in gap or bool(_PAUSE.search(line)) or _width(line) >= 0.6 * _width(rest.split("\n", 1)[0])


def _ends(text: str, at: int) -> bool:
    """Whether the character at `at` ends a sentence."""
    if text[at] == "\n":
        return not _goes_on(text, at)
    follows = text[at + 1 : at + 2]
    if text[at] not in _ENDS or (text[at] in ".!?" and follows.isascii() and follows.isalnum()):
        return False
    if text[at] != ".":
        return True
    before = text[max(0, at - 12) : at]
    if follows == "." or before.endswith(".") or _SHORT.search(before):
        return False
    after = text[at + 1 :].lstrip(_CLOSERS + _OPENERS + " \n\f")[:1]
    return not (after.islower() or after in tuple(",;:"))


def _whole(text: str, start: int, end: int) -> bool:
    """Whether text[start:end] runs from the start of a sentence to the end of one.

    A comma, a colon and a space are no boundary: 「不要比較價格，批評別人」 cut at its comma says the opposite, and
    running Chinese has no word breaks a rule could trust. So 「8,000 元」 cannot be cut out of 「38,000 元」, nor
    「是好方法」 out of 「不是好方法」. An opening bracket is looked through: in 「不是『好方法』」 the words before count.
    """
    if start and text[start] in _FIGURE and text[start - 1] in ".,-+、，":
        return False  # 「5 倍」 of 「3.5 倍」, 「四個月」 of 「三、四個月」
    line = text[:start].rsplit("\n", 1)[-1]
    first = _LABEL.fullmatch(line.strip(_MARKUP)) or (_ITEM.match(line) and not line.strip(_MARKUP + "|"))
    before = text[:start].rstrip(_MARKUP + _OPENERS)
    if before and not first and not _ends(text, len(before) - 1):
        return False
    said = text[start:end].rstrip(_MARKUP)
    after = text[end:].lstrip("*_`~")
    closed = (after != "" and after[0] in _CLOSERS) or said[-1] in _CLOSERS
    rest = text[end:].lstrip(_MARKUP + (_CLOSERS if closed else ""))
    if not rest or (not closed and _ends(text, start + len(said) - 1)):
        return True
    return _ends(text, len(text) - len(rest))


def weight(text: str) -> int:
    """How much a text says: a CJK character counts 1, a word or a number 2."""
    return sum(1 if "\u3400" <= word[0] <= "\u9fff" else 2 for word in _WORD.findall(text))


def _look_up(text: str, quote: str, lo: int, hi: int) -> tuple[tuple[int, int] | None, str | None]:
    """((start, end), None) when text[lo:hi] holds the quote as whole sentences, else (None, why not).

    A line break inside a sentence is layout, so a quote may leave it out. A quote that leaves out the end mark of its
    sentence gets it: a question must be seen as one. A finished sentence takes no mark that stands after a space.
    """
    pattern = "".join(
        r"\s+" if ch.isspace() else re.escape(ch) + _BREAK for ch in re.sub(r"\s+", " ", quote)
    ).removesuffix(_BREAK)
    found = [(lo + at.start(), lo + at.start() + len(at[1])) for at in re.finditer(f"(?=({pattern}))", text[lo:hi])]
    for start, end in found:
        if _whole(text, start, end):
            mark = _END_MARKS.match(text, end, hi)
            if mark and not set(_CLOSERS).isdisjoint(mark[1] or ""):  # 「…」？ keeps both of its brackets
                start = max(lo, len(text[:start].rstrip(_OPENERS)))
            elif mark and re.search(r"\s", mark[0]) and _ends(text, len(text[:end].rstrip(_MARKUP)) - 1):
                mark = None
            return (start, mark.end() if mark else end), None
    return None, "cut_out" if found else "not_verbatim"


def _around(text: str, start: int, end: int, lo: int, hi: int) -> str:
    """The stored line or paragraph that holds text[start:end], at most MAX_CONTEXT more on each side."""
    a, b = text.rfind("\n", lo, start) + 1 or lo, text.find("\n", end, hi)
    while a > lo and start - a < MAX_CONTEXT and _goes_on(text, a - 1):
        a = text.rfind("\n", lo, a - 1) + 1 or lo
    while 0 <= b < hi and b - end < MAX_CONTEXT and _goes_on(text, b):
        b = text.find("\n", b + 1, hi)
    return text[max(a, start - MAX_CONTEXT) : min(hi if b < 0 else b, end + MAX_CONTEXT)].strip()


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip())


def _lead_in(text: str, start: int) -> str | None:
    """The stored lines that introduce what stands at `start`, in their order: the heading of the section, the line
    before a list and the items a nested one stands under, the first row of a table, or a line that ends with a colon.

    More lines of an earlier item introduce nothing. Between bullets a line without a colon can be one of those or the
    title of a new list. The code cannot tell, so the line before the first item is given with it.
    """
    at = text.rfind("\n", 0, start) + 1
    pos = text.rfind("\n#", 0, max(0, at - 1)) + 1
    rows: list[tuple[int, str]] = []
    for line in text[pos:at].split("\n"):
        if line.strip():
            rows.append((pos, line))
        pos += len(line) + 1
    heading = rows.pop(0)[1].strip("# ") if rows and rows[0][1].startswith("#") else ""

    def gap(n: int) -> bool:
        return (rows[n + 1][0] if n + 1 < len(rows) else at) - rows[n][0] - len(rows[n][1]) > 1

    under = [False]  # under[n]: whether the lines right above row n belong to an item
    for k, (_begin, line) in enumerate(rows):
        starts = not k or (gap(k - 1) and not _indent(line))
        under.append(bool(_ITEM.match(line)) or (not starts and under[k]))

    def listed(n: int) -> bool:
        """Whether row n may be more of an item above it. A blank line above and a list right below make it a title."""
        if 0 < n < len(rows) and gap(n - 1) and not gap(n) and not _indent(rows[n][1]):
            return rows[n][1].rstrip(_MARKUP + _CLOSERS)[-1:] in ("。", ".")
        return under[n]

    def colon(line: str) -> bool:
        return line.rstrip().rstrip(_MARKUP)[-1:] in ("：", ":")

    own, found, n = text[at : start + 9], [], len(rows) - 1
    if own.lstrip().startswith("|"):
        while n >= 0 and rows[n][1].lstrip().startswith("|") and not gap(n):
            n -= 1
        found = [rows[n + 1][1].strip()] if n + 1 < len(rows) else []
    inside = _ITEM.match(own) or (_indent(own) and listed(len(rows)))
    unsure = taken = False
    for k in range(n, -1, -1):
        begin, line = rows[k]
        item, deeper = _ITEM.match(line), _indent(line) > _indent(own)
        if not inside:
            if not colon(line) and not item and not (gap(k) and line.rstrip(_MARKUP + _CLOSERS)[-1:] in _ENDS):
                continue
            if colon(line):
                found.append(_around(text, begin, begin + len(line), 0, begin + len(line)))
            break
        if item:
            if _indent(line) < _indent(own):
                found.append(line.strip())
                unsure = taken = False
            own = own if deeper else line
        elif taken or (_LABEL.match(own) and not _FIRST.match(own)) or (deeper and listed(k)):
            continue  # it belongs to an item, or it stands between two numbers of one list
        elif not listed(k):
            found.append(_around(text, begin, begin + len(line), 0, begin + len(line)))
            break
        elif colon(line) or _LABEL.match(own):
            found.append(line.strip())
            own, taken = line, True
            if not _indent(line):
                break
        elif not unsure:
            found.append(line.strip())
            unsure = True
    parts = [part[-MAX_CONTEXT:] for part in (heading, *reversed(found)) if part.strip()]
    return "\n".join(parts[:2] + parts[2:][2 - MAX_LEAD_IN :]) or None


def _joined(segments: list[Any]) -> tuple[str, list[tuple[int, int]]]:
    """The segments as one text, each section after its heading, and where each segment stands in it.

    A blank line stands between two segments only when the source has sections. Without them it may be a subtitle file,
    whose sentences run over the breaks, so there a break is a line break. A new page is a form feed.
    """
    parts = [(str(_field(s, "text") or ""), _field(s, "heading"), _field(s, "page")) for s in segments]
    sections = len({heading for _words, heading, _page in parts}) > 1
    text, places, last = "", [], (None, None)
    for words, heading, page in parts:
        if text:
            text += "\n\f\n" if page != last[1] else "\n\n" if sections else "\n"
        if heading and heading not in (last[0], words):
            text += f"# {heading}\n"
        last = (heading, page)
        places.append((len(text), len(text) + len(words)))
        text += words
    return text, places


def find_quote(segments: list[Any], quote: Any) -> tuple[dict[str, Any] | None, str | None]:
    """({segment_id, page, quote, context, lead_in}, None) when one segment holds the quote as whole sentences, else
    (None, why not). The words given back are pieces of the stored text, character for character."""
    words = str(quote or "").strip()
    if len(words) > MAX_QUOTE_CHARS or weight(words) < MIN_QUOTE_WEIGHT:
        return None, "quote_length"
    text, places = _joined(segments)
    reasons = set()
    for segment, (lo, hi) in zip(segments, places):
        held, reason = _look_up(text, words, lo, hi)
        if held is not None:
            start, end = held
            page = _field(segment, "page")
            return {
                "segment_id": _field(segment, "id"),
                "page": page if isinstance(page, int) else None,
                "quote": text[start:end],
                "context": _around(text, start, end, lo, hi),
                "lead_in": _lead_in(text, start),
            }, None
        reasons.add(reason)
    return None, "cut_out" if "cut_out" in reasons else "not_verbatim"


def _value(run: str) -> str:
    """The figure a run of Chinese numerals writes: 十五 is 15, 二〇二六 is 2026, 三萬八千 is 38000."""
    if not any(ch in _UNITS for ch in run):
        return "".join(str(_DIGITS[ch]) for ch in run)
    total = part = digit = 0
    for ch in run:
        if ch in _DIGITS:
            digit = _DIGITS[ch]
        elif _UNITS[ch] == 10_000:
            total, part, digit = total + (part + digit) * 10_000, 0, 0
        elif _UNITS[ch] > 10_000:
            total, part, digit = (total + part + digit) * _UNITS[ch], 0, 0
        else:
            part, digit = part + (digit or 1) * _UNITS[ch], 0
    return str(total + part + digit)


def stated(text: str) -> set[str]:
    """The figures a passage or a quote states: every one in Arabic digits, and a Chinese numeral that gives a quantity.

    A Chinese numeral is a quantity before a unit of time, money, share or size, before a counted thing when it is 2 or
    more (「一個」 is an article), after 「分之」, or when it is written with 十, 百, 千 or 萬 and a digit. The numerals
    of 「一定」, 「十分」 or 「萬一」 are words. A place in an order is a figure of its own: 「第五個」 is no 5.
    """
    body = _LIST_NUMBER.sub("", text)
    places = [figures(place) for place in _PLACE.findall(body)]
    out = figures(_PLACE.sub(" ", body)).union(*({f"第{n}" for n in place} for place in places))
    for match in _NUMERALS.finditer(body):
        run, rest = match[0], body[match.end() :]
        compound = any(ch in _UNITS for ch in run) and any(ch in _DIGITS for ch in run) and run != "萬一"
        counted = _COUNT.match(rest) and run != "一"
        if run in ("萬", "万", "億", "亿") or (run in "百千" and rest.startswith("分之")):
            continue  # the unit of a figure in digits (3 萬), or the base of a percentage
        if compound or counted or _SIZE.match(rest) or body[: match.start()].endswith("分之"):
            out.add(("第" if body[: match.start()].endswith("第") else "") + _value(run))
    return out


def _own_words(answer: str, quote: Any) -> tuple[str | None, str | None]:
    text = str(quote or "").strip()
    if text and text == answer.strip():
        return text, None
    if weight(text) < MIN_QUOTE_WEIGHT:
        return None, "quote_length"
    held, reason = _look_up(answer, text, 0, len(answer))
    return (answer[slice(*held)], None) if held else (None, reason)


def provenance(
    passage: dict[str, Any],
    entry: dict[str, Any] | None,
    sources: dict[str, tuple[str, list[Any]]],
    answers: dict[str, tuple[str, str]],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """(the passage with `marks` and `citations`, every quote check made for it).

    `sources` maps a label of the prompt (S1) to (source id, segments), `answers` (A1) to (question id, text).
    `quotes_source` and `quotes_person` say that the passage has a checked quote, no more. `sai` stands beside them
    unless the match says the quotes cover all of it, every quote it gave was found, every figure of the passage is in
    them, and the passage does not state plainly what a quote gives as a rumour, a question or a condition. A passage
    without `sai` is not proven: that rests on the model's word.
    """
    if passage["kind"] in STRUCTURE:
        return {**passage, "marks": [SAI], "citations": []}, []
    if entry is None:
        return {**passage, "marks": [UNCHECKED], "citations": []}, []
    citations: list[dict[str, Any]] = []
    checks: list[dict[str, Any]] = []
    given = entry["quotes"] if entry["covers"] != "none" else []
    for raw in given[:MAX_QUOTES]:
        label, quote = str(raw.get("source") or "").strip(), raw.get("quote")
        cited: dict[str, Any] | None = None
        reason: str | None = "unknown_source"
        if label in answers:
            question_id, answer = answers[label]
            words, reason = _own_words(answer, quote)
            cited = {"by": PERSON, "question_id": question_id, "quote": words} if words else None
        elif label in sources:
            found, reason = find_quote(sources[label][1], quote)
            cited = {"by": SOURCE, "source_id": sources[label][0], **found} if found else None
        checks.append(
            {
                "passage_id": passage["id"],
                "source_id": sources[label][0] if label in sources else None,
                "quote": str(quote or "")[:MAX_QUOTE_CHARS],
                "ok": cited is not None,
                "reason": reason,
            }
        )
        if cited is not None and cited not in citations:
            citations.append(cited)
    marks = [mark for who, mark in QUOTES.items() if any(c["by"] == who for c in citations)]
    held = "\n".join(c["quote"] for c in citations)
    backed = stated(passage["text"]) <= stated(held)
    flattened = framing(held) and not framing(passage["text"])
    whole = entry["covers"] == "all" and all(c["ok"] for c in checks) and backed and not flattened
    if not (marks and whole):
        marks.append(SAI)
    return {**passage, "marks": marks, "citations": citations}, checks


def spelled(text: str) -> str:
    """The words of a text between single spaces, without its punctuation, markup, width and case."""
    return f" {' '.join(_WORD.findall(unicodedata.normalize('NFKC', text).casefold()))} "


def runs(text: str, least: int = COPIED_WEIGHT) -> Iterator[tuple[str, ...]]:
    """Every run of 8 Chinese characters or 6 words of a text (`least` 24), without its punctuation and markup.

    Two texts that share one have copied words. In the real run every shared run of 8 was copied; 7 and 6 also met
    common phrases (「還有沒有其他」).
    """
    words = spelled(text).split()
    weights = [3 if "\u3400" <= word[0] <= "\u9fff" else 4 for word in words]
    end = held = 0
    for start, weight in enumerate(weights):
        while end < len(words) and held < least:
            held, end = held + weights[end], end + 1
        if held < least:
            return
        yield tuple(words[start:end])
        held -= weight
