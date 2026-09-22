"""GrowthDelta — what actually changed in the universe (LIVING-001 §8).

The UI will eventually want to say "this conversation added 2 concepts and 3
relations". The honest version of that sentence needs a number that came from
the writes themselves, not from a model's summary of what it thinks it did.

So a GrowthDelta is never authored. It is accumulated by the capability layer
as each write succeeds, which means a failed write cannot appear in it and a
claimed write that never happened cannot either.

    Conversation / Source ──► capability writes ──► GrowthDelta ──► future UI

`concepts_challenged` counts evidence whose stance disagrees with what it
attaches to. It is separate from `evidence_added` because growth that only
ever confirms is the failure mode this product is supposed to avoid.

No dashboard is built here.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from sai.cognition.universe import UniverseRef
from sai.errors import PersistenceError
from sai.jsonl_store import read_jsonl_safe
from sai.models.secrets import scrub_secrets
from sai.paths import get_sai_root


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class GrowthDelta(BaseModel):
    """Counts of cognitive change. Additive, never negative.

    Nothing here is a percentage or a score. A maturity number that nobody
    can derive from the data is the kind of invented metric LIVING-001 §7
    forbids, and a count is the only claim this layer can actually support.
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

    `candidate_ids` is what makes the event checkable: the delta says three
    things changed, and these are the three rows that changed, in a store
    that cannot be rewritten.
    """

    model_config = ConfigDict(extra="forbid")

    id: str = Field(default_factory=lambda: f"grow_{uuid4().hex[:12]}")
    owner: UniverseRef
    recorded_at: str = Field(default_factory=_utcnow)
    delta: GrowthDelta = Field(default_factory=GrowthDelta)
    run_id: Optional[str] = None
    summary: str = ""
    candidate_ids: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)

    def to_safe_dict(self) -> dict[str, Any]:
        return scrub_secrets(self.model_dump(mode="json"))


def default_growth_dir() -> Path:
    return get_sai_root() / "data" / "cognition"


class GrowthEventStore:
    """Append-only JSONL, same contract as the candidate store."""

    def __init__(self, *, persist: bool = True, persist_dir: Optional[Path] = None) -> None:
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
                except Exception:  # noqa: BLE001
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
                with self._file().open("a", encoding="utf-8") as f:
                    f.write(line + "\n")
            except Exception as exc:  # noqa: BLE001
                raise PersistenceError(
                    subsystem="growth_event_store",
                    operation="append",
                    path_category="cognition_growth",
                    cause=exc,
                ) from exc
        with self._lock:
            self._events.append(event)
        return event

    def list(
        self, *, owner: Optional[UniverseRef] = None, limit: int = 100
    ) -> list[GrowthEvent]:
        """Newest first, filtered on the full ownership triple."""
        with self._lock:
            events = list(reversed(self._events))
        if owner is not None:
            events = [e for e in events if e.owner.matches(owner)]
        return events[:limit]

    def total_for(self, owner: UniverseRef) -> GrowthDelta:
        """Everything this universe has grown, summed."""
        total = GrowthDelta()
        for event in self.list(owner=owner, limit=10_000):
            total = total + event.delta
        return total

    def for_run(self, owner: UniverseRef, run_id: str) -> Optional[GrowthEvent]:
        """The event recording a successful growth pass for this exact run,
        if one exists (LIVING-003-LIVE-003B).

        This is the durable "already grown" marker `GrowthService` checks
        before invoking extraction again: `record_growth()` only ever writes
        an event when the delta it is closing is non-empty, so a run with no
        event here has never durably written anything — whether because it
        was never activated, or because a previous attempt failed before any
        write landed. Either way, that is a real "not yet grown" state, not
        a false negative.

        Newest first, matching `list()` — under the normal one-event-per-run
        invariant there is only ever one match, but a store written before
        this method existed could hold more than one for the same run_id,
        and the most recent is the one that should win.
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
