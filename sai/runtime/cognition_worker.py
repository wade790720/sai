"""Background worker for post-turn CognitionJobs (WORLD-001E.2).

Each phase's result is written to CognitionJobStore before the next phase
starts, so start()'s recovery pass resumes a crashed job at its first phase
that has not succeeded. The phases call the same SaiCore growth, world and
domain_formation objects that the synchronous chat path uses.
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timezone
from typing import Any

from sai.models.call_log import post_turn_scope, stage_failed
from sai.models.provider_chain import may_have_been_served, next_round_not_before, served_error_code
from sai.runtime.cognition_job import (
    JOB_SUCCEEDED,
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

MAX_BACKOFF_DOUBLINGS = 6


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


class CognitionWorker:
    """Construction starts nothing, so a SaiCore built for a test never runs
    the thread (WORLD-001E.1)."""

    def __init__(self, *, core: Any, poll_interval_s: float = 1.0) -> None:
        self._core = core
        self._poll_interval_s = poll_interval_s
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        """Recovery runs on the caller's thread before the worker thread starts,
        so when start() returns, every stale RUNNING job from an earlier
        process is PENDING again."""
        if self._thread is not None and self._thread.is_alive():
            # TRACK-A A10: a stop() whose join timed out left this thread alive
            # with the stop flag set. Clear it so that loop keeps serving.
            self._stop_event.clear()
            return
        self._requeue_running()
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, name="cognition-worker", daemon=True)
        self._thread.start()

    def stop(self, *, timeout: float | None = 5.0) -> bool:
        """After a timed-out join the thread stays referenced (is_running stays
        True), so start() cannot start a second loop beside it (TRACK-A A10)."""
        self._stop_event.set()
        if self._thread is None:
            return True
        self._thread.join(timeout=timeout)
        if self._thread.is_alive():
            return False
        self._thread = None
        return True

    def _requeue_running(self) -> None:
        """Call this only while no job runs here: every RUNNING job is then a leftover
        of a process that died or of a failed write."""
        for job in self._core.cognition_jobs.list_running():
            self._core.cognition_jobs.requeue_pending(job.id)

    def _run_loop(self) -> None:
        failures = 0
        while not self._stop_event.is_set():
            try:
                if failures:
                    self._requeue_running()
                processed = self._process_next()
            except Exception:
                failures = min(failures + 1, MAX_BACKOFF_DOUBLINGS)
                log.exception("cognition worker step failed")
                self._stop_event.wait(self._poll_interval_s * 2**failures)
                continue
            failures = 0
            if not processed:
                self._idle()
                self._stop_event.wait(self._poll_interval_s)

    def _idle(self) -> None:
        portrait = getattr(self._core, "portrait", None)
        if portrait is None:
            return
        try:
            portrait.tick(stopping=self._stop_event.is_set)
        except Exception:
            log.exception("portrait tick failed")

    def _process_next(self) -> bool:
        """One process serves one workspace (FOUNDATION-CORR-001 §1), so the
        single queue is already in workspace order."""
        pending = self._core.cognition_jobs.list_pending(workspace_id=self._core.workspace_id)
        if not pending:
            return False
        job = self.process_job(pending[0])
        if job.status != "SUCCEEDED":
            self._stop_event.wait(self._poll_interval_s * 2 ** job.attempt_count)
        return True

    def process_job(self, job: CognitionJob) -> CognitionJob:
        """JOB-RETRY-TIMEOUT-001: a timeout, 5xx or disconnect leaves the job
        PENDING with not_before set to the shared next-round cooldown. A call
        before that instant returns the job unchanged, with no provider call
        and no attempt used, so the job never moves to the next model while
        the timed-out route cools. After not_before, it retries on the same
        model.
        """
        store = self._core.cognition_jobs
        job = store.get(job.id) or job
        if job.not_before and job.not_before > _utcnow():
            return job
        if job.attempt_count >= MAX_ATTEMPTS and job.status != "SUCCEEDED":
            terminal_job = store.mark_failed(
                job.id,
                error_class="AttemptsExhausted",
                error_message=f"gave up after {job.attempt_count} attempts",
                terminal=True,
            )
            return terminal_job or job

        job = store.mark_running(job.id) or job
        router = getattr(self._core, "router", None)
        with post_turn_scope(router, run_id=job.run_id, turn_id=job.turn_id):
            job = self._run_phases(job)
            if job.status != JOB_SUCCEEDED:
                stage_failed(job.error_class)
        return job

    def _run_phases(self, job: CognitionJob) -> CognitionJob:
        store = self._core.cognition_jobs
        for phase in PHASE_ORDER:
            if job.phases.get(phase, {}).get("status") == PHASE_SUCCEEDED:
                continue
            try:
                started = time.perf_counter()
                summary = self._run_phase(job, phase)
                elapsed = (time.perf_counter() - started) * 1000
                job = store.update_phase(job.id, phase, status=PHASE_SUCCEEDED, summary=summary, elapsed_ms=elapsed) or job
                self._note_growth(job, phase, summary)
            except Exception as exc:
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
        job id is the run id: the chat run already ended with its terminal event. A growth that created
        something also ends a `grow` job for the page, as the inline path does (SAI-567)."""
        if phase == PHASE_GROWTH:
            # `created_ids` also names known rows the pass met again; the feed counts what it added.
            delta = summary.get("delta") or {}
            added = ("concepts_added", "relations_added", "evidence_added", "galaxies_proposed")
            kind, n = RuntimeEventType.GROWTH_CANDIDATES_CREATED, sum(int(delta.get(k) or 0) for k in added)
        elif phase == PHASE_DOMAIN_FORMATION:
            kind, n = RuntimeEventType.GROWTH_DOMAIN_FORMED, len(summary.get("formed") or [])
        else:
            return
        if n:
            self._core.note_event(job.id, kind, count=n)
        if phase == PHASE_GROWTH and summary.get("created_ids"):
            self._core.note_job("grow", True, job.run_id, {"view": "city"})

    def _run_phase(self, job: CognitionJob, phase: str) -> dict[str, Any]:
        core = self._core
        if phase == PHASE_GROWTH:
            outcome = core._turn_growth(
                thread_id=job.thread_id,
                run_id=job.run_id,
                user_text=job.user_text,
                assistant_text=job.assistant_text,
                knowledge_basis=job.knowledge_basis,
                provider=job.provider,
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
                    provider=job.provider,
                )
            )
            if not outcome.ok:
                raise RuntimeError(f"world phase failed: {outcome.error}")
            return outcome.to_dict()

        if phase == PHASE_DOMAIN_FORMATION:
            world_summary = job.phases.get(PHASE_WORLD, {}).get("summary") or {}
            growth_summary = job.phases.get(PHASE_GROWTH, {}).get("summary") or {}
            world_outcome = WorldRouterOutcome(
                self_items_written=list(world_summary.get("self_items_written") or []),
                domain_signals_written=list(world_summary.get("domain_signals_written") or []),
            )
            created_ids = list(growth_summary.get("created_ids") or [])
            if not created_ids:
                # TRACK-A A2: an already_grown retry checkpoints created_ids=[],
                # but the GrowthEvent still names what that run created.
                event = core.growth.growth.for_run(core.growth.ref, job.run_id)
                created_ids = list(event.candidate_ids) if event is not None else []
            created = [c for c in (core.growth.candidates.get(cid) for cid in created_ids) if c is not None]
            formation_result = core.domain_formation.evaluate_turn(
                world_outcome, run_id=job.run_id, knowledge_created=created
            )
            if formation_result.error:
                # TRACK-A A4: a swallowed formation exception is not a success.
                raise RuntimeError(f"domain formation failed: {formation_result.error}")
            try:
                core.domain_formation.shadow_place(created, formation_result, run_id=job.run_id)
            except Exception as exc:  # an experiment's log must not fail the job
                log.warning("shadow placement failed (%s)", type(exc).__name__)
            return formation_result.to_dict()

        raise ValueError(f"unknown phase: {phase}")


class Workers:
    def __init__(self, *workers: Any) -> None:
        self._workers = workers

    @property
    def is_running(self) -> bool:
        return any(w.is_running for w in self._workers)

    def start(self) -> None:
        for worker in self._workers:
            worker.start()

    def stop(self, *, timeout: float | None = 5.0) -> bool:
        deadline = time.monotonic() + (timeout or 0)
        for w in self._workers:  # every worker hears of the stop before the wait for the first, so none sends more
            w.stop(timeout=0)
        return all([w.stop(timeout=None if timeout is None else max(deadline - time.monotonic(), 0.1))
                    for w in self._workers])
