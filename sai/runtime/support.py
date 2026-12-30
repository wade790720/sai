"""LIB-IDEAL-004. Semantic support of one claim by its cited quote, kept apart from the literal quote label.

    quote_label   (LIB-IDEAL-003, unchanged): the quote is in the cited segment and holds the claim's numbers.
    support_label (this module): ENTAILED | CONTRADICTED | NEUTRAL | UNCHECKED, what the quote says about the claim.

Neither label means "true". ENTAILED means only "a consented model read the quote as saying the claim, and no
local check objected"; it says nothing about the world.

- Local checks run first, with no model: negation, direction, unit, condition, hedge, numbers. They look for words, so a
  failed check is only a reason to read the pair: an uncertain NEUTRAL that stands until a model has answered. No local
  check settles a claim, because every such rule was wrong on some sentence (some drinks are sugar-free / some drinks
  contain sugar, three tenths / 30%).
- With no model check the label is UNCHECKED, never ENTAILED.
- A model check runs only under the understand consent (ADR-081), on the consented provider and its model chain
  (ADR-087). Its answer may hold only claim ids and labels; nothing else from it is read or stored.
- A model's label is the final label. `set_by` is "model", or the check that found something while no model has answered.
- The local checks read the one sentence around the quote (sentence_around). The model is shown more (source_passage):
  the headings, the sentences near by and the rest of a sentence that a semicolon or a line break splits.
- A quote whose place in its source is not found is sent alone. It may have been cut from a condition, so the pair never
  reaches ENTAILED (placed). A research quote names a web page and is left out of that rule.
- Rows an older version stored can still hold a firm result; see combine and unsettled.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from functools import lru_cache
from typing import Any, Final

from sai.cognition.grounding import find_quote, normalize
from sai.runtime import understand_numbers as numbers
from sai.runtime.fence import FENCE_RULE, fence
from sai.runtime.source_passage import Headed, passage

ENTAILED, CONTRADICTED, NEUTRAL = "ENTAILED", "CONTRADICTED", "NEUTRAL"
UNCHECKED: Final = "UNCHECKED"
LABELS = (ENTAILED, CONTRADICTED, NEUTRAL, UNCHECKED)
#: Bump when a check changes; a saved result with another version gets its local checks run again on read.
SUPPORT_VERSION = "support/9"
BASIS = "local_checks_then_consented_model"
#: Until this version the model saw no text around the quote but its own clause.
_WIDE_CONTEXT = 9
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
_HEDGE = re.compile(
    r"\b(?:may|might|could|perhaps|probably|possibly|likely|unlikely|seems?|appears?|suggests?|roughly|"
    r"(?:about|around)(?=\s*[\d$])|approximately|usually|often|sometimes|unclear|uncertain)\b|"
    r"可能|也許|或許|大概|大約|似乎|好像|看來|推測|通常|往往|有時|不確定|不清楚|約",
    re.IGNORECASE,
)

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
_ASKS = re.compile(r"[?？]")
_MARKS = re.compile(r"[!?！？]+")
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


def _quantities(text: str) -> list[tuple[str, str | None]]:
    """(number, unit) of every number span: 12 hours -> (12, hour), 攝氏 6 度 -> (6, °c), one third -> (one third, None).

    The number is the span's numerals and joiners; the unit is the next word when it is in UNITS, else None."""
    out: list[tuple[str, str | None]] = []
    for first, last, _span in numbers._analyse(text or "")[0]:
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


def _digits(value: str) -> set[str]:
    return set(re.findall(r"\d+(?:\.\d+)?", value))


#: A number and the word right after it: 2 次輕鬆跑 -> (2, 輕鬆), 25% needs -> (25, needs).
_NUMBER_WORD = re.compile(
    r"(\d+(?:[.,:/]\d+)*)\s*(?:%|[A-Za-z°µ]{1,3}\b|[一-鿿](?=[一-鿿]{2}))?\s*"
    r"(?:of\s+)?([A-Za-z]{3,}|[一-鿿]{2})"
)


