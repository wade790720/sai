"""LIB-IDEAL-003. Quantities in a claim, for the long-document pipeline only.

`quantities(text)` returns {(unit, value)}. The unit is canonical ("hour" for h, hr, hours, 小時), "ratio"
for 1:2:2, "date" for 2024-10-29 or 2024年10月29日, "%" for percentages and 三成, or "" for a bare number.
A range 12-18 is one value "12-18". A sign is kept: -5 °C is not 5 °C.

The rules are kept simple on purpose:
- Digits are always numbers.
- A Chinese numeral is a number only when a unit from UNITS follows it directly (十二小時, 三成, 兩杯,
  一個半小時). So 一般, 一些, 之一, 十分重要, 千萬不要, 三明治 and 週二需要 hold no number.
- An English number word is a number; "one" only when a unit follows it ("one hour"), so "one of" and
  "no one" hold none.
- A ratio needs digits on both sides of an ASCII ":" or 比, with nothing between. A full-width "：" is a
  label, never a ratio (週二：4 × 400 m).
- Counts are read broadly (fail safe, round 6): a Chinese numeral, or digits written right before a Han
  character, followed by any Han character is a count keyed by that character (三張, 3張, 六位), and an
  English number word followed by a noun is a count keyed by the singular noun (three pages). The few
  words where a numeral is not a count are in STOP_WORDS and STOP_BEFORE. A false count can only stop a
  merge or fail a citation, which is the safe direction.
Whole numbers are matched with their unit, never as a digit inside another number. The shared
grounding.figures is not changed; other callers keep its digit rule.
"""

from __future__ import annotations

import re
import unicodedata

#: Every unit this module knows, in one place: canonical unit -> spellings. Chinese numerals count
#: only before one of these (or 個 + one of these). Counted units (杯, 次, 份 …) are listed under COUNTED.
UNITS = {
    "second": ("s", "sec", "secs", "second", "seconds", "秒", "秒鐘"),
    "minute": ("min", "mins", "minute", "minutes", "分鐘"),
    "hour": ("h", "hr", "hrs", "hour", "hours", "hourly", "小時", "鐘頭"),
    "day": ("day", "days", "daily", "天", "日"),
    "week": ("wk", "week", "weeks", "weekly", "週", "周", "星期", "禮拜"),
    "month": ("month", "months", "monthly", "月"),
    "year": ("yr", "yrs", "year", "years", "yearly", "年"),
    "%": ("%", "percent", "pct"),
    "times": ("倍", "x", "×", "times"),
    "$": ("$", "usd", "dollar", "dollars", "美元"),
    "twd": ("元", "塊", "圓", "銀圓", "twd", "nt$"),
    "c": ("°c", "℃", "c", "celsius", "度"),
    "f": ("°f", "fahrenheit"),
    "km": ("km", "kilometre", "kilometres", "kilometer", "kilometers", "公里"),
    "m": ("m", "metre", "metres", "meter", "meters", "公尺", "米"),
    "cm": ("cm", "公分"),
    "mm": ("mm", "毫米"),
    "g": ("g", "gram", "grams", "公克", "克"),
    "kg": ("kg", "kilogram", "kilograms", "公斤"),
    "t": ("tonne", "tonnes", "ton", "tons", "公噸", "噸"),
    "l": ("l", "litre", "litres", "liter", "liters", "公升"),
    "ml": ("ml", "millilitre", "millilitres", "milliliter", "milliliters", "毫升"),
    "m3": ("立方公尺", "立方米"),
    "ppm": ("ppm",),
    "micron": ("micron", "microns", "µm", "μm"),
}
#: Counted units. "一次" or "一杯" often reads as "once" or "a cup", so a count of 1 is not required
#: to appear in the source. shortcut: only the counters these documents use; add one when a document needs it.
COUNTED = ("杯", "次", "份", "艘", "座", "名", "人", "個", "批", "趟", "頁", "章", "公頃")
_ALIAS = {a: u for u, aliases in UNITS.items() for a in aliases}
_ALIAS.update({c: c for c in COUNTED})
_ALIAS["成"] = "%"  # 三成 is 30 %
_CJK = sorted((a for a in _ALIAS if not a.isascii()), key=len, reverse=True)
_CJK_ALT = "|".join(re.escape(a) for a in _CJK)
_LATIN = sorted((a for a in _ALIAS if a.isascii() and a.isalpha()), key=len, reverse=True)
_LATIN_ALT = "|".join(re.escape(a) for a in _LATIN)

