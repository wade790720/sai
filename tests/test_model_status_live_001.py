"""MODEL-STATUS-LIVE-001: check every model of each enabled provider in the background.

Fake providers only; no model is called.
"""

from __future__ import annotations

import json
import threading
import time
import urllib.request
from http.server import ThreadingHTTPServer
from typing import Any

import pytest

from sai.models.model_sweep import FAILURE_FRESH_S, LOCAL, SUCCESS_FRESH_S, ModelSweep
from sai.models.provider_keys import control_view
from sai.models.provider_settings import ProviderSettingsStore
from sai.models.route_health import RouteHealth
from sai.models.routing import ModelRouter
from sai.models.schema import ModelResponse


class Probe:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.now = self.peak = self.per_peak = 0
        self.per: dict[str, int] = {}

    def enter(self, name: str) -> None:
        with self.lock:
            self.now += 1
            self.per[name] = self.per.get(name, 0) + 1
            self.peak = max(self.peak, self.now)
            self.per_peak = max(self.per_peak, self.per[name])

    def leave(self, name: str) -> None:
        with self.lock:
            self.now -= 1
            self.per[name] -= 1


class Fake:
    def __init__(
        self,
        name: str,
        model: str,
        models: list[str],
        *,
        bad: tuple[str, ...] = (),
        configured: bool = True,
        up: bool = True,
        probe: Probe | None = None,
        gate: threading.Event | None = None,
        code: str = "INVALID_REQUEST",
    ) -> None:
        self.name, self.model, self.models, self.bad = name, model, models, bad
        self._configured, self.up, self.probe, self.gate = configured, up, probe, gate
        self.calls: list[str] = []
        self.code = code

    def configured(self) -> bool:
        return self._configured

    def available(self) -> bool:
        return self.up

    def generate_request(self, req: Any, *, model: str) -> ModelResponse:
        self.calls.append(model)
        if self.gate is not None:
            self.gate.wait(5)
        if self.probe is not None:
            self.probe.enter(self.name)
            time.sleep(0.02)
            self.probe.leave(self.name)
        if model in self.bad:
            return ModelResponse(
                text="",
                provider=self.name,
                model=model,
                status="error",
                error="does not support chat",
                error_code=self.code,
            )
        return ModelResponse(text="ok", provider=self.name, model=model)


class Clock:
    def __init__(self) -> None:
        self.t = 1_000_000.0

    def __call__(self) -> float:
        return self.t


class SweptRouter(ModelRouter):
    """The runtime hangs the sweep on its router; this names that attribute."""

    model_sweep: ModelSweep


def _setup(tmp_path, clock: Clock, fakes: dict[str, Fake]) -> tuple[ModelRouter, ModelSweep]:
    settings = ProviderSettingsStore(tmp_path / "provider_settings.json")
    health = RouteHealth(clock, path=tmp_path / "route_health.json")
    router = SweptRouter({"providers": {}}, settings=settings, health=health)
    router.providers = {"mock": Fake("mock", "mock", ["mock"]), **fakes}
    sweep = ModelSweep(router, lambda name, p: p.models, clock=clock)
    router.model_sweep = sweep
    return router, sweep


def _wait(cond, timeout: float = 5.0) -> None:
    deadline = time.time() + timeout
    while not cond() and time.time() < deadline:
        time.sleep(0.01)


def test_every_model_of_enabled_providers_is_checked_and_disabled_ones_are_not(tmp_path):
    qwen = Fake("qwen", "qwen-plus", ["qwen-max", "qwen-plus", "text-embedding-v3"], bad=("text-embedding-v3",))
    openai = Fake("openai", "gpt", ["gpt", "gpt-mini"])
    kimi = Fake("kimi", "k2", ["k2"], configured=False)
    codex = Fake("codex_subscription", "", ["gpt-5.5", "gpt-5.5-mini"])
    router, sweep = _setup(tmp_path, Clock(), {"qwen": qwen, "openai": openai, "kimi": kimi,
                                               "codex_subscription": codex})
    router.settings.update("openai", enabled=False)
    router.settings.update("codex_subscription", enabled=False)
    sweep.run()
    assert qwen.calls[0] == "qwen-plus"
    assert sorted(qwen.calls) == ["qwen-max", "qwen-plus", "text-embedding-v3"]
    assert openai.calls == [] and kimi.calls == [] and codex.calls == []
    assert router.providers["mock"].calls == []
    emb = router.health.get("qwen", "text-embedding-v3")
    assert emb.last_success_at is None and emb.health(router.health._clock()) != "AVAILABLE"
    assert sweep.state()["running"] is False and sweep.state()["checking"] == {}


def test_enabled_codex_is_checked(tmp_path):
    codex = Fake("codex_subscription", "", ["gpt-5.5", "gpt-5.5-mini"])
    router, sweep = _setup(tmp_path, Clock(), {"codex_subscription": codex})
    router.settings.update("codex_subscription", enabled=True)
    sweep.run()
    assert sorted(codex.calls) == ["gpt-5.5", "gpt-5.5-mini"]


def test_fresh_success_is_skipped_and_old_failure_is_rechecked(tmp_path):
    clock = Clock()
    qwen = Fake("qwen", "ok-model", ["ok-model", "bad-model"], bad=("bad-model",))
    _, sweep = _setup(tmp_path, clock, {"qwen": qwen})
    sweep.run()
    assert sorted(qwen.calls) == ["bad-model", "ok-model"]

    qwen.calls.clear()
    clock.t += FAILURE_FRESH_S - 1
    sweep.run()
    assert qwen.calls == []

    clock.t += 2
    sweep.run()
    assert qwen.calls == ["bad-model"]

    qwen.calls.clear()
    clock.t += SUCCESS_FRESH_S
    sweep.run()
    assert sorted(qwen.calls) == ["bad-model", "ok-model"]


