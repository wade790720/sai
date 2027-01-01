"""Persistent Personal Context: facts about the user and the Workspace (MVP-002).

SPEC.yaml kernel_workspace_boundary: personal data never becomes kernel
logic. Each fact is a Workspace item that ContextAssembler reads, never text
hardcoded into a system prompt or a provider adapter.

Kept apart from ConversationSession turns (sai.runtime.session) and Runtime History
(sai.runtime.stream).
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any
from uuid import uuid4

from sai.changes import PERSONAL_CONTEXT_CHANGED, record_change
from sai.errors import PersistenceError
from sai.jsonl_store import append_jsonl_lines, read_jsonl_safe
from sai.models.secrets import scrub_secrets
from sai.paths import get_sai_root
from sai.runtime.context_words import ALLERGY, BODY_LIMIT, LANGUAGE_NAME
from sai.runtime.lexical_bridge import content_tokens, detect_category_hints, expand_tokens, fold_script
from sai.runtime.limit_places import Bearing, added_limits
from sai.runtime.self_admission import ADMITTED_STATUS, SENSITIVE_KEYS, sentence_key, shapes_answers
from sai.vocabulary import (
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
    #: WORLD-001A: a topic the user is interested in that is not a PROJECT
    #: (underway), a GOAL (wanted) or a VALUE (a standing principle), such as
    #: 「我對管理與行銷有興趣」.
    INTEREST = "INTEREST"


class PersonalContextOrigin(str, Enum):
    DECLARED = "DECLARED"
    INFERRED = "INFERRED"


class PersonalContextProvenance(str, Enum):
    MANUAL = "manual"
    EXPLICIT_USER_STATEMENT = "explicit_user_statement"
    IMPORTED = "imported"
    FUTURE_INFERENCE_PROPOSAL = "future_inference_proposal"


def _default_lifecycle(origin: str) -> str:
    """WORLD-001A: a DECLARED item starts CONFIRMED (the user stated it, not
    verified elsewhere). An inference starts CANDIDATE and stays out of
    select_relevant_context until a person confirms it."""
    return CONFIRMED_STATUS if origin == PersonalContextOrigin.DECLARED.value else CANDIDATE_STATUS


#: What a model is told about the mark, for a new entry (world_router) and for an old one (limit_marks).
BODY_LIMIT_RULE = (
    "true, false or null. It is true when the item states a limit on the user's own body that an answer about food, "
    "medicine or physical activity must respect: an allergy or an intolerance, an illness, an injury, a pregnancy, a "
    "disability, a medicine they take, a food they never eat. It is null, never false, when the item states such a "
    "limit of another person: a child, a partner, a parent, a guest. It is false for a taste, a goal, a budget or a "
    "schedule, for a figure of speech, and for an animal. When you are not sure, it is true."
)
#: The metadata key that says a model was asked about this wording of an unmarked entry.
LIMIT_ASKED = "body_limit_asked"
#: The one that says where the part begins that made that wording a limit, in "title\ncontent".
LIMIT_FROM = "body_limit_from"

#: Who set the mark "a limit on the body". The person's settles it. Sai's comes from the model that proposed the entry.
MARKED_BY_SAI, MARKED_BY_PERSON = "sai", "person"


def body_limit_mark(limit: bool, by: str) -> dict[str, Any]:
    return {"v": 1, "limit": limit, "by": by}


def _stored_mark(raw: Any) -> dict[str, Any] | None:
    """A mark of another version or shape is no mark, so the words of the entry decide."""
    known = isinstance(raw, dict) and raw.get("v") == 1 and isinstance(raw.get("limit"), bool)
    return (
        body_limit_mark(raw["limit"], raw["by"])
        if known and raw.get("by") in (MARKED_BY_SAI, MARKED_BY_PERSON)
        else None
    )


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
    status: str = "active"
    provenance: str = PersonalContextProvenance.MANUAL.value
    supersedes: str | None = None
    source_run_ids: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    #: CANDIDATE, ADMITTED, CONFIRMED or REJECTED. ADMITTED is Self-only
    #: (ADR-134 point 9) and is never written as CONFIRMED. Only reject() sets
    #: REJECTED, and it also archives the item, so status == "active" filters
    #: already exclude it.
    lifecycle: str = CANDIDATE_STATUS
    #: Whether this is a limit on the body, as body_limit_mark() writes it. None: never marked.
    body_limit: dict[str, Any] | None = None

    @property
    def persons_mark(self) -> bool | None:
        mark = self.body_limit
        return mark["limit"] if mark and mark["by"] == MARKED_BY_PERSON else None

    @property
    def marked_a_limit(self) -> bool:
        return bool(self.body_limit and self.body_limit["limit"])

    @property
    def legacy_auto_admitted(self) -> bool:
        """Owner decision 2: a model-extracted row that became CONFIRMED with no
        human confirm(), only possible before that policy. Read-time label;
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
        return scrub_secrets(
            {
                **asdict(self),
                "legacy_auto_admitted": self.legacy_auto_admitted,
                "needs_reconfirmation": self.needs_reconfirmation,
                "body_limit_shown": shown_limit(self),
            }
        )