#: Where a numeral is not a count. A numeral right after one of STOP_BEFORE is an ordinal, a weekday or
#: part of a word (第一, 之一, 統一, 唯一, 週二, 星期三, 同一, 單一, 專一, 不一定). STOP_WORDS start with a numeral.
STOP_BEFORE = "第之統唯週周期拜同單專不"
STOP_WORDS = ("一般", "一些", "一定", "一直", "一致", "一起", "十分", "千萬", "萬一", "一樣", "三明治", "一下",
              "一切", "一旦", "一同", "一再", "一律", "一向", "一點", "一味", "一番", "一邊", "一面", "一來",
              "一併", "一概", "一貫", "一齊", "一時", "一共", "一生", "一路", "一一")
#: English words after a number word that are not the thing counted ("one of", "two to three").
EN_STOP = frozenset("""of to and or the a an in on at by for from with per than more less is are was were be been
being it its that this these those who which as if not no nor but out up down off over under into onto so too
very also only just each every either neither both all any some such then there here when where while""".split())
_EN_ONE_STOP = re.compile(r"\b(?:no|any|every|each|some|the|this|that|which)\s+$", re.I)

_CN_DIGIT = {"零": 0, "〇": 0, "一": 1, "二": 2, "兩": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7,
             "八": 8, "九": 9}
_CN_SCALE = {"十": 10, "百": 100, "千": 1000}
_CN_CHARS = "零〇一二兩两三四五六七八九十百千萬万"
# A whole Chinese numeral run; what follows it (個, 半, a unit) is checked once, so no backtracking.
_CN_RUN = re.compile(rf"[{_CN_CHARS}]+")
_CN_AFTER = re.compile(rf"(個)?(半)?(?=(?:{_CJK_ALT}))")
_CN_HALF = re.compile(rf"(?<![{_CN_CHARS}\d])半(?:個)?(?=(?:{_CJK_ALT}))")
_CN_PERCENT = re.compile(rf"百分之\s*([{_CN_CHARS}]+|\d+(?:\.\d+)?)")
_CN_DATE = re.compile(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*[日號]")
_ISO_DATE = re.compile(r"(?<![\d.])(\d{4})-(\d{1,2})-(\d{1,2})(?![\d.])")

_EN = {w: n for n, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen "
                                  "fourteen fifteen sixteen seventeen eighteen nineteen".split())}
_EN.update({w: (n + 2) * 10 for n, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split())})
_EN_WORD = "|".join(sorted(list(_EN) + ["hundred", "thousand"], key=len, reverse=True))
_EN_RUN = re.compile(rf"\b(?:{_EN_WORD})(?:(?:[\s-]+(?:and[\s-]+)?)(?:{_EN_WORD}))*\b", re.I)
_EN_HALF = [(re.compile(r"\ban? hour and a half\b", re.I), "1.5 hours"),
            (re.compile(r"\bhalf an hour\b", re.I), "0.5 hour")]

_NUM = r"\d+(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?"
_QTY = re.compile(
    rf"(?P<cur>\$)?(?P<sign>(?<![0-9A-Za-z.])[-−])?(?P<a>{_NUM})"
    rf"(?:(?P<ratio>(?:(?::|比)\d+(?:\.\d+)?)+)|\s*[-–—~～至到]\s*(?P<b>{_NUM}))?"
    rf"(?:\s*-?\s*(?P<unit>{_CJK_ALT}|°\s*[cf]|℃|%|×|(?:{_LATIN_ALT})\b))?",
    re.I)
