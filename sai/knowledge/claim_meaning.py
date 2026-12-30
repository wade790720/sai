"""Which claims repeat each other. No model call.

Two claims repeat each other when they cite the same set of support sources and the
wording is the same after a light normalize, or the token sets overlap enough and the
claim guards agree. A model may say so of other pairs (claim_wordings.py). Anything
unsure stays two claims.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from itertools import chain
from typing import TYPE_CHECKING, Any, NamedTuple

if TYPE_CHECKING:
    from sai.knowledge.claim_models import ClaimVersion
    from sai.knowledge.claims import Claim, EvidenceRef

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


#: A number, a word, or one character of Chinese or of a sign. Only spaces and the marks of a sentence are left out.
_WORD = re.compile(r"""[0-9]+(?:\.[0-9]+)?|[^\W\d_\u4e00-\u9fff]+|[^\s,.;:!?"'()]""")


def stands_in(text: str, quotes: Iterable[str]) -> bool:
    """Whether the whole of `text` stands in one of these quotes, word for word and in that order."""

    def words(said: str) -> str:
        return f" {' '.join(_WORD.findall(normalize_claim_text(said)))} "

    own = words(text)
    return bool(own.strip()) and any(own in words(quote) for quote in quotes)


def token_jaccard(text_a: str, text_b: str) -> float:
    return _jaccard(claim_tokens(text_a), claim_tokens(text_b))


def _jaccard(left: set[str], right: set[str]) -> float:
    if not left and not right:
        return 1.0
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


class _Reading(NamedTuple):
    """One wording, read once however many others it is compared with."""

    guard: dict[str, Any]
    text: str
    tokens: set[str]


def _read(text: str) -> _Reading:
    from sai.runtime.support import claim_guard

    return _Reading(claim_guard(text), normalize_claim_text(text), claim_tokens(text))


def _same_wording(left: _Reading, right: _Reading) -> bool:
    """False when a guard could not be read, or the two wordings differ on it."""
    if not left.guard["ok"] or left.guard != right.guard or not left.text or not right.text:
        return False
    return left.text == right.text or _jaccard(left.tokens, right.tokens) >= JACCARD_SAME


def same_claim_meaning(text_a: str, sources_a: frozenset[str], text_b: str, sources_b: frozenset[str]) -> bool:
    """Same support-source set and the same wording under the rules above."""
    return bool(sources_a) and sources_a == sources_b and _same_wording(_read(text_a), _read(text_b))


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


def fold_order(claim: Claim | ClaimVersion) -> tuple[bool, str]:
    """The claim that stands for its other wordings comes first: the person's own, then the oldest."""
    return claim.status != "confirmed", claim.at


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
    by_sources: dict[frozenset[str], list[tuple[str, _Reading]]] = {}
    folded: dict[str, str] = {}
    for claim_id, text, sources in rows:
        split = (apart or {}).get(claim_id, ())
        near = by_sources.setdefault(sources, []) if sources else []
        said = _read(text)
        rule = next((head for head, other in near if head not in split and _same_wording(said, other)), None)
        judged = [other for other in (same or {}).get(claim_id, ()) if other in heads and other not in split]
        match = min([*judged, *([rule] if rule else [])], key=heads.__getitem__, default=None)
        if match is None:
            heads[claim_id] = len(heads)
            near.append((claim_id, said))
        else:
            folded[claim_id] = match
    return folded
