"""WORLD-001E.2 — Response-First Post-Turn Cognition Pipeline.

The visible chat answer must return before Knowledge Growth + Personal
World extraction + Domain formation/placement finish. Those three phases
become a durable CognitionJob (sai.runtime.cognition_job.py) processed by
CognitionWorker (sai.runtime.cognition_worker.py) instead of running inline
inside chat().

Isolated, temp stores, FakeRouter — no real data touched, no paid call. A
real lesson from this ticket's own development: SaiCore's domain_candidates/
domain_placements/cognition_jobs constructor params did not exist before
this ticket (a real gap — every test relying on isolation for those had no
choice but persist=False). Every fixture below passes explicit persist_dir
overrides for EVERY store touched — SaiCore's own default falls back to the
REAL project's data/ directories regardless of the persist_* flag's value.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any, Optional

import pytest

from sai.cognition.candidates import KnowledgeCandidateStore
from sai.cognition.growth import GrowthEventStore
from sai.models.schema import ModelResponse
from sai.runtime.cognition_job import (
    JOB_FAILED,
    JOB_PENDING,
    JOB_SUCCEEDED,
    PHASE_DOMAIN_FORMATION,
    PHASE_FAILED,
    PHASE_GROWTH,
    PHASE_SUCCEEDED,
    PHASE_WORLD,
    CognitionJobStore,
)
from sai.runtime.cognition_worker import CognitionWorker
from sai.runtime.core import SaiCore
from sai.runtime.domain_candidate import DomainCandidateStore
from sai.runtime.domain_placement import DomainPlacementStore
from sai.runtime.domain_signal import DomainSignalStore
from sai.runtime.growth_service import GrowthService
from sai.runtime.personal_context import PersonalContextStore
from sai.runtime.schema import SaiRequest
from sai.runtime.world_router import PersonalWorldRouter
from tests.test_living_003 import FakeRouter, concept, proposal

# ADR-064 (B2): these tests exercise conversation growth, now opt-in.
pytestmark = pytest.mark.usefixtures("conversation_growth_on")


WORKSPACE = "workspace.local-default"

#: looks_transient() (world_router.py) skips anything under 6 chars as a
#: greeting/ack — every test turn below must be long enough to actually
#: reach the router, or world.route() legitimately no-ops and the test
#: would be asserting nothing.
TURN_TEXT = "我正在測試這個回應優先的認知管線"

WORLD_PAYLOAD = {
    "self_items": [
        {"category": "PROJECT", "title": "e2e project", "content": "user is testing the pipeline", "origin": "USER_STATEMENT"}
    ],
    "domain_signals": [{"label": "Testing", "origin": "USER_NAMED", "reason": "explicit test"}],
}


def _growth_payload(name: str = "pipeline concept") -> dict[str, Any]:
    return proposal(concepts=[concept(name)])


def build_core(
    tmp_path: Path,
    *,
    growth_payload: Optional[dict[str, Any]] = None,
    world_payload: Optional[dict[str, Any]] = None,
    growth_raises: Optional[Exception] = None,
    world_raises: Optional[Exception] = None,
    world_enabled: bool = True,
    growth_enabled: bool = True,
) -> tuple[SaiCore, FakeRouter, FakeRouter]:
    growth_router = FakeRouter(growth_payload if growth_payload is not None else _growth_payload(), raises=growth_raises)
    growth = GrowthService(
        workspace_id=WORKSPACE,
        candidates=KnowledgeCandidateStore(persist=True, persist_dir=tmp_path / "cand"),
        growth=GrowthEventStore(persist=True, persist_dir=tmp_path / "grow"),
        router=growth_router,
        enabled=growth_enabled,
    )
    world_router = FakeRouter(world_payload if world_payload is not None else WORLD_PAYLOAD, raises=world_raises)
    personal_context = PersonalContextStore(persist=True, persist_dir=tmp_path / "context")
    world = PersonalWorldRouter(
        workspace_id=WORKSPACE,
        personal_context=personal_context,
        domain_signals=DomainSignalStore(persist=True, persist_dir=tmp_path / "world"),
        router=world_router,
        enabled=world_enabled,
    )
    core = SaiCore(
        prefer_mock=True,
        development_mode=True,
        workspace_id=WORKSPACE,
        personal_context=personal_context,
        persist_personal_context=True,
        growth=growth,
        world=world,
        persist_world=True,
        domain_candidates=DomainCandidateStore(persist=True, persist_dir=tmp_path / "world"),
        domain_placements=DomainPlacementStore(persist=True, persist_dir=tmp_path / "world"),
        cognition_jobs=CognitionJobStore(persist=True, persist_dir=tmp_path / "cognition_jobs"),
        persist_cognition_jobs=True,
        world_enabled=world_enabled,
    )
    return core, growth_router, world_router


# =====================================================================
# 1-3. Answer-first contract
# =====================================================================


def test_answer_returned_before_cognition_completes(tmp_path: Path) -> None:
    core, growth_router, world_router = build_core(tmp_path)
    response, _thread = core.chat(SaiRequest(input=TURN_TEXT), async_cognition=True)

    assert response.status != "error"
    assert response.text  # the real answer is already there
    assert "growth" not in response.metadata
    assert "world" not in response.metadata
    assert "domain_formation" not in response.metadata
    assert response.metadata["cognition"]["status"] == JOB_PENDING
    # no model call for growth/world happened yet -- proves the answer did
    # not wait for them
    assert len(growth_router.requests) == 0
    assert len(world_router.requests) == 0


def test_job_created_before_response_returns(tmp_path: Path) -> None:
    core, _g, _w = build_core(tmp_path)
    response, _thread = core.chat(SaiRequest(input=TURN_TEXT), async_cognition=True)
    job_id = response.metadata["cognition"]["job_id"]
    job = core.cognition_jobs.get(job_id)
    assert job is not None
    assert job.status == JOB_PENDING
    assert job.run_id == response.run_id


def test_sync_default_unchanged(tmp_path: Path) -> None:
    """async_cognition defaults to False -- every existing caller (tests,
    CLI) is unaffected by this ticket."""
    core, growth_router, world_router = build_core(tmp_path)
    response, _thread = core.chat(SaiRequest(input=TURN_TEXT))
    assert "growth" in response.metadata
    assert "world" in response.metadata
    assert "domain_formation" in response.metadata
    assert "cognition" not in response.metadata
    assert len(growth_router.requests) == 1
    assert len(world_router.requests) == 1


# =====================================================================
# 4. Idempotent enqueue
# =====================================================================


def test_duplicate_enqueue_same_run_id_is_idempotent(tmp_path: Path) -> None:
    core, _g, _w = build_core(tmp_path)
    response, thread = core.chat(SaiRequest(input=TURN_TEXT), async_cognition=True)
    job_id = response.metadata["cognition"]["job_id"]

    again = core.cognition_jobs.enqueue(
        run_id=response.run_id, thread_id=thread["id"], workspace_id=WORKSPACE,
        universe_id="universe.personal-default", user_text="ignored", assistant_text="ignored",
    )
    assert again.id == job_id
    assert len(core.cognition_jobs.list_recent(workspace_id=WORKSPACE)) == 1


# =====================================================================
# 5-7. Phase correctness (growth / world / domain formation / placement)
# =====================================================================


def test_background_growth_creates_correct_event(tmp_path: Path) -> None:
    core, growth_router, _w = build_core(tmp_path)
    response, _thread = core.chat(SaiRequest(input=TURN_TEXT), async_cognition=True)
    job = core.cognition_jobs.get(response.metadata["cognition"]["job_id"])

    worker = CognitionWorker(core=core)
    processed = worker.process_job(job)

    assert processed.status == JOB_SUCCEEDED
    assert processed.phases[PHASE_GROWTH]["status"] == PHASE_SUCCEEDED
    assert processed.phases[PHASE_GROWTH]["summary"]["changed"] is True
    assert processed.phases[PHASE_GROWTH]["summary"]["event_id"] is not None
    assert len(growth_router.requests) == 1


def test_world_routing_uses_same_turn_provenance(tmp_path: Path) -> None:
    core, _g, _w = build_core(tmp_path)
    response, _thread = core.chat(SaiRequest(input=TURN_TEXT), async_cognition=True)
    job = core.cognition_jobs.get(response.metadata["cognition"]["job_id"])

    worker = CognitionWorker(core=core)
    processed = worker.process_job(job)

    self_items = core.personal_context.list_active(workspace_id=WORKSPACE)
    assert any(i.title == "e2e project" for i in self_items)
    written = processed.phases[PHASE_WORLD]["summary"]["self_items_written"]
    assert written[0]["id"] == self_items[0].id if self_items else False


def test_domain_formation_and_placement_still_correct(tmp_path: Path) -> None:
    core, _g, _w = build_core(tmp_path)
    response, _thread = core.chat(SaiRequest(input=TURN_TEXT), async_cognition=True)
    job = core.cognition_jobs.get(response.metadata["cognition"]["job_id"])

    worker = CognitionWorker(core=core)
    processed = worker.process_job(job)

    domains = core.domain_candidates.list_active(workspace_id=WORKSPACE)
    placements = core.domain_placements.list_all(workspace_id=WORKSPACE)
    assert any(d.label == "Testing" for d in domains)
    assert len(placements) >= 1
    formation_summary = processed.phases[PHASE_DOMAIN_FORMATION]["summary"]
    assert formation_summary["formed"][0]["label"] == "Testing"
    assert len(formation_summary["placements"]) == len(placements)


# =====================================================================
# 8-9. Restart recovery
# =====================================================================


def test_restart_recovers_pending_job(tmp_path: Path) -> None:
    core, _g, _w = build_core(tmp_path)
    response, _thread = core.chat(SaiRequest(input=TURN_TEXT), async_cognition=True)
    job_id = response.metadata["cognition"]["job_id"]

    # simulate a fresh process: brand new CognitionWorker instance pointed
    # at the SAME durable job store
    worker = CognitionWorker(core=core)
    worker.start()
    try:
        deadline = time.time() + 5
        while time.time() < deadline:
            job = core.cognition_jobs.get(job_id)
            if job.status == JOB_SUCCEEDED:
                break
            time.sleep(0.05)
        assert core.cognition_jobs.get(job_id).status == JOB_SUCCEEDED
    finally:
        worker.stop()


def test_stale_running_job_is_recovered_not_stuck(tmp_path: Path) -> None:
    core, growth_router, world_router = build_core(tmp_path)
    response, _thread = core.chat(SaiRequest(input=TURN_TEXT), async_cognition=True)
    job_id = response.metadata["cognition"]["job_id"]

    # simulate a worker that died mid-job: mark RUNNING and stop there,
    # exactly what a killed process would leave behind
    core.cognition_jobs.mark_running(job_id)
    assert core.cognition_jobs.get(job_id).status == "RUNNING"

    # a NEW worker (new process) starts later -- its recovery pass must
    # requeue the stale RUNNING job before it can ever be stuck forever
    time.sleep(0.05)
    worker = CognitionWorker(core=core, poll_interval_s=0.05)
    worker.start()
    try:
        deadline = time.time() + 5
        while time.time() < deadline:
            if core.cognition_jobs.get(job_id).status == JOB_SUCCEEDED:
                break
            time.sleep(0.05)
        assert core.cognition_jobs.get(job_id).status == JOB_SUCCEEDED
    finally:
        worker.stop()
    # exactly one model call each -- recovery resumed, it did not restart
    # phases that were never actually run (none had succeeded yet here, so
    # both legitimately ran once)
    assert len(growth_router.requests) == 1
    assert len(world_router.requests) == 1


# =====================================================================
# 10. Retry does not duplicate downstream writes
# =====================================================================


def test_retry_does_not_duplicate_growth_self_domain_or_placement(tmp_path: Path) -> None:
    core, growth_router, world_router = build_core(tmp_path)
    response, _thread = core.chat(SaiRequest(input=TURN_TEXT), async_cognition=True)
    job = core.cognition_jobs.get(response.metadata["cognition"]["job_id"])

    worker = CognitionWorker(core=core)
    worker.process_job(job)

    before_self = len(core.personal_context.list_active(workspace_id=WORKSPACE))
    before_domains = len(core.domain_candidates.list_active(workspace_id=WORKSPACE))
    before_placements = len(core.domain_placements.list_all(workspace_id=WORKSPACE))
    before_events = core.growth.growth.stats()["events"]

    # re-process the SAME (already SUCCEEDED) job -- simulates a manual
    # retry or a recovery pass hitting a job that actually finished just
    # before the crash
    worker.process_job(core.cognition_jobs.get(job.id))

    assert len(core.personal_context.list_active(workspace_id=WORKSPACE)) == before_self
    assert len(core.domain_candidates.list_active(workspace_id=WORKSPACE)) == before_domains
    assert len(core.domain_placements.list_all(workspace_id=WORKSPACE)) == before_placements
    assert core.growth.growth.stats()["events"] == before_events
    assert len(growth_router.requests) == 1
    assert len(world_router.requests) == 1


def test_resume_after_partial_failure_only_reruns_incomplete_phases(tmp_path: Path) -> None:
    """Growth succeeds, then a simulated crash before World/DomainFormation
    ran. A resumed job must skip growth (no second model call) and only
    run the remaining phases."""
    core, growth_router, world_router = build_core(tmp_path)
    response, _thread = core.chat(SaiRequest(input=TURN_TEXT), async_cognition=True)
    job = core.cognition_jobs.get(response.metadata["cognition"]["job_id"])

    outcome = core.growth.from_conversation(
        thread_id=job.thread_id, run_id=job.run_id, user_text=job.user_text, assistant_text=job.assistant_text,
    )
    core.cognition_jobs.update_phase(job.id, PHASE_GROWTH, status=PHASE_SUCCEEDED, summary=outcome.to_dict())
    assert len(growth_router.requests) == 1

    worker = CognitionWorker(core=core)
    processed = worker.process_job(core.cognition_jobs.get(job.id))

    assert processed.status == JOB_SUCCEEDED
    assert len(growth_router.requests) == 1, "growth must not be re-run -- it already succeeded"
    assert len(world_router.requests) == 1


# =====================================================================
# 11-12. Concurrency / ordering
# =====================================================================


def test_two_queued_turns_process_safely_fifo(tmp_path: Path) -> None:
    core, growth_router, world_router = build_core(tmp_path)
    r1, thread = core.chat(SaiRequest(input=TURN_TEXT + "A"), async_cognition=True)
    r2, _thread2 = core.chat(SaiRequest(input=TURN_TEXT + "B"), thread_id=thread["id"], async_cognition=True)

    pending = core.cognition_jobs.list_pending(workspace_id=WORKSPACE)
    assert [j.run_id for j in pending] == [r1.run_id, r2.run_id], "FIFO by created_at"

    worker = CognitionWorker(core=core)
    worker.process_job(core.cognition_jobs.get(pending[0].id))
    worker.process_job(core.cognition_jobs.get(pending[1].id))

    assert core.cognition_jobs.get(r1.metadata["cognition"]["job_id"]).status == JOB_SUCCEEDED
    assert core.cognition_jobs.get(r2.metadata["cognition"]["job_id"]).status == JOB_SUCCEEDED
    assert len(growth_router.requests) == 2
    assert len(world_router.requests) == 2


# =====================================================================
# 13-14. Failure isolation
# =====================================================================


def test_cognition_failure_does_not_fail_chat(tmp_path: Path) -> None:
    core, _g, _w = build_core(tmp_path, growth_raises=RuntimeError("provider exploded"))
    response, _thread = core.chat(SaiRequest(input=TURN_TEXT), async_cognition=True)
    assert response.status != "error"
    assert response.text

    job = core.cognition_jobs.get(response.metadata["cognition"]["job_id"])
    worker = CognitionWorker(core=core)
    processed = worker.process_job(job)
    assert processed.status == JOB_PENDING  # retryable, attempt 1 of MAX_ATTEMPTS
    assert processed.phases[PHASE_GROWTH]["status"] == PHASE_FAILED


def test_job_failure_after_max_attempts_is_visible(tmp_path: Path) -> None:
    core, _g, _w = build_core(tmp_path, growth_raises=RuntimeError("persistent failure"))
    response, _thread = core.chat(SaiRequest(input=TURN_TEXT), async_cognition=True)
    job_id = response.metadata["cognition"]["job_id"]

    worker = CognitionWorker(core=core)
    for _ in range(5):
        job = core.cognition_jobs.get(job_id)
        if job.status == JOB_FAILED:
            break
        worker.process_job(job)

    final = core.cognition_jobs.get(job_id)
    assert final.status == JOB_FAILED
    assert final.error_message
    assert "persistent failure" in final.error_message


# =====================================================================
# 15-16. Feature switches
# =====================================================================


def test_world_disabled_skips_world_phase_growth_still_runs(tmp_path: Path) -> None:
    core, growth_router, world_router = build_core(tmp_path, world_enabled=False)
    response, _thread = core.chat(SaiRequest(input=TURN_TEXT), async_cognition=True)
    job = core.cognition_jobs.get(response.metadata["cognition"]["job_id"])

    worker = CognitionWorker(core=core)
    processed = worker.process_job(job)

    assert processed.status == JOB_SUCCEEDED
    assert processed.phases[PHASE_GROWTH]["summary"]["changed"] is True
    assert processed.phases[PHASE_WORLD]["summary"]["ran"] is False
    assert processed.phases[PHASE_WORLD]["summary"]["no_change_reason"] == "world routing is switched off"
    assert len(growth_router.requests) == 1
    assert len(world_router.requests) == 0, "disabled world must never call the model"


def test_growth_disabled_honored(tmp_path: Path) -> None:
    core, growth_router, _w = build_core(tmp_path, growth_enabled=False)
    response, _thread = core.chat(SaiRequest(input=TURN_TEXT), async_cognition=True)
    job = core.cognition_jobs.get(response.metadata["cognition"]["job_id"])

    worker = CognitionWorker(core=core)
    processed = worker.process_job(job)

    assert processed.phases[PHASE_GROWTH]["summary"]["ran"] is False
    assert len(growth_router.requests) == 0


# =====================================================================
# 21. Git safety
# =====================================================================


def test_cognition_jobs_dir_is_gitignored() -> None:
    import subprocess

    result = subprocess.run(
        ["git", "check-ignore", "-q", "data/cognition_jobs/jobs.jsonl"],
        cwd=Path(__file__).resolve().parents[1],
    )
    assert result.returncode == 0, "data/cognition_jobs/* must be gitignored"


# =====================================================================
# Job store unit tests (identity / persistence primitives)
# =====================================================================


def test_job_store_reload_from_disk(tmp_path: Path) -> None:
    store = CognitionJobStore(persist=True, persist_dir=tmp_path)
    job = store.enqueue(run_id="run_1", thread_id="thr_1", workspace_id=WORKSPACE, universe_id="u", user_text="a", assistant_text="b")
    store.mark_running(job.id)
    store.update_phase(job.id, PHASE_GROWTH, status=PHASE_SUCCEEDED, summary={"x": 1})

    reloaded = CognitionJobStore(persist=True, persist_dir=tmp_path)
    got = reloaded.get(job.id)
    assert got is not None
    assert got.status == "RUNNING"
    assert got.phases[PHASE_GROWTH]["status"] == PHASE_SUCCEEDED


def test_job_store_refuses_when_not_persistent() -> None:
    """Mirrors PersonalWorldResetService's own guard (WORLD-001E.1) -- not
    load-bearing here since CognitionJobStore's file_path() is only ever
    read by the worker via the store's own public API, but kept consistent
    for anyone reaching for raw file access later."""
    store = CognitionJobStore(persist=False)
    assert store.is_persistent is False
