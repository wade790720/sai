"""Domain Candidate — WORLD-001B.

A Domain Signal (WORLD-001A) says "this topic was relevant to one turn." A
Domain Candidate says something stronger but still provisional: "this area
has become meaningfully recurrent or explicitly important in THIS user's
world" — never "objectively true category," never a permanent Galaxy.

    DOMAIN CANDIDATE != GALAXY
    FORMED           != CONFIRMED
    PROVISIONAL       is the only lifecycle formation ever reaches automatically

`sai.cognition.capabilities.CognitivePlane.propose_galaxy_promotion` already
exists and is deliberately NOT reused here: it requires `concept_refs` that
are already known Knowledge Concepts in the universe, and its payload shape
(`proposed_galaxy_id`) is a later-stage, Knowledge-graph-specific promotion.
A Domain Candidate is broader and earlier — it can be supported by Self
items, Knowledge, Domain Signals or source-growth, alone or mixed, before
any of that is Knowledge-graph material. WORLD-001C/D own the later question
of whether a confirmed Domain ever becomes a Galaxy Promotion candidate.

Same append-only JSONL discipline as every other store in sai.runtime.
No numeric confidence score anywhere — signal strength is interpretable
support-kind counts and distinct observation refs, never a fabricated
percentage.
"""

from __future__ import annotations

import json
import logging
import threading
import unicodedata
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Optional
from uuid import uuid4

from sai.changes import DOMAIN_ACCEPTED, DOMAIN_CREATED, DOMAIN_REJECTED, record_change
from sai.cognition.universe import DEFAULT_OWNER_ID, universe_id_for_workspace
from sai.errors import PersistenceError
from sai.jsonl_store import append_jsonl_line, read_jsonl_safe
from sai.models.secrets import scrub_secrets
from sai.paths import get_sai_root
from sai.vocabulary import CANDIDATE_STATUS, CONFIRMED_STATUS, DEFAULT_WORKSPACE_ID, REJECTED_STATUS


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_domain_id() -> str:
    return f"dom_{uuid4().hex[:12]}"


def normalize_label(label: str) -> str:
    """Conservative identity: Unicode NFKC, lowercase, whitespace/punctuation
    collapsed. Exact match only — no embeddings, no fuzzy/semantic merge.
    "Software Development" and "Development" normalize to two DIFFERENT
    strings on purpose; only an explicit alias/governance relation (not built
    in v0.1) may ever treat them as the same candidate."""
    text = unicodedata.normalize("NFKC", str(label or ""))
    return " ".join(text.strip().lower().split())


#: How much Sai may do on its own in one domain: only suggest, do and tell, or just do. Stored only.
AUTOMATION_LEVELS = ("suggest", "tell", "do")
DEFAULT_AUTOMATION = AUTOMATION_LEVELS[0]


class SupportKind(str, Enum):
    """Interpretable signal-strength classes — never collapsed into a score."""

    EXPLICIT_USER_NAMED = "EXPLICIT_USER_NAMED"
    DURABLE_SELF_SUPPORT = "DURABLE_SELF_SUPPORT"
    DURABLE_KNOWLEDGE_SUPPORT = "DURABLE_KNOWLEDGE_SUPPORT"
    INFERRED_CONVERSATION_SIGNAL = "INFERRED_CONVERSATION_SIGNAL"
    SOURCE_GROUNDED_SIGNAL = "SOURCE_GROUNDED_SIGNAL"