_CONFIRMATION_KEYS = ("confirmed_by", "confirmed_at", "confirmed_claim")


def claim_key(item: PersonalContextItem) -> str:
    """F-B1: what a person confirms is this assertion. Runs of whitespace and
    the category's letter case are not part of it; any other change to
    category, title or content is (no Unicode folding: 10⁶ is not 106)."""
    norm = lambda s: " ".join((s or "").split())
    text = "\x1f".join((norm(item.category).upper(), norm(item.title), norm(item.content)))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _confirmation_holds(item: PersonalContextItem) -> bool:
    meta = item.metadata
    if "confirmed_by" not in meta:
        return False
    if "confirmed_claim" in meta:
        return meta["confirmed_claim"] == claim_key(item)
    # F-B1: older rows carry no claim, and an edit then copied the confirmation onto
    # its new row. Only edits set `supersedes`, and second-resolution times cannot tell
    # a copy from a real confirm(), so an old confirmation holds only on a row no edit made.
    return item.supersedes is None and str(meta.get("confirmed_at") or "") >= item.created_at
_REQUIRED_FIELDS = ("id", "category", "title", "content", "created_at", "updated_at")


def _row_to_item(row: dict[str, Any]) -> PersonalContextItem | None:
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
            supersedes=row.get("supersedes"),
            source_run_ids=list(row.get("source_run_ids") or []),
            metadata=dict(row.get("metadata") or {}),
            # WORLD-001A: a row written before the lifecycle key gets what create()
            # would give it, never CONFIRMED for an INFERRED row.
            lifecycle=str(row.get("lifecycle") or _default_lifecycle(origin)),
            body_limit=_stored_mark(row.get("body_limit")),
        )
    except (TypeError, ValueError):
        return None


