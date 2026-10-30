"""Persistent, user-visible conversation transcript (PHASE2-FOUNDATION-001).

Four things are deliberately kept apart, and conflating any two of them has
been a recurring source of bugs:

  ConversationThread/Message (this module)
      What the user and Sai actually said. Persistent, user-visible, can grow
      without bound. This is a transcript, not model context.

  ConversationSession (sai.runtime.session)
      The bounded slice of recent turns handed to the model. In-memory only,
      resets on restart, reconstructed from a thread when one is reopened.

  RuntimeEvent history (sai.runtime.stream)
      What execution did. Structural facts only — it deliberately never
      stored prompt/response bodies, so the transcript cannot be derived
      from it.

  MemoryRecord (sai.runtime.memory)
      What Sai chose to preserve as reusable experience (CASE/PATTERN/
      PROCEDURE). Outlives any single conversation.

An assistant message carries the `run_id` of the run that produced it, which
is the bridge from a visible message to its cognitive provenance. Hidden
chain-of-thought is never stored here.
"""

from __future__ import annotations

import json
import threading
from collections import defaultdict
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

TITLE_MAX_CHARS = 60


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_thread_id() -> str:
    return f"thr_{uuid4().hex[:12]}"


def new_message_id() -> str:
    return f"msg_{uuid4().hex[:12]}"


class ThreadStatus(str, Enum):
    ACTIVE = "ACTIVE"
    ARCHIVED = "ARCHIVED"
    # ponytail: delete is a tombstone, not a purge — the store is append-only
    # and a thread's run_ids may still be cited by learned memory. The rows
    # stay on disk until a compaction pass exists; nothing can reach them.
    DELETED = "DELETED"


class MessageRole(str, Enum):
    USER = "USER"
    ASSISTANT = "ASSISTANT"


@dataclass
class ConversationThread:
    id: str = field(default_factory=new_thread_id)
    workspace_id: str = DEFAULT_WORKSPACE_ID
    title: str = ""
    created_at: str = field(default_factory=_utcnow)
    updated_at: str = field(default_factory=_utcnow)
    status: str = ThreadStatus.ACTIVE.value
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_safe_dict(self) -> dict[str, Any]:
        return scrub_secrets(asdict(self))


@dataclass
class ConversationMessage:
    id: str = field(default_factory=new_message_id)
    thread_id: str = ""
    workspace_id: str = DEFAULT_WORKSPACE_ID
    role: str = MessageRole.USER.value
    content: str = ""
    created_at: str = field(default_factory=_utcnow)
    # Present on assistant messages — the bridge to run_summary provenance.
    run_id: Optional[str] = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_safe_dict(self) -> dict[str, Any]:
        return scrub_secrets(asdict(self))

    def to_public_dict(self) -> dict[str, Any]:
        """What leaves the runtime: the stored row minus runtime-only keys."""
        data = self.to_safe_dict()
        data["metadata"] = {k: v for k, v in data["metadata"].items() if k not in PRIVATE_METADATA}
        return data


#: RUNTIME-DURABILITY-001: kept on the message for reconciliation, never served.
PRIVATE_METADATA = frozenset({"turn_fingerprint", "post_turn_basis", "post_turn_provider"})


def derive_title(first_user_message: str) -> str:
    """Deterministic, no model call (PHASE2-FOUNDATION-001 A4)."""
    text = " ".join((first_user_message or "").split())
    if not text:
        return "New conversation"
    if len(text) <= TITLE_MAX_CHARS:
        return text
    return f"{text[: TITLE_MAX_CHARS - 1].rstrip()}…"


_THREAD_REQUIRED = ("id", "created_at", "updated_at", "status")
_MESSAGE_REQUIRED = ("id", "thread_id", "role", "created_at")


def _row_to_thread(row: dict[str, Any]) -> Optional[ConversationThread]:
    if not all(k in row for k in _THREAD_REQUIRED):
        return None
    try:
        return ConversationThread(
            id=str(row["id"]),
            workspace_id=str(row.get("workspace_id") or DEFAULT_WORKSPACE_ID),
            title=str(row.get("title") or ""),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
            status=str(row["status"]),
            metadata=dict(row.get("metadata") or {}),
        )
    except Exception:  # noqa: BLE001 — a structurally-odd row is skipped, not fatal
        return None


def _row_to_message(row: dict[str, Any]) -> Optional[ConversationMessage]:
    if not all(k in row for k in _MESSAGE_REQUIRED):
        return None
    try:
        return ConversationMessage(
            id=str(row["id"]),
            thread_id=str(row["thread_id"]),
            workspace_id=str(row.get("workspace_id") or DEFAULT_WORKSPACE_ID),
            role=str(row["role"]),
            content=str(row.get("content") or ""),
            created_at=str(row["created_at"]),
            run_id=row.get("run_id"),
            metadata=dict(row.get("metadata") or {}),
        )
    except Exception:  # noqa: BLE001
        return None


