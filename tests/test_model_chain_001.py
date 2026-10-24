"""MODEL-CHAIN-001 — a capability-ordered model chain inside one provider.

Synthetic providers only: no network, no keys, no paid calls. Numbers in the
test names are the spec's §8 tests.
"""

from __future__ import annotations

from typing import Any, Optional

from sai.models.provider_settings import ProviderSettingsStore
from sai.models.route_health import RouteHealth
from sai.models.routing import ModelRouter
from sai.models.schema import ModelRequest, ModelResponse

CHAIN = {"GENERAL": ["qwen-a", "qwen-b", "qwen-c"], "CODING": ["qwen-code", "qwen-a"]}


class Fake:
    """One provider; `script` maps a model id to the error code it answers with."""

    def __init__(self, name: str, model: str, script: Optional[dict[str, str]] = None, available: bool = True):
        self.name, self.model, self.script, self._available = name, model, dict(script or {}), available
        self.calls: list[str] = []

    def available(self) -> bool:
        return self._available

    def configured(self) -> bool:
        return self._available

    def generate_request(self, req: ModelRequest, model: Optional[str] = None) -> ModelResponse:
        m = model or self.model
        self.calls.append(m)
        code = self.script.get(m)
        if code is None:
            return ModelResponse(text=f"answer from {m}", provider=self.name, model=m, status="ok", latency_ms=1.0,
                                 usage={"total_tokens": 10})
        return ModelResponse(text="", provider=self.name, model=m, status="error", error=f"{code} from {m}",
                             error_code=code, latency_ms=1.0, metadata={"native_code": code.lower(), "http_status": 403})


def router(
    scripts: Optional[dict[str, dict[str, str]]] = None,
    *,
    chain: Optional[dict[str, list[str]]] = None,
    settings: Optional[ProviderSettingsStore] = None,
    clock: Any = None,
    order: tuple[str, ...] = ("qwen", "openai"),
) -> ModelRouter:
    scripts = scripts or {}
    cfg = {
        "providers": {"mock": {"enabled": True}, "qwen": {"model": "qwen-a", "model_chain": CHAIN if chain is None else chain}},
        "routing_rules": {"default": [*order, "mock"]},
        "privacy_preference": {
            "local_only": {"allow": ["mock", "local_openai_compatible"]},
            "balanced": {"allow": ["mock", "qwen", "openai", "local_openai_compatible"]},
        },
    }
    r = ModelRouter(config=cfg, settings=settings, health=RouteHealth(clock) if clock else None)
    r.providers = {"mock": r.providers["mock"]}
    r.providers["qwen"] = Fake("qwen", "qwen-a", scripts.get("qwen"))
    r.providers["openai"] = Fake("openai", "o1", scripts.get("openai"))
    r.providers["local_openai_compatible"] = Fake("local_openai_compatible", "l1", scripts.get("local_openai_compatible"))
    r.model_sources = {"qwen": {"env_var": "QWEN_MODEL", "env_model": None, "config_model": "qwen-a"}}
    r.apply_settings()
    return r


def ask(r: ModelRouter, capability: str = "GENERAL", **kw: Any) -> ModelResponse:
    return r.generate_request(ModelRequest(prompt="hi", capability=capability), **kw)


# ---------------------------------------------------------------- 8: no chain, no change


def test_8_provider_without_chain_is_its_model_for_every_capability():
    r = router(chain={})
    for cap in ("GENERAL", "REASONING", "CODING", "KNOWLEDGE_EXTRACTION", "VISUAL_DESIGN", "FAST", None):
        assert r.model_chain("qwen", cap) == ["qwen-a"]
        assert r.model_chain("openai", cap) == ["o1"]
    assert r.model_chain("mock") == [getattr(r.providers["mock"], "model", "mock")]


def test_8_chain_is_read_per_capability_and_model_leads_general():
    r = router()
    assert r.model_chain("qwen", "GENERAL") == ["qwen-a", "qwen-b", "qwen-c"]
    assert r.model_chain("qwen", "CODING") == ["qwen-code", "qwen-a"]  # config order: the config model does not jump ahead
    assert r.model_chain("qwen", "FAST") == ["qwen-a"]  # a capability with no chain falls back to [model]


def test_8_chain_entries_are_cleaned():
    r = router(chain={"GENERAL": ["qwen-b", "", "qwen-b", 7, " qwen-c "], "CODING": "not-a-list"})
    assert r.model_chain("qwen", "GENERAL") == ["qwen-a", "qwen-b", "qwen-c"]
    assert r.model_chain("qwen", "CODING") == ["qwen-a"]
