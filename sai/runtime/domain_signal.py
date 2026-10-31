"""Domain Signal — WORLD-001A.

One conversation about logo spacing means "Design" was relevant to this
turn. It does not mean a durable "Design Galaxy" should exist — that
decision (if it ever happens) belongs to WORLD-001B, which does not exist
yet. This module only records that the signal occurred, durably enough for
WORLD-001B to later replay it, and deliberately builds no promotion path.

    DOMAIN SIGNAL  != DOMAIN
    OBSERVED       != GOVERNED

Same append-only JSONL discipline as every other store in sai.runtime /
sai.cognition (PersonalContextStore, GrowthEventStore, KnowledgeCandidateStore):
edits and repeats append a new row for the same id, nothing is rewritten in
place, current state is "latest row per id" on reload.
"""

from __future__ import annotations

import json
import threading
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from uuid import uuid4

from sai.errors import PersistenceError
from sai.jsonl_store import append_jsonl_line, read_jsonl_safe
from sai.models.secrets import scrub_secrets
from sai.paths import get_sai_root
from sai.vocabulary import DEFAULT_WORKSPACE_ID


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_signal_id() -> str:
    return f"dsig_{uuid4().hex[:12]}"


#: Whether the user named the domain themselves, or Sai inferred it from the
#: turn's content — the same explicit-vs-inferred distinction WORLD-001A
#: requires for Self items, kept here rather than reusing PersonalContextOrigin
#: because a Domain Signal is not a Self item and must not import that module.
USER_NAMED = "USER_NAMED"
INFERRED = "INFERRED"


@dataclass
class DomainSignal:
    id: str = field(default_factory=new_signal_id)
    workspace_id: str = DEFAULT_WORKSPACE_ID
    #: Proposed label only — not a governed Domain/Galaxy id. Free text,
    #: normalized for dedup, never validated against a fixed taxonomy here.
    label: str = ""
    origin: str = INFERRED  # USER_NAMED | INFERRED
    #: Short human-readable reason this label seemed relevant to the turn.
    reason: str = ""
    created_at: str = field(default_factory=_utcnow)
    updated_at: str = field(default_factory=_utcnow)
    source_run_ids: list[str] = field(default_factory=list)
    #: How many turns have produced this same (workspace, normalized label)
    #: signal — repetition strengthens the signal without creating a Domain.
    observed_count: int = 1
    #: WORLD-001B. Distinct provider:external_id keys backing this label —
    #: empty for a conversation-only signal. KNOWLEDGE-TRUST-001 independence
    #: semantics apply: two transcript variants of one video contribute the
    #: SAME key here, so this list's length is the independent-source count,
    #: never the mention count.
    independence_keys: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_safe_dict(self) -> dict[str, Any]:
        return scrub_secrets(asdict(self))


_REQUIRED_FIELDS = ("id", "label", "created_at", "updated_at")


def _row_to_signal(row: dict[str, Any]) -> Optional[DomainSignal]:
    if not all(k in row for k in _REQUIRED_FIELDS):
        return None
    try:
        return DomainSignal(
            id=str(row["id"]),
            workspace_id=str(row.get("workspace_id") or DEFAULT_WORKSPACE_ID),
            label=str(row["label"]),
            origin=str(row.get("origin") or INFERRED),
            reason=str(row.get("reason") or ""),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
            source_run_ids=list(row.get("source_run_ids") or []),
            observed_count=int(row.get("observed_count") or 1),
            independence_keys=list(row.get("independence_keys") or []),
            metadata=dict(row.get("metadata") or {}),
        )
    except Exception:  # noqa: BLE001 — a structurally-odd row is skipped, not fatal
        return None


def is_archived(signal: DomainSignal) -> bool:
    """TEST-DATA-CLEANUP-001: an archived signal is invisible to lookup and so to
    formation; a later mention of its label starts a new signal from zero."""
    cleanup = signal.metadata.get("cleanup")
    return isinstance(cleanup, dict) and cleanup.get("status") == "archived"


