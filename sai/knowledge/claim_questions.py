"""The only thing the person is asked about claims: two sources that a model read as opposite (ADR-137)."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import TYPE_CHECKING

from sai.knowledge.claim_models import Question

if TYPE_CHECKING:
    from sai.knowledge.claim_state import ClaimState
    from sai.knowledge.claims import Claim, EvidenceView


def mark_questions(
    views: Sequence[Claim], folds: Mapping[str, str], readable: Callable[[EvidenceView], bool], state: ClaimState
) -> None:
    """Sets `question` on the claims to ask about, one per pair of claims. `views` are all claims of the store, and
    `folds` gives the claim a wording belongs to. A pair is settled when the person decided either claim after the
    model read the two, by the order of the claims log."""

    def head(claim_id: str) -> str:
        return folds.get(claim_id, claim_id)

    ops = list(state.op_ids)
    decided: dict[str, int] = {}
    holders: dict[tuple[str, str], set[str]] = {}
    for c in views:
        if c.status != "candidate":
            decided[head(c.id)] = max(state.version_op[(c.id, c.version)], decided.get(head(c.id), -1))
        for e in c.support:
            holders.setdefault((e.ref.source_id, e.ref.quote), set()).add(head(c.id))
    seen: set[frozenset[str]] = set()
    for c in views:
        said = next((e for e in c.support if e.counted == "support" and readable(e)), None)
        if said is None or c.status not in ("candidate", "confirmed"):
            continue
        for e in (*c.support, *c.counter):
            if e.counted != "counter" or e.ref.independence_key == said.ref.independence_key or not readable(e):
                continue
            read = state.read_op(e.id)
            sides = {head(c.id), *holders.get((e.ref.source_id, e.ref.quote), ())}
            pairs = {frozenset((head(c.id), other)) for other in sides - {head(c.id)} or {e.id}}
            if pairs & seen or any(decided.get(side, -1) >= read for side in sides):
                continue
            seen |= pairs
            c.question = Question(said=said.id, against=e.id, at=e.labeled_at or e.at, op=ops[read])
            break