@dataclass
class DomainCandidate:
    id: str = field(default_factory=new_domain_id)
    workspace_id: str = DEFAULT_WORKSPACE_ID
    label: str = ""
    normalized_label: str = ""
    aliases: list[str] = field(default_factory=list)
    lifecycle: str = CANDIDATE_STATUS  # CANDIDATE(=PROVISIONAL)/CONFIRMED/REJECTED — governance is WORLD-001D
    created_at: str = field(default_factory=_utcnow)
    updated_at: str = field(default_factory=_utcnow)
    last_observed_at: str = field(default_factory=_utcnow)
    observation_count: int = 0
    explicit_user_named: bool = False
    supporting_signal_ids: list[str] = field(default_factory=list)
    supporting_self_refs: list[str] = field(default_factory=list)
    supporting_knowledge_refs: list[str] = field(default_factory=list)
    supporting_source_refs: list[str] = field(default_factory=list)
    #: Distinct provider:external_id keys — KNOWLEDGE-TRUST-001 independence
    #: semantics: two transcript variants of one video are ONE group here.
    independence_groups: list[str] = field(default_factory=list)
    #: run_id / thread_id refs, deduplicated — "distinct observation" count.
    observation_refs: list[str] = field(default_factory=list)
    formation_reason: str = ""
    #: {SupportKind.value: count} — inspectable "why does Sai think this is a domain".
    origin_mix: dict[str, int] = field(default_factory=dict)
    description: Optional[str] = None
    #: ADR-074: the plain name the person confirmed. `label` stays the stable key.
    display_name: Optional[str] = None
    suggested_parent_label: Optional[str] = None
    related_domain_labels: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_safe_dict(self, resolver: Any = None) -> dict[str, Any]:
        """resolver (a KeyResolver): serve independence_groups as document keys (LIB-IDEAL-004).
        The stored row is never changed; persistence calls this without one."""
        data = asdict(self)
        if resolver is not None:
            data["independence_groups"] = resolver.keys(self.independence_groups)
        data["owner_id"] = DEFAULT_OWNER_ID
        data["universe_id"] = universe_id_for_workspace(self.workspace_id)
        return scrub_secrets(data)


_REQUIRED_FIELDS = ("id", "label", "created_at", "updated_at")


def _row_to_candidate(row: dict[str, Any]) -> Optional[DomainCandidate]:
    if not all(k in row for k in _REQUIRED_FIELDS):
        return None
    try:
        return DomainCandidate(
            id=str(row["id"]),
            workspace_id=str(row.get("workspace_id") or DEFAULT_WORKSPACE_ID),
            label=str(row["label"]),
            normalized_label=str(row.get("normalized_label") or normalize_label(row["label"])),
            aliases=list(row.get("aliases") or []),
            lifecycle=str(row.get("lifecycle") or CANDIDATE_STATUS),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
            last_observed_at=str(row.get("last_observed_at") or row["updated_at"]),
            observation_count=int(row.get("observation_count") or 0),
            explicit_user_named=bool(row.get("explicit_user_named")),
            supporting_signal_ids=list(row.get("supporting_signal_ids") or []),
            supporting_self_refs=list(row.get("supporting_self_refs") or []),
            supporting_knowledge_refs=list(row.get("supporting_knowledge_refs") or []),
            supporting_source_refs=list(row.get("supporting_source_refs") or []),
            independence_groups=list(row.get("independence_groups") or []),
            observation_refs=list(row.get("observation_refs") or []),
            formation_reason=str(row.get("formation_reason") or ""),
            origin_mix=dict(row.get("origin_mix") or {}),
            description=row.get("description"),
            display_name=row.get("display_name"),
            suggested_parent_label=row.get("suggested_parent_label"),
            related_domain_labels=list(row.get("related_domain_labels") or []),
            metadata=dict(row.get("metadata") or {}),
        )
    except Exception:  # noqa: BLE001 — a structurally-odd row is skipped, not fatal
        return None


@dataclass
class DomainObservation:
    """One thing supporting a label becoming a Domain Candidate."""

    support_kind: SupportKind
    #: A distinct identity for THIS observation — a run_id/thread_id, a
    #: PersonalContextItem id, a KnowledgeCandidate id, or an independence
    #: key. Two observations with the same ref never count as two.
    observation_ref: str
    reason: str = ""
    explicit_user_named: bool = False
    self_ref: Optional[str] = None
    knowledge_ref: Optional[str] = None
    signal_id: Optional[str] = None
    independence_key: Optional[str] = None


#: TRACK-A A5: a re-observation is a real write only when one of these changes
#: (the live path reuses `signal:<id>` as observation_ref across turns while
#: adding a new self/knowledge/source ref).
_SUPPORT_FIELDS = (
    "supporting_signal_ids", "supporting_self_refs", "supporting_knowledge_refs",
    "supporting_source_refs", "independence_groups", "observation_refs", "explicit_user_named",
)


