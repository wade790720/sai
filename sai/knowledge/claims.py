"""The claim store (ADR-112): one claim contract shared by the region page, contradictions and Sai's view of you.

A claim has its own id and stores no classification. Its regions are derived when it is read: the primary
regions of its evidence sources (ADR-126, SAI-383), from one region index per call. The Owner's adoption
(status) and the checks on evidence (labels) are kept apart. Every write is one `ClaimOp` line in
`claim_ops.jsonl`, all or nothing. Counts are of independent sources, never a confidence.

Reading rebuilds the state from the file under the store lock; so does every write, before it appends.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal, NamedTuple, Optional
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, model_validator

from sai.changes import CLAIM_CHANGED, record_change
from sai.jsonl_store import append_jsonl_line, read_jsonl_safe
from sai.knowledge.claim_meaning import proposal_sources, same_claim_meaning
from sai.knowledge.primary_region import RegionIndex
from sai.runtime import support
from sai.vocabulary import CANDIDATE_STATUS, CONFIRMED_STATUS, REJECTED_STATUS

_log = logging.getLogger(__name__)

FILE_NAME = "claim_ops.jsonl"
MAX_TEXT = 400
MAX_QUOTE = 300
CANDIDATE, CONFIRMED, REJECTED, RETIRED, ARCHIVED = "candidate", "confirmed", "rejected", "retired", "archived"
ClaimStatus = Literal["candidate", "confirmed", "rejected", "retired", "archived"]
ClaimEvent = Literal[
    "proposed", "confirmed", "corrected", "edited", "rejected", "retired", "archived", "restored", "reviewed"
]
SupportLabel = Literal["ENTAILED", "CONTRADICTED", "NEUTRAL", "UNCHECKED"]
ACTIONS = ("confirm", "correct", "edit", "reject", "retire", "archive", "restore")
REVIEW_EVENTS = frozenset({"confirmed", "reviewed", "corrected", "rejected", "retired"})
SUPPORTED, FAILED = "SUPPORTED", "FAILED"

_locks: dict[str, threading.RLock] = {}
_locks_guard = threading.Lock()


def _lock_for(path: Path) -> threading.RLock:
    key = os.path.normcase(str(Path(path).resolve()))
    with _locks_guard:
        lock = _locks.get(key)
        if lock is None:
            lock = _locks[key] = threading.RLock()
        return lock


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _sha(*parts: Any) -> str:
    return hashlib.sha256("|".join("" if p is None else str(p) for p in parts).encode("utf-8")).hexdigest()


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ClaimGuard(_Model):
    quantities: list[tuple[str, Optional[str]]]
    negated: bool
    directions: dict[str, list[str]]
    conditions: list[str]
    hedged: bool
    times: list[str]
    ok: bool


class ResearchBlock(_Model):
    """Optional research provenance on an EvidenceRef (SAI-320 / ADR-124).

    The ResearchStore row stays the full snapshot; this block is the durable pointer
    plus the small fields a later reader needs without opening the run.
    """

    research_run_id: str
    claim_index: int
    cite_id: Optional[str] = None
    evidence_status: Optional[str] = None
    evidence_scope: Optional[Literal["CURRENT_WORDING", "ORIGINAL_CLAIM_ONLY"]] = None
    limitations: list[str] = []
    unresolved: list[str] = []
    actor_basis: Optional[str] = None
    by: Optional[Literal["user"]] = None
    at: Optional[str] = None


class EvidenceRef(_Model):
    source_id: str
    segment_id: Optional[str] = None
    quote: str
    independence_key: str
    source_rev: Optional[str] = None
    context: Optional[str] = None
    origin: Literal["essence", "contradiction", "conversation", "research"]
    research: Optional[ResearchBlock] = None


class ClaimVersion(_Model):
    id: str
    tenant_id: str
    version: int
    text: str
    text_key: str
    guard: ClaimGuard
    guard_key: str
    status: ClaimStatus
    prior_status: Optional[ClaimStatus] = None
    event: ClaimEvent
    by: Literal["sai", "owner"]
    at: str


class ClaimEvidence(_Model):
    id: str
    tenant_id: str
    claim_id: str
    side: Literal["support", "counter"]
    text_key: str
    guard_key: str
    ref: EvidenceRef
    quote_check: dict[str, Any]
    at: str


class ClaimSupport(_Model):
    evidence_id: str
    tenant_id: str
    checks: list[dict[str, Any]]
    model_label: Optional[SupportLabel] = None
    model: Optional[str] = None
    support_version: str
    at: str


class ClaimTopic(_Model):
    """A retired topic link (before SAI-383). Old rows still load; nothing reads or writes them."""

    tenant_id: str
    claim_id: str
    topic_id: str
    basis: Literal["evidence"]
    evidence_id: str
    at: str


class ClaimOp(_Model):
    format: Literal[1] = 1
    op_id: str
    tenant_id: str
    kind: Literal["propose", "add_evidence", "set_support", "owner_event"]
    claims: list[ClaimVersion] = []
    claim_evidence: list[ClaimEvidence] = []
    claim_support: list[ClaimSupport] = []
    #: Always empty since SAI-383; kept so that older ops still load.
    claim_topics: list[ClaimTopic] = []
    at: str


class SourceCheck(_Model):
    state: Literal["current", "needs_review", "unknown"]
    reason: Optional[Literal["not_latest", "hash_mismatch", "source_missing"]] = None

    @model_validator(mode="after")
    def _reason_only_when_review(self) -> "SourceCheck":
        if (self.state == "needs_review") != (self.reason is not None):
            raise ValueError("source_check")
        return self


class EvidenceView(_Model):
    id: str
    side: Literal["support", "counter"]
    ref: EvidenceRef
    quote_check: dict[str, Any]
    support_label: SupportLabel
    set_by: Optional[str]
    model_label: Optional[SupportLabel]
    model: Optional[str]
    support_version: str
    source_rev: Optional[str]
    current: bool
    counted: Optional[Literal["support", "quote_only", "mismatch", "counter"]]
    at: str
    labeled_at: Optional[str] = None
    source_check: SourceCheck


def derive_source_check(
    library: Any, source_id: str, source_rev: Optional[str], shelves: dict[str, dict[str, Any]] | None = None
) -> SourceCheck:
    """Compare the recorded revision with the library. Reads only.

    A newer revision is the reason to look again even when this version's own
    content hash still matches. The hash is the same sha256 of normalized UTF-8
    that ingestion stored on the source, so the comparison is string equality.
    A withdrawn source is missing. Its staged file can still be on disk.
    `shelves` is the library's current shelf map, read once by a caller that checks many evidence rows.
    """
    if not str(source_rev or "").strip():
        return SourceCheck(state="unknown")
    source = None if library is None else library._find_source(source_id)
    if source is None or not library._visible(source_id, shelves):
        return SourceCheck(state="needs_review", reason="source_missing")
    meta = getattr(source, "metadata", None) or {}
    if source_id in library._lineage_index().get("superseded", ()):
        return SourceCheck(state="needs_review", reason="not_latest")
    if meta.get("content_hash") != source_rev:
        return SourceCheck(state="needs_review", reason="hash_mismatch")
    return SourceCheck(state="current")


class Claim(_Model):
    id: str
    tenant_id: str
    version: int
    text: str
    status: ClaimStatus
    review: Literal["none", "disputed"]
    #: Derived when read: the primary regions of the evidence sources. Empty means 未歸屬.
    region_ids: list[str]
    conditions: list[str]
    support: list[EvidenceView]
    counter: list[EvidenceView]
    support_count: int
    quote_only_count: int
    mismatch_count: int
    counter_count: int
    at: str
    evidence_at: Optional[str]


class ClaimError(Exception):
    def __init__(self, code: str, status: int, **extra: Any) -> None:
        super().__init__(code)
        self.code, self.status, self.extra = code, status, extra

    def payload(self) -> dict[str, Any]:
        return {"ok": False, "error": self.code, **self.extra}


def claim_keys(text: str) -> tuple[str, ClaimGuard, str]:
    """(text_key, guard, guard_key). Two wordings are one claim when both keys match (§7)."""
    from sai.cognition.candidates import claim_text_key

    guard = ClaimGuard.model_validate(support.claim_guard(text))
    if guard.ok:
        body = guard.model_dump(mode="json", exclude={"ok"})
        key = _sha(json.dumps(body, sort_keys=True, ensure_ascii=False))[:16]
    else:
        key = "raw:" + _sha(text)
    return claim_text_key(text), guard, key


def _clean_text(text: Any) -> str:
    plain = " ".join(str(text or "").split())
    if not plain:
        raise ClaimError("text_empty", 400)
    if len(plain) > MAX_TEXT:
        raise ClaimError("text_too_long", 400)
    return plain


class _State:
    def __init__(self) -> None:
        self.versions: dict[str, list[ClaimVersion]] = {}
        self.version_op: dict[tuple[str, int], int] = {}
        self.evidence: dict[str, ClaimEvidence] = {}
        self.evidence_op: dict[str, int] = {}
        self.evidence_of: dict[str, list[ClaimEvidence]] = {}
        self.support: dict[str, list[tuple[int, ClaimSupport]]] = {}
        self.op_ids: set[str] = set()
        self.invalid: list[dict[str, str]] = []
        self.integrity = {"skipped_lines": 0, "duplicate_ops": 0, "invalid_ops": 0}
        self.count = 0
        self._fresh: dict[str, tuple[str, str]] = {}

    def keys_of(self, v: ClaimVersion) -> set[tuple[str, str]]:
        """The version's stored (text_key, guard_key), plus the keys its wording gets under today's rules. A rule
        change (a support/N negation fix) shifts guard_key; stored rows are never rewritten, so matching reads
        both, else the same wording splits into a second claim and an Owner-rejected wording comes back."""
        fresh = self._fresh.get(v.text)
        if fresh is None:
            text_key, _, guard_key = claim_keys(v.text)
            fresh = self._fresh[v.text] = (text_key, guard_key)
        return {(v.text_key, v.guard_key), fresh}

    def current(self, claim_id: str) -> Optional[ClaimVersion]:
        rows = self.versions.get(claim_id)
        return rows[-1] if rows else None

    def latest_support(self, evidence_id: str, upto: Optional[int] = None) -> Optional[ClaimSupport]:
        rows = [row for idx, row in self.support.get(evidence_id, []) if upto is None or idx <= upto]
        return rows[-1] if rows else None


def awaits_model(checks: list[dict[str, Any]], model_label: Optional[str]) -> bool:
    """True while a model may still judge this quote: no model label yet and no firm local failure. The one
    condition behind the 「還沒檢查意思」 count and the list the support check asks about."""
    return model_label is None and not support.firm(checks)


class _Shelves(NamedTuple):
    regions: RegionIndex
    shelves: dict[str, dict[str, Any]] | None


class ClaimStore:
    def __init__(self, path: Path, tenant_id: str, *, library: Any = None) -> None:
        self.file = Path(path)
        self.tenant_id = tenant_id
        self.library = library
        self._lock = _lock_for(self.file)

    @classmethod
    def for_library(cls, library: Any) -> "ClaimStore":
        return cls(Path(library.file).parent / FILE_NAME, str(library.workspace_id), library=library)

    def _read_shelves(self) -> _Shelves:
        """The library's shelf map and region index, read once per call and passed to every claim view of it."""
        current = getattr(self.library, "_current_map", None)
        shelves = current() if current is not None else None
        build = getattr(self.library, "region_index", None)
        return _Shelves(build(shelves) if build is not None else RegionIndex(), shelves)

    def _load(self) -> _State:
        state = _State()
        raw, stats = read_jsonl_safe(self.file)
        state.integrity["skipped_lines"] = stats["skipped_lines"]
        for row in raw:
            try:
                op = ClaimOp.model_validate(row)
            except Exception as exc:
                state.integrity["invalid_ops"] += 1
                state.invalid.append({"op_id": str(row.get("op_id") or "?"), "reason": f"not an op: {type(exc).__name__}"})
                continue
            if op.op_id in state.op_ids:
                state.integrity["duplicate_ops"] += 1
                continue
            reason = self._check(op, state)
            if reason:
                state.integrity["invalid_ops"] += 1
                state.invalid.append({"op_id": op.op_id, "reason": reason})
                continue
            self._apply(op, state)
        return state

    def _check(self, op: ClaimOp, state: _State) -> Optional[str]:
        """Why the op cannot apply, or None. Old `claim_topics` rows are not checked: they are ignored."""
        rows = [*op.claims, *op.claim_evidence, *op.claim_support]
        if op.tenant_id != self.tenant_id or any(r.tenant_id != self.tenant_id for r in rows):
            return "tenant_id mismatch"
        seen_versions: dict[str, int] = {}
        for cv in op.claims:
            expected = len(state.versions.get(cv.id, [])) + seen_versions.get(cv.id, 0) + 1
            if cv.version != expected:
                return f"claim {cv.id} version {cv.version}, expected {expected}"
            seen_versions[cv.id] = seen_versions.get(cv.id, 0) + 1
        claim_ids = set(state.versions) | set(seen_versions)
        evidence_ids = set(state.evidence) | {e.id for e in op.claim_evidence}
        for ev in op.claim_evidence:
            if ev.claim_id not in claim_ids:
                return f"evidence {ev.id} names unknown claim {ev.claim_id}"
            if ev.id in state.evidence:
                return f"evidence {ev.id} already exists"
        for sup in op.claim_support:
            if sup.evidence_id not in evidence_ids:
                return f"support names unknown evidence {sup.evidence_id}"
        return None

    @staticmethod
    def _apply(op: ClaimOp, state: _State) -> None:
        idx = state.count
        state.count += 1
        state.op_ids.add(op.op_id)
        for cv in op.claims:
            state.versions.setdefault(cv.id, []).append(cv)
            state.version_op[(cv.id, cv.version)] = idx
        for ev in op.claim_evidence:
            state.evidence[ev.id] = ev
            state.evidence_op[ev.id] = idx
            state.evidence_of.setdefault(ev.claim_id, []).append(ev)
        for sup in op.claim_support:
            state.support.setdefault(sup.evidence_id, []).append((idx, sup))

    def _checks(self, ev: ClaimEvidence, sup: Optional[ClaimSupport], state: _State) -> list[dict[str, Any]]:
        """The local checks of this evidence. Checks from an older SUPPORT_VERSION run again in memory."""
        checks = list(sup.checks) if sup else []
        if sup and sup.support_version != support.SUPPORT_VERSION:
            checks = self._local_checks(ev, state) or checks
        return checks

    def _label(self, ev: ClaimEvidence, sup: Optional[ClaimSupport], state: _State) -> tuple[str, Optional[str], bool]:
        """(support_label, set_by, open): open is awaits_model on the same checks."""
        checks = self._checks(ev, sup, state)
        model_label = sup.model_label if sup else None
        label, by = support.combine(checks, model_label)
        return label, by, awaits_model(checks, model_label)

    @staticmethod
    def _local_checks(ev: ClaimEvidence, state: _State) -> Optional[list[dict[str, Any]]]:
        """The local checks run now on the wording this evidence was written for; None when no version has it."""
        wording = next((v.text for v in state.versions.get(ev.claim_id, [])
                        if (v.text_key, v.guard_key) == (ev.text_key, ev.guard_key)), None)
        return None if wording is None else support.local_checks(wording, ev.ref.quote, ev.ref.context)

    def _bucket(self, ev: ClaimEvidence, label: str, open_: bool) -> Optional[str]:
        if str(ev.quote_check.get("label")) != SUPPORTED:
            return None
        if label == support.CONTRADICTED:
            return "counter"
        if ev.side != "support":
            return None
        if label == support.ENTAILED:
            return "support"
        if label in (support.UNCHECKED, support.NEUTRAL) and open_:
            return "quote_only"
        return "mismatch"

    def _counter_ids(self, claim_id: str, state: _State, keys: tuple[str, str], upto: Optional[int]) -> set[str]:
        out = set()
        for ev in state.evidence_of.get(claim_id, []):
            if (ev.text_key, ev.guard_key) != keys:
                continue
            if upto is not None and state.evidence_op[ev.id] > upto:
                continue
            label, _by, open_ = self._label(ev, state.latest_support(ev.id, upto), state)
            if self._bucket(ev, label, open_) == "counter":
                out.add(ev.id)
        return out

    def _review(self, claim_id: str, state: _State) -> str:
        cur = state.current(claim_id)
        if cur is None or cur.status != CONFIRMED:
            return "none"
        points = [v for v in state.versions[claim_id] if v.event in REVIEW_EVENTS]
        if not points:
            return "none"
        point = points[-1]
        then = self._counter_ids(claim_id, state, (point.text_key, point.guard_key),
                                 state.version_op[(claim_id, point.version)])
        now = self._counter_ids(claim_id, state, (cur.text_key, cur.guard_key), None)
        return "disputed" if now - then else "none"

    @staticmethod
    def _region_ids(claim_id: str, state: _State, regions: RegionIndex) -> list[str]:
        """The primary regions of the claim's evidence sources, in region creation order."""
        found = {regions.primary.get(ev.ref.source_id) for ev in state.evidence_of.get(claim_id, [])}
        return [dom_id for dom_id in regions.names if dom_id in found]

    def _view(self, claim_id: str, state: _State, read: _Shelves) -> Claim:
        cur = state.current(claim_id)
        if cur is None:
            raise ClaimError("not_found", 404)
        keys = (cur.text_key, cur.guard_key)
        views: list[EvidenceView] = []
        buckets: dict[str, set[str]] = {"support": set(), "quote_only": set(), "mismatch": set(), "counter": set()}
        for ev in state.evidence_of.get(claim_id, []):
            check = derive_source_check(self.library, ev.ref.source_id, ev.ref.source_rev, read.shelves)
            sup = state.latest_support(ev.id)
            label, by, open_ = self._label(ev, sup, state)
            current = (ev.text_key, ev.guard_key) == keys
            bucket = self._bucket(ev, label, open_) if current else None
            if bucket:
                buckets[bucket].add(ev.ref.independence_key)
            views.append(
                EvidenceView(
                    id=ev.id,
                    side=ev.side,
                    ref=ev.ref,
                    quote_check=ev.quote_check,
                    support_label=label,
                    set_by=by,
                    model_label=sup.model_label if sup else None,
                    model=sup.model if sup else None,
                    support_version=sup.support_version if sup else support.SUPPORT_VERSION,
                    source_rev=ev.ref.source_rev,
                    current=current,
                    counted=bucket,
                    at=ev.at,
                    labeled_at=sup.at if sup else None,
                    source_check=check,
                )
            )
        return Claim(
            id=claim_id,
            tenant_id=self.tenant_id,
            version=cur.version,
            text=cur.text,
            status=cur.status,
            review=self._review(claim_id, state),
            region_ids=self._region_ids(claim_id, state, read.regions),
            conditions=list(cur.guard.conditions),
            support=[v for v in views if v.side == "support"],
            counter=[v for v in views if v.side == "counter"],
            support_count=len(buckets["support"]),
            quote_only_count=len(buckets["quote_only"]),
            mismatch_count=len(buckets["mismatch"]),
            counter_count=len(buckets["counter"]),
            at=cur.at,
            evidence_at=max((v.at for v in views), default=None),
        )

    def list(self, *, region_id: Optional[str] = None, scope: Optional[str] = None,
             status: Optional[set[str]] = None, review: Optional[str] = None) -> list[Claim]:
        return self.read(region_id=region_id, status=status, review=review)[0]

    def read(self, *, region_id: Optional[str] = None, status: Optional[set[str]] = None,
             review: Optional[str] = None) -> tuple[list[Claim], dict[str, int]]:
        """The listed claims and the integrity counters of the same read. `region_id` keeps the claims with
        evidence in that region, so a claim with evidence in two regions is listed under both."""
        wanted = status if status is not None else {CANDIDATE, CONFIRMED}
        read = self._read_shelves()
        with self._lock:
            state = self._load()
            out = [self._view(cid, state, read) for cid in state.versions]
        out = [c for c in out if c.status in wanted and (region_id is None or region_id in c.region_ids)]
        if review:
            out = [c for c in out if c.review == review]
        return out, dict(state.integrity)

    def get(self, claim_id: str) -> tuple[Claim, list[ClaimVersion], dict[str, int]]:
        """The claim, its versions and the integrity counters, all from one read."""
        read = self._read_shelves()
        with self._lock:
            state = self._load()
            return self._view(claim_id, state, read), list(state.versions.get(claim_id, [])), dict(state.integrity)

    def all_wordings(self) -> list[str]:
        with self._lock:
            return [v.text for rows in self._load().versions.values() for v in rows]

    def to_check(self, region_id: str) -> list[dict[str, Any]]:
        """The evidence the support check asks about: on a claim of this region, current wording, counted
        quote_only. That bucket is awaits_model, so the card's 「還沒檢查意思」 count and this list never differ."""
        read = self._read_shelves()
        with self._lock:
            state = self._load()
            claims = [
                c
                for c in (self._view(cid, state, read) for cid in state.versions)
                if c.status in (CANDIDATE, CONFIRMED) and region_id in c.region_ids
            ]
            rows = []
            for c in claims:
                for ev in c.support:
                    if ev.counted == "quote_only" and ev.ref.quote:
                        checks = self._checks(state.evidence[ev.id], state.latest_support(ev.id), state)
                        rows.append({"id": ev.id, "claim_id": c.id, "text": c.text,
                                     "citations": [{"quote": ev.ref.quote}], "support": {"checks": checks}})
        return rows

    def integrity(self) -> dict[str, int]:
        with self._lock:
            return dict(self._load().integrity)

    def verify(self) -> dict[str, Any]:
        with self._lock:
            state = self._load()
        return {"ok": not any(state.integrity.values()), "integrity": state.integrity, "invalid": state.invalid,
                "ops": state.count, "claims": len(state.versions), "evidence": len(state.evidence)}

    def _commit(self, kind: str, op_id: str, *, claims: list[ClaimVersion] = (), evidence: list[ClaimEvidence] = (),
                supports: list[ClaimSupport] = ()) -> None:
        op = ClaimOp(op_id=op_id, tenant_id=self.tenant_id, kind=kind, claims=list(claims),
                     claim_evidence=list(evidence), claim_support=list(supports), at=_now())
        self.file.parent.mkdir(parents=True, exist_ok=True)
        append_jsonl_line(self.file, json.dumps(op.model_dump(mode="json"), ensure_ascii=False))
        if kind != "owner_event":
            return
        row = claims[0]
        record_change(CLAIM_CHANGED, subject_kind="claim", subject_id=row.id, summary=f"Claim {row.event}: {row.id}",
                      refs=[op_id], tenant_id=self.tenant_id)

    @staticmethod
    def _support_sources(state: _State, claim_id: str) -> frozenset[str]:
        """Source ids of support evidence on the current wording."""
        cur = state.current(claim_id)
        if cur is None:
            return frozenset()
        keys = (cur.text_key, cur.guard_key)
        return frozenset(
            ev.ref.source_id
            for ev in state.evidence_of.get(claim_id, [])
            if ev.side == "support" and (ev.text_key, ev.guard_key) == keys and ev.ref.source_id
        )

    def _meaning_match(
        self, state: _State, text: str, sources: frozenset[str], *, exclude: str | None = None
    ) -> str | None:
        """Oldest live claim with the same sources and the same wording. None when unsure."""
        if not sources:
            return None
        rows = []
        for cid, versions in state.versions.items():
            cur = versions[-1]
            if cid == exclude or cur.status == REJECTED:
                continue
            rows.append(cur)
        rows.sort(key=lambda cur: (cur.at, cur.id))
        for cur in rows:
            if same_claim_meaning(text, sources, cur.text, self._support_sources(state, cur.id)):
                return cur.id
        return None

    def _match(self, state: _State, text_key: str, guard_key: str, *, exclude: Optional[str] = None) -> Optional[str]:
        """The id of a claim whose current wording is this one and whose status is not rejected."""
        for cid, rows in state.versions.items():
            cur = rows[-1]
            if (cid != exclude and cur.status != REJECTED and cur.text_key == text_key
                    and (text_key, guard_key) in state.keys_of(cur)):
                return cid
        return None

    @staticmethod
    def _rejected_keys(state: _State, text_key: str) -> set[tuple[str, str]]:
        """Keys of rejected versions that share this text_key (no other version can match it)."""
        return {k for rows in state.versions.values() for v in rows
                if v.status == REJECTED and v.text_key == text_key for k in state.keys_of(v)}

    def _evidence_id(self, claim_id: str, side: str, keys: tuple[str, str], ref: EvidenceRef) -> str:
        return _sha(claim_id, side, keys[0], keys[1], ref.source_id, ref.segment_id or "", ref.quote)[:16]

    def _evidence_rows(self, state: _State, claim_id: str, claim_text: str, keys: tuple[str, str], side: str,
                       refs: list[EvidenceRef], quote_checks: list[dict[str, Any]], at: str,
                       ) -> tuple[list[ClaimEvidence], list[ClaimSupport]]:
        """New evidence and its local support row. Existing rows are left out."""
        evidence, supports = [], []
        for ref, check in zip(refs, quote_checks):
            ev_id = self._evidence_id(claim_id, side, keys, ref)
            if ev_id in state.evidence or any(e.id == ev_id for e in evidence):
                continue
            ref = ref.model_copy(update={"quote": ref.quote[:MAX_QUOTE]})
            evidence.append(ClaimEvidence(id=ev_id, tenant_id=self.tenant_id, claim_id=claim_id, side=side,
                                          text_key=keys[0], guard_key=keys[1], ref=ref, quote_check=dict(check), at=at))
            supports.append(ClaimSupport(evidence_id=ev_id, tenant_id=self.tenant_id,
                                         checks=support.local_checks(claim_text, ref.quote, ref.context),
                                         support_version=support.SUPPORT_VERSION, at=at))
        return evidence, supports

    def propose(self, text: str, refs: list[EvidenceRef], quote_checks: list[dict[str, Any]], *,
                by: Literal["sai", "owner"] = "sai", sides: Optional[list[str]] = None,
                override_rejected: bool = False) -> Optional[Claim]:
        """Sai's or the Owner's proposal. Equivalent to a live claim: evidence joins it.

        A same-source wording that matches after the light normalize, or at token
        Jaccard 0.92 with the same guard, returns that claim and writes nothing.
        Equivalent to a rejected wording: None and nothing written, unless the Owner
        explicitly overrides (SAI-320): then a new candidate opens. Status of an
        existing live claim never changes when later evidence joins it.
        """
        text = _clean_text(text)
        text_key, guard, guard_key = claim_keys(text)
        side_list = list(sides) if sides is not None else ["support"] * len(refs)
        if len(side_list) != len(refs) or len(quote_checks) != len(refs):
            raise ClaimError("bad_evidence", 400)
        if any(s not in ("support", "counter") for s in side_list):
            raise ClaimError("bad_side", 400)
        sources = proposal_sources(refs, side_list)
        with self._lock:
            state = self._load()
            at = _now()
            claim_id = self._match(state, text_key, guard_key)
            versions: list[ClaimVersion] = []
            if claim_id is None:
                near = self._meaning_match(state, text, sources)
                if near is not None:
                    _log.info("claim proposal repeats a claim from the same source; not written")
                    return self._view(near, state, self._read_shelves())
                if (text_key, guard_key) in self._rejected_keys(state, text_key):
                    if not (override_rejected and by == "owner"):
                        _log.info("claim proposal matches a rejected wording; not written")
                        return None
                    _log.info("Owner override of rejected wording; opening a new candidate")
                claim_id = f"clm_{uuid4().hex[:12]}"
                versions = [ClaimVersion(id=claim_id, tenant_id=self.tenant_id, version=1, text=text, text_key=text_key,
                                         guard=guard, guard_key=guard_key, status=CANDIDATE, event="proposed", by=by, at=at)]
                keys, claim_text, ref_key = (text_key, guard_key), text, f"{text_key}|{guard_key}"
            else:
                cur = state.current(claim_id)
                keys, claim_text, ref_key = (cur.text_key, cur.guard_key), cur.text, claim_id
            ev_ids = sorted(self._evidence_id(claim_id, side, keys, r) for side, r in zip(side_list, refs))
            op_id = _sha(self.tenant_id, "propose", ref_key, *ev_ids)[:24]
            if op_id in state.op_ids:
                return self._view(claim_id, state, self._read_shelves())
            evidence, supports = [], []
            by_side: dict[str, tuple[list[EvidenceRef], list[dict[str, Any]]]] = {}
            for side, ref, check in zip(side_list, refs, quote_checks):
                refs_s, checks_s = by_side.setdefault(side, ([], []))
                refs_s.append(ref)
                checks_s.append(check)
            for side, (refs_s, checks_s) in by_side.items():
                ev, sup = self._evidence_rows(state, claim_id, claim_text, keys, side, refs_s, checks_s, at)
                evidence += ev
                supports += sup
            if not versions and not evidence:
                return self._view(claim_id, state, self._read_shelves())
            self._commit("propose", op_id, claims=versions, evidence=evidence, supports=supports)
            return self._view(claim_id, self._load(), self._read_shelves())

    def live_match_id(self, statement: str) -> Optional[str]:
        """Id of a live (not rejected) claim whose wording matches, else None."""
        text_key, _, guard_key = claim_keys(statement)
        with self._lock:
            return self._match(self._load(), text_key, guard_key)

    def same_meaning_id(self, statement: str, source_ids: frozenset[str]) -> str | None:
        """Id of a live claim with the same sources and the same wording, else None."""
        text = _clean_text(statement)
        with self._lock:
            return self._meaning_match(self._load(), text, source_ids)

    def find_research_claim(self, research_run_id: str, claim_index: int, statement: str) -> Optional[Claim]:
        """The live claim that already holds this research proposal (same wording)."""
        text_key, _, guard_key = claim_keys(statement)
        with self._lock:
            state = self._load()
            for cid, rows in state.versions.items():
                cur = rows[-1]
                if (cur.status == REJECTED or cur.text_key != text_key
                        or (text_key, guard_key) not in state.keys_of(cur)):
                    continue
                for ev in state.evidence.values():
                    if ev.claim_id != cid:
                        continue
                    block = ev.ref.research
                    if block is None:
                        continue
                    if block.research_run_id == research_run_id and block.claim_index == claim_index:
                        return self._view(cid, state, self._read_shelves())
            return None

    def add_evidence(self, claim_id: str, side: str, ref: EvidenceRef, quote_check: dict[str, Any]) -> Claim:
        """One piece of evidence on the claim's current wording. The store records `quote_check` as the caller
        passes it. A support quote is checked with essence's check_support; a counter quote with
        `counter_quote_check` in this module (in the source, not framed, no figure match against the claim)."""
        with self._lock:
            self.add_evidence_many([(claim_id, side, ref, quote_check)])
            return self._view(claim_id, self._load(), self._read_shelves())

    def add_evidence_many(self, items: list[tuple[str, str, EvidenceRef, dict[str, Any]]]) -> list[str]:
        """add_evidence for several (claim_id, side, ref, quote_check) in one read and one op line. Returns the
        ids of the evidence rows actually written; rows already in the store are left out."""
        if any(side not in ("support", "counter") for _c, side, _r, _q in items):
            raise ClaimError("bad_side", 400)
        with self._lock:
            state = self._load()
            at, ids, evidence, supports = _now(), [], [], []
            for claim_id, side, ref, quote_check in items:
                cur = state.current(claim_id)
                if cur is None:
                    raise ClaimError("not_found", 404)
                keys = (cur.text_key, cur.guard_key)
                ids += [claim_id, self._evidence_id(claim_id, side, keys, ref)]
                ev, sup = self._evidence_rows(state, claim_id, cur.text, keys, side, [ref], [quote_check], at)
                for e, s in zip(ev, sup):
                    if all(e.id != x.id for x in evidence):
                        evidence.append(e)
                        supports.append(s)
            op_id = _sha(self.tenant_id, "add_evidence", *ids)[:24]
            if op_id in state.op_ids or not evidence:
                return []
            self._commit("add_evidence", op_id, evidence=evidence, supports=supports)
            return [e.id for e in evidence]

    def set_support(self, evidence_id: str, model_label: str, model: str, support_version: str) -> Claim:
        """A consented model's semantic label on one piece of evidence. The local checks stay as they were,
        unless they come from an older SUPPORT_VERSION: then they run again before the row is written."""
        if model_label not in support.LABELS:
            raise ClaimError("bad_label", 400)
        with self._lock:
            state = self._load()
            ev = state.evidence.get(evidence_id)
            if ev is None:
                raise ClaimError("not_found", 404)
            cur = state.latest_support(evidence_id)
            if cur is not None and (cur.model_label, cur.model, cur.support_version) == (model_label, model, support_version):
                return self._view(ev.claim_id, state, self._read_shelves())
            current_hash = _sha(json.dumps(cur.model_dump(mode="json"), sort_keys=True)) if cur else ""
            op_id = _sha(self.tenant_id, "set_support", evidence_id, model_label, model, support_version, current_hash)[:24]
            if op_id in state.op_ids:
                return self._view(ev.claim_id, state, self._read_shelves())
            checks = list(cur.checks) if cur else []
            if cur is None or cur.support_version != support.SUPPORT_VERSION:
                checks = self._local_checks(ev, state) or checks
            row = ClaimSupport(evidence_id=evidence_id, tenant_id=self.tenant_id, checks=checks,
                               model_label=model_label, model=model, support_version=support_version, at=_now())
            self._commit("set_support", op_id, supports=[row])
            return self._view(ev.claim_id, self._load(), self._read_shelves())

    def act(self, claim_id: str, action: str, version: int, text: Optional[str] = None, *,
            by: Literal["sai", "owner"] = "owner") -> Claim:
        """One Owner decision (§5). A resend with the same version is the same op and writes nothing."""
        if action not in ACTIONS:
            raise ClaimError("bad_action", 400)
        new_text = _clean_text(text) if action in ("correct", "edit") else None
        with self._lock:
            state = self._load()
            cur = state.current(claim_id)
            if cur is None:
                raise ClaimError("not_found", 404)
            op_id = _sha(self.tenant_id, "owner_event", claim_id, version, action, new_text or "")[:24]
            if op_id in state.op_ids:
                return self._view(claim_id, state, self._read_shelves())
            if version != cur.version:
                raise ClaimError("stale_version", 409, version=cur.version)
            status, prior, event = cur.status, None, None
            text_key, guard, guard_key = cur.text_key, cur.guard, cur.guard_key
            if action == "confirm":
                if cur.status == CANDIDATE:
                    status, event = CONFIRMED, "confirmed"
                elif cur.status == CONFIRMED:
                    if self._review(claim_id, state) != "disputed":
                        return self._view(claim_id, state, self._read_shelves())
                    event = "reviewed"
            elif action == "correct" and cur.status in (CANDIDATE, CONFIRMED, REJECTED, RETIRED):
                text_key, guard, guard_key = claim_keys(new_text)
                twin = self._match(state, text_key, guard_key, exclude=claim_id)
                if twin is not None:
                    raise ClaimError("duplicate_of", 409, duplicate_of=twin)
                status, event = CONFIRMED, "corrected"
            elif action == "edit" and cur.status == CANDIDATE:
                if not new_text:
                    raise ClaimError("text_empty", 400)
                text_key, guard, guard_key = claim_keys(new_text)
                twin = self._match(state, text_key, guard_key, exclude=claim_id)
                if twin is not None:
                    raise ClaimError("duplicate_of", 409, duplicate_of=twin)
                status, event = CANDIDATE, "edited"
            elif action == "reject" and cur.status in (CANDIDATE, CONFIRMED):
                status, event = REJECTED, "rejected"
            elif action == "retire" and cur.status == CONFIRMED:
                status, event = RETIRED, "retired"
            elif action == "archive" and cur.status in (CANDIDATE, CONFIRMED, REJECTED, RETIRED):
                status, prior, event = ARCHIVED, cur.status, "archived"
            elif action == "restore" and cur.status == ARCHIVED and cur.prior_status:
                status, event = cur.prior_status, "restored"
            elif action == "restore" and cur.status == RETIRED:
                status, event = CONFIRMED, "restored"
            if event is None:
                raise ClaimError("bad_transition", 409, current=cur.status)
            row = ClaimVersion(id=claim_id, tenant_id=self.tenant_id, version=cur.version + 1,
                               text=new_text if new_text is not None else cur.text, text_key=text_key, guard=guard,
                               guard_key=guard_key, status=status, prior_status=prior, event=event, by=by, at=_now())
            self._commit("owner_event", op_id, claims=[row])
            return self._view(claim_id, self._load(), self._read_shelves())


