"""Durable Runtime History Integrity (FOUNDATION-CORR-002).

Execution status (final_status: ok|degraded|error) and History integrity
(COMPLETE|INCOMPLETE|UNKNOWN) are separate dimensions. A run can finish
`ok` while its history is durably incomplete — that distinction must
survive a process restart, not just live inside the process that ran it.

RuntimeEvent JSONL      = observable execution facts (what happened)
RunIntegrityRecord JSONL = durability/completeness facts ABOUT that event
                           history (was it all actually written to disk)

The two are stored separately (data/events/runtime/ vs
data/events/runtime-integrity/) and never merged into MemoryRecord.
"""

from __future__ import annotations

import json
import threading
from dataclasses import asdict, dataclass, field, replace
from datetime import date, datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Optional, Union

from sai.jsonl_store import read_jsonl_dir_safe
from sai.models.secrets import scrub_secrets
from sai.paths import get_sai_root
from sai.runtime.events import RuntimeEvent, RuntimeEventType

PathLike = Union[str, Path]

TERMINAL_EVENT_TYPES = frozenset(
    {RuntimeEventType.CORE_RUN_COMPLETED.value, RuntimeEventType.CORE_RUN_FAILED.value}
)


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class HistoryIntegrityStatus(str, Enum):
    COMPLETE = "COMPLETE"
    INCOMPLETE = "INCOMPLETE"
    UNKNOWN = "UNKNOWN"


@dataclass
class RunIntegrityRecord:
    """Structural durability metadata only — never prompts, responses,
    Personal Context bodies, Knowledge excerpts, or secrets."""

    run_id: str
    finalized_at: str = field(default_factory=_utcnow)
    expected_event_count: int = 0
    expected_max_sequence: int = 0
    persistence_write_errors: int = 0
    persistence_degraded: bool = False
    schema_version: str = "1"
    #: TRACK-A A8: False when the run completed but its answer never reached
    #: the conversation transcript (append_message raised). None = not a chat
    #: turn / nothing known — the event history itself is still accounted for.
    transcript_persisted: Optional[bool] = None

    def to_safe_dict(self) -> dict[str, Any]:
        row = asdict(self)
        if row["transcript_persisted"] is None:
            del row["transcript_persisted"]  # rows keep their pre-TRACK-A shape unless annotated
        return scrub_secrets(row)


_REQUIRED_FIELDS = ("run_id", "finalized_at", "expected_event_count", "expected_max_sequence")


def _row_to_record(row: dict[str, Any]) -> Optional[RunIntegrityRecord]:
    if not all(k in row for k in _REQUIRED_FIELDS):
        return None
    try:
        return RunIntegrityRecord(
            run_id=str(row["run_id"]),
            finalized_at=str(row["finalized_at"]),
            expected_event_count=int(row["expected_event_count"]),
            expected_max_sequence=int(row["expected_max_sequence"]),
            persistence_write_errors=int(row.get("persistence_write_errors") or 0),
            persistence_degraded=bool(row.get("persistence_degraded")),
            schema_version=str(row.get("schema_version") or "1"),
            transcript_persisted=None if row.get("transcript_persisted") is None else bool(row["transcript_persisted"]),
        )
    except Exception:  # noqa: BLE001 — a structurally-odd row is skipped, not fatal
        return None


class RunIntegrityStore:
    """Append-only JSONL store of RunIntegrityRecord, one per finalized run.

    finalize() never raises — an otherwise-successful model response must
    not crash solely because integrity finalization failed. Instead, a
    failed durable write is tracked so is_durable() correctly reports that
    no trustworthy finalization evidence exists for that run (the record
    still lands in-memory for this process's own convenience, same
    "in-memory always succeeds" convention as every other store here —
    but it is not treated as durable proof of anything).
    """

    def __init__(self, *, persist: bool = True, persist_dir: Optional[PathLike] = None) -> None:
        self._lock = threading.Lock()
        self._persist = persist
        self._persist_dir = Path(persist_dir) if persist_dir else None
        self._records: dict[str, RunIntegrityRecord] = {}
        self._failed_run_ids: set[str] = set()
        self._write_error_count = 0
        self._load_stats = {"files_scanned": 0, "total_lines": 0, "skipped_lines": 0, "loaded_records": 0}
        if self._persist:
            self._load_existing()

    def _dir(self) -> Path:
        path = self._persist_dir if self._persist_dir is not None else get_sai_root() / "data" / "events" / "runtime-integrity"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _load_existing(self) -> None:
        rows, stats = read_jsonl_dir_safe(self._dir())
        parse_skipped = 0
        with self._lock:
            for row in rows:
                rec = _row_to_record(row)
                if rec is None:
                    parse_skipped += 1
                    continue
                self._records[rec.run_id] = rec  # anything loaded from disk is durable by construction
            self._load_stats = {
                "files_scanned": stats["files_scanned"],
                "total_lines": stats["total_lines"],
                "skipped_lines": stats["skipped_lines"] + parse_skipped,
                "loaded_records": len(self._records),
            }

    def finalize(self, record: RunIntegrityRecord) -> bool:
        """Write the finalization record. Returns True only if durably
        written — never raises."""
        with self._lock:
            self._records[record.run_id] = record
        if not self._persist:
            return False
        try:
            day = date.today().isoformat()
            path = self._dir() / f"{day}.jsonl"
            line = json.dumps(record.to_safe_dict(), ensure_ascii=False, default=str)
            with path.open("a", encoding="utf-8") as f:
                f.write(line + "\n")
            with self._lock:
                self._failed_run_ids.discard(record.run_id)
            return True
        except Exception:  # noqa: BLE001 — finalization must not crash the run
            with self._lock:
                self._write_error_count += 1
                self._failed_run_ids.add(record.run_id)
            return False

    def annotate(self, run_id: str, **fields: Any) -> bool:
        """TRACK-A A8: append one more row for an already-finalized run with
        the SAME expected counts and the given fields changed (last row wins on
        load), so derive_history_integrity stays consistent and no post-terminal
        RuntimeEvent is needed. Returns False when the run has no record yet."""
        record = self.get(run_id)
        if record is None:
            return False
        return self.finalize(replace(record, **fields))

    def get(self, run_id: str) -> Optional[RunIntegrityRecord]:
        with self._lock:
            return self._records.get(run_id)

    def is_durable(self, run_id: str) -> bool:
        with self._lock:
            return run_id in self._records and run_id not in self._failed_run_ids

    def stats(self) -> dict[str, Any]:
        with self._lock:
            return {
                "persistent": self._persist,
                "records": len(self._records),
                "write_errors": self._write_error_count,
                **self._load_stats,
            }


