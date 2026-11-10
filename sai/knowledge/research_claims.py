"""Research Save → claim store (SAI-320 / ADR-124).

The person's explicit Save on a research claim writes a ClaimStore candidate with
EvidenceRef.origin=research. CandidateKind.CLAIM is gone.
"""

from __future__ import annotations

from typing import Any, Optional

from sai.knowledge.claims import Claim, ClaimStore, EvidenceRef, ResearchBlock, SUPPORTED, FAILED


def _quote_check(entry: dict[str, Any], *, source_id: str, for_current: bool) -> dict[str, Any]:
    """Reuse the research row's quote_found as a store quote_check shape."""
    ok = bool(entry.get("quote_found")) and for_current
    quote = str(entry.get("quote") or "")
    return {
        "label": SUPPORTED if ok else FAILED,
        "basis": "research_quote" if for_current else "ORIGINAL_CLAIM_ONLY",
        "checks": [{"source_id": source_id, "quote": quote[:300] or None, "ok": ok,
                    "reason": None if ok else ("the quote is for other words" if not for_current
                                               else "the quote was not found")}],
    }


def propose_from_research(store: ClaimStore, preview: dict[str, Any]) -> dict[str, Any]:
    """Write the previewed research claim into the claim store.

    Returns {claim, existing, candidate} where candidate is a thin compatibility
    view the research dialog still reads (id / title / status).
    """
    text = str(preview["wording"])
    rid = str(preview["research_run_id"])
    idx = int(preview["claim_index"])
    edited = bool(preview.get("edited"))
    for_current = not edited
    # Always call propose so new evidence joins an equivalent live claim (Owner decision 1).
    prior_id = store.live_match_id(text)

    refs: list[EvidenceRef] = []
    checks: list[dict[str, Any]] = []
    sides: list[str] = []
    at = None

    def add(side: str, rows: list[dict[str, Any]], sources: list[dict[str, Any]]) -> None:
        by_cite = {s["cite_id"]: s for s in sources}
        for e in rows:
            cite = e.get("cite_id")
            src = by_cite.get(cite) if isinstance(cite, str) else None
            if src is None:
                continue
            source_id = str(src.get("source_ref") or src.get("content_hash") or cite)
            block = ResearchBlock(
                research_run_id=rid, claim_index=idx, cite_id=str(cite),
                evidence_status=preview.get("status"),
                evidence_scope=preview.get("evidence_scope"),
                limitations=list(preview.get("limitations") or []),
                unresolved=list(preview.get("unresolved") or []),
                actor_basis="ALLOWED_ORIGIN_LOCAL_SEAM", by="user", at=at,
            )
            refs.append(EvidenceRef(
                source_id=source_id,
                quote=str(e.get("quote") or "")[:300],
                independence_key=str(src.get("content_hash") or src.get("group") or source_id),
                origin="research",
                research=block,
            ))
            checks.append(_quote_check(e, source_id=source_id, for_current=for_current))
            sides.append(side)

    sources = list(preview.get("sources") or [])
    add("support", list(preview.get("supporting") or []), sources)
    add("counter", list(preview.get("challenging") or []), sources)

    if not refs:
        # Edited with no attachable evidence, or empty: still open a candidate with a lineage pointer.
        block = ResearchBlock(
            research_run_id=rid, claim_index=idx, cite_id=None,
            evidence_status=preview.get("status"),
            evidence_scope=preview.get("evidence_scope"),
            limitations=list(preview.get("limitations") or []),
            unresolved=list(preview.get("unresolved") or []),
            actor_basis="ALLOWED_ORIGIN_LOCAL_SEAM", by="user",
        )
        refs = [EvidenceRef(source_id=rid, quote="", independence_key=rid, origin="research", research=block)]
        checks = [{"label": FAILED, "basis": "ORIGINAL_CLAIM_ONLY" if edited else "NO_ELIGIBLE_EVIDENCE",
                   "checks": [{"source_id": rid, "quote": None, "ok": False, "reason": "lineage only"}]}]
        sides = ["support"]

    claim = store.propose(
        text, refs, checks, by="owner", sides=sides, override_rejected=True,
    )
    if claim is None:
        found = store.find_research_claim(rid, idx, text)
        if found is not None:
            return _result(found, existing=True)
        raise ValueError("CLAIM_NOT_WRITTEN")
    return _result(claim, existing=prior_id is not None and claim.id == prior_id)


def _result(claim: Claim, *, existing: bool) -> dict[str, Any]:
    body = claim.model_dump(mode="json")
    return {
        "claim": body,
        "existing": existing,
        # Compatibility for the research dialog and older tests that read candidate.id.
        "candidate": {
            "id": claim.id,
            "kind": "CLAIM",
            "status": claim.status.upper() if claim.status != "candidate" else "CANDIDATE",
            "title": claim.text,
            "governable": True,
        },
    }


__all__ = ["propose_from_research"]
