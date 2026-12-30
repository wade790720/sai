"""Personal Context read as claims (ADR-107): nothing is stored here."""

from __future__ import annotations

from typing import Any

from sai.knowledge.claim_models import ClaimStatus, sha
from sai.knowledge.claims import (
    ACTIONS,
    ARCHIVED,
    CANDIDATE,
    CONFIRMED,
    REJECTED,
    Claim,
    ClaimError,
    EvidenceRef,
    EvidenceView,
    _clean_text,
    derive_source_check,
)
from sai.runtime import support
from sai.runtime.self_admission import ADMITTED_STATUS
from sai.vocabulary import CANDIDATE_STATUS, CONFIRMED_STATUS, REJECTED_STATUS

PERSONAL_SCOPE = "personal_context"
_PC_STATUS: dict[str, ClaimStatus] = {
    CANDIDATE_STATUS: CANDIDATE,
    ADMITTED_STATUS: CONFIRMED,
    CONFIRMED_STATUS: CONFIRMED,
    REJECTED_STATUS: REJECTED,
}
_PC_FROM = {
    "confirm": {CANDIDATE, CONFIRMED},
    "correct": {CANDIDATE, CONFIRMED, REJECTED},
    "reject": {CANDIDATE, CONFIRMED},
    "archive": {CANDIDATE, CONFIRMED},
}


def _pc_chains(store: Any, workspace_id: str) -> dict[str, list[Any]]:
    items = {i.id: i for i in store.list_all(workspace_id=workspace_id)}
    superseded = {i.supersedes for i in items.values() if i.supersedes in items}
    chains: dict[str, list[Any]] = {}
    for head in items.values():
        if head.id in superseded:
            continue
        chain, item, seen = [head], head, {head.id}
        while item.supersedes in items and item.supersedes not in seen:
            item = items[item.supersedes]
            seen.add(item.id)
            chain.append(item)
        chain.reverse()
        chains[chain[0].id] = chain
    return chains


def _pc_status(head: Any) -> ClaimStatus:
    if head.lifecycle == REJECTED_STATUS:
        return REJECTED
    if head.status != "active":
        return ARCHIVED
    if head.needs_reconfirmation:
        return CANDIDATE
    return _PC_STATUS.get(head.lifecycle, CANDIDATE)


def _pc_claim(root_id: str, chain: list[Any], tenant_id: str) -> Claim:
    head = chain[-1]
    refs = [
        EvidenceView(
            id=sha(root_id, run)[:16],
            side="support",
            ref=EvidenceRef(source_id=str(run), quote="", independence_key=str(run), origin="conversation"),
            quote_check={"label": support.UNCHECKED, "basis": "conversation"},
            support_label=support.UNCHECKED,
            set_by=None,
            model_label=None,
            model=None,
            support_version=support.SUPPORT_VERSION,
            source_rev=None,
            current=True,
            counted=None,
            at=head.updated_at,
            source_check=derive_source_check(None, str(run), None),
        )
        for run in head.source_run_ids
    ]
    return Claim(
        id=root_id,
        tenant_id=tenant_id,
        version=len(chain),
        text=head.content,
        status=_pc_status(head),
        review="none",
        region_ids=[],
        conditions=[],
        support=refs,
        counter=[],
        support_count=0,
        quote_only_count=0,
        mismatch_count=0,
        counter_count=0,
        at=head.updated_at,
        evidence_at=head.updated_at if refs else None,
    )


def personal_context_claims(store: Any, workspace_id: str, category: str | None = None) -> list[Claim]:
    cat = str(category or "").upper()
    return [
        _pc_claim(root, chain, workspace_id)
        for root, chain in _pc_chains(store, workspace_id).items()
        if not cat or chain[-1].category == cat
    ]


def personal_context_get(store: Any, workspace_id: str, claim_id: str) -> Claim:
    chain = _pc_chains(store, workspace_id).get(claim_id)
    if chain is None:
        raise ClaimError("not_found", 404)
    return _pc_claim(claim_id, chain, workspace_id)


def personal_context_claim_ids(store: Any, workspace_id: str) -> dict[str, tuple[str, int]]:
    """{current item id: (claim id, version)}, so a view of the items can act through the claim contract."""
    return {chain[-1].id: (root, len(chain)) for root, chain in _pc_chains(store, workspace_id).items()}


def personal_context_act(
    store: Any, workspace_id: str, claim_id: str, action: str, version: int, text: Any = None, seen: bool | None = None
) -> Claim:
    """The Owner's action, checked against the chain length. seen: the body_limit mark shown beside a confirmed item."""
    if action not in ACTIONS:
        raise ClaimError("bad_action", 400)
    if action in ("retire", "restore"):
        raise ClaimError("not_supported_for_personal_context", 400)
    new_text = _clean_text(text) if action == "correct" else None
    with store._write:
        chain = _pc_chains(store, workspace_id).get(claim_id)
        if chain is None:
            raise ClaimError("not_found", 404)
        if version != len(chain):
            raise ClaimError("stale_version", 409, version=len(chain))
        head = chain[-1]
        status = _pc_status(head)
        if action == "archive" and status == REJECTED:
            raise ClaimError("not_supported_for_personal_context", 400)
        if status not in _PC_FROM[action]:
            raise ClaimError("bad_transition", 409, current=status)
        if action == "confirm" and status == CANDIDATE:
            store.confirm(head.id, limit_shown=seen)
        elif action == "correct":
            try:
                store.correct(head.id, content=new_text, title=(new_text or "")[:40])
            except KeyError:
                raise ClaimError("bad_transition", 409, current=status) from None
        elif action == "reject":
            store.reject(head.id)
        elif action == "archive":
            store.deactivate(head.id)
    return personal_context_get(store, workspace_id, claim_id)


__all__ = [
    "PERSONAL_SCOPE",
    "personal_context_act",
    "personal_context_claim_ids",
    "personal_context_claims",
    "personal_context_get",
]
