"""Outcome Capture: what happened after a run, and how the user judged it (MVP-004).

Runtime History (sai.runtime.history) records what execution did, a
MemoryRecord (sai.runtime.memory) is what Sai chose to keep, and an
OutcomeRecord is what happened after the run and how the user judged it.

An OutcomeRecord never enters RuntimeEvent history and never becomes a
MemoryRecord by itself. Only sai.runtime.learning turns a trusted
(Outcome, run) pair into a CASE.
"""

from __future__ import annotations

import json
import threading
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Optional
from uuid import uuid4

from sai.errors import PersistenceError
from sai.models.secrets import scrub_secrets
from sai.paths import get_sai_root
from sai.jsonl_store import append_jsonl_line, read_jsonl_safe
from sai.runtime.personal_context import DEFAULT_WORKSPACE_ID


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_outcome_id() -> str:
    return f"out_{uuid4().hex[:12]}"


class OutcomeType(str, Enum):
    SUCCESS = "SUCCESS"
    FAILURE = "FAILURE"
    PARTIAL = "PARTIAL"
    REJECTED = "REJECTED"
    ACCEPTED = "ACCEPTED"
    CORRECTED = "CORRECTED"
    REFLECTION = "REFLECTION"  # ADR-065: a Daily Review's learned sentence; no run


#: ADR-065. Only RUN outcomes enter run-based learning; DAILY_REVIEW ones have no run.
ORIGIN_RUN = "RUN"
ORIGIN_DAILY_REVIEW = "DAILY_REVIEW"


@dataclass
class OutcomeRecord:
    id: str = field(default_factory=new_outcome_id)
    run_id: str = ""
    created_at: str = field(default_factory=_utcnow)
    workspace_id: str = DEFAULT_WORKSPACE_ID
    outcome_type: str = OutcomeType.SUCCESS.value
    result: str = ""
    feedback: str = ""
    rating: Optional[float] = None
    user_confirmed: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)
    origin: str = ORIGIN_RUN
    review_id: Optional[str] = None

    def to_safe_dict(self) -> dict[str, Any]:
        return scrub_secrets(asdict(self))


_REQUIRED_FIELDS = ("id", "run_id", "created_at", "outcome_type")


def _row_to_record(row: dict[str, Any]) -> Optional[OutcomeRecord]:
    if not all(k in row for k in _REQUIRED_FIELDS):
        return None
    try:
        return OutcomeRecord(
            id=str(row["id"]),
            run_id=str(row["run_id"]),
            created_at=str(row["created_at"]),
            workspace_id=str(row.get("workspace_id") or DEFAULT_WORKSPACE_ID),
            outcome_type=str(row["outcome_type"]),
            result=str(row.get("result") or ""),
            feedback=str(row.get("feedback") or ""),
            rating=row.get("rating"),
            user_confirmed=bool(row.get("user_confirmed")),
            metadata=dict(row.get("metadata") or {}),
            origin=str(row.get("origin") or ORIGIN_RUN),  # rows before ADR-065 are RUN outcomes
            review_id=row.get("review_id") or None,
        )
    except (TypeError, ValueError):
        return None


class OutcomeStore:
    """Append-only JSONL store of OutcomeRecords.

    Each POST is its own record. A run may get several outcomes over time,
    such as REJECTED and later CORRECTED. get_latest_for_run returns the one
    appended last.
    """

    def __init__(self, *, persist: bool = True, persist_dir: Optional[Path] = None) -> None:
        self._lock = threading.Lock()
        self._persist = persist
        self._persist_dir = persist_dir
        self._by_id: dict[str, OutcomeRecord] = {}
        self._order: list[str] = []
        self._by_run: dict[str, list[str]] = defaultdict(list)
        self._load_stats = {"total_lines": 0, "valid_lines": 0, "skipped_lines": 0}
        if self._persist:
            self._load_existing()

    def _dir(self) -> Path:
        path = self._persist_dir if self._persist_dir is not None else get_sai_root() / "data" / "outcomes"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _file(self) -> Path:
        return self._dir() / "outcomes.jsonl"

    def _load_existing(self) -> None:
        rows, stats = read_jsonl_safe(self._file())
        parse_skipped = 0
        with self._lock:
            for row in rows:
                rec = _row_to_record(row)
                if rec is None:
                    parse_skipped += 1
                    continue
                if rec.id not in self._by_id:
                    self._order.append(rec.id)
                    if rec.run_id:
                        self._by_run[rec.run_id].append(rec.id)
                self._by_id[rec.id] = rec
            self._load_stats = {
                "total_lines": stats["total_lines"],
                "valid_lines": stats["valid_lines"],
                "skipped_lines": stats["skipped_lines"] + parse_skipped,
            }

    def append(self, record: OutcomeRecord) -> OutcomeRecord:
        """Append a new Outcome. Never rewrites a previous line on disk."""
        # AUDIT-CORR-001 F04: write to disk before the in-memory index, so a failed
        # write never leaves a record that is readable until restart and then gone.
        if self._persist:
            try:
                line = json.dumps(record.to_safe_dict(), ensure_ascii=False, default=str)
                append_jsonl_line(self._file(), line)
            except Exception as exc:
                raise PersistenceError(
                    subsystem="outcome_store",
                    operation="append",
                    path_category="outcomes",
                    cause=exc,
                ) from exc
        with self._lock:
            if record.id not in self._by_id:
                self._order.append(record.id)
                if record.run_id:
                    self._by_run[record.run_id].append(record.id)
            self._by_id[record.id] = record
        return record

    def get(self, outcome_id: str) -> Optional[OutcomeRecord]:
        with self._lock:
            return self._by_id.get(outcome_id)

    def get_latest_for_run(self, run_id: str, *, workspace_id: Optional[str] = None) -> Optional[OutcomeRecord]:
        with self._lock:
            records = [self._by_id[i] for i in reversed(self._by_run.get(run_id) or [])]
        if workspace_id:
            records = [r for r in records if r.workspace_id == workspace_id]
        return records[0] if records else None

    def list_recent(self, limit: int = 20, *, workspace_id: Optional[str] = None) -> list[OutcomeRecord]:
        with self._lock:
            records = [self._by_id[i] for i in reversed(self._order)]
        if workspace_id:
            records = [r for r in records if r.workspace_id == workspace_id]
        return records[:limit]

    def count(self) -> int:
        with self._lock:
            return len(self._by_id)

    def stats(self) -> dict[str, Any]:
        with self._lock:
            return {
                "persistent": self._persist,
                "outcomes": len(self._by_id),
                **self._load_stats,
            }
