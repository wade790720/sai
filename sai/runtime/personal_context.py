"""Minimal persistent Personal Context — declared user/Workspace facts (MVP-002).

Hard rule (SPEC.yaml kernel_workspace_boundary): PERSONAL DATA MUST NEVER
BECOME KERNEL LOGIC. Everything here is Workspace data — an item, not a
code path — read by ContextAssembler, never hardcoded into a system prompt
or provider adapter.

Separate from:
  - sai.runtime.session.ConversationSession — bounded in-memory turns
  - sai.runtime.memory.MemoryStore          — reusable CASE/PATTERN/PROCEDURE
  - Runtime History (sai.runtime.stream)     — what happened, not what's true

MVP-002 only supports origin=DECLARED being created. INFERRED is an
accepted schema value (so future proposals have somewhere to land) but
nothing in this module ever creates one automatically.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Optional
from uuid import uuid4

from sai.changes import PERSONAL_CONTEXT_CHANGED, record_change
from sai.errors import PersistenceError
from sai.models.secrets import scrub_secrets
from sai.paths import get_sai_root
from sai.jsonl_store import append_jsonl_line, read_jsonl_safe
from sai.runtime.lexical_bridge import detect_category_hints, expand_tokens, tokenize as _tokenize

# Canonical name, defined in sai/vocabulary.py so the cognitive plane can
# share it without importing the runtime. Re-exported here because this is
# where every existing caller looks for it.
from sai.vocabulary import (  # noqa: E402,F401
    CANDIDATE_STATUS,
    CONFIRMED_STATUS,
    DEFAULT_WORKSPACE_ID,
    REJECTED_STATUS,
)


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_context_id() -> str:
    return f"ctx_{uuid4().hex[:12]}"


class PersonalContextCategory(str, Enum):
    PROFILE = "PROFILE"
    PREFERENCE = "PREFERENCE"
    VALUE = "VALUE"
    GOAL = "GOAL"
    PROJECT = "PROJECT"
    CONSTRAINT = "CONSTRAINT"
    LANGUAGE = "LANGUAGE"
    #: WORLD-001A. A topic the user has signaled interest in without it being
    #: a PROJECT (something underway), a GOAL (something wanted) or a VALUE
    #: (a standing principle) — none of the existing categories fit "我對管理
    #: 與行銷有興趣" without stretching. Every other suggested WORLD-001A
    #: category (PREFERENCE, GOAL, PROJECT, CONSTRAINT, VALUE) already existed
    #: here; IDENTITY_OR_SELF_DESCRIPTION is PROFILE and WORKING_CONTEXT is
    #: PROJECT under a different name, so neither was duplicated.
    INTEREST = "INTEREST"


class PersonalContextOrigin(str, Enum):
    DECLARED = "DECLARED"
    INFERRED = "INFERRED"  # schema/proposal seam only — never auto-created in MVP-002


class PersonalContextProvenance(str, Enum):
    MANUAL = "manual"
    EXPLICIT_USER_STATEMENT = "explicit_user_statement"
    IMPORTED = "imported"
    FUTURE_INFERENCE_PROPOSAL = "future_inference_proposal"


def _default_lifecycle(origin: str) -> str:
    """WORLD-001A governance default: an explicit user statement is usable
    immediately (CONFIRMED — 'user stated', never 'externally verified'); a
    Sai inference about the user starts CANDIDATE and stays out of context
    selection by default (select_relevant_context excludes non-DECLARED
    items unless a caller explicitly opts in) until a human reviews it."""
    return CONFIRMED_STATUS if origin == PersonalContextOrigin.DECLARED.value else CANDIDATE_STATUS


@dataclass
class PersonalContextItem:
    id: str = field(default_factory=new_context_id)
    workspace_id: str = DEFAULT_WORKSPACE_ID
    category: str = PersonalContextCategory.PREFERENCE.value
    title: str = ""
    content: str = ""
    origin: str = PersonalContextOrigin.DECLARED.value
    created_at: str = field(default_factory=_utcnow)
    updated_at: str = field(default_factory=_utcnow)
    status: str = "active"  # active | archived
    provenance: str = PersonalContextProvenance.MANUAL.value
    confidence: Optional[float] = None
    supersedes: Optional[str] = None
    source_run_ids: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    #: WORLD-001A. CANDIDATE / OBSERVED / CONFIRMED / REJECTED — the same
    #: vocabulary sai.vocabulary already shares with Knowledge Candidates and
    #: Learned Experience, not a second competing lifecycle. REJECTED is
    #: reached only via PersonalContextStore.reject(), which also archives
    #: the item, so existing status=="active" filtering (list_active,
    #: select_relevant_context) already excludes it — no separate lifecycle
    #: filter was added to those paths.
    lifecycle: str = CANDIDATE_STATUS

    @property
    def legacy_auto_admitted(self) -> bool:
        """Owner decision 2: a model-extracted row that became CONFIRMED with no
        human confirm() — only possible before that policy. Read-time label;
        the stored row is never rewritten."""
        return (
            self.provenance == PersonalContextProvenance.EXPLICIT_USER_STATEMENT.value
            and self.lifecycle == CONFIRMED_STATUS
            and "confirmed_by" not in self.metadata
        )

    @property
    def needs_reconfirmation(self) -> bool:
        """A CONFIRMED inference whose recorded confirmation is not about its
        current claim (ADR-063): kept out of context until confirm() again."""
        return (self.origin == PersonalContextOrigin.INFERRED.value and self.lifecycle == CONFIRMED_STATUS
                and not _confirmation_holds(self))

    def to_safe_dict(self) -> dict[str, Any]:
        return scrub_secrets({**asdict(self), "legacy_auto_admitted": self.legacy_auto_admitted,
                              "needs_reconfirmation": self.needs_reconfirmation})


_CONFIRMATION_KEYS = ("confirmed_by", "confirmed_at", "confirmed_claim")


def _claim_key(item: "PersonalContextItem") -> str:
    """F-B1: what a person confirms is this assertion. Runs of whitespace and
    the category's letter case are not part of it; any other change to
    category, title or content is (no Unicode folding: 10⁶ is not 106)."""
    norm = lambda s: " ".join((s or "").split())  # noqa: E731
    text = "\x1f".join((norm(item.category).upper(), norm(item.title), norm(item.content)))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _confirmation_holds(item: "PersonalContextItem") -> bool:
    """A recorded human confirm() that is about this item's current claim."""
    meta = item.metadata
    if "confirmed_by" not in meta:
        return False
    if "confirmed_claim" in meta:
        return meta["confirmed_claim"] == _claim_key(item)
    # Rows confirmed before F-B1 carry no claim. An edit then copied the confirmation
    # onto the row it created, and only edits set `supersedes`; seconds cannot tell a
    # same-second copy from a real confirm(). So an old confirmation holds only on a
    # row no edit created; any other fails closed until confirmed again. Never rewritten.
    return item.supersedes is None and str(meta.get("confirmed_at") or "") >= item.created_at
