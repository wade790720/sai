"""LIB-IDEAL-003. Number spans in a claim, for the long-document pipeline only (round 10).

No number is converted to a value. A text's numbers are compared as the exact text they are written in.

A span is, after NFKC and lowercasing, these parts joined, with the spaces between them removed:

1. an optional sign right before it: minus, negative, 負, 零下 (any whitespace up to 8 characters, newlines
   included, may follow), or a dash (any Unicode Pd character, or U+2212) when no number comes right before it;
2. an optional currency sign right before it: any Unicode currency sign (category Sc), or #;
3. a run of numerals: ASCII digits, every character with a Unicode numeric value (〇一二兩十百千萬億, 壹貳參拾佰仟,
   廿卅卌, 两万亿, 兆, ٣, ...) and 半, joined by . , : / ~ 至 到 比 點 分之 or a dash (a joiner is kept; a dash or ~
   may have up to three spaces on each side, so 10 - 20 is one range); or a run of English number words (one ...
   ninety, hundred, thousand, million, billion, trillion, dozen, half, quarter, first ... twelfth, and a / an
   before a scale word) joined by -, a space, "and" before a number word, or "and a half" / "and a quarter";
4. an optional symbol right after it: %, ‰, °, or a currency sign;
5. the tail: the Unicode letters right after it, at most 4 non-ASCII letters (3個月, µg, ドル, 달러) or 2 ASCII words.

Up to three spaces may separate the parts. A span longer than 32 characters is cut to 32 characters plus a
digest of the whole span, so it matches only itself. Every step is one left-to-right pass.

Fail closed: a character with a Unicode numeric value that ends up outside every span is reported by
`stray()`. The citation check marks such an item INSUFFICIENT, and a merge counts the character as a span of
its own text.

Two rules use it (sai/runtime/understand.py):
- citation: the source text the quote covers must hold the claim's spans, each as often as in the claim;
- merge: two items may merge only when their multisets of spans are equal (or neither has any).
The cost: a number written another way (三成 / 30%, 2024-10-29 / 2024年10月29日) shows INSUFFICIENT.
"""

from __future__ import annotations

import hashlib
import unicodedata
from collections import Counter
from functools import lru_cache

MAX_SPAN = 32
MAX_LETTER_TAIL = 4
MAX_WORD_TAIL = 2
#: Numerals read even where Unicode gives no numeric value (两 has none); every other numeric character joins too.
_EXTRA_NUMERALS = set("0123456789半〇零一二兩两三四五六七八九十百千萬万億亿兆壹貳參肆伍陸柒捌玖拾佰仟廿卅卌")
_JOINERS = (".", ",", ":", "/", "~", "至", "到", "比", "點", "分之")
_SIGN_WORDS = ("negative", "minus", "零下", "負")
_AFTER = {"%", "‰", "°"}
_SCALES = frozenset("hundred thousand million billion trillion dozen half quarter".split())
_WORDS = frozenset("""zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen
fifteen sixteen seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety hundred
thousand million billion trillion dozen half quarter first second third fourth fifth sixth seventh eighth ninth
tenth eleventh twelfth""".split())


@lru_cache(maxsize=4096)
def is_numeral(ch: str) -> bool:
    """ASCII digits, 半, and every character with a Unicode numeric value."""
    return ch in _EXTRA_NUMERALS or (not ch.isascii() and unicodedata.numeric(ch, None) is not None)


def _is_dash(ch: str) -> bool:
    return ch == "−" or unicodedata.category(ch) == "Pd"


def _is_sc(ch: str) -> bool:
    return unicodedata.category(ch) == "Sc"


def _is_letter(ch: str) -> bool:
    return unicodedata.category(ch).startswith("L") and not is_numeral(ch)


def _skip_spaces(text: str, i: int, limit: int = 3, newlines: bool = False) -> int:
    j = i
    while j < len(text) and j - i < limit and (text[j].isspace() if newlines else text[j] in " \t"):
        j += 1
    return j


def _ascii_word(text: str, i: int) -> int:
    """End of the ASCII word starting at i (i when there is none)."""
    j = i
    while j < len(text) and text[j].isascii() and text[j].isalpha():
        j += 1
    return j


def _number_word_at(text: str, i: int) -> int:
    """End of the English number word at i (a / an only before a scale word), else i."""
    if i and text[i - 1].isascii() and text[i - 1].isalpha():
        return i
    k = _ascii_word(text, i)
    word = text[i:k]
    if word in _WORDS:
        return k
    if word in ("a", "an") and k < len(text) and text[k] == " ":
        m = _ascii_word(text, k + 1)
        if text[k + 1:m] in _SCALES:
            return m
    return i