def _moved(claim: str, quote: str) -> tuple[str, str] | None:
    """A merged number: the quote ties the claim's word to another number, and the claim's number to another word."""
    pairs = [(m.group(1), m.group(2).lower()) for m in _NUMBER_WORD.finditer(quote)]
    for m in _NUMBER_WORD.finditer(claim):
        value, word = m.group(1), m.group(2).lower()
        if (value, word) in pairs:
            continue
        if any(w == word and v != value for v, w in pairs) and any(v == value and w != word for v, w in pairs):
            return CONTRADICTED, f"the quote ties {word} to another number than {value}"
    return None


def _numbers(claim: str, quote: str) -> tuple | None:
    """(label, detail) when a number of the claim is not the quote's, else None. A third item True marks it uncertain.

    Held: the quote has the same number with the same unit, or one side names no known unit. The same number with
    another known unit is NEUTRAL (5 mg / 5 g). Another number with the same unit is CONTRADICTED (12 小時 /
    24 小時), unless the two share a figure (55 度 / 55 到 65 度: a point and a range, NEUTRAL). A numeral the
    span reader could not read is NEUTRAL (fail closed). A soft span (understand_numbers) may count nothing, as the 一
    of 一件事 and 一起討論, so it is only uncertain."""
    theirs = _quantities(quote)
    for ch in numbers.stray(claim):
        return NEUTRAL, f"unread numeral {ch}"
    worst: tuple | None = None
    skip, soft = numbers.forgiven(claim, quote), set(numbers.soft(claim))
    for span, (value, unit) in zip(numbers.tokens(claim), _quantities(claim)):
        if skip[span]:
            skip[span] -= 1
            continue
        same = [u for v, u in theirs if v == value]
        if any(u is None or unit is None or u == unit for u in same):
            continue
        if span in soft:
            found: tuple = (NEUTRAL, f"the quote counts what the claim's {span[:2]} may count", True)
        elif same:
            found = (NEUTRAL, f"{value} has another unit in the quote: {unit} vs {'/'.join(sorted(set(same)))}")
        elif unit and any(u == unit and not (_digits(v) & _digits(value)) for v, u in theirs):
            return CONTRADICTED, f"another value for {unit}: {value} {unit}"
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


