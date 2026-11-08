"""Knowledge Candidates — what Sai may create, and what that does not mean.

A node appearing in the Universe does not mean Sai believes it is true. The
existing Learned Experience pipeline already draws that line (a second
similar CASE produces a Pattern *Candidate*, never a confirmed Pattern), and
this module extends the same discipline to the Knowledge Universe:

    VISIBLE   != TRUE
    CREATED   != VERIFIED
    CANDIDATE != PRINCIPLE

Candidates are kept OUT of the activated KnowledgeBundle store on purpose.
An activated bundle is material a human deliberately imported and promoted;
mixing machine proposals into it would make "what did I actually add?"
unanswerable, and would put automatic writes on the same path as the
carefully ordered activation in workspace_store.promote_bundle.

So this is a separate append-only log. Promotion from candidate to activated
knowledge is a governed, human-initiated step, and no function in this module
performs it.

STATUS VOCABULARY
-----------------
Reused verbatim from sai.vocabulary — the same names Learned Experience
uses —
CANDIDATE / OBSERVED / CONFIRMED / REJECTED already mean exactly the right
things, and a second competing vocabulary for the same idea is how two parts
of one system end up disagreeing about what "confirmed" is.
"""

from __future__ import annotations

import json
import re
import threading
import unicodedata
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Literal, Optional, Union
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from sai.changes import CONCEPT_ACCEPTED, CONCEPT_CREATED, CONCEPT_REJECTED, CONCEPTS_MERGED, record_change
from sai.cognition.universe import UniverseRef
from sai.errors import PersistenceError
from sai.knowledge.concept_key import concept_key
from sai.jsonl_store import append_jsonl_line, read_jsonl_safe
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


def new_candidate_id() -> str:
    return f"cand_{uuid4().hex[:12]}"


class CandidateKind(str, Enum):
    """What kind of cognitive object is being proposed.

    GALAXY_PROMOTION is here rather than in its own store because a galaxy
    proposal is the same shape as every other candidate — a proposed change
    to the universe, with provenance, awaiting a human — and giving it a
    parallel store would duplicate the approval path that must stay singular.
    """

    CONCEPT = "CONCEPT"
    RELATION = "RELATION"
    EVIDENCE = "EVIDENCE"
    # "seen again" — no epistemic claim of its own, so it is not EVIDENCE.
    REINFORCEMENT = "REINFORCEMENT"
    GALAXY_PROMOTION = "GALAXY_PROMOTION"
    # LIVING-004D / OQ-028: a research claim the person chose to keep. Only a
    # person's explicit action creates one (never the model, never research
    # completion); confirming it means the person adopted it, not verification.
    CLAIM = "CLAIM"


# Automatic creation is allowed only for low-risk cognitive objects
# (LIVING-001 §6). A galaxy promotion changes the shape of the universe, so
# it may be *proposed* by a capability but is not in this set.
AUTO_CREATABLE_KINDS = frozenset(
    {
        CandidateKind.CONCEPT,
        CandidateKind.RELATION,
        CandidateKind.EVIDENCE,
        CandidateKind.REINFORCEMENT,
    }
)

EDITABLE_FIELDS: dict[CandidateKind, dict[str, int]] = {
    CandidateKind.CONCEPT: {"canonical_name": 120, "description": 2000},
    CandidateKind.RELATION: {"notes": 1000},
    CandidateKind.EVIDENCE: {"summary": 2000},
    CandidateKind.CLAIM: {"statement": 300},
}

# Which end states a candidate may reach, and from where. CANDIDATE is the
# only legal start; a confirmed or rejected candidate is final, because
# re-opening a decision a human made is a governance change, not a write.
ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    CANDIDATE_STATUS: frozenset({OBSERVED_STATUS, CONFIRMED_STATUS, REJECTED_STATUS}),
    OBSERVED_STATUS: frozenset({CONFIRMED_STATUS, REJECTED_STATUS}),
    CONFIRMED_STATUS: frozenset(),
    REJECTED_STATUS: frozenset(),
}


