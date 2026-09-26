"""Knowledge UI projection — nodes vs growth-event records.

    Knowledge object  !=  Growth event  !=  Reinforcement record

A REINFORCEMENT row in the candidate store is deliberate bookkeeping
(LIVING-001 strengthen writes one). It must never be projected as an Emerging
Knowledge node. The same rule applies to any future "challenged: ref" style
record: a change to a node is history on that node, not a second node.

LIVING-003-LIVE-002 adds one more distinction on top:

    Candidate lifecycle  !=  Universe membership

Confirming a candidate is `set_status` on the SAME row (same id — see
`KnowledgeCandidateStore.set_status`, which `model_copy`s rather than
creating a second record). Nothing here or in storage ever recreates the
object, so "stable identity across confirm" falls out of the existing write
path rather than needing new machinery. What this module adds is a name for
the distinction a reader needs — `lifecycle_of()` — and a placement lookup
that uses the *existing* `KnowledgeCandidate.galaxy_id` field rather than
inventing a second one: growth-engine extraction never sets it (the
extractor is not given the word "galaxy" — see growth_engine's prompt
contract test), so every grown concept is `unassigned` until some future,
separately-governed capability sets it deliberately.

Storage and CognitivePlane stay untouched. This module is the boundary the
Personal Universe UI, growth receipts, and inspector read through — the same
discipline candidate_recall already applies by excluding REINFORCEMENT from
RECALLABLE_KINDS.
"""

from __future__ import annotations

from typing import Any, Optional, Union

from sai.cognition.candidates import CandidateKind, KnowledgeCandidate, grounding_status
from sai.vocabulary import CONFIRMED_STATUS, REJECTED_STATUS

#: Durable Knowledge objects the person sees as nodes.
KNOWLEDGE_NODE_KINDS = frozenset(
    {
        CandidateKind.CONCEPT,
        CandidateKind.RELATION,
        CandidateKind.EVIDENCE,
        CandidateKind.GALAXY_PROMOTION,
        CandidateKind.CLAIM,
    }
)

#: Append-only change records about an existing Knowledge object. Visible in
#: Recent Growth / inspector history — never as Emerging nodes.
GROWTH_EVENT_RECORD_KINDS = frozenset({CandidateKind.REINFORCEMENT})

_REF_PREFIXES = ("concept.", "relation.", "evidence.", "galaxy.", "cand_")


CandidateLike = Union[KnowledgeCandidate, dict[str, Any]]


def _kind_of(candidate: CandidateLike) -> Optional[CandidateKind]:
    raw = candidate.kind if isinstance(candidate, KnowledgeCandidate) else candidate.get("kind")
    if isinstance(raw, CandidateKind):
        return raw
    if raw is None:
        return None
    try:
        return CandidateKind(str(raw))
    except ValueError:
        return None


def _payload_of(candidate: CandidateLike) -> dict[str, Any]:
    if isinstance(candidate, KnowledgeCandidate):
        return dict(candidate.payload or {})
    return dict(candidate.get("payload") or {})


def _as_dict(candidate: CandidateLike) -> dict[str, Any]:
    if isinstance(candidate, KnowledgeCandidate):
        return candidate.to_safe_dict()
    return dict(candidate)


def is_knowledge_node(candidate: CandidateLike) -> bool:
    """True when this row should appear as an Emerging / Knowledge node.

    REINFORCEMENT is always a change-record. Evidence with stance CHALLENGES
    is likewise a change to an existing object (↘ challenged), not a second
    Emerging node — matching strengthen/challenge projection symmetry.
    """
    kind = _kind_of(candidate)
    if kind is None or kind not in KNOWLEDGE_NODE_KINDS:
        return False
    if kind is CandidateKind.EVIDENCE:
        stance = str(_payload_of(candidate).get("stance") or "").upper()
        if stance == "CHALLENGES":
            return False
    return True