MAX_TEXT = 200_000  # a claim or a segment; anything longer is cut, so no input can make this slow
_HAN = re.compile(r"[\u4e00-\u9fff]")
_WORD_TOKEN = re.compile(r"[A-Za-z]+(?:-[A-Za-z]+)*")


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


def _en(run: str) -> str:
    words = [w for w in re.split(r"[\s-]+", run.lower()) if w and w != "and"]
    total = current = 0
    for word in words:
        if word in _EN:
            current += _EN[word]
        elif word == "hundred":
            current = (current or 1) * 100
        else:  # thousand
            total += (current or 1) * 1000
            current = 0
    return str(total + current)


def _en_sub(text: str) -> str:
    def repl(m: re.Match) -> str:
        if m.group(0).lower() == "one":
            follows = re.match(rf"\s*-?\s*(?:{_LATIN_ALT})\b", text[m.end():], re.I)
            return "1" if follows else m.group(0)  # "one hour" counts; "one of", "no one" do not
        return _en(m.group(0))
    return _EN_RUN.sub(repl, text)


def to_digits(text: str) -> str:
    """Write the numbers this module accepts as digits; everything else stays."""
    out = (text or "")[:MAX_TEXT].replace("：", " | ")  # a full-width colon is a label, never a ratio
    out = unicodedata.normalize("NFKC", out)
    out = _CN_PERCENT.sub(lambda m: (m.group(1) if m.group(1)[0].isdigit() else str(_cn(m.group(1)))) + "%", out)

    pieces, last = [], 0
    for m in _CN_RUN.finditer(out):
        after = _CN_AFTER.match(out, m.end())
        if after is None or (m.start() and out[m.start() - 1] in STOP_BEFORE):
            continue  # no unit right after it (一般, 之一, 十分重要, 三明治), or an ordinal (第一次)
        value = _cn(m.group(0)) + (0.5 if after.group(2) else 0)
        pieces += [out[last:m.start()], f"{value:g}" if isinstance(value, float) else str(value)]
        last = after.end()  # 個 and 半 are read; the unit stays
    out = "".join(pieces) + out[last:]
    out = re.sub(r"(\d)\s*個\s*半(?=(?:" + _CJK_ALT + "))", lambda m: f"{m.group(1)}.5", out)  # 1個半小時
    out = _CN_HALF.sub("0.5", out)
    for pattern, replacement in _EN_HALF:
        out = pattern.sub(replacement, out)
    return _en_sub(out)


def _value(raw: str) -> str:
    raw = raw.replace(",", "")
    if "." in raw:
        raw = raw.rstrip("0").rstrip(".") or "0"
    return raw


def _singular(word: str) -> str:
    word = word.lower()
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    if word.endswith("s") and not word.endswith("ss") and len(word) > 3:
        return word[:-1]
    return word


def _broad_counts(text: str, digits: str) -> set[tuple[str, str]]:
    """Counts outside UNITS: Chinese numerals before any Han character, English number words before a noun."""
    found: set[tuple[str, str]] = set()
    for m in _CN_RUN.finditer(digits):
        start, end = m.start(), m.end()
        if start and digits[start - 1] in STOP_BEFORE:
            continue
        if any(digits.startswith(w, start) for w in STOP_WORDS) or m.group(0) in STOP_WORDS:
            continue
        nxt = digits[end] if end < len(digits) else ""
        if nxt and _HAN.match(nxt):
            found.add((nxt, str(_cn(m.group(0)))))
    plain = unicodedata.normalize("NFKC", (text or "")[:MAX_TEXT])
    # One pass over the words (no regex backtracking): a run of number words, then the next word.
    tokens = list(_WORD_TOKEN.finditer(plain))

    def is_number(tok: str) -> bool:
        return all(part in _EN or part in ("hundred", "thousand") for part in tok.lower().split("-"))

    i = 0
    while i < len(tokens):
        if not is_number(tokens[i].group(0)):
            i += 1
            continue
        j = i + 1
        while j < len(tokens) and (is_number(tokens[j].group(0)) or (
                tokens[j].group(0).lower() == "and" and j + 1 < len(tokens) and is_number(tokens[j + 1].group(0)))):
            j += 1
        run = plain[tokens[i].start():tokens[j - 1].end()]
        if j < len(tokens) and not plain[tokens[j - 1].end():tokens[j].start()].strip():
            noun = tokens[j].group(0).lower()
            one_stop = run.lower() == "one" and _EN_ONE_STOP.search(plain[:tokens[i].start()])
            if noun not in EN_STOP and noun not in _ALIAS and not one_stop:
                found.add((_singular(noun), _en(run)))  # no one, any one, the one: not a count
        i = j
    return found