# LIVING-004D / OQ-028 (ADR-057): the CLAIM payload contract, versioned. Legacy
# kinds carry no schema_version (None); a CLAIM row must carry this one, and a
# row that does not validate is skipped on load (fail closed), never repaired.
CLAIM_SCHEMA_VERSION = 1
# Current-run acquisition modes a claim's evidence may come from (research.py).
# CANDIDATE_RECALL / historical references are never current-run evidence.
CLAIM_SOURCE_MODES = ("FRESH_FETCH", "SEARCH_DISCOVERY", "CACHE_REINCLUSION", "ATTACHMENT", "WORKSPACE_KNOWLEDGE")


class ClaimSource(BaseModel):
    """One immutable, finalized current-run source ref, copied from the run record."""

    model_config = ConfigDict(extra="forbid")

    cite_id: str
    source_ref: Optional[str] = None
    content_hash: Optional[str] = None
    url: Optional[str] = None
    host: Optional[str] = None
    acquisition_mode: Literal[CLAIM_SOURCE_MODES]  # type: ignore[valid-type]
    fetched_at: Optional[str] = None
    included_at: str

    @model_validator(mode="after")
    def _has_identity(self) -> "ClaimSource":
        if not (self.source_ref or self.content_hash):
            raise ValueError("a claim source needs a source_ref or content_hash")
        return self


class ClaimConsent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # the per-run search consent receipt only when a search was actually sent
    search: Union[Literal["NOT_APPLICABLE"], dict[str, Any]]
    # search consent is never Knowledge write consent: this is the person's click
    knowledge_write: Literal["EXPLICIT_USER_PROPOSAL"]


class ClaimReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["EXPLICIT_USER_PROPOSAL"]
    actor: str = Field(min_length=1)  # server-assigned, never a client assertion
    actor_basis: str = Field(min_length=1)
    at: str = Field(min_length=1)
    idempotency_key: str = Field(min_length=64, max_length=64)


class ClaimPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    statement: str = Field(min_length=1, max_length=300)
    original_claim: str = Field(min_length=1)
    research_run_id: str = Field(pattern=r"^rr_[0-9a-f]{12}$")
    claim_index: int = Field(ge=0)
    evidence_status: str = Field(min_length=1)
    # CURRENT_WORDING: the evidence was assessed for this wording.
    # ORIGINAL_CLAIM_ONLY: materially reworded — evidence is the original's history.
    evidence_scope: Literal["CURRENT_WORDING", "ORIGINAL_CLAIM_ONLY"]
    sources: list[ClaimSource] = Field(min_length=1)
    supporting: list[dict[str, Any]] = Field(min_length=1)
    challenging: list[dict[str, Any]] = Field(default_factory=list)
    context: list[dict[str, Any]] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    unresolved: list[str] = Field(default_factory=list)
    relation_origin: Literal["MODEL_DERIVED"]
    external_verification: Literal["NOT_PERFORMED"]
    confirmation_means: Literal["USER_ADOPTION"]
    consent: ClaimConsent
    proposal_receipt: ClaimReceipt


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
    """Copy each live placement of drop onto keep. The old row stays."""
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


def _check_claim(candidate: "KnowledgeCandidate") -> None:
    if candidate.schema_version != CLAIM_SCHEMA_VERSION:
        raise ValueError(f"a CLAIM candidate needs schema_version {CLAIM_SCHEMA_VERSION}")
    pay = ClaimPayload.model_validate(candidate.payload)
    prov = candidate.provenance or {}
    if prov.get("research_run_id") != pay.research_run_id:
        raise ValueError("CLAIM provenance must name its research run")
    origin = prov.get("origin")
    if origin == "SOURCE_GROUNDED":
        if not prov.get("support") or pay.evidence_scope != "CURRENT_WORDING":
            raise ValueError("a SOURCE_GROUNDED CLAIM needs its checked quote")
    elif origin == "USER_STATEMENT":
        if not prov.get("revised_from") or prov.get("support"):
            raise ValueError("a reworded CLAIM keeps its old quote only as revised_from")
    else:
        raise ValueError("CLAIM provenance must be SOURCE_GROUNDED or USER_STATEMENT")


