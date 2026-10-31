"""Post-turn cognition jobs (WORLD-001E.2).

The visible chat answer must never wait for Knowledge Growth + Personal
World extraction + Domain formation/placement to finish — those three
phases (in that order, an existing semantic dependency: placement needs
world's domain signals AND growth's newly-created Knowledge from the SAME
turn) become one durable, resumable background job instead of running
inline inside the request that produced the answer.

Same append-only JSONL discipline as every other store in this codebase:
edits/phase-completions append a new row for the same id, current state is
"latest row per id" on reload — a crash between two writes leaves the LAST
successfully-written row as truth, never a half-written one.

JOB IS THE IDEMPOTENCY BOUNDARY, not (only) the stores it calls into.
Each phase's own completion is recorded ON THE JOB before the next phase
starts; processing (whether a fresh run or a retry/recovery) skips any
phase already SUCCEEDED. This is what makes "retry does not duplicate
Growth/DomainSignal/DomainCandidate/DomainPlacement" true without needing
to retrofit run_id-keyed idempotency into every one of those stores
individually. GrowthService.from_conversation() additionally gained its own
run_id idempotency check (mirroring from_activated_source(), which already
had one) as defense in depth for the narrow crash window between a phase's
store write and the job record's own update — see ADR for the real gap
this closed.

WHAT IS DELIBERATELY NOT STORED HERE: this job record holds the turn's own
user_text/assistant_text directly (one turn's worth of text, the same order
of magnitude Growth/World already receive as call parameters) rather than
re-deriving them from ConversationStore by (thread_id, run_id) — the
messages store does not stamp run_id on the USER half of a turn, only the
ASSISTANT half, so a reliable pairing lookup would need fragile
list-and-match-by-adjacency logic. This is a bounded, single-turn amount of
text, not the whole conversation history, and not a secret.
"""

from __future__ import annotations

import json
import threading
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from uuid import uuid4

from sai.errors import PersistenceError
from sai.jsonl_store import append_jsonl_line, read_jsonl_safe
from sai.models.secrets import scrub_secrets
from sai.paths import get_sai_root
from sai.vocabulary import DEFAULT_WORKSPACE_ID

JOB_PENDING = "PENDING"
JOB_RUNNING = "RUNNING"
JOB_SUCCEEDED = "SUCCEEDED"
JOB_FAILED = "FAILED"

PHASE_PENDING = "PENDING"
PHASE_RUNNING = "RUNNING"
PHASE_SUCCEEDED = "SUCCEEDED"
PHASE_FAILED = "FAILED"
PHASE_SKIPPED = "SKIPPED"  # the relevant feature switch (growth.enabled / world.enabled) was off

PHASE_GROWTH = "growth"
PHASE_WORLD = "world"
PHASE_DOMAIN_FORMATION = "domain_formation"
PHASE_ORDER = (PHASE_GROWTH, PHASE_WORLD, PHASE_DOMAIN_FORMATION)

#: Bounded retry — matches this codebase's general "no infinite retry"
#: discipline (e.g. ModelRouter's own cooldown/fallback chain).
MAX_ATTEMPTS = 3


def _utcnow() -> str:
    # microseconds, unlike every other store's timespec="seconds" convention
    # in this codebase — deliberately: list_stale_running()'s whole job is a
    # strict string comparison of updated_at against a worker's own startup
    # boundary, and a fast crash-restart cycle (well within realistic
    # production timing) can otherwise land two timestamps in the same
    # whole second, making a genuinely stale RUNNING job indistinguishable
    # from a fresh one and leaving it stuck forever. Self-contained: these
    # timestamps are never compared against another store's.
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def new_job_id() -> str:
    return f"cogjob_{uuid4().hex[:12]}"


def _default_phase_state() -> dict[str, dict[str, Any]]:
    return {name: {"status": PHASE_PENDING, "summary": None} for name in PHASE_ORDER}


