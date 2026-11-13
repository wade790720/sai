"""Domain Placement — WORLD-001C.

The many-to-many bridge between Knowledge and Domain Candidates. One
Knowledge object may relate to zero, one, or several Domains; a placement
means "meaningfully relevant to," never "verified," never "the one true
folder." `KnowledgeCandidate.galaxy_id` was audited and deliberately NOT
reused here. It was single-valued. Overloading it for a many-to-many,
user-specific relation would have been exactly the conflation WORLD-001C's
docs gate was told to check for and refuse. The field still loads on old
rows and is not region membership.

    PLACEMENT != TRUTH.
    KNOWLEDGE_REF <-> DOMAIN_REF is many-to-many, not a folder.

Same append-only JSONL discipline, same SupportKind vocabulary
(sai.runtime.domain_candidate) as everything else in the Personal World
layer, no numeric confidence score.
"""

from __future__ import annotations

import json
import logging
import threading
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional
from uuid import uuid4

from sai.errors import PersistenceError
from sai.jsonl_store import append_jsonl_line, read_jsonl_safe
from sai.models.secrets import scrub_secrets
from sai.paths import get_sai_root
from sai.runtime.domain_candidate import SupportKind
from sai.vocabulary import CANDIDATE_STATUS, DEFAULT_WORKSPACE_ID, REJECTED_STATUS


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_placement_id() -> str:
    return f"place_{uuid4().hex[:12]}"


@dataclass
class PlacementObservation:
    support_kind: SupportKind
    #: A distinct identity for this observation — a run_id, most commonly.
    observation_ref: str
    reason: str = ""
    explicit: bool = False
    independence_key: Optional[str] = None


@dataclass
class DomainPlacement:
    id: str = field(default_factory=new_placement_id)
    workspace_id: str = DEFAULT_WORKSPACE_ID
    knowledge_ref: str = ""
    domain_ref: str = ""
    #: CANDIDATE(=PROVISIONAL)/CONFIRMED/REJECTED — WORLD-001D governs
    #: transitions; nothing in this ticket ever writes CONFIRMED.
    lifecycle: str = CANDIDATE_STATUS
    created_at: str = field(default_factory=_utcnow)
    updated_at: str = field(default_factory=_utcnow)
    last_observed_at: str = field(default_factory=_utcnow)
    observation_count: int = 0
    explicit: bool = False
    support_refs: list[str] = field(default_factory=list)
    observation_refs: list[str] = field(default_factory=list)
    independence_groups: list[str] = field(default_factory=list)
    formation_reason: str = ""
    origin_mix: dict[str, int] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_safe_dict(self, resolver: Any = None) -> dict[str, Any]:
        """resolver (a KeyResolver): serve independence_groups as document keys (LIB-IDEAL-004)."""
        data = asdict(self)
        if resolver is not None:
            data["independence_groups"] = resolver.keys(self.independence_groups)
        return scrub_secrets(data)


_REQUIRED_FIELDS = ("id", "knowledge_ref", "domain_ref", "created_at", "updated_at")


def _row_to_placement(row: dict[str, Any]) -> Optional[DomainPlacement]:
    if not all(k in row for k in _REQUIRED_FIELDS):
        return None
    try:
        return DomainPlacement(
            id=str(row["id"]),
            workspace_id=str(row.get("workspace_id") or DEFAULT_WORKSPACE_ID),
            knowledge_ref=str(row["knowledge_ref"]),
            domain_ref=str(row["domain_ref"]),
            lifecycle=str(row.get("lifecycle") or CANDIDATE_STATUS),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
            last_observed_at=str(row.get("last_observed_at") or row["updated_at"]),
            observation_count=int(row.get("observation_count") or 0),
            explicit=bool(row.get("explicit")),
            support_refs=list(row.get("support_refs") or []),
            observation_refs=list(row.get("observation_refs") or []),
            independence_groups=list(row.get("independence_groups") or []),
            formation_reason=str(row.get("formation_reason") or ""),
            origin_mix=dict(row.get("origin_mix") or {}),
            metadata=dict(row.get("metadata") or {}),
        )
    except Exception:  # noqa: BLE001 — a structurally-odd row is skipped, not fatal
        return None


#: TRACK-A A5: a re-observation is a real write only when one of these changes
#: (see DomainCandidateStore._SUPPORT_FIELDS).
_SUPPORT_FIELDS = ("support_refs", "observation_refs", "independence_groups", "explicit")