class PersonalContextStore:
    """Append-only JSONL store. The current state is the last row per id. Edit
    and delete both append a row; no earlier line is changed.
    """

    def __init__(self, *, persist: bool = True, persist_dir: Path | None = None) -> None:
        self._lock = threading.Lock()
        # TRACK-A A5: find-similar and create/reinforce share one lock, so a repeat
        # observation reinforces the existing row instead of creating a duplicate.
        self._write = threading.RLock()
        self._persist = persist
        self._persist_dir = persist_dir
        self._current: dict[str, PersonalContextItem] = {}
        self._order: list[str] = []
        self._load_stats = {"total_lines": 0, "valid_lines": 0, "skipped_lines": 0}
        self._load_error: Exception | None = None
        if self._persist:
            self._load_existing()

    def _dir(self) -> Path:
        path = self._persist_dir if self._persist_dir is not None else get_sai_root() / "data" / "context"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _file(self) -> Path:
        return self._dir() / "items.jsonl"

    def file_path(self) -> Path:
        """WORLD-001E.1: the file behind this store, for world_reset.py, which
        snapshots and replaces it directly."""
        return self._file()

    @property
    def is_persistent(self) -> bool:
        """WORLD-001E.1: file_path() returns a real path even when
        persist=False. A caller doing raw file I/O must check this first, or
        it reads or overwrites a file this in-memory store never owned."""
        return self._persist

    def raw_rows(self) -> list[dict[str, Any]]:
        """WORLD-001E.1: the JSONL rows as stored. Unlike list_active() and
        get(), they show whether a row has a `lifecycle` key, the only sign
        that the row was written before WORLD-001A."""
        rows, _ = read_jsonl_safe(self._file())
        return rows

    def reload_from_disk(self) -> None:
        """WORLD-001E.1: rebuild the in-memory index after world_reset.py
        replaces the file. Clears the index first, because _load_existing()
        only adds. While it loads, and after a failed load until a later
        reload succeeds, list_active(strict=True) raises instead of returning
        the empty index."""
        with self._write:
            with self._lock:
                self._current.clear()
                self._order.clear()
                self._load_error = RuntimeError("personal context reloading")
            try:
                self._load_existing()
            except Exception as exc:
                self._load_error = exc
                raise
            self._load_error = None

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
                self._current[item.id] = item
            self._load_stats = {
                "total_lines": stats["total_lines"],
                "valid_lines": stats["valid_lines"],
                "skipped_lines": stats["skipped_lines"] + parse_skipped,
            }

    def _append_and_index(self, *items: PersonalContextItem) -> PersonalContextItem:
        """One write for all of `items`. Returns the last one."""
        with self._write:
            # AUDIT-CORR-001-B F04: write to disk before the in-memory index, so a failed
            # write never leaves a record that is readable until restart and then gone.
            if self._persist:
                try:
                    # RC2 review D3: store the row without read-time labels such as legacy_auto_admitted.
                    lines = [json.dumps(scrub_secrets(asdict(i)), ensure_ascii=False, default=str) for i in items]
                    append_jsonl_lines(self._file(), [*lines])
                except Exception as exc:
                    raise PersistenceError(
                        subsystem="personal_context_store",
                        operation="append",
                        path_category="context_items",
                        cause=exc,
                    ) from exc
            with self._lock:
                for item in items:
                    if item.id not in self._current:
                        self._order.append(item.id)
                    self._current[item.id] = item
            return items[-1]

    def create(
        self,
        *,
        category: str,
        title: str,
        content: str,
        origin: str = PersonalContextOrigin.DECLARED.value,
        provenance: str = PersonalContextProvenance.MANUAL.value,
        workspace_id: str = DEFAULT_WORKSPACE_ID,
        supersedes: str | None = None,
        source_run_ids: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
        lifecycle: str | None = None,
        body_limit: dict[str, Any] | None = None,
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
            supersedes=supersedes,
            source_run_ids=list(source_run_ids or []),
            metadata=dict(metadata or {}),
            lifecycle=lifecycle or _default_lifecycle(origin_norm),
            body_limit=body_limit,
        )
        stored = self._append_and_index(item)
        if self._persist:
            record_change(
                PERSONAL_CONTEXT_CHANGED, subject_kind="personal_context", subject_id=stored.id,
                summary=f"{'Updated' if supersedes else 'Added'} {stored.category}: {stored.title}",
                refs=[supersedes] if supersedes else [], tenant_id=workspace_id,
            )
        return stored

    def get(self, item_id: str) -> PersonalContextItem | None:
        with self._lock:
            return self._current.get(item_id)

    def list_active(
        self, *, workspace_id: str, limit: int | None = None, strict: bool = False
    ) -> list[PersonalContextItem]:
        """Every active item, newest first; a caller that shows part of them says so itself.
        strict=True raises the error of a reload in progress or the last failed
        one instead of returning the empty index; a caller that must not act on
        missing items uses it."""
        with self._lock:
            if strict and self._load_error is not None:
                raise self._load_error.with_traceback(None)
            items = [i for i in self._current.values() if i.workspace_id == workspace_id and i.status == "active"]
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
        workspace_id: str | None = None,
        active_only: bool = True,
        limit: int | None = None,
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

    def update_supersede(
        self,
        item_id: str,
        *,
        title: str | None = None,
        content: str | None = None,
        category: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> PersonalContextItem:
        """Edit: create a new item that supersedes the old one, then archive the
        old one. The new row is written first, so if that write fails the old
        row stays active.
        """
        if metadata is not None and not isinstance(metadata, dict):
            raise ValueError("metadata must be a dict")
        with self._write:
            old = self.get(item_id)
            if old is None or old.status != "active":
                raise KeyError(item_id)  # F-B1: never revive a superseded, deleted or rejected version
            new = replace(old, category=str(category or old.category).upper(),
                          title=title if title is not None else old.title,
                          content=content if content is not None else old.content)
            lifecycle = old.lifecycle
            kept = {k: old.metadata[k] for k in _CONFIRMATION_KEYS if k in old.metadata}
            if old.origin == PersonalContextOrigin.INFERRED.value and claim_key(new) != claim_key(old):
                # F-B1 (ADR-063): the person confirmed the old claim, not this one.
                lifecycle, kept = (CANDIDATE_STATUS if old.lifecycle == CONFIRMED_STATUS else old.lifecycle), {}
            elif old.lifecycle == ADMITTED_STATUS and claim_key(new) != claim_key(old):
                lifecycle = CANDIDATE_STATUS
            archived = replace(old, status="archived", updated_at=_utcnow())
            created = self.create(
                category=new.category,
                title=new.title,
                content=new.content,
                origin=old.origin,
                provenance=old.provenance,
                workspace_id=old.workspace_id,
                supersedes=item_id,
                source_run_ids=old.source_run_ids,
                # decision 2: an edit is not a confirmation; only confirm() writes the confirmation keys
                metadata={
                    **{
                        k: v
                        for k, v in (metadata if metadata is not None else old.metadata).items()
                        if k not in _CONFIRMATION_KEYS
                    },
                    **kept,
                },
                lifecycle=lifecycle,
                body_limit=old.body_limit if claim_key(new) == claim_key(old) else _mark_after_edit(old),
            )
            self._append_and_index(archived)
            return created

    def correct(self, item_id: str, *, content: str, title: str | None = None) -> PersonalContextItem:
        """SELF-DOCUMENT-001 §5: the person's correction is a declaration. A
        settled old item is archived and a guess is rejected, both with reason
        owner_corrected. A new DECLARED, manual, CONFIRMED item supersedes it."""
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
                # ADMITTED is not the person's confirmation, so a correction rejects it.
                meta.update(reason="owner_corrected", rejection_reason="owner_corrected")
                retired = replace(old, status="archived", lifecycle=REJECTED_STATUS, updated_at=_utcnow(), metadata=meta)
            else:
                meta["archived_reason"] = "owner_corrected"
                retired = replace(old, status="archived", updated_at=_utcnow(), metadata=meta)
            new = self.create(
                category=old.category,
                title=title if title is not None else old.title,
                content=content,
                origin=PersonalContextOrigin.DECLARED.value,
                provenance=PersonalContextProvenance.MANUAL.value,
                workspace_id=old.workspace_id,
                supersedes=old.id,
                lifecycle=CONFIRMED_STATUS,
                body_limit=_mark_after_edit(old),
            )
            if retired is not None:
                self._append_and_index(retired)
            return new

    def deactivate(self, item_id: str) -> PersonalContextItem | None:
        """Delete: append an archived row for the same id. Earlier rows stay
        on disk."""
        with self._write:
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

    def confirm(self, item_id: str, *, by: str = "user", limit_shown: bool | None = None) -> PersonalContextItem | None:
        """WORLD-001D: a person said 「對，這是我」 to a CANDIDATE Self item.
        Apart from the DECLARED default in create(), this is the only way an
        item becomes CONFIRMED. Appends a new row for the same id. Confirming
        a CONFIRMED item with a valid confirmation returns it unchanged.

        KNOWLEDGE-TRUST-001: CONFIRMED means the user accepted the item, not
        that anyone verified it."""
        with self._write:
            old = self.get(item_id)
            if old is None:
                return None
            if old.lifecycle == REJECTED_STATUS:
                return old
            # ADMITTED is never written as CONFIRMED.
            if old.lifecycle == ADMITTED_STATUS:
                return old
            if old.lifecycle == CONFIRMED_STATUS and not old.legacy_auto_admitted and not (
                    old.origin == PersonalContextOrigin.INFERRED.value and not _confirmation_holds(old)):
                return old
            meta = dict(old.metadata)
            meta["confirmed_by"] = by
            meta["confirmed_at"] = _utcnow()
            meta["confirmed_claim"] = claim_key(old)  # F-B1: the confirmation is of this claim
            # The confirmation covers the mark that was on the person's screen. Another turn can have changed it since.
            mark = old.body_limit
            if mark and limit_shown is not None and limit_shown == shown_limit(old):
                mark = body_limit_mark(limit_shown, MARKED_BY_PERSON)
            return self._append_and_index(
                replace(old, lifecycle=CONFIRMED_STATUS, updated_at=_utcnow(), metadata=meta, body_limit=mark)
            )

    def mark_body_limit(self, item_id: str, limit: bool | None, *, by: str) -> PersonalContextItem | None:
        """Mark an active item as a limit on the body or not. Sai changes no mark of the person's and takes back no
        "yes" of its own. None: the person did not agree with a "yes" of Sai. It goes, the text decides again, and no
        "no" is stored."""
        with self._write:
            old = self.get(item_id)
            if old is None or old.status != "active":
                return None
            mark = old.body_limit
            if limit is None:
                asked = {**old.metadata, LIMIT_ASKED: claim_key(old)}
                sais_yes = mark == body_limit_mark(True, MARKED_BY_SAI)
                return self._append_and_index(replace(old, body_limit=None, metadata=asked)) if sais_yes else old
            settled = by == MARKED_BY_SAI and mark and (mark["limit"] or mark["by"] == MARKED_BY_PERSON)
            if settled or mark == body_limit_mark(limit, by):
                return old
            return self._append_and_index(replace(old, body_limit=body_limit_mark(limit, by)))

    def take_limit_answers(self, answers: dict[str, tuple[str, bool | None, int]]) -> list[PersonalContextItem]:
        """Write Sai's answers about unmarked entries, by id with the claim_key asked about and where the part with
        the limit begins, in one write. An entry changed, marked or removed since is left out. None, a limit of another
        person, is no mark."""
        with self._write:
            rows = []
            for item_id, (key, limit, start) in answers.items():
                old = self.get(item_id)
                if old and old.status == "active" and old.body_limit is None and claim_key(old) == key:
                    mark = None if limit is None else body_limit_mark(limit, MARKED_BY_SAI)
                    meta = {**old.metadata, LIMIT_ASKED: key, LIMIT_FROM: start}
                    rows.append(replace(old, body_limit=mark, metadata=meta))
            if rows:
                self._append_and_index(*rows)
            return rows

    def reject(self, item_id: str, *, reason: str = "") -> PersonalContextItem | None:
        """WORLD-001A: a person said this Self item is wrong, which differs
        from deactivate() and update_supersede() (no longer current). Appends
        a REJECTED, archived row for the same id. REJECTED is final: nothing
        here makes a rejected item active again."""
        with self._write:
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

    def reinforce(self, item_id: str, *, source_run_ids: list[str] | None = None) -> PersonalContextItem | None:
        """WORLD-001A: the same Self item was observed again. Raises its
        observation count instead of adding a second item for the same idea;
        only metadata and updated_at change. TRACK-A A5: the new run ids are
        merged without duplicates."""
        with self._write:
            old = self.get(item_id)
            if old is None:
                return None
            if old.status != "active":
                return old
            meta = dict(old.metadata)
            meta["observation_count"] = int(meta.get("observation_count") or 1) + 1
            meta["last_observed_at"] = _utcnow()
            runs = list(old.source_run_ids)
            runs.extend(r for r in (source_run_ids or []) if r not in runs)
            return self._append_and_index(replace(old, updated_at=_utcnow(), metadata=meta, source_run_ids=runs))

    def note_sensitive(self, item_id: str, sentence: str) -> None:
        """Keep a model's answer that this sentence is sensitive. The item may hold other words: a repeat
        can join an older item with the same title."""
        with self._write:
            old = self.get(item_id)
            keys = list(old.metadata.get(SENSITIVE_KEYS) or []) if old is not None else []
            if old is None or (key := sentence_key(sentence)) in keys:
                return
            self._append_and_index(replace(old, metadata={**old.metadata, SENSITIVE_KEYS: [*keys, key]}))

    def admit(self, item_id: str) -> PersonalContextItem | None:
        """Move a CANDIDATE Self item to ADMITTED. Never writes CONFIRMED.
        The person's restatement is a declaration, so origin becomes DECLARED."""
        with self._write:
            old = self.get(item_id)
            if old is None or old.status != "active" or old.lifecycle != CANDIDATE_STATUS:
                return old
            return self._append_and_index(
                replace(
                    old,
                    lifecycle=ADMITTED_STATUS,
                    origin=PersonalContextOrigin.DECLARED.value,
                    provenance=PersonalContextProvenance.EXPLICIT_USER_STATEMENT.value,
                    updated_at=_utcnow(),
                )
            )

    @staticmethod
    def _normalize(text: str) -> str:
        return " ".join(str(text or "").strip().lower().split())

    def find_similar_active(
        self, *, workspace_id: str, category: str, content: str, title: str = ""
    ) -> PersonalContextItem | None:
        """Exact match after lowercasing and collapsing whitespace. WORLD-001A
        forbids embeddings or semantic similarity here."""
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
        source_run_ids: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
        lifecycle: str | None = None,
    ) -> PersonalContextItem:
        """WORLD-001A: an idea seen again reinforces the existing item instead
        of adding a near-identical one."""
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


