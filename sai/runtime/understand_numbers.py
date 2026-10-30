"""LIB-IDEAL-003. Number spans in a claim, for the long-document pipeline only (round 9).

No number is converted to a value. A text's numbers are compared as the exact text they are written in.

A span is, after NFKC and lowercasing, these parts joined, with the spaces between them removed:

1. an optional sign word right before it: minus, negative, 負, 零下, or - / − when no number comes right
   before the hyphen. Any whitespace up to 8 characters, newlines included, may follow the sign word;
2. an optional currency sign right before it: any Unicode currency sign (category Sc), or #;
3. a run of numerals: ASCII digits and 〇零一二兩三四五六七八九十百千萬億半, joined by . , : / - – ~ 至 到 比 點
   分之 (a joiner is kept; - – ~ may have up to three spaces on each side, so 10 - 20 is one range); or a run of
   English number words (one ... ninety, hundred, thousand, dozen, first ... twelfth) joined by -, a space,
   or "and" when another number word follows ("two hundred and ten");
4. an optional symbol right after it: %, ‰, °, or a currency sign;
5. the tail: the Han characters right after it, up to the next non-Han character or numeral and at most 4
   (3個月 and 3個人參與 differ); or up to 2 ASCII words (5 million dollars and 5 million euros differ).

Up to three spaces may separate the parts. A span longer than 32 characters is cut to 32 characters plus a
digest of the whole span, so it matches only itself. Every step is one left-to-right pass.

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
MAX_HAN_TAIL = 4
MAX_WORD_TAIL = 2
_NUMERALS = set("0123456789〇零一二兩三四五六七八九十百千萬億半")
_JOINERS = (".", ",", ":", "/", "-", "–", "~", "至", "到", "比", "點", "分之")
_SPACED_JOINERS = ("-", "–", "~")
_SIGN_WORDS = ("negative", "minus", "零下", "負")
_HYPHENS = ("-", "−")
_AFTER = {"%", "‰", "°"}
_WORDS = frozenset("""zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen
fifteen sixteen seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety hundred
thousand dozen first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth""".split())


def _is_sc(ch: str) -> bool:
    return unicodedata.category(ch) == "Sc"


def _is_han(ch: str) -> bool:
    return "一" <= ch <= "鿿"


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
    """End of the English number word at i, else i."""
    k = _ascii_word(text, i)
    return k if k > i and text[i:k] in _WORDS and (i == 0 or not text[i - 1].isalpha()) else i


def _numeral_run(text: str, i: int) -> int:
    """End of the run of digits and Chinese numerals at i, joiners included (i when there is none)."""
    j, n = i, len(text)
    while j < n and text[j] in _NUMERALS:
        j += 1
        if j >= n or text[j] in _NUMERALS:
            continue
        for joiner in _JOINERS:
            k = j + len(joiner)
            if text.startswith(joiner, j) and k < n and text[k] in _NUMERALS:
                j = k
                break
        else:  # 10 - 20: a spaced range joiner
            a = _skip_spaces(text, j)
            if a > j and a < n and text[a] in _SPACED_JOINERS:
                b = _skip_spaces(text, a + 1)
                if b < n and text[b] in _NUMERALS:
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
            if text.startswith(" and ", end):
                nxt = _number_word_at(text, end + 5)
                if nxt > end + 5:
                    end = nxt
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
    return j >= 0 and (text[j] in _NUMERALS or (text[j].isascii() and text[j].isalpha()
                                                 and _word_start(text, j) is not None))


def _word_start(text: str, j: int):
    """The English number word that ends at j, if any."""
    k = j
    while k > 0 and text[k - 1].isascii() and text[k - 1].isalpha():
        k -= 1
    return k if text[k:j + 1] in _WORDS else None


def _starts_number(text: str, j: int) -> bool:
    return j < len(text) and (text[j] in _NUMERALS or _is_sc(text[j]) or text[j] == "#" or _word_run(text, j) > j)


def tokens(text: str) -> list[str]:
    """Every number span in `text`, in reading order."""
    return [span for _start, _end, span in _scan(unicodedata.normalize("NFKC", text or "").lower())]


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


def _scan(raw: str) -> list[tuple[int, int, str]]:
    """(start, end, span) of every number span in an already normalized, lowercased text."""
    out: list[tuple[int, int, str]] = []
    i, n = 0, len(raw)
    while i < n:
        start = i
        parts: list[str] = []
        # 1. a sign word (any whitespace up to 8 characters may follow it), or a hyphen with no number before it
        for sign in _SIGN_WORDS:
            if raw.startswith(sign, i) and not (sign.isascii() and i and raw[i - 1].isalpha()):
                j = _skip_spaces(raw, i + len(sign), limit=8, newlines=True)
                if _starts_number(raw, j):
                    parts.append(sign)
                    i = j
                break
        else:
            if raw[i] in _HYPHENS and not _number_before(raw, i):
                j = _skip_spaces(raw, i + 1)
                if _starts_number(raw, j):
                    parts.append(raw[i])
                    i = j
        # 2. a currency sign or #
        if i < n and (_is_sc(raw[i]) or raw[i] == "#"):
            j = _skip_spaces(raw, i + 1)
            if j < n and (raw[j] in _NUMERALS or _word_run(raw, j) > j):
                parts.append(raw[i])
                i = j
        # 3. the numerals
        if i < n and raw[i] in _NUMERALS:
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
        # 5. the tail: Han characters (at most 4), or ASCII words (at most 2)
        j = _skip_spaces(raw, i)
        if j < n and _is_han(raw[j]) and raw[j] not in _NUMERALS:
            k = j
            while k < n and k - j < MAX_HAN_TAIL and _is_han(raw[k]) and raw[k] not in _NUMERALS:
                k += 1
            parts.append(raw[j:k])
            i = k
        elif j < n and raw[j].isascii() and raw[j].isalpha():
            words = 0
            while words < MAX_WORD_TAIL and j < n and raw[j].isascii() and raw[j].isalpha() \
                    and _word_run(raw, j) == j:
                k = _ascii_word(raw, j)
                parts.append(raw[j:k])
                i = k
                words += 1
                j = _skip_spaces(raw, k)
                if j == k:  # a word must be separated by a space from the next one
                    break
        out.append((start, i, _cut("".join(parts))))
    return out


@lru_cache(maxsize=8192)
def _spans(text: str) -> tuple[str, ...]:
    """The sorted multiset of spans, cached: a merge loop never reads one text twice."""
    return tuple(sorted(tokens(text)))


def missing(claim: str, *sources: str) -> list[str]:
    """Claim spans the source texts do not hold as often as the claim does. Empty means supported."""
    held: Counter = Counter()
    for source in sources:
        held.update(_spans(source))
    need = Counter(_spans(claim))
    return [span for span, count in sorted(need.items()) for _ in range(count - held.get(span, 0))]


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
