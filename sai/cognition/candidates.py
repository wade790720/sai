"""Knowledge Candidates: what Sai may create, and what that does not mean.

A node appearing in the Universe does not mean Sai believes it is true:

    VISIBLE   != TRUE
    CREATED   != VERIFIED
    CANDIDATE != PRINCIPLE

Candidates live in their own append-only log, outside the activated
KnowledgeBundle store. Promotion from candidate to activated knowledge is a
governed, human-initiated step, and no function in this module performs it.
Status names come from sai.vocabulary.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import unicodedata
from collections.abc import Callable
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator

from sai.changes import CONCEPT_ACCEPTED, CONCEPT_CREATED, CONCEPT_REJECTED, CONCEPTS_MERGED, record_change
from sai.cognition.universe import UniverseRef
from sai.errors import PersistenceError
from sai.jsonl_store import append_jsonl_line, read_jsonl_safe
from sai.knowledge.concept_key import concept_key
from sai.models.secrets import scrub_secrets
from sai.paths import get_sai_root
from sai.vocabulary import (
    CANDIDATE_STATUS,
    CONFIRMED_STATUS,
    OBSERVED_STATUS,
    REJECTED_STATUS,
)


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


#: The origin of a concept the person made with 新增概念 or in the file-under picker.
PROPOSED_BY_PERSON = "EXPLICIT_USER_PROPOSAL"

#: Link types that say the same thing with the ends swapped.
EITHER_WAY = frozenset({"CONTRADICTS", "ANALOGOUS_TO", "RELATED_TO"})


def new_candidate_id() -> str:
    return f"cand_{uuid4().hex[:12]}"


class CandidateKind(str, Enum):
    CONCEPT = "CONCEPT"
    RELATION = "RELATION"
    EVIDENCE = "EVIDENCE"
    REINFORCEMENT = "REINFORCEMENT"
    GALAXY_PROMOTION = "GALAXY_PROMOTION"


# LIVING-001 §6: only low-risk kinds are created automatically. A galaxy
# promotion changes the shape of the universe, so a capability may propose
# it but it is not in this set.
AUTO_CREATABLE_KINDS = frozenset(
    {
        CandidateKind.CONCEPT,
        CandidateKind.RELATION,
        CandidateKind.EVIDENCE,
        CandidateKind.REINFORCEMENT,
    }
)

# KNOWLEDGE-GOV-001: a person may reword only user-facing text, within a
# length bound. Identity (payload ids, relation endpoints, stance, kind) is
# not editable: a different claim is a different candidate.
EDITABLE_FIELDS: dict[CandidateKind, dict[str, int]] = {
    CandidateKind.CONCEPT: {"canonical_name": 120, "description": 2000},
    CandidateKind.RELATION: {"notes": 1000},
    CandidateKind.EVIDENCE: {"summary": 2000},
}

ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    CANDIDATE_STATUS: frozenset({OBSERVED_STATUS, CONFIRMED_STATUS, REJECTED_STATUS}),
    OBSERVED_STATUS: frozenset({CONFIRMED_STATUS, REJECTED_STATUS}),
    CONFIRMED_STATUS: frozenset(),
    REJECTED_STATUS: frozenset(),
}


# Acquisition modes current-run research evidence may come from (research.py);
# CANDIDATE_RECALL is never one.
CLAIM_SOURCE_MODES = ("FRESH_FETCH", "SEARCH_DISCOVERY", "CACHE_REINCLUSION", "ATTACHMENT", "WORKSPACE_KNOWLEDGE")


def claim_text_key(text: Any) -> str:
    """What makes two wordings the same claim: case, width, spacing and
    punctuation do not; any other change is material."""
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", str(text or "")).casefold())


def _citation_count(candidate: KnowledgeCandidate) -> int:
    raw = (candidate.metadata or {}).get("citation_count")
    if isinstance(raw, int) and not isinstance(raw, bool):
        return raw
    return len(candidate.source_refs)


def _copy_placements(placements: Any, workspace_id: str, keep_id: str, drop_id: str) -> list[str]:
    copied: list[str] = []
    rows = placements.for_knowledge(workspace_id=workspace_id, knowledge_ref=drop_id)
    for row in rows:
        if getattr(row, "lifecycle", "") == REJECTED_STATUS:
            continue
        placed = placements.attach(
            workspace_id=workspace_id,
            knowledge_ref=keep_id,
            domain_ref=row.domain_ref,
            by="merge",
            reason=f"merged from {drop_id}",
        )
        copied.append(placed.id)
    return copied


class CandidateError(ValueError):
    """Raised when a candidate is malformed, misowned, or illegally transitioned."""


class RevisionConflict(CandidateError):
    """KNOWLEDGE-GOV-001: the person acted on a version that is no longer current."""

    def __init__(self, candidate_id: str, current_revision: int) -> None:
        super().__init__(f"{candidate_id} is at revision {current_revision}; reload before editing or confirming")
        self.current_revision = current_revision


REQUIRED_TEXT = frozenset({"canonical_name", "summary", "statement"})
EDITABLE_STATUSES = frozenset({CANDIDATE_STATUS, OBSERVED_STATUS})
_GROUNDING_KEYS = ("origin", "support", "locator", "source_authority", "representation")


class KnowledgeCandidate(BaseModel):
    """A proposed addition to a Personal Universe.

    `payload` holds the object itself, already validated against the
    Knowledge model for its kind (see capabilities.py), so an approved
    candidate can be promoted as is.
    """

    model_config = ConfigDict(extra="forbid")

    id: str = Field(default_factory=new_candidate_id)
    kind: CandidateKind
    owner: UniverseRef
    created_at: str = Field(default_factory=_utcnow)
    status: str = CANDIDATE_STATUS

    title: str
    payload: dict[str, Any] = Field(default_factory=dict)

    provenance: dict[str, Any] = Field(default_factory=dict)
    source_refs: list[str] = Field(default_factory=list)
    run_id: str | None = None
    confidence: float | None = None

    galaxy_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    schema_version: int | None = None

    @field_validator("title")
    @classmethod
    def _title_nonempty(cls, v: str) -> str:
        text = str(v or "").strip()
        if not text:
            raise ValueError("candidate title must be non-empty")
        return text

    @field_validator("confidence")
    @classmethod
    def _confidence_range(cls, v: float | None) -> float | None:
        if v is None:
            return v
        if not 0.0 <= float(v) <= 1.0:
            raise ValueError("confidence must be between 0 and 1 inclusive")
        return float(v)

    def to_safe_dict(self) -> dict[str, Any]:
        return scrub_secrets(self.model_dump(mode="json"))


def _with_sources(
    keep: KnowledgeCandidate, source_refs: list[str], snapshot: dict[str, Any] | None
) -> KnowledgeCandidate:
    """`keep` itself when nothing is new, so a caller can skip the write."""
    refs = list(dict.fromkeys([*keep.source_refs, *source_refs]))
    meta = dict(keep.metadata or {})
    later = list(meta.get("source_snapshots") or [])
    new_snapshot = bool(snapshot) and snapshot not in [(keep.provenance or {}).get("source_snapshot"), *later]
    if refs == list(keep.source_refs) and not new_snapshot:
        return keep
    if new_snapshot:
        meta["source_snapshots"] = [*later, snapshot]
    return keep.model_copy(update={"source_refs": refs, "metadata": meta})


def default_candidate_dir() -> Path:
    return get_sai_root() / "data" / "cognition"


class KnowledgeCandidateStore:
    """Append-only JSONL store.

    Persist before publishing to the in-memory index (AUDIT-CORR-001 F04). A
    malformed line is skipped, not fatal. A status change is a new row for the
    same id, never a rewrite of an old one.
    """

    def __init__(self, *, persist: bool = True, persist_dir: Path | None = None) -> None:
        self._lock = threading.Lock()
        self._write = threading.RLock()
        self._persist = persist
        self._persist_dir = persist_dir
        self._by_id: dict[str, KnowledgeCandidate] = {}
        self._order: list[str] = []
        self._load_stats = {"total_lines": 0, "valid_lines": 0, "skipped_lines": 0}
        #: Called after a rewrite that changes status or source_refs. Set by SaiCore. Must not block.
        self.on_change: Callable[[], None] | None = None
        if self._persist:
            self._load_existing()

    def _file(self) -> Path:
        path = self._persist_dir if self._persist_dir is not None else default_candidate_dir()
        path.mkdir(parents=True, exist_ok=True)
        return path / "candidates.jsonl"

    def _load_existing(self) -> None:
        rows, stats = read_jsonl_safe(self._file())
        parse_skipped = 0
        with self._lock:
            for row in rows:
                try:
                    cand = KnowledgeCandidate.model_validate(row)
                except Exception:
                    parse_skipped += 1
                    continue
                if cand.id not in self._by_id:
                    self._order.append(cand.id)
                self._by_id[cand.id] = cand
            self._load_stats = {
                "total_lines": stats["total_lines"],
                "valid_lines": stats["valid_lines"],
                "skipped_lines": stats["skipped_lines"] + parse_skipped,
            }

    def append(self, candidate: KnowledgeCandidate) -> KnowledgeCandidate:
        """TRACK-A A1: the check-then-write runs under `_write`, so two threads
        cannot interleave lines. A new run-derived candidate that repeats
        (owner, run_id, kind, title) of a stored one, such as a growth retry
        after a partial pass, returns that row instead of a duplicate. A
        re-append of an existing id (status, revision) is never deduplicated."""
        with self._write:
            if candidate.run_id:
                same = self._find_same_run_candidate(candidate)
                if same is not None:
                    return same
            if candidate.id not in self._by_id:
                blocked = self._rejected_repeat(candidate)
                if blocked is not None:
                    raise CandidateError("a rejected label is not formed again")
                hit = self._synonym_hit(candidate)
                if hit is not None:
                    if hit.status == CONFIRMED_STATUS:
                        snapshot = (candidate.provenance or {}).get("source_snapshot")
                        return self.add_sources(hit.id, candidate.source_refs, snapshot) or hit
                    candidate = self._reinforced(hit, candidate)
            is_new_concept = candidate.kind is CandidateKind.CONCEPT and candidate.id not in self._by_id
            self._write_row(candidate)
            if is_new_concept and self._persist:
                record_change(
                    CONCEPT_CREATED, subject_kind="concept", subject_id=candidate.id,
                    summary=f"New concept: {candidate.title}", refs=list(candidate.source_refs),
                    tenant_id=candidate.owner.workspace_id,
                )
        return candidate

    def _write_row(self, candidate: KnowledgeCandidate) -> None:
        if self._persist:
            try:
                line = json.dumps(candidate.to_safe_dict(), ensure_ascii=False, default=str)
                append_jsonl_line(self._file(), line)
            except Exception as exc:
                raise PersistenceError(
                    subsystem="knowledge_candidate_store",
                    operation="append",
                    path_category="cognition_candidates",
                    cause=exc,
                ) from exc
        with self._lock:
            before = self._by_id.get(candidate.id)
            if candidate.id not in self._by_id:
                self._order.append(candidate.id)
            self._by_id[candidate.id] = candidate
        if self.on_change is not None and before is not None and (
                before.status != candidate.status or list(before.source_refs) != list(candidate.source_refs)):
            try:
                self.on_change()
            except Exception:
                logging.getLogger(__name__).exception("concept store listener")

    def _rejected_repeat(self, candidate: KnowledgeCandidate) -> KnowledgeCandidate | None:
        """A rejected concept of the same key, or a rejected link of the same type between the same two ends.
        The order of the ends counts, except for EITHER_WAY."""
        with self._lock:
            rows = list(self._by_id.values())
        for other in rows:
            if other.status != REJECTED_STATUS or not other.owner.matches(candidate.owner):
                continue
            if candidate.kind is CandidateKind.CONCEPT and other.kind is CandidateKind.CONCEPT:
                key = concept_key(candidate.title)
                names = [other.title, *((other.payload or {}).get("aliases") or [])]
                if key and any(concept_key(name) == key for name in names):
                    return other
            if candidate.kind is CandidateKind.RELATION and other.kind is CandidateKind.RELATION:
                same = self._link_identity(candidate.owner)

                def link(payload: dict[str, Any], same: dict[str, str] = same) -> tuple[list[str], str]:
                    refs = (str(payload.get(key) or "") for key in ("source_ref", "target_ref"))
                    ends, relation = [same.get(ref, ref) for ref in refs], str(payload.get("relation_type") or "")
                    return sorted(ends) if relation in EITHER_WAY else ends, relation

                if link(candidate.payload or {}) == link(other.payload or {}):
                    return other
        return None

    def _link_identity(self, owner: UniverseRef) -> dict[str, str]:
        """Map a candidate store id to its payload id, the same way a growth pass does."""
        with self._lock:
            rows = list(self._by_id.values())
        return {
            cand.id: str(cand.payload["id"])
            for cand in rows
            if cand.owner.matches(owner) and (cand.payload or {}).get("id")
        }

    def _synonym_hit(self, candidate: KnowledgeCandidate) -> KnowledgeCandidate | None:
        if candidate.kind is not CandidateKind.CONCEPT:
            return None
        key = concept_key(candidate.title)
        if not key:
            return None
        with self._lock:
            for other in self._by_id.values():
                if other.id == candidate.id or other.kind is not CandidateKind.CONCEPT:
                    continue
                if other.status == REJECTED_STATUS or (other.metadata or {}).get("merged_into"):
                    continue
                if not other.owner.matches(candidate.owner):
                    continue
                names = [other.title, *((other.payload or {}).get("aliases") or [])]
                if not any(concept_key(name) == key for name in names):
                    continue
                # Owner 2026-10-27: the same key reinforces across runs,
                # whatever the wording.
                return other
        return None

    def add_sources(
        self, candidate_id: str, source_refs: list[str], source_snapshot: dict[str, Any] | None = None
    ) -> KnowledgeCandidate | None:
        """Record more files that ground a stored candidate, or the concept it was merged into.
        Writes a row only when one is new."""
        with self._write:
            current = self.resolve(candidate_id)
            if current is None or current.status == REJECTED_STATUS:
                return None
            merged = _with_sources(current, source_refs, source_snapshot)
            if merged is not current:
                self._write_row(merged)
            return merged

    def proposed_again(self, candidate_id: str, name: str) -> None:
        """The person proposed a concept that is stored already. One row, once, with the name they typed; nothing when
        the concept is their own proposal."""
        with self._write:
            row = self.resolve(candidate_id)
            if row is None or (row.provenance or {}).get("origin") == PROPOSED_BY_PERSON:
                return
            if "user_proposed" not in row.metadata:
                said = {"v": 1, "name": name, "at": _utcnow()}
                self._write_row(row.model_copy(update={"metadata": {**row.metadata, "user_proposed": said}}))

    def _reinforced(self, keep: KnowledgeCandidate, incoming: KnowledgeCandidate) -> KnowledgeCandidate:
        keep = _with_sources(keep, incoming.source_refs, (incoming.provenance or {}).get("source_snapshot"))
        payload = dict(keep.payload or {})
        aliases = [str(a) for a in (payload.get("aliases") or []) if str(a).strip()]
        extra = ((incoming.payload or {}).get("aliases") or [])
        for name in [*extra, incoming.title]:
            text = str(name or "").strip()
            if text and text != keep.title and text not in aliases:
                aliases.append(text)
        payload["aliases"] = aliases
        meta = dict(keep.metadata or {})
        meta["synonym_hits"] = int(meta.get("synonym_hits") or 0) + 1
        meta["synonym_key"] = concept_key(keep.title)
        return keep.model_copy(update={"payload": payload, "metadata": meta})

    def merge(
        self,
        keep_id: str,
        drop_ids: list[str],
        *,
        placements: Any = None,
        workspace_id: str = "",
    ) -> dict[str, Any]:
        """Explicit merge of concepts that already split. Not automatic.

        Drop's aliases, source refs and citation count fold into keep. A new
        row on the dropped id points later lookups at keep. Placements are
        copied onto keep when a placement store is passed.

        All or nothing: every id is checked before the first write, and when a
        write or a placement copy fails, the rows already written are appended
        again as they were. attach() finds a placement by concept and domain,
        so a retry lands on the placements a failed merge already copied.
        """
        if not keep_id or not drop_ids:
            raise ValueError("keep and drop are required")
        if keep_id in drop_ids:
            raise ValueError("a concept cannot merge into itself")
        if len(set(drop_ids)) != len(drop_ids):
            raise ValueError("drop lists the same concept twice")
        with self._write:
            keep = self.get(keep_id)
            if keep is None or (keep.metadata or {}).get("merged_into"):
                raise KeyError(keep_id)
            if keep.kind is not CandidateKind.CONCEPT:
                raise ValueError("only concepts merge")
            drops: list[KnowledgeCandidate] = []
            for drop_id in drop_ids:
                found = self.get(drop_id)
                if found is None or (found.metadata or {}).get("merged_into"):
                    raise KeyError(drop_id)
                if found.kind is not CandidateKind.CONCEPT or not found.owner.matches(keep.owner):
                    raise ValueError("drop is not a concept in the same universe")
                drops.append(found)
            refs = list(keep.source_refs)
            payload = dict(keep.payload or {})
            aliases = [str(a) for a in (payload.get("aliases") or []) if str(a).strip()]
            citations = _citation_count(keep)
            for drop in drops:
                citations += _citation_count(drop)
                refs = list(dict.fromkeys([*refs, *drop.source_refs]))
                extra = ((drop.payload or {}).get("aliases") or [])
                for name in [*extra, drop.title]:
                    text = str(name or "").strip()
                    if text and text != keep.title and text not in aliases:
                        aliases.append(text)
            payload["aliases"] = aliases
            keep_meta = dict(keep.metadata or {})
            keep_meta["citation_count"] = citations
            updated = keep.model_copy(update={"source_refs": refs, "payload": payload, "metadata": keep_meta})
            copied: list[str] = []
            started: list[KnowledgeCandidate] = []
            try:
                started.append(keep)
                self._write_row(updated)
                for drop in drops:
                    started.append(drop)
                    self._write_row(
                        drop.model_copy(update={"metadata": {**(drop.metadata or {}), "merged_into": keep_id}})
                    )
                if placements is not None:
                    for drop in drops:
                        copied.extend(
                            _copy_placements(placements, workspace_id or keep.owner.workspace_id, keep_id, drop.id)
                        )
            except Exception:
                for original in started:
                    try:
                        self._write_row(original)
                    except Exception:
                        logging.getLogger(__name__).exception(
                            "merge failed and %s could not be put back; it may show a merge the others lack",
                            original.id,
                        )
                raise
        if self._persist:
            record_change(
                CONCEPTS_MERGED, subject_kind="concept", subject_id=keep_id,
                summary=f"Merged {len(drop_ids)} concept(s) into {keep_id}", refs=list(drop_ids),
                tenant_id=workspace_id or keep.owner.workspace_id,
            )
        return {
            "keep": keep_id,
            "drop": list(drop_ids),
            "citation_count": citations,
            "aliases": aliases,
            "source_refs": refs,
            "placement_ids": copied,
        }

    def resolve(self, candidate_id: str) -> KnowledgeCandidate | None:
        """Follow merged_into. A dropped id answers as the concept it was merged into."""
        seen: set[str] = set()
        current = self.get(candidate_id)
        while current is not None:
            nxt = str((current.metadata or {}).get("merged_into") or "")
            if not nxt or nxt in seen:
                return current
            seen.add(current.id)
            current = self.get(nxt)
        return None

    def _find_same_run_candidate(self, candidate: KnowledgeCandidate) -> KnowledgeCandidate | None:
        concept = candidate.kind is CandidateKind.CONCEPT
        key = claim_text_key(candidate.title)
        name = concept_key(candidate.title) if concept else ""
        with self._lock:
            if candidate.id in self._by_id:
                return None
            for other in self._by_id.values():
                if (
                    other.kind == candidate.kind
                    and other.run_id == candidate.run_id
                    and other.owner.matches(candidate.owner)
                    and other.status != REJECTED_STATUS
                    and claim_text_key(other.title) == key
                    # The claim key drops symbols, so C, C++ and C# share one.
                    and (not concept or concept_key(other.title) == name)
                    and other.payload.get("target_ref") == candidate.payload.get("target_ref")
                    and other.payload.get("source_ref") == candidate.payload.get("source_ref")
                ):
                    return other
        return None

    def get(self, candidate_id: str) -> KnowledgeCandidate | None:
        with self._lock:
            return self._by_id.get(candidate_id)

    def list(
        self,
        *,
        owner: UniverseRef | None = None,
        kind: CandidateKind | None = None,
        status: str | None = None,
        since: str | None = None,
        limit: int = 200,
    ) -> list[KnowledgeCandidate]:
        """Newest first. `owner` filters on the full triple, never on
        workspace alone."""
        with self._lock:
            items = [self._by_id[i] for i in reversed(self._order)]
        if owner is not None:
            items = [c for c in items if c.owner.matches(owner)]
        if kind is not None:
            items = [c for c in items if c.kind == kind]
        if status is not None:
            items = [c for c in items if c.status == status]
        if since is not None:
            items = [c for c in items if c.created_at >= since]
        return items[:limit]

    def set_status(
        self,
        candidate_id: str,
        new_status: str,
        *,
        extra_metadata: dict[str, Any] | None = None,
        expected_revision: int | None = None,
    ) -> KnowledgeCandidate:
        """Governed transition. Appends ONE new row; never rewrites history.

        Status and attribution land in the same row, so no row shows a
        candidate confirmed by nobody.
        """
        with self._write:
            current = self.get(candidate_id)
            if current is None:
                raise CandidateError(f"unknown candidate: {candidate_id}")
            if expected_revision is not None and expected_revision != revision_of(current):
                raise RevisionConflict(candidate_id, revision_of(current))
            allowed = ALLOWED_TRANSITIONS.get(current.status, frozenset())
            if new_status not in allowed:
                raise CandidateError(
                    f"illegal transition {current.status} -> {new_status} "
                    f"for {candidate_id} (allowed: {sorted(allowed) or 'none — terminal'})"
                )
            update: dict[str, Any] = {"status": new_status}
            if extra_metadata:
                update["metadata"] = {**dict(current.metadata), **extra_metadata}
            saved = self.append(current.model_copy(update=update))
            decided = {CONFIRMED_STATUS: (CONCEPT_ACCEPTED, "Accepted"), REJECTED_STATUS: (CONCEPT_REJECTED, "Rejected")}.get(new_status)
            if decided and self._persist and saved.kind is CandidateKind.CONCEPT:
                record_change(
                    decided[0], subject_kind="concept", subject_id=saved.id,
                    summary=f"{decided[1]} concept: {saved.title}", refs=list(saved.source_refs),
                    tenant_id=saved.owner.workspace_id,
                )
            return saved

    def revise(
        self,
        candidate_id: str,
        fields: dict[str, Any],
        *,
        expected_revision: int,
        revised_by: str,
    ) -> tuple[KnowledgeCandidate, bool]:
        """KNOWLEDGE-GOV-001. One new row with the reworded text, or none.

        Returns (candidate, changed). Never changes status. A retried send of
        the edit that already landed returns it unchanged instead of a
        conflict; any other stale `expected_revision` is a RevisionConflict.
        """
        with self._write:
            current = self.get(candidate_id)
            if current is None:
                raise CandidateError(f"unknown candidate: {candidate_id}")
            if current.status not in EDITABLE_STATUSES:
                raise CandidateError(f"{candidate_id} is {current.status}; only an undecided candidate can be edited")
            clean = _clean_edit(current.kind, fields)
            rev = revision_of(current)
            revisions = list(current.metadata.get("revisions") or [])
            now = {k: current.payload.get(k) for k in clean}
            if expected_revision != rev:
                last = revisions[-1] if revisions else None
                replay = (last is not None and expected_revision == rev - 1 and last.get("by") == revised_by
                          and all(now[k] == v for k, v in clean.items()))
                if replay:
                    return current, False
                raise RevisionConflict(candidate_id, rev)
            changed = {k: v for k, v in clean.items() if now[k] != v}
            if not changed:
                return current, False

            payload = {**current.payload, **changed}
            if current.kind is CandidateKind.CONCEPT:
                from sai.knowledge.models import Concept

                payload = Concept.model_validate(payload).model_dump(mode="json")
            title = current.title
            if "canonical_name" in changed:
                title = str(changed["canonical_name"])
            elif "summary" in changed:
                title = str(changed["summary"])[:80]
            elif "statement" in changed:
                title = str(changed["statement"])

            provenance = dict(current.provenance)
            grounding = "UNCHANGED"
            material = True
            if provenance.get("origin") == "SOURCE_GROUNDED":
                provenance["revised_from"] = {k: provenance[k] for k in _GROUNDING_KEYS if provenance.get(k) is not None}
                provenance.update(origin="USER_STATEMENT", support=None, locator=None,
                                  source_authority=None, representation=None)
                grounding = "SUPERSEDED"
            entry = {
                "revision": rev + 1,
                "by": revised_by,
                "at": _utcnow(),
                "before": {k: now[k] for k in changed},
                "after": changed,
                "grounding": grounding,
            }
            metadata = {**current.metadata, "revision": rev + 1, "revisions": revisions + [entry], "user_edited": True}
            updated = current.model_copy(
                update={"title": title, "payload": payload, "provenance": provenance, "metadata": metadata}
            )
            return self.append(KnowledgeCandidate.model_validate(updated.model_dump())), True

    def stats(self) -> dict[str, Any]:
        with self._lock:
            return {
                "persistent": self._persist,
                "candidates": len(self._by_id),
                **self._load_stats,
            }


_CONVERSATION_RUN = re.compile(r"^run_[0-9a-f]{12}$")


def grounding_status(candidate: Any) -> str | None:
    """LIVING-004R / OQ-026 (I4): how a SOURCE_GROUNDED item's grounding stands,
    derived at read time, never written back.

    QUOTE_CHECKED     a verbatim quote was checked against acquired material
                      (KNOWLEDGE-TRUST-002 sets `support` only then)
    ACTIVATED_SOURCE  grown from a source a person imported and activated
    UNVERIFIED        conversation-derived with no checked quote, the items
                      admitted before KNOWLEDGE-TRUST-002: 「來源尚未核驗」
    None              not a SOURCE_GROUNDED item
    """
    if isinstance(candidate, KnowledgeCandidate):
        prov, run_id = candidate.provenance or {}, candidate.run_id
    else:
        prov = dict((candidate or {}).get("provenance") or {})
        run_id = (candidate or {}).get("run_id")
    if prov.get("origin") != "SOURCE_GROUNDED":
        return None
    if prov.get("support"):
        return "QUOTE_CHECKED"
    # Before KNOWLEDGE-TRUST-002 a Read-Now turn attached a link ref
    # (youtube:..., web:...) without a checked quote. Activated-source growth
    # runs under an ingestion run id, never a conversation run id.
    if _CONVERSATION_RUN.match(str(prov.get("run_id") or run_id or "")):
        return "UNVERIFIED"
    return "ACTIVATED_SOURCE"


def revision_of(candidate: KnowledgeCandidate) -> int:
    return int(candidate.metadata.get("revision") or 0)


def _clean_edit(kind: CandidateKind, fields: Any) -> dict[str, str | None]:
    limits = EDITABLE_FIELDS.get(kind)
    if not limits:
        raise CandidateError(f"a {kind.value} candidate has no editable text")
    if not isinstance(fields, dict) or not fields:
        raise CandidateError("fields must name at least one editable field")
    out: dict[str, str | None] = {}
    for key, value in fields.items():
        if key not in limits:
            raise CandidateError(f"{key} is not editable for {kind.value} (editable: {', '.join(sorted(limits))})")
        if value is not None and not isinstance(value, str):
            raise CandidateError(f"{key} must be text")
        text = (value or "").strip()
        if len(text) > limits[key]:
            raise CandidateError(f"{key} is longer than {limits[key]} characters")
        if key in REQUIRED_TEXT and not text:
            raise CandidateError(f"{key} must not be empty")
        out[key] = text or None
    return out


def revise_candidate(
    store: KnowledgeCandidateStore,
    candidate_id: str,
    *,
    fields: dict[str, Any],
    expected_revision: int,
    revised_by: str,
) -> tuple[KnowledgeCandidate, bool]:
    """Human rewording before a decision, the same governance seam as
    approve_candidate (a module function the CognitivePlane cannot reach), and
    never a decision itself: the status stays CANDIDATE/OBSERVED."""
    who = str(revised_by or "").strip()
    if not who:
        raise CandidateError("an edit requires revised_by")
    if isinstance(expected_revision, bool) or not isinstance(expected_revision, int):
        raise CandidateError("expected_revision must be the revision the person was looking at")
    return store.revise(candidate_id, fields, expected_revision=expected_revision, revised_by=who)


def approve_candidate(
    store: KnowledgeCandidateStore,
    candidate_id: str,
    *,
    approved_by: str,
    expected_revision: int | None = None,
) -> KnowledgeCandidate:
    """Human approval. Deliberately a module function, not a plane method.

    `CognitivePlane` does not expose this and cannot reach it: the capability
    registry is built from the plane's own bound methods, so a capability
    name that resolves to this function does not exist. That is the structural
    half of "Galaxy promotion cannot occur without governed approval". The
    other half is that this requires `approved_by`, which only a caller acting
    for a person can supply.
    """
    who = str(approved_by or "").strip()
    if not who:
        raise CandidateError("approval requires approved_by — an unattributed approval is not one")
    return store.set_status(
        candidate_id,
        CONFIRMED_STATUS,
        extra_metadata={"approved_by": who, "approved_at": _utcnow()},
        expected_revision=expected_revision,
    )


def reject_candidate(
    store: KnowledgeCandidateStore, candidate_id: str, *, rejected_by: str, reason: str = ""
) -> KnowledgeCandidate:
    """Human rejection, the same governance seam as approve_candidate."""
    who = str(rejected_by or "").strip()
    if not who:
        raise CandidateError("rejection requires rejected_by")
    return store.set_status(
        candidate_id,
        REJECTED_STATUS,
        extra_metadata={
            "rejected_by": who,
            "rejected_at": _utcnow(),
            "rejection_reason": str(reason or ""),
        },
    )