# FOUNDATION-CORR-001 §4: the weight multiplies token overlap only, so an
# unrelated CONSTRAINT still scores 0 and is left out.
_CATEGORY_PRIORITY_WEIGHT = {
    PersonalContextCategory.CONSTRAINT.value: 1.6,
    PersonalContextCategory.PROJECT.value: 1.4,
    PersonalContextCategory.GOAL.value: 1.2,
    PersonalContextCategory.PREFERENCE.value: 1.0,
    PersonalContextCategory.VALUE.value: 0.9,
    PersonalContextCategory.PROFILE.value: 0.8,
}
_CATEGORY_HINT_BONUS = 4.0
_GLOBAL_PRIORITY_FLAG = "global_priority"

#: HybridRetriever.bearing adds it to the cosine of a limit on the body, and the second one where only a "yes" of Sai
#: makes the item a limit or brings it.
BODY_LIMIT_SCORE = 100.0
SAI_LIMIT_SCORE = 50.0

DEFAULT_SELECTION_LIMIT = 8
DEFAULT_CHAR_BUDGET = 1200
_TRUNCATION_MARKER = "[truncated]"
#: A long limit has half of the budget for sure. A word in this much of its start is seen without leaving the start out,
#: and one after it comes with this much of the text before it.
KEPT_FROM_START, LEAD = 500, 200


