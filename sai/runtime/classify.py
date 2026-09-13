"""Deterministic first-pass capability classification (RUNTIME-002)."""

from __future__ import annotations

import re
from typing import Optional

from sai.models.schema import Capability

_VALID = {c.value for c in Capability}

_CODING = re.compile(
    r"\b(code|coding|bug|stack\s*trace|refactor|typescript|python|javascript|"
    r"function|compile|pytest|git\s+diff|api\s+endpoint)\b",
    re.I,
)
_REASONING = re.compile(
    r"\b(why|trade-?off|decide|decision|compare|pros?\s+and\s+cons?|"
    r"risk|strategy|should\s+i)\b",
    re.I,
)
_KNOWLEDGE = re.compile(
    r"\b(extract|claim|concept|knowledge|summarize\s+this\s+source|"
    r"ingest|ontology)\b",
    re.I,
)
_VISUAL = re.compile(
    r"\b(layout|typography|color|palette|ui\s+design|visual\s+design|"
    r"mockup|spacing|brand)\b",
    re.I,
)


def classify_capability(
    text: str,
    *,
    explicit: Optional[str] = None,
) -> str:
    """Return a Capability value. Explicit hint wins; else small heuristics; else GENERAL."""
    if explicit:
        key = str(explicit).strip().upper()
        if key in _VALID:
            return key
    blob = text or ""
    if _CODING.search(blob):
        return Capability.CODING.value
    if _KNOWLEDGE.search(blob):
        return Capability.KNOWLEDGE_EXTRACTION.value
    if _VISUAL.search(blob):
        return Capability.VISUAL_DESIGN.value
    if _REASONING.search(blob):
        return Capability.REASONING.value
    return Capability.GENERAL.value
