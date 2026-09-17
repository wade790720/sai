"""SourceCollection — "these sources belong together" (LIVING-002C §11).

The useful thing about a NotebookLM notebook is rarely its generated answer.
It is the curation: someone decided that ten interviews, three PDFs and a set
of notes are about one subject. That judgement is worth keeping, and it is
not expressible anywhere else in Sai — a KnowledgeBundle is an import unit,
not a subject.

So a collection is provider-neutral from the start. NotebookLM is the first
thing that produces one; a YouTube playlist, a Notion database or a folder of
PDFs would produce the same shape, and making this NotebookLM-specific would
mean writing it again for the second one.

WHAT A COLLECTION IS NOT
------------------------
Membership is organization and provenance. It is NOT evidence that the
members agree, that they are true, or that a claim in one is supported by
another. Ten interviews saying the same wrong thing are still one wrong
thing, and a collection that implied otherwise would manufacture consensus
out of a filing decision.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Optional
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator

from sai.cognition.source import SourceProvider
from sai.cognition.universe import UniverseRef
from sai.errors import PersistenceError
from sai.jsonl_store import read_jsonl_safe
from sai.models.secrets import scrub_secrets
from sai.paths import get_sai_root


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class MemberState(str, Enum):
    """How much of a member actually reached Sai.

    PENDING and UNRESOLVED exist so a collection can be honest about its own
    holes. A notebook listing ten interviews where only four transcripts were
    available is a real and common outcome; recording only the four would
    make the collection look complete and quietly lose the other six.
    """

    IMPORTED = "IMPORTED"
    UNCHANGED = "UNCHANGED"
    PENDING = "PENDING"  # identified, but its content is not here yet
    UNRESOLVED = "UNRESOLVED"  # a reference Sai cannot fetch at all
    FAILED = "FAILED"


class MemberOrigin(str, Enum):
    """Whose words these are.

    ORIGINAL is the source itself. SYNTHESIS is something a tool wrote ABOUT
    the sources — a NotebookLM summary, study guide or note. Keeping them
    apart is the whole reason this field exists: a summary of an interview
    must never be citable as the interview.
    """

    ORIGINAL = "ORIGINAL"
    SYNTHESIS = "SYNTHESIS"


class CollectionMember(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ref: str  # envelope external_ref, or a bare URL when nothing was fetched
    title: str = ""
    provider: SourceProvider = SourceProvider.OTHER
    state: MemberState = MemberState.PENDING
    origin: MemberOrigin = MemberOrigin.ORIGINAL
    external_id: Optional[str] = None
    uri: Optional[str] = None
    run_id: Optional[str] = None
    note: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)


class SourceCollection(BaseModel):
    """A named group of sources, owned by one universe."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(default_factory=lambda: f"coll_{uuid4().hex[:12]}")
    title: str
    provider: SourceProvider = SourceProvider.OTHER
    owner: UniverseRef
    created_at: str = Field(default_factory=_utcnow)
    members: list[CollectionMember] = Field(default_factory=list)
    provenance: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("title")
    @classmethod
    def _title_nonempty(cls, v: str) -> str:
        text = str(v or "").strip()
        if not text:
            raise ValueError("a collection needs a title")
        return text

    def by_state(self, state: MemberState) -> list[CollectionMember]:
        return [m for m in self.members if m.state == state]

    def originals(self) -> list[CollectionMember]:
        return [m for m in self.members if m.origin == MemberOrigin.ORIGINAL]

    def synthesis(self) -> list[CollectionMember]:
        return [m for m in self.members if m.origin == MemberOrigin.SYNTHESIS]

    def counts(self) -> dict[str, int]:
        return {
            "members": len(self.members),
            "original": len(self.originals()),
            "synthesis": len(self.synthesis()),
            **{state.value.lower(): len(self.by_state(state)) for state in MemberState},
        }

    def to_safe_dict(self) -> dict[str, Any]:
        return scrub_secrets(self.model_dump(mode="json"))


def default_collection_dir() -> Path:
    return get_sai_root() / "data" / "cognition"


class SourceCollectionStore:
    """Append-only JSONL, same discipline as the candidate and growth stores."""

    def __init__(self, *, persist: bool = True, persist_dir: Optional[Path] = None) -> None:
        self._lock = threading.Lock()
        self._persist = persist
        self._persist_dir = persist_dir
        self._by_id: dict[str, SourceCollection] = {}
        self._order: list[str] = []
        self._load_stats = {"total_lines": 0, "valid_lines": 0, "skipped_lines": 0}
        if self._persist:
            self._load_existing()

    def _file(self) -> Path:
        path = self._persist_dir if self._persist_dir is not None else default_collection_dir()
        path.mkdir(parents=True, exist_ok=True)
        return path / "collections.jsonl"

    def _load_existing(self) -> None:
        rows, stats = read_jsonl_safe(self._file())
        skipped = 0
        with self._lock:
            for row in rows:
                try:
                    coll = SourceCollection.model_validate(row)
                except Exception:  # noqa: BLE001 — one odd row must not break startup
                    skipped += 1
                    continue
                if coll.id not in self._by_id:
                    self._order.append(coll.id)
                self._by_id[coll.id] = coll  # last write for an id wins on replay
            self._load_stats = {
                "total_lines": stats["total_lines"],
                "valid_lines": stats["valid_lines"],
                "skipped_lines": stats["skipped_lines"] + skipped,
            }

    def append(self, collection: SourceCollection) -> SourceCollection:
        if self._persist:
            try:
                line = json.dumps(collection.to_safe_dict(), ensure_ascii=False, default=str)
                with self._file().open("a", encoding="utf-8") as f:
                    f.write(line + "\n")
            except Exception as exc:  # noqa: BLE001
                raise PersistenceError(
                    subsystem="source_collection_store",
                    operation="append",
                    path_category="cognition_collections",
                    cause=exc,
                ) from exc
        with self._lock:
            if collection.id not in self._by_id:
                self._order.append(collection.id)
            self._by_id[collection.id] = collection
        return collection

    def get(self, collection_id: str) -> Optional[SourceCollection]:
        with self._lock:
            return self._by_id.get(collection_id)

    def list(
        self, *, owner: Optional[UniverseRef] = None, limit: int = 100
    ) -> list[SourceCollection]:
        """Newest first, filtered on the full ownership triple — a partial
        filter is how one universe's collections leak into another's view."""
        with self._lock:
            items = [self._by_id[i] for i in reversed(self._order)]
        if owner is not None:
            items = [c for c in items if c.owner.matches(owner)]
        return items[:limit]

    def find_by_provenance(self, key: str, value: Any) -> Optional[SourceCollection]:
        """Used to recognise a re-import of the same notebook."""
        for coll in self.list(limit=10_000):
            if coll.provenance.get(key) == value:
                return coll
        return None

    def stats(self) -> dict[str, Any]:
        with self._lock:
            return {
                "persistent": self._persist,
                "collections": len(self._by_id),
                **self._load_stats,
            }
