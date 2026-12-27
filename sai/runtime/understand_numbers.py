"""LIB-IDEAL-003. Number spans in a claim, for the long-document pipeline only.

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

A numeral that is no number where it stands makes no span (see _NOT_A_NUMBER): 參 with no numeral beside it
(參與) and the 一 of 一併. Digits right after an ASCII word and a dash are one code span with that word
(living-002a, gpt-5); after pre, post, mid, top, over or under they are a plain number (post-2008).

A soft span is a code span whose digits are no year, 兩者, or 一 before 件 段 種 遍 起 with nothing before it that makes it
a count or a label (_COUNTED): 一件事 means "a thing", 一起討論 means "discuss together", but 只有一種 means "only one"
and 星期一起 "from Monday". A claim's soft span is forgiven when the text it is checked against gives no reason to
compare it (see forgiven): LIVING-002A against a text with no living code and no number value the claim lacks, 一件事
against 這件事, 一起討論 against 共同討論. GPT-5 against GPT 4, type-2 against 第一型, early-2020 against 2021, 一件衣服
against 五個衣服 and 一起爆炸 against 爆炸了兩次 are still compared. The word 一起 is told from the count by the numbers
of the other text alone, so a claim that adds "one case" to a text without any number passes here; a model reads the
meaning (support.py).

The 一 of 一直, 一定, 一些 and 一致 begins a word. The span stays, so stored keys and merges read as before, but a claim's
is forgiven, whatever other numbers the source holds, except where the 一 may be a label (方案一直接通過, 週一定期開會):
before 直接, 定期, 定價, 致使, 些許 and 些微, after 第, and when the source holds another label by the same words (方案二直到五月
or 第二套方案直到五月 for 方案一直到五月, see _may_be_a_label). No model reads the pair after the citation check, so a doubt is
a number.

A vague count (幾件, 十幾種) is compared like a number, but one of times or of people (幾十年, 幾位, 數百小時) is not: no 一種,
一件, 一段, 一遍 or 一起 counts those. A unit of time counts time only where the word ends: 幾個月後 does, and 幾個月餅,
幾個月刊 and 十幾年貨 count things.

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
_STEMS = re.compile("|".join(sorted((w for w in _BASE | {"half", "first", "second", "third", "fifth", "twelf",
                                                          "once", "twice", "thrice", "zero", "dozen", "score"}
                                     if len(w) >= 3), key=len, reverse=True)))
#: Very common words that hold a number-word stem but no number. Measured on the test documents and kept short
#: (see the LIB-IDEAL-003 report); a word is added only when it was seen in text, never blindly.
STEM_ALLOWLIST = frozenset("""often tension content contents attention oneself someone anyone everyone done bone
bones tone tones phone phones money none gone alone stone stones zone zones honest weight weights height heights
network networks listen written attend attended intend intended tend tends extent intent potential
sentence sentences tenant tenants tent tents shorten sooner concept concepts gluten freight backbone extending
inconsistency retention standalone questioned maintenance
conceptual scorecard latency""".split())


#: Unicode gives 什 the value 10. Modern text writes it in 什麼, almost never as a number.
_NOT_NUMERALS = frozenset("什")
_NUM = "".join(sorted(_EXTRA_NUMERALS))
_NOT_A_NUMBER = re.compile(rf"(?<![{_NUM}])參(?![{_NUM}])|(?<![{_NUM}])一(?=併)")
#: 一般 is a span on purpose. Lists of number-free words hid real counts (第五週, 每週兩次), so the reader once dropped
#: every such list, 一般 included. 一般 stays because it limits what is said (一般成人, 一般為 12 小時): a claim that adds
#: it says something else than its source.
_HYPHEN_PREFIXES = frozenset({"pre", "post", "mid", "top", "over", "under"})
_CODE = re.compile(r"([a-z]+)-([0-9]+)")
_YEAR = re.compile(r"(?:19|20)[0-9]{2}")
_CODE_WORD = re.compile(r"(?<![a-z])([a-z]+)[-\s]?(?=[0-9])")
#: What a vague count counts when it counts times or people. Both are closed classes. Most units of time also begin the
#: name of a thing (幾個月刊, 幾週刊, 十幾年貨), so they count time only where the word ends: before no letter, or before
#: a word that places a time, a pronoun or an adverb. 幾天 and 幾年 with nothing before them need no such word.
_WORD_ENDS = r"(?=[\W_]|\Z|[以之來內前間裡的才就都也已我你他她它]|後(?!賽)|左右|過後|大家|人們)"
_TIMES_OR_PEOPLE = (
    rf"(?:個多?(?:月|星期|禮拜|小時|鐘頭|世紀){_WORD_ENDS}|[年月日天週周季秒晚夜代歲]{_WORD_ENDS}|"
    rf"(?:星期|禮拜|世紀){_WORD_ENDS}|分鐘|點鐘|刻鐘|小時(?!候)|鐘頭|[位名人])"
)
_VAGUE_NUMBER = rf"(?<![{_NUM}])[{_NUM}]*幾[{_NUM}多]*|數[{_NUM}]+|(?<![{_NUM}])[{_NUM}]+[多餘]"
_NOT_COUNTED = re.compile(rf"(?:{_VAGUE_NUMBER}){_TIMES_OR_PEOPLE}|(?<![{_NUM}])幾[年月日天乎何經許]")
_VAGUE_COUNT = re.compile(r"[多數][件段種遍起個次名場筆宗樁例項條]|幾")
_ONE_WORD = re.compile(r"一(?:些(?![許微])|直(?!接)|定(?![期價])|致(?!使))")
#: What names one of several plans, routes or stages: a numeral but 一, 甲 to 癸, or a Latin letter by itself.
_LABEL = rf"(?:[{_NUM.replace('一', '')}]|[甲乙丙丁戊己庚辛壬癸]|(?<![a-z])[a-z](?![a-z]))"
#: What makes the 一 after it a count (只一件, 同一起) or a label (週一, 星期一, 初一, 高一).
_COUNTED = re.compile(r"(?:[第只僅同單共週周期拜初高]|只有|僅有|唯有)$")
_MASK = "\x00"


@lru_cache(maxsize=4096)
def is_numeral(ch: str) -> bool:
    """ASCII digits, 半, and every character with a Unicode numeric value."""
    return ch in _EXTRA_NUMERALS or (not ch.isascii() and ch not in _NOT_NUMERALS and unicodedata.numeric(ch, None) is not None)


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
    j = i
    while j < len(text) and text[j].isascii() and text[j].isalpha():
        j += 1
    return j


def _number_word_at(text: str, i: int) -> int:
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
        else:
            a = _skip_spaces(text, j)
            if a > j and a < n and (_is_dash(text[a]) or text[a] == "~"):
                b = _skip_spaces(text, a + 1)
                if b < n and is_numeral(text[b]):
                    j = b
    return j


def _word_run(text: str, i: int) -> int:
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
    if ch in _SUPER:
        return _SUPER[ch][1:] if previous in _SUPER else _SUPER[ch]
    if ch in _SUB:
        return _SUB[ch][1:] if previous in _SUB else _SUB[ch]
    if ch in _FRACTIONS:
        return unicodedata.normalize("NFKC", ch).replace("\u2044", "/")
    return unicodedata.normalize("NFKC", ch).lower()


#: Unicode gives the small Roman numerals U+2170 to U+217F numeric values, so an ASCII Roman letter read as one
#: is a numeral.
_ROMAN_VALID = re.compile(r"M{0,3}(CM|CD|D?C{0,3})(XC|XL|L?X{0,3})(IX|IV|V?I{0,3})")
_ROMAN_WORD = re.compile(r"(?<![A-Za-z])[IVXLCDM]{2,}(?![A-Za-z])")
_ROMAN_SINGLE = re.compile(r"(?i:\b(?:phase|type|stage|grade|class|chapter|part|section|article|volume|book|act|level"
                           r"|tier|war)(?:e?s)?\s+)([IVX])(?![A-Za-z])")
_ROMAN_CHARS = {"I": "\u2170", "V": "\u2174", "X": "\u2179", "L": "\u217c", "C": "\u217d", "D": "\u217e",
                "M": "\u217f"}


def _roman_letters(text: str) -> dict[int, str]:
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
def _analyse(text: str) -> tuple[tuple[tuple[int, int, str], ...], tuple[str, ...], tuple[str, ...]]:
    """(spans, stray items, soft spans)."""
    chars: list[str] = []
    origin: list[int] = []
    source = text or ""
    roman = _roman_letters(source)
    for index, ch in enumerate(source):
        for c in roman.get(index) or _char(ch, source[index - 1] if index else ""):
            chars.append(c)
            origin.append(index)
    raw = _NOT_A_NUMBER.sub(_MASK, "".join(chars))
    found = _scan(raw)
    covered = bytearray(len(raw) + 1)
    for start, end, _span in found:
        covered[start:end] = b"\x01" * (end - start)
    stray_items: list[str] = []
    covered_origin = {origin[k] for k in range(len(raw)) if covered[k]}
    seen_origin: set[int] = set()
    for k, c in enumerate(raw):
        if origin[k] in covered_origin or origin[k] in seen_origin or c in _NOT_NUMERALS or c == _MASK:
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
    return spans, tuple(stray_items), tuple(span for s0, _e0, span in found if _is_soft(raw, s0, span))


def _is_soft(raw: str, s0: int, span: str) -> bool:
    code = _CODE.match(span)
    if code:
        return code.group(1) not in _HYPHEN_PREFIXES and not _YEAR.fullmatch(code.group(2))
    return span.startswith("兩者") or (_is_measured(span) and not _COUNTED.search(raw[max(0, s0 - 2) : s0]))


def _is_measured(span: str) -> bool:
    return span[:1] == "一" and span[1:2] != "" and span[1] in "件段種遍起"


def _key(span: str) -> str:
    """What a soft span is compared by: the code's word (gpt), else the first letter after the numerals (件)."""
    code = _CODE.match(span)
    return code.group(1) if code else next((c for c in span if _is_letter(c)), "")


