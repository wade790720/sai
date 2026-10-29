"""Deterministic concept identity (KNOWLEDGE-MERGE-001).

Two wordings are the same concept when this key matches. The key is NFKC,
casefold, a fixed traditional-to-simplified table, then punctuation and
whitespace removed. An explicit synonym table folds names the character
table cannot (人工智慧 / 人工智能 / AI). Nothing here asks a model, and
nothing here merges records that already exist.
"""

from __future__ import annotations

import re
import unicodedata

# Traditional, then simplified. This is the project's unification table,
# not a claim that every character is covered.
_PAIRS = (
    "價价", "國国", "學学", "義义", "術术", "體体", "與与", "為为", "這这", "個个",
    "們们", "來来", "對对", "時时", "間间", "發发", "現现", "經经", "過过", "還还",
    "點点", "開开", "關关", "問问", "題题", "實实", "際际", "認认", "識识", "語语",
    "說说", "話话", "書书", "長长", "門门", "東东", "車车", "電电", "腦脑", "網网",
    "頁页", "頭头", "從从", "後后", "會会", "應应", "該该", "無无", "機机", "構构",
    "標标", "準准", "確确", "區区", "別别", "類类", "種种", "數数", "據据", "質质",
    "變变", "進进", "達达", "運运", "動动", "產产", "業业", "務务", "觀观", "論论",
    "證证", "麼么", "裡里", "臺台", "廣广", "條条", "於于", "並并", "將将", "庫库",
    "圖图", "記记", "錄录", "訊讯", "資资", "計计", "劃划", "習习", "練练", "讀读",
    "寫写", "聽听", "見见", "請请", "讓让", "給给",
)

# `+` and `#` right after a letter or digit carry meaning (C++, C#, F#) and stay.
_PUNCT = re.compile(r"(?<![\w+#])[+#]+|[^\w+#]+", re.UNICODE)


def _trad_table() -> dict[int, str]:
    table: dict[int, str] = {}
    for pair in _PAIRS:
        if len(pair) != 2:
            raise RuntimeError(f"concept key pair must be two characters: {pair!r}")
        table[ord(pair[0])] = pair[1]
    return table


_TRAD = _trad_table()

# Each group collapses to the normalized form of its first member.
_SYNONYM_GROUPS: tuple[tuple[str, ...], ...] = (
    ("人工智慧", "人工智能", "ai"),
    ("定價", "价格", "pricing"),
)


def normalize(text: str) -> str:
    """NFKC, casefold, traditional-to-simplified, then drop punctuation and whitespace."""
    folded = unicodedata.normalize("NFKC", str(text or "")).casefold()
    folded = folded.translate(_TRAD)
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
