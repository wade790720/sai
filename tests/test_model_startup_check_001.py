"""MODEL-STARTUP-CHECK-001: at startup, check each enabled provider's current model once.

Fake providers only; no model is called.
"""

from __future__ import annotations

import logging
from typing import Any

from sai.models.provider_settings import ProviderSettingsStore
from sai.models.route_health import RouteHealth
from sai.models.routing import ModelRouter
from sai.models.schema import ModelResponse


class Fake:
    def __init__(self, name: str, model: str, *, ok: bool = True, configured: bool = True) -> None:
        self.name, self.model, self.ok, self._configured = name, model, ok, configured
        self.calls: list[str] = []

    def configured(self) -> bool:
        return self._configured

    def generate_request(self, req: Any, *, model: str) -> ModelResponse:
        self.calls.append(model)
        if self.ok:
            return ModelResponse(text="ok", provider=self.name, model=model)
        return ModelResponse(text="", provider=self.name, model=model, status="error",
                             error="quota exhausted", error_code="QUOTA_EXHAUSTED")


class Clock:
    t = 1_000_000.0

    def __call__(self) -> float:
        return self.t


def _router(tmp_path, clock: Clock, *, startup_check: bool = True) -> tuple[ModelRouter, dict[str, Fake]]:
    settings = ProviderSettingsStore(tmp_path / "provider_settings.json")
    health = RouteHealth(clock, path=tmp_path / "route_health.json")
    router = ModelRouter({"providers": {}, "startup_check": startup_check}, settings=settings, health=health)
    fakes = {
        "mock": Fake("mock", "mock"),
        "qwen": Fake("qwen", "qwen-plus"),
        "groq": Fake("groq", "llama", ok=False),
        "openai": Fake("openai", "gpt"),
        "kimi": Fake("kimi", "k2", configured=False),
    }
    router.providers = dict(fakes)
    settings.update("openai", enabled=False)
    return router, fakes


def test_checks_only_current_model_of_enabled_configured_providers(tmp_path):
    router, fakes = _router(tmp_path, Clock())
    results = router.startup_check()
    assert sorted(r["provider"] for r in results) == ["groq", "qwen"]
    assert fakes["qwen"].calls == ["qwen-plus"] and fakes["groq"].calls == ["llama"]
    assert fakes["openai"].calls == [] and fakes["mock"].calls == [] and fakes["kimi"].calls == []
    assert router.health.get("qwen", "qwen-plus").health(Clock.t) == "AVAILABLE"


def test_second_start_within_ten_minutes_does_not_call(tmp_path):
    clock = Clock()
    router, _ = _router(tmp_path, clock)
    router.startup_check()
    clock.t += 599
    router2, fakes2 = _router(tmp_path, clock)  # new process, same route_health.json
    assert router2.startup_check() == []
    assert all(f.calls == [] for f in fakes2.values())
    clock.t += 2
    assert {r["provider"] for r in router2.startup_check()} == {"qwen", "groq"}


def test_switch_off_means_no_call(tmp_path):
    router, fakes = _router(tmp_path, Clock(), startup_check=False)
    assert router.startup_check() == []
    assert all(f.calls == [] for f in fakes.values())


def test_failure_is_recorded_and_logged(tmp_path, caplog):
    router, _ = _router(tmp_path, Clock())
    with caplog.at_level(logging.WARNING, logger="sai.models.routing"):
        router.startup_check()
    state = router.health.get("groq", "llama")
    assert state.last_error_code == "QUOTA_EXHAUSTED" and state.last_checked_at == Clock.t
    assert "startup check failed: groq/llama QUOTA_EXHAUSTED" in caplog.text


def test_crash_does_not_stop_the_runtime(caplog):
    from sai.runtime.server import _run_startup_check

    class Broken:
        def startup_check(self) -> None:
            raise RuntimeError("boom")

    with caplog.at_level(logging.ERROR):
        _run_startup_check(Broken())  # must not raise
    assert "startup check crashed" in caplog.text


def test_shipped_config_has_the_switch_on():
    from sai.paths import load_models_config

    assert load_models_config().get("startup_check") is True