@dataclass
class CognitionJob:
    id: str = field(default_factory=new_job_id)
    run_id: str = ""
    thread_id: str = ""
    workspace_id: str = DEFAULT_WORKSPACE_ID
    universe_id: str = ""
    created_at: str = field(default_factory=_utcnow)
    updated_at: str = field(default_factory=_utcnow)
    status: str = JOB_PENDING
    attempt_count: int = 0
    current_phase: Optional[str] = None
    phases: dict[str, dict[str, Any]] = field(default_factory=_default_phase_state)
    provider: Optional[str] = None
    model: Optional[str] = None
    error_class: Optional[str] = None
    error_message: Optional[str] = None
    # JOB-RETRY-TIMEOUT-001: ISO UTC; PENDING but not scannable until this instant
    # (timeout / 5xx / disconnect → next round after cooldown, no model hop).
    # Callers: CognitionWorker.process_job, CognitionJobStore.list_pending / mark_failed.
    # JSONL row example: {"not_before": "2026-10-31T13:00:15.000000+00:00", ...}
    not_before: Optional[str] = None
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    elapsed_ms: dict[str, float] = field(default_factory=dict)
    # Bounded, single-turn inputs the worker needs to actually run the job —
    # see this module's own docstring for why these are stored directly.
    user_text: str = ""
    assistant_text: str = ""
    knowledge_basis: list[dict[str, Any]] = field(default_factory=list)

    def to_safe_dict(self) -> dict[str, Any]:
        return scrub_secrets(asdict(self))

    def to_summary_dict(self) -> dict[str, Any]:
        """The bounded, UI/API-facing view — no user_text/assistant_text
        (that would leak full turn content into every job listing)."""
        data = self.to_safe_dict()
        data.pop("user_text", None)
        data.pop("assistant_text", None)
        data.pop("knowledge_basis", None)
        return data


_REQUIRED_FIELDS = ("id", "run_id", "workspace_id", "created_at", "updated_at", "status")


def _row_to_job(row: dict[str, Any]) -> Optional[CognitionJob]:
    if not all(k in row for k in _REQUIRED_FIELDS):
        return None
    try:
        return CognitionJob(
            id=str(row["id"]),
            run_id=str(row["run_id"]),
            thread_id=str(row.get("thread_id") or ""),
            workspace_id=str(row["workspace_id"]),
            universe_id=str(row.get("universe_id") or ""),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
            status=str(row["status"]),
            attempt_count=int(row.get("attempt_count") or 0),
            current_phase=row.get("current_phase"),
            phases=dict(row.get("phases") or _default_phase_state()),
            provider=row.get("provider"),
            model=row.get("model"),
            error_class=row.get("error_class"),
            error_message=row.get("error_message"),
            not_before=row.get("not_before"),
            started_at=row.get("started_at"),
            completed_at=row.get("completed_at"),
            elapsed_ms=dict(row.get("elapsed_ms") or {}),
            user_text=str(row.get("user_text") or ""),
            assistant_text=str(row.get("assistant_text") or ""),
            knowledge_basis=list(row.get("knowledge_basis") or []),
        )
    except Exception:  # noqa: BLE001 — a structurally-odd row is skipped, not fatal
        return None