COUNTER_BASIS = "quote_in_source"


def counter_quote_check(source_text: str, quote: Any, *, source_id: str = "") -> dict[str, Any]:
    """The counter side's quote check (§6): the quote is in the source and the source does not frame it as a
    claim, myth, question or condition. No figures are matched against the claim: a counter's figures differ by
    nature (成本增加 10% against 成本降低 30%). Same shape as a support-side quote_check."""
    from sai.cognition.grounding import MAX_QUOTE_CHARS, MIN_QUOTE_CHARS, _framed, normalize

    q = str(quote or "").strip()
    nq = normalize(q)
    source = str(source_text or "")
    if len(nq) < MIN_QUOTE_CHARS or len(q) > MAX_QUOTE_CHARS:
        reason: Optional[str] = "no usable quote"
    elif nq not in normalize(source):
        reason = "the quote is not in the source"
    elif _framed(source, nq):
        reason = "the quote is framed in the source as a claim, myth, question or condition"
    else:
        reason = None
    check = {"source_id": source_id, "quote": q[:MAX_QUOTE] or None, "ok": reason is None, "reason": reason}
    return {"label": SUPPORTED if reason is None else FAILED, "basis": COUNTER_BASIS, "checks": [check]}


# Personal Context read as claims (ADR-107): nothing is stored here.