class CandidateError(ValueError):
    """Raised when a candidate is malformed, misowned, or illegally transitioned."""


class RevisionConflict(CandidateError):
    """KNOWLEDGE-GOV-001: the person acted on a version that is no longer current."""

    def __init__(self, candidate_id: str, current_revision: int) -> None:
        super().__init__(f"{candidate_id} is at revision {current_revision}; reload before editing or confirming")
        self.current_revision = current_revision


# KNOWLEDGE-GOV-001: what a person may reword before confirming — user-facing
# text only, with a length bound. Identity (payload ids, relation endpoints,
# stance, kind) is not editable: a different claim is a different candidate.
REQUIRED_TEXT = frozenset({"canonical_name", "summary", "statement"})
EDITABLE_STATUSES = frozenset({CANDIDATE_STATUS, OBSERVED_STATUS})
# The support a SOURCE_GROUNDED item carried. Reworded text no longer has it.
_GROUNDING_KEYS = ("origin", "support", "locator", "source_authority", "representation")


class KnowledgeCandidate(BaseModel):
    """A proposed addition to a Personal Universe.

    `payload` holds the object itself, already validated against the real
    Knowledge model for its kind (see capabilities.py) — so a candidate that
    a human approves can be promoted without a second round of guessing what
    the fields meant.
    """

    model_config = ConfigDict(extra="forbid")

    id: str = Field(default_factory=new_candidate_id)
    kind: CandidateKind
    owner: UniverseRef
    created_at: str = Field(default_factory=_utcnow)
    status: str = CANDIDATE_STATUS

    title: str
    payload: dict[str, Any] = Field(default_factory=dict)

    # Where this came from. Required — see capabilities.py; a candidate whose
    # origin is unknown cannot be judged, only believed.
    provenance: dict[str, Any] = Field(default_factory=dict)
    source_refs: list[str] = Field(default_factory=list)
    run_id: Optional[str] = None
    confidence: Optional[float] = None

    galaxy_id: Optional[str] = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    # OQ-028: additive and optional — legacy rows have none; CLAIM requires it.
    schema_version: Optional[int] = None

    @model_validator(mode="after")
    def _kind_contract(self) -> "KnowledgeCandidate":
        if self.kind is CandidateKind.CLAIM:
            _check_claim(self)
        return self

    @field_validator("title")
    @classmethod
    def _title_nonempty(cls, v: str) -> str:
        text = str(v or "").strip()
        if not text:
            raise ValueError("candidate title must be non-empty")
        return text

    @field_validator("confidence")
    @classmethod
    def _confidence_range(cls, v: Optional[float]) -> Optional[float]:
        if v is None:
            return v
        if not 0.0 <= float(v) <= 1.0:
            raise ValueError("confidence must be between 0 and 1 inclusive")
        return float(v)

    def to_safe_dict(self) -> dict[str, Any]:
        return scrub_secrets(self.model_dump(mode="json"))


def default_candidate_dir() -> Path:
    return get_sai_root() / "data" / "cognition"


