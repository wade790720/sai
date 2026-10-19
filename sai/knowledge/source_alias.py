"""Source aliases — LIVING-004R.2 (prototype).

A human may give a Source extra names ("蒼鷺調查" for "Heron Survey Field
Notes") so that a person can find it again. Owner-approved contract:

- optional, HUMAN_SUPPLIED only, workspace-scoped, auditable;
- non-evidence metadata: an alias is never cited, never part of a Source's
  id, content hash, authority/trust profile or citation entry;
- nothing creates aliases on its own — no translation, no backfill.

So aliases live in their own append-only JSONL, outside the Source record
and the bundle/segment files (no field is added to `Source`; its
`extra="forbid"` stays). Removal appends a row with `removed_at` set; the
first row is kept, so history is the file itself. Latest row per alias_id
is current — the same replay rule as every other append-only Sai store.

Retrieval (sai.runtime.knowledge_retriever), citations and trust do not
read this store. `find_sources()` is a human lookup only.
"""

from __future__ import annotations

import json
import threading
import unicodedata
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional, Union
from uuid import uuid4

from sai.errors import PersistenceError
from sai.jsonl_store import read_jsonl_safe
from sai.paths import get_sai_root

PathLike = Union[str, Path]

#: The only accepted supplier. Model output, imports and translations are not.
HUMAN_SUPPLIED = "HUMAN_SUPPLIED"
MAX_ALIAS_CHARS = 200
MAX_ID_CHARS = 200


class SourceAliasError(ValueError):
    """Rejected alias operation (bad input or non-human supplier)."""


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def match_key(alias: str) -> str:
    """Lookup and uniqueness key (schema source_alias.match_key): drop ZWNJ/ZWJ, NFKC,
    casefold, NFKC. Joiners go first so "e"+ZWJ+U+0301 composes like "é"; the last
    NFKC makes the key stable. The stored text keeps its joiner."""
    stripped = alias.translate({0x200C: None, 0x200D: None})
    return unicodedata.normalize("NFKC", unicodedata.normalize("NFKC", stripped).casefold())


@dataclass(frozen=True)
class SourceAlias:
    alias_id: str
    workspace_id: str
    source_id: str
    alias: str
    supplied_by: str
    actor: str
    created_at: str
    removed_at: Optional[str] = None
    removed_by: Optional[str] = None

    @property
    def active(self) -> bool:
        return self.removed_at is None


#: ZWNJ/ZWJ are ordinary text in alias text only (Persian spelling, emoji
#: sequences). Ids and actors refuse them: "ws.a" + ZWJ must not pass for "ws.a".
_JOINERS = frozenset({"\u200c", "\u200d"})


def _ws(workspace_id: Any) -> str:
    """The one workspace-id rule for every public method (write and read)."""
    return _text(workspace_id, "workspace_id", MAX_ID_CHARS)


def _joiners_ok(text: str) -> bool:
    """A joiner only between two visible non-joiner characters, and at least one
    letter/number/symbol, so "Heron"+ZWJ or a joiner-only alias cannot pass."""
    for i, c in enumerate(text):
        if c in _JOINERS:
            if i == 0 or i == len(text) - 1:
                return False
            for n in (text[i - 1], text[i + 1]):
                if n in _JOINERS or n.isspace():
                    return False
    return any(c not in _JOINERS and unicodedata.category(c)[0] in "LNS" for c in text)


def _text(value: Any, name: str, limit: int, *, alias_text: bool = False) -> str:
    if not isinstance(value, str):
        raise SourceAliasError(f"{name} must be a string")
    out = value.strip()
    if not out:
        raise SourceAliasError(f"{name} must not be empty")
    if len(out) > limit:
        raise SourceAliasError(f"{name} is longer than {limit} characters")
    allowed = _JOINERS if alias_text else frozenset()
    if any(unicodedata.category(c) in {"Cc", "Cf", "Zl", "Zp"} and c not in allowed for c in out):
        raise SourceAliasError(f"{name} must not contain control or format characters")
    if alias_text and not _joiners_ok(out):
        raise SourceAliasError(f"{name} needs a letter, number or symbol; a joiner must sit between two of them")
    return out