_REQUIRED_FIELDS = ("id", "category", "title", "content", "created_at", "updated_at")


def _row_to_item(row: dict[str, Any]) -> Optional[PersonalContextItem]:
    if not all(k in row for k in _REQUIRED_FIELDS):
        return None
    try:
        origin = str(row.get("origin") or PersonalContextOrigin.DECLARED.value)
        return PersonalContextItem(
            id=str(row["id"]),
            workspace_id=str(row.get("workspace_id") or DEFAULT_WORKSPACE_ID),
            category=str(row["category"]),
            title=str(row["title"]),
            content=str(row["content"]),
            origin=origin,
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
            status=str(row.get("status") or "active"),
            provenance=str(row.get("provenance") or PersonalContextProvenance.MANUAL.value),
            confidence=row.get("confidence"),
            supersedes=row.get("supersedes"),
            source_run_ids=list(row.get("source_run_ids") or []),
            metadata=dict(row.get("metadata") or {}),
            # A row persisted before WORLD-001A has no lifecycle key — default
            # it exactly as a fresh create() would, never invented as CONFIRMED
            # for a pre-existing INFERRED row.
            lifecycle=str(row.get("lifecycle") or _default_lifecycle(origin)),
        )
    except Exception:  # noqa: BLE001 — a structurally-odd row is skipped, not fatal
        return None