class DomainCandidateStore:
    """Append-only JSONL, same contract as every other sai.runtime store."""

    def __init__(self, *, persist: bool = True, persist_dir: Optional[Path] = None) -> None:
        self._lock = threading.Lock()
        # TRACK-A A5: one lock across find + merge + append, so two threads
        # cannot both miss the find and form the same label twice.
        self._write = threading.RLock()
        self._persist = persist
        self._persist_dir = persist_dir
        self._current: dict[str, DomainCandidate] = {}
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
        return self._dir() / "domain_candidates.jsonl"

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
                candidate = _row_to_candidate(row)
                if candidate is None:
                    parse_skipped += 1
                    continue
                if candidate.id not in self._current:
                    self._order.append(candidate.id)
                self._current[candidate.id] = candidate
            self._load_stats = {
                "total_lines": stats["total_lines"],
                "valid_lines": stats["valid_lines"],
                "skipped_lines": stats["skipped_lines"] + parse_skipped,
            }

    def _append_and_index(self, candidate: DomainCandidate) -> DomainCandidate:
        if self._persist:
            try:
                line = json.dumps(candidate.to_safe_dict(), ensure_ascii=False, default=str)
                append_jsonl_line(self._file(), line)
            except Exception as exc:  # noqa: BLE001
                raise PersistenceError(
                    subsystem="domain_candidate_store",
                    operation="append",
                    path_category="world_domain_candidates",
                    cause=exc,
                ) from exc
        with self._lock:
            if candidate.id not in self._current:
                self._order.append(candidate.id)
            self._current[candidate.id] = candidate
        self._changed()
        return candidate

    def _changed(self) -> None:
        if self.on_change is not None:
            try:
                self.on_change()
            except Exception:  # noqa: BLE001 - a listener never fails the row already written
                logging.getLogger(__name__).exception("candidate store listener")

    def get(self, candidate_id: str) -> Optional[DomainCandidate]:
        with self._lock:
            return self._current.get(candidate_id)

    def list_active(self, *, workspace_id: Optional[str] = None, limit: int = 200) -> list[DomainCandidate]:
        with self._lock:
            items = [c for c in self._current.values() if c.lifecycle != REJECTED_STATUS]
        if workspace_id:
            items = [c for c in items if c.workspace_id == workspace_id]
        items.sort(key=lambda c: c.updated_at, reverse=True)
        return items[:limit]

    def in_creation_order(self, *, workspace_id: str) -> list[DomainCandidate]:
        """Every candidate of the Workspace, oldest first; file order breaks a same-second tie."""
        with self._lock:
            items = [self._current[cid] for cid in self._order if self._current[cid].workspace_id == workspace_id]
        return sorted(items, key=lambda c: c.created_at)

    def list_all(self, *, workspace_id: Optional[str] = None, limit: int = 500) -> list[DomainCandidate]:
        with self._lock:
            items = list(self._current.values())
        if workspace_id:
            items = [c for c in items if c.workspace_id == workspace_id]
        items.sort(key=lambda c: c.updated_at, reverse=True)
        return items[:limit]

    def _find_by_normalized_label(
        self, *, workspace_id: str, normalized_label: str, include_rejected: bool = True
    ) -> Optional[DomainCandidate]:
        """WORLD-001E: matches the CURRENT normalized_label OR any normalized
        alias — a domain's own rename history (rename() appends the old
        label to `aliases`). Without this, a later signal arriving under a
        domain's PRE-rename label would find no match and create a
        duplicate candidate under the old name, silently undermining the
        very rename a human just performed. Still exact-match only: no
        embeddings, no fuzzy/semantic merge — only a label this exact
        candidate is explicitly on record as having once been called."""
        with self._lock:
            candidates = [
                c
                for c in self._current.values()
                if c.workspace_id == workspace_id
                and (
                    c.normalized_label == normalized_label
                    or any(normalize_label(a) == normalized_label for a in c.aliases)
                )
            ]
        if not include_rejected:
            candidates = [c for c in candidates if c.lifecycle != REJECTED_STATUS]
        return candidates[0] if candidates else None

    def was_rejected(self, *, workspace_id: str, label: str) -> bool:
        existing = self._find_by_normalized_label(
            workspace_id=workspace_id, normalized_label=normalize_label(label)
        )
        return existing is not None and existing.lifecycle == REJECTED_STATUS

    def form_or_reinforce(
        self, *, workspace_id: str, label: str, observation: DomainObservation
    ) -> Optional[DomainCandidate]:
        """The one write path formation policy calls once it has decided a
        label qualifies. Returns None when a REJECTED candidate already owns
        this exact normalized label — WORLD-001B rule 5: a rejected Domain
        Candidate is never silently recreated from the same evidence. No
        re-propose seam exists in v0.1, so this is a hard, permanent block
        per this normalized label, not a retry policy."""
        norm = normalize_label(label)
        with self._write:
            existing = self._find_by_normalized_label(workspace_id=workspace_id, normalized_label=norm)
            if existing is not None and existing.lifecycle == REJECTED_STATUS:
                return None

            if existing is not None:
                merged = self._merge(existing, observation)
                if all(getattr(merged, f) == getattr(existing, f) for f in _SUPPORT_FIELDS):
                    return existing  # TRACK-A A5: nothing new to support it — no row, no count change
                return self._append_and_index(merged)

            created = self._append_and_index(self._new(workspace_id=workspace_id, label=label, observation=observation))
            if self._persist:
                record_change(
                    DOMAIN_CREATED, subject_kind="domain", subject_id=created.id,
                    summary=f"New domain: {label}", tenant_id=workspace_id,
                )
            return created

    def _new(self, *, workspace_id: str, label: str, observation: DomainObservation) -> DomainCandidate:
        now = _utcnow()
        candidate = DomainCandidate(
            workspace_id=workspace_id,
            label=label,
            normalized_label=normalize_label(label),
            lifecycle=CANDIDATE_STATUS,
            created_at=now,
            updated_at=now,
            last_observed_at=now,
            explicit_user_named=observation.explicit_user_named,
            formation_reason=observation.reason,
        )
        return self._merge(candidate, observation)

    def _merge(self, candidate: DomainCandidate, observation: DomainObservation) -> DomainCandidate:
        signal_ids = list(candidate.supporting_signal_ids)
        self_refs = list(candidate.supporting_self_refs)
        knowledge_refs = list(candidate.supporting_knowledge_refs)
        source_refs = list(candidate.supporting_source_refs)
        independence = list(candidate.independence_groups)
        obs_refs = list(candidate.observation_refs)
        origin_mix = dict(candidate.origin_mix)

        if observation.signal_id and observation.signal_id not in signal_ids:
            signal_ids.append(observation.signal_id)
        if observation.self_ref and observation.self_ref not in self_refs:
            self_refs.append(observation.self_ref)
        if observation.knowledge_ref and observation.knowledge_ref not in knowledge_refs:
            knowledge_refs.append(observation.knowledge_ref)
        if observation.independence_key:
            if observation.independence_key not in source_refs:
                source_refs.append(observation.independence_key)
            if observation.independence_key not in independence:
                independence.append(observation.independence_key)
        if observation.observation_ref not in obs_refs:
            obs_refs.append(observation.observation_ref)

        origin_mix[observation.support_kind.value] = origin_mix.get(observation.support_kind.value, 0) + 1

        return replace(
            candidate,
            updated_at=_utcnow(),
            last_observed_at=_utcnow(),
            explicit_user_named=candidate.explicit_user_named or observation.explicit_user_named,
            supporting_signal_ids=signal_ids,
            supporting_self_refs=self_refs,
            supporting_knowledge_refs=knowledge_refs,
            supporting_source_refs=source_refs,
            independence_groups=independence,
            observation_refs=obs_refs,
            observation_count=len(obs_refs),
            origin_mix=origin_mix,
            formation_reason=observation.reason or candidate.formation_reason,
        )

    def reject(self, candidate_id: str, *, reason: str = "") -> Optional[DomainCandidate]:
        with self._write:  # Track A R7: one write lock with reset/restore
            old = self.get(candidate_id)
            if old is None:
                return None
            meta = dict(old.metadata)
            if reason:
                meta["rejection_reason"] = reason
            saved = self._append_and_index(replace(old, lifecycle=REJECTED_STATUS, updated_at=_utcnow(), metadata=meta))
            if old.lifecycle != REJECTED_STATUS:  # a repeated reject appends a row but decides nothing new
                self._record_decision(DOMAIN_REJECTED, "Rejected", saved)
            return saved

    def _record_decision(self, kind: str, verb: str, saved: DomainCandidate) -> None:
        if self._persist:
            record_change(kind, subject_kind="domain", subject_id=saved.id,
                          summary=f"{verb} domain: {saved.label}", tenant_id=saved.workspace_id)

    def confirm(self, candidate_id: str, *, by: str = "user") -> Optional[DomainCandidate]:
        """WORLD-001D. Lifecycle-only: the SAME DomainCandidate id survives —
        never recreated, never becomes a static knowledge.bundle Galaxy, and
        every existing DomainPlacement pointing at this id keeps working
        unchanged (world_graph.py's REJECTED-only filter never excluded a
        CONFIRMED domain in the first place)."""
        with self._write:  # Track A R7: one write lock with reset/restore
            old = self.get(candidate_id)
            if old is None:
                return None
            if old.lifecycle == CONFIRMED_STATUS:
                return old
            meta = dict(old.metadata)
            meta["confirmed_by"] = by
            meta["confirmed_at"] = _utcnow()
            saved = self._append_and_index(replace(old, lifecycle=CONFIRMED_STATUS, updated_at=_utcnow(), metadata=meta))
            self._record_decision(DOMAIN_ACCEPTED, "Accepted", saved)
            return saved

    def rename(self, candidate_id: str, *, new_label: str, by: str = "user") -> Optional[DomainCandidate]:
        """WORLD-001D. Same id, same normalized-label-identity discipline
        DomainCandidateStore already uses elsewhere: the OLD label becomes an
        alias (never dropped, so a future signal still arriving under the
        old label can still be recognised — WORLD-001B's exact-match
        find_by_normalized_label reads `label`, not `aliases`, today, so this
        is forward-capability only, not yet a live re-linking path).
        Refuses a rename that would collide with a DIFFERENT existing
        candidate's normalized label in this workspace — renaming must never
        silently merge two candidates into one identity."""
        with self._write:  # Track A R7: one write lock with reset/restore
            old = self.get(candidate_id)
            if old is None:
                return None
            new_label = str(new_label or "").strip()
            if not new_label:
                raise ValueError("new_label must be non-empty")
            norm = normalize_label(new_label)
            collision = self._find_by_normalized_label(workspace_id=old.workspace_id, normalized_label=norm)
            if collision is not None and collision.id != old.id:
                raise ValueError(
                    f"rename target label {new_label!r} already belongs to a different domain "
                    f"({collision.id}) — rename refused rather than silently merged"
                )
            aliases = list(old.aliases)
            if old.label and old.label not in aliases and normalize_label(old.label) != norm:
                aliases.append(old.label)
            meta = dict(old.metadata)
            meta["renamed_by"] = by
            meta["renamed_at"] = _utcnow()
            return self._append_and_index(
                replace(old, label=new_label, normalized_label=norm, aliases=aliases, updated_at=_utcnow(), metadata=meta)
            )

    def set_display_name(self, candidate_id: str, *, name: Optional[str], by: str = "user") -> Optional[DomainCandidate]:
        """ADR-074. A person's action only (WORLD-001D: never auto-confirmed). None or "" clears it.
        Same id, same label, so every placement keeps working."""
        with self._write:
            old = self.get(candidate_id)
            if old is None:
                return None
            name = str(name or "").strip() or None
            if name is not None and len(name) > 40:
                raise ValueError("display_name must be 40 characters or fewer")
            meta = dict(old.metadata)
            meta["display_name_by"] = by
            meta["display_name_at"] = _utcnow()
            return self._append_and_index(replace(old, display_name=name, updated_at=_utcnow(), metadata=meta))

    def set_automation(self, candidate_id: str, *, level: str, by: str = "user") -> Optional[DomainCandidate]:
        """A person's setting for this domain. It is read back; nothing acts on it yet."""
        if level not in AUTOMATION_LEVELS:
            raise ValueError(f"automation must be one of {', '.join(AUTOMATION_LEVELS)}")
        with self._write:
            old = self.get(candidate_id)
            if old is None:
                return None
            meta = {**old.metadata, "automation": level, "automation_by": by, "automation_at": _utcnow()}
            return self._append_and_index(replace(old, updated_at=_utcnow(), metadata=meta))

    def stats(self) -> dict[str, Any]:
        with self._lock:
            return {
                "persistent": self._persist,
                "candidates": len(self._current),
                **self._load_stats,
            }


__all__ = [
    "DomainCandidate",
    "DomainCandidateStore",
    "DomainObservation",
    "SupportKind",
    "normalize_label",
    "new_domain_id",
]
