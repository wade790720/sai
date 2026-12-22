"""Post-turn cognition jobs (WORLD-001E.2).

The chat answer never waits for Knowledge Growth, Personal World extraction
and Domain formation. The three phases run in that order (placement needs
world's domain signals and growth's new Knowledge from the same turn) as one
durable, resumable background job.

The job is the idempotency boundary: each phase's completion is recorded on
the job before the next phase starts, and a run or a retry skips any phase
already SUCCEEDED, so a retry does not duplicate Growth, DomainSignal,
DomainCandidate or DomainPlacement rows.

The job stores the turn's user_text and assistant_text instead of reading
them back from ConversationStore: the messages store stamps run_id on the
assistant half of a turn only, so pairing them back would mean matching by
adjacency. The turn is only in the job's first row; loading copies it to the
later rows. Rows without `v` are from before that and each hold the whole turn.
"""

from __future__ import annotations

import json
import threading
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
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
PHASE_SKIPPED = "SKIPPED"

PHASE_GROWTH = "growth"
PHASE_WORLD = "world"
PHASE_DOMAIN_FORMATION = "domain_formation"
PHASE_ORDER = (PHASE_GROWTH, PHASE_WORLD, PHASE_DOMAIN_FORMATION)

MAX_ATTEMPTS = 3

ROW_VERSION = 2
TURN_FIELDS = ("user_text", "assistant_text", "knowledge_basis", "turn_id")


def _utcnow() -> str:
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
    current_phase: str | None = None
    phases: dict[str, dict[str, Any]] = field(default_factory=_default_phase_state)
    provider: str | None = None
    model: str | None = None
    error_class: str | None = None
    error_message: str | None = None
    # JOB-RETRY-TIMEOUT-001: ISO UTC; the job stays PENDING but is not scanned until
    # this instant, so a timeout, 5xx or disconnect waits for the next round after
    # cooldown with no model hop.
    not_before: str | None = None
    started_at: str | None = None
    completed_at: str | None = None
    elapsed_ms: dict[str, float] = field(default_factory=dict)
    user_text: str = ""
    assistant_text: str = ""
    knowledge_basis: list[dict[str, Any]] = field(default_factory=list)
    #: The turn this job belongs to, for the call log; None on jobs saved before it was kept.
    turn_id: str | None = None

    def to_safe_dict(self) -> dict[str, Any]:
        return scrub_secrets(asdict(self))

    def to_summary_dict(self) -> dict[str, Any]:
        """The UI and API view, without user_text, assistant_text or
        knowledge_basis, so job listings never carry full turn content."""
        return {k: v for k, v in self.to_safe_dict().items() if k not in TURN_FIELDS}


_REQUIRED_FIELDS = ("id", "run_id", "workspace_id", "created_at", "updated_at", "status")


def _row_to_job(row: dict[str, Any]) -> CognitionJob | None:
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
            turn_id=row.get("turn_id"),
        )
    except (TypeError, ValueError, OverflowError):
        return None


