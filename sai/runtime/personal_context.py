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
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

from sai.changes import PERSONAL_CONTEXT_CHANGED, record_change
from sai.errors import PersistenceError
from sai.jsonl_store import append_jsonl_line, read_jsonl_safe
from sai.models.secrets import scrub_secrets
from sai.paths import get_sai_root
from sai.runtime.lexical_bridge import content_tokens, detect_category_hints, expand_tokens, fold_script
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
        return scrub_secrets({**asdict(self), "legacy_auto_admitted": self.legacy_auto_admitted,
                              "needs_reconfirmation": self.needs_reconfirmation})


_CONFIRMATION_KEYS = ("confirmed_by", "confirmed_at", "confirmed_claim")


def _claim_key(item: "PersonalContextItem") -> str:
    """F-B1: what a person confirms is this assertion. Runs of whitespace and
    the category's letter case are not part of it; any other change to
    category, title or content is (no Unicode folding: 10⁶ is not 106)."""
    norm = lambda s: " ".join((s or "").split())
    text = "\x1f".join((norm(item.category).upper(), norm(item.title), norm(item.content)))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _confirmation_holds(item: "PersonalContextItem") -> bool:
    meta = item.metadata
    if "confirmed_by" not in meta:
        return False
    if "confirmed_claim" in meta:
        return meta["confirmed_claim"] == _claim_key(item)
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

    def _append_and_index(self, item: PersonalContextItem) -> PersonalContextItem:
        with self._write:
            # AUDIT-CORR-001-B F04: write to disk before the in-memory index, so a failed
            # write never leaves a record that is readable until restart and then gone.
            if self._persist:
                try:
                    # RC2 review D3: store the row without read-time labels such as legacy_auto_admitted.
                    line = json.dumps(scrub_secrets(asdict(item)), ensure_ascii=False, default=str)
                    append_jsonl_line(self._file(), line)
                except Exception as exc:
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
        supersedes: str | None = None,
        source_run_ids: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
        lifecycle: str | None = None,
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

    def list_active(self, *, workspace_id: str, limit: int = 200, strict: bool = False) -> list[PersonalContextItem]:
        """strict=True raises the error of a reload in progress or the last
        failed one instead of returning the empty index; a caller that must not
        act on missing items uses it."""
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
            if old.origin == PersonalContextOrigin.INFERRED.value and _claim_key(new) != _claim_key(old):
                # F-B1 (ADR-063): the person confirmed the old claim, not this one.
                lifecycle, kept = (CANDIDATE_STATUS if old.lifecycle == CONFIRMED_STATUS else old.lifecycle), {}
            elif old.lifecycle == ADMITTED_STATUS and _claim_key(new) != _claim_key(old):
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
                metadata={**{k: v for k, v in (metadata if metadata is not None else old.metadata).items()
                             if k not in _CONFIRMATION_KEYS}, **kept},
                lifecycle=lifecycle,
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

    def confirm(self, item_id: str, *, by: str = "user") -> PersonalContextItem | None:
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
            meta["confirmed_claim"] = _claim_key(old)  # F-B1: the confirmation is of this claim
            return self._append_and_index(
                replace(old, lifecycle=CONFIRMED_STATUS, updated_at=_utcnow(), metadata=meta)
            )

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

#: HybridRetriever.bearing adds it to the cosine of a limit on the body.
BODY_LIMIT_SCORE = 100.0

#: The words that name a limit on the body. An answer that forgets one can hurt, so with no service it comes with every
#: question. shortcut: a limit in other words ("a bad back") is not known by words, only by HybridRetriever.bearing.
_BODY_LIMIT = re.compile(
    fold_script(
        "過敏|[糖質醇]不耐|不耐症|[受拉扭燙燒骨]傷|受過傷|舊傷|骨折|手術|開刀|懷孕|孕婦|哺乳|氣喘|糖尿病|[高低]血壓|心臟病|癲癇|椎間盤"
        "|關節炎|疾病|慢性病|病史|服藥|吃藥|用藥(?![妝品])|忌口|身心障礙|[開動]過刀"
        "|(?:不能|不可以|無法|沒辦法)再?(?:吃(?!虧)|喝|提(?![到及前早供出高問案])|搬(?!家)|抬|蹲|久站|久坐|運動)"
    )
    + r"|\b(?:allerg|intoleran|injur|pregnan|breastfe|asthma|diabet|epilep|arthritis|hypertension|surger|medication"
    r"|disease|disabilit|celiac|coeliac|(?:can[’']?t|cannot|can not|must not|mustn[’']?t|unable to) (?:eat|drink|lift)\b)",
    re.IGNORECASE,
)