class CognitionJobStore:
    """Append-only JSONL, same contract as every other store in this
    codebase — current state is the latest row per id on reload."""

    def __init__(self, *, persist: bool = True, persist_dir: Optional[Path] = None) -> None:
        self._lock = threading.Lock()
        self._enqueue_lock = threading.Lock()
        self._persist = persist
        self._persist_dir = persist_dir
        self._current: dict[str, CognitionJob] = {}
        self._order: list[str] = []
        self._load_stats = {"total_lines": 0, "valid_lines": 0, "skipped_lines": 0}
        if self._persist:
            self._load_existing()

    def _dir(self) -> Path:
        path = self._persist_dir if self._persist_dir is not None else get_sai_root() / "data" / "cognition_jobs"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _file(self) -> Path:
        return self._dir() / "jobs.jsonl"

    def file_path(self) -> Path:
        return self._file()

    @property
    def is_persistent(self) -> bool:
        return self._persist

    def _load_existing(self) -> None:
        rows, stats = read_jsonl_safe(self._file())
        parse_skipped = 0
        with self._lock:
            for row in rows:
                job = _row_to_job(row)
                if job is None:
                    parse_skipped += 1
                    continue
                if job.id not in self._current:
                    self._order.append(job.id)
                self._current[job.id] = job
            self._load_stats = {
                "total_lines": stats["total_lines"],
                "valid_lines": stats["valid_lines"],
                "skipped_lines": stats["skipped_lines"] + parse_skipped,
            }

    def reload_from_disk(self) -> None:
        with self._lock:
            self._current.clear()
            self._order.clear()
        self._load_existing()

    def _append_and_index(self, job: CognitionJob) -> CognitionJob:
        if self._persist:
            try:
                line = json.dumps(job.to_safe_dict(), ensure_ascii=False, default=str)
                append_jsonl_line(self._file(), line)
            except Exception as exc:  # noqa: BLE001
                raise PersistenceError(
                    subsystem="cognition_job_store",
                    operation="append",
                    path_category="cognition_jobs",
                    cause=exc,
                ) from exc
        with self._lock:
            if job.id not in self._current:
                self._order.append(job.id)
            self._current[job.id] = job
        return job

    def get(self, job_id: str) -> Optional[CognitionJob]:
        with self._lock:
            return self._current.get(job_id)

    def get_for_run(self, run_id: str, *, workspace_id: Optional[str] = None) -> Optional[CognitionJob]:
        """The idempotent-enqueue lookup: same turn must never create two
        effective jobs. Newest-created wins if more than one somehow exists
        (should not happen under normal operation, since callers check this
        first — a defensive tie-break, not a relied-upon merge)."""
        with self._lock:
            candidates = [j for j in self._current.values() if j.run_id == run_id]
        if workspace_id:
            candidates = [j for j in candidates if j.workspace_id == workspace_id]
        if not candidates:
            return None
        candidates.sort(key=lambda j: j.created_at)
        return candidates[-1]

    def enqueue(
        self,
        *,
        run_id: str,
        thread_id: str,
        workspace_id: str,
        universe_id: str,
        user_text: str,
        assistant_text: str,
        knowledge_basis: Optional[list[dict[str, Any]]] = None,
        provider: Optional[str] = None,
    ) -> CognitionJob:
        """Idempotent: a second enqueue() for the SAME run_id returns the
        existing job untouched rather than creating a duplicate. The check and
        the append are one step (RUNTIME-DURABILITY-001): two concurrent
        retries of one turn cannot both see "no job" and write two."""
        with self._enqueue_lock:
            existing = self.get_for_run(run_id, workspace_id=workspace_id)
            if existing is not None:
                return existing
            job = CognitionJob(
                run_id=run_id,
                thread_id=thread_id,
                workspace_id=workspace_id,
                universe_id=universe_id,
                user_text=user_text,
                assistant_text=assistant_text,
                knowledge_basis=list(knowledge_basis or []),
                provider=provider,
            )
            return self._append_and_index(job)

    def list_recent(self, *, workspace_id: Optional[str] = None, limit: int = 20) -> list[CognitionJob]:
        with self._lock:
            jobs = list(self._current.values())
        if workspace_id:
            jobs = [j for j in jobs if j.workspace_id == workspace_id]
        jobs.sort(key=lambda j: j.updated_at, reverse=True)
        return jobs[:limit]

    def list_pending(self, *, workspace_id: Optional[str] = None, now: Optional[str] = None) -> list[CognitionJob]:
        """PENDING jobs ready to run. A not_before in the future waits for the next round
        (JOB-RETRY-TIMEOUT-001) — the worker scan skips them until cooldown ends."""
        ready_at = now or _utcnow()
        with self._lock:
            jobs = [
                j for j in self._current.values()
                if j.status == JOB_PENDING and (not j.not_before or j.not_before <= ready_at)
            ]
        if workspace_id:
            jobs = [j for j in jobs if j.workspace_id == workspace_id]
        # FIFO per workspace: oldest created_at first.
        jobs.sort(key=lambda j: j.created_at)
        return jobs

    def list_stale_running(self, *, older_than: str) -> list[CognitionJob]:
        """Jobs still RUNNING whose updated_at predates `older_than` (the
        worker's own startup boundary) — a process that died mid-job leaves
        exactly this shape behind. Never touches a job genuinely RUNNING in
        the CURRENT process (its updated_at keeps advancing as it works)."""
        with self._lock:
            jobs = [j for j in self._current.values() if j.status == JOB_RUNNING]
        return [j for j in jobs if j.updated_at < older_than]

    def _save(self, job: CognitionJob) -> CognitionJob:
        job.updated_at = _utcnow()
        return self._append_and_index(job)

    def mark_running(self, job_id: str) -> Optional[CognitionJob]:
        job = self.get(job_id)
        if job is None:
            return None
        job.status = JOB_RUNNING
        job.attempt_count += 1
        job.not_before = None  # a real attempt clears the next-round gate
        if job.started_at is None:
            job.started_at = _utcnow()
        return self._save(job)

    def requeue_pending(self, job_id: str, *, reset_attempts: bool = False) -> Optional[CognitionJob]:
        """RUNNING or FAILED -> PENDING, phase-level progress untouched so a
        resumed job skips whatever already succeeded.

        reset_attempts=False (automatic crash recovery — a process died and
        a new one is picking up where it left off) preserves attempt_count,
        so the bounded-retry guarantee still holds across restarts. A human
        explicitly asking for a retry (the POST /v1/cognition/jobs/{id}/retry
        endpoint) passes reset_attempts=True — a deliberate human decision
        to spend a fresh attempt budget on a job that already exhausted its
        automatic one; without this, requeuing an attempts-exhausted job
        would have process_job() fail it again immediately, without ever
        actually retrying anything.
        """
        job = self.get(job_id)
        if job is None:
            return None
        job.status = JOB_PENDING
        job.current_phase = None
        if reset_attempts:
            job.attempt_count = 0
        return self._save(job)

    def update_phase(
        self,
        job_id: str,
        phase: str,
        *,
        status: str,
        summary: Optional[dict[str, Any]] = None,
        elapsed_ms: Optional[float] = None,
    ) -> Optional[CognitionJob]:
        job = self.get(job_id)
        if job is None:
            return None
        job.current_phase = phase
        job.phases = dict(job.phases)
        job.phases[phase] = {"status": status, "summary": summary}
        if elapsed_ms is not None:
            job.elapsed_ms = dict(job.elapsed_ms)
            job.elapsed_ms[phase] = elapsed_ms
        return self._save(job)

    def mark_succeeded(self, job_id: str) -> Optional[CognitionJob]:
        job = self.get(job_id)
        if job is None:
            return None
        job.status = JOB_SUCCEEDED
        job.current_phase = None
        job.completed_at = _utcnow()
        job.error_class = None
        job.error_message = None
        job.not_before = None
        return self._save(job)

    def mark_failed(
        self,
        job_id: str,
        *,
        error_class: str,
        error_message: str,
        terminal: bool,
        not_before: Optional[str] = None,
    ) -> Optional[CognitionJob]:
        job = self.get(job_id)
        if job is None:
            return None
        job.status = JOB_FAILED if terminal else JOB_PENDING
        job.error_class = error_class
        job.error_message = error_message
        if terminal:
            job.completed_at = _utcnow()
            job.not_before = None
        elif not_before is not None:
            # Next-round gate: same-job scan must not hop models while cooling.
            job.not_before = not_before
        else:
            job.not_before = None
        return self._save(job)

    def stats(self) -> dict[str, Any]:
        with self._lock:
            by_status: dict[str, int] = {}
            for j in self._current.values():
                by_status[j.status] = by_status.get(j.status, 0) + 1
            return {"persistent": self._persist, "jobs": len(self._current), "by_status": by_status, **self._load_stats}
