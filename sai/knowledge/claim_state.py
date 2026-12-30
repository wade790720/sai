"""The claims file folded into memory: which rows an op may add, and the state after it."""

from __future__ import annotations

from copy import copy
from typing import TYPE_CHECKING, Any

from sai.knowledge.claim_models import ClaimSupport, ClaimVersion, claim_keys

if TYPE_CHECKING:
    from sai.knowledge.claims import ClaimEvidence, ClaimOp


class ClaimState:
    def __init__(self) -> None:
        self.versions: dict[str, list[ClaimVersion]] = {}
        self.version_op: dict[tuple[str, int], int] = {}
        self.evidence: dict[str, ClaimEvidence] = {}
        self.evidence_op: dict[str, int] = {}
        self.evidence_of: dict[str, list[ClaimEvidence]] = {}
        self.support: dict[str, list[tuple[int, ClaimSupport]]] = {}
        self.op_ids: dict[str, int] = {}
        self.invalid: list[dict[str, str]] = []
        self.integrity = {"skipped_lines": 0, "duplicate_ops": 0, "invalid_ops": 0}
        self.count = 0
        self._fresh: dict[str, tuple[str, str]] = {}
        #: The wordings and quotes that `shown` left out.
        self.left_out: set[str] = set()

    def keys_of(self, v: ClaimVersion) -> set[tuple[str, str]]:
        fresh = self._fresh.get(v.text)
        if fresh is None:
            text_key, _, guard_key = claim_keys(v.text)
            fresh = self._fresh[v.text] = (text_key, guard_key)
        return {(v.text_key, v.guard_key), fresh}

    def current(self, claim_id: str) -> ClaimVersion | None:
        rows = self.versions.get(claim_id)
        return rows[-1] if rows else None

    def latest_support(self, evidence_id: str, upto: int | None = None) -> ClaimSupport | None:
        rows = [row for idx, row in self.support.get(evidence_id, []) if upto is None or idx <= upto]
        return rows[-1] if rows else None

    def read_op(self, evidence_id: str) -> int:
        """The op in which the evidence got its present label, or came in."""
        rows = self.support.get(evidence_id)
        return rows[-1][0] if rows else self.evidence_op[evidence_id]


def _written_from(state: ClaimState, rows: list[ClaimVersion], at: int) -> set[str]:
    """The sources that came with the wording of version `at`. The person's own wording comes with none."""
    first = at
    while first and rows[first - 1].text == rows[at].text:
        first -= 1
    claim_id, op = rows[at].id, state.version_op[(rows[at].id, rows[first].version)]
    return {ev.ref.source_id for ev in state.evidence_of.get(claim_id, []) if state.evidence_op[ev.id] == op}


def shown(state: ClaimState, library: Any) -> ClaimState:
    """`state`, which was read for this one answer, without what a Personal file gave (ADR-156): the quotes from it, and
    each wording that Sai wrote with it among the sources. The person's own wording of a claim stays."""
    if getattr(library, "choices", None) is None:
        return state
    from sai.knowledge.personal_only import personal_only

    personal = personal_only(library).among({ev.ref.source_id for ev in state.evidence.values()})
    if not personal:
        return state
    for claim_id, rows in list(state.versions.items()):
        kept = [row for at, row in enumerate(rows) if personal.isdisjoint(_written_from(state, rows, at))]
        state.left_out |= {row.text for row in rows} - {row.text for row in kept}
        state.versions[claim_id] = kept
        if rows[-1] not in kept:
            del state.versions[claim_id]
    for claim_id, found in state.evidence_of.items():
        state.left_out |= {ev.ref.quote for ev in found if ev.ref.source_id in personal}
        state.evidence_of[claim_id] = [ev for ev in found if ev.ref.source_id not in personal]
    said = {ev.ref.quote for found in state.evidence_of.values() for ev in found}
    state.left_out -= said | {row.text for rows in state.versions.values() for row in rows}
    return state


def shown_ids(state: ClaimState, library: Any) -> set[str]:
    """The claims that `shown` keeps. `state` stays as it is."""
    own = copy(state)
    own.versions, own.evidence_of, own.left_out = dict(state.versions), dict(state.evidence_of), set()
    return set(shown(own, library).versions)


def check_op(op: ClaimOp, state: ClaimState, tenant_id: str) -> str | None:
    rows: list[ClaimVersion | ClaimEvidence | ClaimSupport] = [*op.claims, *op.claim_evidence, *op.claim_support]
    if op.tenant_id != tenant_id or any(r.tenant_id != tenant_id for r in rows):
        return "tenant_id mismatch"
    seen_versions: dict[str, int] = {}
    for cv in op.claims:
        expected = len(state.versions.get(cv.id, [])) + seen_versions.get(cv.id, 0) + 1
        if cv.version != expected:
            return f"claim {cv.id} version {cv.version}, expected {expected}"
        seen_versions[cv.id] = seen_versions.get(cv.id, 0) + 1
    claim_ids = set(state.versions) | set(seen_versions)
    evidence_ids = set(state.evidence) | {e.id for e in op.claim_evidence}
    for ev in op.claim_evidence:
        if ev.claim_id not in claim_ids:
            return f"evidence {ev.id} names unknown claim {ev.claim_id}"
        if ev.id in state.evidence:
            return f"evidence {ev.id} already exists"
    for sup in op.claim_support:
        if sup.evidence_id not in evidence_ids:
            return f"support names unknown evidence {sup.evidence_id}"
    return None


def apply_op(op: ClaimOp, state: ClaimState) -> None:
    idx = state.count
    state.count += 1
    state.op_ids[op.op_id] = idx
    for cv in op.claims:
        state.versions.setdefault(cv.id, []).append(cv)
        state.version_op[(cv.id, cv.version)] = idx
    for ev in op.claim_evidence:
        state.evidence[ev.id] = ev
        state.evidence_op[ev.id] = idx
        state.evidence_of.setdefault(ev.claim_id, []).append(ev)
    for sup in op.claim_support:
        state.support.setdefault(sup.evidence_id, []).append((idx, sup))