def _truncate_to_budget(title: str, content: str, remaining_budget: int) -> tuple[str, bool]:
    """Fit title and content into remaining_budget characters.
    FOUNDATION-CORR-001 §3: the `[CATEGORY] ` prefix and separators that
    _format_personal_context() adds are not counted.

    len(title) + len(result) <= remaining_budget always holds, also when
    remaining_budget is shorter than the marker.
    """
    available = max(0, remaining_budget - len(title))
    if available <= 0:
        return "", True
    if len(content) <= available:
        return content, False
    if available <= len(_TRUNCATION_MARKER):
        return _TRUNCATION_MARKER[:available], True
    cut = available - len(_TRUNCATION_MARKER)
    head = re.sub(r" \S{0,30}$", "", content[:cut])  # a half word goes, a Chinese text after its only space stays
    return head + _TRUNCATION_MARKER, True


def overlap_scorer(request_text: str) -> Callable[[str], int]:
    """Counts the request's tokens, with their bridged forms, that a text shares."""
    tokens = expand_tokens(content_tokens(request_text or ""), request_text or "")
    return lambda text: len(tokens & content_tokens(text))


def _always_included(item: PersonalContextItem) -> bool:
    return item.category == PersonalContextCategory.CONSTRAINT.value and bool(item.metadata.get(_GLOBAL_PRIORITY_FLAG))


