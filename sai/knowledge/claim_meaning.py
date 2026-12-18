"""Same-source wording check for claims. No model call.

Two claims repeat each other when they cite the same set of support sources and the
wording is the same after a light normalize, or the token sets overlap enough and the
claim guards agree. Anything unsure stays two claims.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sai.knowledge.claims import Claim, EvidenceRef

JACCARD_SAME = 0.92

# Full-width punctuation only. Digits and letters stay, so a width change there
# still goes through claim_text_key.
_FOLD = str.maketrans(
    {
        "，": ",",
        "。": ".",
        "、": ",",
        "；": ";",
        "：": ":",
        "！": "!",
        "？": "?",
        "（": "(",
        "）": ")",
        "「": '"',
        "」": '"',
        "『": '"',
        "』": '"',
        "．": ".",
        "％": "%",
        "　": " ",
    }
)
_TOKEN = re.compile(r"[0-9]+(?:\.[0-9]+)?%?|[a-z0-9]+|[\u4e00-\u9fff]")


def normalize_claim_text(text: str) -> str:
    """Strip, collapse whitespace, fold full-width punctuation, casefold."""
    return " ".join(str(text or "").translate(_FOLD).split()).casefold()


def claim_tokens(text: str) -> set[str]:
    """Numbers, ASCII words, and one token per CJK character. No segmenter."""
    return set(_TOKEN.findall(normalize_claim_text(text)))


def token_jaccard(text_a: str, text_b: str) -> float:
    left, right = claim_tokens(text_a), claim_tokens(text_b)
    if not left and not right:
        return 1.0
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def guards_agree(text_a: str, text_b: str) -> bool:
    """False when a guard could not be read, or the two wordings differ on it."""
    from sai.runtime.support import claim_guard

    left, right = claim_guard(text_a), claim_guard(text_b)
    if not left.get("ok") or not right.get("ok"):
        return False
    return {k: v for k, v in left.items() if k != "ok"} == {k: v for k, v in right.items() if k != "ok"}


def same_claim_meaning(text_a: str, sources_a: frozenset[str], text_b: str, sources_b: frozenset[str]) -> bool:
    """Same support-source set and the same wording under the rules above."""
    if not sources_a or sources_a != sources_b:
        return False
    if not guards_agree(text_a, text_b):
        return False
    left, right = normalize_claim_text(text_a), normalize_claim_text(text_b)
    if not left or not right:
        return False
    if left == right:
        return True
    return token_jaccard(text_a, text_b) >= JACCARD_SAME


def proposal_sources(refs: Sequence[EvidenceRef], sides: Sequence[str]) -> frozenset[str]:
    """Support source ids. When a proposal has none, every source id it names."""
    support = [ref.source_id for ref, side in zip(refs, sides) if side == "support" and ref.source_id]
    if support:
        return frozenset(support)
    return frozenset(ref.source_id for ref in refs if ref.source_id)


def fold_claims(rows: list[tuple[str, str, str, frozenset[str]]]) -> dict[str, str]:
    """Later claim id to the earliest claim it repeats. Rows are (id, at, text, sources).

    A claim joins only a head it matches directly. A chain does not pull in a third claim.
    """
    heads: list[tuple[str, str, str, frozenset[str]]] = []
    folded: dict[str, str] = {}
    for row in sorted(rows, key=lambda item: (item[1], item[0])):
        match = next((head for head in heads if same_claim_meaning(row[2], row[3], head[2], head[3])), None)
        if match is None:
            heads.append(row)
        else:
            folded[row[0]] = match[0]
    return folded


def fold_claim_views(claims: Sequence[Claim]) -> dict[str, str]:
    """fold_claims for claim views. Sources are the current support evidence."""
    rows: list[tuple[str, str, str, frozenset[str]]] = []
    for claim in claims:
        sources = frozenset(ev.ref.source_id for ev in claim.support if ev.current and ev.ref.source_id)
        rows.append((claim.id, claim.at, claim.text, sources))
    return fold_claims(rows)
