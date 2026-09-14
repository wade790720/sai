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

import json
import re
import threading
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Optional
from uuid import uuid4

from sai.models.secrets import scrub_secrets
from sai.paths import get_sai_root
from sai.runtime.jsonl_store import read_jsonl_safe

DEFAULT_WORKSPACE_ID = "workspace.local-default"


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


class PersonalContextOrigin(str, Enum):
    DECLARED = "DECLARED"
    INFERRED = "INFERRED"  # schema/proposal seam only — never auto-created in MVP-002


class PersonalContextProvenance(str, Enum):
    MANUAL = "manual"
    EXPLICIT_USER_STATEMENT = "explicit_user_statement"
    IMPORTED = "imported"
    FUTURE_INFERENCE_PROPOSAL = "future_inference_proposal"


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

    def to_safe_dict(self) -> dict[str, Any]:
        return scrub_secrets(asdict(self))


_REQUIRED_FIELDS = ("id", "category", "title", "content", "created_at", "updated_at")


def _row_to_item(row: dict[str, Any]) -> Optional[PersonalContextItem]:
    if not all(k in row for k in _REQUIRED_FIELDS):
        return None
    try:
        return PersonalContextItem(
            id=str(row["id"]),
            workspace_id=str(row.get("workspace_id") or DEFAULT_WORKSPACE_ID),
            category=str(row["category"]),
            title=str(row["title"]),
            content=str(row["content"]),
            origin=str(row.get("origin") or PersonalContextOrigin.DECLARED.value),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
            status=str(row.get("status") or "active"),
            provenance=str(row.get("provenance") or PersonalContextProvenance.MANUAL.value),
            confidence=row.get("confidence"),
            supersedes=row.get("supersedes"),
            source_run_ids=list(row.get("source_run_ids") or []),
            metadata=dict(row.get("metadata") or {}),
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
        with self._lock:
            if item.id not in self._current:
                self._order.append(item.id)
            self._current[item.id] = item
        if self._persist:
            try:
                line = json.dumps(item.to_safe_dict(), ensure_ascii=False, default=str)
                with self._file().open("a", encoding="utf-8") as f:
                    f.write(line + "\n")
            except Exception:  # noqa: BLE001 — persistence must not break the caller
                pass
        return item

    # --- create / read -------------------------------------------------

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
    ) -> PersonalContextItem:
        now = _utcnow()
        item = PersonalContextItem(
            workspace_id=workspace_id,
            category=str(category).upper(),
            title=title,
            content=content,
            origin=str(origin).upper(),
            created_at=now,
            updated_at=now,
            status="active",
            provenance=str(provenance),
            confidence=confidence,
            supersedes=supersedes,
            source_run_ids=list(source_run_ids or []),
            metadata=dict(metadata or {}),
        )
        return self._append_and_index(item)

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

    def list_by_category(self, category: str, *, active_only: bool = True, limit: int = 200) -> list[PersonalContextItem]:
        cat = str(category).upper()
        with self._lock:
            items = list(self._current.values())
        if active_only:
            items = [i for i in items if i.status == "active"]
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
        """"Edit" = archive the prior item in place, create a new item that
        supersedes it. The old line is never rewritten — a new archived row
        for the same id is appended, then a new item is appended for the new id.
        """
        old = self.get(item_id)
        if old is None:
            raise KeyError(item_id)
        self._append_and_index(replace(old, status="archived", updated_at=_utcnow()))
        return self.create(
            category=category or old.category,
            title=title if title is not None else old.title,
            content=content if content is not None else old.content,
            origin=old.origin,
            provenance=old.provenance,
            workspace_id=old.workspace_id,
            confidence=old.confidence,
            supersedes=item_id,
            source_run_ids=old.source_run_ids,
            metadata=metadata if metadata is not None else dict(old.metadata),
        )

    def deactivate(self, item_id: str) -> Optional[PersonalContextItem]:
        """"Delete" = tombstone. Same id, new archived row appended — audit
        history stays inspectable, nothing is physically removed."""
        old = self.get(item_id)
        if old is None:
            return None
        return self._append_and_index(replace(old, status="archived", updated_at=_utcnow()))

    def stats(self) -> dict[str, Any]:
        with self._lock:
            active = sum(1 for i in self._current.values() if i.status == "active")
            return {
                "persistent": self._persist,
                "active_items": active,
                **self._load_stats,
            }


# --- bounded, deterministic, explainable selection --------------------------

_ALWAYS_RELEVANT_CATEGORIES = {PersonalContextCategory.LANGUAGE.value}
_CATEGORY_BASELINE = {PersonalContextCategory.CONSTRAINT.value: 3.0}
_CATEGORY_OVERLAP_WEIGHT = {PersonalContextCategory.PROJECT.value: 2.0}
_TOKEN_RE = re.compile(r"[\w一-鿿]+")

DEFAULT_SELECTION_LIMIT = 8
DEFAULT_CHAR_BUDGET = 1200


def _tokenize(text: str) -> set[str]:
    return {t.lower() for t in _TOKEN_RE.findall(text or "")}


def select_relevant_context(
    items: list[PersonalContextItem],
    *,
    request_text: str,
    limit: int = DEFAULT_SELECTION_LIMIT,
    char_budget: int = DEFAULT_CHAR_BUDGET,
) -> list[PersonalContextItem]:
    """No embeddings, no extra model call — deterministic keyword/category scoring.

    Score sources (all explainable):
      - LANGUAGE: always included (small, cheap, high-value)
      - CONSTRAINT: high baseline score (usually included regardless of topic)
      - PROJECT: overlap counts double (active-project relevance)
      - everything else: pure token overlap with the request text
    Zero-score, non-always-relevant items are dropped. Ties broken by recency.
    Bounded by both `limit` items and `char_budget` characters.
    """
    request_tokens = _tokenize(request_text)
    scored: list[tuple[float, str, PersonalContextItem]] = []
    for item in items:
        if item.status != "active":
            continue
        always = item.category in _ALWAYS_RELEVANT_CATEGORIES
        score = _CATEGORY_BASELINE.get(item.category, 0.0)
        item_tokens = _tokenize(f"{item.title} {item.content}")
        overlap = len(request_tokens & item_tokens)
        score += overlap * _CATEGORY_OVERLAP_WEIGHT.get(item.category, 1.0)
        if always or score > 0:
            scored.append((score, item.updated_at, item))

    scored.sort(key=lambda t: (t[0], t[1]), reverse=True)

    selected: list[PersonalContextItem] = []
    used_chars = 0
    for _, __, item in scored:
        item_len = len(item.title) + len(item.content)
        if selected and used_chars + item_len > char_budget:
            break
        selected.append(item)
        used_chars += item_len
        if len(selected) >= limit:
            break
    return selected
