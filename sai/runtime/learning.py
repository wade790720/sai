"""Outcome -> Case -> Pattern/Procedure learning (MVP-004).

A single experience may create a CASE, but must never automatically become a
PATTERN or PROCEDURE without stronger evidence:

  1 trusted (run, Outcome) pair          -> CASE            (status OBSERVED, automatic)
  >= PATTERN_MIN_EVIDENCE similar CASEs  -> PATTERN CANDIDATE (status CANDIDATE, automatic)
  repeated successful sequence, curated  -> PROCEDURE CANDIDATE (status CANDIDATE, explicit seam only)

Candidate != accepted truth — nothing in this module ever sets status
CONFIRMED; that requires an explicit call to confirm_or_reject_memory().

Trust gate (mandatory): learning generation only runs when the run's
Runtime History is durably COMPLETE (sai.runtime.stream.
RuntimeEventPublisher.run_history_is_trustworthy). An Outcome may still be
stored against an incomplete/unknown run — only *learning generation* stops.

Declared fact vs learned observation stays a hard boundary: everything this
module writes is MemoryRecord (CASE/PATTERN/PROCEDURE) — never Personal
Context, never origin=DECLARED. "I prefer incremental changes" (declared) and
"three broad-redesign attempts were rejected" (observed) are not the same
kind of fact and must never be silently merged.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Any, Optional

from sai.runtime.lexical_bridge import expand_tokens, tokenize as _tokenize
from sai.runtime.memory import MemoryRecord, MemoryRecordKind, MemoryStore
from sai.runtime.outcome import OutcomeRecord

LEARNING_CREATED = "CREATED"
LEARNING_SKIPPED = "SKIPPED"

REASON_INCOMPLETE_HISTORY = "INCOMPLETE_RUNTIME_HISTORY"
REASON_UNTRUSTED_HISTORY = "UNTRUSTED_RUNTIME_HISTORY"

# MVP threshold (documented, per MVP-004 spec §8/§24): two similar trusted
# CASEs are enough evidence for a Pattern Candidate — never for auto-CONFIRMED.
PATTERN_MIN_EVIDENCE = 2

# Canonical lifecycle, defined in sai/vocabulary.py so Knowledge Candidates
# can share it without importing the runtime. Re-exported here because this is
# where MVP-004 put it and where callers look.
from sai.vocabulary import (  # noqa: E402
    CANDIDATE_STATUS,
    CONFIRMED_STATUS,
    OBSERVED_STATUS as CASE_STATUS,
    REJECTED_STATUS,
)

_CONFIRMABLE_KINDS = frozenset({MemoryRecordKind.PATTERN.value, MemoryRecordKind.PROCEDURE.value})
_ALLOWED_TRANSITIONS = frozenset({CONFIRMED_STATUS, REJECTED_STATUS})

_TRUNCATION_MARKER = "[truncated]"




def _truncate(text: str, limit: int) -> str:
    text = text or ""
    return text if len(text) <= limit else text[: max(0, limit - 1)].rstrip() + "…"


# --- CASE creation -----------------------------------------------------------

# A12: the structured data behind each English title/content, stored on new
# CASE and PATTERN records so the UI can say it in the person's language.
# GET /v1/memory passes these keys through and no other metadata. The
# English text itself is unchanged; old records are not backfilled.
SUMMARY_KEYS = ("kind", "capability", "outcome_type", "feedback", "learned", "blocked", "done", "case_count")


def _case_title(outcome: OutcomeRecord, run_summary: dict[str, Any]) -> str:
    capability = run_summary.get("capability") or "general"
    return f"{capability} run — {outcome.outcome_type}"


def _case_content(outcome: OutcomeRecord, run_summary: dict[str, Any]) -> str:
    # Bounded, safe summary fields only — never the raw prompt/response or
    # hidden chain-of-thought (MVP-004 §5/§6).
    parts = [f"Outcome: {outcome.result or outcome.outcome_type}."]
    fb = _truncate((outcome.feedback or "").strip(), 400)
    if fb:
        parts.append(f"User feedback: {fb}")
    return " ".join(parts)


def _case_metadata(outcome: OutcomeRecord, run_summary: dict[str, Any], workspace_id: str) -> dict[str, Any]:
    return {
        "kind": "run_case",
        "run_id": outcome.run_id,
        "outcome_id": outcome.id,
        "outcome_type": outcome.outcome_type,
        "result": outcome.result,
        "feedback": _truncate((outcome.feedback or "").strip(), 300),
        "personal_context_refs": list(run_summary.get("personal_context_used") or []),
        "knowledge_refs": list(run_summary.get("knowledge_used") or []),
        "provider": run_summary.get("final_provider"),
        "model": run_summary.get("final_model"),
        "capability": run_summary.get("capability"),
        "user_confirmed": bool(outcome.user_confirmed),
        "workspace_id": workspace_id,
    }


def _case_signature(case: MemoryRecord) -> tuple[str, Optional[str], Optional[str]]:
    """Deterministic grouping key for Pattern evidence — same workspace, same
    outcome direction, same capability. No embeddings, no LLM similarity."""
    md = case.metadata or {}
    return (case.workspace_id, md.get("outcome_type"), md.get("capability"))


def independence_keys(record: MemoryRecord) -> list[str]:
    """What makes an observation independent: run:<run_id> for a run Case,
    review:<date> for a review Case (ADR-068 N4); a Pattern lists its Cases' keys."""
    md = record.metadata or {}
    keys = [f"run:{r}" for r in (record.source_run_ids or []) if r]
    keys += [k for k in (md.get("independence_keys") or [md.get("independence_key")]) if isinstance(k, str) and k]
    return list(dict.fromkeys(keys))