# LIB-GROWTH-DOMAIN-CANDIDATES-001: growth writes domain signals as candidates, never formal domains.
# Callers: domain_formation.evaluate_source_growth, library_reorg needs_shelf marking,
# tests/test_lib_growth_domain_candidates_001.py. Extends this existing store (not a new file).
# JSONL rows keep created_at/updated_at as ISO-8601 UTC seconds; metadata adds kind/origin/status.
GROWTH_CANDIDATE_KIND = "candidate"
GROWTH_CANDIDATE_ORIGIN = "growth"
CANDIDATE_STATUS_OPEN = "open"
CANDIDATE_STATUS_NEEDS_SHELF = "needs_shelf"


def is_growth_candidate(signal: DomainSignal) -> bool:
    """True when this signal is growth material for reorg, not a formal domain."""
    meta = signal.metadata or {}
    return meta.get("kind") == GROWTH_CANDIDATE_KIND or meta.get("origin") == GROWTH_CANDIDATE_ORIGIN


def candidate_status(signal: DomainSignal) -> str:
    """open | needs_shelf — needs_shelf does not consume a MAX_DOMAINS slot."""
    status = str((signal.metadata or {}).get("status") or CANDIDATE_STATUS_OPEN)
    return status if status else CANDIDATE_STATUS_OPEN


def _normalize_label(label: str) -> str:
    return " ".join(str(label or "").strip().lower().split())


