"""LIB-IDEAL-003. Numbers in a claim, for the long-document pipeline only (round 7: one tokenizer).

`tokens(text)` reads every number in a text as (value, key):

- Numbers: ASCII and full-width digits, decimals, thousands commas, a sign; Chinese numerals (兩, 半, 一個半);
  English cardinal and ordinal words (twelve, twenty-four, a dozen, fifth, 3rd); percentages (30%, 百分之三十,
  三成) and fractions (三分之二, two-thirds), normalized to one value.
- Key: the unit or the next word or Han character after the number, through ALIASES (h, hr, hours, 小時 are
  "hour"). An ordinal (第五, fifth, 3rd) keeps an "ordinal:" mark. A number with nothing after it has key "".
  A currency sign before it ($15) is its key.
- A numeral run longer than MAX_RUN characters is one token with value None: it matches nothing.
- Only IDIOMS are skipped: words with no number meaning at all (一般, 一些, 十分 when not 十分鐘 …).

Two rules use it (sai/runtime/understand.py):
- merge: two items merge only when their multisets of values are equal, keys ignored;
- citation: every claim token must be in the quote with the same value and key; otherwise INSUFFICIENT.
Known cost: a paraphrased number (三十分鐘 / half an hour, one / 1 meeting with another next word) fails.
grounding.figures is unchanged for its other callers.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from typing import Optional

MAX_TEXT = 200_000  # a claim or a quote; anything longer is cut
MAX_RUN = 18  # longer numeral runs are value None

#: Unit spellings -> key. Everything else after a number is its own key (a word, singular; or one Han character).
ALIASES = {
    "hour": ("h", "hr", "hrs", "hour", "hours", "hourly", "小時", "鐘頭"),
    "minute": ("min", "mins", "minute", "minutes", "分鐘"),
    "second": ("sec", "secs", "seconds", "秒", "秒鐘"),
    "day": ("day", "days", "daily", "天", "日"),
    "week": ("wk", "week", "weeks", "weekly", "週", "周", "星期", "禮拜"),
    "month": ("month", "months", "monthly", "月", "個月"),
    "year": ("yr", "yrs", "year", "years", "yearly", "年"),
    "%": ("%", "percent", "pct"),
    "c": ("°c", "℃", "celsius", "度"),
    "f": ("°f", "fahrenheit"),
    "km": ("km", "kilometre", "kilometres", "kilometer", "kilometers", "公里"),
    "m": ("m", "metre", "metres", "meter", "meters", "公尺", "米"),
    "cm": ("cm", "公分"),
    "g": ("g", "gram", "grams", "公克", "克"),
    "kg": ("kg", "kilogram", "kilograms", "公斤"),
    "l": ("l", "litre", "litres", "liter", "liters", "公升"),
    "ml": ("ml", "毫升"),
    "times": ("×", "x", "倍", "times"),
}
_ALIAS = {a: k for k, spellings in ALIASES.items() for a in spellings}
_HAN_ALIASES = sorted((a for a in _ALIAS if not a.isascii()), key=len, reverse=True)

#: Words that contain a numeral but have no number meaning at all. 十分 is "very" unless 十分鐘.
IDIOMS = re.compile(r"一般|一些|一定|一直|一致|一起|一樣|萬一|統一|唯一|三明治|十分(?!鐘)")

_CN_DIGIT = {"零": 0, "〇": 0, "一": 1, "二": 2, "兩": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7,
             "八": 8, "九": 9}
_CN_SCALE = {"十": 10, "百": 100, "千": 1000}
_CN_BIG = {"萬": 10_000, "万": 10_000, "億": 100_000_000}
_CN_CHARS = set(_CN_DIGIT) | set(_CN_SCALE) | set(_CN_BIG)

_EN_CARD = {w: n for n, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve "
                                       "thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split())}
_EN_CARD.update({w: (n + 2) * 10 for n, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split())})
_EN_SCALE = {"hundred": 100, "thousand": 1000, "dozen": 12}
_EN_ORD = {w: n + 1 for n, w in enumerate("first second third fourth fifth sixth seventh eighth ninth tenth eleventh "
                                          "twelfth".split())}
_EN_ORD.update({"twentieth": 20, "thirtieth": 30, "hundredth": 100})
_EN_FRACTION = {"half": 2, "halves": 2, "third": 3, "thirds": 3, "quarter": 4, "quarters": 4, "fourth": 4,
                "fourths": 4, "fifth": 5, "fifths": 5}
_WORD = re.compile(r"[A-Za-z]+")
_DIGITS = re.compile(r"\d+(?:,\d{3})*(?:\.\d+)?")


def _value(number: float) -> str:
    text = f"{number:.4f}".rstrip("0").rstrip(".")
    return text if text not in ("-0", "") else "0"


def _cn(run: str) -> Optional[int]:
    if len(run) > MAX_RUN:
        return None
    if not any(ch in _CN_SCALE or ch in _CN_BIG for ch in run):
        return int("".join(str(_CN_DIGIT[ch]) for ch in run))  # 一九八七 is read digit by digit
    total = section = number = 0
    for ch in run:
        if ch in _CN_DIGIT:
            number = _CN_DIGIT[ch]
        elif ch in _CN_SCALE:
            section += (number or 1) * _CN_SCALE[ch]
            number = 0
        else:
            total += (section + number or 1) * _CN_BIG[ch]
            section = number = 0
    return total + section + number


def _after_di(text: str, i: int) -> bool:
    """第 right before position i, with at most three spaces between (第 7 週)."""
    j = i - 1
    while j >= 0 and i - j <= 4 and text[j] in " \t":
        j -= 1
    return j >= 0 and text[j] == "第"


def _singular(word: str) -> str:
    word = word.lower()
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    if word.endswith("s") and not word.endswith("ss") and len(word) > 3:
        return word[:-1]
    return word


def _key_at(text: str, i: int) -> tuple[str, int]:
    """(key, end) of the unit or word right after position i; ("", i) when none."""
    j = i
    spaces = 0
    while j < len(text) and text[j] in " \t" and spaces < 3:
        j += 1
        spaces += 1
    if j < len(text) and text[j] == "-" and j + 1 < len(text) and text[j + 1].isalpha():
        j += 1  # 12-hour
    if j >= len(text):
        return "", i
    ch = text[j]
    if ch in "%×℃":
        return _ALIAS[ch], j + 1
    if ch == "°" and j + 1 < len(text) and text[j + 1] in "cCfF":
        return _ALIAS["°" + text[j + 1].lower()], j + 2
    if "一" <= ch <= "鿿":
        for alias in _HAN_ALIASES:
            if text.startswith(alias, j):
                return _ALIAS[alias], j + len(alias)
        if ch in _CN_CHARS or ch == "半":
            return "", i
        return ch, j + 1
    m = _WORD.match(text, j)
    if m:
        word = m.group(0).lower()
        if word in _EN_CARD or word in _EN_SCALE or word in _EN_ORD:
            return "", i
        return _ALIAS.get(word, _singular(word)), m.end()
    return "", i


def _number_word(word: str) -> bool:
    return word in _EN_CARD or word in _EN_SCALE


def _english(raw: str, m: re.Match) -> Optional[tuple[str, str, int]]:
    """(value, key, end) for an English number phrase starting at word m, else None.

    A phrase is "a dozen", one ordinal word (fifth), or cardinal words joined by a space, a hyphen or
    "and" (twenty-four, one hundred and five). A cardinal joined by a hyphen to a fraction word is a
    fraction (two-thirds). The key is read after the phrase.
    """
    first = m.group(0).lower()
    if first == "a":
        nxt = _WORD.match(raw, m.end() + 1) if raw[m.end():m.end() + 1] == " " else None
        if not (nxt and nxt.group(0).lower() == "dozen"):
            return None
        key, key_end = _key_at(raw, nxt.end())
        return "12", key, max(key_end, nxt.end())
    if first in _EN_ORD:
        key, key_end = _key_at(raw, m.end())
        return _value(_EN_ORD[first]), "ordinal:" + key, max(key_end, m.end())
    if not _number_word(first):
        return None
    words = [m]
    end = m.end()
    while end < len(raw) and raw[end] in " -":
        nxt = _WORD.match(raw, end + 1)
        if not nxt:
            break
        w = nxt.group(0).lower()
        if raw[end] == "-" and w in _EN_FRACTION:
            numerator = _cardinal([x.group(0).lower() for x in words])
            key, key_end = _key_at(raw, nxt.end())
            return _value(numerator / _EN_FRACTION[w]), key, max(key_end, nxt.end())
        if _number_word(w):
            words.append(nxt)
            end = nxt.end()
            continue
        if w == "and" and raw[nxt.end():nxt.end() + 1] == " ":
            after = _WORD.match(raw, nxt.end() + 1)
            if after and _number_word(after.group(0).lower()):
                words.append(after)
                end = after.end()
                continue
        break
    key, key_end = _key_at(raw, end)
    return _value(_cardinal([x.group(0).lower() for x in words])), key, max(key_end, end)


def _cardinal(words: list[str]) -> int:
    total = current = 0
    for w in words:
        if w in _EN_CARD:
            current += _EN_CARD[w]
        elif w == "thousand":
            total += (current or 1) * 1000
            current = 0
        else:  # hundred, dozen
            current = (current or 1) * _EN_SCALE[w]
    return total + current


def tokens(text: str) -> list[tuple[Optional[str], str]]:
    """Every number in `text` as (value, key), in reading order. Linear in the length of the text."""
    raw = unicodedata.normalize("NFKC", (text or "")[:MAX_TEXT])
    raw = IDIOMS.sub(lambda m: "□" * len(m.group(0)), raw)
    out: list[tuple[Optional[str], str]] = []
    i, n = 0, len(raw)
    while i < n:
        ch = raw[i]
        # -- digits --------------------------------------------------------------------
        if ch.isdigit():
            run_end = i
            while run_end < n and raw[run_end].isdigit():
                run_end += 1
            if run_end - i > MAX_RUN:
                out.append((None, ""))
                i = run_end
                continue
            m = _DIGITS.match(raw, i)
            value = float(m.group(0).replace(",", ""))
            start, end = i, m.end()
            if start and raw[start - 1] in "-−" and (start < 2 or not (raw[start - 2].isascii() and raw[start - 2].isalnum())):
                value = -value
            ordinal = _after_di(raw, start)
            suffix = re.match(r"(?:st|nd|rd|th)\b", raw[end:end + 3])
            if suffix:
                ordinal, end = True, end + suffix.end()
            if raw.startswith("分之", end):  # 3分之1
                m2 = _DIGITS.match(raw, end + 2)
                if m2 and value:
                    out.append((_value(float(m2.group(0).replace(",", "")) / value), ""))
                    i = m2.end()
                    continue
            key, end = _key_at(raw, end)
            if key == "" and start and raw[start - 1] == "$":
                key = "$"
            out.append((_value(value), ("ordinal:" + key) if ordinal else key))
            i = end
            continue
        # -- Chinese numerals ----------------------------------------------------------------
        if ch in _CN_CHARS or (ch == "半" and _key_at(raw, i + 1)[0] in ALIASES):
            if raw.startswith("百分之", i):
                j = i + 3
                run_end = j
                while run_end < n and raw[run_end] in _CN_CHARS:
                    run_end += 1
                m = _DIGITS.match(raw, j)
                number = float(m.group(0).replace(",", "")) if m else _cn(raw[j:run_end]) if run_end > j else None
                end = m.end() if m else run_end
                if end > j:
                    out.append((None if number is None else _value(number), "%"))
                    i = end
                    continue
            if ch == "半":
                key, end = _key_at(raw, i + 1)
                out.append(("0.5", key))
                i = end
                continue
            run_end = i
            while run_end < n and raw[run_end] in _CN_CHARS:
                run_end += 1
            number = _cn(raw[i:run_end])
            end = run_end
            if raw.startswith("分之", end):  # 三分之二
                j = end + 2
                k = j
                while k < n and raw[k] in _CN_CHARS:
                    k += 1
                top = _cn(raw[j:k]) if k > j else None
                out.append((None if number in (None, 0) or top is None else _value(top / number), ""))
                i = k
                continue
            if number is not None and raw.startswith("個半", end):
                number, end = number + 0.5, end + 2
            elif number is not None and raw.startswith("半", end) and _key_at(raw, end + 1)[0] in ALIASES:
                number, end = number + 0.5, end + 1
            elif raw.startswith("個", end) and _key_at(raw, end + 1)[0] in ALIASES:
                end += 1  # 兩個小時 is 兩小時
            if raw.startswith("成", end):
                out.append((None if number is None else _value(number * 10), "%"))
                i = end + 1
                continue
            key, end = _key_at(raw, end)
            ordinal = _after_di(raw, i)
            out.append((None if number is None else _value(number), ("ordinal:" + key) if ordinal else key))
            i = max(end, run_end)
            continue
        # -- English words --------------------------------------------------------------------
        if ch.isascii() and ch.isalpha() and (i == 0 or not (raw[i - 1].isascii() and raw[i - 1].isalpha())):
            m = _WORD.match(raw, i)
            token = _english(raw, m)
            if token is None:
                i = m.end()
                continue
            value, key, i = token
            out.append((value, key))
            continue
        i += 1
    return out


# -- the two uses ------------------------------------------------------------------------------------


def values(text: str) -> Optional[Counter]:
    """The multiset of number values; None when a number could not be read (it blocks every merge)."""
    found = tokens(text)
    if any(v is None for v, _k in found):
        return None
    return Counter(v for v, _k in found)


def values_equal(a: str, b: str) -> bool:
    """Two texts may merge only when they hold the same numbers, keys ignored. Any difference blocks it."""
    va, vb = values(a), values(b)
    return va is not None and vb is not None and va == vb


def missing(claim: str, *quotes: str) -> list[str]:
    """Claim numbers the quote does not hold with the same value and the same key. Empty means supported.

    A bare number (key "") matches only a bare number. There is no exception for a count of 1 and no
    match of a unit against a bare number. A value None never matches.
    """
    held = {(v, k) for q in quotes for v, k in tokens(q) if v is not None}
    out = []
    for value, key in tokens(claim):
        if value is None or (value, key) not in held:
            out.append(f"{value} {key}".strip() if value is not None else "unreadable number")
    return out


# -- views used by older callers and tests --------------------------------------------------------------


def quantities(text: str) -> set[tuple[str, Optional[str]]]:
    """{(key, value)}."""
    return {(k, v) for v, k in tokens(text)}


def grouped(text: str, *, bare: bool = False) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for value, key in tokens(text):
        if value is not None and (key or bare):
            out.setdefault(key, set()).add(value)
    return out


def by_unit(text: str) -> dict[str, set[str]]:
    return grouped(text)


def numbers_agree(a: str, b: str) -> bool:
    """The merge rule: the same multiset of numbers."""
    return values_equal(a, b)