def absent(claim: str, held: list[str], other: str) -> list[str]:
    """Claim spans that `held` (the spans of `other`, the source) does not hold as often as the claim does, then
    its stray numerals. The claim's forgiven spans (see forgiven) are not needed."""
    need = Counter(tokens(claim)) - forgiven(claim, other, held)
    have = Counter(held)
    out = [span for span, count in sorted(need.items()) for _ in range(count - have.get(span, 0))]
    return out + [f"unread numeral {ch}" for ch in stray(claim)]


def forgiven(claim: str, other: str, held: list[str] | None = None) -> Counter:
    """The claim's soft spans that `other` gives no reason to compare. A code is compared when `other` writes its
    word before a number (gpt-4, gpt 4, gpt4) or holds a number value the claim does not (type-2 against 第一型).
    A 19xx or 20xx year and a number before 年, 月 or 日 hold no such value, and 第二型 holds type-2's 2. 一件, 一起 and
    the like are compared when `other` holds any number but one with the character after it (5 個), or a word such as
    好幾個, more often than the claim does: another measure word is no reason to let 一件衣服 pass for 五個衣服. A date
    counts on neither side: 5 月 in the claim says nothing about 5 個, and a vague count of times or people is no reason
    either (_NOT_COUNTED). 一直 and the like are words and forgiven by themselves (_words)."""
    held = tokens(other) if held is None else held
    plain = unicodedata.normalize("NFKC", other or "").lower()
    no_count = _NOT_COUNTED.findall(plain)
    plain_counts = _NOT_COUNTED.sub(" ", plain)
    keys = {_key(s) for s in held} | set(_CODE_WORD.findall(plain))
    claimed = [pair for s in tokens(claim) for pair in _values(s)]
    theirs = [pair for s in held for pair in _values(s) if not (pair[1] and pair[1] in "年月日")]
    for pair in (pair for phrase in no_count for pair in _values(phrase)):
        if pair in theirs:
            theirs.remove(pair)
    coded = any(v not in {mine for mine, _after in claimed} and not _YEAR.fullmatch(v) for v, _after in theirs)
    mine = _NOT_COUNTED.sub(" ", _normalize(claim))
    vague = Counter(_VAGUE_COUNT.findall(plain_counts)) - Counter(_VAGUE_COUNT.findall(mine))
    counted = bool(vague or Counter(pair for pair in theirs if pair[0] not in ("1", "one")) - Counter(claimed))
    return Counter(
        s
        for s in soft(claim)
        if _key(s) not in keys and not (coded and _CODE.match(s)) and not (counted and _is_measured(s))
    ) + _words(claim, plain)


