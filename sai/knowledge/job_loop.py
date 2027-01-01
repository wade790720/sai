"""The background thread that runs the organise jobs that wait."""

from __future__ import annotations

import logging
import math
import threading
import time
from typing import Any

from sai.knowledge.job_requests import grant_models, host_problem
from sai.knowledge.job_rows import (
    ANSWERED,
    BATCH_PENDING,
    FAILED,
    FILE_UNREADABLE,
    NO_MODEL_YET,
    PENDING,
    RUNNING,
    WORLD_RESET,
    owes_an_answer,
)

_log = logging.getLogger(__name__)

#: How long a waiting job is left alone: doubled after each look, up to the cap.
MODEL_WAIT_S, MODEL_WAIT_CAP_S = 5, 300
#: What a model answers until a person acts, so a job does not wait for it.
NEEDS_A_PERSON = frozenset({"AUTH_FAILED", "BILLING_REQUIRED", "INVALID_MODEL", "NOT_CONFIGURED"})


class _JobLoop:
    """The part of LibraryJobs that starts its thread and says which jobs wait."""

    _lock: threading.RLock
    _wake: threading.Event
    _thread: threading.Thread | None
    #: Set from stop() until the next start(): no request leaves and no thread begins.
    _stopping: threading.Event
    #: Jobs that go on without a person: a stop interrupted them, or they waited for a file.
    _unattended: set[str]
    #: For each job that waits for a file or a model: how many looks were in vain since the first, and when the last
    #: one was. A run that ended in another wait counts as one, so no job runs again at once, whatever it holds.
    _looks: dict[str, tuple[int, float]]
    #: Jobs whose run raised and whose end is not saved yet, because a full disk also refuses that row.
    _broken: set[str]
    #: For each of these whose answer came and could not be saved: its row with that answer.
    _unsaved: dict[str, dict[str, Any]]
    get_grant: Any
    reorg: Any
    grant_problem: Any
    _answer_waits: Any
    _usable_grant: Any
    _all_refused: Any
    _covered_rows: Any
    _held_back: Any
    _jobs: Any
    _save: Any
    _stop_if_cancelled: Any
    _wait: Any
    get: Any
    process: Any

    def _waits(self, job: dict[str, Any]) -> bool:
        """Whether there is still nothing this job can do. A job whose grant ended stops waiting, so that it says so,
        unless it has a saved answer: writing that needs no grant. A job whose last run raised waits too."""
        owed = owes_an_answer(job)
        waits = owed or job.get("reason") in (FILE_UNREADABLE, NO_MODEL_YET)
        answered = [b for b in job.get("batches") or [] if b["status"] == ANSWERED]
        if waits and not answered and self.grant_problem(self.get_grant(job["grant_id"])):
            return False
        looks, last = self._looks.get(job["id"], (0, -math.inf))
        if time.monotonic() < last + min(MODEL_WAIT_S * 2**looks, MODEL_WAIT_CAP_S):
            return True
        if not waits or not all(self._answer_waits(b) for b in answered):
            return False
        if owed:
            still = True
        elif job["reason"] == FILE_UNREADABLE:
            pending = [b["source_ids"] for b in job["batches"] if b["status"] == BATCH_PENDING]
            still = all(self._held_back(*self._covered_rows(job, ids)) for ids in pending)
        else:
            still = self._no_model_yet(job)
        if still:
            self._look_later(job["id"])
        return bool(still)

    def _next_model_problem(self, job: dict[str, Any]) -> str | None:
        """Why the next model of a request that is already paid for may not be asked, or None."""
        grant = self.get_grant(job["grant_id"])
        problem: str | None = self.grant_problem(grant, paid=True) or host_problem(self.reorg.router, grant)
        return problem

    def _look_later(self, job_id: str) -> None:
        looks = self._looks[job_id][0] + 1 if job_id in self._looks else 0
        self._looks[job_id] = (looks, time.monotonic())

    def _still_waits(self, job: dict[str, Any]) -> bool:
        """`_waits`, where a look that failed (a file another program holds) counts as waiting, so the thread lives on."""
        try:
            return self._waits(job)
        except Exception:
            _log.exception("library job %s: the look at whether it still waits failed", job["id"])
            return True

    def _no_model_yet(self, job: dict[str, Any]) -> bool:
        """Whether only a provider or models that cannot answer now keep this job from sending."""
        grant, problem = self._usable_grant(job)
        if problem:
            return bool(problem == "provider_unavailable")
        refused = self._all_refused(grant["provider"], grant_models(grant))
        return any(row["error_code"] not in NEEDS_A_PERSON for row in refused)

    def start(self) -> None:
        """Run PENDING jobs, and write the saved answers of stopped ones, on one background thread, which ends after a
        few idle seconds. Ends a stop()."""
        with self._lock:
            self._stopping.clear()
            self._looks = {job_id: (0, last) for job_id, (_looks, last) in self._looks.items()}
            self._wake.set()
            if self._thread is not None and self._thread.is_alive():
                return
            self._thread = threading.Thread(target=self._loop, name="library-jobs", daemon=True)
            self._thread.start()

    def wake(self) -> None:
        """After a press, or while the organise page is open: a waiting job is looked at after the shortest wait again.
        Does nothing while the runtime holds its workers back."""
        with self._lock:
            if not self._stopping.is_set():
                self.start()

    @property
    def is_running(self) -> bool:
        thread = self._thread
        return thread is not None and thread.is_alive()

    def stop(self, *, timeout: float | None = 5.0) -> bool:
        """True when the thread has ended. A request that already left is waited for up to `timeout`, and its answer is
        written. The next request does not leave: its job goes on after start()."""
        with self._lock:
            self._stopping.set()
            self._wake.set()
            thread = self._thread
        if thread is not None:
            thread.join(timeout=timeout)
        return thread is None or not thread.is_alive()

    def leave_to_the_person(self) -> None:
        """No job from before goes on by itself. A press or a retry goes on with it."""
        with self._lock:
            self._end_broken_runs()
            for job in self._jobs():
                if job["state"] == PENDING:
                    self._wait(job, WORLD_RESET)
                elif owes_an_answer(job):
                    self._save(job, reason=WORLD_RESET)

    def _end_broken_runs(self) -> None:
        with self._lock:
            for job_id in [*self._broken]:
                job, answered = self.get(job_id), self._unsaved.get(job_id)
                if job and job["state"] == RUNNING and self._stop_if_cancelled(job) is None:
                    if answered:
                        self._save(answered, state=PENDING, reason=None)
                    else:
                        self._save(job, state=FAILED, reason="internal_error")
                self._unsaved.pop(job_id, None)
                self._broken.discard(job_id)

    def _loop(self) -> None:
        while True:
            try:
                self._end_broken_runs()
            except Exception:
                _log.exception("the end of a library job could not be saved")
            with self._lock:
                if self._stopping.is_set():
                    self._thread = None
                    return
            # Cleared before the read, so a start() after the read is still seen.
            self._wake.clear()
            waiting = [j for j in self._jobs() if j["state"] == PENDING or owes_an_answer(j)]
            pending = [j for j in waiting if not self._still_waits(j)]
            if not pending:
                if self._wake.wait(5) or waiting or self._broken:
                    continue
                with self._lock:
                    if self._wake.is_set():
                        continue
                    self._thread = None
                    return
            for job in reversed(pending):
                if self._stopping.is_set():
                    break
                try:
                    self.process(job["id"])
                except Exception:
                    _log.exception("library job %s failed", job["id"])
                    self._broken.add(job["id"])
                    self._look_later(job["id"])
