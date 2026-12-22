"""The JSON object in a model's answer, read one way for every pipeline that asks for JSON."""

from __future__ import annotations

import json
import re
from typing import Any

MAX_JSON_DEPTH = 32
_OPEN = re.compile(r"\s*<think\b[^>]*>", re.IGNORECASE)
_CLOSE = re.compile(r"</think\s*>", re.IGNORECASE)
#: Characters kept while a closing tag may be split between two pieces.
_CLOSE_SPAN = 16


def _too_deep(text: str, start: int) -> bool:
    depth, in_string, escaped = 0, False, False
    for ch in text[start:]:
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
        elif ch == '"':
            in_string = True
        elif ch in "[{":
            depth += 1
            if depth > MAX_JSON_DEPTH:
                return True
        elif ch in "]}":
            depth -= 1
            if depth <= 0:
                return False
    return False


def _decode(text: str, start: int) -> tuple[Any, int] | None:
    try:
        return json.JSONDecoder().raw_decode(text, start)
    except (ValueError, RecursionError):
        return None


def without_reasoning(text: str | None) -> str:
    """The answer without its leading reasoning. No provider strips it, and an object drafted there is not the answer.

    Reasoning is a <think> block at the start (an unclosed one leaves nothing), or the text up to a lone </think>
    when the chat template opened the block. A tag inside the answer's own JSON stays.
    """
    text = text or ""
    while opened := _OPEN.match(text):
        closed = _CLOSE.search(text, opened.end())
        if closed is None:
            return ""
        text = text[closed.end() :]
    closed = _CLOSE.search(text)
    if closed is None:
        return text
    start = text.find("{", 0, closed.start())
    answer = _decode(text, start) if start >= 0 else None
    return text if answer and answer[1] > closed.start() else text[closed.end() :]


class AnswerStart:
    """Reads a reply, whole or piece by piece, up to the first text that is certainly its answer.

    Only whitespace and a leading <think> block are held back. A tag anywhere else belongs to the answer.
    """

    def __init__(self) -> None:
        self.rest, self.reasoning = "", False

    def feed(self, piece: str) -> bool:
        """True once the answer has started. Only the unread tail is kept, so a long reasoning costs one scan."""
        self.rest += piece
        while True:
            if self.reasoning:
                closed = _CLOSE.search(self.rest)
                if closed is None:
                    self.rest = self.rest[-_CLOSE_SPAN:]
                    return False
                self.rest, self.reasoning = self.rest[closed.end() :], False
            opened = _OPEN.match(self.rest)
            if opened is None:
                break
            self.rest, self.reasoning = self.rest[opened.end() :], True
        text = self.rest.lstrip().lower()
        # The opening tag may arrive in several pieces.
        return not ("<think>".startswith(text) or text.startswith("<think") and ">" not in text)


def has_answer(text: str | None, *, truncated: bool = False) -> bool:
    """False only when the reply certainly holds no answer: blank, nothing after a closed leading <think> block, or a
    block that the output limit cut. In doubt the text is an answer, because a wrong no throws it away.

    without_reasoning answers another question (where can the JSON object be) and drops text this keeps.
    """
    start = AnswerStart()
    return start.feed(text or "") or (not truncated if start.reasoning else bool(start.rest.strip()))


def first_object(text: str | None) -> dict[str, Any] | None:
    """The JSON object at the first { after any leading reasoning, read once (text after it is ignored).

    An answer nested deeper than MAX_JSON_DEPTH is refused before parsing; a RecursionError is a bad answer too.
    """
    text = without_reasoning(text)
    start = text.find("{")
    if start < 0 or _too_deep(text, start):
        return None
    data = _decode(text, start)
    return data[0] if data and isinstance(data[0], dict) else None


def only_object(text: str | None) -> dict[str, Any] | None:
    """Like first_object, but None when a second whole object follows: a draft and its correction are unreadable."""
    text = without_reasoning(text)
    start = text.find("{")
    if start < 0 or _too_deep(text, start):
        return None
    data = _decode(text, start)
    if not data or not isinstance(data[0], dict):
        return None
    nxt = text.find("{", data[1])
    while nxt >= 0:
        if _decode(text, nxt):
            return None
        nxt = text.find("{", nxt + 1)
    return data[0]