PERSONAL_SCOPE = "personal_context"
_PC_STATUS = {CANDIDATE_STATUS: CANDIDATE, CONFIRMED_STATUS: CONFIRMED, REJECTED_STATUS: REJECTED}
_PC_FROM = {"confirm": {CANDIDATE, CONFIRMED}, "correct": {CANDIDATE, CONFIRMED, REJECTED},
            "reject": {CANDIDATE, CONFIRMED}, "archive": {CANDIDATE, CONFIRMED}}


def _pc_chains(store: Any, workspace_id: str) -> dict[str, list[Any]]:
    """{root id: [root, ..., head]} over every item of the workspace. An item another item supersedes is
    history; the chain's head carries the claim."""
    items = {i.id: i for i in store.list_all(workspace_id=workspace_id)}
    superseded = {i.supersedes for i in items.values() if i.supersedes in items}
    chains: dict[str, list[Any]] = {}
    for head in items.values():
        if head.id in superseded:
            continue
        chain, item, seen = [head], head, {head.id}
        while item.supersedes in items and item.supersedes not in seen:
            item = items[item.supersedes]
            seen.add(item.id)
            chain.append(item)
        chain.reverse()
        chains[chain[0].id] = chain
    return chains


def _pc_status(head: Any) -> str:
    if head.lifecycle == REJECTED_STATUS:
        return REJECTED
    if head.status != "active":
        return ARCHIVED
    if head.needs_reconfirmation:
        return CANDIDATE
    return _PC_STATUS.get(head.lifecycle, CANDIDATE)


