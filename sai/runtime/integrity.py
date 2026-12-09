"""Durable Runtime History Integrity (FOUNDATION-CORR-002).

Execution status (final_status ok|degraded|error) and history integrity
(COMPLETE|INCOMPLETE|UNKNOWN) are separate. A run can finish `ok` while its
history is durably incomplete, and that fact must survive a process restart.
RunIntegrityRecord rows live in data/events/runtime-integrity/, apart from the
RuntimeEvent rows in data/events/runtime/, and never merge into MemoryRecord.
"""

from __future__ import annotations

import json
import threading
from dataclasses import asdict, dataclass, field, replace
from datetime import date, datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Optional, Union

from sai.jsonl_store import append_jsonl_line, read_jsonl_dir_safe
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
    """Structural durability metadata only. Never prompts, responses,
    Personal Context bodies, Knowledge excerpts or secrets."""

    run_id: str
    finalized_at: str = field(default_factory=_utcnow)
    expected_event_count: int = 0
    expected_max_sequence: int = 0
    persistence_write_errors: int = 0
    persistence_degraded: bool = False
    schema_version: str = "1"
    #: TRACK-A A8: False when the run completed but append_message raised, so
    #: the answer never reached the transcript. None when nothing is known.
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
    except (TypeError, ValueError, OverflowError):
        return None


class RunIntegrityStore:
    """Append-only JSONL store of RunIntegrityRecord, one per finalized run.

    finalize() never raises. After a failed durable write the record stays in
    memory, but is_durable() reports False for that run.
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
                self._records[rec.run_id] = rec
            self._load_stats = {
                "files_scanned": stats["files_scanned"],
                "total_lines": stats["total_lines"],
                "skipped_lines": stats["skipped_lines"] + parse_skipped,
                "loaded_records": len(self._records),
            }

    def finalize(self, record: RunIntegrityRecord) -> bool:
        """Write the finalization record. Returns True only when it is durably
        written. Never raises."""
        with self._lock:
            self._records[record.run_id] = record
        if not self._persist:
            return False
        try:
            day = date.today().isoformat()
            path = self._dir() / f"{day}.jsonl"
            line = json.dumps(record.to_safe_dict(), ensure_ascii=False, default=str)
            append_jsonl_line(path, line)
            with self._lock:
                self._failed_run_ids.discard(record.run_id)
            return True
        except Exception:
            with self._lock:
                self._write_error_count += 1
                self._failed_run_ids.add(record.run_id)
            return False

    def annotate(self, run_id: str, **fields: Any) -> bool:
        """TRACK-A A8: append another row for a finalized run with the same
        expected counts and `fields` changed. The last row wins on load, so no
        post-terminal RuntimeEvent is needed. Returns False when the run has no
        record yet."""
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
        status = HistoryIntegrityStatus.UNKNOWN
    elif write_errors > 0 or record_degraded:
        status = HistoryIntegrityStatus.INCOMPLETE
    elif integrity_record is None:
        status = HistoryIntegrityStatus.UNKNOWN
    elif expected_count is not None and persisted_count != expected_count:
        status = HistoryIntegrityStatus.INCOMPLETE
    else:
        status = HistoryIntegrityStatus.COMPLETE

    # AUDIT-CORR-001 F13: with persistence disabled nothing is written, so a
    # run that would vanish on restart is never COMPLETE or durable.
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
        "write_errors": max(write_errors, record_write_errors),
        "finalized": integrity_record is not None,
        "transcript_persisted": integrity_record.transcript_persisted if integrity_record else None,
    }
