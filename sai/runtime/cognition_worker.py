"""Background worker for post-turn CognitionJobs (WORLD-001E.2).

A real, supervised, single-process background thread — not a fire-and-forget
`threading.Thread` spawned per request. The thing that makes job processing
durable is NOT the thread (a thread dies with the process, same as any
other) — it is that every phase's progress is written to CognitionJobStore
BEFORE the next phase starts, so start()'s own recovery pass can always pick
up exactly where a crashed process left off. The thread is just the
scheduler; the job store is the durability.

PHASE-LEVEL CHECKPOINTING IS THE IDEMPOTENCY MECHANISM. Processing a job —
whether it is brand new, or being resumed after a crash, or being manually
retried after a FAILED terminal state — always walks phases in
PHASE_ORDER and skips any phase already PHASE_SUCCEEDED, calling into the
SAME sai.runtime.core.SaiCore.growth / .world / .domain_formation objects
`chat()`'s synchronous path uses (via the SAME growth.from_conversation() /
world.route() / domain_formation.evaluate_turn() calls
run_post_turn_cognition() also makes) — never a second, competing
implementation of what those phases do.
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timezone
from typing import Any, Optional

# JOB-RETRY-TIMEOUT-001: shared next-round helpers (also used by activate-growth).
# Callers of this module: SaiCore server start, tests/test_*cognition*, bind tickets.
from sai.models.provider_chain import may_have_been_served, next_round_not_before, served_error_code
from sai.runtime.cognition_job import (
    MAX_ATTEMPTS,
    PHASE_DOMAIN_FORMATION,
    PHASE_FAILED,
    PHASE_GROWTH,
    PHASE_ORDER,
    PHASE_SUCCEEDED,
    PHASE_WORLD,
    CognitionJob,
    CognitionJobStore,
)
from sai.runtime.events import RuntimeEventType
from sai.runtime.world_router import WorldRouterInput, WorldRouterOutcome

log = logging.getLogger(__name__)


def _utcnow() -> str:
    # Same microsecond precision as cognition_job.py's own _utcnow() —
    # this value is compared directly against CognitionJob.updated_at
    # strings in list_stale_running(), so the two must match.
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


class CognitionWorker:
    """Owns exactly one background thread. Construction does nothing —
    same "construction != activation" discipline as PersonalWorldResetService
    (WORLD-001E.1) — a SaiCore built for a test never spins this up just
    because CognitionWorker(core=core) was called; only the live server's
    startup code calls start()."""

    def __init__(self, *, core: Any, poll_interval_s: float = 1.0) -> None:
        self._core = core
        self._poll_interval_s = poll_interval_s
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._started_at: Optional[str] = None

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        """Idempotent — calling start() on an already-running worker is a
        no-op, not a second thread. Recovery runs synchronously, on the
        caller's own thread, BEFORE the worker thread is spawned — so by
        the time start() returns, every stale-RUNNING job from a previous
        process is already back to PENDING and visible to any caller."""
        if self._thread is not None and self._thread.is_alive():
            # TRACK-A A10: never a second loop. A stop() whose join timed out
            # left this thread alive with the stop flag set — cancel that stop
            # so the existing loop keeps serving instead of exiting unwatched.
            self._stop_event.clear()
            return
        self._started_at = _utcnow()
        self._recover_stale_running()
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, name="cognition-worker", daemon=True)
        self._thread.start()

    def stop(self, *, timeout: Optional[float] = 5.0) -> bool:
        """Returns True when the loop thread has actually exited. On a timed-out
        join the thread stays referenced (is_running stays True), so start()
        cannot spawn a second loop next to it (TRACK-A A10)."""
        self._stop_event.set()
        if self._thread is None:
            return True
        self._thread.join(timeout=timeout)
        if self._thread.is_alive():
            return False
        self._thread = None
        return True

    def _recover_stale_running(self) -> None:
        """A job still RUNNING with updated_at older than THIS process's own
        start time cannot possibly be genuinely in progress in THIS process
        — it was left behind by one that died. Reset to PENDING; phase-level
        progress on the job record is untouched, so processing resumes from
        the first phase that was not yet PHASE_SUCCEEDED, not from scratch."""
        assert self._started_at is not None
        stale = self._core.cognition_jobs.list_stale_running(older_than=self._started_at)
        for job in stale:
            self._core.cognition_jobs.requeue_pending(job.id)

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            processed = self._process_next()
            if not processed:
                self._idle()
                self._stop_event.wait(self._poll_interval_s)

    def _idle(self) -> None:
        """With the queue empty, 「Sai 認識的你」 checks whether it is due. The first idle pass after
        start() checks at once, so an update missed while the runtime was off runs then. A write runs on its
        own short thread, so this loop and a world reset never wait for a model."""
        portrait = getattr(self._core, "portrait", None)
        if portrait is None:
            return
        try:
            portrait.tick(stopping=self._stop_event.is_set)
        except Exception:  # noqa: BLE001 — the article must never stop the worker
            log.exception("portrait tick failed")

    def _process_next(self) -> bool:
        """FIFO per workspace. This process serves exactly one workspace
        (FOUNDATION-CORR-001 §1 convention), so a single global queue is
        already workspace-ordered; a future multi-workspace runtime would
        need one worker per workspace, not a fan-out here — explicitly out
        of this ticket's 'no distributed infrastructure' scope."""
        pending = self._core.cognition_jobs.list_pending(workspace_id=self._core.workspace_id)
        if not pending:
            return False
        job = self.process_job(pending[0])
        if job.status != "SUCCEEDED":
            self._stop_event.wait(self._poll_interval_s * 2 ** job.attempt_count)
        return True

    def process_job(self, job: CognitionJob) -> CognitionJob:
        """Public so tests (and a manual-retry endpoint) can process one job
        synchronously without spinning up the poll loop.

        JOB-RETRY-TIMEOUT-001: a timeout / 5xx / disconnect leaves the job
        PENDING with not_before set to the shared next-round cooldown. Calling
        process_job again before that instant is a no-op (no provider call, no
        attempt burn) so the same job never hops to the next model while the
        timed-out route is still cooling. After not_before, the scan retries
        the same batch on the same model.
        """
        store = self._core.cognition_jobs
        # Fresh read — callers may pass a stale snapshot after a prior attempt.
        job = store.get(job.id) or job
        if job.not_before and job.not_before > _utcnow():
            return job  # next round; call count unchanged
        if job.attempt_count >= MAX_ATTEMPTS and job.status != "SUCCEEDED":
            terminal_job = store.mark_failed(
                job.id,
                error_class="AttemptsExhausted",
                error_message=f"gave up after {job.attempt_count} attempts",
                terminal=True,
            )
            return terminal_job or job

        job = store.mark_running(job.id) or job

        for phase in PHASE_ORDER:
            if job.phases.get(phase, {}).get("status") == PHASE_SUCCEEDED:
                continue  # already durably done — resume, never redo
            try:
                started = time.perf_counter()
                summary = self._run_phase(job, phase)
                elapsed = (time.perf_counter() - started) * 1000
                job = store.update_phase(job.id, phase, status=PHASE_SUCCEEDED, summary=summary, elapsed_ms=elapsed) or job
                self._note_growth(job, phase, summary)
            except Exception as exc:  # noqa: BLE001 — a phase's own model/provider calls already self-contain their failures (ok=False); this is the residual, genuinely unexpected path
                elapsed = (time.perf_counter() - started) * 1000
                message = str(exc)
                store.update_phase(
                    job.id, phase, status=PHASE_FAILED,
                    summary={"error_class": type(exc).__name__, "error_message": message},
                    elapsed_ms=elapsed,
                )
                terminal = job.attempt_count >= MAX_ATTEMPTS
                defer_until = None
                if not terminal and may_have_been_served(message):
                    code = served_error_code(message) or "TIMEOUT"
                    defer_until = next_round_not_before(code, consecutive_failures=job.attempt_count)
                return store.mark_failed(
                    job.id,
                    error_class=type(exc).__name__,
                    error_message=message,
                    terminal=terminal,
                    not_before=defer_until,
                ) or job

        return store.mark_succeeded(job.id) or job

    def _note_growth(self, job: CognitionJob, phase: str, summary: dict[str, Any]) -> None:
        """ACTIVITY-REAL-EVENTS: what a pass grew, as a count on the events feed. The
        job id stands as the run id: the chat run already ended with its terminal event."""
        if phase == PHASE_GROWTH:
            kind, n = RuntimeEventType.GROWTH_CANDIDATES_CREATED, len(summary.get("created_ids") or [])
        elif phase == PHASE_DOMAIN_FORMATION:
            kind, n = RuntimeEventType.GROWTH_DOMAIN_FORMED, len(summary.get("formed") or [])
        else:
            return
        if n:
            self._core.note_event(job.id, kind, count=n)

    def _run_phase(self, job: CognitionJob, phase: str) -> dict[str, Any]:
        core = self._core
        if phase == PHASE_GROWTH:
            outcome = core._turn_growth(
                thread_id=job.thread_id,
                run_id=job.run_id,
                user_text=job.user_text,
                assistant_text=job.assistant_text,
                knowledge_basis=job.knowledge_basis,
                provider=job.provider,  # GROWTH-PROVIDER-BIND-001: the provider that answered the turn
            )
            if not outcome.ok:
                raise RuntimeError(f"growth phase failed: {outcome.error}")
            return outcome.to_dict()

        if phase == PHASE_WORLD:
            outcome = core._turn_world(
                WorldRouterInput(
                    workspace_id=job.workspace_id,
                    thread_id=job.thread_id,
                    run_id=job.run_id,
                    user_text=job.user_text,
                    assistant_text=job.assistant_text,
                    provider=job.provider,  # WORLD-ROUTE-PROVIDER-BIND-001: the provider that answered
                )
            )
            if not outcome.ok:
                raise RuntimeError(f"world phase failed: {outcome.error}")
            return outcome.to_dict()

        if phase == PHASE_DOMAIN_FORMATION:
            # DomainFormationService.evaluate_turn() reads exactly two
            # fields off `outcome` (self_items_written/domain_signals_written
            # — both already-serialized lists of {id, label/category, ...}
            # dicts) and needs the REAL KnowledgeCandidate objects Growth
            # created, not their ids. Both are fully recoverable from the
            # phase summaries already checkpointed on this job — world's
            # own to_dict() and growth's own to_dict()["created_ids"] — so
            # this phase never needs growth/world's live in-process objects,
            # which is exactly what makes it safely re-runnable/resumable
            # after a crash: nothing here depends on anything not already
            # durably on the job record or in a store.
            world_summary = job.phases.get(PHASE_WORLD, {}).get("summary") or {}
            growth_summary = job.phases.get(PHASE_GROWTH, {}).get("summary") or {}
            world_outcome = WorldRouterOutcome(
                self_items_written=list(world_summary.get("self_items_written") or []),
                domain_signals_written=list(world_summary.get("domain_signals_written") or []),
            )
            created_ids = list(growth_summary.get("created_ids") or [])
            if not created_ids:
                # TRACK-A A2: an already_grown retry checkpoints created_ids=[]
                # — the durable GrowthEvent still names what that run created.
                event = core.growth.growth.for_run(core.growth.ref, job.run_id)
                created_ids = list(event.candidate_ids) if event is not None else []
            created = [c for c in (core.growth.candidates.get(cid) for cid in created_ids) if c is not None]
            formation_result = core.domain_formation.evaluate_turn(
                world_outcome, run_id=job.run_id, knowledge_created=created
            )
            if formation_result.error:
                # TRACK-A A4: a swallowed formation exception is not a success.
                raise RuntimeError(f"domain formation failed: {formation_result.error}")
            return formation_result.to_dict()

        raise ValueError(f"unknown phase: {phase}")