def is_growth_event_record(candidate: CandidateLike) -> bool:
    kind = _kind_of(candidate)
    if kind is CandidateKind.REINFORCEMENT:
        return True
    if kind is CandidateKind.EVIDENCE:
        stance = str(_payload_of(candidate).get("stance") or "").upper()
        return stance == "CHALLENGES"
    return False


def humanize_ref(ref: str) -> str:
    """Strip internal id prefixes when a bare label is what humans should see.

    `concept.價值閉環` → `價值閉環`. Unknown shapes pass through unchanged.
    """
    text = str(ref or "").strip()
    if not text:
        return text
    lower = text.lower()
    for prefix in _REF_PREFIXES:
        if lower.startswith(prefix) or text.startswith(prefix):
            # Preserve original casing after the prefix (Chinese ids keep case).
            return text[len(prefix) :]
    return text


def display_title(candidate: CandidateLike) -> str:
    """Human-facing label. Never leak `reinforced: concept.X` into default UI."""
    kind = _kind_of(candidate)
    payload = _payload_of(candidate)
    raw_title = (
        candidate.title
        if isinstance(candidate, KnowledgeCandidate)
        else str(candidate.get("title") or "")
    )

    if kind is CandidateKind.CONCEPT:
        name = str(payload.get("canonical_name") or "").strip()
        return name or humanize_ref(raw_title)

    if kind is CandidateKind.RELATION:
        src = humanize_ref(str(payload.get("source_ref") or ""))
        tgt = humanize_ref(str(payload.get("target_ref") or ""))
        rtype = str(payload.get("relation_type") or "").strip()
        if src and tgt:
            return f"{src} {rtype} {tgt}".strip() if rtype else f"{src} → {tgt}"
        return humanize_ref(raw_title)

    if kind is CandidateKind.EVIDENCE:
        summary = str(payload.get("summary") or "").strip()
        return summary[:80] if summary else humanize_ref(raw_title)

    if kind is CandidateKind.GALAXY_PROMOTION:
        label = str(payload.get("label") or "").strip()
        return label or raw_title

    if kind is CandidateKind.CLAIM:
        return str(payload.get("statement") or "").strip() or raw_title

    if kind is CandidateKind.REINFORCEMENT:
        # Not projected as a node; kept for defensive callers.
        target = humanize_ref(str(payload.get("target_ref") or ""))
        return f"強化 · {target}" if target else "強化"

    lower = raw_title.lower()
    if (
        lower.startswith("reinforced:")
        or lower.startswith("challenged:")
        or raw_title.startswith(("concept.", "relation.", "evidence."))
    ):
        return humanize_ref(raw_title.split(":", 1)[-1].strip() if ":" in raw_title else raw_title)
    return raw_title


#: What a person sees a Knowledge node's own lifecycle as. Two values only —
#: this is display grouping (Emerging vs. Confirmed), not a new status
#: vocabulary; the underlying `status` field is still the one source of truth.
LIFECYCLE_PROVISIONAL = "PROVISIONAL"
LIFECYCLE_CONFIRMED = "CONFIRMED"


def _status_of(candidate: CandidateLike) -> str:
    if isinstance(candidate, KnowledgeCandidate):
        return candidate.status
    return str(candidate.get("status") or "")


def lifecycle_of(candidate: CandidateLike) -> str:
    """PROVISIONAL until a human confirms it; CONFIRMED after. REJECTED rows
    are never projected as nodes at all (see `is_visible_universe_node`), so
    this function is never asked to name that state."""
    return LIFECYCLE_CONFIRMED if _status_of(candidate) == CONFIRMED_STATUS else LIFECYCLE_PROVISIONAL


def is_visible_universe_node(candidate: CandidateLike) -> bool:
    """Knowledge-kind AND not rejected. `is_knowledge_node` stays kind-only —
    it also gates `governable`, and a rejected row is still the kind of thing
    a person could look up by id — this is specifically the Universe-list
    visibility rule (rule 7: REJECTED never appears as a live node)."""
    return is_knowledge_node(candidate) and _status_of(candidate) != REJECTED_STATUS


