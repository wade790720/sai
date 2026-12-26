"""LIB-IDEAL-004. Semantic support of one claim by its cited quote, kept apart from the literal quote label.

    quote_label   (LIB-IDEAL-003, unchanged): the quote is in the cited segment and holds the claim's numbers.
    support_label (this module): ENTAILED | CONTRADICTED | NEUTRAL | UNCHECKED, what the quote says about the claim.

Neither label means "true". ENTAILED means only "a consented model read the quote as saying the claim, and no
local check objected"; it says nothing about the world.

- Local checks run first, with no model. Each one can only lower support, never raise it:
  negation, direction, unit, condition, hedge, numbers. A failed check gives CONTRADICTED or NEUTRAL.
- With no model check the label is UNCHECKED, never ENTAILED.
- A model check runs only under the understand consent (ADR-081), on the consented provider and its model chain
  (ADR-087). Its answer may hold only claim ids and labels; nothing else from it is read or stored.
- The final label is the lowest of the model label and every local result: CONTRADICTED < NEUTRAL < ENTAILED.
  `set_by` names the check (or "model") that set it.
- Contrast exception (LIB-IDEAL-004-CONTRAST-001): when the quote has an "X, not Y" contrast and the claim is
  about X (every claim clause pairs as kind K), a model CONTRADICTED with no firm local failure is treated as
  uncertain NEUTRAL (`set_by` = contrast). Local checks still never raise a label to ENTAILED.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from typing import Any

from sai.runtime import understand_numbers as numbers
from sai.runtime.fence import FENCE_RULE, fence

ENTAILED, CONTRADICTED, NEUTRAL, UNCHECKED = "ENTAILED", "CONTRADICTED", "NEUTRAL", "UNCHECKED"
LABELS = (ENTAILED, CONTRADICTED, NEUTRAL, UNCHECKED)
#: Bump when a check changes; a saved result with another version gets its local checks run again on read.
SUPPORT_VERSION = "support/7"
BASIS = "local_checks_then_consented_model"
_RANK = {CONTRADICTED: 0, NEUTRAL: 1, ENTAILED: 2}
CHECKS = ("negation", "direction", "unit", "condition", "hedge", "numbers")

# Words that hold a negation cue but do not negate: bounds, double negations, the Y of "X rather than Y" /
# "並非 Y 而是 X" / "not Y but X", and A-not-A questions (能不能, 有沒有, whether or not), which ask and deny
# nothing. 現在不在, 功能不能 and 但是不是 have the same shape with a real 不. An A-not-A question never takes 嗎,
# so 不在家嗎？ denies, and a tag question after a comma (不在家，對吧？) still denies. 呢 also ends statements (不在家呢).
_NOT_NEGATION = re.compile(
    r"(?:(?<![一-鿿])|(?<=[我你他她它您咱們底竟]))([一-鿿])[不沒]\1|([一-鿿])[不沒]\2(?=[^，,、：:。！!；;\n嗎]*[？?])|\bwhether or not\b|\bor not\b(?=\s*(?:[?,.;]|$))|不同|不過|不斷|不只|不僅|不但|不錯|不論|不管|不久|不少於|不少|不妨|不超過|不得超過|不到|非常|非但|並非只|"
    r"無論|無疑|毫無疑問|毋庸置疑|未來|未必|無法確定|避免|以免|難免|免疫|不能不|不得不|"
    r"並非[^，。；,;]*?而是|(?:而不是|而非)[^，。；,;]*|"
    r"\bno (?:more|less|fewer) than\b|\bnot (?:more|less|fewer) than\b|\bno later than\b|\bno earlier than\b|"
    r"\bnot only\b|\bno doubt\b|\bwithout (?:a )?doubt\b|\bnever mind\b|\bno matter\b|\bnothing but\b|"
    r"\bnone other than\b|\bcannot be anything but\b|\bnot un\w+|\bnot\s+(?!only\b)[^,.;]*?\bbut\b|"
    r"\b(?:rather than|instead of)\b[^,.;]*",
    re.IGNORECASE,
)
#: 別 is read as "don't" at a clause start or after a pronoun or 千萬, 可, 也, 就, 還, 都, 請 (你別再說了), or before a
#: verb cue (老師別急著給建議). It also builds words (別有, 國家別, 之別, 更別說), so it never decides a firm
#: CONTRADICTED on its own (_unsure_of_bie).
_BIE = (
    r"(?:(?:^|(?<=[\s，,。.；;：:！!？?、「」『』（）()])|(?<=[你您我他她它們請也就還都])|(?<=大家)|(?<=千萬)|(?<=可))"
    r"別(?![人的處名稱墅針具號致離館字有])|"
    r"(?<![特分區個類告識派級差辨鑑鑒性離道送揮惜訣臨久萬有判甄組科國之更餞])"
    r"別(?=再|急|讓|忘|怕|說|把|被|太|去|來|想|管|擔心|動|跟|在|給|用|只))"
)
_BIE_CUE = re.compile(_BIE)
_NEGATION = re.compile(
    r"\b(?:not|no|never|none|nothing|nobody|neither|nor|cannot)\b|n't\b|\bfails? to\b|\bfailed to\b|"
    r"不|沒有|沒|未|無法|勿|毋須|免|" + _BIE,
    re.IGNORECASE,
)
#: Cues that mostly build a word rather than negate the claim: without notice, 無人看守 (unmanned), 無糖, 非洲.
_WEAK_NEGATION = re.compile(r"\bwithout\b|無(?!法)|非", re.IGNORECASE)
#: A clause that only says what X is not ("X, not Y", 「X，不是 Y」, 「並非 Y，而是 X」): it never flips X.
_CONTRAST_CLAUSE = re.compile(
    r"^\s*(?:(?:but\s+)?not\b|never\b|rather than\b|instead of\b|不是|而不是|並非|而非|不從|不用)", re.IGNORECASE
)
_INSTEAD_CLAUSE = re.compile(r"^\s*(?:而是|but rather\b)", re.IGNORECASE)
_INNER_CONTRAST = re.compile(
    r"\b(?:rather than|instead of)\b[^,.;]*|(?:而不是|而非)[^，。；,;]*|並非[^，。；,;]*?(?=而是)|"
    r"\bnot\s+(?!only\b)[^,.;]*?(?=\bbut\b)",
    re.IGNORECASE,
)

_DIRECTIONS = (
    ("half", r"上半年|上半|前半|\bfirst half\b|\bh1\b", r"下半年|下半|後半|\bsecond half\b|\bh2\b"),
    ("change", r"增加|增長|成長|上升|上漲|提高|提升|變多|\bincreas\w*|\brises?\b|\brose\b|\bgrows?\b|\bgrew\b|\bgains?\b",
     r"減少|下降|下跌|降低|減低|變少|\bdecreas\w*|\bdeclin\w*|\bfalls?\b|\bfell\b|\bdrops?\b|\bdropped\b|\bshrinks?\b|\breduc\w*"),
    ("compare", r"多於|高於|大於|超過|以上|更多|更高|\bmore than\b|\bgreater than\b|\bhigher than\b|\babove\b|\bhigher\b|\bmore\b",
     r"少於|低於|小於|不到|以下|更少|更低|只有(?=\s*\d)|僅(?=\s*\d)|\bonly(?=\s+\d)|\bless than\b|\bfewer than\b|\blower than\b|\bbelow\b|\blower\b|\bless\b|\bfewer\b"),
    ("bound", r"至少|最少|不少於|最低|\bat least\b|\bminimum\b|\bno less than\b|\bno fewer than\b",
     r"至多|最多|不超過|不得超過|最高|\bat most\b|\bmaximum\b|\bno more than\b|\bup to\b"),
    ("time", r"之前|以前|事前|\bbefore\b|\bearlier\b|\bprior to\b", r"之後|以後|事後|\bafter\b|\blater\b"),
)
_DIRECTION_RE = tuple((g, re.compile(u, re.IGNORECASE), re.compile(d, re.IGNORECASE)) for g, u, d in _DIRECTIONS)

_CONDITION = re.compile(
    r"\b(?:if|unless|only if|only when|when|whenever|provided that|as long as|in case)\b|"
    r"\bonce(?=\s+(?:it|the|you|they|he|she|we|this|that|your|its|their)\b)|"
    r"如果|假如|若|除非|只要|只有(?=[^，。；,;]*才)|一旦|前提是|的話|才能|才會",
    re.IGNORECASE,
)
_NOT_CONDITION = re.compile(r"\bwhen it comes to\b|\bif you ask me\b|如果你問我的話", re.IGNORECASE)
#: "most" counts part of a group before a noun phrase (most women, in most cases), but it also follows a verb or an
#: ordinal (matters most, the second most populous), so a pair that only it fails is uncertain (_settle). It is not read
#: after an article, a possessive or a form of be (the most famous, its most popular, is most useful) or in "at most".
_MOST = (
    r"(?<!\bthe )(?<!\bat )(?<!\ba )(?<!\bmy )(?<!\bits )(?<!\bour )(?<!\bhis )(?<!\bher )(?<!\byour )(?<!\btheir )"
    r"(?<!'s )(?<!’s )(?<!\bis )(?<!\bare )(?<!\bwas )(?<!\bwere )(?<!\bbe )\bmost(?=\s+[a-z\d])"
)
_HEDGE_EN = (
    r"may|might|could|perhaps|probably|possibly|likely|unlikely|seems?|appears?|suggests?|roughly|"
    r"(?:about|around)(?=\s*[\d$])|approximately|usually|often|sometimes|unclear|uncertain"
)
_HEDGE_ZH = "可能|也許|或許|大概|大約|似乎|好像|看來|推測|通常|往往|有時|不確定|不清楚"
_HEDGE = re.compile(
    rf"\b(?:{_HEDGE_EN}|majority)\b|{_MOST}|大多數|多數(?!決)|大部[分份]|{_HEDGE_ZH}|"
    r"(?<![續合簽預節公條契邀解違履])約(?![會定束談])",
    re.IGNORECASE,
)
#: The hedges before most, majority, 大多數, 多數 and 大部分 joined and 約 stopped counting inside 續約 and 合約. Only
#: a hedge of this list can fail the hedge check firmly (_settle), and claim_guard reads this list: a claim's key does
#: not move with the added words.
_HEDGE_WAS = re.compile(rf"\b(?:{_HEDGE_EN})\b|{_HEDGE_ZH}|約", re.IGNORECASE)

#: A rate's denominator: 5 mg/kg, per week, a day, every day, daily, 每天. "every 12 hours" and 每 12 小時 are a
#: frequency, not a rate: the numbers check reads them.
_PER = re.compile(
    r"(?<=\d)\s*(?:[a-zµ°%]{1,6}\s*)?/\s*([a-z]+|公斤|小時|[天日週周月年人])|\bper\s+([a-z]+)|"
    r"\b(?:a|every)\s+(day|week|month|year|hour)\b|\b(daily|weekly|monthly|yearly|annually|hourly)\b|"
    r"每\s*(公斤|小時|星期|個月|[天日週周月年人])",
    re.IGNORECASE,
)
_PER_GROUPS = {
    "day": "day", "days": "day", "d": "day", "daily": "day", "天": "day", "日": "day",
    "week": "week", "weeks": "week", "wk": "week", "weekly": "week", "週": "week", "周": "week", "星期": "week",
    "month": "month", "months": "month", "mo": "month", "monthly": "month", "月": "month", "個月": "month",
    "year": "year", "years": "year", "yr": "year", "yearly": "year", "annually": "year", "年": "year",
    "hour": "hour", "hours": "hour", "h": "hour", "hr": "hour", "hourly": "hour", "小時": "hour",
    "kg": "kg", "公斤": "kg", "g": "g", "克": "g", "person": "person", "人": "person",
}
UNITS = {
    **{w: "hour" for w in ("h", "hr", "hrs", "hour", "hours", "小時", "鐘頭")},
    **{w: "minute" for w in ("min", "mins", "minute", "minutes", "分鐘")},
    **{w: "second" for w in ("s", "sec", "secs", "second", "seconds", "秒")},
    **{w: "day" for w in ("day", "days", "天", "日")},
    **{w: "week" for w in ("week", "weeks", "週", "周", "星期")},
    **{w: "month" for w in ("month", "months", "個月", "月")},
    **{w: "year" for w in ("year", "years", "年")},
    **{w: "mg" for w in ("mg", "毫克")}, **{w: "g" for w in ("g", "gram", "grams", "克", "公克")},
    **{w: "kg" for w in ("kg", "kilogram", "kilograms", "公斤")},
    **{w: "cm" for w in ("cm", "公分", "釐米")}, **{w: "km" for w in ("km", "公里")}, **{w: "m" for w in ("m", "公尺", "米")},
    **{w: "ml" for w in ("ml", "毫升")}, **{w: "l" for w in ("l", "litre", "litres", "liter", "liters", "公升")},
    **{w: "°c" for w in ("°c", "度")}, "%": "%", "ppm": "ppm",
    **{w: "times" for w in ("times", "次")}, **{w: "stop" for w in ("stop", "stops", "級")},
}
_SENTENCE_END = re.compile(r"[。！？；!?;\n]|\.(?:\s|$)")
_CLAUSE_END = re.compile(r"[，;；：。!?！？\n]|,(?!\d)|(?<!\d):|:(?!\d)|\.(?:\s|$)")  # 30:1 and 1,205 stay whole
_CLAIM_PARTS = re.compile(r"[，;；：。!?！？\n、]|,(?!\d)|\band\b", re.IGNORECASE)
_NUMERAL_PART =set(".,:/~-–—至到比點") | set(" ")


def _strip_bound(text: str) -> str:
    return _NOT_NEGATION.sub(" ", text)


def _negated(text: str) -> bool:
    """An odd number of negation cues: 不是不 reads as no negation."""
    return len(_NEGATION.findall(_strip_bound(text))) % 2 == 1


def _weak(text: str) -> bool:
    return bool(_WEAK_NEGATION.search(_strip_bound(text)))


def _directions(text: str) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for group, up, down in _DIRECTION_RE:
        read = text if group == "bound" else _strip_bound(text)  # 不超過 / no more than are bounds, not comparisons
        found = {side for side, rx in (("up", up), ("down", down)) if rx.search(read)}
        if found:
            out[group] = found
    return out


def _pers(text: str) -> set[str]:
    out = set()
    for m in _PER.finditer(text):
        word = next(g for g in m.groups() if g).lower()
        out.add(_PER_GROUPS.get(word, word))
    return out


def _conditions(text: str) -> list[str]:
    text = _NOT_CONDITION.sub(" ", text)
    return [_CLAUSE_END.split(text[m.end():], maxsplit=1)[0].strip() for m in _CONDITION.finditer(text)]


def _same_script(a: str, b: str) -> bool:
    def han(t: str) -> bool:
        return bool(re.search(r"[一-鿿]", t))
    return han(a) == han(b)


def _content(text: str) -> set[str]:
    from sai.runtime.lexical_bridge import tokenize

    return {t for t in tokenize(text) if not t.isdigit() and (len(t) > 3 or not t.isascii())}


def _parts(text: str) -> tuple[list[str], list[str]]:
    """(kept, contrast) clauses. A contrast clause only says what something is not: a clause after the first that
    starts with not, never, rather than, 不是, 而不是, 並非 ... ("X, not Y"), or a 並非 clause before 而是. The claim
    and the quote are split the same way."""
    parts = [p.strip() for p in _CLAUSE_END.split(text or "") if p.strip()]
    kept: list[str] = []
    contrast: list[str] = []
    for i, part in enumerate(parts):
        is_contrast = (i > 0 and _CONTRAST_CLAUSE.match(part)) or (
            i + 1 < len(parts) and part.startswith("並非") and _INSTEAD_CLAUSE.match(parts[i + 1]))
        (contrast if is_contrast else kept).append(part)
        if not is_contrast:  # the Y inside a clause: light rather than dark, steam instead of dry heat, 而不是 Y
            contrast += [m.group(0) for m in _INNER_CONTRAST.finditer(part)]
    if not kept:
        return parts or [text or ""], []
    return kept, contrast


def _words(text: str) -> set[str]:
    plain = _strip_bound(text)
    return _content(plain) | {"#" + v for v, _u in _quantities(plain) if v}


def _pair(clause: str, kept: list[str], contrast: list[str], same: bool) -> dict[str, Any]:
    """The quote clause one claim clause is about.

    kind Y: the claim clause holds a word or number found only in the quote's contrast clauses (the Y of "X, not Y"),
    so it speaks about Y, which the quote denies. kind K: best is the kept clause with the most shared words, close
    every kept clause with more than half as many (a clause may span two), conditioned is best with a condition
    clause right before it (If ..., ...). With no shared word, or another script, all kept clauses count as one."""
    whole = " , ".join(kept)
    mine = _words(clause)
    if not same or not mine:
        return {"kind": "K", "best": whole, "close": [whole], "conditioned": whole, "frame": 0}
    k_words = set().union(*(_words(p) for p in kept))
    y_words = set().union(*(_content(p) | {"#" + v for v, _u in _quantities(p) if v} for p in contrast)) \
        if contrast else set()
    if mine & y_words - k_words:
        frame = len({w for w in mine & k_words - y_words if not w.startswith("#")})
        return {"kind": "Y", "best": " , ".join(contrast), "close": contrast, "conditioned": "", "frame": frame}
    mine = {w for w in mine if not w.startswith("#")}
    scores = [len({w for w in _words(p) if not w.startswith("#")} & mine) for p in kept]
    top = max(scores) if scores else 0
    if top == 0:
        return {"kind": "K", "best": whole, "close": [whole], "conditioned": whole, "frame": 0}
    at = scores.index(top)
    before = kept[at - 1] if at and _CONDITION.match(_NOT_CONDITION.sub(" ", kept[at - 1]).strip()) else ""
    return {"kind": "K", "best": kept[at], "close": [p for p, s in zip(kept, scores) if s * 2 > top],
            "conditioned": (before + " , " + kept[at]) if before else kept[at], "frame": 0}


def _quantities(text: str, as_words: bool = False) -> list[tuple[str, str | None]]:
    """(number, unit) of every number span: 12 hours -> (12, hour), 攝氏 6 度 -> (6, °c), one third -> (one third, None).

    The number is the span's numerals and joiners; the unit is the next word when it is in UNITS, else None. The 一 of
    一直, 一定, 一些 and 一致 is a number unless `as_words` is set: pairing clauses and the claim guard read it as they
    always did, and only the numbers check reads those words as words."""
    out: list[tuple[str, str | None]] = []
    for first, last, _span in numbers._analyse(text or "", as_words)[0]:
        raw, size = (text or "")[first:].lower(), last - first + 1
        if any(numbers.is_numeral(ch) for ch in raw[:size]):
            i = 0
            while i < size and not numbers.is_numeral(raw[i]):
                i += 1
            j = i
            while j < size and (numbers.is_numeral(raw[j]) or raw[j] in _NUMERAL_PART):
                j += 1
            value, rest = "".join(raw[i:j].split()).rstrip(".,:/~-–—至到比點"), raw[j:]
        else:
            words = raw[:last - first + 1].split()
            value = " ".join(w for w in words if w in numbers._WORDS or w in ("and", "a", "an"))
            rest = raw[len(" ".join(words)):]
        m = re.match(r"\s*(°\s*c|%|[a-zµ]+|[一-鿿]{1,2})", rest)
        token = "".join(m.group(1).split()) if m else ""
        unit = UNITS.get(token) or (UNITS.get(token[:1]) if token and not token.isascii() else None)
        out.append((value, unit))
    return out


#: A clause that opens with a share of something: a fifth of users, half of the budget. Only there is the share the
#: whole amount: the second half of, three and a half of and nearly a fifth of are other amounts, and by a quarter may be
#: three months. A third is no whole percent.
_SHARE = re.compile(
    r"(?:^|(?<=[,;:.]\s))\s*(?:(?:an?|one)[ -](half|quarter|fifth|tenth)|(half))(?=\s+of\s+(?:the\s+)?(?!the\b)([a-z]+))",
    re.IGNORECASE,
)
_PERCENT = {
    "half": "50",
    "quarter": "25",
    "fifth": "20",
    "tenth": "10",
    "二分之一": "50",
    "四分之一": "25",
    "五分之一": "20",
    "十分之一": "10",
    **{f"{n}成": f"{i}0" for i, n in enumerate("一二三四五六七八九", 1)},
    "兩成": "20",
}
#: A share standing as an amount of its own: a fifth, half of at a clause start, 五分之一, 兩成. Not the second half of,
#: 第一成長 or 十二成員.
_SHARE_IN_WORDS = re.compile(
    r"\b(?:an?|one)[ -](half|quarter|fifth|tenth)\b|(?:^|(?<=[,;:.]\s))(half) of\b|([二四五十]分之一)|"
    rf"(?<![{numbers._NUM}第])([一二兩三四五六七八九]成)",
    re.IGNORECASE,
)


def _shares_as(text: str, other: str) -> str:
    """`text` with a share that opens a clause written as the percentage of the same word that opens a clause of `other`:
    a fifth of users -> 20% of users, for "20% of users" and "Of 500 users, 20%". Any other share stays as written."""

    def percent(m: re.Match[str]) -> str:
        value, word = _PERCENT[(m.group(1) or m.group(2)).lower()], m.group(3)
        amount = rf"({value}\s*(?:%|percent\b|per cent\b))"
        same = re.search(
            rf"(?:^|[,;:.]\s)\s*(?:{amount}\s+of\s+(?:the\s+)?{word}\b"
            rf"|of\s+(?:the\s+)?(?:\d[\d,]*\s+)?{word}\s*,\s*{amount}(?!\s+of\b))",
            other,
            re.IGNORECASE,
        )
        return f" {same.group(1) or same.group(2)}" if same else m.group(0)

    return _SHARE.sub(percent, text)


def _digits(value: str) -> set[str]:
    return set(re.findall(r"\d+(?:\.\d+)?", value))


#: A number, its % sign and the word right after it: 2 次輕鬆跑 -> (2, , 輕鬆), 25% needs -> (25, %, needs).
_NUMBER_WORD = re.compile(
    r"(\d+(?:[.,:/]\d+)*)\s*(?:(%)|[A-Za-z°µ]{1,3}\b|[一-鿿](?=[一-鿿]{2}))?\s*"
    r"(?:of\s+)?([A-Za-z]{3,}|[一-鿿]{2})"
)


def _moved(claim: str, quote: str, signs: bool) -> tuple[str, str] | None:
    """A merged number: the quote ties the claim's word to another number, and the claim's number to another word.
    With `signs`, a count and a percentage of one word are no such pair: 20% of users / Of 500 users, 20% renewed."""
    pairs = [(m.group(1), m.group(2), m.group(3).lower()) for m in _NUMBER_WORD.finditer(quote)]
    for m in _NUMBER_WORD.finditer(claim):
        value, sign, word = m.group(1), m.group(2), m.group(3).lower()
        if any(v == value and w == word for v, _s, w in pairs):
            continue
        if any(w == word and (s == sign or not signs) and v != value for v, s, w in pairs) and any(
            v == value and w != word for v, _s, w in pairs
        ):
            return CONTRADICTED, f"the quote ties {word} to another number than {value}"
    return None


def _numbers(claim: str, quote: str, new: bool) -> tuple | None:
    """(label, detail) when a number of the claim is not the quote's, else None. A third item True marks it uncertain.

    Held: the quote has the same number with the same unit, or one side names no known unit. The same number with
    another known unit is NEUTRAL (5 mg / 5 g). Another number with the same unit is CONTRADICTED (12 小時 /
    24 小時), unless the two share a figure (55 度 / 55 到 65 度: a point and a range, NEUTRAL). A numeral the
    span reader could not read is NEUTRAL (fail closed).

    With `new`, 一直, 一定, 一些 and 一致 are words unless the quote gives a reason to count them
    (numbers.uncounted), and another percentage in the quote is only uncertain when the quote also gives the claim's
    percentage as a share in words (20% against a fifth ... 30%): the share may be the amount the claim means."""
    theirs = _quantities(quote, new)
    for ch in numbers.stray(claim, new):
        return NEUTRAL, f"unread numeral {ch}"
    counted = numbers.uncounted(claim, quote) if new else []
    worst: tuple | None = next(((NEUTRAL, f"the quote counts what the claim's {w} may count") for w in counted), None)
    shares = (
        {_PERCENT[next(g for g in m.groups() if g).lower()] for m in _SHARE_IN_WORDS.finditer(quote)} if new else set()
    )
    skip = numbers.forgiven(claim, quote, None, new)
    for span, (value, unit) in zip(numbers.tokens(claim, new), _quantities(claim, new)):
        if skip[span]:
            skip[span] -= 1
            continue
        same = [u for v, u in theirs if v == value]
        if any(u is None or unit is None or u == unit for u in same):
            continue
        if same:
            found: tuple = (NEUTRAL, f"{value} has another unit in the quote: {unit} vs {'/'.join(sorted(set(same)))}")
        elif unit and any(u == unit and not (_digits(v) & _digits(value)) for v, u in theirs):
            if unit != "%" or value not in shares:
                return CONTRADICTED, f"another value for {unit}: {value} {unit}"
            found = (NEUTRAL, f"the quote may give {value}% as a share in words", True)
        else:
            found = (NEUTRAL, f"number not in the quote: {value}{' ' + unit if unit else ''}")
        if worst is None or (len(worst) > 2 and len(found) == 2):  # a firm result outranks an uncertain one
            worst = found
    return worst


def _after_cue(text: str) -> str:
    """The part of a clause from its first negation cue on: what the clause denies."""
    plain = _strip_bound(text)
    m = _NEGATION.search(plain)
    return plain[m.start():] if m else ""


def _settle(after: list[dict[str, Any]], before: Callable[[], list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """The one place that lets through the rules `new` turns on in _checks: a weak cue against a plain denial, shares,
    most and the other added hedges, and the 一 of 一直, 一定, 一些 and 一致. `after` holds the checks with those
    rules, `before()` the checks without.

    No such rule creates a firm verdict. A firm failure in `after` stands only where the older rules give the same
    firm label; otherwise each firm failure becomes an uncertain NEUTRAL, and a model reads the pair. A hand-written
    cue is wrong too often for more: 非得 means must, 本公司 and 該公司 are two companies, the third quarter is no
    share, and 這款飲料含糖 may be cut from a question."""
    if not firm(after):
        return after
    was = before()
    if firm(was) and combine(was)[0] == combine(after)[0]:
        return after
    return [
        {**c, "label": NEUTRAL, "uncertain": True} if c.get("result") == "fail" and not c.get("uncertain") else c
        for c in after
    ]


def _negation(
    clause: str, pair: dict[str, Any], kept: list[str], multi: bool, sibling_agrees: bool, new: bool
) -> tuple[str, str, bool] | None:
    """(label, detail, uncertain) of one claim clause against the quote clause it pairs with, or None.

    sibling_agrees: another clause of the same claim pairs with the same quote clause and has its polarity, so the
    two claim clauses together restate it (Once others have pulled a branch, don't rebase it)."""
    mine = _negated(clause)
    if pair["kind"] == "Y":
        if mine:
            return None
        if pair["frame"] >= 2:
            return CONTRADICTED, "the claim states what the quote says is not so", False
        return NEUTRAL, "the claim states what the quote says is not so", True
    sides = {_negated(p) for p in pair["close"]}
    if sides == {mine}:
        return (NEUTRAL, "only one side has a weak negation cue (without, 無, 非)", True) \
            if _weak(clause) != _weak(pair["best"]) else None
    if len(sides) > 1:
        return NEUTRAL, "the clauses about the claim disagree on negation", True
    if mine and not any(_content(sub) & _content(p) for sub in _CLAIM_PARTS.split(clause) if _negated(sub)
                        for p in pair["close"]):
        return NEUTRAL, "the claim's negated part matches no clause of the quote", True
    if multi and not mine and not any(_content(clause) & _content(_after_cue(p)) for p in pair["close"]):
        return NEUTRAL, "the claim does not touch what the quote denies", True
    if sibling_agrees:
        return NEUTRAL, "another clause of the claim restates this quote clause", True
    if multi and any(_negated(p) == mine and _words(p) & _words(clause) for p in kept if p not in pair["close"]):
        return NEUTRAL, "the claim clause may pair with another quote clause", True
    # 無糖 / 不含糖 and 無須 / 不必 say the same, and 非去不可 denies nothing
    if new and _weak(clause) != _weak(pair["best"]):
        return NEUTRAL, "one side may deny with a weak cue what the other denies plainly", True
    return CONTRADICTED, ("only the claim is negated" if mine else "only the quote is negated"), False


def _unsure_of_bie(
    found: tuple[str, str, bool] | None, clause: str, pair: dict[str, Any]
) -> tuple[str, str, bool] | None:
    """A CONTRADICTED where 別 is read as "don't" on either side is only NEUTRAL until a model answers: a firm one
    becomes counter evidence with no model (contradictions.py), and 別 in a word (別有, 國家別) looks the same."""
    if found and found[0] == CONTRADICTED and any(_BIE_CUE.search(_strip_bound(t)) for t in (clause, *pair["close"])):
        return NEUTRAL, f"{found[1]} (別 may build a word)", True
    return found


def local_checks(claim: str, quote: str, context: str | None = None, new: bool = True) -> list[dict[str, Any]]:
    """Every local check of one claim-quote pair: {check, result pass|fail, label?, detail?, uncertain?}. A firm
    result is one the checks gave before support/7 too: the rules _settle names only make a result uncertain. With
    `new` False those rules are off, and two sources set against each other are read this way (contradictions.py)."""
    if not new:
        return _checks(claim, quote, context, new=False)
    return _settle(_checks(claim, quote, context, new=True), lambda: _checks(claim, quote, context, new=False))


def _checks(claim: str, quote: str, context: str | None, new: bool) -> list[dict[str, Any]]:
    """The checks of local_checks, with (`new`) or without the rules _settle names.

    `quote` is the raw source text the citation covers; `context` is the source sentence that holds it. Claim and
    context are split into clauses the same way (_parts): contrast clauses ("X, not Y") on either side are never
    read as the claim's negation or numbers. Each kept claim clause is checked against the quote clause it pairs with
    (_pair); a firm failure in any clause stands. Units and numbers are read in the quote. An uncertain result is
    NEUTRAL only while no model has answered: the claim still goes to the model (to_ask), whose label then stands.
    """
    text = context or quote
    same = _same_script(claim, text)
    mine, _own_contrast = _parts(claim)
    if not same:
        mine = [" , ".join(mine)]
    mine = [c for c in mine if _words(c)] or mine
    kept, contrast = _parts(text)
    q_kept, q_contrast = _parts(quote)
    pairs = [(c, _pair(c, kept, contrast, same), _pair(c, q_kept, q_contrast, same)) for c in mine]
    about_k = [(c, p, q) for c, p, q in pairs if p["kind"] == "K"]
    multi = len(mine) > 1
    out: list[dict[str, Any]] = []

    def put(name: str, results: list[tuple | None]) -> None:
        found = [r for r in results if r]
        sure = [r for r in found if not (len(r) > 2 and r[2])]
        pick = min(sure or found, key=lambda r: _RANK[r[0]]) if found else None
        out.append({"check": name, "result": "pass"} if pick is None
                   else {"check": name, "result": "fail", "label": pick[0], "detail": pick[1],
                         **({"uncertain": True} if not sure else {})})

    def agrees(c: str, p: dict[str, Any]) -> bool:
        return multi and p["kind"] == "K" and any(
            o is not c and op["kind"] == "K" and op["best"] == p["best"] and _negated(o) == _negated(p["best"])
            for o, op, _oq in pairs)

    put("negation", [_unsure_of_bie(_negation(c, p, kept, multi, agrees(c, p), new), c, p) for c, p, _q in pairs])

    def flip(c: str, best: str) -> tuple[str, str] | None:
        a, b = _directions(c), _directions(best)
        g = next((g for g in a if g in b and len(a[g]) == 1 and len(b[g]) == 1 and a[g] != b[g]), None)
        return None if g is None else (CONTRADICTED, f"{g}: claim {next(iter(a[g]))}, quote {next(iter(b[g]))}")

    put("direction", [flip(c, p["best"]) for c, p, _q in about_k])

    def rate(c: str, best: str) -> tuple[str, str] | None:
        a, b = _pers(_strip_bound(c)), _pers(_strip_bound(best))
        return None if a == b else (NEUTRAL, f"per {'/'.join(sorted(a)) or '-'} vs per {'/'.join(sorted(b)) or '-'}")

    put("unit", [rate(c, q["best"]) for c, _p, q in about_k])
    claim_k = " , ".join(c for c, _p, _q in about_k)
    conditioned = " , ".join(dict.fromkeys(p["conditioned"] for _c, p, _q in about_k))
    cc, qc = _conditions(claim_k), _conditions(conditioned)
    if qc and not cc:
        cond = (NEUTRAL, "the claim drops a condition of the quote")
    elif cc and not qc:
        cond = (NEUTRAL, "the claim adds a condition the quote does not have")
    elif cc and qc and _same_script(claim_k, conditioned) and all(_content(x) for x in cc + qc) and not any(
            _content(x) & _content(y) for x in cc for y in qc):
        cond = (NEUTRAL, "the claim puts another condition than the quote")
    else:
        cond = None
    put("condition", [cond])
    bests = " , ".join(dict.fromkeys(p["best"] for _c, p, _q in about_k))
    hedge = _HEDGE if new else _HEDGE_WAS
    put(
        "hedge",
        [
            (NEUTRAL, "the claim drops a hedge of the quote")
            if about_k and hedge.search(bests) and not hedge.search(claim_k)
            else None
        ],
    )
    q_text = _strip_bound(" , ".join(q_kept))
    k_claim = _strip_bound(" , ".join(c for c, _p, q in pairs if q["kind"] == "K"))
    shares = (_shares_as(k_claim, q_text), _shares_as(q_text, k_claim)) if new else (k_claim, q_text)
    found = [_moved(k_claim, q_text, new) or _numbers(*shares, new)] if k_claim.strip() else []
    y_claim = " , ".join(c for c, _p, q in pairs if q["kind"] == "Y")
    if y_claim:
        got = _numbers(_strip_bound(y_claim), " , ".join(q_contrast + [q_text]), new)
        found.append((NEUTRAL, *got[1:]) if got else None)
    put("numbers", found)
    # P66/P67: a marker for combine, never itself a fail and never ENTAILED.
    if q_contrast and about_k and all(q["kind"] == "K" for _c, _p, q in pairs):
        out.append({"check": "contrast", "result": "pass", "quote_contrast_x": True,
                    "detail": "quote has an X, not Y contrast; the claim is about X"})
    return out


def combine(checks: list[dict[str, Any]], model_label: str | None = None) -> tuple[str, str | None]:
    """(support_label, set_by). A firm local result and the model label can only lower each other; an uncertain
    result counts only while no model label exists. ENTAILED comes only from a model that said ENTAILED.

    When the quote has an X, not Y contrast, the claim is about X (`quote_contrast_x`), and there is no firm
    local failure, a model CONTRADICTED is demoted to NEUTRAL with set_by contrast. The model may have read
    the denied Y as a contradiction of the affirmed X. This never creates ENTAILED."""
    label, by = (model_label, "model") if model_label in _RANK else (None, None)
    for check in checks:
        got = check.get("label")
        if check.get("uncertain") and label is not None and by == "model":
            continue
        if check.get("result") == "fail" and got in (CONTRADICTED, NEUTRAL) and (label is None or _RANK[got] < _RANK[label]):
            label, by = got, check["check"]
    if (label == CONTRADICTED and by == "model" and not firm(checks)
            and any(c.get("quote_contrast_x") for c in checks)):
        label, by = NEUTRAL, "contrast"
    if label is None:
        return UNCHECKED, None
    if label == ENTAILED and not (by == "model" and model_label == ENTAILED):
        raise AssertionError("support: ENTAILED without a model that said ENTAILED")
    return label, by


def unsettled(checks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The checks for the claim store, where only a model says that two sentences oppose each other (ADR-137). A pair
    with a local CONTRADICTED goes to the model, so every failed check of it is an uncertain NEUTRAL until then."""
    if not any(c.get("label") == CONTRADICTED for c in checks):
        return checks
    return [{**c, "label": NEUTRAL, "uncertain": True} if c.get("result") == "fail" else c for c in checks]


def firm(checks: list[dict[str, Any]]) -> bool:
    """True when a local check failed for certain: no model label can raise the claim then."""
    return any(c.get("result") == "fail" and not c.get("uncertain") for c in checks)


def sentence_around(text: str, quote: str) -> str | None:
    """The sentence(s) of `text` that hold `quote` (raw source text), bounded; None when it is not found."""
    at = text.find(quote) if quote else -1
    if at < 0:
        return None
    start = max([m.end() for m in _SENTENCE_END.finditer(text, max(0, at - 400), at)] or [max(0, at - 400)])
    stop = _SENTENCE_END.search(text, at + len(quote))
    return text[start:stop.start() if stop else min(len(text), at + len(quote) + 400)].strip()


def assess(claim: dict[str, Any], segment_text: str | None = None) -> dict[str, Any]:
    """The local support record of one claim and its first citation. Never changes the claim's quote label. `not_checked`
    marks a claim whose meaning nothing has settled: no model has read it and no local check failed for certain."""
    cite = (claim.get("citations") or [{}])[0]
    quote = cite.get("quote") or ""
    if not quote:
        return {
            "label": UNCHECKED,
            "set_by": None,
            "checks": [],
            "reason": "no source quote",
            "not_checked": True,
            "citation": 0,
            "basis": BASIS,
            "version": SUPPORT_VERSION,
        }
    checks = local_checks(claim.get("text") or "", quote, sentence_around(segment_text or "", quote))
    label, by = combine(checks)
    return {
        "label": label,
        "set_by": by,
        "checks": checks,
        "model": None,
        "citation": 0,
        **({"not_checked": True} if not firm(checks) else {}),
        "basis": BASIS,
        "version": SUPPORT_VERSION,
    }


def apply(claims: list[dict[str, Any]], by_id: dict[str, Any]) -> None:
    """Writes quote_label, support_label and support on every claim. label (the quote label) stays as it was. A support
    record a model has answered stays as it was saved: a local rule never overturns it on read."""
    for claim in claims:
        seg = by_id.get((claim.get("citations") or [{}])[0].get("segment_id") or "")
        text = seg.get("text") if isinstance(seg, dict) else getattr(seg, "text", None)
        if (claim.get("support") or {}).get("model") not in _RANK:
            claim["support"] = assess(claim, str(text or ""))
        claim["quote_label"] = claim.get("label")
        claim["support_label"] = claim["support"]["label"]


#: The most claims scripts/eval_support.py puts in one call.
MAX_MODEL_CLAIMS = 60
MODEL_OUTPUT_TOKENS = 1500
SUPPORT_SYSTEM = (
    "You get numbered claims, each with a quote from a document. For each one, say only what the quote says about "
    "the claim. Reply with JSON only, exactly this shape: "
    '{"labels": [{"id": "<claim id>", "label": "ENTAILED | CONTRADICTED | NEUTRAL"}]}. '
    "ENTAILED: the quote alone says the claim, with the same negation, direction, numbers, units, conditions and "
    "hedges. CONTRADICTED: the quote says something that cannot be true together with the claim. NEUTRAL: anything "
    "else, including a claim that says more than the quote. Never judge whether the claim is true in the world. "
    "Use only the ids given. Write nothing else. " + FENCE_RULE
)


def model_prompt(claims: list[dict[str, Any]]) -> str:
    def single_line(text: Any) -> str:
        return " ".join(str(text).split())

    rows = [f"{c['id']}\n  claim: {single_line(c['text'])}\n  quote: {single_line(c['citations'][0]['quote'])}" for c in claims]
    return "CLAIMS:\n" + fence("CLAIMS", "\n".join(rows))


def parse_labels(text: Any, ids: set[str]) -> dict[str, str]:
    """{claim id: label}. Only given ids and the three labels count; every other part of the answer is dropped."""
    from sai.model_json import first_object

    data = first_object(str(text or "")) or {}
    rows = got if isinstance(got := data.get("labels"), list) else []
    out: dict[str, str] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        cid, label = str(row.get("id") or ""), str(row.get("label") or "").strip().upper()
        if cid in ids and label in _RANK and cid not in out:
            out[cid] = label
    return out


def to_ask(claims: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Claims a model may still label: a source quote, and no firm local failure (a model cannot raise those)."""
    return [
        c
        for c in claims
        if (c.get("citations") or [{}])[0].get("quote") and not firm((c.get("support") or {}).get("checks") or [])
    ]


def model_check(
    router: Any,
    claims: list[dict[str, Any]],
    *,
    provider: str,
    models: list[str],
    purpose: str,
    metadata: dict[str, Any] | None = None,
    before: Callable[[str | None], str | None] | None = None,
) -> tuple[dict[str, str], dict[str, Any]]:
    """One call with all of `claims` that a model may label, on `provider`, walking `models` (ADR-087). The caller splits
    a long list and never makes more calls than the person agreed to. Returns ({id: label}, call record without text).
    An answer without one usable label is a failed call: the record's error is EMPTY_ANSWER or not_json.
    `before` is walk's; the reason it gives is the record's error."""
    from sai.models.provider_chain import NOT_JSON, used_up, walk
    from sai.models.schema import Capability, ModelRequest

    asked = to_ask(claims)
    if not asked:
        return {}, {"phase": "support", "sent": False, "asked": 0}
    request = ModelRequest(prompt=model_prompt(asked), system=SUPPORT_SYSTEM, capability=Capability.FAST.value,
                           temperature=0, max_tokens=MODEL_OUTPUT_TOKENS,
                           metadata={"purpose": purpose, **(metadata or {})})
    try:
        response, attempts, stop = walk(
            router, request, provider=provider, models=models, task_type=purpose, before=before
        )
    except Exception as exc:
        return {}, {"phase": "support", "sent": True, "asked": len(asked), "error": type(exc).__name__}
    record: dict[str, Any] = {"phase": "support", "sent": True, "asked": len(asked), "attempts": attempts,
                              "answered_model": getattr(response, "model", None),
                              "usage": getattr(response, "usage", None)}
    if stop:
        return {}, {**record, "error": stop}
    if getattr(response, "status", "ok") != "ok" or getattr(response, "error", None) \
            or getattr(response, "provider", provider) != provider:
        record["error"] = "model_chain_used_up" if used_up(response, attempts) else \
            (getattr(response, "error_code", None) or "provider_error")
        return {}, record
    labels = parse_labels(getattr(response, "text", ""), {c["id"] for c in asked})
    record["labelled"] = len(labels)
    if not labels:
        record["error"] = NOT_JSON
    return labels, record


def counts(claims: list[dict[str, Any]]) -> dict[str, int]:
    """Claims by support label. `not_checked` counts those with no model answer and no firm local failure."""
    return {
        **{label.lower(): sum(1 for c in claims if c.get("support_label") == label) for label in LABELS},
        "not_checked": sum(1 for c in claims if (c.get("support") or {}).get("not_checked")),
    }


_TIME_WORDS = re.compile(
    r"目前|現在|如今|過去|以前|從前|以後|之後|當時|曾經|未來|今年|去年|明年|前年|上個月|這個月|下個月|"
    r"\b(?:currently|now|nowadays|previously|formerly|once|today|yesterday|tomorrow|this year|last year|next year|"
    r"in the past|in the future)\b",
    re.IGNORECASE,
)
_DATE_SHAPES = re.compile(r"\b(?:1[89]|20)\d{2}\b|\b\d{1,2}[/-]\d{1,2}(?:[/-]\d{2,4})?\b|\d{1,4}\s*年|\d{1,2}\s*月|\d{1,2}\s*[日號]")
_FULLWIDTH_DIGITS = {ord(ch): chr(ord("0") + i) for i, ch in enumerate("０１２３４５６７８９")} | {ord("％"): "%", ord("．"): "."}


def claim_guard(text: str) -> dict[str, Any]:
    """The parts of one sentence that make another wording a different claim: numbers and units, negation,
    directions, conditions, hedging and time words. Only full-width digits, ． and ％ are folded (３．５％ is
    3.5%); nothing else is normalized, so 10² stays 10². `ok` is False only when a helper raised: the caller then
    keys the claim by its exact text."""
    plain = str(text or "").translate(_FULLWIDTH_DIGITS)
    try:
        quantities = [(v, u) for v, u in _quantities(plain)]
        directions = {g: sorted(sides) for g, sides in sorted(_directions(plain).items())}
        times = sorted({m.group(0).lower() for m in _TIME_WORDS.finditer(plain)}
                       | {"".join(m.group(0).split()) for m in _DATE_SHAPES.finditer(plain)})
        return {
            "quantities": quantities,
            "negated": _negated(plain),
            "directions": directions,
            "conditions": _conditions(plain),
            "hedged": bool(_HEDGE_WAS.search(plain)),
            "times": times,
            "ok": True,
        }
    except Exception as exc:
        logging.getLogger(__name__).warning("claim guard could not read a claim (%s)", type(exc).__name__)
        return {
            "quantities": [],
            "negated": False,
            "directions": {},
            "conditions": [],
            "hedged": False,
            "times": [],
            "ok": False,
        }


__all__ = [
    "BASIS",
    "CHECKS",
    "CONTRADICTED",
    "ENTAILED",
    "LABELS",
    "NEUTRAL",
    "SUPPORT_VERSION",
    "UNCHECKED",
    "apply",
    "assess",
    "claim_guard",
    "combine",
    "local_checks",
    "model_check",
    "parse_labels",
    "sentence_around",
    "unsettled",
]
