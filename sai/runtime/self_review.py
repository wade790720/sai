"""Self Review -> evidence-based Adjustment Proposal (MVP-005).

  Run -> Outcome -> run_history_is_trustworthy() -> Learned Experience
       -> Self Review -> AdjustmentProposal

Core safety principle: Proposal != Execution.

  Sai may say:    "I think this should change."   (AdjustmentProposal, PROPOSED)
  Sai may NEVER say: "I changed it."               — nothing here mutates
                                                       source, config, the
                                                       ModelRouter, Personal
                                                       Context, or Knowledge.

Evidence selection is deterministic (no LLM judging another LLM's output):
four small, explainable review classes over run_summary()/OutcomeRecord/
MemoryRecord fields already produced by MVP-001..004. A natural-language
phrasing pass (e.g. via Qwen) is an optional later cosmetic step on top of
this deterministic evidence — MVP-005 must work with zero model calls.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Optional

from sai.runtime.outcome import OutcomeRecord, OutcomeStore
from sai.runtime.proposal import AdjustmentProposal, ProposalStore
from sai.runtime.review import SelfReviewRecord, SelfReviewStatus, SelfReviewStore
from sai.runtime.stream import RuntimeEventPublisher

REVIEW_REPEATED_FAILURE = "REPEATED_FAILURE"
REVIEW_ROUTING_ISSUE = "ROUTING_ISSUE"
REVIEW_CONTEXT_ISSUE = "CONTEXT_ISSUE"
REVIEW_WORKFLOW_PATTERN = "WORKFLOW_PATTERN"

_NEGATIVE_OUTCOMES = frozenset({"REJECTED", "FAILURE"})
_EXPLICIT_CORRECTION_OUTCOMES = _NEGATIVE_OUTCOMES | {"CORRECTED"}
_POSITIVE_OUTCOMES = frozenset({"ACCEPTED", "SUCCESS"})

_REPEATED_FAILURE_MIN = 2
_ROUTING_ISSUE_MIN = 3
_CONTEXT_ISSUE_MIN = 2
_WORKFLOW_PATTERN_MIN = 2

_REVIEW_TARGET_SCOPE = {
    REVIEW_REPEATED_FAILURE: "WORKFLOW",
    REVIEW_ROUTING_ISSUE: "RUNTIME_ROUTING",
    REVIEW_CONTEXT_ISSUE: "CONTEXT_SELECTION",
    REVIEW_WORKFLOW_PATTERN: "WORKFLOW",
}

_ALLOWED_PROPOSAL_TRANSITIONS = frozenset({"APPROVED", "REJECTED"})

# PROPOSAL-ZH-TW-001 (same approach as A12 / learning.SUMMARY_KEYS): the
# structured data behind each English sentence, stored on new proposals so the
# UI can say it in the person's language. GET /v1/proposals passes these keys
# through and no other metadata. Old proposals are not backfilled.
PROPOSAL_TEXT_KEYS = (
    "review_class", "outcome_count", "outcome_type", "capability", "direction", "failed_provider", "suggested_target",
)


def _text_fields(review_type: str, evidence: dict[str, Any]) -> dict[str, Any]:
    return {
        "review_class": review_type,
        "outcome_count": int(evidence.get("count") or 0),
        "outcome_type": evidence.get("outcome_type"),
        "capability": evidence.get("capability"),
        # the outcome direction the evidence points at (as for a PATTERN)
        "direction": "positive" if review_type == REVIEW_WORKFLOW_PATTERN else "negative",
        "failed_provider": evidence.get("failed_provider"),
        # the provider the change suggests; only a ROUTING_ISSUE names one
        "suggested_target": evidence.get("successful_provider"),
    }


def public_metadata(metadata: dict[str, Any]) -> dict[str, Any]:
    return {k: metadata[k] for k in PROPOSAL_TEXT_KEYS if k in metadata}


def _truncate(text: str, limit: int) -> str:
    text = text or ""
    return text if len(text) <= limit else text[: max(0, limit - 1)].rstrip() + "…"


def _behavioral_confidence(count: int) -> float:
    """MVP-005 §9 — conservative, explainable, never near-certain for
    behavioral/user-preference inference."""
    if count <= 1:
        return 0.60
    if count == 2:
        return 0.65
    if count == 3:
        return 0.75
    return 0.80


def _objective_fault_confidence(count: int) -> float:
    """Directly-observed runtime faults may score a little higher than pure
    behavioral inference, but still bounded well short of certainty."""
    return min(0.85, 0.60 + 0.05 * count)


# --- deterministic review-class detectors -------------------------------------


def _detect_repeated_failure(
    outcome_by_run: dict[str, OutcomeRecord], summaries: dict[str, dict[str, Any]]
) -> Optional[tuple[str, dict[str, Any], float]]:
    negative = [(rid, o) for rid, o in outcome_by_run.items() if o.outcome_type in _NEGATIVE_OUTCOMES]
    if not negative:
        return None

    def _cap(rid: str) -> Optional[str]:
        return (summaries.get(rid) or {}).get("capability")

    groups: dict[Optional[str], list[tuple[str, OutcomeRecord]]] = defaultdict(list)
    for rid, o in negative:
        groups[_cap(rid)].append((rid, o))
    best_group = max(groups.values(), key=len, default=[])

    if len(best_group) >= _REPEATED_FAILURE_MIN:
        capability = _cap(best_group[0][0])
        evidence = {
            "outcome_type": "REJECTED",
            "capability": capability,
            "count": len(best_group),
            "run_ids": [rid for rid, _ in best_group],
            "outcome_ids": [o.id for _, o in best_group],
            "feedback_samples": [_truncate(o.feedback, 120) for _, o in best_group if o.feedback][:4],
        }
        return REVIEW_REPEATED_FAILURE, evidence, _behavioral_confidence(len(best_group))

    explicit = [
        (rid, o)
        for rid, o in negative
        if o.outcome_type in _EXPLICIT_CORRECTION_OUTCOMES and o.user_confirmed and (o.feedback or "").strip()
    ]
    if explicit:
        rid, o = explicit[0]
        evidence = {
            "outcome_type": o.outcome_type,
            "capability": _cap(rid),
            "count": 1,
            "run_ids": [rid],
            "outcome_ids": [o.id],
            "feedback_samples": [_truncate(o.feedback, 120)],
            "explicit_user_correction": True,
        }
        return REVIEW_REPEATED_FAILURE, evidence, 0.60

    return None


def _detect_routing_issue(summaries: dict[str, dict[str, Any]]) -> Optional[tuple[str, dict[str, Any], float]]:
    counter: dict[tuple[str, Optional[str]], list[str]] = defaultdict(list)
    successful_by_key: dict[tuple[str, Optional[str]], str] = {}
    for rid, s in summaries.items():
        if not s or not s.get("errors"):
            continue
        attempts = s.get("provider_attempts") or []
        failed_provider = attempts[0] if attempts else None
        if not failed_provider:
            continue
        key = (failed_provider, s.get("capability"))
        counter[key].append(rid)
        final = s.get("final_provider")
        if final and final != failed_provider:
            successful_by_key[key] = final

    for key, rids in counter.items():
        if len(rids) >= _ROUTING_ISSUE_MIN:
            failed_provider, capability = key
            evidence = {
                "failed_provider": failed_provider,
                "successful_provider": successful_by_key.get(key),
                "capability": capability,
                "count": len(rids),
                "run_ids": rids,
            }
            return REVIEW_ROUTING_ISSUE, evidence, _objective_fault_confidence(len(rids))
    return None


def _detect_context_issue(
    outcome_by_run: dict[str, OutcomeRecord], summaries: dict[str, dict[str, Any]]
) -> Optional[tuple[str, dict[str, Any], float]]:
    empty_context_negatives = []
    for rid, o in outcome_by_run.items():
        if o.outcome_type not in _NEGATIVE_OUTCOMES:
            continue
        s = summaries.get(rid) or {}
        if s.get("personal_context_used") or s.get("knowledge_used") or s.get("memory_used"):
            continue
        empty_context_negatives.append((rid, o))
    if len(empty_context_negatives) < _CONTEXT_ISSUE_MIN:
        return None
    capability = (summaries.get(empty_context_negatives[0][0]) or {}).get("capability")
    evidence = {
        "capability": capability,
        "count": len(empty_context_negatives),
        "run_ids": [rid for rid, _ in empty_context_negatives],
        "outcome_ids": [o.id for _, o in empty_context_negatives],
    }
    return REVIEW_CONTEXT_ISSUE, evidence, _behavioral_confidence(len(empty_context_negatives))


def _detect_workflow_pattern(
    outcome_by_run: dict[str, OutcomeRecord], summaries: dict[str, dict[str, Any]]
) -> Optional[tuple[str, dict[str, Any], float]]:
    positive = [(rid, o) for rid, o in outcome_by_run.items() if o.outcome_type in _POSITIVE_OUTCOMES]
    if len(positive) < _WORKFLOW_PATTERN_MIN:
        return None

    def _cap(rid: str) -> Optional[str]:
        return (summaries.get(rid) or {}).get("capability")

    groups: dict[Optional[str], list[tuple[str, OutcomeRecord]]] = defaultdict(list)
    for rid, o in positive:
        groups[_cap(rid)].append((rid, o))
    best_group = max(groups.values(), key=len, default=[])
    if len(best_group) < _WORKFLOW_PATTERN_MIN:
        return None
    capability = _cap(best_group[0][0])
    evidence = {
        "outcome_type": "ACCEPTED",
        "capability": capability,
        "count": len(best_group),
        "run_ids": [rid for rid, _ in best_group],
        "outcome_ids": [o.id for _, o in best_group],
    }
    return REVIEW_WORKFLOW_PATTERN, evidence, _behavioral_confidence(len(best_group))


# --- deterministic text templating (no LLM required) --------------------------


def _observation_text(review_type: str, evidence: dict[str, Any]) -> str:
    capability = evidence.get("capability") or "general"
    count = evidence.get("count", 0)
    if review_type == REVIEW_REPEATED_FAILURE:
        outcome_type = evidence.get("outcome_type", "REJECTED")
        return f"{count} {outcome_type} outcome(s) observed for {capability} tasks in this workspace."
    if review_type == REVIEW_ROUTING_ISSUE:
        return (
            f"Provider {evidence.get('failed_provider')} failed {count} time(s) for {capability} tasks; "
            f"{evidence.get('successful_provider') or 'a fallback'} succeeded instead."
        )
    if review_type == REVIEW_CONTEXT_ISSUE:
        return (
            f"{count} rejected/failed {capability} outcome(s) had no Personal Context, "
            "Workspace Knowledge, or Learned Experience retrieved."
        )
    if review_type == REVIEW_WORKFLOW_PATTERN:
        return f"{count} accepted/successful {capability} outcome(s) share the same workflow shape."
    return ""


def _proposed_change_text(review_type: str, evidence: dict[str, Any]) -> str:
    if review_type == REVIEW_REPEATED_FAILURE:
        return (
            "For future tasks in this capability/workspace, avoid a large/broad change in one step; "
            "prefer smaller, incrementally validated changes (reference -> confirm -> local test -> expand)."
        )
    if review_type == REVIEW_ROUTING_ISSUE:
        capability = evidence.get("capability") or "this capability"
        return (
            f"Prefer provider {evidence.get('successful_provider') or 'an alternative'} over "
            f"{evidence.get('failed_provider')} for {capability}."
        )
    if review_type == REVIEW_CONTEXT_ISSUE:
        capability = evidence.get("capability") or "this capability"
        return (
            f"Review why relevant Personal Context/Knowledge was not available for {capability}; "
            "consider declaring context or ingesting Knowledge for it."
        )
    if review_type == REVIEW_WORKFLOW_PATTERN:
        return "Consider formalizing this repeated successful sequence as an explicit Procedure Candidate."
    return ""


def _expected_benefit_text(review_type: str) -> str:
    return {
        REVIEW_REPEATED_FAILURE: "reduce wasted iterations and improve preference alignment",
        REVIEW_ROUTING_ISSUE: "fewer failed attempts and lower latency for this capability",
        REVIEW_CONTEXT_ISSUE: "more relevant answers for this capability",
        REVIEW_WORKFLOW_PATTERN: "a repeatable successful workflow becomes reusable",
    }.get(review_type, "")


def _risk_text(review_type: str) -> str:
    return {
        REVIEW_REPEATED_FAILURE: "may slow exploration or add process overhead",
        REVIEW_ROUTING_ISSUE: "the alternative provider may have different cost/quality trade-offs",
        REVIEW_CONTEXT_ISSUE: "added context increases prompt size/cost",
        REVIEW_WORKFLOW_PATTERN: "may not generalize to a different kind of task",
    }.get(review_type, "")


def _impact_text(evidence: dict[str, Any]) -> str:
    capability = evidence.get("capability") or "general"
    return f"Future {capability} tasks in this workspace."


# --- proposal deduplication (MVP-005 §17) --------------------------------------


def _proposal_signature(review_type: str, evidence: dict[str, Any], workspace_id: str) -> list[Any]:
    return [workspace_id, review_type, evidence.get("capability")]


def _create_or_update_proposal(
    *,
    proposals: ProposalStore,
    review: SelfReviewRecord,
    review_type: str,
    evidence: dict[str, Any],
    confidence: float,
    workspace_id: str,
) -> AdjustmentProposal:
    signature = _proposal_signature(review_type, evidence, workspace_id)
    existing = [
        p
        for p in proposals.list_by_status("PROPOSED", workspace_id=workspace_id, limit=1000)
        if p.metadata.get("signature") == signature
    ]
    if existing:
        target = existing[0]
        merged_run_ids = list(target.source_run_ids) + [
            rid for rid in (evidence.get("run_ids") or []) if rid not in target.source_run_ids
        ]
        old_outcomes = list(target.evidence.get("outcome_ids") or [])
        # The count and the English sentence are recomputed together, so the
        # zh-TW sentence (built from outcome_count) and the English one agree.
        merged = {
            **evidence,
            "run_ids": merged_run_ids,
            "count": len(merged_run_ids),
            "outcome_ids": old_outcomes + [o for o in evidence.get("outcome_ids") or [] if o not in old_outcomes],
        }
        return proposals.update_evidence(
            target.id,
            source_run_ids=merged_run_ids,
            confidence=max(target.confidence, confidence),
            extra_review_id=review.id,
            evidence=merged,
            observation=_observation_text(review_type, merged),
            text_fields=_text_fields(review_type, merged),
        )

    proposal = AdjustmentProposal(
        workspace_id=workspace_id,
        source_review_id=review.id,
        source_run_ids=list(evidence.get("run_ids") or []),
        observation=review.observation,
        evidence=evidence,
        proposed_change=_proposed_change_text(review_type, evidence),
        target_scope=_REVIEW_TARGET_SCOPE[review_type],
        expected_benefit=_expected_benefit_text(review_type),
        risk=_risk_text(review_type),
        confidence=confidence,
        requires_approval=True,  # MVP-005: automatic generation may only ever create PROPOSED
        status="PROPOSED",
        metadata={
            "signature": signature, "review_type": review_type, "review_ids": [review.id],
            **_text_fields(review_type, evidence),
        },
    )
    return proposals.append(proposal)


# --- main entry: Run/Outcome evidence -> SelfReview -> (AdjustmentProposal) ---


def generate_self_review(
    *,
    run_ids: list[str],
    workspace_id: str,
    events: RuntimeEventPublisher,
    outcomes: OutcomeStore,
    reviews: SelfReviewStore,
    proposals: ProposalStore,
) -> tuple[SelfReviewRecord, Optional[AdjustmentProposal]]:
    """Trust-gated, deterministic. Persists the SelfReviewRecord unconditionally
    (even a SKIPPED/INSUFFICIENT_EVIDENCE outcome is itself a real record of
    what was reviewed and why) and only ever creates a PROPOSED proposal when
    a deterministic review class actually matched (MVP-005 §4/§7/§8)."""
    run_ids = list(dict.fromkeys(run_ids))  # de-dupe, preserve order
    trustworthy_ids = [rid for rid in run_ids if events.run_history_is_trustworthy(rid)]
    untrustworthy_ids = [rid for rid in run_ids if rid not in trustworthy_ids]

    if not trustworthy_ids:
        review = reviews.append(
            SelfReviewRecord(
                workspace_id=workspace_id,
                source_run_ids=run_ids,
                outcome_ids=[],
                review_type=None,
                observation="No trustworthy Runtime History available among the given runs.",
                evidence={"untrustworthy_run_ids": untrustworthy_ids},
                impact="",
                confidence=0.0,
                review_status=SelfReviewStatus.SKIPPED.value,
            )
        )
        return review, None

    outcome_by_run: dict[str, OutcomeRecord] = {}
    summaries: dict[str, dict[str, Any]] = {}
    for rid in trustworthy_ids:
        o = outcomes.get_latest_for_run(rid, workspace_id=workspace_id)
        if o is not None:
            outcome_by_run[rid] = o
        summaries[rid] = events.run_summary(rid)

    outcome_ids = [o.id for o in outcome_by_run.values()]

    detection = (
        _detect_repeated_failure(outcome_by_run, summaries)
        or _detect_routing_issue(summaries)
        or _detect_context_issue(outcome_by_run, summaries)
        or _detect_workflow_pattern(outcome_by_run, summaries)
    )

    if detection is None:
        review = reviews.append(
            SelfReviewRecord(
                workspace_id=workspace_id,
                source_run_ids=trustworthy_ids,
                outcome_ids=outcome_ids,
                review_type=None,
                observation="Trustworthy evidence gathered but no deterministic review class matched.",
                evidence={"outcome_types": [o.outcome_type for o in outcome_by_run.values()]},
                impact="",
                confidence=0.0,
                review_status=SelfReviewStatus.INSUFFICIENT_EVIDENCE.value,
                metadata={"untrustworthy_run_ids": untrustworthy_ids} if untrustworthy_ids else {},
            )
        )
        return review, None

    review_type, evidence, confidence = detection
    review = reviews.append(
        SelfReviewRecord(
            workspace_id=workspace_id,
            source_run_ids=trustworthy_ids,
            outcome_ids=outcome_ids,
            review_type=review_type,
            observation=_observation_text(review_type, evidence),
            evidence=evidence,
            impact=_impact_text(evidence),
            confidence=confidence,
            review_status=SelfReviewStatus.COMPLETED.value,
            metadata={"untrustworthy_run_ids": untrustworthy_ids} if untrustworthy_ids else {},
        )
    )
    proposal = _create_or_update_proposal(
        proposals=proposals,
        review=review,
        review_type=review_type,
        evidence=evidence,
        confidence=confidence,
        workspace_id=workspace_id,
    )
    return review, proposal


# --- approve / reject seam (MVP-005 §14/§15/§21) -------------------------------


def approve_or_reject_proposal(proposals: ProposalStore, proposal_id: str, status: str) -> AdjustmentProposal:
    """The only allowed status transition. APPLIED is deliberately never a
    valid target here — approval records human intent, it does not execute
    anything; a future executor system would need its own seam."""
    status = str(status).upper()
    if status not in _ALLOWED_PROPOSAL_TRANSITIONS:
        raise ValueError(
            f"status must be one of {sorted(_ALLOWED_PROPOSAL_TRANSITIONS)} "
            "(APPLIED requires a future executor system, not this endpoint)"
        )
    proposal = proposals.get(proposal_id)
    if proposal is None:
        raise KeyError(proposal_id)
    return proposals.update_status(proposal_id, status)
