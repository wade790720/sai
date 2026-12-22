"""The background worker of LibraryJobs never leaves a job waiting, and a job reads a source's hash without its page."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

from sai.knowledge.library_jobs import SUCCEEDED, LibraryJobs
from tests.knowledge.test_library_jobs import FakeRouter, _job, _reply, _setup


def _state_after(jobs: LibraryJobs, job_id: str, seconds: float = 10) -> Any:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        job = jobs.get(job_id)
        if job and job["state"] == SUCCEEDED:
            break
        time.sleep(0.02)
    job = jobs.get(job_id)
    return job and job["state"]


def test_a_job_started_after_the_worker_read_an_empty_list_runs(tmp_path: Path, monkeypatch: Any) -> None:
    router = FakeRouter()
    jobs, reorg, _service, ids = _setup(tmp_path, router)
    router.reply = _reply(ids)
    listed, go = threading.Event(), threading.Event()
    real = jobs._jobs

    def held() -> Any:
        rows = real()
        if threading.current_thread().name == "library-jobs" and not listed.is_set():
            listed.set()
            go.wait(10)
        return rows

    monkeypatch.setattr(jobs, "_jobs", held)
    jobs.start()
    assert listed.wait(10)
    _grant, job = _job(jobs, reorg)
    jobs.start()
    go.set()

    assert _state_after(jobs, job["id"]) == SUCCEEDED


def test_a_job_started_as_the_idle_worker_gives_up_waiting_runs(tmp_path: Path) -> None:
    router = FakeRouter()
    jobs, reorg, _service, ids = _setup(tmp_path, router)
    router.reply = _reply(ids)
    made: list[str] = []

    class Wake(threading.Event):
        def wait(self, timeout: float | None = None) -> bool:
            if made:
                return super().wait(0.01)
            made.append(_job(jobs, reorg)[1]["id"])
            jobs.start()
            return False  # timed out just before start() set it

    jobs._wake = Wake()
    jobs.start()

    deadline = time.monotonic() + 10
    while not made and time.monotonic() < deadline:
        time.sleep(0.02)
    assert _state_after(jobs, made[0]) == SUCCEEDED


def test_a_grant_and_its_run_compare_hashes_without_building_a_source_page(tmp_path: Path, monkeypatch: Any) -> None:
    router = FakeRouter()
    jobs, reorg, _service, ids = _setup(tmp_path, router)
    router.reply = _reply(ids)
    hashes = {sid: (jobs.library.page(sid) or {})["content_hash"] for sid in ids}
    built: list[str] = []
    monkeypatch.setattr(jobs.library, "page", lambda sid: built.append(sid))

    grant, job = _job(jobs, reorg)

    assert {s["id"]: s["content_hash"] for s in grant["sources"]} == hashes and all(hashes.values())
    assert jobs.process(job["id"])["state"] == SUCCEEDED
    assert len(router.calls) == 1 and built == []
