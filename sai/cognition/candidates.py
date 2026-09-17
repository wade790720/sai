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
Reused verbatim from sai.runtime.learning rather than invented here —
CANDIDATE / OBSERVED / CONFIRMED / REJECTED already mean exactly the right
things, and a second competing vocabulary for the same idea is how two parts
of one system end up disagreeing about what "confirmed" is.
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

from sai.cognition.universe import UniverseRef
from sai.errors import PersistenceError
from sai.jsonl_store import read_jsonl_safe
from sai.models.secrets import scrub_secrets
from sai.paths import get_sai_root
from sai.runtime.learning import (
    CANDIDATE_STATUS,
    CASE_STATUS as OBSERVED_STATUS,
    CONFIRMED_STATUS,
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

# Which end states a candidate may reach, and from where. CANDIDATE is the
# only legal start; a confirmed or rejected candidate is final, because
# re-opening a decision a human made is a governance change, not a write.
ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    CANDIDATE_STATUS: frozenset({OBSERVED_STATUS, CONFIRMED_STATUS, REJECTED_STATUS}),
    OBSERVED_STATUS: frozenset({CONFIRMED_STATUS, REJECTED_STATUS}),
    CONFIRMED_STATUS: frozenset(),
    REJECTED_STATUS: frozenset(),
}


class CandidateError(ValueError):
    """Raised when a candidate is malformed, misowned, or illegally transitioned."""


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
        if self._persist:
            try:
                line = json.dumps(candidate.to_safe_dict(), ensure_ascii=False, default=str)
                with self._file().open("a", encoding="utf-8") as f:
                    f.write(line + "\n")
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
        return candidate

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
    ) -> KnowledgeCandidate:
        """Governed transition. Appends ONE new row; never rewrites history.

        Status and attribution move together: an approval recorded as two
        rows has a moment where the candidate is confirmed by nobody, and
        that row is the one a crash leaves behind.
        """
        current = self.get(candidate_id)
        if current is None:
            raise CandidateError(f"unknown candidate: {candidate_id}")
        allowed = ALLOWED_TRANSITIONS.get(current.status, frozenset())
        if new_status not in allowed:
            raise CandidateError(
                f"illegal transition {current.status} -> {new_status} "
                f"for {candidate_id} (allowed: {sorted(allowed) or 'none — terminal'})"
            )
        update: dict[str, Any] = {"status": new_status}
        if extra_metadata:
            update["metadata"] = {**dict(current.metadata), **extra_metadata}
        return self.append(current.model_copy(update=update))

    def stats(self) -> dict[str, Any]:
        with self._lock:
            return {
                "persistent": self._persist,
                "candidates": len(self._by_id),
                **self._load_stats,
            }


def approve_candidate(
    store: KnowledgeCandidateStore, candidate_id: str, *, approved_by: str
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
