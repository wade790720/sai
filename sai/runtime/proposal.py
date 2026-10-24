"""Adjustment Proposal — a requested future change, never an executed one (MVP-005).

Core safety principle: Proposal != Execution. Sai may say "I think this
should change" (a PROPOSED, later possibly APPROVED, record). It may never
say "I changed it" through anything in this module — nothing here ever
touches source code, config, ModelRouter, Personal Context, or Knowledge.

Kept separate from MemoryRecord on purpose: Memory is learned experience
(what happened, reusable as context); a Proposal is a requested future
change (a workflow item with a status lifecycle) — different semantics,
different store.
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


def new_proposal_id() -> str:
    return f"prop_{uuid4().hex[:12]}"


class ProposalTargetScope(str, Enum):
    RUNTIME_ROUTING = "RUNTIME_ROUTING"
    PROMPT_POLICY = "PROMPT_POLICY"
    CONTEXT_SELECTION = "CONTEXT_SELECTION"
    KNOWLEDGE_RETRIEVAL = "KNOWLEDGE_RETRIEVAL"
    WORKFLOW = "WORKFLOW"
    UI_BEHAVIOR = "UI_BEHAVIOR"
    CONFIGURATION = "CONFIGURATION"
    SOURCE_CODE = "SOURCE_CODE"  # allowed as a proposal only — never executed here


class ProposalStatus(str, Enum):
    PROPOSED = "PROPOSED"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    # Schema-valid so a FUTURE executor has somewhere to land — MVP-005 has
    # no endpoint or code path that ever writes this value.
    APPLIED = "APPLIED"


@dataclass
class AdjustmentProposal:
    id: str = field(default_factory=new_proposal_id)
    workspace_id: str = DEFAULT_WORKSPACE_ID
    created_at: str = field(default_factory=_utcnow)
    source_review_id: str = ""
    source_run_ids: list[str] = field(default_factory=list)
    observation: str = ""
    evidence: dict[str, Any] = field(default_factory=dict)
    proposed_change: str = ""
    target_scope: str = ProposalTargetScope.WORKFLOW.value
    expected_benefit: str = ""
    risk: str = ""
    confidence: float = 0.0
    requires_approval: bool = True
    status: str = ProposalStatus.PROPOSED.value
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_safe_dict(self) -> dict[str, Any]:
        return scrub_secrets(asdict(self))


_REQUIRED_FIELDS = ("id", "created_at", "status", "target_scope")


def _row_to_record(row: dict[str, Any]) -> Optional[AdjustmentProposal]:
    if not all(k in row for k in _REQUIRED_FIELDS):
        return None
    try:
        return AdjustmentProposal(
            id=str(row["id"]),
            workspace_id=str(row.get("workspace_id") or DEFAULT_WORKSPACE_ID),
            created_at=str(row["created_at"]),
            source_review_id=str(row.get("source_review_id") or ""),
            source_run_ids=list(row.get("source_run_ids") or []),
            observation=str(row.get("observation") or ""),
            evidence=dict(row.get("evidence") or {}),
            proposed_change=str(row.get("proposed_change") or ""),
            target_scope=str(row["target_scope"]),
            expected_benefit=str(row.get("expected_benefit") or ""),
            risk=str(row.get("risk") or ""),
            confidence=float(row.get("confidence") or 0.0),
            requires_approval=bool(row.get("requires_approval", True)),
            status=str(row["status"]),
            metadata=dict(row.get("metadata") or {}),
        )
    except Exception:  # noqa: BLE001 — a structurally-odd row is skipped, not fatal
        return None


class ProposalStore:
    """Append-oriented, JSONL-backed AdjustmentProposal store. No DB, no
    rewrite — a status change or evidence update is a new row for the same
    id (last write wins on replay), same discipline as MemoryStore."""

    def __init__(self, *, persist: bool = True, persist_dir: Optional[Path] = None) -> None:
        self._lock = threading.Lock()
        self._persist = persist
        self._persist_dir = persist_dir
        self._by_id: dict[str, AdjustmentProposal] = {}
        self._order: list[str] = []
        self._load_stats = {"total_lines": 0, "valid_lines": 0, "skipped_lines": 0}
        if self._persist:
            self._load_existing()

    def _dir(self) -> Path:
        path = self._persist_dir if self._persist_dir is not None else get_sai_root() / "data" / "proposals"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _file(self) -> Path:
        return self._dir() / "proposals.jsonl"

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
                self._by_id[rec.id] = rec  # last write for an id wins
            self._load_stats = {
                "total_lines": stats["total_lines"],
                "valid_lines": stats["valid_lines"],
                "skipped_lines": stats["skipped_lines"] + parse_skipped,
            }

    def append(self, record: AdjustmentProposal) -> AdjustmentProposal:
        # AUDIT-CORR-001 F04: persist BEFORE publishing to the in-memory index.
        # Mutating RAM first meant a failed durable write left the record
        # readable until restart and gone afterwards - two truths at once.
        if self._persist:
            try:
                line = json.dumps(record.to_safe_dict(), ensure_ascii=False, default=str)
                append_jsonl_line(self._file(), line)
            except Exception as exc:  # noqa: BLE001
                raise PersistenceError(
                    subsystem="proposal_store", operation="append", path_category="proposals", cause=exc
                ) from exc
        with self._lock:
            if record.id not in self._by_id:
                self._order.append(record.id)
            self._by_id[record.id] = record
        return record

    def get(self, proposal_id: str) -> Optional[AdjustmentProposal]:
        with self._lock:
            return self._by_id.get(proposal_id)

    def list_recent(self, limit: int = 20, *, workspace_id: Optional[str] = None) -> list[AdjustmentProposal]:
        with self._lock:
            records = [self._by_id[i] for i in reversed(self._order)]
        if workspace_id:
            records = [r for r in records if r.workspace_id == workspace_id]
        return records[:limit]

    def list_by_status(
        self, status: str, *, workspace_id: Optional[str] = None, limit: int = 20
    ) -> list[AdjustmentProposal]:
        with self._lock:
            records = [self._by_id[i] for i in reversed(self._order) if self._by_id[i].status == status]
        if workspace_id:
            records = [r for r in records if r.workspace_id == workspace_id]
        return records[:limit]

    def update_status(self, proposal_id: str, new_status: str) -> AdjustmentProposal:
        """Raw status write — no allowed-transition validation here (that
        lives in sai.runtime.self_review.approve_or_reject_proposal, the only
        caller reachable from SaiCore/HTTP). Mirrors MemoryStore.update_status."""
        old = self.get(proposal_id)
        if old is None:
            raise KeyError(proposal_id)
        return self.append(replace(old, status=new_status))

    def update_evidence(
        self,
        proposal_id: str,
        *,
        source_run_ids: list[str],
        confidence: float,
        extra_review_id: Optional[str] = None,
        evidence: Optional[dict[str, Any]] = None,
        observation: Optional[str] = None,
        text_fields: Optional[dict[str, Any]] = None,
    ) -> AdjustmentProposal:
        """Proposal deduplication (MVP-005 §17): merge new evidence into an
        already-PROPOSED proposal with the same signature instead of creating
        a duplicate. A new row for the same id — never rewrites a prior line.
        PROPOSAL-ZH-TW-001: the merged evidence, its English observation and
        its sentence data are replaced together."""
        old = self.get(proposal_id)
        if old is None:
            raise KeyError(proposal_id)
        metadata = {**old.metadata, **(text_fields or {})}
        review_ids = list(metadata.get("review_ids") or [])
        if extra_review_id and extra_review_id not in review_ids:
            review_ids.append(extra_review_id)
        metadata["review_ids"] = review_ids
        updated = replace(
            old,
            source_run_ids=list(dict.fromkeys(source_run_ids)),
            confidence=max(old.confidence, confidence),
            metadata=metadata,
            evidence=evidence if evidence is not None else old.evidence,
            observation=observation if observation is not None else old.observation,
        )
        return self.append(updated)

    def stats(self) -> dict[str, Any]:
        with self._lock:
            records = list(self._by_id.values())
        counts = {"proposed": 0, "approved": 0, "rejected": 0, "applied": 0}
        for r in records:
            key = r.status.lower()
            if key in counts:
                counts[key] += 1
        return {
            "persistent": self._persist,
            "total": len(records),
            **counts,
            **self._load_stats,
        }
