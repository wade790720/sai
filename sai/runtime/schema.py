"""Provider-neutral Sai Core runtime contracts (RUNTIME-002)."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional
from uuid import uuid4


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex[:12]}"


class RuntimeState(str, Enum):
    """Human/runtime observable states — not hidden model reasoning."""

    IDLE = "IDLE"
    RECEIVING = "RECEIVING"
    UNDERSTANDING = "UNDERSTANDING"
    ROUTING = "ROUTING"
    WAITING_MODEL = "WAITING_MODEL"
    RELATING = "RELATING"
    RESPONDING = "RESPONDING"
    COMPLETED = "COMPLETED"
    DEGRADED = "DEGRADED"
    ERROR = "ERROR"


@dataclass
class SelectedContext:
    """Future UI selection seam (Architecture node, Knowledge Concept, …)."""

    type: str
    id: str
    label: str
    summary: Optional[str] = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_safe_dict(self) -> dict[str, Any]:
        from sai.models.secrets import scrub_secrets

        return scrub_secrets(asdict(self))


@dataclass
class SessionTurn:
    role: str  # user | assistant | system
    text: str
    at: str = field(default_factory=_utcnow)
    run_id: Optional[str] = None


@dataclass
class SaiRequest:
    request_id: str = field(default_factory=lambda: new_id("req"))
    input: str = ""
    created_at: str = field(default_factory=_utcnow)
    capability: Optional[str] = None
    selected_context: Optional[SelectedContext] = None
    context_refs: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    locale: Optional[str] = None
    max_tokens: Optional[int] = None

    def to_safe_dict(self) -> dict[str, Any]:
        from sai.models.secrets import scrub_secrets

        data = asdict(self)
        return scrub_secrets(data)


@dataclass
class SaiRun:
    run_id: str = field(default_factory=lambda: new_id("run"))
    request_id: str = ""
    started_at: str = field(default_factory=_utcnow)
    completed_at: Optional[str] = None
    status: str = RuntimeState.IDLE.value
    selected_capability: Optional[str] = None
    preferred_provider: Optional[str] = None
    selected_provider: Optional[str] = None
    selected_model: Optional[str] = None
    degraded: bool = False
    development_fallback: bool = False
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    timing_ms: Optional[float] = None
    state_trace: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    personal_context_used: list[str] = field(default_factory=list)
    # Scope-safe structured refs: [{scope_id, bundle_id, object_id, source_id}]
    # — see sai.runtime.knowledge_retriever (FOUNDATION-CORR-001 §9).
    knowledge_used: list[dict[str, Any]] = field(default_factory=list)
    knowledge_sources_used: list[str] = field(default_factory=list)
    knowledge_types_used: list[str] = field(default_factory=list)
    knowledge_basis: list[dict[str, Any]] = field(default_factory=list)
    # RUNTIME-CHAT-001: [S1] catalog for this turn (presentation over retrieval).
    citation_catalog: list[dict[str, Any]] = field(default_factory=list)
    # Learned Experience refs — {id, kind, status} only (MVP-004 §17).
    memory_used: list[dict[str, Any]] = field(default_factory=list)
    # Recalled proposals are traceable, but never part of source citations.
    candidates_used: list[dict[str, Any]] = field(default_factory=list)
    excerpts_used: list[dict[str, Any]] = field(default_factory=list)
    #: ADR-068: skills whose body this turn's prompt loaded - [{skill_id, name}].
    skills_used: list[dict[str, Any]] = field(default_factory=list)
    #: ADR-119: {version_id, headings} when this turn's prompt read the person's own note.
    about_you_used: Optional[dict[str, Any]] = None
    portrait_used: Optional[dict[str, Any]] = None
    # RUNTIME-CHAT-002: links read this turn — provenance summaries, no text.
    read_sources: list[dict[str, Any]] = field(default_factory=list)
    # RUNTIME-CHAT-003B: attachments read this turn — receipts, no text.
    attachment_reads: list[dict[str, Any]] = field(default_factory=list)

    def to_safe_dict(self) -> dict[str, Any]:
        from sai.models.secrets import scrub_secrets

        return scrub_secrets(asdict(self))


@dataclass
class SaiResponse:
    run_id: str
    text: str
    status: str  # ok | degraded | error
    provider: Optional[str] = None
    model: Optional[str] = None
    capability: Optional[str] = None
    degraded: bool = False
    development_fallback: bool = False
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    confidence: Optional[float] = None  # placeholder only when genuinely available
    metadata: dict[str, Any] = field(default_factory=dict)
    run: Optional[SaiRun] = None

    def to_safe_dict(self) -> dict[str, Any]:
        from sai.models.secrets import scrub_secrets

        data = asdict(self)
        return scrub_secrets(data)