def _words_name_a_limit(item: PersonalContextItem) -> bool:
    return bool(BODY_LIMIT.search(fold_script(f"{item.title} {item.content}")))


def known_limit(item: PersonalContextItem) -> bool:
    """A limit on the body without asking Sai: the person's mark says so, and the words where there is none."""
    marked = item.persons_mark
    return _words_name_a_limit(item) if marked is None else marked


def limits_the_body(item: PersonalContextItem) -> bool:
    """An allergy, an injury, an illness: a limit whose neglect can hurt. A "yes" of Sai counts too, and a "no" of Sai
    settles nothing. A model picks the category, so any one counts."""
    return known_limit(item) or item.marked_a_limit


def limit_text(item: PersonalContextItem) -> str:
    """The content, and for a limit too long to be whole, its content from the part that states it: the part a model
    marked, or a little before the word that names it.
    shortcut: the first such part only; read the entry in parts when one entry often holds several limits."""
    head = len(item.title) + 1
    if head + len(item.content) <= DEFAULT_CHAR_BUDGET or not limits_the_body(item):
        return item.content
    start = item.metadata.get(LIMIT_FROM, 0) if item.metadata.get(LIMIT_ASKED) == claim_key(item) else 0
    named = BODY_LIMIT.search(fold_script(f"{item.title} {item.content}"))
    if not start and named and named.end() > KEPT_FROM_START:
        start = named.start() - LEAD
    return _TRUNCATION_MARKER + item.content[start - head :] if start > head else item.content