_ALLERGY = re.compile(fold_script("過敏|不耐") + r"|\b(?:allerg|intoleran)", re.IGNORECASE)

#: A LANGUAGE item nearly always names a language, so that name alone does not make it fit the question.
_LANGUAGE_NAME = re.compile(
    fold_script(
        "[中英日韓法德俄泰台][文語]|[國華粵客]語|[繁簡]體(?:中文)?|普通話|廣東話|閩南語|客家話|西班牙[文語]|越南[文語]|印尼[文語]"
    )
    + r"|\b(?:english|chinese|mandarin|cantonese|taiwanese|japanese|korean|french|german|spanish|russian|thai"
    r"|vietnamese|indonesian|portuguese|italian)\b",
    re.IGNORECASE,
)


DEFAULT_SELECTION_LIMIT = 8
DEFAULT_CHAR_BUDGET = 1200
_TRUNCATION_MARKER = "[truncated]"




#: A comma or a period before a digit or a letter ("2.5 kg", "e.g."), or a period after a short word ("St."), ends no
#: clause, and neither does a line that ends in a colon.
_CLAUSE_END = re.compile(r"[。；，！？;!?]|(?<![:：\r])\r?\n|(?:,|(?<=\w{3})\.)(?![0-9A-Za-z])")

#: What can change the meaning of a limit named earlier, or add to it: a negation, a turn, an addition, eating.
_CHANGES_A_LIMIT = re.compile(
    fold_script("[不沒無未別勿禁但卻除只僅也還另吃喝]|可是|然而|其實|現在|以前|已經|好了|痊癒|最|尤其|特別|包括|例如")
    + r"|n[’']t\b|\b(?:no|not|never|nor|none|but|yet|though|although|however|except|unless|only|also|too|and|or|plus"
    r"|as well|especially|worst|including|now|gone|used to|outgr\w+|avoid|stop\w*|eat\w*|drink\w*)\b"
    r"|^[-*•·]|^\d+[.)、]",
    re.IGNORECASE,
)
_CHINESE = re.compile(r"[\u3400-\u9fff]")


def _meaning_ends(content: str) -> int:
    """How much of a limit on the body, from its start, must stay for the rest to be true: up to the last clause that
    names it, can change it, or can be a member of a list. All of it when no clause names it, only the title or its meaning.
    shortcut: a later clause that changes it in words not listed here can be cut off, behind the marker."""
    if not _BODY_LIMIT.search(fold_script(content)):
        return len(content)
    kept = start = 0
    for end in [*(m.end() for m in _CLAUSE_END.finditer(content)), len(content)]:
        clause = fold_script(content[start:end]).strip()
        chinese = _CHINESE.search(clause)
        if content[start - 1 : start] in {"，", ",", "；", ";"}:  # "eggs, milk, peanuts" goes on after each comma
            listed = len(clause) <= 9 if chinese else True
        else:
            listed = len(clause) <= (4 if chinese else 16)
        if re.search(r"\w", clause) and (listed or _BODY_LIMIT.search(clause) or _CHANGES_A_LIMIT.search(clause)):
            kept = end
        start = end
    return kept


def _cuts(content: str, least: int = 0) -> dict[int, int]:
    """Where content may end, from the shortest to all of it, with the characters that each one takes."""
    marked = {m.end(): m.end() + len(_TRUNCATION_MARKER) for m in _CLAUSE_END.finditer(content) if m.end() >= least}
    return {end: size for end, size in marked.items() if size < len(content)} | {len(content): len(content)}


def overlap_scorer(request_text: str) -> Callable[[str], int]:
    """Counts the request's tokens, with their bridged forms, that a text shares."""
    tokens = expand_tokens(content_tokens(request_text or ""), request_text or "")
    return lambda text: len(tokens & content_tokens(text))


def _always_included(item: PersonalContextItem) -> bool:
    return item.category == PersonalContextCategory.CONSTRAINT.value and bool(item.metadata.get(_GLOBAL_PRIORITY_FLAG))


def limits_the_body(item: PersonalContextItem) -> bool:
    """An allergy, an injury, an illness: a limit whose neglect can hurt. A model picks the category, so any one counts."""
    return bool(_BODY_LIMIT.search(fold_script(f"{item.title} {item.content}")))