# --- PATTERN candidate --------------------------------------------------------


def _pattern_confidence(evidence_count: int) -> float:
    """Simple, explainable — not a statistical claim (MVP-004 §9)."""
    if evidence_count <= 1:
        return 0.0
    if evidence_count == 2:
        return 0.55
    if evidence_count == 3:
        return 0.70
    return 0.80


def _pattern_title(signature: tuple[str, Optional[str], Optional[str]], evidence_count: int) -> str:
    _, outcome_type, capability = signature
    return f"{evidence_count} similar {outcome_type or 'outcome'} cases — {capability or 'general'}"


def _pattern_notes(cases: list[MemoryRecord]) -> list[str]:
    return [
        _truncate((c.metadata.get("feedback") or "").strip(), 120)
        for c in cases
        if (c.metadata or {}).get("feedback")
    ]


def _pattern_content(cases: list[MemoryRecord]) -> str:
    # Deterministic template + bounded evidence quotes — never LLM-authored
    # narrative (MVP-004 §8 forbids freeform pattern mining). The provider
    # model reasons over this evidence itself when Learned Experience is
    # later injected into a prompt.
    notes = _pattern_notes(cases)
    body = f"{len(cases)} CASEs in this workspace share the same outcome direction and capability."
    if notes:
        body += " Evidence feedback: " + " | ".join(notes)
    return body


