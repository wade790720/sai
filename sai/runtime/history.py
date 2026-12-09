"""Persistent Runtime History: startup restoration (MVP-001)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from sai.runtime.events import EntityRef, RuntimeEvent
from sai.jsonl_store import read_jsonl_dir_safe

_REQUIRED_FIELDS = ("event_id", "run_id", "event_type", "timestamp", "source", "sequence")


def _row_to_event(row: dict[str, Any]) -> RuntimeEvent | None:
    if not all(k in row for k in _REQUIRED_FIELDS):
        return None
    try:
        entity_ref = None
        raw_ref = row.get("entity_ref")
        if isinstance(raw_ref, dict) and "type" in raw_ref and "id" in raw_ref:
            entity_ref = EntityRef(type=str(raw_ref["type"]), id=str(raw_ref["id"]))
        return RuntimeEvent(
            event_id=str(row["event_id"]),
            run_id=str(row["run_id"]),
            event_type=str(row["event_type"]),
            timestamp=str(row["timestamp"]),
            source=str(row["source"]),
            sequence=int(row["sequence"]),
            request_id=row.get("request_id"),
            status=row.get("status"),
            entity_ref=entity_ref,
            safe_metadata=dict(row.get("safe_metadata") or {}),
        )
    except (TypeError, ValueError, OverflowError):
        return None


def load_runtime_history(persist_dir: Path) -> tuple[list[RuntimeEvent], dict[str, int]]:
    """Load persisted RuntimeEvents from the dated JSONL files in `persist_dir`.

    Returns (events in append order, stats).
    """
    rows, dir_stats = read_jsonl_dir_safe(persist_dir)
    events: list[RuntimeEvent] = []
    parse_skipped = 0
    seen_event_ids: set[str] = set()
    duplicate_events = 0
    for row in rows:
        ev = _row_to_event(row)
        if ev is None:
            parse_skipped += 1
            continue
        if ev.event_id in seen_event_ids:
            # FOUNDATION-CORR-001 §13: a retry or a duplicate flush can write one event_id twice. The first copy wins.
            duplicate_events += 1
            continue
        seen_event_ids.add(ev.event_id)
        events.append(ev)

    stats = {
        "files_scanned": dir_stats["files_scanned"],
        "total_lines": dir_stats["total_lines"],
        "skipped_lines": dir_stats["skipped_lines"] + parse_skipped,
        "duplicate_events": duplicate_events,
        "loaded_events": len(events),
        "loaded_runs": len({e.run_id for e in events}),
    }
    return events, stats
