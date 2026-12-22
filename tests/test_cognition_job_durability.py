"""The cognition worker keeps serving when a write to jobs.jsonl fails, and a job never
claims a state that did not reach the file."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest

from sai.errors import PersistenceError
from sai.runtime import cognition_job
from sai.runtime.cognition_job import JOB_PENDING, JOB_SUCCEEDED, CognitionJobStore
from sai.runtime.cognition_worker import CognitionWorker
from sai.runtime.schema import SaiRequest
from tests.test_world_001e2 import TURN_TEXT, build_core

pytestmark = pytest.mark.usefixtures("conversation_growth_on")


def _fail_appends(monkeypatch: pytest.MonkeyPatch, *numbers: int) -> None:
    """The append calls with these numbers, counted from 1, raise as a full disk does."""
    real = cognition_job.append_jsonl_line
    calls = 0

    def append(path: Path, line: str) -> bool:
        nonlocal calls
        calls += 1
        if calls in numbers:
            raise OSError(28, "No space left on device")
        return real(path, line)

    monkeypatch.setattr(cognition_job, "append_jsonl_line", append)


def _status(core: Any, job_id: str) -> str:
    return core.cognition_jobs.get(job_id).status


def _enqueue(store: CognitionJobStore, **fields: Any) -> Any:
    turn = {
        "run_id": "run_1",
        "thread_id": "t",
        "workspace_id": "ws",
        "universe_id": "u",
        "user_text": "問題",
        "assistant_text": "回答",
        "knowledge_basis": [{"id": "k1"}],
    }
    return store.enqueue(**{**turn, **fields})


# A clean job writes RUNNING, three phases, then SUCCEEDED. Two failures in a row also lose the
# write that would have recorded the first failure, which leaves the job RUNNING.
@pytest.mark.parametrize("failing", [(1,), (2,), (2, 3), (4, 5), (5,), (5, 6)])
def test_a_failed_append_does_not_stop_the_worker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failing: tuple[int, ...]
) -> None:
    core, *_ = build_core(tmp_path)
    response, _thread = core.chat(SaiRequest(input=TURN_TEXT), async_cognition=True)
    job_id = response.metadata["cognition"]["job_id"]
    _fail_appends(monkeypatch, *failing)
    worker = CognitionWorker(core=core, poll_interval_s=0.01)
    worker.start()
    try:
        deadline = time.time() + 10
        while time.time() < deadline and _status(core, job_id) != JOB_SUCCEEDED:
            time.sleep(0.01)
        assert worker.is_running
        assert _status(core, job_id) == JOB_SUCCEEDED
    finally:
        worker.stop()


def test_a_change_that_was_not_written_is_not_visible(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = CognitionJobStore(persist_dir=tmp_path)
    job = _enqueue(store)
    _fail_appends(monkeypatch, 1)

    with pytest.raises(PersistenceError):
        store.mark_running(job.id)

    kept = store.get(job.id)
    assert kept is not None and (kept.status, kept.attempt_count, kept.started_at) == (JOB_PENDING, 0, None)


def test_the_wait_grows_while_every_append_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    core, *_ = build_core(tmp_path)
    core.chat(SaiRequest(input=TURN_TEXT), async_cognition=True)
    _fail_appends(monkeypatch, *range(1, 100))
    worker = CognitionWorker(core=core, poll_interval_s=1.0)
    waits: list[float] = []

    def wait(seconds: float) -> bool:
        waits.append(seconds)
        if len(waits) == 8:
            worker._stop_event.set()
        return worker._stop_event.is_set()

    monkeypatch.setattr(worker._stop_event, "wait", wait)
    worker._run_loop()
    assert waits == [2, 4, 8, 16, 32, 64, 64, 64]


def _rows(folder: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in (folder / "jobs.jsonl").read_text(encoding="utf-8").splitlines()]


def test_only_the_first_row_of_a_job_holds_the_turn(tmp_path: Path) -> None:
    store = CognitionJobStore(persist_dir=tmp_path)
    job = _enqueue(store)
    store.mark_running(job.id)
    store.update_phase(job.id, "growth", status="SUCCEEDED", summary={"created_ids": ["c1"]})

    first, *later = _rows(tmp_path)
    assert (first["user_text"], first["assistant_text"], first["knowledge_basis"]) == ("問題", "回答", [{"id": "k1"}])
    assert len(later) == 2
    for row in later:
        assert not {"user_text", "assistant_text", "knowledge_basis"} & row.keys()

    assert CognitionJobStore(persist_dir=tmp_path).get(job.id) == store.get(job.id)


def test_rows_without_a_version_still_load_and_can_be_continued(tmp_path: Path) -> None:
    old = {
        "id": "cogjob_old",
        "run_id": "run_old",
        "thread_id": "t",
        "workspace_id": "ws",
        "universe_id": "u",
        "created_at": "2026-12-01T00:00:00.000000+00:00",
        "updated_at": "2026-12-01T00:00:00.000000+00:00",
        "status": "PENDING",
        "attempt_count": 0,
        "current_phase": None,
        "phases": {"growth": {"status": "PENDING", "summary": None}},
        "provider": "alpha",
        "model": None,
        "error_class": None,
        "error_message": None,
        "not_before": None,
        "started_at": None,
        "completed_at": None,
        "elapsed_ms": {},
        "user_text": "舊問題",
        "assistant_text": "舊回答",
        "knowledge_basis": [{"id": "k0"}],
    }
    rows = [old, {**old, "status": "RUNNING", "attempt_count": 1}]
    (tmp_path / "jobs.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8"
    )

    store = CognitionJobStore(persist_dir=tmp_path)
    job = store.get("cogjob_old")
    assert job is not None and (job.status, job.attempt_count, job.user_text) == ("RUNNING", 1, "舊問題")

    store.requeue_pending("cogjob_old")
    assert "user_text" not in _rows(tmp_path)[-1]
    again = CognitionJobStore(persist_dir=tmp_path).get("cogjob_old")
    assert again is not None
    assert (again.status, again.user_text, again.assistant_text, again.knowledge_basis) == (
        "PENDING",
        "舊問題",
        "舊回答",
        [{"id": "k0"}],
    )


def test_a_row_whose_turn_is_lost_is_skipped(tmp_path: Path) -> None:
    store = CognitionJobStore(persist_dir=tmp_path)
    job = _enqueue(store)
    store.mark_running(job.id)
    file = tmp_path / "jobs.jsonl"
    file.write_text(file.read_text(encoding="utf-8").splitlines()[1] + "\n", encoding="utf-8")

    reloaded = CognitionJobStore(persist_dir=tmp_path)
    assert reloaded.get(job.id) is None
    assert reloaded.stats()["skipped_lines"] == 1
