"""Smallest deterministic cross-language bridge for lexical selectors
(FOUNDATION-CORR-001 §14).

NOT general translation. NOT embeddings. NOT a model call. A tiny, generic,
documented alias table for a small canonical vocabulary the selectors
already reason about (category names, a few structural nouns). No personal
content is ever hardcoded here — only category/concept words.
"""

from __future__ import annotations

import re

# Bidirectional generic vocabulary — deliberately small. Add here only if a
# term is a structural/category concept, never a specific user's content.
GENERIC_ALIASES: dict[str, list[str]] = {
    "goal": ["目標"],
    "constraint": ["限制"],
    "project": ["專案", "項目"],
    "knowledge": ["知識"],
    "design": ["設計"],
    "ui": ["介面", "界面"],
    "mvp": ["MVP"],
}

# Category-level routing (option A): if the request names a category concept
# in either language, that category gets a relevance boost regardless of
# whether the item's own content happens to share a token with the request.
CATEGORY_HINTS: dict[str, list[str]] = {
    "GOAL": ["目標", "goal"],
    "CONSTRAINT": ["限制", "constraint"],
    "PROJECT": ["專案", "項目", "project"],
    "LANGUAGE": ["語言", "language"],
}

# Explicit "the user is asking about workspace knowledge in general" signal —
# used only as a small bounded fallback when normal lexical scoring finds
# nothing (see KnowledgeRetriever). Generic phrasing only.
_KNOWLEDGE_SEEKING_RE = re.compile(
    r"專案知識|知識庫|project\s*knowledge|workspace\s*knowledge|根據.*(知識|資料)",
    re.IGNORECASE,
)


def expand_tokens(tokens: set[str], text: str) -> set[str]:
    """Add canonical aliases for any generic vocabulary word present in text."""
    expanded = set(tokens)
    for en, zh_list in GENERIC_ALIASES.items():
        hit = en in tokens or any(z in text for z in zh_list)
        if hit:
            expanded.add(en)
            expanded.update(z.lower() for z in zh_list)
    return expanded


def detect_category_hints(request_text: str) -> set[str]:
    """Which PersonalContext categories does this request explicitly name,
    in either language? Category-level routing, not content matching."""
    text = request_text or ""
    lowered = text.lower()
    hints: set[str] = set()
    for category, words in CATEGORY_HINTS.items():
        for w in words:
            if (w.isascii() and w.lower() in lowered) or (not w.isascii() and w in text):
                hints.add(category)
                break
    return hints


def has_knowledge_seeking_intent(request_text: str) -> bool:
    return bool(_KNOWLEDGE_SEEKING_RE.search(request_text or ""))