def _pc_claim(root_id: str, chain: list[Any], tenant_id: str) -> Claim:
    head = chain[-1]
    refs = [EvidenceView(
        id=_sha(root_id, run)[:16], side="support",
        ref=EvidenceRef(source_id=str(run), quote="", independence_key=str(run), origin="conversation"),
        quote_check={"label": support.UNCHECKED, "basis": "conversation"}, support_label=support.UNCHECKED, set_by=None,
        model_label=None, model=None, support_version=support.SUPPORT_VERSION, source_rev=None, current=True,
        counted=None, at=head.updated_at,
        source_check=derive_source_check(None, str(run), None)) for run in head.source_run_ids]
    return Claim(id=root_id, tenant_id=tenant_id, version=len(chain), text=head.content, status=_pc_status(head),
                 review="none", region_ids=[], conditions=[], support=refs, counter=[], support_count=0,
                 quote_only_count=0, mismatch_count=0, counter_count=0, at=head.updated_at,
                 evidence_at=head.updated_at if refs else None)


def personal_context_claims(store: Any, workspace_id: str, category: Optional[str] = None) -> list[Claim]:
    cat = str(category or "").upper()
    return [_pc_claim(root, chain, workspace_id) for root, chain in _pc_chains(store, workspace_id).items()
            if not cat or chain[-1].category == cat]


