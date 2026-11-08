"""The topic registry: one fixed `topic_id` per (domain, name) shelf of the library.

A topic's name is only how it is found the first time; the id never changes after that. Renames add a
row with the same id and the old (domain, name) in `aliases`. `topics.jsonl` sits next to shelves.jsonl;
the latest row per id wins. Only write paths may mint an id; a lookup that finds nothing returns None.
"""

from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal, Optional
from uuid import uuid4

from pydantic import BaseModel, ConfigDict

from sai.jsonl_store import append_jsonl_line, read_jsonl_safe

FILE_NAME = "topics.jsonl"
_locks: dict[str, threading.RLock] = {}
_locks_guard = threading.Lock()


def _lock_for(path: Path) -> threading.RLock:
    key = os.path.normcase(str(Path(path).resolve()))
    with _locks_guard:
        lock = _locks.get(key)
        if lock is None:
            lock = _locks[key] = threading.RLock()
        return lock


class TopicRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    format: Literal[1] = 1
    id: str
    tenant_id: str
    domain: str
    name: str
    aliases: list[tuple[str, str]]
    by: Literal["sai", "owner"]
    at: str


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class TopicRegistry:
    def __init__(self, path: Path, tenant_id: str) -> None:
        self.file = Path(path)
        self.tenant_id = tenant_id
        self._lock = _lock_for(self.file)

    @classmethod
    def for_library(cls, library: Any) -> "TopicRegistry":
        return cls(Path(library.file).parent / FILE_NAME, str(library.workspace_id))

    def rows(self) -> dict[str, TopicRow]:
        """Latest row per id, in first-seen order."""
        raw, _stats = read_jsonl_safe(self.file)
        out: dict[str, TopicRow] = {}
        for row in raw:
            try:
                parsed = TopicRow.model_validate(row)
            except Exception:  # noqa: BLE001 — an unreadable row is skipped, not fatal
                continue
            if parsed.tenant_id == self.tenant_id:
                out[parsed.id] = parsed
        return out

    def ids(self) -> set[str]:
        return set(self.rows())

    def _find(self, rows: dict[str, TopicRow], domain: str, name: str) -> Optional[TopicRow]:
        key = (str(domain or "").strip(), str(name or "").strip())
        for row in rows.values():
            if (row.domain, row.name) == key:
                return row
        for row in rows.values():
            if key in {tuple(a) for a in row.aliases}:
                return row
        return None

    def lookup(self, rows: dict[str, TopicRow], domain: str, name: str) -> Optional[str]:
        """A read-only resolve against rows the caller already read, for callers that look up many topics."""
        found = self._find(rows, domain, name)
        return found.id if found else None

    def resolve(self, domain: str, name: str, *, create: bool) -> Optional[str]:
        """The id of the current (domain, name), else of an alias, else a new id when `create`."""
        domain, name = str(domain or "").strip(), str(name or "").strip()
        if not domain or not name:
            return None
        with self._lock:
            found = self._find(self.rows(), domain, name)
            if found is not None:
                return found.id
            if not create:
                return None
            row = TopicRow(id=f"tpc_{uuid4().hex[:12]}", tenant_id=self.tenant_id, domain=domain, name=name,
                           aliases=[], by="sai", at=_now())
            self._append(row)
            return row.id

    def carry(self, from_domain: str, name: str, to_domain: str) -> Optional[str]:
        """Reorg moved one source's topic to another domain: the same id follows it, the old place becomes an
        alias. Nothing happens when the old place has no id or the new place already has one."""
        from_domain, name, to_domain = (str(v or "").strip() for v in (from_domain, name, to_domain))
        if not from_domain or not name or not to_domain:
            return None
        with self._lock:
            rows = self.rows()
            old = self._find(rows, from_domain, name)
            if old is None or self._find(rows, to_domain, name) is not None:
                return None
            aliases = [tuple(a) for a in old.aliases]
            if (old.domain, old.name) not in aliases:
                aliases.append((old.domain, old.name))
            self._append(TopicRow(id=old.id, tenant_id=self.tenant_id, domain=to_domain, name=name,
                                  aliases=aliases, by="sai", at=_now()))
            return old.id

    def _append(self, row: TopicRow) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        append_jsonl_line(self.file, json.dumps(row.model_dump(mode="json"), ensure_ascii=False))


__all__ = ["FILE_NAME", "TopicRegistry", "TopicRow"]
