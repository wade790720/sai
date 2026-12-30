"""The claims file folded into memory: which rows an op may add, and the state after it."""

from __future__ import annotations

from typing import TYPE_CHECKING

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