def _without_language_names(text: str) -> str:
    return _LANGUAGE_NAME.sub(" ", fold_script(text))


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
    """Chooses by meaning when `bearing` is given (HybridRetriever.bearing:
    the items that bear on the question, with their scores), else by shared
    words. This function calls no model.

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
        before the rest. With no `bearing` each one comes with every question,
        after the one item that fits the question best: those that share a word
        with it, then allergies, then the others, newest first. More limits
        than places: the last of that order are left out.
      - category hints: when the request names a category in Chinese or
        English (目標/goal, 限制/constraint, 專案/project, see
        sai.runtime.lexical_bridge), items of that category get a bonus even
        with no token overlap.
      - hard budget: the selected title and content characters never exceed
        char_budget, and nothing is cut while the chosen items fit. A cut is at
        the end of a clause, with a "[truncated]" marker, on the returned copy
        only. Items before the limits on the body give way down to half of the
        budget. A limit keeps the part that gives its meaning, or is left out;
        what room is left goes to the first ones.
    """
    # DECLARED CANDIDATE stays out until confirm() or ADMITTED. INFERRED counts
    # only after confirm(). ADMITTED shapes answers and is never CONFIRMED.
    eligible = [i for i in items if i.status == "active" and (include_inferred or shapes_answers(i))]

    overlap = overlap_scorer(request_text)
    category_hints = detect_category_hints(request_text)

    def _fit(item: PersonalContextItem) -> float:
        s = _CATEGORY_HINT_BONUS if item.category in category_hints else 0.0
        if bearing is not None:
            return s + bearing.get(item.id, 0.0)
        return s + overlap(f"{item.title} {item.content}") * _CATEGORY_PRIORITY_WEIGHT.get(item.category, 1.0)

    fit = {item.id: _fit(item) for item in eligible}
    limits = {i.id for i in eligible if limits_the_body(i) or (bearing or {}).get(i.id, 0.0) >= BODY_LIMIT_SCORE}
    best = None
    if bearing is None:
        best = max(
            (
                i
                for i in eligible
                if fit[i.id] and i.category != PersonalContextCategory.LANGUAGE.value and not _always_included(i)
            ),
            key=lambda i: (fit[i.id], i.updated_at),
            default=None,
        )

    def _rank(item: PersonalContextItem) -> tuple[bool, bool, bool, float, bool, str]:
        allergy = bool(_ALLERGY.search(fold_script(f"{item.title} {item.content}")))
        return (_always_included(item), item is best, item.id in limits, fit[item.id], allergy, item.updated_at)

    scored = [i for i in eligible if fit[i.id] > 0 or _always_included(i) or (bearing is None and i.id in limits)]
    scored.sort(key=_rank, reverse=True)

    fits = overlap_scorer(_without_language_names(request_text))
    language_reserved = max(
        (i for i in eligible if i.category == PersonalContextCategory.LANGUAGE.value),
        key=lambda i: (fits(_without_language_names(f"{i.title} {i.content}")), i.updated_at),
        default=None,
    )
    ordered = ([language_reserved] if language_reserved else []) + [
        item for item in scored if item is not language_reserved
    ]

    chosen = ordered[:limit]
    last_limit = max((n for n, i in enumerate(chosen) if i.id in limits), default=0)
    ahead = sum(len(i.title) + len(i.content) for i in chosen[:last_limit] if i.id not in limits)
    room = char_budget - min(ahead, char_budget // 2)
    cuts = {i.id: _cuts(i.content, _meaning_ends(i.content)) for i in chosen if i.id in limits}
    ends: dict[str, int] = {}
    for item in (i for i in chosen if i.id in limits):
        end, size = next(iter(cuts[item.id].items()))
        if len(item.title) + size <= room:
            ends[item.id] = end
            room -= len(item.title) + size
    for item_id, end in ends.items():
        room += cuts[item_id][end]
        ends[item_id] = max(e for e, size in cuts[item_id].items() if size <= room)
        room -= cuts[item_id][ends[item_id]]

    selected: list[PersonalContextItem] = []
    left = char_budget - sum(len(i.title) + cuts[i.id][ends[i.id]] for i in chosen if i.id in ends)
    for item in chosen:
        if item.id not in limits:
            sizes = {0: len(_TRUNCATION_MARKER)} | _cuts(item.content)
            fitting = [end for end, size in sizes.items() if len(item.title) + size <= left]
            if not fitting:
                continue
            ends[item.id] = max(fitting)
            left -= len(item.title) + sizes[ends[item.id]]
        if item.id in ends:
            cut = ends[item.id] < len(item.content)
            content = item.content[: ends[item.id]] + _TRUNCATION_MARKER if cut else item.content
            selected.append(replace(item, content=content))
    return selected
