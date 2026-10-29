"""LIB-IDEAL-003. Number spans in a claim, for the long-document pipeline only (round 8).

No number is converted to a value. A text's numbers are compared as the exact text they are written in.

A span is, after NFKC and lowercasing, these parts joined, with the spaces between them removed:

1. an optional sign word right before it: -, −, minus, negative, 負, 零下;
2. an optional currency or symbol right before it: any Unicode currency sign (category Sc), or #;
3. a run of numerals: ASCII digits and 〇零一二兩三四五六七八九十百千萬億半, or English number words
   (one ... ninety, hundred, thousand, dozen, first ... twelfth) joined by - or a space. Numerals are joined
   by . , : / - – ~ 至 到 比 點 分之, and a joiner is kept in the text;
4. an optional symbol right after it: %, ‰, °, or a currency sign;
5. the next ASCII word, or the next single Han character that is not a numeral, if there is one. When that
   Han character is followed by another Han character, the span ends in "+", so 一成 (a tenth) and the 一成
   of 一成不變 are different spans.

Up to three spaces may separate the parts. A span longer than 32 characters is cut to 32 characters plus a
digest of the whole span, so it matches only itself. Every step is one left-to-right pass.

Two rules use it (sai/runtime/understand.py):
- citation: the quote's multiset of spans must contain the claim's (each span as often as in the claim);
- merge: two items may merge only when their multisets of spans are equal (or neither has any).
The cost: a number written another way (三成 / 30%, 2024-10-29 / 2024年10月29日) shows INSUFFICIENT.
"""

from __future__ import annotations

import hashlib
import unicodedata
from collections import Counter
from functools import lru_cache

MAX_SPAN = 32
_NUMERALS = set("0123456789〇零一二兩三四五六七八九十百千萬億半")
_JOINERS = (".", ",", ":", "/", "-", "–", "~", "至", "到", "比", "點", "分之")
_SIGNS = ("negative", "minus", "零下", "-", "−", "負")
_AFTER = {"%", "‰", "°"}
_WORDS = frozenset("""zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen
fifteen sixteen seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety hundred
thousand dozen first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth""".split())


def _is_sc(ch: str) -> bool:
    return unicodedata.category(ch) == "Sc"


def _is_han(ch: str) -> bool:
    return "一" <= ch <= "鿿"


def _skip_spaces(text: str, i: int) -> int:
    j = i
    while j < len(text) and j - i < 3 and text[j] in " \t":
        j += 1
    return j


def _ascii_word(text: str, i: int) -> int:
    """End of the ASCII word starting at i (i when there is none)."""
    j = i
    while j < len(text) and text[j].isascii() and text[j].isalpha():
        j += 1
    return j


def _numeral_run(text: str, i: int) -> int:
    """End of the run of digits and Chinese numerals at i, joiners included (i when there is none)."""
    j = i
    while j < len(text) and text[j] in _NUMERALS:
        j += 1
        if j < len(text) and text[j] not in _NUMERALS:
            for joiner in _JOINERS:
                k = j + len(joiner)
                if text.startswith(joiner, j) and k < len(text) and text[k] in _NUMERALS:
                    j = k
                    break
    return j


def _word_run(text: str, i: int) -> int:
    """End of a run of English number words at i, joined by - or one space (i when there is none)."""
    j, end = i, i
    while True:
        k = _ascii_word(text, j)
        if k == j or text[j:k] not in _WORDS:
            return end
        end = k
        if k < len(text) and text[k] in "- " and _ascii_word(text, k + 1) > k + 1 \
                and text[k + 1:_ascii_word(text, k + 1)] in _WORDS:
            j = k + 1
            continue
        return end


def _cut(span: str) -> str:
    if len(span) <= MAX_SPAN:
        return span
    return span[:MAX_SPAN] + "…" + hashlib.sha1(span.encode("utf-8")).hexdigest()[:12]


def tokens(text: str) -> list[str]:
    """Every number span in `text`, in reading order."""
    raw = unicodedata.normalize("NFKC", text or "").lower()
    out: list[str] = []
    i, n = 0, len(raw)
    while i < n:
        start = i
        parts: list[str] = []
        # 1. a sign word
        for sign in _SIGNS:
            if raw.startswith(sign, i) and not (sign.isalpha() and sign.isascii() and i and raw[i - 1].isalpha()):
                j = _skip_spaces(raw, i + len(sign))
                if j < n and (raw[j] in _NUMERALS or _is_sc(raw[j]) or raw[j] == "#"
                              or _word_run(raw, j) > j):
                    parts.append(sign)
                    i = j
                break
        # 2. a currency sign or #
        if i < n and (_is_sc(raw[i]) or raw[i] == "#"):
            j = _skip_spaces(raw, i + 1)
            if j < n and (raw[j] in _NUMERALS or _word_run(raw, j) > j):
                parts.append(raw[i])
                i = j
        # 3. the numerals
        if i < n and raw[i] in _NUMERALS:
            end = _numeral_run(raw, i)
        elif i < n and raw[i].isascii() and raw[i].isalpha() and (i == 0 or not raw[i - 1].isalpha()):
            end = _word_run(raw, i)
        else:
            end = i
        if end == i:
            if parts:  # a sign or a currency sign with no number: not a span
                i = start + 1
                continue
            # skip a whole ASCII word, else one character
            i = _ascii_word(raw, i) if raw[i].isascii() and raw[i].isalpha() else i + 1
            continue
        parts.append(raw[i:end].replace(" ", ""))
        i = end
        # 4. a symbol after it
        j = _skip_spaces(raw, i)
        if j < n and (raw[j] in _AFTER or _is_sc(raw[j])):
            parts.append(raw[j])
            i = j + 1
        # 5. the next ASCII word or Han character
        j = _skip_spaces(raw, i)
        if j < n and raw[j].isascii() and raw[j].isalpha():
            k = _ascii_word(raw, j)
            parts.append(raw[j:k])
            i = k
        elif j < n and _is_han(raw[j]) and raw[j] not in _NUMERALS:
            parts.append(raw[j] + ("+" if j + 1 < n and _is_han(raw[j + 1]) else ""))
            i = j + 1
        out.append(_cut("".join(parts)))
    return out


@lru_cache(maxsize=8192)
def _spans(text: str) -> tuple[str, ...]:
    """The sorted multiset of spans, cached: a merge loop never reads one text twice."""
    return tuple(sorted(tokens(text)))


def missing(claim: str, *quotes: str) -> list[str]:
    """Claim spans the quotes do not hold as often as the claim does. Empty means supported."""
    held: Counter = Counter()
    for quote in quotes:
        held.update(_spans(quote))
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
