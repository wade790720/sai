"""Self Review — evidence-based observation about past runs (MVP-005).

A SelfReviewRecord is what Sai concluded from inspecting its own trustworthy
Runtime History/Outcome/Memory evidence — kept separate from all of:
  RuntimeEvent (sai.runtime.stream)   = what execution did
  OutcomeRecord (sai.runtime.outcome) = how the user judged a run
  MemoryRecord (sai.runtime.memory)   = reusable learned experience
  AdjustmentProposal (sai.runtime.proposal) = a requested future change

A review is read-only reasoning about evidence. It never mutates anything.
"""

from __future__ import annotations

import json
import threading
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Optional
from uuid import uuid4

from sai.errors import PersistenceError
from sai.models.secrets import scrub_secrets
from sai.paths import get_sai_root
from sai.jsonl_store import read_jsonl_safe
from sai.runtime.personal_context import DEFAULT_WORKSPACE_ID


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_review_id() -> str:
    return f"rev_{uuid4().hex[:12]}"


class SelfReviewStatus(str, Enum):
    COMPLETED = "COMPLETED"
    SKIPPED = "SKIPPED"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"


@dataclass
class SelfReviewRecord:
    id: str = field(default_factory=new_review_id)
    workspace_id: str = DEFAULT_WORKSPACE_ID
    created_at: str = field(default_factory=_utcnow)
    source_run_ids: list[str] = field(default_factory=list)
    outcome_ids: list[str] = field(default_factory=list)
    # One of sai.runtime.self_review's deterministic review classes
    # (REPEATED_FAILURE|ROUTING_ISSUE|CONTEXT_ISSUE|WORKFLOW_PATTERN), or
    # None when review_status is SKIPPED/INSUFFICIENT_EVIDENCE.
    review_type: Optional[str] = None
    observation: str = ""
    evidence: dict[str, Any] = field(default_factory=dict)
    impact: str = ""
    confidence: float = 0.0
    review_status: str = SelfReviewStatus.SKIPPED.value
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_safe_dict(self) -> dict[str, Any]:
        return scrub_secrets(asdict(self))


_REQUIRED_FIELDS = ("id", "created_at", "review_status")


def _row_to_record(row: dict[str, Any]) -> Optional[SelfReviewRecord]:
    if not all(k in row for k in _REQUIRED_FIELDS):
        return None
    try:
        return SelfReviewRecord(
            id=str(row["id"]),
            workspace_id=str(row.get("workspace_id") or DEFAULT_WORKSPACE_ID),
            created_at=str(row["created_at"]),
            source_run_ids=list(row.get("source_run_ids") or []),
            outcome_ids=list(row.get("outcome_ids") or []),
            review_type=row.get("review_type"),
            observation=str(row.get("observation") or ""),
            evidence=dict(row.get("evidence") or {}),
            impact=str(row.get("impact") or ""),
            confidence=float(row.get("confidence") or 0.0),
            review_status=str(row["review_status"]),
            metadata=dict(row.get("metadata") or {}),
        )
    except Exception:  # noqa: BLE001 — a structurally-odd row is skipped, not fatal
        return None


class SelfReviewStore:
    """Append-oriented, JSONL-backed SelfReviewRecord store. No DB, no rewrite.

    A review is a historical record of reasoning, not a workflow item — it
    has no status-transition seam (unlike AdjustmentProposal).
    """

    def __init__(self, *, persist: bool = True, persist_dir: Optional[Path] = None) -> None:
        self._lock = threading.Lock()
        self._persist = persist
        self._persist_dir = persist_dir
        self._by_id: dict[str, SelfReviewRecord] = {}
        self._order: list[str] = []
        self._load_stats = {"total_lines": 0, "valid_lines": 0, "skipped_lines": 0}
        if self._persist:
            self._load_existing()

    def _dir(self) -> Path:
        path = self._persist_dir if self._persist_dir is not None else get_sai_root() / "data" / "reviews"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _file(self) -> Path:
        return self._dir() / "reviews.jsonl"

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

    def append(self, record: SelfReviewRecord) -> SelfReviewRecord:
        # AUDIT-CORR-001 F04: persist BEFORE publishing to the in-memory index.
        # Mutating RAM first meant a failed durable write left the record
        # readable until restart and gone afterwards - two truths at once.
        if self._persist:
            try:
                line = json.dumps(record.to_safe_dict(), ensure_ascii=False, default=str)
                with self._file().open("a", encoding="utf-8") as f:
                    f.write(line + "\n")
            except Exception as exc:  # noqa: BLE001
                raise PersistenceError(
                    subsystem="review_store", operation="append", path_category="reviews", cause=exc
                ) from exc
        with self._lock:
            if record.id not in self._by_id:
                self._order.append(record.id)
            self._by_id[record.id] = record
        return record

    def get(self, review_id: str) -> Optional[SelfReviewRecord]:
        with self._lock:
            return self._by_id.get(review_id)

    def list_recent(self, limit: int = 20, *, workspace_id: Optional[str] = None) -> list[SelfReviewRecord]:
        with self._lock:
            records = [self._by_id[i] for i in reversed(self._order)]
        if workspace_id:
            records = [r for r in records if r.workspace_id == workspace_id]
        return records[:limit]

    def stats(self) -> dict[str, Any]:
        with self._lock:
            return {
                "persistent": self._persist,
                "total": len(self._by_id),
                **self._load_stats,
            }