def _require_human(supplied_by: Any) -> None:
    # Exact match: no case folding, no enum coercion — "human_supplied" or a
    # model origin label is a different supplier and is refused.
    if supplied_by != HUMAN_SUPPLIED:
        raise SourceAliasError(f"supplied_by must be {HUMAN_SUPPLIED!r}, got {supplied_by!r}")


def _row_to_alias(row: dict[str, Any]) -> Optional[SourceAlias]:
    try:
        alias = SourceAlias(
            alias_id=_text(row["alias_id"], "alias_id", MAX_ID_CHARS),
            workspace_id=_text(row["workspace_id"], "workspace_id", MAX_ID_CHARS),
            source_id=_text(row["source_id"], "source_id", MAX_ID_CHARS),
            alias=_text(row["alias"], "alias", MAX_ALIAS_CHARS, alias_text=True),
            supplied_by=row["supplied_by"],
            actor=_text(row["actor"], "actor", MAX_ID_CHARS),
            created_at=str(row["created_at"]),
            removed_at=str(row["removed_at"]) if row.get("removed_at") else None,
            removed_by=str(row["removed_by"]) if row.get("removed_by") else None,
        )
        _require_human(alias.supplied_by)  # a hand-edited non-human row never loads
        return alias
    except Exception:  # noqa: BLE001 — a bad row is skipped and counted, never fatal
        return None


def _live_key(alias: SourceAlias) -> tuple[str, str]:
    return (alias.workspace_id, match_key(alias.alias))