class DomainSignalStore:
    """Append-only JSONL, same contract as PersonalContextStore/GrowthEventStore."""

    def __init__(self, *, persist: bool = True, persist_dir: Optional[Path] = None) -> None:
        self._lock = threading.Lock()
        self._write = threading.RLock()  # Track A R7: reset/restore hold it across replace + reload
        self._persist = persist
        self._persist_dir = persist_dir
        self._current: dict[str, DomainSignal] = {}
        self._order: list[str] = []
        self._load_stats = {"total_lines": 0, "valid_lines": 0, "skipped_lines": 0}
        if self._persist:
            self._load_existing()

    def _dir(self) -> Path:
        path = self._persist_dir if self._persist_dir is not None else get_sai_root() / "data" / "world"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _file(self) -> Path:
        return self._dir() / "domain_signals.jsonl"

    def file_path(self) -> Path:
        """WORLD-001E.1: on-disk file backing this store, for world_reset.py."""
        return self._file()

    @property
    def is_persistent(self) -> bool:
        """WORLD-001E.1: see PersonalContextStore.is_persistent's docstring."""
        return self._persist

    def raw_rows(self) -> list[dict[str, Any]]:
        """WORLD-001E.1: unparsed JSONL rows exactly as persisted."""
        rows, _ = read_jsonl_safe(self._file())
        return rows

    def reload_from_disk(self) -> None:
        """WORLD-001E.1: re-sync in-memory state after an external rewrite."""
        with self._write:  # Track A R7: one write lock with reset/restore
            with self._lock:
                self._current.clear()
                self._order.clear()
            self._load_existing()

    def _load_existing(self) -> None:
        rows, stats = read_jsonl_safe(self._file())
        parse_skipped = 0
        with self._lock:
            for row in rows:
                signal = _row_to_signal(row)
                if signal is None:
                    parse_skipped += 1
                    continue
                if signal.id not in self._current:
                    self._order.append(signal.id)
                self._current[signal.id] = signal
            self._load_stats = {
                "total_lines": stats["total_lines"],
                "valid_lines": stats["valid_lines"],
                "skipped_lines": stats["skipped_lines"] + parse_skipped,
            }

    def _append_and_index(self, signal: DomainSignal) -> DomainSignal:
        if self._persist:
            try:
                line = json.dumps(signal.to_safe_dict(), ensure_ascii=False, default=str)
                append_jsonl_line(self._file(), line)
            except Exception as exc:  # noqa: BLE001
                raise PersistenceError(
                    subsystem="domain_signal_store",
                    operation="append",
                    path_category="world_domain_signals",
                    cause=exc,
                ) from exc
        with self._lock:
            if signal.id not in self._current:
                self._order.append(signal.id)
            self._current[signal.id] = signal
        return signal

    def _find(self, *, workspace_id: str, normalized_label: str) -> Optional[DomainSignal]:
        with self._lock:
            for signal in self._current.values():
                if (signal.workspace_id == workspace_id and _normalize_label(signal.label) == normalized_label
                        and not is_archived(signal)):
                    return signal
        return None

    def get(self, signal_id: str) -> Optional[DomainSignal]:
        with self._lock:
            return self._current.get(signal_id)

    def find_by_label(self, *, workspace_id: str, label: str) -> Optional[DomainSignal]:
        """WORLD-001B: re-fetch a signal's current (post-record) state by
        label — used right after PersonalWorldRouter.route() to decide
        formation from up-to-date observed_count/source_run_ids."""
        return self._find(workspace_id=workspace_id, normalized_label=_normalize_label(label))

    def record(
        self,
        *,
        workspace_id: str = DEFAULT_WORKSPACE_ID,
        label: str,
        origin: str = INFERRED,
        reason: str = "",
        run_id: Optional[str] = None,
        independence_key: Optional[str] = None,
        metadata: Optional[dict[str, Any]] = None,
    ) -> DomainSignal:
        """Record one occurrence. A repeat of the same (workspace, label)
        strengthens the existing signal (observed_count, reason, run_ids)
        rather than creating a second row for the same domain.

        `independence_key` (WORLD-001B) is set only for source-grounded
        signals — a provider:external_id key. Two transcript variants of one
        video pass the SAME key, so independence_keys' length is always the
        independent-source count, never the mention count. When set,
        `run_id` is deliberately NOT added to source_run_ids: that field
        stays a pure "distinct conversation turn" count, kept orthogonal to
        source independence so formation policy can tell "two conversation
        turns" apart from "one source activation" without conflating them.

        `metadata` (LIB-GROWTH-DOMAIN-CANDIDATES-001) merges into the row:
        growth candidates set kind/origin/status without creating a Domain."""
        with self._write:  # Track A R7: one write lock with reset/restore
            label = str(label or "").strip()
            norm = _normalize_label(label)
            patch = dict(metadata or {})
            existing = self._find(workspace_id=workspace_id, normalized_label=norm) if norm else None
            if existing is not None:
                run_ids = list(existing.source_run_ids)
                if run_id and not independence_key and run_id not in run_ids:
                    run_ids.append(run_id)
                independence_keys = list(existing.independence_keys)
                if independence_key and independence_key not in independence_keys:
                    independence_keys.append(independence_key)
                # USER_NAMED is stronger signal than INFERRED — an explicit naming
                # upgrades a previously-inferred signal, never the reverse.
                new_origin = USER_NAMED if USER_NAMED in (existing.origin, origin) else INFERRED
                merged_meta = {**(existing.metadata or {}), **patch}
                return self._append_and_index(
                    replace(
                        existing,
                        origin=new_origin,
                        reason=reason or existing.reason,
                        updated_at=_utcnow(),
                        source_run_ids=run_ids,
                        independence_keys=independence_keys,
                        observed_count=existing.observed_count + 1,
                        metadata=merged_meta,
                    )
                )
            return self._append_and_index(
                DomainSignal(
                    workspace_id=workspace_id,
                    label=label,
                    origin=origin,
                    reason=reason,
                    source_run_ids=[run_id] if (run_id and not independence_key) else [],
                    independence_keys=[independence_key] if independence_key else [],
                    metadata=patch,
                )
            )

    def list_recent(
        self, *, workspace_id: Optional[str] = None, limit: int = 50
    ) -> list[DomainSignal]:
        with self._lock:
            signals = list(self._current.values())
        if workspace_id:
            signals = [s for s in signals if s.workspace_id == workspace_id]
        signals.sort(key=lambda s: s.updated_at, reverse=True)
        return signals[:limit]

    def stats(self) -> dict[str, Any]:
        with self._lock:
            return {
                "persistent": self._persist,
                "signals": len(self._current),
                **self._load_stats,
            }


__all__ = [
    "DomainSignal",
    "DomainSignalStore",
    "USER_NAMED",
    "INFERRED",
    "new_signal_id",
    "is_archived",
    "GROWTH_CANDIDATE_KIND",
    "GROWTH_CANDIDATE_ORIGIN",
    "CANDIDATE_STATUS_OPEN",
    "CANDIDATE_STATUS_NEEDS_SHELF",
    "is_growth_candidate",
    "candidate_status",
]