class PersonalContextStore:
    """Append-oriented JSONL store. Current state = latest row per id (event-sourced
    "last write wins" replay); every historical row stays on disk — "edit" and
    "delete" both append, never rewrite a previous line.
    """

    def __init__(self, *, persist: bool = True, persist_dir: Optional[Path] = None) -> None:
        self._lock = threading.Lock()
        # TRACK-A A5: one lock across find-similar + create/reinforce.
        self._write = threading.RLock()
        self._persist = persist
        self._persist_dir = persist_dir
        self._current: dict[str, PersonalContextItem] = {}
        self._order: list[str] = []  # first-seen order
        self._load_stats = {"total_lines": 0, "valid_lines": 0, "skipped_lines": 0}
        if self._persist:
            self._load_existing()

    def _dir(self) -> Path:
        path = self._persist_dir if self._persist_dir is not None else get_sai_root() / "data" / "context"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _file(self) -> Path:
        return self._dir() / "items.jsonl"

    def file_path(self) -> Path:
        """WORLD-001E.1: the one on-disk file backing this store, for a
        caller (world_reset.py) that needs to snapshot/replace it directly
        rather than mutate through this store's own API."""
        return self._file()

    @property
    def is_persistent(self) -> bool:
        """WORLD-001E.1: file_path() always resolves to a real path even
        when persist=False (the store just never writes there) — a caller
        doing raw file I/O (world_reset.py) must check this first, or it
        risks reading/corrupting a real file that this in-memory-only
        store instance has nothing to do with."""
        return self._persist

    def raw_rows(self) -> list[dict[str, Any]]:
        """WORLD-001E.1: unparsed JSONL rows exactly as persisted. Unlike
        list_active()/get(), this preserves whether a row's `lifecycle` key
        was literally present or absent on disk — the one durable signal
        that distinguishes a row written before WORLD-001A's schema change
        from one written by it or after (see _row_to_item's own comment)."""
        rows, _ = read_jsonl_safe(self._file())
        return rows

    def reload_from_disk(self) -> None:
        """WORLD-001E.1: re-sync in-memory state after an external rewrite
        of this store's file (world_reset.py's staged replace). Clears the
        index first — _load_existing() only ever adds, it was written
        assuming it runs once at construction against an empty index."""
        with self._write:  # no confirm/reinforce may interleave with the re-sync
            with self._lock:
                self._current.clear()
                self._order.clear()
            self._load_existing()

    def _load_existing(self) -> None:
        rows, stats = read_jsonl_safe(self._file())
        parse_skipped = 0
        with self._lock:
            for row in rows:
                item = _row_to_item(row)
                if item is None:
                    parse_skipped += 1
                    continue
                if item.id not in self._current:
                    self._order.append(item.id)
                self._current[item.id] = item  # latest row for this id wins
            self._load_stats = {
                "total_lines": stats["total_lines"],
                "valid_lines": stats["valid_lines"],
                "skipped_lines": stats["skipped_lines"] + parse_skipped,
            }

    def _append_and_index(self, item: PersonalContextItem) -> PersonalContextItem:
        # Serialize every append, including direct create(), with reset/restore.
        with self._write:
            # AUDIT-CORR-001-B F04: persist BEFORE publishing to the in-memory
            # index. This previously mutated RAM first and deliberately kept the
            # record visible 'for this session' after a failed durable write --
            # which is the two-truths defect itself: readable now, gone after
            # restart. A write that did not persist is not current state.
            if self._persist:
                try:
                    # the stored row, without read-time labels such as legacy_auto_admitted (RC2 review D3)
                    line = json.dumps(scrub_secrets(asdict(item)), ensure_ascii=False, default=str)
                    append_jsonl_line(self._file(), line)
                except Exception as exc:  # noqa: BLE001
                    raise PersistenceError(
                        subsystem="personal_context_store",
                        operation="append",
                        path_category="context_items",
                        cause=exc,
                    ) from exc
            with self._lock:
                if item.id not in self._current:
                    self._order.append(item.id)
                self._current[item.id] = item
            return item

    def create(
        self,
        *,
        category: str,
        title: str,
        content: str,
        origin: str = PersonalContextOrigin.DECLARED.value,
        provenance: str = PersonalContextProvenance.MANUAL.value,
        workspace_id: str = DEFAULT_WORKSPACE_ID,
        confidence: Optional[float] = None,
        supersedes: Optional[str] = None,
        source_run_ids: Optional[list[str]] = None,
        metadata: Optional[dict[str, Any]] = None,
        lifecycle: Optional[str] = None,
    ) -> PersonalContextItem:
        now = _utcnow()
        origin_norm = str(origin).upper()
        item = PersonalContextItem(
            workspace_id=workspace_id,
            category=str(category).upper(),
            title=title,
            content=content,
            origin=origin_norm,
            created_at=now,
            updated_at=now,
            status="active",
            provenance=str(provenance),
            confidence=confidence,
            supersedes=supersedes,
            source_run_ids=list(source_run_ids or []),
            metadata=dict(metadata or {}),
            lifecycle=lifecycle or _default_lifecycle(origin_norm),
        )
        stored = self._append_and_index(item)
        if self._persist:
            record_change(
                PERSONAL_CONTEXT_CHANGED, subject_kind="personal_context", subject_id=stored.id,
                summary=f"{'Updated' if supersedes else 'Added'} {stored.category}: {stored.title}",
                refs=[supersedes] if supersedes else [], tenant_id=workspace_id,
            )
        return stored

    def get(self, item_id: str) -> Optional[PersonalContextItem]:
        with self._lock:
            return self._current.get(item_id)

    def list_active(self, *, workspace_id: Optional[str] = None, limit: int = 200) -> list[PersonalContextItem]:
        with self._lock:
            items = [i for i in self._current.values() if i.status == "active"]
        if workspace_id:
            items = [i for i in items if i.workspace_id == workspace_id]
        items.sort(key=lambda i: i.updated_at, reverse=True)
        return items[:limit]

    def has_any(self, workspace_id: str) -> bool:
        """True when this Workspace holds an item in any state (candidate, active or removed)."""
        with self._lock:
            return any(i.workspace_id == workspace_id for i in self._current.values())

    def list_all(self, *, workspace_id: str) -> list[PersonalContextItem]:
        """Every item of the Workspace in any state, in first-seen order (the claim reader walks supersedes chains)."""
        with self._lock:
            return [self._current[i] for i in self._order if self._current[i].workspace_id == workspace_id]

    def list_by_category(
        self,
        category: str,
        *,
        workspace_id: Optional[str] = None,
        active_only: bool = True,
        limit: int = 200,
    ) -> list[PersonalContextItem]:
        cat = str(category).upper()
        with self._lock:
            items = list(self._current.values())
        if active_only:
            items = [i for i in items if i.status == "active"]
        if workspace_id:
            items = [i for i in items if i.workspace_id == workspace_id]
        items = [i for i in items if i.category == cat]
        items.sort(key=lambda i: i.updated_at, reverse=True)
        return items[:limit]

    # --- edit / delete semantics ----------------------------------------

    def update_supersede(
        self,
        item_id: str,
        *,
        title: Optional[str] = None,
        content: Optional[str] = None,
        category: Optional[str] = None,
        metadata: Optional[dict[str, Any]] = None,
    ) -> PersonalContextItem:
        """"Edit" = create a new item that supersedes the prior one, then archive
        the prior item. The old line is never rewritten. The new row is written
        first: if that write fails, the old row stays active (same order as
        correct(); never an edit that only removed the old claim).
        """
        if metadata is not None and not isinstance(metadata, dict):
            raise ValueError("metadata must be a dict")  # checked before the old row is archived
        with self._write:  # Track A R4 D1: one lock with reinforce/confirm/reject
            old = self.get(item_id)
            if old is None or old.status != "active":
                raise KeyError(item_id)  # F-B1: a superseded, deleted or rejected version is never revived
            new = replace(old, category=str(category or old.category).upper(),
                          title=title if title is not None else old.title,
                          content=content if content is not None else old.content)
            lifecycle = old.lifecycle
            kept = {k: old.metadata[k] for k in _CONFIRMATION_KEYS if k in old.metadata}
            if old.origin == PersonalContextOrigin.INFERRED.value and _claim_key(new) != _claim_key(old):
                # F-B1 (ADR-063): the person confirmed the old claim, not this one.
                lifecycle, kept = (CANDIDATE_STATUS if old.lifecycle == CONFIRMED_STATUS else old.lifecycle), {}
            archived = replace(old, status="archived", updated_at=_utcnow())
            created = self.create(
                category=new.category,
                title=new.title,
                content=new.content,
                origin=old.origin,
                provenance=old.provenance,
                workspace_id=old.workspace_id,
                confidence=old.confidence,
                supersedes=item_id,
                source_run_ids=old.source_run_ids,
                # an edit is not a confirmation (decision 2): governance keys come only from confirm()
                metadata={**{k: v for k, v in (metadata if metadata is not None else old.metadata).items()
                             if k not in _CONFIRMATION_KEYS}, **kept},
                lifecycle=lifecycle,
            )
            self._append_and_index(archived)
            return created

    def correct(self, item_id: str, *, content: str, title: Optional[str] = None) -> PersonalContextItem:
        """SELF-DOCUMENT-001 §5: the person's correction is a declaration. The old
        item is never rewritten: a settled one is archived (archived_reason
        owner_corrected), a guess is rejected (reason owner_corrected). A new
        DECLARED / manual / CONFIRMED item supersedes it."""
        with self._write:
            old = self.get(item_id)
            # ADR-112: a rejected head may be corrected too; it is already archived, so only the new item is written.
            rejected_head = (old is not None and old.status == "archived" and old.lifecycle == REJECTED_STATUS
                             and not any(i.supersedes == item_id for i in self._current.values()))
            if old is None or (old.status != "active" and not rejected_head):
                raise KeyError(item_id)
            meta = dict(old.metadata)
            if rejected_head:
                retired = None
            elif old.lifecycle != CONFIRMED_STATUS or old.needs_reconfirmation:
                # A guess: not confirmed, or confirmed about an earlier claim (the orbit's isSettled rule).
                meta.update(reason="owner_corrected", rejection_reason="owner_corrected")
                retired = replace(old, status="archived", lifecycle=REJECTED_STATUS, updated_at=_utcnow(), metadata=meta)
            else:
                meta["archived_reason"] = "owner_corrected"
                retired = replace(old, status="archived", updated_at=_utcnow(), metadata=meta)
            # The new item first: if retiring the old one then fails, the old one is still
            # active and unchanged (never a correction that only removed the old claim).
            new = self.create(
                category=old.category,
                title=title if title is not None else old.title,
                content=content,
                origin=PersonalContextOrigin.DECLARED.value,
                provenance=PersonalContextProvenance.MANUAL.value,
                workspace_id=old.workspace_id,
                supersedes=old.id,
                lifecycle=CONFIRMED_STATUS,
            )
            if retired is not None:
                self._append_and_index(retired)
            return new

    def deactivate(self, item_id: str) -> Optional[PersonalContextItem]:
        """"Delete" = tombstone. Same id, new archived row appended — audit
        history stays inspectable, nothing is physically removed."""
        with self._write:  # Track A R4 D1: one lock with reinforce/confirm/reject
            old = self.get(item_id)
            if old is None:
                return None
            stored = self._append_and_index(replace(old, status="archived", updated_at=_utcnow()))
            if self._persist:
                record_change(
                    PERSONAL_CONTEXT_CHANGED, subject_kind="personal_context", subject_id=stored.id,
                    summary=f"Deleted {stored.category}: {stored.title}", tenant_id=stored.workspace_id,
                )
            return stored

    def confirm(self, item_id: str, *, by: str = "user") -> Optional[PersonalContextItem]:
        """WORLD-001D. A human said "對，這是我" to a CANDIDATE-lifecycle
        (almost always INFERRED) Self item — the only way that lifecycle
        ever becomes CONFIRMED besides the DECLARED-origin default set at
        create() time. Same append-only discipline as reject(): a new row,
        same id, prior rows untouched. Confirming an already-CONFIRMED item
        (e.g. a DECLARED one) is a harmless idempotent no-op, not an error —
        there is no "more confirmed" state to move it to.

        CONFIRMED here means "the user accepted this into their working
        model," never "externally verified" (KNOWLEDGE-TRUST-001 discipline,
        carried over from WORLD-001A's own CANDIDATE_STATUS_NOTE)."""
        with self._write:  # Track A R4 D1: one lock with reinforce/confirm/reject
            old = self.get(item_id)
            if old is None:
                return None
            if old.lifecycle == REJECTED_STATUS:
                return old  # REJECTED is terminal
            if old.lifecycle == CONFIRMED_STATUS and not old.legacy_auto_admitted and not (
                    old.origin == PersonalContextOrigin.INFERRED.value and not _confirmation_holds(old)):
                return old  # a legacy auto-admitted row, or an inference with no valid confirmation, gets one recorded
            meta = dict(old.metadata)
            meta["confirmed_by"] = by
            meta["confirmed_at"] = _utcnow()
            meta["confirmed_claim"] = _claim_key(old)  # F-B1: the confirmation is of this claim
            return self._append_and_index(
                replace(old, lifecycle=CONFIRMED_STATUS, updated_at=_utcnow(), metadata=meta)
            )

    def reject(self, item_id: str, *, reason: str = "") -> Optional[PersonalContextItem]:
        """WORLD-001A. A human said this Self item is wrong — distinct from
        deactivate()/update_supersede()'s "no longer current" semantics. Same
        append-only discipline: a new REJECTED+archived row for the same id,
        the prior rows untouched. REJECTED is terminal — nothing in this
        module transitions a rejected item back to active."""
        with self._write:  # Track A R4 D1: one lock with reinforce/confirm/reject
            old = self.get(item_id)
            if old is None:
                return None
            meta = dict(old.metadata)
            if reason:
                meta["rejection_reason"] = reason
            return self._append_and_index(
                replace(
                    old,
                    status="archived",
                    lifecycle=REJECTED_STATUS,
                    updated_at=_utcnow(),
                    metadata=meta,
                )
            )

    def reinforce(
        self, item_id: str, *, source_run_ids: Optional[list[str]] = None
    ) -> Optional[PersonalContextItem]:
        """WORLD-001A. The same Self item was observed again — bump an
        observation count rather than create a duplicate row for the same
        idea. Same id, same content; only metadata/updated_at change, so this
        is never a second, competing "truth" about the user. TRACK-A A5: the
        new observation's run ids are merged (deduplicated), not dropped."""
        with self._write:  # Track A R4 D1: one lock with reinforce/confirm/reject
            old = self.get(item_id)
            if old is None:
                return None
            if old.status != "active":
                return old  # never resurrect an archived/rejected item
            meta = dict(old.metadata)
            meta["observation_count"] = int(meta.get("observation_count") or 1) + 1
            meta["last_observed_at"] = _utcnow()
            runs = list(old.source_run_ids)
            runs.extend(r for r in (source_run_ids or []) if r not in runs)
            return self._append_and_index(replace(old, updated_at=_utcnow(), metadata=meta, source_run_ids=runs))

    def with_inference_key(self, workspace_id: str, key: str) -> list[PersonalContextItem]:
        """ADR-065: every version (any status) of a Daily Sync observation."""
        with self._lock:
            return [i for i in self._current.values()
                    if i.workspace_id == workspace_id and i.metadata.get("inference_key") == key]

    def refresh_candidate(self, item_id: str, *, content: str, metadata: dict[str, Any]) -> Optional[PersonalContextItem]:
        """ADR-065: Sai rewrites its own untouched inference in place (same id).
        An item the person confirmed, edited, rejected or deleted is never
        touched: None is returned instead."""
        with self._write:
            old = self.get(item_id)
            if (old is None or old.status != "active" or old.lifecycle != CANDIDATE_STATUS
                    or old.supersedes is not None or "confirmed_by" in old.metadata):
                return None
            return self._append_and_index(replace(old, content=content, metadata=metadata, updated_at=_utcnow()))

    @staticmethod
    def _normalize(text: str) -> str:
        return " ".join(str(text or "").strip().lower().split())

    def find_similar_active(
        self, *, workspace_id: str, category: str, content: str, title: str = ""
    ) -> Optional[PersonalContextItem]:
        """Conservative duplicate detection — normalized exact match only
        (lowercase, whitespace-collapsed), never embeddings/semantic
        similarity (WORLD-001A explicitly forbids adding either here)."""
        norm_content = self._normalize(content)
        norm_title = self._normalize(title)
        cat = str(category).upper()
        with self._lock:
            candidates = [
                i
                for i in self._current.values()
                if i.status == "active" and i.workspace_id == workspace_id and i.category == cat
            ]
        for item in candidates:
            if self._normalize(item.content) == norm_content and norm_content:
                return item
            if norm_title and self._normalize(item.title) == norm_title:
                return item
        return None

    def create_or_reinforce(
        self,
        *,
        category: str,
        title: str,
        content: str,
        origin: str = PersonalContextOrigin.DECLARED.value,
        provenance: str = PersonalContextProvenance.MANUAL.value,
        workspace_id: str = DEFAULT_WORKSPACE_ID,
        source_run_ids: Optional[list[str]] = None,
        metadata: Optional[dict[str, Any]] = None,
        lifecycle: Optional[str] = None,
    ) -> PersonalContextItem:
        """WORLD-001A. The repeated-preference case from the ticket: the same
        idea seen again strengthens observation history on the existing row
        instead of creating an endless stream of near-identical items."""
        with self._write:
            existing = self.find_similar_active(
                workspace_id=workspace_id, category=category, content=content, title=title
            )
            if existing is not None:
                reinforced = self.reinforce(existing.id, source_run_ids=source_run_ids)
                return reinforced if reinforced is not None else existing
            return self.create(
                category=category,
                title=title,
                content=content,
                origin=origin,
                provenance=provenance,
                workspace_id=workspace_id,
                source_run_ids=source_run_ids,
                metadata=metadata,
                lifecycle=lifecycle,
            )

    def stats(self) -> dict[str, Any]:
        with self._lock:
            active = sum(1 for i in self._current.values() if i.status == "active")
            return {
                "persistent": self._persist,
                "active_items": active,
                **self._load_stats,
            }


