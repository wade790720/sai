"""JOB-RETRY-TIMEOUT-001: timeout in a cognition job does not hop models on same-job retry.

Callers: pytest only (acceptance for CognitionWorker + provider_chain next-round).
No data/ I/O beyond tmp_path SAI_ROOT. No :8787. Mock providers only.

User instruction (verbatim contract): On timeout/5xx/disconnect: do NOT switch model
inside the same job's retries; mark for next-round worker scan after cooldown.
Quota exhaustion still walks chain. Failing mock tests: two-model chain, first
timeouts → same-job retry does not call second; call count unchanged; next round
after cooldown succeeds. Cover growth AND world routing.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from sai.models.schema import ModelResponse, ProviderErrorCode
from sai.runtime.cognition_worker import CognitionWorker
from sai.runtime.schema import SaiRequest
from tests.test_living_003 import concept, proposal
from tests.test_world_001e2 import TURN_TEXT, WORLD_PAYLOAD, build_core

pytestmark = pytest.mark.quick

TIMEOUT = ProviderErrorCode.TIMEOUT.value
QUOTA = ProviderErrorCode.QUOTA_EXHAUSTED.value
GROWTH_PAYLOAD = proposal(concepts=[concept("Alpha Idea")])


class TimeoutThenOkSpy:
    """Two-model alpha chain. First call to a1 times out once, then ok."""

    def __init__(self, *, payload: Any) -> None:
        self.providers = {n: SimpleNamespace(model=m) for n, m in (("alpha", "a1"), ("beta", "b1"), ("mock", "m"))}
        self.payload = payload
        self.calls: list[dict[str, Any]] = []
        self._a1_timeouts_left = 1

    def model_chain(self, name: str, capability: Any = None) -> list[str]:
        return {"alpha": ["a1", "a2"], "beta": ["b1"]}.get(name, [])

    def generate_request(
        self,
        request: Any,
        *,
        task_type: str = "default",
        provider: Any = None,
        allow_fallback: bool = True,
        model: Any = None,
        only_providers: Any = None,
        **_: Any,
    ) -> ModelResponse:
        name = provider or "beta"
        chosen = model or self.providers[name].model
        self.calls.append(
            {
                "provider": provider,
                "model": chosen,
                "allow_fallback": allow_fallback,
                "only_providers": only_providers,
            }
        )
        if name == "alpha" and chosen == "a1" and self._a1_timeouts_left > 0:
            self._a1_timeouts_left -= 1
            return ModelResponse(
                text="",
                provider=name,
                model=chosen,
                status="error",
                error="timeout",
                error_code=TIMEOUT,
            )
        return ModelResponse(text=json.dumps(self.payload), provider=name, model=chosen)


def _release_next_round(core: Any, job_id: str) -> Any:
    job = core.cognition_jobs.get(job_id)
    assert job is not None and job.not_before
    job.not_before = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(timespec="microseconds")
    return core.cognition_jobs._save(job)


def _run_timeout_next_round(tmp_path: Path, *, growth: bool) -> None:
    spy = TimeoutThenOkSpy(payload=GROWTH_PAYLOAD if growth else WORLD_PAYLOAD)
    if growth:
        core, _g, _w = build_core(tmp_path, growth_enabled=True)
        core.growth.router = spy
        core.growth.conversation_enabled = True
        quiet = TimeoutThenOkSpy(payload=WORLD_PAYLOAD)
        quiet._a1_timeouts_left = 0
        core.world.router = quiet
    else:
        core, _g, _w = build_core(tmp_path, growth_enabled=False)
        core.world.router = spy
    handle = core.handle

    def answered(request: SaiRequest) -> Any:
        response = handle(request)
        response.provider = "alpha"
        return response

    core.handle = answered  # type: ignore[method-assign]

    response, _thread = core.chat(SaiRequest(input=TURN_TEXT), async_cognition=True)
    job = core.cognition_jobs.get(response.metadata["cognition"]["job_id"])
    worker = CognitionWorker(core=core)

    first = worker.process_job(job)
    assert first.status == "PENDING"
    assert first.not_before
    assert TIMEOUT in (first.error_message or "")
    assert [c["model"] for c in spy.calls] == ["a1"]
    assert all(c["provider"] == "alpha" for c in spy.calls)
    calls_after_timeout = len(spy.calls)

    early = worker.process_job(first)
    assert early.status == "PENDING"
    assert early.not_before
    assert early.attempt_count == first.attempt_count
    assert len(spy.calls) == calls_after_timeout
    assert "a2" not in [c["model"] for c in spy.calls]
    pending_ids = {j.id for j in core.cognition_jobs.list_pending(workspace_id=core.workspace_id)}
    assert job.id not in pending_ids

    released = _release_next_round(core, job.id)
    done = worker.process_job(released)
    assert done.status == "SUCCEEDED"
    assert [c["model"] for c in spy.calls] == ["a1", "a1"]
    assert "a2" not in [c["model"] for c in spy.calls]


def test_growth_timeout_waits_for_next_round_without_hopping_models(tmp_path: Path) -> None:
    _run_timeout_next_round(tmp_path, growth=True)


def test_world_timeout_waits_for_next_round_without_hopping_models(tmp_path: Path) -> None:
    _run_timeout_next_round(tmp_path, growth=False)


def test_quota_still_walks_the_chain_inside_one_attempt(tmp_path: Path) -> None:
    from tests.test_growth_provider_bind_001 import ChainSpy, assert_only_alpha, core_answered_by_alpha

    spy = ChainSpy(alpha_fails=("a1",))
    core = core_answered_by_alpha(tmp_path, spy)
    response, _thread = core.chat(SaiRequest(input=TURN_TEXT), async_cognition=False)
    receipt = response.metadata["growth_receipt"]
    assert receipt["provider"] == "alpha" and receipt["model"] == "a2"
    assert [c["model"] for c in spy.calls] == ["a1", "a2"]
    assert_only_alpha(spy)


def test_cooldown_after_timeout_does_not_switch_in_walk() -> None:
    from sai.models.provider_chain import switches

    cooled = ModelResponse(
        text="",
        provider="alpha",
        model="a1",
        status="error",
        error="cooling",
        error_code=TIMEOUT,
        metadata={"cooldown": True},
    )
    assert switches(cooled) is False
    quota_cool = ModelResponse(
        text="",
        provider="alpha",
        model="a1",
        status="error",
        error="cooling",
        error_code=QUOTA,
        metadata={"cooldown": True},
    )
    assert switches(quota_cool) is True