def _words(claim: str, other: str) -> Counter:
    """The claim's spans whose 一 begins 一直, 一定, 一些 or 一致. A span is left out when its 一 may be a label
    (see _may_be_a_label)."""
    said = "".join(_normalize(claim).split())
    source = "".join(other.split())
    mine = {_value(run) for run in _RUN.findall(said)}
    source = _RUN.sub(lambda m: " " if m.group() != "一" and _value(m.group()) in mine else m.group(), source)
    spans = Counter(s for s in tokens(claim) if _ONE_WORD.match(s))
    return Counter({s: n for s, n in spans.items() if not _may_be_a_label(s, said, source)})


def _may_be_a_label(span: str, claim: str, other: str) -> bool:
    """Whether the 一 of 一直 may name a thing in `claim` (路線一直達機場, 第一致詞人): after 第, or when `other` holds the
    same words with another label, with the label moved (第三條路線直達) or with none. `other` holds no numeral that
    `claim` holds too. 一些 names nothing: a label stands before 些許 and 些微 only, and _ONE_WORD leaves those out."""
    if span[1] == "些":
        return False
    rest, near = re.escape(span[1:3]), r"[^\W\d_]{0,4}"
    for noun in re.findall(rf"([^\W\d_a-z]{{1,2}}){re.escape(span)}", claim):
        same = rf"{_LABEL}{span[1]}|{_LABEL}{near}{rest}|{noun[-1]}{rest}|{noun}{_LABEL}|{_LABEL}{near}{noun}"
        if noun[-1] == "第" or re.search(same, other):
            return True
    return False