def quantities(text: str, *, broad: bool = True) -> set[tuple[str, str]]:
    """(unit, value) pairs. broad=True also reads counts outside UNITS (see the module docstring)."""
    found: set[tuple[str, str]] = set()
    digits = to_digits(text)
    broad_found = _broad_counts(text, digits) if broad else set()

    def date(m: re.Match) -> str:
        found.add(("date", f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"))
        return " "

    digits = _ISO_DATE.sub(date, _CN_DATE.sub(date, digits))
    for m in _QTY.finditer(digits):
        sign = "-" if m.group("sign") else ""
        if m.group("ratio"):
            found.add(("ratio", _value(m.group("a")) + m.group("ratio").replace("比", ":")))
            continue
        value = sign + _value(m.group("a")) + (f"-{_value(m.group('b'))}" if m.group("b") else "")
        unit = _ALIAS.get(re.sub(r"\s+", "", (m.group("unit") or "").lower()), "")
        if unit == "%" and m.group("unit") == "成":
            value = f"{float(value) * 10:g}" if "-" not in value[1:] else value
        if not unit and m.group("cur"):
            unit = "$"
        if not unit and broad and not m.group("b"):
            nxt = digits[m.end()] if m.end() < len(digits) else ""
            before = digits[m.start() - 1] if m.start() else ""
            if nxt and _HAN.match(nxt) and not (before and before in STOP_BEFORE):
                unit = nxt  # 3張 is the same count as 三張
        found.add((unit, value))
    # A word count replaces the bare number it was also read as (three pages is a count of pages).
    for key, value in broad_found:
        found.discard(("", value))
        found.add((key, value))
    return found


def grouped(text: str, *, bare: bool = False) -> dict[str, set[str]]:
    """Values per unit. A bare number (unit "") is included only when asked."""
    out: dict[str, set[str]] = {}
    for unit, value in quantities(text):
        if unit or bare:
            out.setdefault(unit, set()).add(value)
    return out


def by_unit(text: str) -> dict[str, set[str]]:
    return grouped(text)


def agree(qa: dict[str, set[str]], qb: dict[str, set[str]]) -> bool:
    """No unit carries different values in the two groups."""
    return all(qa[u] == qb[u] for u in qa.keys() & qb.keys())


def numbers_agree(a: str, b: str) -> bool:
    """No unit carries different numbers in the two texts (12 hours and twenty-four hours disagree)."""
    return agree(by_unit(a), by_unit(b))


def missing(item: str, *held_texts: str) -> list[str]:
    """Quantities of `item` that none of `held_texts` holds. It fails toward INSUFFICIENT.

    - A bare number must be a bare number there; it never matches a number under any unit.
    - A measured unit (UNITS) may match a bare number there ("Week 1" and "1 週").
    - A count (COUNTED or a broad key) must be the same count. A count of 1 (一次, one meeting) is not
      required only when the source has no other value for that key: 每週澆水一次 against 三次 fails.
    """
    held: set[tuple[str, str]] = set()
    for text in held_texts:
        held |= quantities(text)
    by_key: dict[str, set[str]] = {}
    for unit, value in held:
        by_key.setdefault(unit, set()).add(value)
    measured = set(UNITS)
    out = []
    for unit, value in sorted(quantities(item)):
        if (unit, value) in held:
            continue
        if unit and unit in measured and ("", value) in held:
            continue
        if unit and unit not in measured and value == "1" and not by_key.get(unit):
            continue
        out.append(f"{value} {unit}".strip())
    return out