def _numeral_run(text: str, i: int) -> int:
    """End of the run of numerals at i, joiners included (i when there is none)."""
    j, n = i, len(text)
    while j < n and is_numeral(text[j]):
        j += 1
        if j >= n or is_numeral(text[j]):
            continue
        if _is_dash(text[j]) and j + 1 < n and is_numeral(text[j + 1]):
            j += 1
            continue
        for joiner in _JOINERS:
            k = j + len(joiner)
            if text.startswith(joiner, j) and k < n and is_numeral(text[k]):
                j = k
                break
        else:  # 10 - 20 or 10 ~ 20: a spaced range joiner
            a = _skip_spaces(text, j)
            if a > j and a < n and (_is_dash(text[a]) or text[a] == "~"):
                b = _skip_spaces(text, a + 1)
                if b < n and is_numeral(text[b]):
                    j = b
    return j


def _word_run(text: str, i: int) -> int:
    """End of a run of English number words at i (i when there is none)."""
    end = _number_word_at(text, i)
    if end == i:
        return i
    while end < len(text):
        if text[end] in "- ":
            nxt = _number_word_at(text, end + 1)
            if nxt > end + 1:
                end = nxt
                continue
            for joiner in (" and a half", " and a quarter"):
                if text.startswith(joiner, end) and not (end + len(joiner) < len(text)
                                                         and text[end + len(joiner)].isalpha()):
                    end += len(joiner)
                    break
            else:
                if text.startswith(" and ", end):
                    nxt = _number_word_at(text, end + 5)
                    if nxt > end + 5:
                        end = nxt
                        continue
                break
            continue
        break
    return end


def _cut(span: str) -> str:
    if len(span) <= MAX_SPAN:
        return span
    return span[:MAX_SPAN] + "…" + hashlib.sha1(span.encode("utf-8")).hexdigest()[:12]


def _number_before(text: str, i: int) -> bool:
    j = i - 1
    while j >= 0 and i - j <= 4 and text[j] in " \t":
        j -= 1
    if j < 0:
        return False
    if is_numeral(text[j]):
        return True
    k = j
    while k > 0 and text[k - 1].isascii() and text[k - 1].isalpha():
        k -= 1
    return text[k:j + 1] in _WORDS


def _starts_number(text: str, j: int) -> bool:
    return j < len(text) and (is_numeral(text[j]) or _is_sc(text[j]) or text[j] == "#" or _word_run(text, j) > j)


def _normalize(text: str) -> str:
    return unicodedata.normalize("NFKC", text or "").lower()


def tokens(text: str) -> list[str]:
    """Every number span in `text`, in reading order."""
    return [span for _start, _end, span in _scan(_normalize(text))]


def stray(text: str) -> list[str]:
    """Characters of the original text with a Unicode numeric value that no span covers.

    Fail closed: such an item is never supported. It is read on the original text, so a numeral whose NFKC form
    holds no numeral (Ⅲ becomes the letters iii) is still caught.
    """
    chars: list[str] = []
    origin: list[int] = []
    source = text or ""
    for index, ch in enumerate(source):
        for c in unicodedata.normalize("NFKC", ch).lower():
            chars.append(c)
            origin.append(index)
    covered = bytearray(len(source))
    for start, end, _span in _scan("".join(chars)):
        for k in range(start, end):
            covered[origin[k]] = 1
    return [ch for index, ch in enumerate(source)
            if not covered[index] and (ch.isdigit() or unicodedata.numeric(ch, None) is not None)]


def spans_in(text: str, start: int, end: int) -> list[str]:
    """The whole spans of `text` that overlap text[start:end] (indices in the original text).

    A span that the range only touches is taken whole, so a quote that starts inside 1,205 or stops inside
    3個人參與 is checked against 1,205 and 3個人參與, never against a piece of them.
    """
    chars: list[str] = []
    origin: list[int] = []
    for index, ch in enumerate(text or ""):
        for c in unicodedata.normalize("NFKC", ch).lower():
            chars.append(c)
            origin.append(index)
    origin.append(len(text or ""))
    return [span for s, e, span in _scan("".join(chars)) if origin[s] < end and origin[e - 1] >= start]