def personal_context_get(store: Any, workspace_id: str, claim_id: str) -> Claim:
    chain = _pc_chains(store, workspace_id).get(claim_id)
    if chain is None:
        raise ClaimError("not_found", 404)
    return _pc_claim(claim_id, chain, workspace_id)


def personal_context_claim_ids(store: Any, workspace_id: str) -> dict[str, tuple[str, int]]:
    """{current item id: (claim id, version)}, so a view of the items can act through the claim contract."""
    return {chain[-1].id: (root, len(chain)) for root, chain in _pc_chains(store, workspace_id).items()}


def personal_context_act(store: Any, workspace_id: str, claim_id: str, action: str, version: int,
                         text: Optional[str] = None) -> Claim:
    """The Owner's action, checked against the chain length, then handed to the existing store path."""
    if action not in ACTIONS:
        raise ClaimError("bad_action", 400)
    if action in ("retire", "restore"):
        raise ClaimError("not_supported_for_personal_context", 400)
    new_text = _clean_text(text) if action == "correct" else None
    with store._write:
        chain = _pc_chains(store, workspace_id).get(claim_id)
        if chain is None:
            raise ClaimError("not_found", 404)
        if version != len(chain):
            raise ClaimError("stale_version", 409, version=len(chain))
        head = chain[-1]
        status = _pc_status(head)
        if action == "archive" and status == REJECTED:
            raise ClaimError("not_supported_for_personal_context", 400)
        if status not in _PC_FROM[action]:
            raise ClaimError("bad_transition", 409, current=status)
        if action == "confirm":
            if status == CANDIDATE:
                store.confirm(head.id)
        elif action == "correct":
            try:
                store.correct(head.id, content=new_text, title=new_text)
            except KeyError:
                raise ClaimError("bad_transition", 409, current=status) from None
        elif action == "reject":
            store.reject(head.id)
        elif action == "archive":
            store.deactivate(head.id)
    return personal_context_get(store, workspace_id, claim_id)


__all__ = ["ACTIONS", "awaits_model", "Claim", "ClaimError", "ClaimEvidence", "ClaimGuard", "ClaimOp", "ClaimStore", "ClaimSupport",
           "ClaimTopic", "ClaimVersion", "EvidenceRef", "EvidenceView", "FILE_NAME", "PERSONAL_SCOPE", "claim_keys",
           "counter_quote_check",
           "personal_context_act", "personal_context_claim_ids", "personal_context_claims", "personal_context_get"]
