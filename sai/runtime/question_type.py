"""Question type for answer-then-relate (RUNTIME-ANSWER-THEN-RELATE-001 §3).

Deterministic rules, no model call. PERSONAL when any rule in RULES holds;
otherwise WORLD. A WORLD question is answered from the model's own
knowledge with no user data in the prompt.
"""

from __future__ import annotations

import re
from typing import Iterable

from sai.runtime.lexical_bridge import has_knowledge_seeking_intent

PERSONAL = "PERSONAL"
WORLD = "WORLD"

#: First-person decision or state words (spec §3, rule 1).
_ZH_FIRST_PERSON = ("我", "我的", "我們", "該不該", "適不適合", "幫我", "我想", "我要", "我有", "對我")
_EN_FIRST_PERSON = re.compile(r"\bmy\b|\bshould\s+i\b|\bfor\s+me\b", re.IGNORECASE)
_EN_I = re.compile(r"\bI\b")  # "I" is the pronoun only in capitals ("i" may be a stray letter)

#: Follow-up shape (spec §3, rule 5): a short sentence that starts with one of these.
_FOLLOW_UP_START = ("那", "所以", "為什麼")
_FOLLOW_UP_MAX_CHARS = 20


def answer_then_relate_from_config() -> bool:
    """Flag `runtime.answer_then_relate` in config/sai.yaml. Default ON; an
    unreadable config keeps the default."""
    try:
        from sai.paths import load_sai_config

        section = (load_sai_config() or {}).get("runtime")
    except Exception:  # noqa: BLE001 — an unreadable config never breaks a turn
        return True
    return not isinstance(section, dict) or bool(section.get("answer_then_relate", True))


def _first_person(text: str) -> bool:
    if any(w in text for w in _ZH_FIRST_PERSON):
        return True
    return bool(_EN_I.search(text) or _EN_FIRST_PERSON.search(text))


def is_follow_up(text: str) -> bool:
    t = (text or "").strip()
    return 0 < len(t) <= _FOLLOW_UP_MAX_CHARS and t.startswith(_FOLLOW_UP_START)


#: The rule table: (name, check). Each check takes (text, selected, reading).
RULES = (
    ("first_person", lambda text, selected, reading: _first_person(text)),
    ("knowledge_seeking", lambda text, selected, reading: has_knowledge_seeking_intent(text)),
    ("explicit_selection", lambda text, selected, reading: selected),
    ("reading", lambda text, selected, reading: reading),
)


def classify_question(
    text: str,
    *,
    selected: bool = False,
    reading: bool = False,
    previous_user_texts: Iterable[str] = (),
) -> str:
    """PERSONAL or WORLD.

    `selected`: the user chose Knowledge or a highlight (SelectedContext or
    selected knowledge ids). `reading`: attachments or Read-Now sources this
    turn. `previous_user_texts`: earlier user messages, oldest first; when
    the last two (or the only one) are PERSONAL by their text, a follow-up
    is PERSONAL too.
    """
    text = text or ""
    if any(check(text, selected, reading) for _name, check in RULES):
        return PERSONAL
    # shortcut: earlier turns are re-classified by text only (their attachments
    # are not known here); store the type per turn if that ever matters.
    last_two = list(previous_user_texts)[-2:]
    if last_two and is_follow_up(text) and all(
            classify_question(t) == PERSONAL for t in last_two):
        return PERSONAL
    return WORLD