class CognitionJobStore:
    def __init__(self, *, persist: bool = True, persist_dir: Path | None = None) -> None:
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
                if row.get("v") == ROW_VERSION and "user_text" not in row:
                    first = self._current.get(str(row.get("id")))
                    if first is None:
                        # Without its turn the job would run its phases on empty text.
                        parse_skipped += 1
                        continue
                    row = {**row, **{k: getattr(first, k) for k in TURN_FIELDS}}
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
                data = job.to_safe_dict() if self.get(job.id) is None else job.to_summary_dict()
                line = json.dumps({"v": ROW_VERSION, **data}, ensure_ascii=False, default=str)
                append_jsonl_line(self._file(), line)
            except Exception as exc:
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

    def get(self, job_id: str) -> CognitionJob | None:
        with self._lock:
            return self._current.get(job_id)

    def get_for_run(self, run_id: str, *, workspace_id: str | None = None) -> CognitionJob | None:
        """The idempotent-enqueue lookup: one turn never creates two effective jobs."""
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
        knowledge_basis: list[dict[str, Any]] | None = None,
        provider: str | None = None,
        turn_id: str | None = None,
    ) -> CognitionJob:
        """The check and the append are one step (RUNTIME-DURABILITY-001): two
        concurrent retries of one turn cannot both see "no job" and write two."""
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
                turn_id=turn_id,
            )
            return self._append_and_index(job)

    def list_recent(self, *, workspace_id: str | None = None, limit: int = 20) -> list[CognitionJob]:
        with self._lock:
            jobs = list(self._current.values())
        if workspace_id:
            jobs = [j for j in jobs if j.workspace_id == workspace_id]
        jobs.sort(key=lambda j: j.updated_at, reverse=True)
        return jobs[:limit]

    def list_pending(self, *, workspace_id: str | None = None, now: str | None = None) -> list[CognitionJob]:
        ready_at = now or _utcnow()
        with self._lock:
            jobs = [
                j for j in self._current.values()
                if j.status == JOB_PENDING and (not j.not_before or j.not_before <= ready_at)
            ]
        if workspace_id:
            jobs = [j for j in jobs if j.workspace_id == workspace_id]
        jobs.sort(key=lambda j: j.created_at)
        return jobs

    def list_running(self) -> list[CognitionJob]:
        with self._lock:
            return [j for j in self._current.values() if j.status == JOB_RUNNING]

    def _save(self, job: CognitionJob, **changes: Any) -> CognitionJob:
        """Changes a copy, so a failed append leaves the job as the file has it."""
        return self._append_and_index(replace(job, updated_at=_utcnow(), **changes))

    def mark_running(self, job_id: str) -> CognitionJob | None:
        job = self.get(job_id)
        if job is None:
            return None
        return self._save(
            job,
            status=JOB_RUNNING,
            attempt_count=job.attempt_count + 1,
            not_before=None,
            started_at=job.started_at or _utcnow(),
        )

    def requeue_pending(self, job_id: str, *, reset_attempts: bool = False) -> CognitionJob | None:
        """Crash recovery keeps attempt_count, so the retry bound holds across
        restarts. reset_attempts=True gives a fresh attempt budget; without
        it, process_job() would fail an exhausted job again at once.
        """
        job = self.get(job_id)
        if job is None:
            return None
        return self._save(
            job,
            status=JOB_PENDING,
            current_phase=None,
            attempt_count=0 if reset_attempts else job.attempt_count,
        )

    def update_phase(
        self,
        job_id: str,
        phase: str,
        *,
        status: str,
        summary: dict[str, Any] | None = None,
        elapsed_ms: float | None = None,
    ) -> CognitionJob | None:
        job = self.get(job_id)
        if job is None:
            return None
        return self._save(
            job,
            current_phase=phase,
            phases={**job.phases, phase: {"status": status, "summary": summary}},
            elapsed_ms=job.elapsed_ms if elapsed_ms is None else {**job.elapsed_ms, phase: elapsed_ms},
        )

    def mark_succeeded(self, job_id: str) -> CognitionJob | None:
        job = self.get(job_id)
        if job is None:
            return None
        return self._save(
            job,
            status=JOB_SUCCEEDED,
            current_phase=None,
            completed_at=_utcnow(),
            error_class=None,
            error_message=None,
            not_before=None,
        )

    def mark_failed(
        self,
        job_id: str,
        *,
        error_class: str,
        error_message: str,
        terminal: bool,
        not_before: str | None = None,
    ) -> CognitionJob | None:
        job = self.get(job_id)
        if job is None:
            return None
        return self._save(
            job,
            status=JOB_FAILED if terminal else JOB_PENDING,
            error_class=error_class,
            error_message=error_message,
            completed_at=_utcnow() if terminal else job.completed_at,
            not_before=None if terminal else not_before,
        )

    def stats(self) -> dict[str, Any]:
        with self._lock:
            by_status: dict[str, int] = {}
            for j in self._current.values():
                by_status[j.status] = by_status.get(j.status, 0) + 1
            return {"persistent": self._persist, "jobs": len(self._current), "by_status": by_status, **self._load_stats}