def _find_missing_sequence_ranges(
    sequences: list[int], *, expected_max_sequence: Optional[int] = None
) -> list[list[int]]:
    """Sequences are always assigned 1..N contiguously — any gap in what's
    actually on disk (or a tail short of an expected max) is real loss."""
    present = sorted(set(sequences))
    if not present:
        if expected_max_sequence:
            return [[1, expected_max_sequence]]
        return []
    ranges: list[list[int]] = []
    if present[0] > 1:
        ranges.append([1, present[0] - 1])
    for i in range(len(present) - 1):
        a, b = present[i], present[i + 1]
        if b - a > 1:
            ranges.append([a + 1, b - 1])
    if expected_max_sequence and present[-1] < expected_max_sequence:
        ranges.append([present[-1] + 1, expected_max_sequence])
    return ranges


def derive_history_integrity(
    *,
    events: list[RuntimeEvent],
    write_errors: int,
    integrity_record: Optional[RunIntegrityRecord],
    persistence_enabled: bool = True,
) -> dict[str, Any]:
    """Works identically whether `events`/`write_errors`/`integrity_record`
    came from live in-process state or from a post-restart reload — same
    philosophy as run_summary(): one derivation, two possible sources.
    """
    events_sorted = sorted(events, key=lambda e: e.sequence)
    seqs = [e.sequence for e in events_sorted]
    persisted_count = len(events_sorted)
    persisted_max_seq = seqs[-1] if seqs else 0
    is_terminal = bool(events_sorted) and events_sorted[-1].event_type in TERMINAL_EVENT_TYPES

    expected_count = integrity_record.expected_event_count if integrity_record else None
    expected_max_seq = integrity_record.expected_max_sequence if integrity_record else None
    record_degraded = bool(integrity_record and integrity_record.persistence_degraded)
    record_write_errors = integrity_record.persistence_write_errors if integrity_record else 0

    missing_ranges = _find_missing_sequence_ranges(seqs, expected_max_sequence=expected_max_seq)

    if missing_ranges:
        status = HistoryIntegrityStatus.INCOMPLETE
    elif not is_terminal:
        # Still in progress, or the run never reached a terminal event and no
        # finalization evidence exists — completeness cannot be claimed yet.
        status = HistoryIntegrityStatus.UNKNOWN
    elif write_errors > 0 or record_degraded:
        status = HistoryIntegrityStatus.INCOMPLETE
    elif integrity_record is None:
        # Legacy run (predates this feature) or finalization itself failed to
        # persist durably — absence of evidence is not evidence of completeness.
        status = HistoryIntegrityStatus.UNKNOWN
    elif expected_count is not None and persisted_count != expected_count:
        status = HistoryIntegrityStatus.INCOMPLETE
    else:
        status = HistoryIntegrityStatus.COMPLETE

    # AUDIT-CORR-001 F13: durability is not the same claim as logical
    # completeness. With persistence disabled there are no write errors —
    # nothing is written at all — so the old derivation happily reported
    # COMPLETE/durable for a run that would vanish on restart.
    if not persistence_enabled:
        status = HistoryIntegrityStatus.UNKNOWN

    return {
        "status": status.value,
        "durable": persistence_enabled and status == HistoryIntegrityStatus.COMPLETE,
        "persistence_enabled": persistence_enabled,
        "expected_event_count": expected_count,
        "persisted_event_count": persisted_count,
        "expected_max_sequence": expected_max_seq,
        "persisted_max_sequence": persisted_max_seq,
        "missing_sequence_ranges": missing_ranges,
        # Not summed: live `write_errors` and the record's snapshotted count
        # describe the same underlying counter (the record is populated FROM
        # it at finalization time) — summing would double-count in-process;
        # taking the max correctly covers both the live and post-restart case.
        "write_errors": max(write_errors, record_write_errors),
        "finalized": integrity_record is not None,
        # TRACK-A A8: None unless a chat turn's answer failed to persist.
        "transcript_persisted": integrity_record.transcript_persisted if integrity_record else None,
    }
