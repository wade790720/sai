"""Find the negations of a source sentence, so a refined draft cannot drop one (這不是推薦, does not prove).

Chinese and English only."""

from __future__ import annotations

import re
from functools import lru_cache

from sai.cognition.grounding import normalize

_TRADITIONAL = str.maketrans("没无别过仅论断错动产单时", "沒無別過僅論斷錯動產單時")
#: The lookaheads keep the real negation that starts with the same characters: 不同意, 不過度, 無數據, 非常態.
_NO_NEGATION = re.compile(
    r"不(?:同(?!意)|過(?![度濾敏期熱量關問來去得])|僅|只|但|論|管|斷(?![電水網線])|少(?!於)|錯(?!過)|禁(?!止)"
    r"|妨(?![礙害])|久|停(?![車止工機課損])|動產|外乎|時|單(?!獨))|差不多|不如說|對不起|了不起"
    r"|不得不|不能不|[不無][能可]否認|([^\W\d_])[不沒]\1|有沒有|[是能可會與]否(?![定認決])|否則"
    r"|非常(?![態規見用備])|非凡|非洲|是非|無(?:論|數(?!據)|疑(?![慮似])|線(?!索)|聊|非(?!法)|不(?!良)|人機)"
    r"|未來(?![過得])|(?<![a-z])(?:not only|whether or not|no\. ?(?=\d)|no doubt|no matter)", re.I)
_NEGATION = re.compile(
    r"[不沒無未非勿毋否]|(?:^|(?<=[\W_請也就萬可先你妳們更都又還]))別(?![人的墅名處具緻出])"
    r"|(?<![a-z])(?:not|no|never|none|nothing|nobody|nor|neither|without|cannot)(?![a-z])|n['’]t(?![a-z])"
    r"|(?<![a-z])non-(?=[a-z])", re.I)
CLAUSE = re.compile(r"[，,、；;：:。！？!?（）()「」『』“”\"|→\n]+")
#: A list number, or a short label such as 中譯, in front of a sentence.
_LABEL = re.compile(r"^\s*(?:\d{1,3}[.)、]|[^\W\da-z_不沒無未非勿毋否別]{1,4}(?=\s+[^\Wa-z]))\s+", re.I)

_SENTENCE_END = re.compile(
    r"[。！？]+\**(?![。！？」』）)”’])"
    r"|[。！？]+[」』）)”’*_`]+(?=\s*(?:\n|$))"
    r"|(?<!\be\.g)(?<!\bi\.e)(?<!\bvs)(?<!\bMr)(?<!\bDr)(?<!\bMrs)(?<!\bMs)(?<!\bNo)(?<!\bSt)(?<!\bFig)(?<!\d)"
    r"[.!?]+[\"”’')*_`]*(?=\s+[^a-z\s]|\s*$)")
_OWN_LINE = re.compile(r"\s*(?:$|[-*+•]\s|\d{1,3}[.)、]\s|[|#>]|`{3}|~{3})")
#: A line at least this wide, and near the widest one, was broken by the page and goes on in the next line.
_WRAP_WIDTH = 40


def count(text: str) -> int:
    return sum(1 for _ in _NEGATION.finditer(_NO_NEGATION.sub("＿", text.translate(_TRADITIONAL))))


def held(sentence: str, flat: str) -> bool:
    """`flat` (normalized text) has every negated clause of the sentence word for word."""
    return all(normalize(c) in flat for c in CLAUSE.split(_LABEL.sub("", sentence)) if count(c))


def turned(text: str, start: int, end: int, flat: str) -> bool:
    """`flat` lacks a negated clause that [start, end) touches, or has the words of one beside it without the negation."""
    for a, b in touched(text, start, end):
        cuts = [a, *(at for m in CLAUSE.finditer(text, a, b) for at in m.span()), b]
        for x, y in zip(cuts[::2], cuts[1::2]):
            clause = _LABEL.sub("", text[x:y])
            if count(clause) and normalize(clause) not in flat:
                words = max(map(normalize, _NEGATION.split(clause)), key=len)
                if x < end and y > start or len(words) > 2 and words in flat:
                    return True
    return False


def _width(line: str) -> int:
    return sum(2 if ch > "\u2e7f" else 1 for ch in line.strip())


@lru_cache(maxsize=4096)
def sentences(text: str) -> tuple[tuple[int, int], ...]:
    """[start, end) of each sentence. A line break ends one unless the page broke the line."""
    lines = text.split("\n")
    widest = max(map(_width, lines))
    cuts = {0, len(text)} | {m.end() for m in _SENTENCE_END.finditer(text)}
    at = 0
    for line, after in zip(lines, lines[1:]):
        at += len(line) + 1
        wrapped = _width(line) >= max(_WRAP_WIDTH, 0.6 * widest) and not re.match(r"\s*[|#]", line)
        if not wrapped or _OWN_LINE.match(after):
            cuts.add(at)
    spans = []
    ordered = sorted(cuts)
    for start, end in zip(ordered, ordered[1:]):
        body = text[start:end]
        if body.strip():
            spans.append((start + len(body) - len(body.lstrip()), start + len(body.rstrip())))
    return tuple(spans)


def touched(text: str, start: int, end: int) -> list[tuple[int, int]]:
    return [(a, b) for a, b in sentences(text) if a < end and b > start]