def shown_limit(item: PersonalContextItem) -> bool | None:
    """What 關於你 shows: a limit, not a limit though its words sound like one, or None for nothing to show. An entry in
    use shows what counts now, and one that waits for the person shows the mark they would confirm."""
    mark = None if shapes_answers(item) else item.body_limit
    limit = mark["limit"] if mark else limits_the_body(item)
    return limit if limit or _words_name_a_limit(item) else None


def _mark_after_edit(old: PersonalContextItem) -> dict[str, Any] | None:
    """A changed text keeps a "yes", because losing one can hurt. A "no" was about the old text."""
    return old.body_limit if old.marked_a_limit else None


def _without_language_names(text: str) -> str:
    return LANGUAGE_NAME.sub(" ", fold_script(text))


def items_to_rank(items: list[PersonalContextItem]) -> list[PersonalContextItem]:
    """The items whose bearing on a question is worth asking. Guesses are not among them, and neither are the items
    that come with every question."""
    return [i for i in items if shapes_answers(i) and not _always_included(i)]


def select_relevant_context(
    items: list[PersonalContextItem],
    *,
    request_text: str,
    limit: int = DEFAULT_SELECTION_LIMIT,
    char_budget: int = DEFAULT_CHAR_BUDGET,
    include_inferred: bool = False,
    bearing: dict[str, float] | None = None,
) -> list[PersonalContextItem]:
    """Chooses by meaning the items that `bearing` holds (HybridRetriever.bearing:
    their scores for the question), and the others by shared words. This
    function calls no model.

    Invariants (FOUNDATION-CORR-001):
      - origin: by default CONFIRMED items that still hold, and ADMITTED
        items, are eligible. Other INFERRED items need include_inferred=True.
        ADMITTED is never CONFIRMED.
      - LANGUAGE: the eligible LANGUAGE item that shares the most words with
        the question, the name of a language aside, takes the first slot, and
        else the newest. CONSTRAINT items cannot push it out.
      - CONSTRAINT: always included when metadata["global_priority"] is True.
        Any other constraint that has nothing to do with the question is
        dropped.
      - limits on the body (an allergy, an injury), of any category, rank
        before the rest. One that `bearing` does not hold comes with every
        question, after the one item that fits the question best by words:
        those that share a word with it, then allergies, then the others,
        newest first. Once `bearing` brings a limit, all limits go before that
        item. First come those that the words or the person's mark name: the
        ones that `bearing` brings, nearest to the question first, then the
        ones that it does not hold. After them come those that only their
        closeness to a part of life makes limits (a food habit). One that
        `bearing` holds and does not bring stays out. More limits than places:
        the last of that order are left out. added_limits then puts up to two
        behind all others, with room of their own.
      - a limit that only a "yes" of Sai makes one comes after those that are
        known without it (known_limit, or the closeness of HybridRetriever),
        so Sai's mark never pushes one of them out. A known limit longer than
        char_budget then goes before it, and keeps a place and half the room.
      - category hints: when the request names a category in Chinese or
        English (目標/goal, 限制/constraint, 專案/project, see
        sai.runtime.lexical_bridge), items of that category get a bonus even
        with no token overlap. The bonus does not count in the order of the
        limits on the body.
      - hard budget: the selected title and content characters never exceed
        char_budget, and nothing is cut or left out for room while the chosen
        items fit. A limit on the body is whole or left out, and then a later,
        shorter one can still go in. Items ahead of the limits give way down to
        half of the budget. Other items are cut to the room that is left, with
        a "[truncated]" marker, on the returned copy only.
        A limit longer than char_budget (an imported file) is an ordinary
        item, cut to the part that states it (limit_text).
    """
    # DECLARED CANDIDATE stays out until confirm() or ADMITTED. INFERRED counts
    # only after confirm(). ADMITTED shapes answers and is never CONFIRMED.
    eligible = [i for i in items if i.status == "active" and (include_inferred or shapes_answers(i))]

    overlap = overlap_scorer(request_text)
    category_hints = detect_category_hints(request_text)

    fits = overlap_scorer(_without_language_names(request_text))
    language_reserved = max(
        (i for i in eligible if i.category == PersonalContextCategory.LANGUAGE.value),
        key=lambda i: (fits(_without_language_names(f"{i.title} {i.content}")), i.updated_at),
        default=None,
    )

    def _score(item: PersonalContextItem) -> float:
        s = (bearing or {}).get(item.id, 0.0)
        # A known limit that comes without Sai's mark too keeps the place it has without the mark.
        comes_anyway = item is language_reserved or item.category in category_hints
        only_by_mark = SAI_LIMIT_SCORE <= s < BODY_LIMIT_SCORE
        return 0.0 if only_by_mark and comes_anyway and known_limit(item) else s

    score = {i.id: _score(i) for i in eligible}
    by_words = {i.id for i in eligible if bearing is None or (i.id not in bearing and not _always_included(i))}

    def _fit(item: PersonalContextItem) -> float:
        s = _CATEGORY_HINT_BONUS if item.category in category_hints else 0.0
        if item.id not in by_words:
            return s + score[item.id]
        return s + overlap(f"{item.title} {item.content}") * _CATEGORY_PRIORITY_WEIGHT.get(item.category, 1.0)

    fit = {item.id: _fit(item) for item in eligible}
    size = {i.id: len(i.title) + len(i.content) for i in eligible}
    known = {
        i.id for i in eligible if score[i.id] >= BODY_LIMIT_SCORE or (known_limit(i) and score[i.id] < SAI_LIMIT_SCORE)
    }
    limits = {item_id for item_id in known if size[item_id] <= char_budget}
    sais = {
        i.id
        for i in eligible
        if i.id not in known
        and size[i.id] <= char_budget
        and (i.marked_a_limit if i.id in by_words else score[i.id] >= SAI_LIMIT_SCORE)
    }
    marked = {i.id for i in eligible if i.marked_a_limit}
    scored = [i for i in eligible if fit[i.id] > 0 or _always_included(i) or i.id in by_words & (known | marked)]
    too_long = {i.id for i in scored if i.id in known - limits}
    # A limit is ordered by what it says. A model picks its category, so an injury can be filed as PROFILE.
    order = {
        i.id: fit[i.id] - (_CATEGORY_HINT_BONUS if i.id in limits and i.category in category_hints else 0.0)
        for i in eligible
    }
    best = max(
        (
            i
            for i in eligible
            if i.id in by_words
            and order[i.id]
            and i.category != PersonalContextCategory.LANGUAGE.value
            and not _always_included(i)
        ),
        key=lambda i: (order[i.id], i.updated_at),
        default=None,
    )

    some_judged = any(score[item_id] >= BODY_LIMIT_SCORE for item_id in limits)

    def _rank(item: PersonalContextItem) -> tuple[bool, bool, bool, bool, int, float, bool, str]:
        judged = item.id in limits and score[item.id] >= BODY_LIMIT_SCORE
        group = 3 if item.id in limits else 2 if sais and item.id in too_long else 1 if item.id in sais else 0
        allergy = group in (1, 3) and bool(ALLERGY.search(fold_script(f"{item.title} {item.content}")))
        named = some_judged and item.id in limits and (judged or item.id in by_words) and known_limit(item)
        return (_always_included(item), named, judged, item is best, group, order[item.id], allergy, item.updated_at)

    scored.sort(key=_rank, reverse=True)

    ordered = ([language_reserved] if language_reserved else []) + [
        item for item in scored if item is not language_reserved
    ]

    whole: set[str] = set()
    left, half = char_budget, char_budget // 2
    for group, placed in ((limits, limits), (sais, limits | sais)):
        ahead, others = 0, 0
        gives_way = char_budget if group is sais and too_long else half
        for item in ordered:
            if item.id not in placed:
                ahead += min(size[item.id], half)
                others += 1
            elif item.id in group and len(whole) + others < limit and size[item.id] <= left - min(ahead, gives_way):
                whole.add(item.id)
                left -= size[item.id]

    selected: list[PersonalContextItem] = []
    places = limit - len(whole)
    for item in ordered:
        if item.id in whole:
            selected.append(replace(item))
        elif item.id not in limits and places > 0 and left > 0:
            title = item.title[:left]
            content, _truncated = _truncate_to_budget(title, limit_text(item), left)
            selected.append(replace(item, title=title, content=content))
            left -= len(title) + len(content)
            places -= 1
    if isinstance(bearing, Bearing):
        selected += added_limits(bearing, selected, {i.id: i for i in eligible})
    return selected