def _negation(
    clause: str, pair: dict[str, Any], kept: list[str], multi: bool, sibling_agrees: bool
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
    return CONTRADICTED, ("only the claim is negated" if mine else "only the quote is negated"), False


def _unsure_of_bie(
    found: tuple[str, str, bool] | None, clause: str, pair: dict[str, Any]
) -> tuple[str, str, bool] | None:
    """A CONTRADICTED where 別 is read as "don't" on either side is only NEUTRAL until a model answers: a firm one
    becomes counter evidence with no model (contradictions.py), and 別 in a word (別有, 國家別) looks the same."""
    if found and found[0] == CONTRADICTED and any(_BIE_CUE.search(_strip_bound(t)) for t in (clause, *pair["close"])):
        return NEUTRAL, f"{found[1]} (別 may build a word)", True
    return found


def local_checks(claim: str, quote: str, context: str | None = None) -> list[dict[str, Any]]:
    """Every local check of one claim-quote pair: {check, result pass|fail, label?, detail?, uncertain?}. Each failure is
    an uncertain NEUTRAL: a model reads the pair, and its label stands."""
    return [_open(c) for c in _checks(claim, quote, context)]


def placed(checks: list[dict[str, Any]], ref: Any, context: str | None) -> list[dict[str, Any]]:
    """`checks` and whether `context`, what the model is shown around the quote of `ref`, holds that quote. When it does
    not, nobody can tell which condition the quote was cut from, and combine reads ENTAILED as NEUTRAL."""
    if ref.origin == "research":
        return checks
    found = normalize(ref.quote) in normalize(context or "")
    row = (
        {"check": "source", "result": "pass"}
        if found
        else {
            "check": "source",
            "result": "fail",
            "label": NEUTRAL,
            "detail": "the quote was not found in its source",
            "uncertain": True,
            "not_shown": True,
        }
    )
    return [*(c for c in checks if c.get("check") != "source"), row]


def answer_on(ev: Any, sup: Any) -> Any:
    """The model's label on a stored evidence row, or None. An ENTAILED on a row that holds neither its source sentence
    nor the result of `placed` is from before that check: nobody knows what the model was shown, so the row counts as
    not answered and is asked about again."""
    if sup is None:
        return None
    unplaced = ev.side == "support" and ev.ref.context is None and ev.ref.origin != "research"
    if unplaced and sup.model_label == ENTAILED and all(c.get("check") != "source" for c in sup.checks):
        return None
    return sup.model_label


def ask_again(support_version: str) -> bool:
    """Whether an ENTAILED of this version is asked about once more: the model did not see what limits the quote."""
    return support_version in {f"support/{n}" for n in range(1, _WIDE_CONTEXT)}


def wider(quote: str, context: str | None) -> str | None:
    """`context` when it holds `quote` and says more than the quote or asks it, else None. The model is shown it."""
    inner, outer = normalize(quote), normalize(context or "")
    asks = _ASKS.search(context or "") and not _ASKS.search(quote)
    return context if inner and inner in outer and (inner != outer or asks) else None


def _open(check: dict[str, Any]) -> dict[str, Any]:
    """The same check, left to a model when it failed."""
    return {**check, "label": NEUTRAL, "uncertain": True} if check.get("result") == "fail" else check


def _checks(claim: str, quote: str, context: str | None) -> list[dict[str, Any]]:
    """The checks of local_checks with their firm verdicts.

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

    put("negation", [_unsure_of_bie(_negation(c, p, kept, multi, agrees(c, p)), c, p) for c, p, _q in pairs])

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
    put(
        "hedge",
        [
            (NEUTRAL, "the claim drops a hedge of the quote")
            if about_k and _HEDGE.search(bests) and not _HEDGE.search(claim_k)
            else None
        ],
    )
    q_text = _strip_bound(" , ".join(q_kept))
    k_claim = _strip_bound(" , ".join(c for c, _p, q in pairs if q["kind"] == "K"))
    found = [_moved(k_claim, q_text) or _numbers(k_claim, q_text)] if k_claim.strip() else []
    y_claim = " , ".join(c for c, _p, q in pairs if q["kind"] == "Y")
    if y_claim:
        got = _numbers(_strip_bound(y_claim), " , ".join(q_contrast + [q_text]))
        found.append((NEUTRAL, *got[1:]) if got else None)
    put("numbers", found)
    return out


def combine(checks: list[dict[str, Any]], model_label: str | None = None) -> tuple[str, str | None]:
    """(support_label, set_by). A firm local result and the model label can only lower each other; an uncertain
    result counts only while no model label exists. ENTAILED comes only from a model that said ENTAILED.

    Until support/8 a check could carry `quote_contrast_x`, which turns a model's CONTRADICTED into NEUTRAL. No check
    writes it now; it is read so that a row a model answered back then keeps its label.

    A `not_shown` check stands for a part of the source the model did not see: ENTAILED is NEUTRAL then."""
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
    if label == ENTAILED and (hidden := next((c for c in checks if c.get("not_shown")), None)):
        label, by = NEUTRAL, hidden["check"]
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
    return [_open(c) for c in checks]


def firm(checks: list[dict[str, Any]]) -> bool:
    """True when a local check failed for certain: no model label can raise the claim then."""
    return any(c.get("result") == "fail" and not c.get("uncertain") for c in checks)


def sentence_around(text: str, quote: str) -> str | None:
    """The sentence(s) of `text` that hold `quote` (raw source text), bounded, with a closing question
    mark; None when it is not found."""
    found = find_quote(text, quote)
    if found is None:
        return None
    at, end = found
    start = max([m.end() for m in _SENTENCE_END.finditer(text, max(0, at - 400), at)] or [max(0, at - 400)])
    stop = _SENTENCE_END.search(text, end)
    if stop is None:
        return text[start : end + 400].strip()
    marks = _MARKS.match(text, stop.start())
    last = marks.end() if marks and _ASKS.search(marks.group()) else stop.start()
    return text[start:last].strip()


def source_texts(library: Any) -> Callable[[str], Headed]:
    """Library.headed that keeps the last few texts. For one pass only: a source can change between two."""
    return lru_cache(maxsize=32)(lambda source_id: library.headed(source_id))


def context_of(library: Any, ref: Any, read: Callable[[str], Headed] | None = None) -> str | None:
    """What a model is shown around the quote of an evidence `ref`, read from the source as it is now. The sentence stored
    with the row stands in when the quote is not there any more; None when the row has none either. `read` is
    source_texts(library), for many rows in one pass."""
    if library is None or ref.origin == "research":
        return ref.context
    return passage((read or library.headed)(ref.source_id), ref.quote, ref.segment_id) or ref.context


def assess(claim: dict[str, Any], segment_text: str | None = None) -> dict[str, Any]:
    """The local support record of one claim and its first citation. Never changes the claim's quote label. `not_checked`
    marks a claim no model has read."""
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
        "not_checked": True,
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
#: Holds the model's reasoning too: gpt-oss-120b used 1,850 tokens of it on ten pairs and answered nothing at 1,500.
MODEL_OUTPUT_TOKENS = 3000
SUPPORT_SYSTEM = (
    "You get numbered claims, each with a quote from a document. For each one, say only what the quote says about "
    "the claim. A row may also hold a context: the source text around the quote, after the headings it stands under in "
    "square brackets, the outermost first. Read the quote as it is meant there. The context can limit what the quote says and never adds to "
    "it: a claim that the context states and the quote does not is NEUTRAL. When the context, in the same sentence, in "
    "a heading or in a sentence near by, only guesses, asks, reports, doubts or denies what the quote says, or ties it "
    "to a condition, and the claim leaves that out, the quote does not say the claim, even when both are the same words. "
    "A part of the context about something else changes nothing. Reply with JSON only, exactly this shape: "
    '{"labels": [{"id": "<claim id>", "label": "ENTAILED | CONTRADICTED | NEUTRAL"}]}. '
    "ENTAILED: the quote, read that way, says the claim, with the same negation, direction, numbers, units, conditions "
    "and hedges. CONTRADICTED: the quote says something that cannot be true together with the claim. NEUTRAL: anything "
    "else, including a claim that says more than the quote. When the claim "
    "and the quote each speak of some members of a group without naming them (some, several, three shops), both can "
    "be true: NEUTRAL. A quote that gives another count or amount of the same thing never entails the claim. "
    "Never judge whether the claim is true in the world. "
    "Use only the ids given. Write nothing else. " + FENCE_RULE
)


def model_prompt(claims: list[dict[str, Any]]) -> str:
    def single_line(text: Any) -> str:
        return " ".join(str(text).split())

    def row(c: dict[str, Any]) -> str:
        cite = c["citations"][0]
        around = wider(cite["quote"], cite.get("context"))
        lines = [str(c["id"]), f"  claim: {single_line(c['text'])}", f"  quote: {single_line(cite['quote'])}"]
        return "\n".join([*lines, f"  context: {single_line(around)}"] if around else lines)

    return "CLAIMS:\n" + fence("CLAIMS", "\n".join(row(c) for c in claims))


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
    """Claims by support label. `not_checked` counts those with no model answer."""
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
            "hedged": bool(_HEDGE.search(plain)),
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
    "answer_on",
    "apply",
    "ask_again",
    "assess",
    "claim_guard",
    "combine",
    "context_of",
    "local_checks",
    "model_check",
    "parse_labels",
    "placed",
    "sentence_around",
    "source_texts",
    "unsettled",
    "wider",
]