def placement_for(
    candidate: CandidateLike, galaxy_ids: frozenset[str] = frozenset()
) -> Optional[dict[str, Any]]:
    """Where a Concept sits relative to the seed/governed galaxies.

    Uses `KnowledgeCandidate.galaxy_id` — a field that already exists on
    every candidate and is already threaded through every capability that
    creates one (`capabilities.py::_record`). It is simply never set by
    growth-engine extraction, so this resolves to `unassigned` for every
    concept Sai grows on its own. No relation is invented, no embedding, no
    clustering: an unset or unrecognised galaxy_id is unassigned, never
    guessed into Marketing / Psychology / Anthropology.

    `None` for anything that isn't a Concept — placement is a Concept-level
    idea; a Relation or Evidence row has no galaxy of its own to sit in.
    """
    if _kind_of(candidate) is not CandidateKind.CONCEPT:
        return None
    raw = candidate.galaxy_id if isinstance(candidate, KnowledgeCandidate) else candidate.get("galaxy_id")
    gid = str(raw).strip() if raw else ""
    if gid and gid in galaxy_ids:
        return {"galaxy_id": gid, "method": "assigned"}
    return {"galaxy_id": None, "method": "unassigned"}


def object_ref(candidate: CandidateLike) -> Optional[str]:
    """Stable Knowledge object id this row represents or targets."""
    kind = _kind_of(candidate)
    payload = _payload_of(candidate)
    if kind is CandidateKind.CONCEPT:
        return str(payload.get("id") or "") or None
    if kind in (CandidateKind.REINFORCEMENT, CandidateKind.EVIDENCE):
        ref = str(payload.get("target_ref") or "").strip()
        return ref or None
    if kind is CandidateKind.RELATION:
        return str(payload.get("id") or "") or None
    if kind is CandidateKind.GALAXY_PROMOTION:
        return str(payload.get("proposed_galaxy_id") or "") or None
    return None


def growth_history_for(
    target: CandidateLike, all_candidates: list[CandidateLike]
) -> list[dict[str, Any]]:
    """Strengthen / challenge records that belong on this Knowledge object's inspector.

    Does not invent nodes. Each item is a change-event projection.
    """
    target_ref = object_ref(target)
    if not target_ref:
        return []

    history: list[dict[str, Any]] = []
    for row in all_candidates:
        kind = _kind_of(row)
        payload = _payload_of(row)

        if kind is CandidateKind.REINFORCEMENT and str(payload.get("target_ref") or "") == target_ref:
            # Converted (and secret-scrubbed) only once a row matches: doing
            # it for every row made the projection O(nodes x rows) scrubs,
            # ~2.5 s of /v1/universe with 145 nodes.
            data = _as_dict(row)
            provenance = dict(data.get("provenance") or {})
            history.append(
                {
                    "kind": "strengthened",
                    "mark": "↑",
                    "summary": "強化",
                    "note": str(payload.get("note") or "").strip() or None,
                    "rationale": str(provenance.get("note") or "").strip() or None,
                    "created_at": data.get("created_at"),
                    "origin": provenance.get("origin"),
                    "run_id": data.get("run_id"),
                    "record_id": data.get("id"),
                }
            )
            continue

        if kind is CandidateKind.EVIDENCE:
            stance = str(payload.get("stance") or "").upper()
            if (
                stance == "CHALLENGES"
                and str(payload.get("target_ref") or "") == target_ref
            ):
                data = _as_dict(row)
                provenance = dict(data.get("provenance") or {})
                history.append(
                    {
                        "kind": "challenged",
                        "mark": "↘",
                        "summary": "挑戰",
                        "note": str(payload.get("summary") or "").strip() or None,
                        "rationale": str(provenance.get("note") or "").strip() or None,
                        "created_at": data.get("created_at"),
                        "origin": provenance.get("origin"),
                        "run_id": data.get("run_id"),
                        "record_id": data.get("id"),
                    }
                )

    history.sort(key=lambda h: str(h.get("created_at") or ""))
    return history