# --- bounded, deterministic, explainable selection --------------------------

# Relevance boost by category, applied only when the item already has some
# signal (token overlap or an explicit category hint) — this is a *priority
# tie-breaker*, never a blanket always-include. An unrelated CONSTRAINT still
# scores 0 and is excluded (FOUNDATION-CORR-001 §4).
_CATEGORY_PRIORITY_WEIGHT = {
    PersonalContextCategory.CONSTRAINT.value: 1.6,
    PersonalContextCategory.PROJECT.value: 1.4,
    PersonalContextCategory.GOAL.value: 1.2,
    PersonalContextCategory.PREFERENCE.value: 1.0,
    PersonalContextCategory.VALUE.value: 0.9,
    PersonalContextCategory.PROFILE.value: 0.8,
}
_CATEGORY_HINT_BONUS = 4.0
_GLOBAL_PRIORITY_FLAG = "global_priority"  # item.metadata[_GLOBAL_PRIORITY_FLAG] is True


DEFAULT_SELECTION_LIMIT = 8
DEFAULT_CHAR_BUDGET = 1200
_TRUNCATION_MARKER = "[truncated]"




def _truncate_to_budget(title: str, content: str, remaining_budget: int) -> tuple[str, bool]:
    """Fit (title + content) into remaining_budget chars. Budget measures
    title + content only — the `[CATEGORY] ` wrapper and block separators
    _format_personal_context() adds are small fixed per-item overhead, not
    counted here (documented policy, FOUNDATION-CORR-001 §3).

    Guarantees len(title) + len(result) <= remaining_budget in every case,
    including when remaining_budget is smaller than the marker itself.
    """
    available = max(0, remaining_budget - len(title))
    if available <= 0:
        return "", True
    if len(content) <= available:
        return content, False
    if available <= len(_TRUNCATION_MARKER):
        return _TRUNCATION_MARKER[:available], True
    cut = available - len(_TRUNCATION_MARKER)
    head = content[:cut].rsplit(" ", 1)[0] if cut > 0 else ""
    return head + _TRUNCATION_MARKER, True


