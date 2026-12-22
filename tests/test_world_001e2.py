"""WORLD-001E.2: Response-First Post-Turn Cognition Pipeline.

The chat answer returns before Knowledge Growth, Personal World extraction
and Domain formation/placement finish. Those phases run as a durable
CognitionJob (sai.runtime.cognition_job.py) in CognitionWorker
(sai.runtime.cognition_worker.py), not inline in chat().
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from sai.cognition.candidates import KnowledgeCandidateStore
from sai.cognition.growth import GrowthEventStore
from sai.models.call_log import CallScope, current_scope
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

TURN_TEXT = "我正在測試這個回應優先的認知管線"

WORLD_PAYLOAD = {
    "self_items": [
        {
            "category": "PROJECT",
            "title": "e2e project",
            "content": "user is testing the pipeline",
            "origin": "USER_STATEMENT",
            "sensitive": False,
        }
    ],
    "domain_signals": [{"label": "Testing", "origin": "USER_NAMED", "reason": "explicit test"}],
}


def _growth_payload(name: str = "pipeline concept") -> dict[str, Any]:
    return proposal(concepts=[concept(name)])


def build_core(
    tmp_path: Path,
    *,
    growth_payload: dict[str, Any] | None = None,
    world_payload: dict[str, Any] | None = None,
    growth_raises: Exception | None = None,
    world_raises: Exception | None = None,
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


def test_answer_returned_before_cognition_completes(tmp_path: Path) -> None:
    core, growth_router, world_router = build_core(tmp_path)
    response, _thread = core.chat(SaiRequest(input=TURN_TEXT), async_cognition=True)

    assert response.status != "error"
    assert response.text
    assert "growth" not in response.metadata
    assert "world" not in response.metadata
    assert "domain_formation" not in response.metadata
    assert response.metadata["cognition"]["status"] == JOB_PENDING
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
    core, growth_router, world_router = build_core(tmp_path)
    response, _thread = core.chat(SaiRequest(input=TURN_TEXT))
    assert "growth" in response.metadata
    assert "world" in response.metadata
    assert "domain_formation" in response.metadata
    assert "cognition" not in response.metadata
    assert len(growth_router.requests) == 1
    assert len(world_router.requests) == 1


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


def test_restart_recovers_pending_job(tmp_path: Path) -> None:
    core, _g, _w = build_core(tmp_path)
    response, _thread = core.chat(SaiRequest(input=TURN_TEXT), async_cognition=True)
    job_id = response.metadata["cognition"]["job_id"]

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

    core.cognition_jobs.mark_running(job_id)
    assert core.cognition_jobs.get(job_id).status == "RUNNING"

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
    assert len(growth_router.requests) == 1
    assert len(world_router.requests) == 1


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

    worker.process_job(core.cognition_jobs.get(job.id))

    assert len(core.personal_context.list_active(workspace_id=WORKSPACE)) == before_self
    assert len(core.domain_candidates.list_active(workspace_id=WORKSPACE)) == before_domains
    assert len(core.domain_placements.list_all(workspace_id=WORKSPACE)) == before_placements
    assert core.growth.growth.stats()["events"] == before_events
    assert len(growth_router.requests) == 1
    assert len(world_router.requests) == 1


def test_resume_after_partial_failure_only_reruns_incomplete_phases(tmp_path: Path) -> None:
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


def test_cognition_failure_does_not_fail_chat(tmp_path: Path) -> None:
    core, _g, _w = build_core(tmp_path, growth_raises=RuntimeError("provider exploded"))
    response, _thread = core.chat(SaiRequest(input=TURN_TEXT), async_cognition=True)
    assert response.status != "error"
    assert response.text

    job = core.cognition_jobs.get(response.metadata["cognition"]["job_id"])
    worker = CognitionWorker(core=core)
    processed = worker.process_job(job)
    assert processed.status == JOB_PENDING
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


def test_cognition_jobs_dir_is_gitignored() -> None:
    import subprocess

    result = subprocess.run(
        ["git", "check-ignore", "-q", "data/cognition_jobs/jobs.jsonl"],
        cwd=Path(__file__).resolve().parents[1],
    )
    assert result.returncode == 0, "data/cognition_jobs/* must be gitignored"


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
    store = CognitionJobStore(persist=False)
    assert store.is_persistent is False


class _ScopeRouter(FakeRouter):
    def generate_request(self, request: Any, **kwargs: Any) -> ModelResponse:
        self.scope = current_scope()
        return super().generate_request(request, **kwargs)


def test_the_model_calls_of_a_job_are_logged_under_its_turn(tmp_path: Path) -> None:
    core, *_ = build_core(tmp_path)
    core.growth.router, core.world.router = growth, world = _ScopeRouter(_growth_payload()), _ScopeRouter(WORLD_PAYLOAD)
    response, _thread = core.chat(SaiRequest(input=TURN_TEXT), async_cognition=True)
    job = core.cognition_jobs.get(response.metadata["cognition"]["job_id"])
    assert job is not None

    assert CognitionWorker(core=core).process_job(job).status == JOB_SUCCEEDED

    expected = (response.run_id, "post_turn")
    assert [(s.run_id, s.stage) for s in (growth.scope, world.scope)] == [expected, expected]
    assert current_scope() == CallScope()


@pytest.mark.parametrize("fails", [False, True])
def test_a_job_shadow_places_its_new_concepts_and_survives_a_failure(tmp_path: Path, fails: bool) -> None:
    core, *_ = build_core(tmp_path)
    placed: list[tuple[str, str]] = []

    def domain_placement(title: str, _summary: str, _domains: Any, _baseline: Any, *, run_id: str) -> None:
        placed.append((title, run_id))
        if fails:
            raise RuntimeError("shadow down")

    core.domain_formation.reflex = SimpleNamespace(domain_placement=domain_placement)
    response, _thread = core.chat(SaiRequest(input=TURN_TEXT), async_cognition=True)
    job = core.cognition_jobs.get(response.metadata["cognition"]["job_id"])
    assert job is not None

    assert CognitionWorker(core=core).process_job(job).status == JOB_SUCCEEDED
    assert placed == [("pipeline concept", response.run_id)]