def recent_changes_summary(history: list[dict[str, Any]]) -> Optional[str]:
    """One-line inspector headline for growth history."""
    if not history:
        return None
    n_up = sum(1 for h in history if h.get("kind") == "strengthened")
    n_down = sum(1 for h in history if h.get("kind") == "challenged")
    parts: list[str] = []
    if n_up == 1:
        parts.append("↑ 這次對話強化")
    elif n_up > 1:
        parts.append(f"↑ 已強化 {n_up} 次")
    if n_down == 1:
        parts.append("↘ 受到挑戰")
    elif n_down > 1:
        parts.append(f"↘ 已挑戰 {n_down} 次")
    return " · ".join(parts) if parts else None


def project_knowledge_node(
    candidate: CandidateLike,
    *,
    all_candidates: Optional[list[CandidateLike]] = None,
    galaxy_ids: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    """Safe dict for the Universe / inspector: display title, lifecycle,
    placement, and optional history. Confirming a candidate never recreates
    this dict's `id` — `model_copy` in storage carries it forward, this just
    reads it back."""
    data = _as_dict(candidate)
    data["title"] = display_title(candidate)
    data["display_title"] = data["title"]
    data["lifecycle"] = lifecycle_of(candidate)
    placement = placement_for(candidate, galaxy_ids)
    if placement is not None:
        data["placement"] = placement
    peers = all_candidates if all_candidates is not None else [candidate]
    history = growth_history_for(candidate, peers)
    data["growth_history"] = history
    summary = recent_changes_summary(history)
    if summary:
        data["recent_changes"] = summary
    # Governance belongs only to Knowledge nodes (never REINFORCEMENT).
    data["governable"] = is_knowledge_node(candidate)
    # LIVING-004R / I4: read-time only — UNVERIFIED shows 「來源尚未核驗」.
    data["grounding"] = grounding_status(candidate)
    return data


def project_knowledge_nodes(
    candidates: list[CandidateLike],
    *,
    galaxy_ids: frozenset[str] = frozenset(),
) -> list[dict[str, Any]]:
    """The live Personal Universe list: Knowledge objects only, one node per
    object, REJECTED excluded (rule 7 — a rejection is a decision, not
    something that stays visible for reconsideration)."""
    nodes = [c for c in candidates if is_visible_universe_node(c)]
    return [
        project_knowledge_node(c, all_candidates=candidates, galaxy_ids=galaxy_ids)
        for c in nodes
    ]


def project_receipt_created(
    created: list[CandidateLike],
) -> list[dict[str, Any]]:
    """Growth receipt item list: Knowledge nodes only (delta counts unchanged)."""
    out: list[dict[str, Any]] = []
    for c in created:
        if not is_knowledge_node(c):
            continue
        data = _as_dict(c)
        out.append(
            {
                "id": data.get("id"),
                "kind": data.get("kind") if not isinstance(data.get("kind"), CandidateKind)
                else data["kind"].value,
                "title": display_title(c),
                "status": data.get("status"),
            }
        )
    return out


def title_leaks_internal_ref(title: str) -> bool:
    """Regression helper: default UI must never show these shapes."""
    text = str(title or "")
    lower = text.lower()
    if lower.startswith("reinforced:") or lower.startswith("challenged:"):
        return True
    if text.startswith(("concept.", "relation.", "evidence.")):
        return True
    return False


__all__ = [
    "KNOWLEDGE_NODE_KINDS",
    "GROWTH_EVENT_RECORD_KINDS",
    "LIFECYCLE_PROVISIONAL",
    "LIFECYCLE_CONFIRMED",
    "is_knowledge_node",
    "is_visible_universe_node",
    "is_growth_event_record",
    "lifecycle_of",
    "placement_for",
    "humanize_ref",
    "display_title",
    "object_ref",
    "growth_history_for",
    "recent_changes_summary",
    "project_knowledge_node",
    "project_knowledge_nodes",
    "project_receipt_created",
    "title_leaks_internal_ref",
]