class KnowledgeCandidateStore:
    """Append-only JSONL store, same discipline as MemoryStore.

    Persist before publishing to the in-memory index (AUDIT-CORR-001 F04), a
    malformed line is skipped rather than fatal, and a status change is a new
    row for the same id rather than a rewrite of an old one.
    """

    def __init__(self, *, persist: bool = True, persist_dir: Optional[Path] = None) -> None:
        self._lock = threading.Lock()
        # Check-then-append for governed writes (status, revision): two people
        # (or two tabs) must not both act on the same version.
        self._write = threading.RLock()
        self._persist = persist
        self._persist_dir = persist_dir
        self._by_id: dict[str, KnowledgeCandidate] = {}
        self._order: list[str] = []
        self._load_stats = {"total_lines": 0, "valid_lines": 0, "skipped_lines": 0}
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
                except Exception:  # noqa: BLE001 — one odd row must not break startup
                    parse_skipped += 1
                    continue
                if cand.id not in self._by_id:
                    self._order.append(cand.id)
                self._by_id[cand.id] = cand  # last write for an id wins on replay
            self._load_stats = {
                "total_lines": stats["total_lines"],
                "valid_lines": stats["valid_lines"],
                "skipped_lines": stats["skipped_lines"] + parse_skipped,
            }

    def append(self, candidate: KnowledgeCandidate) -> KnowledgeCandidate:
        """TRACK-A A1: the whole check-then-write runs under `_write`, so two
        threads cannot interleave lines, and a NEW run-derived candidate that
        repeats (owner, run_id, kind, title) of one already stored — a growth
        retry after a partial pass — returns that row instead of a duplicate.
        A re-append of an existing id (status, revision) is never deduplicated;
        CLAIM keeps its own idempotency key (GrowthService.claim_key)."""
        with self._write:
            if candidate.kind is not CandidateKind.CLAIM and candidate.run_id:
                same = self._find_same_run_candidate(candidate)
                if same is not None:
                    return same
            # A brand-new concept whose wording is the same concept as one
            # already stored reinforces that row. A rewrite of an id that is
            # already here (status, revision) is not a new concept.
            if candidate.id not in self._by_id:
                hit = self._synonym_hit(candidate)
                if hit is not None:
                    # A confirmed concept is only deduped. Folding the page's
                    # alias and source ref in would widen it without the Owner.
                    if hit.status == CONFIRMED_STATUS:
                        return hit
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
            except Exception as exc:  # noqa: BLE001
                raise PersistenceError(
                    subsystem="knowledge_candidate_store",
                    operation="append",
                    path_category="cognition_candidates",
                    cause=exc,
                ) from exc
        with self._lock:
            if candidate.id not in self._by_id:
                self._order.append(candidate.id)
            self._by_id[candidate.id] = candidate

    def _synonym_hit(self, candidate: KnowledgeCandidate) -> Optional[KnowledgeCandidate]:
        """An existing concept with the same key, in the same universe."""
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
                # Owner 2026-10-27: the same key reinforces the existing
                # candidate across runs, whether or not the wording matches.
                # Same-run retries still return early from _find_same_run_candidate.
                return other
        return None

    def _reinforced(self, keep: KnowledgeCandidate, incoming: KnowledgeCandidate) -> KnowledgeCandidate:
        """Fold a new wording into the concept that already carries this key."""
        refs = list(dict.fromkeys([*keep.source_refs, *incoming.source_refs]))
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
        return keep.model_copy(update={"source_refs": refs, "payload": payload, "metadata": meta})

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

        All or nothing: every id is checked before the first write. Keep is
        written before the drops, so a write that fails part way leaves the
        drops live (still listed, still mergeable) and never a drop that
        points at a keep without its provenance.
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
            drops = [self.get(drop_id) for drop_id in drop_ids]
            for drop_id, drop in zip(drop_ids, drops):
                if drop is None or (drop.metadata or {}).get("merged_into"):
                    raise KeyError(drop_id)
                if drop.kind is not CandidateKind.CONCEPT or not drop.owner.matches(keep.owner):
                    raise ValueError("drop is not a concept in the same universe")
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
            self._write_row(updated)
            copied: list[str] = []
            for drop in drops:
                meta = dict(drop.metadata or {})
                meta["merged_into"] = keep_id
                self._write_row(drop.model_copy(update={"metadata": meta}))
                if placements is not None:
                    copied.extend(_copy_placements(placements, workspace_id or keep.owner.workspace_id, keep_id, drop.id))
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

    def resolve(self, candidate_id: str) -> Optional[KnowledgeCandidate]:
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

    def _find_same_run_candidate(self, candidate: KnowledgeCandidate) -> Optional[KnowledgeCandidate]:
        key = claim_text_key(candidate.title)
        with self._lock:
            if candidate.id in self._by_id:
                return None
            for other in self._by_id.values():
                if (
                    other.kind == candidate.kind
                    and other.run_id == candidate.run_id
                    and other.owner.matches(candidate.owner)
                    and claim_text_key(other.title) == key
                    # an EVIDENCE title is text[:80]: the same wording about two
                    # targets is two items (likewise a relation's endpoints)
                    and other.payload.get("target_ref") == candidate.payload.get("target_ref")
                    and other.payload.get("source_ref") == candidate.payload.get("source_ref")
                ):
                    return other
        return None

    def get(self, candidate_id: str) -> Optional[KnowledgeCandidate]:
        with self._lock:
            return self._by_id.get(candidate_id)

    def list(
        self,
        *,
        owner: Optional[UniverseRef] = None,
        kind: Optional[CandidateKind] = None,
        status: Optional[str] = None,
        since: Optional[str] = None,
        limit: int = 200,
    ) -> list[KnowledgeCandidate]:
        """Newest first. `owner` filters on the full triple, never on
        workspace alone — a partial ownership filter is how one universe's
        candidates leak into another's view."""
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
        extra_metadata: Optional[dict[str, Any]] = None,
        expected_revision: Optional[int] = None,
    ) -> KnowledgeCandidate:
        """Governed transition. Appends ONE new row; never rewrites history.

        Status and attribution move together: an approval recorded as two
        rows has a moment where the candidate is confirmed by nobody, and
        that row is the one a crash leaves behind.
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
            # OQ-028: a CLAIM's case/spacing/punctuation fix is not a new claim.
            material = current.kind is not CandidateKind.CLAIM or claim_text_key(
                changed.get("statement")) != claim_text_key(current.payload.get("statement"))
            if current.kind is CandidateKind.CLAIM and material:
                payload["evidence_scope"] = "ORIGINAL_CLAIM_ONLY"  # its evidence was for other words
            if material and provenance.get("origin") == "SOURCE_GROUNDED":
                # The person's wording is theirs, not the source's: keep where it
                # came from (source_refs, source_snapshot, revised_from) but stop
                # claiming the old quote supports the new text.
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


def grounding_status(candidate: Any) -> Optional[str]:
    """LIVING-004R / OQ-026 (I4): how a SOURCE_GROUNDED item's grounding stands,
    derived at read time — never written back.

    QUOTE_CHECKED     a verbatim quote was checked against acquired material
                      (KNOWLEDGE-TRUST-002 sets `support` only then)
    ACTIVATED_SOURCE  grown from a source a person imported and activated
    UNVERIFIED        conversation-derived with no checked quote — the items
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
    # A conversation turn's grounding is a checked quote or nothing: before
    # KNOWLEDGE-TRUST-002 a Read-Now turn attached the link's ref (youtube:…,
    # web:…) without one, and a ref is not a checked quote. Activated-source
    # growth runs under an ingestion run id, never a conversation run.
    if _CONVERSATION_RUN.match(str(prov.get("run_id") or run_id or "")):
        return "UNVERIFIED"
    return "ACTIVATED_SOURCE"


def revision_of(candidate: KnowledgeCandidate) -> int:
    return int(candidate.metadata.get("revision") or 0)


def _clean_edit(kind: CandidateKind, fields: Any) -> dict[str, Optional[str]]:
    limits = EDITABLE_FIELDS.get(kind)
    if not limits:
        raise CandidateError(f"a {kind.value} candidate has no editable text")
    if not isinstance(fields, dict) or not fields:
        raise CandidateError("fields must name at least one editable field")
    out: dict[str, Optional[str]] = {}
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
    """Human rewording before a decision — the same governance seam as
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
    expected_revision: Optional[int] = None,
) -> KnowledgeCandidate:
    """Human approval. Deliberately a module function, not a plane method.

    `CognitivePlane` does not expose this and cannot reach it: the capability
    registry is built from the plane's own bound methods, so a capability
    name that resolves to this function does not exist. That is the structural
    half of "Galaxy promotion cannot occur without governed approval" — the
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
    """Human rejection — the same governance seam as approve_candidate."""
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
