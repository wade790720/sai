"""Canonical Runtime Event contract (RUNTIME-003).

Observable execution facts — not hidden chain-of-thought.
Published through the existing EventBus (EventType.RUNTIME_EVENT).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional
from uuid import uuid4


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class RuntimeEventType(str, Enum):
    CORE_REQUEST_RECEIVED = "core.request.received"
    CORE_CONTEXT_ASSEMBLED = "core.context.assembled"
    CORE_CAPABILITY_SELECTED = "core.capability.selected"
    MODEL_ROUTING_STARTED = "model.routing.started"
    MODEL_PROVIDER_SELECTED = "model.provider.selected"
    MODEL_REQUEST_STARTED = "model.request.started"
    MODEL_REQUEST_COMPLETED = "model.request.completed"
    MODEL_REQUEST_FAILED = "model.request.failed"
    # After the answer: the Librarian looks for related notes. Provider, model,
    # latency and outcome only, never text.
    LIBRARIAN_STARTED = "librarian.started"
    LIBRARIAN_COMPLETED = "librarian.completed"
    CORE_RESPONSE_STARTED = "core.response.started"
    CORE_RESPONSE_COMPLETED = "core.response.completed"
    CORE_RUN_DEGRADED = "core.run.degraded"
    CORE_RUN_FAILED = "core.run.failed"
    CORE_RUN_COMPLETED = "core.run.completed"
    # RUNTIME-CHAT-002 — emitted only when a link was actually fetched.
    SOURCE_READ_STARTED = "source.read.started"
    SOURCE_READ_COMPLETED = "source.read.completed"
    SOURCE_READ_FAILED = "source.read.failed"
    # RUNTIME-CHAT-003B: an attachment's text extracted DURING this run (a
    # snapshot reused from the cache emits nothing — nothing ran).
    SOURCE_EXTRACT_STARTED = "source.extract.started"
    SOURCE_EXTRACT_COMPLETED = "source.extract.completed"
    SOURCE_EXTRACT_FAILED = "source.extract.failed"
    # RUNTIME-CHAT-003C: an image sent to a vision model DURING this run.
    IMAGE_EXTRACT_STARTED = "image.extract.started"
    IMAGE_EXTRACT_COMPLETED = "image.extract.completed"
    IMAGE_EXTRACT_FAILED = "image.extract.failed"
    # LIVING-004B: a research run's REAL stages only.
    RESEARCH_STARTED = "research.started"
    RESEARCH_PLAN_COMPLETED = "research.plan.completed"
    RESEARCH_SOURCE_ACQUIRE_STARTED = "research.source.acquire.started"
    RESEARCH_SOURCE_ACQUIRE_COMPLETED = "research.source.acquire.completed"
    RESEARCH_SOURCE_ACQUIRE_FAILED = "research.source.acquire.failed"
    RESEARCH_LEDGER_COMPLETED = "research.ledger.completed"
    RESEARCH_CANCEL_REQUESTED = "research.cancel.requested"
    RESEARCH_COMPLETED = "research.completed"
    RESEARCH_PARTIAL = "research.partial"
    RESEARCH_CANCELLED = "research.cancelled"
    RESEARCH_TIMED_OUT = "research.timed_out"
    RESEARCH_FAILED = "research.failed"
    # LIVING-004C: counts, status and provider only — never the query text
    RESEARCH_SEARCH_COMPLETED = "research.search.completed"
    RESEARCH_SEARCH_FAILED = "research.search.failed"
    RESEARCH_SEARCH_REFUSED = "research.search.refused"
    # LIVING-004D: a stage that really started (the Research circuit lights from these)
    RESEARCH_EVIDENCE_STARTED = "research.evidence.started"
    RESEARCH_SYNTHESIS_STARTED = "research.synthesis.started"
    # ACTIVITY-REAL-EVENTS: facts outside a chat run, on the same feed, so Home's
    # Recent activity shows that Sai grows. Counts only, never a title or a quote.
    GROWTH_CANDIDATES_CREATED = "growth.candidates.created"
    GROWTH_DOMAIN_FORMED = "growth.domain.formed"
    HIGHLIGHT_SAVED = "highlight.saved"
    DAILY_PLAN_CONFIRMED = "daily.plan.confirmed"
    DAILY_REVIEW_SAVED = "daily.review.saved"
    SKILL_USED = "skill.used"
    # SAI-474: a background job the person started ended (done or failed). Kind, result and where to look only.
    JOB_FINISHED = "job.finished"


@dataclass
class EntityRef:
    """Future Architecture Graph node reference."""

    type: str  # core_module | model_provider | universe | agent | skill | tool
    id: str

    def to_safe_dict(self) -> dict[str, str]:
        return {"type": self.type, "id": self.id}


@dataclass
class RuntimeEvent:
    event_id: str
    run_id: str
    event_type: str
    timestamp: str
    source: str
    sequence: int
    request_id: Optional[str] = None
    status: Optional[str] = None
    entity_ref: Optional[EntityRef] = None
    safe_metadata: dict[str, Any] = field(default_factory=dict)

    def to_safe_dict(self) -> dict[str, Any]:
        from sai.models.secrets import scrub_secrets

        data = {
            "event_id": self.event_id,
            "run_id": self.run_id,
            "request_id": self.request_id,
            "event_type": self.event_type,
            "timestamp": self.timestamp,
            "source": self.source,
            "status": self.status,
            "entity_ref": self.entity_ref.to_safe_dict() if self.entity_ref else None,
            "safe_metadata": dict(self.safe_metadata),
            "sequence": self.sequence,
        }
        return scrub_secrets(data)


def new_event_id() -> str:
    return f"evt_{uuid4().hex[:12]}"


# Map domain events → observable RuntimeState (single truth direction: events → views)
EVENT_TO_STATE: dict[str, str] = {
    RuntimeEventType.CORE_REQUEST_RECEIVED.value: "RECEIVING",
    RuntimeEventType.CORE_CONTEXT_ASSEMBLED.value: "UNDERSTANDING",
    RuntimeEventType.CORE_CAPABILITY_SELECTED.value: "UNDERSTANDING",
    RuntimeEventType.MODEL_ROUTING_STARTED.value: "ROUTING",
    RuntimeEventType.MODEL_PROVIDER_SELECTED.value: "ROUTING",
    RuntimeEventType.MODEL_REQUEST_STARTED.value: "WAITING_MODEL",
    RuntimeEventType.MODEL_REQUEST_COMPLETED.value: "WAITING_MODEL",
    RuntimeEventType.MODEL_REQUEST_FAILED.value: "WAITING_MODEL",
    RuntimeEventType.LIBRARIAN_STARTED.value: "RELATING",
    RuntimeEventType.LIBRARIAN_COMPLETED.value: "RELATING",
    RuntimeEventType.CORE_RESPONSE_STARTED.value: "RESPONDING",
    RuntimeEventType.CORE_RESPONSE_COMPLETED.value: "RESPONDING",
    RuntimeEventType.CORE_RUN_DEGRADED.value: "DEGRADED",
    RuntimeEventType.CORE_RUN_FAILED.value: "ERROR",
    RuntimeEventType.CORE_RUN_COMPLETED.value: "COMPLETED",
    RuntimeEventType.SOURCE_READ_STARTED.value: "UNDERSTANDING",
    RuntimeEventType.SOURCE_READ_COMPLETED.value: "UNDERSTANDING",
    RuntimeEventType.SOURCE_READ_FAILED.value: "UNDERSTANDING",
    RuntimeEventType.SOURCE_EXTRACT_STARTED.value: "UNDERSTANDING",
    RuntimeEventType.SOURCE_EXTRACT_COMPLETED.value: "UNDERSTANDING",
    RuntimeEventType.SOURCE_EXTRACT_FAILED.value: "UNDERSTANDING",
    RuntimeEventType.IMAGE_EXTRACT_STARTED.value: "UNDERSTANDING",
    RuntimeEventType.IMAGE_EXTRACT_COMPLETED.value: "UNDERSTANDING",
    RuntimeEventType.IMAGE_EXTRACT_FAILED.value: "UNDERSTANDING",
    **{e.value: "UNDERSTANDING" for e in RuntimeEventType if e.value.startswith("research.")},
}