def test_at_most_three_at_once_and_one_per_provider(tmp_path):
    probe = Probe()
    fakes = {n: Fake(n, f"{n}-0", [f"{n}-{i}" for i in range(4)], probe=probe)
             for n in ("qwen", "groq", "kimi", "nvidia", "cerebras")}
    _, sweep = _setup(tmp_path, Clock(), fakes)
    sweep.run()
    assert all(len(f.calls) == 4 for f in fakes.values())
    assert 2 <= probe.peak <= 3
    assert probe.per_peak == 1


def test_a_running_round_does_not_start_a_second_one(tmp_path):
    gate = threading.Event()
    qwen = Fake("qwen", "a", ["a", "b"], gate=gate)
    _, sweep = _setup(tmp_path, Clock(), {"qwen": qwen})
    assert sweep.start() is True
    _wait(lambda: sweep.state()["checking"])
    assert sweep.state()["running"] is True
    assert sweep.state()["checking"] == {"qwen": ["a", "b"]}
    assert sweep.start() is False
    gate.set()
    _wait(lambda: not sweep.state()["running"])
    assert sorted(qwen.calls) == ["a", "b"]


def test_check_all_endpoint_starts_once(monkeypatch, tmp_path):
    from sai.runtime import server as server_module
    from sai.runtime.core import SaiCore

    gate = threading.Event()
    router, _ = _setup(tmp_path, Clock(), {"qwen": Fake("qwen", "a", ["a"], gate=gate)})
    core = SaiCore(router=router, prefer_mock=False, development_mode=True, growth_enabled=False)
    monkeypatch.setattr(server_module, "_CORE", core)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server_module.SaiRuntimeHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"

    def post() -> dict:
        req = urllib.request.Request(f"{base}/v1/providers/check-all", data=b"{}", method="POST",
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=5) as r:
            return json.loads(r.read())

    try:
        first = post()
        second = post()
        assert first["started"] is True and second["started"] is False
        assert second["check_all"]["running"] is True
    finally:
        gate.set()
        httpd.shutdown()


def test_local_model_never_connected_is_hidden_and_not_routed(tmp_path):
    local = Fake("local_openai_compatible", "qwen2.5:7b", ["qwen2.5:7b"], up=False)
    qwen = Fake("qwen", "qwen-plus", ["qwen-plus"])
    router, sweep = _setup(tmp_path, Clock(), {"local_openai_compatible": local, "qwen": qwen})
    sweep.run()
    assert local.calls == []
    ids = [c["id"] for c in control_view(router)["providers"]]
    assert "local_openai_compatible" not in ids and "qwen" in ids
    chain = router._fallback_chain(provider=None, privacy_requirement="balanced")
    assert "local_openai_compatible" not in chain

    local.up = True
    sweep.run()
    assert local.calls == ["qwen2.5:7b"]
    assert "local_openai_compatible" in [c["id"] for c in control_view(router)["providers"]]
    local.up = False
    assert "local_openai_compatible" in [c["id"] for c in control_view(router)["providers"]]


def test_control_view_reports_the_round(tmp_path):
    router, _ = _setup(tmp_path, Clock(), {"qwen": Fake("qwen", "a", ["a"])})
    assert control_view(router)["check_all"]["running"] is False


def test_shipped_config_keeps_the_startup_switch_on():
    from sai.paths import load_models_config

    assert load_models_config().get("startup_check") is True


def _restarted(tmp_path, clock, local):
    return _setup(tmp_path, clock, {LOCAL: local})[1]


@pytest.mark.parametrize("minutes", [0, 5])
def test_a_local_model_that_failed_before_a_restart_is_checked_again_once(tmp_path, minutes):
    clock, local = Clock(), Fake(LOCAL, "m", ["m"], bad=("m",), code="TIMEOUT")
    _restarted(tmp_path, clock, local).run()
    clock.t += minutes * 60 + 1
    local.bad = ()
    again = _restarted(tmp_path, clock, local)
    again.run()
    assert local.calls == ["m", "m"]
    again.run()
    assert local.calls == ["m", "m"], "it answered, so the next round leaves it alone"


def test_a_local_model_that_fails_again_after_a_restart_waits_as_before(tmp_path):
    clock, local = Clock(), Fake(LOCAL, "m", ["m"], bad=("m",), code="TIMEOUT")
    _restarted(tmp_path, clock, local).run()
    clock.t += 60
    again = _restarted(tmp_path, clock, local)
    again.run()
    clock.t += 10 * 60
    again.run()
    assert local.calls == ["m", "m"]


@pytest.mark.parametrize(("name", "code"), [("qwen", "TIMEOUT"), (LOCAL, "AUTH_FAILED")])
def test_a_restart_asks_no_other_service_and_no_refused_key_again(tmp_path, name, code):
    clock, fake = Clock(), Fake(name, "m", ["m"], bad=("m",), code=code)
    _setup(tmp_path, clock, {name: fake})[1].run()
    clock.t += 10 * 60
    _setup(tmp_path, clock, {name: fake})[1].run()
    assert fake.calls == ["m"]