def overlap_scorer(request_text: str) -> Callable[[str], int]:
    """Counts the request's tokens, with their bridged forms, that a text shares."""
    tokens = expand_tokens(_tokenize(request_text), request_text or "")
    return lambda text: len(tokens & _tokenize(text))


def select_relevant_context(
    items: list[PersonalContextItem],
    *,
    request_text: str,
    limit: int = DEFAULT_SELECTION_LIMIT,
    char_budget: int = DEFAULT_CHAR_BUDGET,
    include_inferred: bool = False,
) -> list[PersonalContextItem]:
    """No embeddings, no extra model call — deterministic keyword/category scoring.

    Invariants (FOUNDATION-CORR-001):
      - origin: by default only CONFIRMED items are eligible — DECLARED ones,
        and INFERRED ones a human confirmed via confirm() (ADR-063). Any other
        INFERRED item needs the caller's explicit include_inferred=True.
      - LANGUAGE: one reserved slot, guaranteed ahead of everything else if
        any eligible LANGUAGE item exists — cannot be evicted by CONSTRAINTs.
      - CONSTRAINT: no blanket baseline. Gets a category priority weight
        (tie-breaker) like PROJECT/GOAL/etc, PLUS an unconditional include
        only if explicitly marked metadata["global_priority"]=True. An
        unrelated constraint with no signal still scores 0 and is dropped.
      - category hints: if the request names a category in Chinese or
        English (目標/goal, 限制/constraint, 專案/project — see
        sai.runtime.lexical_bridge), items of that category get a relevance
        bonus even with zero literal token overlap against their content.
      - hard budget: total selected (title + content) chars never exceeds
        char_budget, including the first item and including truncation of
        oversized items with a "[truncated]" marker. Truncation is applied
        only to the returned copy — the store's persisted item is untouched.
    """
    # A DECLARED-origin CANDIDATE (model-extracted, awaiting confirm()) is not
    # yet the person's accepted model of themselves (decision 2). An INFERRED
    # item counts only once a human confirm() is on record (MVP-A G1, ADR-063).
    eligible = [
        i for i in items
        if i.status == "active"
        and (include_inferred or (i.lifecycle == CONFIRMED_STATUS and (
            i.origin == "DECLARED" or (i.origin == "INFERRED" and _confirmation_holds(i)))))
    ]

    overlap = overlap_scorer(request_text)
    category_hints = detect_category_hints(request_text)

    def _score(item: PersonalContextItem) -> float:
        s = 0.0
        if item.category in category_hints:
            s += _CATEGORY_HINT_BONUS
        s += overlap(f"{item.title} {item.content}") * _CATEGORY_PRIORITY_WEIGHT.get(item.category, 1.0)
        return s

    scored: list[tuple[float, str, PersonalContextItem]] = []
    for item in eligible:
        is_global = item.category == PersonalContextCategory.CONSTRAINT.value and bool(
            item.metadata.get(_GLOBAL_PRIORITY_FLAG)
        )
        s = _score(item)
        if is_global or s > 0:
            scored.append((s if not is_global else max(s, 999.0), item.updated_at, item))

    scored.sort(key=lambda t: (t[0], t[1]), reverse=True)

    # Reserve one slot for the single best-scoring LANGUAGE item, guaranteed
    # first regardless of how many CONSTRAINT/PROJECT items outscore it —
    # LANGUAGE items aren't in `scored` unless they also have signal, so also
    # separately pull in the most-recently-updated eligible LANGUAGE item if
    # none scored (LANGUAGE is small and cheap enough to always include).
    language_reserved: Optional[PersonalContextItem] = None
    rest: list[tuple[float, str, PersonalContextItem]] = []
    for s, u, item in scored:
        if language_reserved is None and item.category == PersonalContextCategory.LANGUAGE.value:
            language_reserved = item
        else:
            rest.append((s, u, item))
    if language_reserved is None:
        language_candidates = sorted(
            (i for i in eligible if i.category == PersonalContextCategory.LANGUAGE.value),
            key=lambda i: i.updated_at,
            reverse=True,
        )
        if language_candidates:
            language_reserved = language_candidates[0]

    ordered = ([language_reserved] if language_reserved else []) + [item for _, __, item in rest]

    selected: list[PersonalContextItem] = []
    used_chars = 0
    for item in ordered:
        if len(selected) >= limit:
            break
        remaining = char_budget - used_chars
        if remaining <= 0:
            break
        # Clamp the title itself too — a pathological oversized title must
        # not be the one exception to the hard budget invariant.
        title = item.title if len(item.title) <= remaining else item.title[:remaining]
        content, _truncated = _truncate_to_budget(title, item.content, remaining)
        selected.append(replace(item, title=title, content=content))  # never persisted back — render copy only
        used_chars += len(title) + len(content)
    return selected