def _maybe_create_pattern_candidate(
    memory: MemoryStore, workspace_id: str, new_case: MemoryRecord
) -> Optional[MemoryRecord]:
    signature = _case_signature(new_case)
    if not signature[1]:  # no outcome_type recorded on the case — nothing to group on
        return None

    matching = [
        c
        for c in memory.list_by_kind(MemoryRecordKind.CASE.value, workspace_id=workspace_id, limit=1000)
        if _case_signature(c) == signature
    ]
    # AUDIT-CORR-001 F02: evidence strength is the number of INDEPENDENT
    # source runs, not the number of CASE rows. Two CASEs produced by the same
    # run (a duplicate Outcome submission) are one observation, and counting
    # them twice manufactured a Pattern from a single run. ADR-068 N4: a review
    # Case has no run; its key is review:<date>, so revisions of one day's
    # review are one observation too.
    independent_runs = {key for case in matching for key in independence_keys(case)}
    if len(independent_runs) < PATTERN_MIN_EVIDENCE:
        return None

    signature_key = list(signature)
    existing = [
        p
        for p in memory.list_by_kind(MemoryRecordKind.PATTERN.value, workspace_id=workspace_id, limit=1000)
        if (p.metadata or {}).get("group_signature") == signature_key and p.status != REJECTED_STATUS
    ]
    if existing:
        # MVP: one live Pattern Candidate per group signature — never spammed
        # on every additional matching CASE (§8 "candidate, not accepted truth").
        return None

    # Keep one representative CASE per independent run so the recorded
    # evidence matches the count that crossed the threshold.
    seen_runs: set[str] = set()
    independent_cases = []
    for case in matching:
        run_id = next(iter(independence_keys(case)), None)
        if run_id is None or run_id in seen_runs:
            continue
        seen_runs.add(run_id)
        independent_cases.append(case)

    evidence_ids = [c.id for c in independent_cases]
    record = MemoryRecord(
        kind=MemoryRecordKind.PATTERN.value,
        workspace_id=workspace_id,
        # Every derived figure counts independent runs (F02) — otherwise a
        # duplicate Outcome inflates the title, the evidence list and, worst
        # of all, the confidence.
        title=_pattern_title(signature, len(independent_cases)),
        content=_pattern_content(independent_cases),
        status=CANDIDATE_STATUS,
        source_run_ids=[c.source_run_ids[0] for c in independent_cases if c.source_run_ids],
        metadata={
            "group_signature": signature_key,
            "evidence_case_ids": evidence_ids,
            "independent_run_count": len(independent_runs),
            "independence_keys": sorted(independent_runs),
            "confidence": _pattern_confidence(len(independent_cases)),
            "workspace_id": workspace_id,
            # A12: what the title and content say, as data.
            "kind": "pattern",
            "outcome_type": signature[1],
            "capability": signature[2],
            "case_count": len(independent_cases),
            "feedback": " | ".join(_pattern_notes(independent_cases)),
        },
    )
    return memory.append(record)


# --- main entry: Outcome -> (CASE, optional PATTERN) -------------------------


def generate_learning_from_outcome(
    *,
    outcome: OutcomeRecord,
    trustworthy: bool,
    history_status: str,
    run_summary: dict[str, Any],
    memory: MemoryStore,
) -> dict[str, Any]:
    """Trust-gated learning generation (MVP-004 §4/§5/§8).

    Outcome persistence is the caller's responsibility and happens
    unconditionally — only *learning generation* is gated here.
    """
    if getattr(outcome, "origin", "RUN") != "RUN":  # ADR-065: never learn from a run-less outcome
        return {"learning_status": LEARNING_SKIPPED, "reason": "not a run outcome", "case_id": None, "pattern_id": None}
    if not trustworthy:
        reason = REASON_INCOMPLETE_HISTORY if history_status == "INCOMPLETE" else REASON_UNTRUSTED_HISTORY
        return {"learning_status": LEARNING_SKIPPED, "reason": reason, "case_id": None, "pattern_id": None}

    workspace_id = outcome.workspace_id
    case = memory.append(
        MemoryRecord(
            kind=MemoryRecordKind.CASE.value,
            workspace_id=workspace_id,
            source_run_ids=[outcome.run_id],
            title=_case_title(outcome, run_summary),
            content=_case_content(outcome, run_summary),
            status=CASE_STATUS,
            metadata=_case_metadata(outcome, run_summary, workspace_id),
        )
    )
    pattern = _maybe_create_pattern_candidate(memory, workspace_id, case)
    return {
        "learning_status": LEARNING_CREATED,
        "reason": None,
        "case_id": case.id,
        "pattern_id": pattern.id if pattern else None,
    }


# --- ADR-068 N4: a daily review becomes a CASE only by the person's action ---