class DomainPlacementStore:
    """Append-only JSONL. Identity = (workspace_id, knowledge_ref, domain_ref)
    — stable, idempotent, many rows possible over time but exactly one
    CURRENT row per tuple (latest wins, same "last write wins" replay as
    every other sai.runtime store)."""

    def __init__(self, *, persist: bool = True, persist_dir: Optional[Path] = None) -> None:
        self._lock = threading.Lock()
        # TRACK-A A5: one lock across find + merge + append (see DomainCandidateStore).
        self._write = threading.RLock()
        self._persist = persist
        self._persist_dir = persist_dir
        self._current: dict[str, DomainPlacement] = {}
        self._order: list[str] = []
        self._load_stats = {"total_lines": 0, "valid_lines": 0, "skipped_lines": 0}
        #: Called after each appended row, set by SaiCore. Must not block and must not raise into the write.
        self.on_change: Optional[Callable[[], None]] = None
        if self._persist:
            self._load_existing()

    def _dir(self) -> Path:
        path = self._persist_dir if self._persist_dir is not None else get_sai_root() / "data" / "world"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _file(self) -> Path:
        return self._dir() / "domain_placements.jsonl"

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
        self._changed()  # a reset or restore swapped the file under every listener

    def _load_existing(self) -> None:
        rows, stats = read_jsonl_safe(self._file())
        parse_skipped = 0
        with self._lock:
            for row in rows:
                placement = _row_to_placement(row)
                if placement is None:
                    parse_skipped += 1
                    continue
                if placement.id not in self._current:
                    self._order.append(placement.id)
                self._current[placement.id] = placement
            self._load_stats = {
                "total_lines": stats["total_lines"],
                "valid_lines": stats["valid_lines"],
                "skipped_lines": stats["skipped_lines"] + parse_skipped,
            }

    def _append_and_index(self, placement: DomainPlacement) -> DomainPlacement:
        if self._persist:
            try:
                line = json.dumps(placement.to_safe_dict(), ensure_ascii=False, default=str)
                append_jsonl_line(self._file(), line)
            except Exception as exc:  # noqa: BLE001
                raise PersistenceError(
                    subsystem="domain_placement_store",
                    operation="append",
                    path_category="world_domain_placements",
                    cause=exc,
                ) from exc
        with self._lock:
            if placement.id not in self._current:
                self._order.append(placement.id)
            self._current[placement.id] = placement
        self._changed()
        return placement

    def _changed(self) -> None:
        if self.on_change is not None:
            try:
                self.on_change()
            except Exception:  # noqa: BLE001 - a listener never fails the row already written
                logging.getLogger(__name__).exception("placement store listener")

    def _find(self, *, workspace_id: str, knowledge_ref: str, domain_ref: str) -> Optional[DomainPlacement]:
        with self._lock:
            for p in self._current.values():
                if p.workspace_id == workspace_id and p.knowledge_ref == knowledge_ref and p.domain_ref == domain_ref:
                    return p
        return None

    def record_or_reinforce(
        self, *, workspace_id: str, knowledge_ref: str, domain_ref: str, observation: PlacementObservation
    ) -> DomainPlacement:
        """The AUTOMATIC write path (DomainFormationService only). Same
        (workspace, knowledge_ref, domain_ref) tuple always resolves to the
        SAME row — repeated processing of one shared turn/run reinforces
        observation history, never duplicates the edge.

        A REJECTED row (WORLD-001D: a human explicitly detached this
        placement) is returned UNCHANGED — never silently reinforced or
        revived back to active. That would let ordinary conversation undo a
        human's explicit correction; only `attach()` (the explicit human
        governance path) may revive a detached placement. A Domain's or
        Knowledge's OWN rejection is not checked here at all — that hides a
        placement at READ time in the graph projection based on the CURRENT
        lifecycle of its two endpoints (see world_graph.py), never a
        write-time cascade, so a rejected Domain's placement rows stay
        exactly as they were."""
        with self._write:
            existing = self._find(workspace_id=workspace_id, knowledge_ref=knowledge_ref, domain_ref=domain_ref)
            if existing is not None and existing.lifecycle == REJECTED_STATUS:
                return existing
            if existing is not None:
                merged = self._merge(existing, observation)
                if all(getattr(merged, f) == getattr(existing, f) for f in _SUPPORT_FIELDS):
                    return existing  # TRACK-A A5: nothing new to support it — no row, no count change
                return self._append_and_index(merged)
            return self._append_and_index(self._merge(
                DomainPlacement(workspace_id=workspace_id, knowledge_ref=knowledge_ref, domain_ref=domain_ref), observation
            ))

    def attach(
        self, *, workspace_id: str, knowledge_ref: str, domain_ref: str, by: str = "user", reason: str = ""
    ) -> DomainPlacement:
        """WORLD-001D. The EXPLICIT human governance path — the only way a
        previously-detached (REJECTED-lifecycle) placement can become active
        again. Always explicit-user provenance, always ends CANDIDATE
        (PROVISIONAL — this ticket never auto-confirms a placement either)."""
        with self._write:  # Track A R7: one write lock with reset/restore
            existing = self._find(workspace_id=workspace_id, knowledge_ref=knowledge_ref, domain_ref=domain_ref)
            observation = PlacementObservation(
                support_kind=SupportKind.EXPLICIT_USER_NAMED,
                observation_ref=f"manual:{by}:{_utcnow()}",
                reason=reason or "manually attached by the user",
                explicit=True,
            )
            base = existing if existing is not None else DomainPlacement(
                workspace_id=workspace_id, knowledge_ref=knowledge_ref, domain_ref=domain_ref
            )
            merged = self._merge(base, observation)
            # A revived placement is explicitly reactivated — CANDIDATE, not
            # whatever REJECTED state it was frozen in.
            return self._append_and_index(replace(merged, lifecycle=CANDIDATE_STATUS))

    def detach(self, placement_id: str, *, by: str = "user", reason: str = "") -> Optional[DomainPlacement]:
        """WORLD-001D. Removes a placement from the active graph projection
        without deleting the Knowledge or Domain, and without erasing the
        row's own observation history — same REJECTED-lifecycle,
        read-time-only-hiding discipline DomainCandidate/Knowledge already
        use elsewhere in this codebase."""
        with self._write:  # Track A R7: one write lock with reset/restore
            old = self.get(placement_id)
            if old is None:
                return None
            meta = dict(old.metadata)
            meta["detached_by"] = by
            if reason:
                meta["detach_reason"] = reason
            return self._append_and_index(replace(old, lifecycle=REJECTED_STATUS, updated_at=_utcnow(), metadata=meta))

    def get(self, placement_id: str) -> Optional[DomainPlacement]:
        with self._lock:
            return self._current.get(placement_id)

    def _merge(self, placement: DomainPlacement, observation: PlacementObservation) -> DomainPlacement:
        support_refs = list(placement.support_refs)
        obs_refs = list(placement.observation_refs)
        independence = list(placement.independence_groups)
        origin_mix = dict(placement.origin_mix)

        if observation.observation_ref not in obs_refs:
            obs_refs.append(observation.observation_ref)
        if observation.observation_ref not in support_refs:
            support_refs.append(observation.observation_ref)
        if observation.independence_key:
            if observation.independence_key not in independence:
                independence.append(observation.independence_key)
            if observation.independence_key not in support_refs:
                support_refs.append(observation.independence_key)

        origin_mix[observation.support_kind.value] = origin_mix.get(observation.support_kind.value, 0) + 1

        return replace(
            placement,
            updated_at=_utcnow(),
            last_observed_at=_utcnow(),
            explicit=placement.explicit or observation.explicit,
            support_refs=support_refs,
            observation_refs=obs_refs,
            independence_groups=independence,
            observation_count=len(obs_refs),
            origin_mix=origin_mix,
            formation_reason=observation.reason or placement.formation_reason,
        )

    def list_all(self, *, workspace_id: Optional[str] = None, limit: int = 2000) -> list[DomainPlacement]:
        with self._lock:
            items = list(self._current.values())
        if workspace_id:
            items = [p for p in items if p.workspace_id == workspace_id]
        items.sort(key=lambda p: p.updated_at, reverse=True)
        return items[:limit]

    def for_knowledge(self, *, workspace_id: str, knowledge_ref: str) -> list[DomainPlacement]:
        return [p for p in self.list_all(workspace_id=workspace_id) if p.knowledge_ref == knowledge_ref]

    def for_domain(self, *, workspace_id: str, domain_ref: str) -> list[DomainPlacement]:
        return [p for p in self.list_all(workspace_id=workspace_id) if p.domain_ref == domain_ref]

    def stats(self) -> dict[str, Any]:
        with self._lock:
            return {
                "persistent": self._persist,
                "placements": len(self._current),
                **self._load_stats,
            }


__all__ = ["DomainPlacement", "DomainPlacementStore", "PlacementObservation", "new_placement_id"]
