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
import re
import unicodedata
from collections import Counter
from functools import lru_cache

MAX_SPAN = 32
MAX_LETTER_TAIL = 4
MAX_WORD_TAIL = 2
#: Numerals read even where Unicode gives no numeric value (两 has none); every other numeric character joins too.
_EXTRA_NUMERALS = set("0123456789半〇零一二兩两三四五六七八九十百千萬万億亿兆壹貳參肆伍陸柒捌玖拾佰仟廿卅卌")
_JOINERS = (".", ",", ":", "/", "~", "至", "到", "比", "點", "分之", "\u066b", "\u066c", "\u00b7", "\u2027",
            "^-", "^+", "_-", "_+", "^", "_")
_SIGN_WORDS = ("negative", "minus", "零下", "負")
_AFTER = {"%", "‰", "°"}
_SCALES = frozenset("hundred thousand million billion trillion dozen half quarter".split())
_BASE = frozenset("""zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen
fifteen sixteen seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety hundred
thousand million billion trillion dozen""".split())
_WORDS = _BASE | frozenset("""half quarter first second third fourth fifth sixth seventh eighth ninth tenth eleventh
twelfth thirteenth fourteenth fifteenth sixteenth seventeenth eighteenth nineteenth twentieth thirtieth fortieth
fiftieth sixtieth seventieth eightieth ninetieth hundredth thousandth millionth billionth tens dozens hundreds
thousands millions billions trillions once twice thrice halves zeroes zeros fourscore fortnight fortnights
twelvemonth firstly secondly thirdly""".split())
#: Number-word stems of 3 or more letters; a word that holds one and no span covers fails closed.
_STEMS = re.compile("|".join(sorted((w for w in _BASE | {"half", "first", "second", "third", "fifth", "twelf",
                                                          "once", "twice", "thrice", "zero", "dozen", "score"}
                                     if len(w) >= 3), key=len, reverse=True)))
#: Very common words that hold a number-word stem but no number. Measured on the test documents and kept short
#: (see the LIB-IDEAL-003 report); a word is added only when it was seen in text, never blindly.
STEM_ALLOWLIST = frozenset("""often tension content contents attention oneself someone anyone everyone done bone
bones tone tones phone phones money none gone alone stone stones zone zones honest weight weights height heights
network networks listen written attend attended intend intended tend tends extent intent potential
sentence sentences tenant tenants tent tents shorten sooner concept concepts gluten freight backbone extending
inconsistency retention standalone questioned maintenance""".split())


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


#: Superscript and subscript digits and signs: NFKC would glue them to the number (10² to 102), so they are
#: written ^2 and _2 first. ^ and _ are joiners, so 10² is the one span 10^2.
_SUPER = {**{c: "^" + d for c, d in zip("⁰¹²³⁴⁵⁶⁷⁸⁹", "0123456789")}, "⁺": "^+", "⁻": "^-"}
_SUB = {**{c: "_" + d for c, d in zip("₀₁₂₃₄₅₆₇₈₉", "0123456789")}, "₊": "_+", "₋": "_-"}


#: Vulgar fractions: NFKC writes ¼ as 1, U+2044, 4, which reads as two numbers; they are written 1/4 first.
_FRACTIONS = {chr(cp) for cp in list(range(0x00BC, 0x00BF)) + list(range(0x2150, 0x2160))}


def _char(ch: str, previous: str = "") -> str:
    """One character as the reader sees it: superscripts and subscripts marked (a run of them keeps one mark, so
    10⁻³ is 10^-3), vulgar fractions written with /, else NFKC and lowercase."""
    if ch in _SUPER:
        return _SUPER[ch][1:] if previous in _SUPER else _SUPER[ch]
    if ch in _SUB:
        return _SUB[ch][1:] if previous in _SUB else _SUB[ch]
    if ch in _FRACTIONS:
        return unicodedata.normalize("NFKC", ch).replace("\u2044", "/")
    return unicodedata.normalize("NFKC", ch).lower()


#: ASCII Roman numerals (round 13). Case is lost after _char, so they are found in the original text: an uppercase
#: word of 2 or more letters from IVXLCDM that is a valid numeral, or a single I, V or X right after a word that
#: numbers things (Phase I, World War I), so the pronoun I is never read. Each letter is read as the Unicode small
#: Roman numeral of the same value, which is a numeral, so Phase III and Phase II are different spans.
_ROMAN_VALID = re.compile(r"M{0,3}(CM|CD|D?C{0,3})(XC|XL|L?X{0,3})(IX|IV|V?I{0,3})")
_ROMAN_WORD = re.compile(r"(?<![A-Za-z])[IVXLCDM]{2,}(?![A-Za-z])")
_ROMAN_SINGLE = re.compile(r"(?i:\b(?:phase|type|stage|grade|class|chapter|part|section|article|volume|book|act|level"
                           r"|tier|war)(?:e?s)?\s+)([IVX])(?![A-Za-z])")
_ROMAN_CHARS = {"I": "\u2170", "V": "\u2174", "X": "\u2179", "L": "\u217c", "C": "\u217d", "D": "\u217e",
                "M": "\u217f"}


