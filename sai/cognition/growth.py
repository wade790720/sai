"""GrowthDelta: what actually changed in the universe (LIVING-001 §8).

The capability layer adds to a GrowthDelta as each write succeeds, so neither
a failed write nor a write a model only claimed can count.

`concepts_challenged` is separate from `evidence_added` because growth that
only ever confirms is the failure this product must avoid.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from sai.cognition.universe import UniverseRef
from sai.errors import PersistenceError
from sai.jsonl_store import append_jsonl_line, read_jsonl_safe
from sai.models.secrets import scrub_secrets
from sai.paths import get_sai_root


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class GrowthDelta(BaseModel):
    """Counts of cognitive change, never negative.

    No percentages or scores: LIVING-001 §7 forbids a metric nobody can
    derive from the data.
    """

    model_config = ConfigDict(extra="forbid")

    concepts_added: int = 0
    relations_added: int = 0
    evidence_added: int = 0
    concepts_strengthened: int = 0
    concepts_challenged: int = 0
    galaxies_proposed: int = 0

    def __add__(self, other: "GrowthDelta") -> "GrowthDelta":
        return GrowthDelta(
            **{
                field: getattr(self, field) + getattr(other, field)
                for field in GrowthDelta.model_fields
            }
        )

    def is_empty(self) -> bool:
        return not any(getattr(self, f) for f in GrowthDelta.model_fields)

    def total(self) -> int:
        return sum(getattr(self, f) for f in GrowthDelta.model_fields)


class GrowthEvent(BaseModel):
    """One recorded episode of growth, owned by a universe.

    `candidate_ids` names the rows the run added or met again, in an
    append-only store, so the event can be checked. Domain placement reads
    them after a lost checkpoint, so a known concept is listed too.
    """

    model_config = ConfigDict(extra="forbid")

    id: str = Field(default_factory=lambda: f"grow_{uuid4().hex[:12]}")
    owner: UniverseRef
    recorded_at: str = Field(default_factory=_utcnow)
    delta: GrowthDelta = Field(default_factory=GrowthDelta)
    run_id: str | None = None
    summary: str = ""
    candidate_ids: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)

    def to_safe_dict(self) -> dict[str, Any]:
        return scrub_secrets(self.model_dump(mode="json"))


def default_growth_dir() -> Path:
    return get_sai_root() / "data" / "cognition"


class GrowthEventStore:
    """Append-only JSONL, same contract as the candidate store."""

    def __init__(self, *, persist: bool = True, persist_dir: Path | None = None) -> None:
        self._lock = threading.Lock()
        self._persist = persist
        self._persist_dir = persist_dir
        self._events: list[GrowthEvent] = []
        self._load_stats = {"total_lines": 0, "valid_lines": 0, "skipped_lines": 0}
        if self._persist:
            self._load_existing()

    def _file(self) -> Path:
        path = self._persist_dir if self._persist_dir is not None else default_growth_dir()
        path.mkdir(parents=True, exist_ok=True)
        return path / "growth.jsonl"

    def _load_existing(self) -> None:
        rows, stats = read_jsonl_safe(self._file())
        parse_skipped = 0
        with self._lock:
            for row in rows:
                try:
                    self._events.append(GrowthEvent.model_validate(row))
                except Exception:
                    parse_skipped += 1
            self._load_stats = {
                "total_lines": stats["total_lines"],
                "valid_lines": stats["valid_lines"],
                "skipped_lines": stats["skipped_lines"] + parse_skipped,
            }

    def append(self, event: GrowthEvent) -> GrowthEvent:
        if self._persist:
            try:
                line = json.dumps(event.to_safe_dict(), ensure_ascii=False, default=str)
                append_jsonl_line(self._file(), line)
            except Exception as exc:
                raise PersistenceError(
                    subsystem="growth_event_store",
                    operation="append",
                    path_category="cognition_growth",
                    cause=exc,
                ) from exc
        with self._lock:
            self._events.append(event)
        return event

    def list(self, *, owner: UniverseRef | None = None, limit: int = 100) -> list[GrowthEvent]:
        """Newest first, filtered on the full ownership triple."""
        with self._lock:
            events = list(reversed(self._events))
        if owner is not None:
            events = [e for e in events if e.owner.matches(owner)]
        return events[:limit]

    def total_for(self, owner: UniverseRef) -> GrowthDelta:
        total = GrowthDelta()
        for event in self.list(owner=owner, limit=10_000):
            total = total + event.delta
        return total

    def for_run(self, owner: UniverseRef, run_id: str) -> GrowthEvent | None:
        """The newest event for this run, the durable "already grown" marker
        `GrowthService` checks (LIVING-003-LIVE-003B).

        `KnowledgeGrowthEngine.grow()` records an event for a non-empty delta
        and for a retry that found every row already counted. A store from before this
        method can hold several events for one run_id; the newest wins.
        """
        if not run_id:
            return None
        for event in self.list(owner=owner, limit=10_000):
            if event.run_id == run_id:
                return event
        return None

    def stats(self) -> dict[str, Any]:
        with self._lock:
            return {
                "persistent": self._persist,
                "events": len(self._events),
                **self._load_stats,
            }