ORIGIN_DAILY_REVIEW = "DAILY_REVIEW"
REVIEW_CAPABILITY = "daily_review"


def review_case(memory: MemoryStore, review: Any) -> Optional[MemoryRecord]:
    """The Case already made from this review revision, if any."""
    for c in memory.list_by_kind(MemoryRecordKind.CASE.value, workspace_id=review.workspace_id, limit=100_000):
        md = c.metadata or {}
        if (md.get("origin") == ORIGIN_DAILY_REVIEW and md.get("review_id") == review.id
                and md.get("review_revision") == review.revision):
            return c
    return None


def generate_case_from_review(*, review: Any, memory: MemoryStore) -> dict[str, Any]:
    """One OBSERVED CASE per review revision (the caller checks review_case
    first). Not an Outcome path: a REFLECTION Outcome alone never gets here."""
    parts = []
    if review.learned:
        parts.append(f"Learned: {_truncate(review.learned, 500)}")
    if review.blocked:
        parts.append(f"Blocked: {_truncate(review.blocked, 500)}")
    if review.done:
        parts.append("Done: " + "; ".join(_truncate(d, 200) for d in review.done))
    case = memory.append(MemoryRecord(
        kind=MemoryRecordKind.CASE.value,
        workspace_id=review.workspace_id,
        source_run_ids=[],
        title=f"Daily review {review.date}",
        content=" ".join(parts),
        status=CASE_STATUS,
        metadata={
            "origin": ORIGIN_DAILY_REVIEW,
            "review_id": review.id,
            "review_revision": review.revision,
            "review_date": review.date,
            "independence_key": f"review:{review.date}",
            "outcome_type": "REFLECTION",
            "capability": REVIEW_CAPABILITY,
            "feedback": _truncate(review.learned or review.blocked or "", 300),
            # A12: the three parts of the content, as data.
            "kind": "review_case",
            "learned": _truncate(review.learned or "", 500),
            "blocked": _truncate(review.blocked or "", 500),
            "done": [_truncate(d, 200) for d in (review.done or [])],
            "user_confirmed": True,
            "workspace_id": review.workspace_id,
        },
    ))
    pattern = _maybe_create_pattern_candidate(memory, review.workspace_id, case)
    return {"case": case, "pattern_id": pattern.id if pattern else None}


# --- PROCEDURE candidate: explicit seam only ----------------------------------


def create_procedure_candidate(
    *,
    memory: MemoryStore,
    workspace_id: str,
    title: str,
    content: str,
    evidence_case_ids: list[str],
    metadata: Optional[dict[str, Any]] = None,
) -> MemoryRecord:
    """Explicit, minimal safe seam (MVP-004 §10) — never invoked automatically
    from an outcome or a pattern. Caller curates which successful CASEs form
    the repeated action sequence."""
    if not evidence_case_ids:
        raise ValueError("evidence_case_ids is required to create a Procedure Candidate")
    for cid in evidence_case_ids:
        case = memory.get(cid)
        if case is None or case.kind != MemoryRecordKind.CASE.value or case.workspace_id != workspace_id:
            raise ValueError(f"evidence case not found in workspace {workspace_id!r}: {cid}")
    record = MemoryRecord(
        kind=MemoryRecordKind.PROCEDURE.value,
        workspace_id=workspace_id,
        title=title,
        content=content,
        status=CANDIDATE_STATUS,
        metadata={**(metadata or {}), "evidence_case_ids": list(evidence_case_ids), "workspace_id": workspace_id},
    )
    return memory.append(record)


# --- confirm / reject seam -----------------------------------------------------


