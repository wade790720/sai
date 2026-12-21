"""Growth from chat turns has a switch; it is off by default and the world phase runs either way."""

from __future__ import annotations

from sai.runtime.cognition_job import JOB_SUCCEEDED, PHASE_GROWTH, PHASE_SUCCEEDED, PHASE_WORLD
from sai.runtime.cognition_worker import CognitionWorker
from sai.runtime.core import SaiCore
from sai.runtime.growth_service import GrowthService, conversation_growth_enabled_from_config
from sai.runtime.schema import SaiRequest
from tests.growth_rows import candidate_rows
from tests.http_json import _call
from tests.test_reset_context_workspace import _serve


def test_conversation_growth_is_off_by_default_and_runs_when_on():
    from tests.test_living_003 import FakeRouter, concept, proposal

    assert conversation_growth_enabled_from_config() is False
    off = GrowthService(workspace_id="ws", router=FakeRouter(proposal(concepts=[concept("Runway")])), enabled=True)
    out = off.from_conversation(thread_id="thr_1", run_id="run_1", user_text="u", assistant_text="a")
    assert out.ok and not out.ran and out.no_change_reason == "conversation growth is switched off"
    assert candidate_rows(off) == []

    on = GrowthService(
        workspace_id="ws",
        router=FakeRouter(proposal(concepts=[concept("Runway")])),
        enabled=True,
        conversation_enabled=True,
    )
    assert on.from_conversation(thread_id="thr_1", run_id="run_1", user_text="u", assistant_text="a").created


def test_world_phase_still_runs_with_conversation_growth_off(tmp_path):
    from tests.test_world_001e2 import TURN_TEXT, build_core

    core, growth_router, world_router = build_core(tmp_path)
    assert core.growth.conversation_enabled is False
    response, _ = core.chat(SaiRequest(input=TURN_TEXT), async_cognition=True)
    job = CognitionWorker(core=core).process_job(core.cognition_jobs.get(response.metadata["cognition"]["job_id"]))
    assert job.status == JOB_SUCCEEDED
    assert job.phases[PHASE_GROWTH]["summary"]["ran"] is False
    assert job.phases[PHASE_WORLD]["status"] == PHASE_SUCCEEDED
    assert len(growth_router.requests) == 0 and len(world_router.requests) == 1


def test_flag_is_reported(monkeypatch):
    core = SaiCore(prefer_mock=True, development_mode=True, workspace_id="workspace.local-default")
    httpd, base = _serve(monkeypatch, core)
    try:
        assert _call("GET", f"{base}/v1/universe")[1]["growth"]["conversation_enabled"] is False
    finally:
        httpd.shutdown()
