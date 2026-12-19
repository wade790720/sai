"""When a Self item the person stated may start ADMITTED (ADR-134 point 9).

ADMITTED sits between CANDIDATE and CONFIRMED. It is never written as
CONFIRMED and never lives in sai.vocabulary, which Knowledge Candidates share.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from sai.vocabulary import CONFIRMED_STATUS

#: Self-only. Not a Knowledge Candidate status.
ADMITTED_STATUS = "ADMITTED"

ADMIT_CATEGORIES = frozenset({"LANGUAGE", "PREFERENCE", "PROJECT", "GOAL", "INTEREST"})

#: Whole-sentence match. A floor of 2 keeps 「我吃素。」; 1 would admit a lone 我.
MIN_ADMIT_CHARS = 2

_SENTENCE_END = frozenset("。！？!?")
_QUOTE_OPEN = {"「": "」", "『": "』", "“": "”", "‘": "’", '"': '"', "'": "'"}
_QUOTE_CLOSE = frozenset(_QUOTE_OPEN.values())

#: Longer phrases first so 說明 and 小說 are not split into a marker.
_MARKERS = (
    "難道",
    "是不是",
    "會不會",
    "為什麼",
    "怎麼會",
    "如果",
    "假如",
    "假使",
    "倘若",
    "要是",
    "萬一",
    "若是",
    "假若",
    "假設",
    "若",
    "聽說",
    "據說",
    "他說",
    "她說",
    "他們說",
    "我媽說",
    "我爸說",
    "別人說",
    "有人說",
    "人家說",
    "朋友說",
    "同事說",
    "寫道",
)


def _marker_pattern(marker: str) -> str:
    # 要是 inside 主要是, and 若 inside 若干, are not the markers.
    if marker == "要是":
        return r"(?<!主)要是"
    if marker == "若":
        return r"若(?!干)"
    return re.escape(marker)


_MARKER_RE = re.compile("|".join(_marker_pattern(m) for m in sorted(_MARKERS, key=len, reverse=True)))
_QUESTION_TAIL = re.compile(r"[嗎呢]$")
#: 我 is the pronoun only when it is not the start of 我們 or 我的朋友.
_FIRST_PERSON = re.compile(r"^我(?!們|的朋友)")


def shapes_answers(item: Any) -> bool:
    """Active CONFIRMED (still holding) or ADMITTED. Guesses stay out."""
    if getattr(item, "status", "") != "active":
        return False
    life = getattr(item, "lifecycle", "")
    if life == ADMITTED_STATUS:
        return True
    return life == CONFIRMED_STATUS and not getattr(item, "needs_reconfirmation", False)


def statement_was_rejected(store: Any, *, workspace_id: str, content: str) -> bool:
    needle = _fold(content)
    if not needle:
        return False
    for item in store.list_all(workspace_id=workspace_id):
        if item.lifecycle == "REJECTED" and _fold(item.content) == needle:
            return True
    return False


def _fold(text: str) -> str:
    folded = unicodedata.normalize("NFKC", text or "").casefold()
    return "".join(ch for ch in folded if unicodedata.category(ch)[0] not in ("Z", "P", "S", "C"))


def _blocked_mask(text: str) -> list[bool]:
    """True where the character sits in quotes, a fenced block, or a > line."""
    n = len(text)
    blocked = [False] * n
    i = 0
    while i < n:
        if text.startswith("```", i):
            end = text.find("```", i + 3)
            stop = n if end < 0 else end + 3
            for j in range(i, stop):
                blocked[j] = True
            i = stop
            continue
        i += 1
    line_start = 0
    for i, ch in enumerate(text + "\n"):
        if ch == "\n" or i == n:
            line = text[line_start:i]
            if line.lstrip().startswith(">") or line.lstrip().startswith("＞"):
                for j in range(line_start, min(i, n)):
                    blocked[j] = True
            line_start = i + 1
    stack: list[str] = []
    for i, ch in enumerate(text):
        if blocked[i]:
            continue
        if stack and ch == stack[-1]:
            blocked[i] = True
            stack.pop()
            continue
        closer = _QUOTE_OPEN.get(ch)
        if closer is not None:
            blocked[i] = True
            stack.append(closer)
            continue
        if stack or ch in _QUOTE_CLOSE:
            blocked[i] = True
    return blocked


def _sentences(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    start = 0
    for i, ch in enumerate(text):
        if ch in _SENTENCE_END or ch == "\n":
            end = i if ch == "\n" else i + 1
            if text[start:end].strip():
                spans.append((start, end))
            start = i + 1
    if start < len(text) and text[start:].strip():
        spans.append((start, len(text)))
    return spans


def _has_marker(sentence: str) -> bool:
    raw = sentence.strip()
    # A trailing ？ or ? is a question. Stripping it first would hide that.
    if raw.endswith(("？", "?")):
        return True
    body = raw.rstrip("。！？!?")
    if _QUESTION_TAIL.search(body):
        return True
    return _MARKER_RE.search(body) is not None


def _question_follows(text: str, end: int) -> bool:
    # _sentences keeps 。！! on the span, so a following ？ or ? is the next span.
    # Leftover marks such as ! in 。!? are not a new clause.
    i = end
    n = len(text)
    while i < n:
        ch = text[i]
        if ch.isspace():
            i += 1
            continue
        if ch in "？?":
            return True
        if unicodedata.category(ch)[0] in ("P", "S"):
            i += 1
            continue
        break
    return False


def whole_sentence_quote(user_text: str, content: str) -> str | None:
    """The person's whole typed sentence when `content` is that sentence, else None."""
    raw = str(user_text or "")
    needle = _fold(content)
    if len(needle) < MIN_ADMIT_CHARS:
        return None
    blocked = _blocked_mask(raw)
    for start, end in _sentences(raw):
        piece = raw[start:end]
        if any(blocked[j] for j in range(start, end)):
            continue
        body = piece.strip()
        if not _FIRST_PERSON.match(body):
            continue
        if _has_marker(body) or _question_follows(raw, end):
            continue
        if _fold(body) != needle:
            continue
        return body
    return None


def may_admit(
    *,
    category: str,
    user_text: str,
    content: str,
    declared: bool,
    sensitive: bool,
    rejected_before: bool,
) -> bool:
    if not declared or sensitive or rejected_before:
        return False
    if str(category or "").upper() not in ADMIT_CATEGORIES:
        return False
    return whole_sentence_quote(user_text, content) is not None