def confirm_or_reject_memory(memory: MemoryStore, record_id: str, status: str) -> MemoryRecord:
    """MVP-004 §16 — minimal confirmation seam. CASE is never a valid target
    (it stays OBSERVED forever); only PATTERN/PROCEDURE may transition, and
    only to CONFIRMED or REJECTED. Nothing here auto-confirms anything."""
    status = str(status).upper()
    if status not in _ALLOWED_TRANSITIONS:
        raise ValueError(f"status must be one of {sorted(_ALLOWED_TRANSITIONS)}")
    record = memory.get(record_id)
    if record is None:
        raise KeyError(record_id)
    if record.kind not in _CONFIRMABLE_KINDS:
        raise ValueError(f"only PATTERN/PROCEDURE records can be confirmed or rejected, not {record.kind}")
    return memory.update_status(record_id, status)


# --- Learned Experience retrieval (bounded, lexical, no embeddings) -----------


@dataclass
class LearnedMemoryItem:
    id: str
    kind: str
    status: str
    title: str
    excerpt: str
    score: float

    def to_ref(self) -> dict[str, Any]:
        return {"id": self.id, "kind": self.kind, "status": self.status}


DEFAULT_MAX_CASES = 3
DEFAULT_MAX_PATTERNS = 2
DEFAULT_MAX_PROCEDURES = 1
DEFAULT_CHAR_BUDGET = 1200


def _score(title: str, content: str, request_tokens: set[str]) -> float:
    cand_tokens = _tokenize(f"{title} {content}")
    return float(len(request_tokens & cand_tokens))


def _truncate_to_budget(title: str, text: str, remaining_budget: int) -> str:
    available = max(0, remaining_budget - len(title))
    if available <= 0:
        return ""
    if len(text) <= available:
        return text
    if available <= len(_TRUNCATION_MARKER):
        return _TRUNCATION_MARKER[:available]
    cut = available - len(_TRUNCATION_MARKER)
    head = text[:cut].rsplit(" ", 1)[0] if cut > 0 else ""
    return head + _TRUNCATION_MARKER


def retrieve_learned_experience(
    *,
    request_text: str,
    workspace_id: str,
    memory: MemoryStore,
    max_cases: int = DEFAULT_MAX_CASES,
    max_patterns: int = DEFAULT_MAX_PATTERNS,
    max_procedures: int = DEFAULT_MAX_PROCEDURES,
    char_budget: int = DEFAULT_CHAR_BUDGET,
) -> list[LearnedMemoryItem]:
    """Deterministic, bounded, workspace-scoped retrieval over CASE/PATTERN/
    PROCEDURE MemoryRecords — same lexical discipline as Personal Context and
    Knowledge retrieval (no embeddings, no extra model call, no vector DB).
    REJECTED PATTERN/PROCEDURE records are never retrieved.
    """
    request_tokens = expand_tokens(_tokenize(request_text), request_text or "")

    def _pick(kind: str, cap: int) -> list[LearnedMemoryItem]:
        records = [
            r
            for r in memory.list_by_kind(kind, workspace_id=workspace_id, limit=200)
            if r.status != REJECTED_STATUS
        ]
        scored = [(_score(r.title, r.content, request_tokens), r) for r in records]
        scored = [pair for pair in scored if pair[0] > 0]
        scored.sort(key=lambda pair: (pair[0], pair[1].created_at), reverse=True)
        return [
            LearnedMemoryItem(id=r.id, kind=r.kind, status=r.status, title=r.title, excerpt=r.content, score=s)
            for s, r in scored[:cap]
        ]

    candidates = (
        _pick(MemoryRecordKind.CASE.value, max_cases)
        + _pick(MemoryRecordKind.PATTERN.value, max_patterns)
        + _pick(MemoryRecordKind.PROCEDURE.value, max_procedures)
    )
    candidates.sort(key=lambda item: item.score, reverse=True)

    selected: list[LearnedMemoryItem] = []
    used_chars = 0
    for item in candidates:
        remaining = char_budget - used_chars
        if remaining <= 0:
            break
        title = item.title if len(item.title) <= remaining else item.title[:remaining]
        excerpt = _truncate_to_budget(title, item.excerpt, remaining)
        selected.append(replace(item, title=title, excerpt=excerpt))
        used_chars += len(title) + len(excerpt)
    return selected
