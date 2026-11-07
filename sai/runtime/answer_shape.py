"""What one answer is made of: the source mix, and the follow-up questions.

Both come from the turn itself. The mix is counted from the citations the
answer kept, so it never calls a model. The follow-ups ride on the answer
call as one trailer line and are cut off the text here (no second call).
"""

from __future__ import annotations

import re
from typing import Any

FOLLOW_UPS_MARKER = "FOLLOW_UPS:"
FOLLOW_UPS_PROMPT = (
    f"FOLLOW-UPS. After the answer, add one last line that starts with {FOLLOW_UPS_MARKER} "
    "followed by two or three short questions the person could ask next, separated by | . "
    "Write them in the language of the answer, each under 30 characters, with no [S#] ids. "
    "Skip the line when the answer is an error, a refusal or a plain greeting."
)

_LINE_RE = re.compile(r"^[ \t]*" + re.escape(FOLLOW_UPS_MARKER) + r"[ \t]*(.*)$", re.MULTILINE)
_CITE_RE = re.compile(r"[\[【［]\s*S?\d+\s*[\]】］]", re.IGNORECASE)
MAX_FOLLOW_UPS = 3
MAX_QUESTION_CHARS = 60


def split_follow_ups(text: str) -> tuple[str, list[str]]:
    """(answer without the trailer, questions). A malformed trailer gives no questions."""
    lines = list(_LINE_RE.finditer(text or ""))
    if not lines:
        return text, []
    questions: list[str] = []
    for part in re.split(r"[|｜]", lines[-1].group(1)):
        q = part.strip()
        if 2 <= len(q) <= MAX_QUESTION_CHARS and not _CITE_RE.search(q) and q not in questions:
            questions.append(q)
    return _LINE_RE.sub("", text).rstrip(), questions[:MAX_FOLLOW_UPS]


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
    return {
        "total": total,
        "parts": [{"kind": k, "count": counts[k], "share": round(counts[k] / total, 3)} for k in order if k in counts],
    }