class SourceAliasStore:
    """Append-only, workspace-scoped Source alias store."""

    def __init__(self, *, persist: bool = True, persist_dir: Optional[PathLike] = None) -> None:
        self._lock = threading.Lock()
        self._persist = persist
        self._dir = Path(persist_dir) if persist_dir else get_sai_root() / "data" / "knowledge" / "source_aliases"
        self._current: dict[str, SourceAlias] = {}
        self._history: list[SourceAlias] = []
        #: (workspace_id, match_key) -> alias_id of the one ACTIVE alias (schema v2.8 ux_source_alias_live)
        self._live: dict[tuple[str, str], str] = {}
        self._load_stats = {"total_lines": 0, "valid_lines": 0, "skipped_lines": 0}
        if self._persist:
            self._load_existing()

    def file_path(self) -> Path:
        return self._dir / "aliases.jsonl"

    def _load_existing(self) -> None:
        rows, stats = read_jsonl_safe(self.file_path())
        skipped = stats["skipped_lines"]
        with self._lock:
            self._current.clear()
            self._history.clear()
            self._live.clear()
            for row in rows:
                alias = _row_to_alias(row)
                if alias is None or (alias.active and self._live.get(_live_key(alias), alias.alias_id)
                                     != alias.alias_id):
                    # Unparseable, non-human, or a second ACTIVE row for a live key
                    # (older file, hand edit): the first live row wins.
                    skipped += 1
                    continue
                self._index_locked(alias)
            self._load_stats = {"total_lines": stats["total_lines"],
                                "valid_lines": len(self._history), "skipped_lines": skipped}

    def reload(self) -> None:
        if self._persist:
            self._load_existing()

    def _append_locked(self, alias: SourceAlias) -> SourceAlias:
        if self._persist:
            try:
                self._dir.mkdir(parents=True, exist_ok=True)  # only on the first human write
                line = (json.dumps(asdict(alias), ensure_ascii=False) + "\n").encode("utf-8")
                with self.file_path().open("ab+") as f:
                    f.seek(0, 2)
                    if f.tell():
                        f.seek(-1, 2)
                        if f.read(1) != b"\n":
                            # A crash left a partial last line: end it, or this row would join it and be lost.
                            line = b"\n" + line
                    f.write(line)
            except Exception as exc:  # noqa: BLE001
                raise PersistenceError(subsystem="source_alias_store", operation="append",
                                       path_category="knowledge_source_aliases", cause=exc) from exc
        self._index_locked(alias)
        return alias

    def _index_locked(self, alias: SourceAlias) -> None:
        prev = self._current.get(alias.alias_id)
        if prev is not None and prev.active and self._live.get(_live_key(prev)) == prev.alias_id:
            del self._live[_live_key(prev)]
        self._history.append(alias)
        self._current[alias.alias_id] = alias
        if alias.active:
            self._live[_live_key(alias)] = alias.alias_id

    def add(self, *, workspace_id: str, source_id: str, alias: str, actor: str,
            supplied_by: str) -> SourceAlias:
        """Explicit human write. At most one ACTIVE alias per (workspace, match_key),
        across all Sources: a second one is refused, even on the same Source.
        After removal (tombstone) the alias may be added again."""
        _require_human(supplied_by)
        ws = _ws(workspace_id)
        sid = _text(source_id, "source_id", MAX_ID_CHARS)
        text = _text(alias, "alias", MAX_ALIAS_CHARS, alias_text=True)
        who = _text(actor, "actor", MAX_ID_CHARS)
        key = match_key(text)
        with self._lock:  # check and append under one lock: no duplicate under concurrency
            holder = self._live.get((ws, key))
            if holder is not None:
                raise SourceAliasError(f"alias is already active in this workspace ({holder})")
            return self._append_locked(SourceAlias(
                alias_id=f"salias_{uuid4().hex[:12]}", workspace_id=ws, source_id=sid, alias=text,
                supplied_by=HUMAN_SUPPLIED, actor=who, created_at=_utcnow()))

    def remove(self, *, workspace_id: str, alias_id: str, actor: str,
               supplied_by: str) -> Optional[SourceAlias]:
        """Explicit human removal: appends a tombstone row, deletes nothing.
        None when the alias does not exist in this workspace."""
        _require_human(supplied_by)
        ws = _ws(workspace_id)
        who = _text(actor, "actor", MAX_ID_CHARS)
        with self._lock:
            current = self._current.get(str(alias_id))
            if current is None or current.workspace_id != ws:
                return None
            if not current.active:
                return current
            return self._append_locked(replace(current, removed_at=_utcnow(), removed_by=who))

    def list_for_source(self, *, workspace_id: str, source_id: str) -> list[SourceAlias]:
        workspace_id, source_id = _ws(workspace_id), _text(source_id, "source_id", MAX_ID_CHARS)
        with self._lock:
            return [a for a in self._current.values()
                    if a.active and a.workspace_id == workspace_id and a.source_id == source_id]

    def find_sources(self, *, workspace_id: str, alias: str) -> list[str]:
        """Human lookup: the source id with this active alias in this workspace (0 or 1 item)."""
        workspace_id = _ws(workspace_id)
        if not isinstance(alias, str) or not alias.strip():
            return []
        with self._lock:
            holder = self._live.get((workspace_id, match_key(alias.strip())))
            return [self._current[holder].source_id] if holder else []

    def history(self, *, workspace_id: str, source_id: Optional[str] = None) -> list[SourceAlias]:
        """Audit trail: every row ever written for this workspace, in write order."""
        workspace_id = _ws(workspace_id)
        if source_id is not None:
            source_id = _text(source_id, "source_id", MAX_ID_CHARS)
        with self._lock:
            return [a for a in self._history if a.workspace_id == workspace_id
                    and (source_id is None or a.source_id == source_id)]

    def stats(self) -> dict[str, Any]:
        with self._lock:
            return {"persistent": self._persist, "rows": len(self._history),
                    "active": sum(1 for a in self._current.values() if a.active), **self._load_stats}
