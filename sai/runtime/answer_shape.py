"""What one answer is made of: the source mix, and the follow-up questions.

Both come from the turn itself. The mix is counted from the citations the
answer kept, so it never calls a model. The follow-ups ride on the answer
call as one trailer line and are cut off the text here (no second call).
"""

from __future__ import annotations

import re
from typing import Any

from sai.runtime.citations import code_spans

FOLLOW_UPS_MARKER = "FOLLOW_UPS:"
FOLLOW_UPS_PROMPT = (
    f"FOLLOW-UPS. After the answer, add one last line that starts with {FOLLOW_UPS_MARKER} "
    "followed by two or three short questions the person could ask next, separated by | . "
    "Write them in the language of the answer, each under 30 characters, with no [S#] ids. "
    "Skip the line when the answer is an error, a refusal or a plain greeting."
)

# The marker as models write it: bare, bold, in a list or quote, any case, ASCII or full-width colon.
# It must open a line or follow the end of a sentence, so `my_follow_ups:` inside prose never matches.
_MARKER_RE = re.compile(
    r"(?:^[ \t]*(?:[-*+>•]+[ \t]+)*|(?<=[。！？.!?])[ \t]*)\**(?<![\w])follow_ups\**[ \t]*[:：]\**[ \t]*",
    re.IGNORECASE | re.MULTILINE,
)
_BULLET_RE = re.compile(r"^\s*(?:[-*+•]|\d+[.)、])\s+")
_CITE_RE = re.compile(r"[\[【［]\s*S?\d+\s*[\]】］]", re.IGNORECASE)
MAX_FOLLOW_UPS = 3
MAX_QUESTION_CHARS = 60


def split_follow_ups(text: str) -> tuple[str, list[str]]:
    """(answer without the trailer, questions). A malformed trailer gives no questions.

    Only the last marker outside code counts. It cuts the marker and the lines
    that continue it (bullets under it) and nothing else. If the cut would
    leave no answer, the text stays as it was.
    """
    text = text or ""
    spans = code_spans(text)
    marks = [m for m in _MARKER_RE.finditer(text) if not any(a <= m.start() < b for a, b in spans)]
    if not marks:
        return text, []
    m = marks[-1]
    end = text.find("\n", m.end())
    end = len(text) if end == -1 else end
    # Only a bare marker owns the bullet lines under it; any other line stays in the answer.
    while not text[m.end() : end].strip() and end < len(text):
        nxt = text.find("\n", end + 1)
        nxt = len(text) if nxt == -1 else nxt
        if not _BULLET_RE.match(text[end + 1 : nxt]):
            break
        end = nxt
        while end < len(text):
            nxt = text.find("\n", end + 1)
            nxt = len(text) if nxt == -1 else nxt
            if not _BULLET_RE.match(text[end + 1 : nxt]):
                break
            end = nxt
        break
    after = text[end:].strip()
    kept = text[: m.start()].rstrip() + (f"\n\n{after}" if after else "")
    if not kept.strip():
        return text, []
    questions: list[str] = []
    for line in text[m.end() : end].split("\n"):
        for part in re.split(r"[|｜]", _BULLET_RE.sub("", line)):
            q = part.strip().strip("*").strip()
            if 2 <= len(q) <= MAX_QUESTION_CHARS and not _CITE_RE.search(q) and q not in questions:
                questions.append(q)
    return kept, questions[:MAX_FOLLOW_UPS]


def _kind(citation: dict[str, Any]) -> str:
    if citation.get("read_now"):
        return "web"
    if citation.get("excerpt") or citation.get("attachment"):
        return "personal"
    return "library"


def source_mix(citations: list[dict[str, Any]]) -> dict[str, Any]:
    """Counts and shares of the sources the answer cited, one per distinct source.

    No citation means the whole answer rests on the model's own knowledge.
    """
    seen: set[str] = set()
    counts: dict[str, int] = {}
    for c in citations or []:
        key = str(c.get("source_id") or c.get("object_id") or c.get("excerpt_id") or c.get("title") or c.get("cite_id"))
        if key in seen:
            continue
        seen.add(key)
        kind = _kind(c)
        counts[kind] = counts.get(kind, 0) + 1
    if not counts:
        counts = {"model": 1}
    total = sum(counts.values())
    order = ("library", "personal", "web", "model")
    # Whole percents that add up to 100 (largest remainder), so the legend never reads 99 or 101.
    pct = {k: counts[k] * 100 // total for k in counts}
    for k in sorted(counts, key=lambda k: (-(counts[k] * 100 % total), order.index(k)))[: 100 - sum(pct.values())]:
        pct[k] += 1
    return {
        "total": total,
        "parts": [
            {"kind": k, "count": counts[k], "share": round(counts[k] / total, 3), "percent": pct[k]}
            for k in order if k in counts
        ],
    }
