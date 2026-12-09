"""Persistent Memory Records (MVP-001).

Runtime History (sai/runtime/history.py) records what happened. A
MemoryRecord is what Sai chose to keep as reusable knowledge. The two are
stored apart. ConversationSession turns are not stored here; they stay in
memory (sai/runtime/session.py).
"""

from __future__ import annotations

import json
import threading
from dataclasses import asdict, dataclass, field, replace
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


def new_memory_id() -> str:
    return f"mem_{uuid4().hex[:12]}"


class MemoryRecordKind(str, Enum):
    CASE = "CASE"
    PATTERN = "PATTERN"
    PROCEDURE = "PROCEDURE"


@dataclass
class MemoryRecord:
    id: str = field(default_factory=new_memory_id)
    kind: str = MemoryRecordKind.CASE.value
    created_at: str = field(default_factory=_utcnow)
    # MVP-004 §12: a record from one Workspace never joins another Workspace's
    # retrieval or pattern grouping.
    workspace_id: str = DEFAULT_WORKSPACE_ID
    source_run_ids: list[str] = field(default_factory=list)
    title: str = ""
    content: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)
    status: str = "active"

    def to_safe_dict(self) -> dict[str, Any]:
        return scrub_secrets(asdict(self))


_REQUIRED_FIELDS = ("id", "kind", "created_at", "title", "content")


def _row_to_record(row: dict[str, Any]) -> Optional[MemoryRecord]:
    if not all(k in row for k in _REQUIRED_FIELDS):
        return None
    try:
        return MemoryRecord(
            id=str(row["id"]),
            kind=str(row["kind"]),
            created_at=str(row["created_at"]),
            workspace_id=str(row.get("workspace_id") or DEFAULT_WORKSPACE_ID),
            source_run_ids=list(row.get("source_run_ids") or []),
            title=str(row["title"]),
            content=str(row["content"]),
            metadata=dict(row.get("metadata") or {}),
            status=str(row.get("status") or "active"),
        )
    except (TypeError, ValueError):
        return None


class MemoryStore:
    """Append-only JSONL store of MemoryRecords.

    A correction is a new record whose metadata names the superseded id. A
    written line is never changed.
    """

    def __init__(self, *, persist: bool = True, persist_dir: Optional[Path] = None) -> None:
        self._lock = threading.Lock()
        self._persist = persist
        self._persist_dir = persist_dir
        self._by_id: dict[str, MemoryRecord] = {}
        self._order: list[str] = []
        self._load_stats = {"total_lines": 0, "valid_lines": 0, "skipped_lines": 0}
        if self._persist:
            self._load_existing()

    def _dir(self) -> Path:
        if self._persist_dir is not None:
            path = self._persist_dir
        else:
            path = get_sai_root() / "data" / "memory" / "records"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _file(self) -> Path:
        return self._dir() / "records.jsonl"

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
                self._by_id[rec.id] = rec
            self._load_stats = {
                "total_lines": stats["total_lines"],
                "valid_lines": stats["valid_lines"],
                "skipped_lines": stats["skipped_lines"] + parse_skipped,
            }

    def append(self, record: MemoryRecord) -> MemoryRecord:
        """Append a new record. Never rewrites a previous line on disk."""
        # AUDIT-CORR-001 F04: write to disk before the in-memory index, so a failed
        # write never leaves a record that is readable until restart and then gone.
        if self._persist:
            try:
                line = json.dumps(record.to_safe_dict(), ensure_ascii=False, default=str)
                append_jsonl_line(self._file(), line)
            except Exception as exc:
                raise PersistenceError(
                    subsystem="memory_store",
                    operation="append",
                    path_category="memory_records",
                    cause=exc,
                ) from exc
        with self._lock:
            if record.id not in self._by_id:
                self._order.append(record.id)
            self._by_id[record.id] = record
        return record

    def get(self, record_id: str) -> Optional[MemoryRecord]:
        with self._lock:
            return self._by_id.get(record_id)

    def list_recent(self, limit: int = 20, *, workspace_id: Optional[str] = None) -> list[MemoryRecord]:
        with self._lock:
            records = [self._by_id[i] for i in reversed(self._order)]
        if workspace_id:
            records = [r for r in records if r.workspace_id == workspace_id]
        return records[:limit]

    def list_by_kind(self, kind: str, *, workspace_id: Optional[str] = None, limit: int = 20) -> list[MemoryRecord]:
        with self._lock:
            matches = [self._by_id[i] for i in reversed(self._order) if self._by_id[i].kind == kind]
        if workspace_id:
            matches = [r for r in matches if r.workspace_id == workspace_id]
        return matches[:limit]

    def update_status(self, record_id: str, new_status: str) -> MemoryRecord:
        """Append a new row for the same id with the new status. Replay keeps
        the last row; no earlier line is changed."""
        old = self.get(record_id)
        if old is None:
            raise KeyError(record_id)
        return self.append(replace(old, status=new_status))

    def count(self) -> int:
        with self._lock:
            return len(self._by_id)

    def stats(self) -> dict[str, Any]:
        with self._lock:
            return {
                "persistent": self._persist,
                "records": len(self._by_id),
                **self._load_stats,
            }