def _tail(raw: str, j: int) -> tuple[str, int]:
    """(tail, end): Unicode letters after a number, at most 4 non-ASCII letters or 2 ASCII words."""
    n = len(raw)
    parts: list[str] = []
    words = letters = 0
    end = j
    while j < n and _is_letter(raw[j]):
        if raw[j].isascii():
            if words == MAX_WORD_TAIL:
                break
            k = _ascii_word(raw, j)
            if _word_run(raw, j) > j and raw[j:k] not in _SCALES:
                break  # a number word starts the next span; a scale word (5 million) stays in the tail
            parts.append(raw[j:k])
            words += 1
            end = j = k
            nxt = _skip_spaces(raw, j)
            if nxt > j and nxt < n and raw[nxt].isascii() and _is_letter(raw[nxt]) and words < MAX_WORD_TAIL:
                j = nxt
            continue
        if letters == MAX_LETTER_TAIL:
            break
        parts.append(raw[j])
        letters += 1
        end = j = j + 1
    return "".join(parts), end


def _scan(raw: str) -> list[tuple[int, int, str]]:
    """(start, end, span) of every number span in an already normalized, lowercased text."""
    out: list[tuple[int, int, str]] = []
    i, n = 0, len(raw)
    while i < n:
        start = i
        parts: list[str] = []
        # 1. a sign word (any whitespace up to 8 characters may follow it), or a dash with no number before it
        for sign in _SIGN_WORDS:
            if raw.startswith(sign, i) and not (sign.isascii() and i and raw[i - 1].isalpha()):
                j = _skip_spaces(raw, i + len(sign), limit=8, newlines=True)
                if _starts_number(raw, j):
                    parts.append(sign)
                    i = j
                break
        else:
            if _is_dash(raw[i]) and not _number_before(raw, i):
                j = _skip_spaces(raw, i + 1)
                if _starts_number(raw, j):
                    parts.append(raw[i])
                    i = j
        # 2. a currency sign or #
        if i < n and (_is_sc(raw[i]) or raw[i] == "#"):
            j = _skip_spaces(raw, i + 1)
            if j < n and (is_numeral(raw[j]) or _word_run(raw, j) > j):
                parts.append(raw[i])
                i = j
        # 3. the numerals
        if i < n and is_numeral(raw[i]):
            end = _numeral_run(raw, i)
        elif i < n and raw[i].isascii() and raw[i].isalpha():
            end = _word_run(raw, i)
        else:
            end = i
        if end == i:
            if parts:  # a sign or a currency sign with no number: not a span
                i = start + 1
                continue
            i = _ascii_word(raw, i) if raw[i].isascii() and raw[i].isalpha() else i + 1
            continue
        parts.append("".join(raw[i:end].split()))
        i = end
        # 4. a symbol after it
        j = _skip_spaces(raw, i)
        if j < n and (raw[j] in _AFTER or _is_sc(raw[j])):
            parts.append(raw[j])
            i = j + 1
        # 5. the tail
        j = _skip_spaces(raw, i)
        tail, tail_end = _tail(raw, j)
        if tail:
            parts.append(tail)
            i = tail_end
        out.append((start, i, _cut("".join(parts))))
    return out


@lru_cache(maxsize=8192)
def _spans(text: str) -> tuple[str, ...]:
    """The sorted multiset of spans plus stray numeric characters, cached: a merge never reads a text twice."""
    return tuple(sorted(tokens(text) + stray(text)))


def missing(claim: str, *sources: str) -> list[str]:
    """Claim spans the source texts do not hold as often as the claim does. Empty means supported.

    A claim with a numeric character no span covers is never supported (fail closed).
    """
    held: Counter = Counter()
    for source in sources:
        held.update(tokens(source))
    need = Counter(tokens(claim))
    out = [span for span, count in sorted(need.items()) for _ in range(count - held.get(span, 0))]
    return out + [f"unread numeral {ch}" for ch in stray(claim)]


def values_equal(a: str, b: str) -> bool:
    """Two texts may merge only when they hold the same number spans (or neither holds any)."""
    return _spans(a) == _spans(b)


def numbers_agree(a: str, b: str) -> bool:
    return values_equal(a, b)


def quantities(text: str) -> set[str]:
    """The set of spans, for messages in older tests."""
    return set(_spans(text))


def grouped(text: str, *, bare: bool = False) -> dict[str, set[str]]:
    """Older tests ask for spans by unit; spans have no separate unit, so every span is its own group."""
    return {span: {span} for span in _spans(text)}
