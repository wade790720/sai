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
from sai.jsonl_store import append_jsonl_line
from sai.paths import get_sai_root
from sai.runtime.events import (
    EVENT_TO_STATE,
    EntityRef,
    RuntimeEvent,
    RuntimeEventType,
    _utcnow,
    new_event_id,
)
from sai.runtime.history import load_runtime_history
from sai.runtime.integrity import (
    TERMINAL_EVENT_TYPES,
    HistoryIntegrityStatus,
    RunIntegrityRecord,
    RunIntegrityStore,
    derive_history_integrity,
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
        # SAI-474: the background-job runs, so a stream connect reads those and not every run ever stored.
        # A dict, not a set: it keeps first-seen order, which breaks ties between endings stamped in the same second.
        # shortcut: grows by one per job run (research and reorganise run ids are per run) and is never trimmed;
        # bound it, e.g. to the latest N job runs, when a connect's replay read shows up in timings.
        self._job_runs: dict[str, None] = {}
        self._max_recent = max_recent
        self._persist = persist
        self._persist_dir = persist_dir
        self._write_error_count = 0
        self._write_errors_by_run: dict[str, int] = defaultdict(int)
        self._load_stats = {
            "files_scanned": 0,
            "total_lines": 0,
            "skipped_lines": 0,
            "duplicate_events": 0,
            "loaded_events": 0,
            "loaded_runs": 0,
        }
        if self._persist:
            self._load_existing()

    def _load_existing(self) -> None:
        """Startup restoration (MVP-001): replay persisted JSONL into memory.

        Deterministic, safe against malformed lines, preserves canonical
        per-run sequence order. Bounded RAM: the rolling `_recent` feed stays
        capped at max_recent; full per-run history is kept so a specific
        historical run can still be reconstructed after restart.
        """
        events, stats = load_runtime_history(self._dir())
        with self._lock:
            for event in events:
                self._by_run[event.run_id].append(event)
            self._job_runs.update(dict.fromkeys(r for r in self._by_run if r.startswith("job:")))
            for run_id, run_events in self._by_run.items():
                run_events.sort(key=lambda e: e.sequence)
            self._recent = events[-self._max_recent :]
        self._load_stats = stats

    def stats(self) -> dict[str, Any]:
        with self._lock:
            errors = self._write_error_count
            return {
                "persistent": self._persist,
                "recent_buffer": len(self._recent),
                "runs_indexed": len(self._by_run),
                "write_errors": errors,
                # True only once a durable write has actually failed — distinct
                # from `persistent` (which only means "durability was requested").
                "history_persistence_degraded": errors > 0,
                **self._load_stats,
            }

    def list_run_ids(self, limit: Optional[int] = 20) -> list[str]:
        """Run ids ordered by most recent activity (last event timestamp) first."""
        with self._lock:
            items = [
                (run_id, run_events[-1].timestamp if run_events else "")
                for run_id, run_events in self._by_run.items()
            ]
        items.sort(key=lambda pair: pair[1], reverse=True)
        return [run_id for run_id, _ in items[:limit]]

    def _dir(self) -> Path:
        # FOUNDATION-CORR-001: an explicit persist_dir was previously returned
        # without ensuring it exists — if the caller's directory (or a parent
        # of it) didn't already exist, every write failed with FileNotFoundError
        # and was silently swallowed, exactly the "looks like success" bug this
        # task exists to close. Always ensure the directory exists.
        path = self._persist_dir if self._persist_dir is not None else get_sai_root() / "data" / "events" / "runtime"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def append(self, event: RuntimeEvent) -> None:
        with self._lock:
            self._recent.append(event)
            if len(self._recent) > self._max_recent:
                self._recent = self._recent[-self._max_recent :]
            self._by_run[event.run_id].append(event)
            if event.run_id.startswith("job:"):
                self._job_runs[event.run_id] = None
        if self._persist:
            self._append_jsonl(event)

    def _append_jsonl(self, event: RuntimeEvent) -> None:
        try:
            day = date.today().isoformat()
            path = self._dir() / f"{day}.jsonl"
            line = json.dumps(event.to_safe_dict(), ensure_ascii=False, default=str)
            append_jsonl_line(path, line)
        except Exception:  # noqa: BLE001
            # A run must not crash because history couldn't be written — but
            # unlike PersonalContext/MemoryRecord (explicit user CRUD), this is
            # never silently swallowed: it becomes an observable, sticky
            # degradation flag surfaced in stats()/safe_status() instead.
            with self._lock:
                self._write_error_count += 1
                self._write_errors_by_run[event.run_id] += 1

    def write_errors_for_run(self, run_id: str) -> int:
        with self._lock:
            return self._write_errors_by_run.get(run_id, 0)

    def recent(self, limit: Optional[int] = 100) -> list[RuntimeEvent]:
        with self._lock:
            return list(self._recent[-limit:] if limit else self._recent)

    def get_events_for_run(self, run_id: str) -> list[RuntimeEvent]:
        with self._lock:
            return list(self._by_run.get(run_id, []))

    def all_run_ids(self) -> list[str]:
        with self._lock:
            return list(self._by_run.keys())

    def job_run_ids(self) -> list[str]:
        with self._lock:
            return list(self._job_runs)

    def clear(self) -> None:
        with self._lock:
            self._recent.clear()
            self._by_run.clear()
            self._job_runs.clear()


class RuntimeEventPublisher:
    """Emits ordered RuntimeEvents and publishes them on the shared EventBus."""

    def __init__(
        self,
        *,
        bus: Optional[EventBus] = None,
        store: Optional[RuntimeEventStore] = None,
        persist: bool = True,
        integrity_store: Optional[RunIntegrityStore] = None,
    ) -> None:
        self.bus = bus or default_bus
        self.store = store or RuntimeEventStore(persist=persist)
        self.integrity_store = integrity_store or RunIntegrityStore(persist=persist)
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
        if et in TERMINAL_EVENT_TYPES:
            # Finalize AFTER the run's event sequence is complete — the record
            # captures how many events were assigned (not how many landed on
            # disk), so it's meaningful evidence even if some writes failed.
            self._finalize_run_integrity(run_id)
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

    def _finalize_run_integrity(self, run_id: str) -> None:
        with self._lock:
            expected = self._seq.get(run_id, 0)
        write_errors = self.store.write_errors_for_run(run_id)
        record = RunIntegrityRecord(
            run_id=run_id,
            expected_event_count=expected,
            expected_max_sequence=expected,
            persistence_write_errors=write_errors,
            persistence_degraded=write_errors > 0,
        )
        self.integrity_store.finalize(record)  # never raises — a failed
        # finalization must not crash an otherwise-successful response.

    def get_events_for_run(self, run_id: str) -> list[RuntimeEvent]:
        return self.store.get_events_for_run(run_id)

    def recent(self, limit: Optional[int] = 100) -> list[RuntimeEvent]:
        return self.store.recent(limit)

    def list_runs(self, limit: int = 20) -> list[dict[str, Any]]:
        """Compact, safe summaries for recent runs — no full event payloads."""
        return [self.run_summary(rid) for rid in self.store.list_run_ids(limit)]

    def history_integrity(self, run_id: str) -> dict[str, Any]:
        """COMPLETE | INCOMPLETE | UNKNOWN — works identically live or
        post-restart (FOUNDATION-CORR-002 §1/§5)."""
        events = self.get_events_for_run(run_id)
        write_errors = self.store.write_errors_for_run(run_id)
        record = self.integrity_store.get(run_id)
        if record is not None and not self.integrity_store.is_durable(run_id):
            # A record that failed its own durable write is not trustworthy
            # finalization evidence — treat exactly as if none existed.
            record = None
        return derive_history_integrity(
            events=events,
            write_errors=write_errors,
            integrity_record=record,
            # A run can only be durable if BOTH the event log and the
            # integrity record are actually being persisted — the integrity
            # record is the finalization evidence completeness relies on.
            persistence_enabled=bool(
                self.store.stats().get("persistent")
                and self.integrity_store.stats().get("persistent")
            ),
        )

    def run_history_is_trustworthy(self, run_id: str) -> bool:
        """Learning safety seam for future MVP-004 — True only when history
        is durably COMPLETE. Do not learn from a run whose history may be
        missing pieces."""
        return self.history_integrity(run_id)["status"] == HistoryIntegrityStatus.COMPLETE.value

    def integrity_summary(self) -> dict[str, Any]:
        """Small aggregate for /v1/status — detailed integrity belongs in
        run_summary(), not here."""
        incomplete = 0
        unknown = 0
        for run_id in self.store.all_run_ids():
            status = self.history_integrity(run_id)["status"]
            if status == HistoryIntegrityStatus.INCOMPLETE.value:
                incomplete += 1
            elif status == HistoryIntegrityStatus.UNKNOWN.value:
                unknown += 1
        return {"integrity_supported": True, "incomplete_runs": incomplete, "unknown_runs": unknown}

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
        """Safe summary for future SELF-001 — no console-log scraping needed.

        Works identically for in-memory and reloaded (post-restart) runs,
        since it only reads from get_events_for_run(). Fields absent from
        history stay None/empty rather than being fabricated.
        """
        events = self.get_events_for_run(run_id)
        integrity = self.history_integrity(run_id)
        providers_attempted: list[str] = []
        final_provider = None
        final_model = None
        capability = None
        degraded = False
        development_fallback = False
        errors: list[str] = []
        latency_ms = None
        personal_context_used: list[str] = []
        personal_context_categories: list[str] = []
        knowledge_used: list[str] = []
        knowledge_sources_used: list[str] = []
        knowledge_types_used: list[str] = []
        memory_used: list[dict[str, Any]] = []
        query_rewrite: Optional[dict[str, Any]] = None
        retrieval: Optional[dict[str, Any]] = None
        answer_then_relate: Optional[dict[str, Any]] = None
        model_switches: list[dict[str, Any]] = []  # MODEL-CHAIN-001
        request_id = events[0].request_id if events else None
        started_at = events[0].timestamp if events else None
        completed_at = None
        final_status = "in_progress" if events else "unknown"
        if events:
            last = events[-1]
            if last.event_type == RuntimeEventType.CORE_RUN_FAILED.value:
                # Failure is terminal on its own — no CORE_RUN_COMPLETED follows it.
                completed_at = last.timestamp
                final_status = "error"
            elif last.event_type == RuntimeEventType.CORE_RUN_COMPLETED.value:
                # Always the true last event for non-error runs; its own status
                # field (set in core.py) already distinguishes ok vs degraded —
                # CORE_RUN_DEGRADED fires *before* this, not instead of it.
                completed_at = last.timestamp
                final_status = last.status or "ok"
        for ev in events:
            m = ev.safe_metadata or {}
            if "provider" in m and m["provider"] not in providers_attempted:
                providers_attempted.append(str(m["provider"]))
            if ev.event_type == RuntimeEventType.CORE_CAPABILITY_SELECTED.value:
                capability = m.get("capability")
            if ev.event_type == RuntimeEventType.MODEL_PROVIDER_SELECTED.value and m.get("model_switch"):
                model_switches.append(dict(m["model_switch"]))
            if ev.event_type == RuntimeEventType.CORE_CONTEXT_ASSEMBLED.value:
                personal_context_used = list(m.get("personal_context_ids") or [])
                personal_context_categories = list(m.get("personal_context_categories") or [])
                knowledge_used = list(m.get("knowledge_used") or [])
                knowledge_sources_used = list(m.get("knowledge_sources_used") or [])
                knowledge_types_used = list(m.get("knowledge_types_used") or [])
                memory_used = list(m.get("memory_used") or [])
                query_rewrite = m.get("query_rewrite")
                retrieval = m.get("retrieval")
            if ev.event_type == RuntimeEventType.CORE_RUN_COMPLETED.value:
                answer_then_relate = m.get("answer_then_relate")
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
                "request_id": request_id,
                "capability": capability,
                "provider_attempts": providers_attempted,
                "final_provider": final_provider,
                "final_model": final_model,
                "degraded": degraded,
                "development_fallback": development_fallback,
                "latency_ms": latency_ms,
                "errors": errors,
                "started_at": started_at,
                "completed_at": completed_at,
                "final_status": final_status,
                "personal_context_used": personal_context_used,
                "personal_context_categories": personal_context_categories,
                "knowledge_used": knowledge_used,
                "knowledge_sources_used": knowledge_sources_used,
                "knowledge_types_used": knowledge_types_used,
                "memory_used": memory_used,
                # ADR-071 C4: the rewrite is visible here and nowhere else.
                "query_rewrite": query_rewrite,
                # How this turn retrieved: {mode: hybrid | lexical, reason?, pending?}.
                **({"retrieval": retrieval} if retrieval else {}),
                # Whether the Librarian ran, k, ids, drops.
                "answer_then_relate": answer_then_relate,
                # MODEL-CHAIN-001: {provider, from, to, reason}; present only when a switch happened.
                **({"model_switches": model_switches} if model_switches else {}),
                "event_sequence": [e.event_type for e in events],
                "event_count": len(events),
                "history_integrity": integrity,
                # An empty provenance list is NOT authoritative absence when
                # history is incomplete — it may simply be the piece that was
                # lost. Never silently represent [] as "nothing was used."
                "provenance_complete": integrity["status"] == HistoryIntegrityStatus.COMPLETE.value,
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