class ConversationStore:
    """Append-oriented JSONL store for threads + messages.

    Threads are event-sourced the same way PersonalContext is — "current
    state" is the latest row for an id, and an update appends rather than
    rewriting. Messages are pure appends; a transcript is never edited.
    """

    def __init__(self, *, persist: bool = True, persist_dir: Optional[Path] = None) -> None:
        self._lock = threading.Lock()
        self._persist = persist
        self._persist_dir = persist_dir
        self._threads: dict[str, ConversationThread] = {}
        self._thread_order: list[str] = []
        self._messages: dict[str, ConversationMessage] = {}
        self._by_thread: dict[str, list[str]] = defaultdict(list)
        # RUNTIME-DURABILITY-001: (workspace, client_turn_id) -> the messages of
        # that logical turn, rebuilt from the transcript itself on load.
        self._by_turn: dict[tuple[str, str], list[str]] = defaultdict(list)
        self._load_stats = {"threads": 0, "messages": 0, "skipped_lines": 0}
        if self._persist:
            self._load_existing()

    def _dir(self) -> Path:
        path = self._persist_dir if self._persist_dir is not None else get_sai_root() / "data" / "conversations"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _threads_file(self) -> Path:
        return self._dir() / "threads.jsonl"

    def _messages_file(self) -> Path:
        return self._dir() / "messages.jsonl"

    def _annotations_file(self) -> Path:
        return self._dir() / "message_annotations.jsonl"

    def _load_existing(self) -> None:
        skipped = 0
        thread_rows, t_stats = read_jsonl_safe(self._threads_file())
        message_rows, m_stats = read_jsonl_safe(self._messages_file())
        with self._lock:
            for row in thread_rows:
                thread = _row_to_thread(row)
                if thread is None:
                    skipped += 1
                    continue
                if thread.id not in self._threads:
                    self._thread_order.append(thread.id)
                self._threads[thread.id] = thread  # latest row wins
            for row in message_rows:
                message = _row_to_message(row)
                if message is None:
                    skipped += 1
                    continue
                if message.id in self._messages:
                    continue  # idempotent reload
                self._messages[message.id] = message
                self._by_thread[message.thread_id].append(message.id)
                self._index_turn(message)
            # RUNTIME-ANSWER-THEN-RELATE-001: later additions to a message's
            # metadata, kept in their own file; the latest row per key wins.
            note_rows, n_stats = read_jsonl_safe(self._annotations_file())
            for row in note_rows:
                message = self._messages.get(str(row.get("message_id")))
                if not isinstance(row.get("metadata"), dict):
                    skipped += 1
                    continue
                if message is None or message.workspace_id != row.get("workspace_id"):
                    continue  # its message was purged (scripts/purge_records.py): nothing to annotate
                self._messages[message.id] = replace(message, metadata={**message.metadata, **row["metadata"]})
            skipped += n_stats["skipped_lines"]
            self._load_stats = {
                "threads": len(self._threads),
                "messages": len(self._messages),
                "skipped_lines": t_stats["skipped_lines"] + m_stats["skipped_lines"] + skipped,
            }

    def _append_line(self, path: Path, payload: dict[str, Any], *, operation: str) -> None:
        if not self._persist:
            return
        try:
            line = json.dumps(payload, ensure_ascii=False, default=str)
            append_jsonl_line(path, line)
        except Exception as exc:  # noqa: BLE001
            raise PersistenceError(
                subsystem="conversation_store",
                operation=operation,
                path_category="conversations",
                cause=exc,
            ) from exc

    # --- threads --------------------------------------------------------

    def create_thread(
        self,
        *,
        workspace_id: str = DEFAULT_WORKSPACE_ID,
        title: str = "",
        metadata: Optional[dict[str, Any]] = None,
    ) -> ConversationThread:
        thread = ConversationThread(
            workspace_id=workspace_id,
            title=title or "New conversation",
            metadata=dict(metadata or {}),
        )
        # AUDIT-CORR-001 F04: persist before publishing to the index.
        self._append_line(self._threads_file(), thread.to_safe_dict(), operation="create_thread")
        with self._lock:
            self._thread_order.append(thread.id)
            self._threads[thread.id] = thread
        return thread

    def get_thread(self, thread_id: str) -> Optional[ConversationThread]:
        with self._lock:
            return self._threads.get(thread_id)

    def list_threads(
        self,
        *,
        workspace_id: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 50,
    ) -> list[ConversationThread]:
        """Most recently updated first — what a history sidebar wants."""
        with self._lock:
            threads = list(self._threads.values())
        if workspace_id:
            threads = [t for t in threads if t.workspace_id == workspace_id]
        if status:
            threads = [t for t in threads if t.status == status]
        else:
            # A deleted thread is never listed, even when no filter is asked for.
            threads = [t for t in threads if t.status != ThreadStatus.DELETED.value]
        threads.sort(key=lambda t: t.updated_at, reverse=True)
        return threads[:limit]

    def update_thread(
        self,
        thread_id: str,
        *,
        title: Optional[str] = None,
        status: Optional[str] = None,
        touch: bool = True,
    ) -> ConversationThread:
        old = self.get_thread(thread_id)
        if old is None:
            raise KeyError(thread_id)
        updated = replace(
            old,
            title=old.title if title is None else title,
            status=old.status if status is None else status,
            updated_at=_utcnow() if touch else old.updated_at,
        )
        self._append_line(self._threads_file(), updated.to_safe_dict(), operation="update_thread")
        with self._lock:
            self._threads[thread_id] = updated
        return updated

    # --- messages -------------------------------------------------------

    def append_message(
        self,
        *,
        thread_id: str,
        role: str,
        content: str,
        workspace_id: str = DEFAULT_WORKSPACE_ID,
        run_id: Optional[str] = None,
        metadata: Optional[dict[str, Any]] = None,
    ) -> ConversationMessage:
        message = ConversationMessage(
            thread_id=thread_id,
            workspace_id=workspace_id,
            role=str(role).upper(),
            content=content,
            run_id=run_id,
            metadata=dict(metadata or {}),
        )
        self._append_line(self._messages_file(), message.to_safe_dict(), operation="append_message")
        with self._lock:
            self._messages[message.id] = message
            self._by_thread[thread_id].append(message.id)
            self._index_turn(message)
        return message

    def annotate_message(self, message_id: str, *, workspace_id: str,
                         metadata: dict[str, Any]) -> ConversationMessage:
        """Add keys to a stored message's metadata without rewriting the
        append-only transcript: one row in message_annotations.jsonl, applied
        on load. Raises KeyError for an unknown or foreign-workspace message."""
        with self._lock:
            message = self._messages.get(message_id)
        if message is None or message.workspace_id != workspace_id:
            raise KeyError(message_id)
        self._append_line(self._annotations_file(),
                          scrub_secrets({"message_id": message_id, "workspace_id": workspace_id,
                                         "metadata": metadata, "at": _utcnow()}),
                          operation="annotate_message")
        with self._lock:
            updated = replace(self._messages[message_id], metadata={**self._messages[message_id].metadata, **metadata})
            self._messages[message_id] = updated
        return updated

    def _index_turn(self, message: ConversationMessage) -> None:
        key = message.metadata.get("client_turn_id")
        if key:
            self._by_turn[(message.workspace_id, str(key))].append(message.id)

    def turn_messages(self, workspace_id: str, client_turn_id: str) -> list[ConversationMessage]:
        """Every message stamped with this idempotency key in this workspace."""
        with self._lock:
            return [self._messages[i] for i in self._by_turn.get((workspace_id, client_turn_id), [])]

    def list_messages(
        self,
        thread_id: str,
        *,
        workspace_id: Optional[str] = None,
        limit: Optional[int] = None,
        newest_first: bool = False,
    ) -> list[ConversationMessage]:
        """Chronological by default. `limit` takes the most recent N, still
        returned oldest-first unless newest_first is set."""
        with self._lock:
            ids = list(self._by_thread.get(thread_id, []))
            messages = [self._messages[i] for i in ids]
        if workspace_id:
            messages = [m for m in messages if m.workspace_id == workspace_id]
        if limit is not None and limit >= 0:
            messages = messages[-limit:]
        if newest_first:
            messages = list(reversed(messages))
        return messages

    def all_messages(self, workspace_id: str) -> list[ConversationMessage]:
        """Every stored message of one Workspace, deleted threads included (M6b north star)."""
        with self._lock:
            return [m for m in self._messages.values() if m.workspace_id == workspace_id]

    def message_count(self, thread_id: str) -> int:
        with self._lock:
            return len(self._by_thread.get(thread_id, []))

    def stats(self) -> dict[str, Any]:
        with self._lock:
            return {
                "persistent": self._persist,
                "threads": len(self._threads),
                "messages": len(self._messages),
                **{k: v for k, v in self._load_stats.items() if k == "skipped_lines"},
            }
