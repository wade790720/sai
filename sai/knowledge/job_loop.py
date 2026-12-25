"""The background thread that runs the organise jobs that wait."""

from __future__ import annotations

import logging
import threading
from typing import Any

from sai.knowledge.job_rows import BATCH_PENDING, FAILED, FILE_UNREADABLE, PENDING, RUNNING

_log = logging.getLogger(__name__)


class _JobLoop:
    """The part of LibraryJobs that starts its thread and says which jobs wait."""

    _lock: threading.RLock
    _wake: threading.Event
    _thread: threading.Thread | None
    _hidden: Any
    _jobs: Any
    _save: Any
    get: Any
    process: Any

    def _waits_for_file(self, job: dict[str, Any]) -> bool:
        return job.get("reason") == FILE_UNREADABLE and all(
            self._hidden(b["source_ids"]) for b in job["batches"] if b["status"] == BATCH_PENDING
        )

    def start(self) -> None:
        """Run PENDING jobs on one background thread. It ends after a few idle seconds."""
        with self._lock:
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
            pending = [j for j in waiting if not self._waits_for_file(j)]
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
