"""Which claims repeat each other. No model call.

Two claims repeat each other when they cite the same set of support sources and the
wording is the same after a light normalize, or the token sets overlap enough and the
claim guards agree. A model may say so of other pairs (claim_wordings.py). Anything
unsure stays two claims.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Collection, Iterator, Mapping, Sequence
from itertools import chain
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sai.knowledge.claims import EvidenceRef

JACCARD_SAME = 0.92
ASK = 0.3
MIN_SHARED = 2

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


def related(texts: Sequence[str]) -> Iterator[tuple[int, int, float]]:
    """Every ordered pair of texts that shares enough content words for a model to compare, with the shared part."""
    from sai.runtime.support import _content

    words = [_content(text) for text in texts]
    holders: dict[str, list[int]] = {}
    for n, own in enumerate(words):
        for word in own:
            holders.setdefault(word, []).append(n)
    for n, own in enumerate(words):
        shared = Counter(chain.from_iterable(holders[word] for word in own))
        for m in sorted(shared):
            near = shared[m] / min(len(own), len(words[m]))
            if m != n and shared[m] >= MIN_SHARED and near >= ASK:
                yield n, m, near


def fold_claims(
    rows: Sequence[tuple[str, str, frozenset[str]]],
    same: Mapping[str, Collection[str]] | None = None,
    apart: Mapping[str, Collection[str]] | None = None,
) -> dict[str, str]:
    """Claim id to the first claim it repeats. Rows are (id, text, sources), the claim to keep first. `same` names,
    per claim, the claims a model read as the same, whatever their sources. `apart` names the claims the person said
    are not the same, and wins over both rules.

    A claim joins only a head it matches directly. A chain does not pull in a third claim.
    """
    heads: dict[str, int] = {}
    by_sources: dict[frozenset[str], list[tuple[str, str, frozenset[str]]]] = {}
    folded: dict[str, str] = {}
    for row in rows:
        split = (apart or {}).get(row[0], ())
        near = by_sources.setdefault(row[2], [])
        rule = next((h[0] for h in near if h[0] not in split and same_claim_meaning(*row[1:], *h[1:])), None)
        judged = [other for other in (same or {}).get(row[0], ()) if other in heads and other not in split]
        match = min([*judged, *([rule] if rule else [])], key=heads.__getitem__, default=None)
        if match is None:
            heads[row[0]] = len(heads)
            near.append(row)
        else:
            folded[row[0]] = match
    return folded
