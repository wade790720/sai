"""SAI-363: library uses follow Owner Settings order; GPT subscription can lead.

整編 / 整理 / 萃取 all go through active_answer_route(task_type=\"library\").
routing_rules.library omits codex_subscription, and _owner_sorted only reorders
names already in that list, so an enabled subscription never leads those previews.

Synthetic providers only. Tests set SAI_CODEX_SUBSCRIPTION=0, so the subscription
is injected as a fake (same pattern as test_model_chain_settings_001). No network.
No real keys. No :8787.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from sai.knowledge.activate_growth import preview as activate_preview
from sai.knowledge.library_reorg import LibraryReorg
from sai.models.provider_chain import LIBRARY_USES, answer_route, routing_task_type
from sai.models.routing import ModelRouter
from sai.models.schema import Capability, ModelRequest, ModelResponse, ProviderErrorCode
from tests.knowledge.test_library_reorg import FILES, _setup

pytestmark = pytest.mark.quick

SUB = "codex_subscription"


class _Fake:
    def __init__(self, name: str) -> None:
        self.name, self.model = name, f"{name}-m"

    def available(self) -> bool:
        return True

    def configured(self) -> bool:
        return True

    def generate_request(self, request: ModelRequest, **_: Any) -> ModelResponse:
        return ModelResponse(text="ok", provider=self.name, model=self.model, status="ok")


def _router_with(monkeypatch, configured: tuple[str, ...], *, with_sub: bool = False) -> ModelRouter:
    router = ModelRouter()
    keyed = set(configured)
    if with_sub:
        router.providers[SUB] = _Fake(SUB)
        keyed.add(SUB)
        for level in router.config.get("privacy_preference", {}).values():
            allow = level.get("allow")
            if isinstance(allow, list) and "anthropic" in allow and SUB not in allow:
                level["allow"] = [*allow, SUB]
    for name in router.providers:
        if name != "mock":
            monkeypatch.setattr(
                router.providers[name], "configured", lambda _n=name: _n in keyed, raising=False,
            )
            monkeypatch.setattr(
                router.providers[name], "available", lambda _n=name: _n in keyed, raising=False,
            )
    return router


def test_library_refine_purpose_maps_to_library_rule() -> None:
    assert "library_refine" in LIBRARY_USES
    assert routing_task_type("library_refine") == "library"


def test_subscription_on_first_leads_refine_reorg_and_essence(tmp_path: Path, monkeypatch) -> None:
    library, *_ = _setup(tmp_path, FILES)
    router = _router_with(
        monkeypatch, ("qwen", "openai", "anthropic", "groq", "kimi"), with_sub=True,
    )
    router.settings.update(SUB, enabled=True)
    router.settings.update_chain(order=[SUB, "qwen", "openai", "anthropic"], fallback={})
    router.apply_settings()

    assert router.active_answer_route(task_type="library")["provider"] == SUB
    assert LibraryReorg(library, router=router).preview()["provider"] == SUB
    assert activate_preview(
        router=router, sources=[{"id": "run1", "content_hash": "a" * 64}],
    )["provider"] == SUB
    provider, _model = answer_route(
        router, task_type="essence", capability=Capability.FAST.value,
    )
    assert provider == SUB
    provider, _model = answer_route(
        router, task_type="library_refine", capability=Capability.FAST.value,
    )
    assert provider == SUB


@pytest.mark.parametrize("model", ["", "gpt-5.5"])
@pytest.mark.parametrize("code, after", [
    (ProviderErrorCode.PROVIDER_ERROR, SUB), (ProviderErrorCode.TIMEOUT, SUB),
    (ProviderErrorCode.QUOTA_EXHAUSTED, "qwen"), (ProviderErrorCode.MALFORMED, "qwen"),
])
def test_subscription_leads_again_after_the_cooldown_of_a_passing_failure(monkeypatch, code, after, model) -> None:
    router = _router_with(monkeypatch, ("qwen",), with_sub=True)
    router.settings.update(SUB, enabled=True)
    router.settings.update_chain(order=[SUB, "qwen"], fallback={})
    router.apply_settings()
    router.providers[SUB].model = model
    clock = [1000.0]
    monkeypatch.setattr(router.health, "_clock", lambda: clock[0])

    def leads() -> str:
        return router.active_answer_route(chain=True, task_type="library")["provider"]

    router.health.record_success("qwen", router.model_chain("qwen")[0], latency_ms=1.0)
    assert leads() == SUB
    router.health.record_success(SUB, model, latency_ms=1.0)
    assert leads() == SUB
    clock[0] += 1
    router.health.record_failure(SUB, model, code=code.value)
    assert leads() == "qwen"
    clock[0] += 24 * 3600
    assert leads() == after


def test_subscription_off_falls_to_owner_next(tmp_path: Path, monkeypatch) -> None:
    library, *_ = _setup(tmp_path, FILES)
    router = _router_with(
        monkeypatch, ("qwen", "openai", "anthropic", "groq", "kimi"), with_sub=True,
    )
    router.settings.update(SUB, enabled=False)
    router.settings.update_chain(order=["openai", "qwen", "anthropic"], fallback={})
    router.apply_settings()

    assert LibraryReorg(library, router=router).preview()["provider"] == "openai"
    provider, _model = answer_route(
        router, task_type="essence", capability=Capability.FAST.value,
    )
    assert provider == "openai"


def test_predicted_and_chat_active_route_lead_with_subscription(monkeypatch) -> None:
    """「關於你」 / attachments disclosure use predicted_answer_route; without the
    subscription in CAPABILITY_ROUTES they used to skip it and name qwen while
    Settings next_route and generate_request already led with Codex.
    """
    router = _router_with(
        monkeypatch, ("qwen", "openai", "anthropic", "groq", "kimi"), with_sub=True,
    )
    router.settings.update(SUB, enabled=True)
    router.settings.update_chain(order=[SUB, "qwen", "openai", "anthropic"], fallback={})
    router.apply_settings()

    assert router.predicted_answer_route()["provider"] == SUB
    assert router.active_answer_route()["provider"] == SUB
    assert router.active_answer_route(chain=True)["provider"] == SUB


def test_subscription_empty_default_beats_proven_qwen(tmp_path: Path, monkeypatch) -> None:
    """Live Codex config uses model \"\". route_available used to treat that as never
    AVAILABLE, so a later Qwen with any past success became proven and stole the
    refine preview while Settings showed the subscription first.
    """
    library, *_ = _setup(tmp_path, FILES)
    router = _router_with(
        monkeypatch, ("qwen", "openai", "anthropic", "groq", "kimi"), with_sub=True,
    )
    router.providers[SUB].model = ""
    router.settings.update(SUB, enabled=True)
    router.settings.update_chain(order=[SUB, "qwen", "openai", "anthropic"], fallback={})
    router.apply_settings()
    router.health.record_success("qwen", "qwen3.5-plus", latency_ms=10.0)

    assert router.model_chain(SUB) == [""]
    assert router.route_available(SUB, "") is True
    route = router.active_answer_route(chain=True, task_type="library")
    assert route is not None and route["provider"] == SUB
    assert LibraryReorg(library, router=router).preview()["provider"] == SUB
    provider, _model = answer_route(
        router, task_type="library_refine", capability=Capability.FAST.value,
    )
    assert provider == SUB
