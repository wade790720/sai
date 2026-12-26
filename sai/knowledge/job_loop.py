"""The background thread that runs the organise jobs that wait."""

from __future__ import annotations

import logging
import math
import threading
import time
from typing import Any

from sai.knowledge.job_requests import grant_models
from sai.knowledge.job_rows import BATCH_PENDING, FAILED, FILE_UNREADABLE, NO_MODEL_YET, PENDING, RUNNING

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
    #: Jobs that go on without a person: a stop interrupted them, or they waited for a file.
    _unattended: set[str]
    #: For each job that waits for a file or a model: how many looks were in vain since the first, and when the last
    #: one was. A run that ended in another wait counts as one, so no job runs again at once, whatever it holds.
    _looks: dict[str, tuple[int, float]]
    get_grant: Any
    grant_problem: Any
    _usable_grant: Any
    _all_refused: Any
    _covered_rows: Any
    _held_back: Any
    _jobs: Any
    _save: Any
    get: Any
    process: Any

    def _waits(self, job: dict[str, Any]) -> bool:
        """Whether there is still nothing this job can do. A job whose grant ended stops waiting, so that it says so."""
        if job.get("reason") not in (FILE_UNREADABLE, NO_MODEL_YET) or self.grant_problem(
            self.get_grant(job["grant_id"])
        ):
            return False
        looks, last = self._looks.get(job["id"], (0, -math.inf))
        if time.monotonic() < last + min(MODEL_WAIT_S * 2**looks, MODEL_WAIT_CAP_S):
            return True
        if job["reason"] == FILE_UNREADABLE:
            pending = [b["source_ids"] for b in job["batches"] if b["status"] == BATCH_PENDING]
            still = all(self._held_back(*self._covered_rows(job, ids)) for ids in pending)
        else:
            still = self._no_model_yet(job)
        if still:
            self._look_later(job["id"])
        return bool(still)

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
        """Run PENDING jobs on one background thread, which ends after a few idle seconds. After a press, or while the
        organise page is open, a waiting job is looked at after the shortest wait again."""
        with self._lock:
            self._looks = {job_id: (0, last) for job_id, (_looks, last) in self._looks.items()}
            self._wake.set()
            if self._thread is not None and self._thread.is_alive():
                return
            self._thread = threading.Thread(target=self._loop, name="library-jobs", daemon=True)
            self._thread.start()

    def _loop(self) -> None:
        while True:
            # Cleared before the read, so a start() after the read is still seen.
            self._wake.clear()
            waiting = [j for j in self._jobs() if j["state"] == PENDING]
            pending = [j for j in waiting if not self._still_waits(j)]
            if not pending:
                if self._wake.wait(5) or waiting:
                    continue
                with self._lock:
                    if self._wake.is_set():
                        continue
                    self._thread = None
                    return
            for job in reversed(pending):
                try:
                    self.process(job["id"])
                except Exception:
                    _log.exception("library job %s failed", job["id"])
                    current = self.get(job["id"])
                    if current and current["state"] == RUNNING:
                        self._save(current, state=FAILED, reason="internal_error")
