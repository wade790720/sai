"""GROWTH-PROVIDER-BIND-001: growth binds to the provider that answered the turn.

Owner 2026-10-30: chat-turn growth walks only the answering provider's model chain.
A used-up chain fails growth with a reason; the answer is unaffected. Source
activation binds to the library grant's provider (ADR-087). Mock providers only.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from sai.models.schema import ModelResponse, ProviderErrorCode
from sai.runtime.cognition_worker import CognitionWorker
from sai.runtime.schema import SaiRequest
from tests.test_living_003 import concept, proposal, service
from tests.test_world_001e2 import TURN_TEXT, build_core

PAYLOAD = proposal(concepts=[concept("Alpha Idea")])
QUOTA = ProviderErrorCode.QUOTA_EXHAUSTED.value


class ChainSpy:
    def __init__(self, *, alpha_fails: tuple[str, ...] = ()) -> None:
        self.providers = {n: SimpleNamespace(model=m) for n, m in (("alpha", "a1"), ("beta", "b1"), ("mock", "m"))}
        self.alpha_fails = alpha_fails
        self.calls: list[dict[str, Any]] = []

    def model_chain(self, name: str, capability: Any = None) -> list[str]:
        return {"alpha": ["a1", "a2"], "beta": ["b1"]}.get(name, [])

    def generate_request(self, request: Any, *, task_type: str = "default", provider: Any = None,
                         allow_fallback: bool = True, model: Any = None, only_providers: Any = None,
                         **_: Any) -> ModelResponse:
        name = provider or "beta"
        self.calls.append({"provider": provider, "model": model, "allow_fallback": allow_fallback,
                           "only_providers": only_providers})
        if name == "alpha" and (model or "a1") in self.alpha_fails:
            return ModelResponse(text="", provider=name, model=model, status="error", error="quota",
                                 error_code=QUOTA)
        return ModelResponse(text=json.dumps(PAYLOAD), provider=name, model=model or self.providers[name].model)


def assert_only_alpha(spy: ChainSpy) -> None:
    assert spy.calls, "growth made no call"
    for call in spy.calls:
        assert call["provider"] == "alpha"
        assert call["allow_fallback"] is False and call["only_providers"] == frozenset({"alpha"})


def core_answered_by_alpha(tmp_path: Path, spy: ChainSpy, monkeypatch: pytest.MonkeyPatch) -> Any:
    core, _g, _w = build_core(tmp_path)
    core.growth.router = spy
    core.growth.conversation_enabled = True
    handle = core.handle

    def answered_by_alpha(request: SaiRequest, session: Any = None) -> Any:
        response = handle(request, session)
        response.provider = "alpha"
        return response

    monkeypatch.setattr(core, "handle", answered_by_alpha)
    return core


def test_used_up_chain_fails_growth_and_never_calls_another_provider(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    spy = ChainSpy(alpha_fails=("a1", "a2"))
    core = core_answered_by_alpha(tmp_path, spy, monkeypatch)

    response, _thread = core.chat(SaiRequest(input=TURN_TEXT), async_cognition=False)

    assert response.status != "error" and response.text
    growth = response.metadata["growth"]
    assert growth["ok"] is False and "model_chain_used_up" in growth["error"]
    assert growth["provider"] == "alpha" and "growth_receipt" not in response.metadata
    assert [c["model"] for c in spy.calls] == ["a1", "a2"]
    assert_only_alpha(spy)


def test_growth_uses_the_answering_chain_and_records_the_model(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    spy = ChainSpy(alpha_fails=("a1",))
    core = core_answered_by_alpha(tmp_path, spy, monkeypatch)

    response, _thread = core.chat(SaiRequest(input=TURN_TEXT), async_cognition=False)

    receipt = response.metadata["growth_receipt"]
    assert receipt["provider"] == "alpha" and receipt["model"] == "a2"
    assert_only_alpha(spy)


def test_background_growth_binds_to_the_provider_stored_on_the_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    spy = ChainSpy()
    core = core_answered_by_alpha(tmp_path, spy, monkeypatch)

    response, _thread = core.chat(SaiRequest(input=TURN_TEXT), async_cognition=True)
    job = core.cognition_jobs.get(response.metadata["cognition"]["job_id"])
    assert job.provider == "alpha"
    CognitionWorker(core=core).process_job(job)

    assert_only_alpha(spy)


def core_answered_by(
    tmp_path: Path, spy: ChainSpy, provider: str, monkeypatch: pytest.MonkeyPatch, *, prefer_mock: bool
) -> Any:
    core = core_answered_by_alpha(tmp_path, spy, monkeypatch)
    handle = core.handle

    def answered(request: SaiRequest, session: Any = None) -> Any:
        response = handle(request, session)
        response.provider = provider
        return response

    core.handle = answered
    core.prefer_mock = prefer_mock
    return core


def test_an_unintended_mock_answer_skips_growth(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    spy = ChainSpy()
    core = core_answered_by(tmp_path, spy, "mock", monkeypatch, prefer_mock=False)

    response, _thread = core.chat(SaiRequest(input=TURN_TEXT), async_cognition=False)

    assert response.text and response.metadata["growth"]["no_change_reason"] == "skipped_mock_answer"
    assert spy.calls == []


def test_an_intended_mock_run_still_grows(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    spy = ChainSpy()
    core = core_answered_by(tmp_path, spy, "mock", monkeypatch, prefer_mock=True)

    response, _thread = core.chat(SaiRequest(input=TURN_TEXT), async_cognition=False)

    assert response.metadata["growth"]["ran"] is True
    assert {c["provider"] for c in spy.calls} == {"mock"}


def test_an_old_job_without_a_provider_skips_growth(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    spy = ChainSpy()
    core = core_answered_by_alpha(tmp_path, spy, monkeypatch)
    job = core.cognition_jobs.enqueue(run_id="run_old", thread_id="t", workspace_id=core.workspace_id,
                                      universe_id="u", user_text="I like X", assistant_text="X is Y")
    assert job.provider is None

    done = CognitionWorker(core=core).process_job(job)

    assert done.phases["growth"]["summary"]["no_change_reason"] == "provider_unknown"
    assert spy.calls == []


def test_an_old_replay_without_a_provider_skips_growth(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    spy = ChainSpy()
    core = core_answered_by_alpha(tmp_path, spy, monkeypatch)
    response, _thread = core.chat(SaiRequest(input=TURN_TEXT), async_cognition=True, client_turn_id="ct-old")
    job = core.cognition_jobs.get(response.metadata["cognition"]["job_id"])
    assistant = next(m for m in core.conversations.list_messages(thread_id=_thread["id"]) if m.run_id == response.run_id)
    assistant.metadata.pop("post_turn_provider", None)
    core.cognition_jobs._current.pop(job.id)

    replay, _ = core.chat(SaiRequest(input=TURN_TEXT), async_cognition=True, client_turn_id="ct-old")
    again = core.cognition_jobs.get(replay.metadata["cognition"]["job_id"])
    assert again.provider is None
    done = CognitionWorker(core=core).process_job(again)

    assert done.phases["growth"]["summary"]["no_change_reason"] == "provider_unknown"
    assert spy.calls == []


def test_post_turn_provider_is_never_served(tmp_path: Path) -> None:
    from sai.runtime.conversation import PRIVATE_METADATA

    assert "post_turn_provider" in PRIVATE_METADATA


def test_source_activation_uses_the_grant_provider(tmp_path: Path) -> None:
    svc = service(tmp_path, PAYLOAD)
    spy = ChainSpy(alpha_fails=("a1",))
    svc.router = spy

    outcome = svc.from_activated_source(run_id="ing_run_1", text="Alpha Idea is a reusable principle.",
                                        source_ref="web:example", title="t",
                                        grant={"provider": "alpha", "chain": ["a1", "a2"]})

    assert outcome.ok and outcome.provider == "alpha" and outcome.model == "a2"
    assert [c["model"] for c in spy.calls] == ["a1", "a2"]
    assert_only_alpha(spy)
