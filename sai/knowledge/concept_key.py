"""Deterministic concept identity (KNOWLEDGE-MERGE-001).

Two wordings are the same concept when this key matches. The key is NFKC,
casefold, the OpenCC traditional-to-simplified character table
(INGEST-CLEAN-001, shared with lexical matching), then punctuation and
whitespace removed. An explicit synonym table folds names the character
table cannot (人工智慧 / 人工智能 / AI). Nothing here asks a model, and
nothing here merges records that already exist.
"""

from __future__ import annotations

import re
import unicodedata

from sai.text_fold import fold_script

# `+` and `#` right after a letter or digit carry meaning (C++, C#, F#) and stay.
_PUNCT = re.compile(r"(?<![\w+#])[+#]+|[^\w+#]+", re.UNICODE)


# Each group collapses to the normalized form of its first member.
_SYNONYM_GROUPS: tuple[tuple[str, ...], ...] = (
    ("人工智慧", "人工智能", "ai"),
    ("定價", "价格", "pricing"),
)


def normalize(text: str) -> str:
    """NFKC, casefold, traditional-to-simplified, then drop punctuation and whitespace."""
    folded = unicodedata.normalize("NFKC", str(text or "")).casefold()
    folded = fold_script(folded)
    return _PUNCT.sub("", folded)


def _synonym_index() -> dict[str, str]:
    index: dict[str, str] = {}
    for group in _SYNONYM_GROUPS:
        canon = normalize(group[0])
        if not canon:
            continue
        for name in group:
            key = normalize(name)
            if key:
                index[key] = canon
    return index


_SYNONYMS = _synonym_index()


def concept_key(text: str) -> str:
    """The identity key. Empty when the wording has no letters or digits left."""
    base = normalize(text)
    if not base:
        return ""
    return _SYNONYMS.get(base, base)


def same_concept(left: str, right: str) -> bool:
    """True only when both wordings survive normalization and share a key."""
    key = concept_key(left)
    return bool(key) and key == concept_key(right)