def _roman_letters(text: str) -> dict[int, str]:
    """Index in `text` of each letter of an ASCII Roman numeral, and the numeral character it is read as."""
    found: dict[int, str] = {}
    for m in _ROMAN_WORD.finditer(text):
        if _ROMAN_VALID.fullmatch(m.group()):
            found.update((i, _ROMAN_CHARS[text[i]]) for i in range(m.start(), m.end()))
    for m in _ROMAN_SINGLE.finditer(text):
        found[m.start(1)] = _ROMAN_CHARS[m.group(1)]
    return found


def _normalize(text: str) -> str:
    source = text or ""
    return "".join(_char(ch, source[i - 1] if i else "") for i, ch in enumerate(source))


def _number_stem(word: str) -> bool:
    """An ASCII word that starts with or contains a number-word stem of 3 or more letters (tenths, sixties,
    twentyone, fourscore, firstly). Fail closed: the caller flags it unless a span covers it or it is listed in
    STEM_ALLOWLIST."""
    if word in _WORDS or word in _BASE or _STEMS.search(word):
        return True
    for suffix, add in (("ieths", "y"), ("ieth", "y"), ("ies", "y"), ("ths", ""), ("th", ""), ("fold", ""),
                        ("ish", ""), ("something", ""), ("s", "")):
        if word.endswith(suffix) and len(word) > len(suffix):
            stem = word[: -len(suffix)] + add
            if stem in _BASE or stem in _WORDS:
                return True
    return False


@lru_cache(maxsize=16384)
def _analyse(text: str) -> tuple[tuple[tuple[int, int, str], ...], tuple[str, ...]]:
    """(spans, stray) of one text, read once and cached.

    spans: (first, last) index in the original text and the span. stray: characters with a Unicode numeric value,
    and ASCII words built on a number word, that no span covers (fail closed).
    """
    chars: list[str] = []
    origin: list[int] = []
    source = text or ""
    roman = _roman_letters(source)
    for index, ch in enumerate(source):
        for c in roman.get(index) or _char(ch, source[index - 1] if index else ""):
            chars.append(c)
            origin.append(index)
    raw = "".join(chars)
    found = _scan(raw)
    covered = bytearray(len(raw) + 1)
    for start, end, _span in found:
        covered[start:end] = b"\x01" * (end - start)
    stray_items: list[str] = []
    covered_origin = {origin[k] for k in range(len(raw)) if covered[k]}  # a character is read if any part of it is
    seen_origin: set[int] = set()
    for k, c in enumerate(raw):
        if origin[k] in covered_origin or origin[k] in seen_origin:
            continue
        ch = (text or "")[origin[k]]
        if ch.isdigit() or c.isdigit() or unicodedata.numeric(ch, None) is not None:
            stray_items.append(ch)
            seen_origin.add(origin[k])
    k = 0
    while k < len(raw):
        if raw[k].isascii() and raw[k].isalpha():
            e = _ascii_word(raw, k)
            if not any(covered[k:e]) and _number_stem(raw[k:e]) and raw[k:e] not in STEM_ALLOWLIST:
                stray_items.append(raw[k:e])
            k = e
        else:
            k += 1
    spans = tuple((origin[s0], origin[e0 - 1], span) for s0, e0, span in found)
    return spans, tuple(stray_items)


def tokens(text: str) -> list[str]:
    """Every number span in `text`, in reading order."""
    return [span for _first, _last, span in _analyse(text or "")[0]]


def stray(text: str) -> list[str]:
    """What no span covers but carries a number: a character with a Unicode numeric value (Ⅲ, whose NFKC form is the
    letters iii) or an ASCII word built on a number word (tenths). Fail closed: such an item is never supported."""
    return list(_analyse(text or "")[1])


def spans_in(text: str, start: int, end: int) -> list[str]:
    """The whole spans of `text` that overlap text[start:end] (indices in the original text).

    A span that the range only touches is taken whole, so a quote that starts inside 1,205 or stops inside
    3個人參與 is checked against 1,205 and 3個人參與, never against a piece of them.
    """
    return [span for first, last, span in _analyse(text or "")[0] if first < end and last >= start]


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
        # 2. a superscript or subscript mark with no number before it (s⁻² is s^-2), a currency sign or #
        if i < n and raw[i] in "^_":
            k = i + 2 if i + 1 < n and raw[i + 1] in "+-" else i + 1
            if k < n and is_numeral(raw[k]):
                parts.append(raw[i:k])
                i = k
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
        # 4. a symbol after it, or a superscript or subscript sign with no digit after it (10⁺)
        if raw.startswith(("^+", "^-", "_+", "_-"), i):
            parts.append(raw[i:i + 2])
            i += 2
        j = _skip_spaces(raw, i)
        if j < n and (raw[j] in _AFTER or _is_sc(raw[j])):
            parts.append(raw[j])
            i = j + 1
        # 5. the tail; a dash right between the number and letters joins them (4-week, five-star)
        if i + 1 < n and _is_dash(raw[i]) and _is_letter(raw[i + 1]):
            tail, tail_end = _tail(raw, i + 1)
            if tail:
                parts.append(raw[i] + tail)
                i = tail_end
        else:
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
