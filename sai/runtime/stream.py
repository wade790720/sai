"""Runtime event store + publisher (RUNTIME-003).

SaiCore → RuntimeEventPublisher → EventBus(RUNTIME_EVENT) → observers

In-memory recent buffer + optional append-only JSONL under data/events/runtime/.
Never stores API keys / secret-bearing payloads.
"""

from __future__ import annotations

import json
import threading
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any, Callable, Optional

from sai.core.event_bus import Event, EventBus, EventType, default_bus
from sai.models.secrets import scrub_secrets
from sai.paths import get_sai_root
from sai.runtime.events import (
    EVENT_TO_STATE,
    EntityRef,
    RuntimeEvent,
    RuntimeEventType,
    _utcnow,
    new_event_id,
)

RuntimeListener = Callable[[RuntimeEvent], None]


class RuntimeEventStore:
    """Bounded in-memory index + optional JSONL persistence."""

    def __init__(
        self,
        *,
        max_recent: int = 1000,
        persist: bool = True,
        persist_dir: Optional[Path] = None,
    ) -> None:
        self._lock = threading.Lock()
        self._recent: list[RuntimeEvent] = []
        self._by_run: dict[str, list[RuntimeEvent]] = defaultdict(list)
        self._max_recent = max_recent
        self._persist = persist
        self._persist_dir = persist_dir

    def _dir(self) -> Path:
        if self._persist_dir is not None:
            return self._persist_dir
        path = get_sai_root() / "data" / "events" / "runtime"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def append(self, event: RuntimeEvent) -> None:
        with self._lock:
            self._recent.append(event)
            if len(self._recent) > self._max_recent:
                self._recent = self._recent[-self._max_recent :]
            self._by_run[event.run_id].append(event)
        if self._persist:
            self._append_jsonl(event)

    def _append_jsonl(self, event: RuntimeEvent) -> None:
        try:
            day = date.today().isoformat()
            path = self._dir() / f"{day}.jsonl"
            line = json.dumps(event.to_safe_dict(), ensure_ascii=False, default=str)
            with path.open("a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:  # noqa: BLE001 — persistence must not break runtime
            pass

    def recent(self, limit: int = 100) -> list[RuntimeEvent]:
        with self._lock:
            return list(self._recent[-limit:])

    def get_events_for_run(self, run_id: str) -> list[RuntimeEvent]:
        with self._lock:
            return list(self._by_run.get(run_id, []))

    def clear(self) -> None:
        with self._lock:
            self._recent.clear()
            self._by_run.clear()


class RuntimeEventPublisher:
    """Emits ordered RuntimeEvents and publishes them on the shared EventBus."""

    def __init__(
        self,
        *,
        bus: Optional[EventBus] = None,
        store: Optional[RuntimeEventStore] = None,
        persist: bool = True,
    ) -> None:
        self.bus = bus or default_bus
        self.store = store or RuntimeEventStore(persist=persist)
        self._seq: dict[str, int] = {}
        self._lock = threading.Lock()
        self._listeners: list[RuntimeListener] = []

    def subscribe(self, listener: RuntimeListener) -> None:
        with self._lock:
            self._listeners.append(listener)

    def unsubscribe(self, listener: RuntimeListener) -> None:
        with self._lock:
            if listener in self._listeners:
                self._listeners.remove(listener)

    def _next_seq(self, run_id: str) -> int:
        with self._lock:
            n = self._seq.get(run_id, 0) + 1
            self._seq[run_id] = n
            return n

    def emit(
        self,
        *,
        run_id: str,
        event_type: RuntimeEventType | str,
        source: str = "sai.runtime",
        request_id: Optional[str] = None,
        status: Optional[str] = None,
        entity_ref: Optional[EntityRef] = None,
        safe_metadata: Optional[dict[str, Any]] = None,
    ) -> RuntimeEvent:
        et = event_type.value if isinstance(event_type, RuntimeEventType) else str(event_type)
        event = RuntimeEvent(
            event_id=new_event_id(),
            run_id=run_id,
            request_id=request_id,
            event_type=et,
            timestamp=_utcnow(),
            source=source,
            status=status,
            entity_ref=entity_ref,
            safe_metadata=scrub_secrets(dict(safe_metadata or {})),
            sequence=self._next_seq(run_id),
        )
        self.store.append(event)
        # Canonical bus publication — one architecture, not a second bus
        self.bus.publish(EventType.RUNTIME_EVENT, event.to_safe_dict())
        with self._lock:
            listeners = list(self._listeners)
        for listener in listeners:
            try:
                listener(event)
            except Exception:  # noqa: BLE001
                pass
        return event

    def get_events_for_run(self, run_id: str) -> list[RuntimeEvent]:
        return self.store.get_events_for_run(run_id)

    def recent(self, limit: int = 100) -> list[RuntimeEvent]:
        return self.store.recent(limit)

    def derive_core_status(self, *, run_id: Optional[str] = None) -> dict[str, Any]:
        """Derive observable Core status from recent/runtime events."""
        events = self.get_events_for_run(run_id) if run_id else self.recent(50)
        if not events:
            return {"sai_core": "IDLE", "state": "IDLE", "from_events": False}
        last = events[-1]
        state = EVENT_TO_STATE.get(last.event_type, "IDLE")
        meta = last.safe_metadata or {}
        degraded = bool(meta.get("degraded") or meta.get("development_fallback"))
        if last.event_type == RuntimeEventType.CORE_RUN_DEGRADED.value:
            degraded = True
        if last.event_type == RuntimeEventType.CORE_RUN_FAILED.value:
            core = "ERROR"
        elif degraded or state == "DEGRADED":
            core = "DEGRADED"
        elif state == "COMPLETED":
            core = "READY"
        else:
            core = state
        return scrub_secrets(
            {
                "sai_core": core,
                "state": state,
                "from_events": True,
                "last_event_type": last.event_type,
                "last_run_id": last.run_id,
                "development_fallback": bool(meta.get("development_fallback")),
            }
        )

    def run_summary(self, run_id: str) -> dict[str, Any]:
        """Safe summary for future SELF-001 — no console-log scraping needed."""
        events = self.get_events_for_run(run_id)
        providers_attempted: list[str] = []
        final_provider = None
        final_model = None
        capability = None
        degraded = False
        development_fallback = False
        errors: list[str] = []
        latency_ms = None
        for ev in events:
            m = ev.safe_metadata or {}
            if "provider" in m and m["provider"] not in providers_attempted:
                providers_attempted.append(str(m["provider"]))
            if ev.event_type == RuntimeEventType.CORE_CAPABILITY_SELECTED.value:
                capability = m.get("capability")
            if ev.event_type == RuntimeEventType.MODEL_REQUEST_COMPLETED.value:
                final_provider = m.get("provider")
                final_model = m.get("model")
                latency_ms = m.get("latency_ms")
            if ev.event_type == RuntimeEventType.MODEL_REQUEST_FAILED.value:
                if m.get("error_code"):
                    errors.append(str(m.get("error_code")))
            if m.get("degraded"):
                degraded = True
            if m.get("development_fallback"):
                development_fallback = True
                degraded = True
            if ev.event_type in {
                RuntimeEventType.CORE_RUN_DEGRADED.value,
                RuntimeEventType.CORE_RUN_FAILED.value,
            }:
                degraded = True
                if m.get("error"):
                    errors.append(str(m["error"]))
        return scrub_secrets(
            {
                "run_id": run_id,
                "capability": capability,
                "provider_attempts": providers_attempted,
                "final_provider": final_provider,
                "final_model": final_model,
                "degraded": degraded,
                "development_fallback": development_fallback,
                "latency_ms": latency_ms,
                "errors": errors,
                "event_sequence": [e.event_type for e in events],
                "event_count": len(events),
            }
        )


def entity_is_active(
    entity: EntityRef,
    events: list[RuntimeEvent],
    *,
    lookback: int = 20,
) -> bool:
    """Architecture Graph seam: is this entity active in recent events?"""
    window = events[-lookback:]
    if not window:
        return False
    # Terminal run events mean the turn is over — no live activity
    if window[-1].event_type in {
        RuntimeEventType.CORE_RUN_COMPLETED.value,
        RuntimeEventType.CORE_RUN_FAILED.value,
    }:
        return False
    eid = entity.id
    etype = entity.type
    for ev in reversed(window):
        ref = ev.entity_ref
        if not (ref and ref.id == eid and ref.type == etype):
            continue
        if ev.event_type in {
            RuntimeEventType.MODEL_REQUEST_STARTED.value,
            RuntimeEventType.MODEL_PROVIDER_SELECTED.value,
            RuntimeEventType.MODEL_ROUTING_STARTED.value,
            RuntimeEventType.CORE_REQUEST_RECEIVED.value,
            RuntimeEventType.CORE_RESPONSE_STARTED.value,
        }:
            return True
    return False


# Process-wide publisher for HTTP / CLI convenience
_default_publisher: Optional[RuntimeEventPublisher] = None


def get_default_publisher(*, persist: bool = True) -> RuntimeEventPublisher:
    global _default_publisher
    if _default_publisher is None:
        _default_publisher = RuntimeEventPublisher(persist=persist)
    return _default_publisher


def reset_default_publisher_for_tests() -> None:
    global _default_publisher
    _default_publisher = None