def soft(text: str) -> tuple[str, ...]:
    """The soft spans of `text`, in reading order."""
    return _analyse(text or "")[2]


_DIGIT = {**{c: i for i, c in enumerate("〇一二三四五六七八九")}, "零": 0, "兩": 2, "两": 2}
_SMALL_UNIT = {"十": 10, "百": 100, "千": 1000}
_BIG_UNIT = {"萬": 10**4, "万": 10**4, "億": 10**8, "亿": 10**8, "兆": 10**12}
_RUN = re.compile(f"[{re.escape(_NUM)}]+")


def without_numerals(text: str) -> str:
    """`text` with a space for every run of numerals."""
    return _RUN.sub(" ", text)


def _value(run: str) -> str:
    """A run of numerals as a plain number: 第二型 and type-2 both hold 2, 2026 and 二〇二六 both 2026. A run with a
    numeral outside 0-9, 〇 to 九 and the units (半, 壹, 廿), and one longer than MAX_SPAN, stays as written."""
    if len(run) > MAX_SPAN:
        return run
    if run.isdigit():
        return str(int(run))
    total = section = digit = 0
    for ch in run:
        if ch.isdigit() or ch in _DIGIT:
            digit = digit * 10 + (int(ch) if ch.isdigit() else _DIGIT[ch])
        elif ch in _SMALL_UNIT:
            section += (digit or 1) * _SMALL_UNIT[ch]
            digit = 0
        elif ch in _BIG_UNIT:
            total += (section + digit) * _BIG_UNIT[ch]
            section = digit = 0
        else:
            return run
    return str(total + section + digit)


def _values(span: str) -> list[tuple[str, str]]:
    """(value, the character after it) of each numeral run in a span; a span of number words is its own value."""
    runs = [(_value(m.group()), span[m.end() : m.end() + 1]) for m in _RUN.finditer(span)]
    return runs or [(span, "")]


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
    3個人做研 is checked against 1,205 and 3個人做研, never against a piece of them.
    """
    return [span for first, last, span in _analyse(text or "")[0] if first < end and last >= start]


def _tail(raw: str, j: int) -> tuple[str, int]:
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
                break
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
    out: list[tuple[int, int, str]] = []
    i, n = 0, len(raw)
    while i < n:
        start = i
        parts: list[str] = []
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
                    code = re.search(r"[a-z]*$", raw[out[-1][1] if out else 0 : i]) if raw[j] in "0123456789" else None
                    start = i - len(code.group()) if code and j == i + 1 else i
                    parts.append(raw[start : i + 1])
                    i = j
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
        if i < n and is_numeral(raw[i]):
            end = _numeral_run(raw, i)
        elif i < n and raw[i].isascii() and raw[i].isalpha():
            end = _word_run(raw, i)
        else:
            end = i
        if end == i:
            if parts:
                i = start + 1
                continue
            i = _ascii_word(raw, i) if raw[i].isascii() and raw[i].isalpha() else i + 1
            continue
        parts.append("".join(raw[i:end].split()))
        i = end
        if raw.startswith(("^+", "^-", "_+", "_-"), i):
            parts.append(raw[i:i + 2])
            i += 2
        j = _skip_spaces(raw, i)
        if j < n and (raw[j] in _AFTER or _is_sc(raw[j])):
            parts.append(raw[j])
            i = j + 1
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
    return tuple(sorted(tokens(text) + stray(text)))


def missing(claim: str, *sources: str) -> list[str]:
    """Claim spans the source texts do not hold as often as the claim does. Empty means supported.

    A claim with a numeric character no span covers is never supported (fail closed).
    """
    return absent(claim, [span for source in sources for span in tokens(source)], "\n".join(sources))


def values_equal(a: str, b: str) -> bool:
    """Two texts may merge only when they hold the same number spans (or neither holds any)."""
    return _spans(a) == _spans(b)


def numbers_agree(a: str, b: str) -> bool:
    return values_equal(a, b)


def quantities(text: str) -> set[str]:
    return set(_spans(text))


def grouped(text: str, *, bare: bool = False) -> dict[str, set[str]]:
    return {span: {span} for span in _spans(text)}
