"""LIB-IDEAL-003. Quantities in a claim, for the long-document pipeline only.

`quantities(text)` returns {(unit, value)}. The unit is canonical ("hour" for h, hr, hours, 小時), "ratio"
for 1:2:2, "%" for percentages, or "" for a bare number. Numbers may be digits, Chinese numerals
(十二, 二十四, 一百零五, 兩, 半) or English words (twelve, twenty-four). A range 12-18 is one value "12-18".

Whole numbers are matched with their unit: "every 2 hours" is (hour, 2), never a digit inside "12 hours".
The shared grounding.figures is not changed; other callers keep its digit rule.
"""

from __future__ import annotations

import re
import unicodedata

_UNITS = {
    "hour": ("h", "hr", "hrs", "hour", "hours", "hourly", "小時", "鐘頭", "個小時"),
    "minute": ("min", "mins", "minute", "minutes", "分鐘", "分"),
    "second": ("sec", "secs", "second", "seconds", "秒"),
    "day": ("day", "days", "daily", "天", "日"),
    "week": ("wk", "week", "weeks", "weekly", "週", "周", "星期"),
    "month": ("month", "months", "monthly", "月", "個月"),
    "year": ("yr", "yrs", "year", "years", "yearly", "年"),
    "%": ("%", "percent", "pct"),
    "c": ("°c", "℃", "c", "celsius"),
    "f": ("°f", "fahrenheit"),
    "km": ("km", "kilometre", "kilometres", "kilometer", "kilometers", "公里"),
    "m": ("m", "metre", "metres", "meter", "meters", "公尺", "米"),
    "cm": ("cm", "公分"),
    "mm": ("mm", "毫米"),
    "g": ("g", "gram", "grams", "公克", "克"),
    "kg": ("kg", "kilogram", "kilograms", "公斤"),
    "l": ("l", "litre", "litres", "liter", "liters", "公升"),
    "ml": ("ml", "millilitre", "millilitres", "milliliter", "milliliters", "毫升"),
    "t": ("tonne", "tonnes", "ton", "tons", "公噸", "噸"),
    "m3": ("立方公尺", "立方米"),
    "ppm": ("ppm",),
    "micron": ("micron", "microns", "µm", "μm"),
}
_ALIAS = {alias: unit for unit, aliases in _UNITS.items() for alias in aliases}
_CJK_UNITS = sorted((a for a in _ALIAS if not a.isascii()), key=len, reverse=True)

_EN = {w: n for n, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen "
                                  "fourteen fifteen sixteen seventeen eighteen nineteen".split())}
_EN.update({w: (n + 2) * 10 for n, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split())})
_EN_SCALE = {"hundred": 100, "thousand": 1000}
_EN_WORD = "|".join(sorted(list(_EN) + list(_EN_SCALE), key=len, reverse=True))
_EN_RUN = re.compile(rf"\b(?:{_EN_WORD})(?:(?:[\s-]+(?:and[\s-]+)?)(?:{_EN_WORD}))*\b", re.I)

_CN_DIGIT = {"零": 0, "〇": 0, "一": 1, "二": 2, "兩": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7,
             "八": 8, "九": 9}
_CN_SCALE = {"十": 10, "百": 100, "千": 1000}
_CN_RUN = re.compile(r"[零〇一二兩两三四五六七八九十百千萬万]+")
_HALF = re.compile(r"半(?=" + "|".join(re.escape(u) for u in _CJK_UNITS) + ")")
_PERCENT_CN = re.compile(r"百分之\s*([零〇一二兩两三四五六七八九十百千萬万]+|\d+(?:\.\d+)?)")

_NUM = r"\d+(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?"
_QTY = re.compile(
    rf"(?P<cur>\$)?(?P<a>{_NUM})"
    rf"(?:(?P<ratio>(?::\d+(?:\.\d+)?)+)|\s*[-–—~～至到]\s*(?P<b>{_NUM}))?"
    r"(?:\s*-?\s*(?P<unit>" + "|".join(re.escape(u) for u in _CJK_UNITS) + r"|°\s*[cf]|℃|%|[a-zµμ]+|[一-鿿]))?",
    re.I)


def _cn(run: str) -> int:
    if not any(ch in run for ch in "十百千萬万"):
        return int("".join(str(_CN_DIGIT[ch]) for ch in run))  # 一九八七 is read digit by digit
    total = section = number = 0
    for ch in run:
        if ch in _CN_DIGIT:
            number = _CN_DIGIT[ch]
        elif ch in _CN_SCALE:
            section += (number or 1) * _CN_SCALE[ch]
            number = 0
        else:  # 萬
            total += (section + number) * 10000
            section = number = 0
    return total + section + number


def _en(run: str) -> int:
    total = current = 0
    for word in re.split(r"[\s-]+", run.lower()):
        if word == "and":
            continue
        if word in _EN:
            current += _EN[word]
        elif word == "hundred":
            current = (current or 1) * 100
        else:  # thousand
            total += (current or 1) * 1000
            current = 0
    return total + current


def to_digits(text: str) -> str:
    """Write Chinese numerals and English number words as digits; everything else stays."""
    out = unicodedata.normalize("NFKC", text or "")
    out = _HALF.sub("0.5", out)
    # 百分之三十 first: its 百 is not a hundred.
    out = _PERCENT_CN.sub(lambda m: (m.group(1) if m.group(1)[0].isdigit() else str(_cn(m.group(1)))) + "%", out)
    out = _CN_RUN.sub(lambda m: str(_cn(m.group(0))), out)
    return _EN_RUN.sub(lambda m: str(_en(m.group(0))), out)


def _value(raw: str) -> str:
    raw = raw.replace(",", "")
    if "." in raw:
        raw = raw.rstrip("0").rstrip(".") or "0"
    return raw


def quantities(text: str) -> set[tuple[str, str]]:
    found: set[tuple[str, str]] = set()
    for m in _QTY.finditer(to_digits(text)):
        if m.group("ratio"):
            found.add(("ratio", _value(m.group("a")) + m.group("ratio")))
            continue
        value = _value(m.group("a")) + (f"-{_value(m.group('b'))}" if m.group("b") else "")
        raw_unit = re.sub(r"\s+", "", (m.group("unit") or "").lower())
        unit = _ALIAS.get(raw_unit)
        if unit is None:
            # An unknown Latin word after a number is not a unit ("12 at"); a CJK counter is (129 艘).
            unit = raw_unit if raw_unit and not raw_unit.isascii() else ""
        if not unit and m.group("cur"):
            unit = "$"
        found.add((unit, value))
    return found


def by_unit(text: str) -> dict[str, set[str]]:
    """Values per real unit; bare numbers are left out."""
    out: dict[str, set[str]] = {}
    for unit, value in quantities(text):
        if unit:
            out.setdefault(unit, set()).add(value)
    return out


def numbers_agree(a: str, b: str) -> bool:
    """No unit carries different numbers in the two texts (12 hours and twenty-four hours disagree)."""
    qa, qb = by_unit(a), by_unit(b)
    return all(qa[u] == qb[u] for u in qa.keys() & qb.keys())


def missing(item: str, *held_texts: str) -> list[str]:
    """Quantities of `item` that none of `held_texts` holds. A bare number may sit under any unit there."""
    held: set[tuple[str, str]] = set()
    for text in held_texts:
        held |= quantities(text)
    values = {v for _u, v in held}
    out = []
    for unit, value in sorted(quantities(item)):
        if (unit, value) in held or ("", value) in held or (not unit and value in values):
            continue
        out.append(f"{value} {unit}".strip())
    return out
