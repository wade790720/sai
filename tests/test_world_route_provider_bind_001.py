"""WORLD-ROUTE-PROVIDER-BIND-001: world routing binds to the provider that answered the turn.

Owner 2026-10-30 「回答那一家」: world routing runs after the answer, so it walks only the
answering provider's model chain. It never moves to another provider or to mock. A
timeout ends the walk (ADR-087). Mock providers and a provider spy only.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Optional

import pytest

from sai.models.schema import ModelResponse, ProviderErrorCode
from sai.runtime.cognition_worker import CognitionWorker
from sai.runtime.schema import SaiRequest
from tests.test_world_001e2 import TURN_TEXT, WORLD_PAYLOAD, build_core

pytestmark = pytest.mark.usefixtures("conversation_growth_on")

QUOTA = ProviderErrorCode.QUOTA_EXHAUSTED.value
TIMEOUT = ProviderErrorCode.TIMEOUT.value


class WorldSpy:
    """Two network providers. Records every call. Without a provider it routes to beta,
    which is what the normal extraction order would do here."""

    def __init__(self, *, alpha_fails: Optional[dict[str, str]] = None, barrier: Any = None) -> None:
        self.providers = {n: SimpleNamespace(model=m) for n, m in (("alpha", "a1"), ("beta", "b1"), ("mock", "m"))}
        self.alpha_fails = alpha_fails or {}
        self.barrier = barrier
        self.calls: list[dict[str, Any]] = []

    def model_chain(self, name: str, capability: Any = None) -> list[str]:
        return {"alpha": ["a1", "a2"], "beta": ["b1", "b2"]}.get(name, [])

    def generate_request(self, request: Any, *, task_type: str = "default", provider: Any = None,
                         allow_fallback: bool = True, model: Any = None, only_providers: Any = None,
                         **_: Any) -> ModelResponse:
        if self.barrier is not None:
            self.barrier.wait()  # both chats are in world routing at the same time
        name = provider or "beta"
        self.calls.append({"provider": provider, "model": model, "allow_fallback": allow_fallback,
                           "only_providers": only_providers, "thread": threading.current_thread().name})
        code = self.alpha_fails.get(model or "a1") if name == "alpha" else None
        if code:
            return ModelResponse(text="", provider=name, model=model, status="error", error=code, error_code=code)
        return ModelResponse(text=json.dumps(WORLD_PAYLOAD), provider=name,
                             model=model or self.providers[name].model)


def assert_only(spy: WorldSpy, provider: str) -> None:
    assert spy.calls, "world routing made no call"
    for call in spy.calls:
        assert call["provider"] == provider
        assert call["allow_fallback"] is False and call["only_providers"] == frozenset({provider})


def core_answered_by(tmp_path: Path, spy: WorldSpy, provider: Optional[str], *, prefer_mock: bool = True) -> Any:
    core, _g, _w = build_core(tmp_path, growth_enabled=False)  # only world routing calls a model
    core.world.router = spy
    core.prefer_mock = prefer_mock
    handle = core.handle

    def answered(request: SaiRequest) -> Any:
        response = handle(request)
        response.provider = provider  # the provider that answered this turn
        return response

    core.handle = answered  # type: ignore[method-assign]
    return core


def test_used_up_chain_fails_world_routing_and_never_calls_another_provider(tmp_path: Path) -> None:
    spy = WorldSpy(alpha_fails={"a1": QUOTA, "a2": QUOTA})
    core = core_answered_by(tmp_path, spy, "alpha")

    response, _thread = core.chat(SaiRequest(input=TURN_TEXT), async_cognition=False)

    assert response.status != "error" and response.text  # the answer is returned normally
    world = response.metadata["world"]
    assert world["ok"] is False and "model_chain_used_up at alpha" in world["error"]
    assert [c["model"] for c in spy.calls] == ["a1", "a2"]
    assert_only(spy, "alpha")


def test_world_routing_uses_the_answering_chain(tmp_path: Path) -> None:
    spy = WorldSpy(alpha_fails={"a1": QUOTA})
    core = core_answered_by(tmp_path, spy, "alpha")

    response, _thread = core.chat(SaiRequest(input=TURN_TEXT), async_cognition=False)

    world = response.metadata["world"]
    assert world["ran"] is True and world["provider"] == "alpha" and world["model"] == "a2"
    assert_only(spy, "alpha")


def test_background_world_routing_binds_to_the_provider_on_the_job(tmp_path: Path) -> None:
    spy = WorldSpy()
    core = core_answered_by(tmp_path, spy, "alpha")

    response, _thread = core.chat(SaiRequest(input=TURN_TEXT), async_cognition=True)
    job = core.cognition_jobs.get(response.metadata["cognition"]["job_id"])
    CognitionWorker(core=core).process_job(job)

    assert_only(spy, "alpha")


def test_an_unintended_mock_answer_skips_world_routing(tmp_path: Path) -> None:
    spy = WorldSpy()
    core = core_answered_by(tmp_path, spy, "mock", prefer_mock=False)  # every real provider failed

    response, _thread = core.chat(SaiRequest(input=TURN_TEXT), async_cognition=False)

    assert response.text and response.metadata["world"]["no_change_reason"] == "skipped_mock_answer"
    assert spy.calls == []


def test_an_unknown_provider_skips_world_routing(tmp_path: Path) -> None:
    spy = WorldSpy()
    core = core_answered_by(tmp_path, spy, "alpha")
    job = core.cognition_jobs.enqueue(run_id="run_old", thread_id="t", workspace_id=core.workspace_id,
                                      universe_id="u", user_text=TURN_TEXT, assistant_text="X is Y")
    assert job.provider is None  # a job saved before this ticket

    done = CognitionWorker(core=core).process_job(job)

    assert done.phases["world"]["summary"]["no_change_reason"] == "provider_unknown"
    assert spy.calls == []


def test_two_chats_at_once_each_bind_to_their_own_provider(tmp_path: Path) -> None:
    spy = WorldSpy(barrier=threading.Barrier(2, timeout=10))
    core = core_answered_by(tmp_path, spy, "alpha")
    results: dict[str, Any] = {}

    def turn(provider: str) -> None:
        results[provider] = core.run_post_turn_cognition(
            thread_id=f"t-{provider}", run_id=f"run-{provider}", user_text=TURN_TEXT,
            assistant_text="ok", provider=provider)

    threads = [threading.Thread(target=turn, args=(p,), name=p) for p in ("alpha", "beta")]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)

    assert {c["thread"] for c in spy.calls} == {"alpha", "beta"}
    for call in spy.calls:
        assert call["provider"] == call["thread"]
        assert call["only_providers"] == frozenset({call["thread"]})
    assert results["alpha"]["world"]["provider"] == "alpha" and results["beta"]["world"]["provider"] == "beta"


def test_a_timeout_does_not_move_to_a_second_model(tmp_path: Path) -> None:
    spy = WorldSpy(alpha_fails={"a1": TIMEOUT})
    core = core_answered_by(tmp_path, spy, "alpha")

    response, _thread = core.chat(SaiRequest(input=TURN_TEXT), async_cognition=False)

    assert response.text
    world = response.metadata["world"]
    assert world["ok"] is False and f"{TIMEOUT} at alpha" in world["error"]
    assert [c["model"] for c in spy.calls] == ["a1"]  # a request is never paid twice
    assert_only(spy, "alpha")
