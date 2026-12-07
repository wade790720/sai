"""LIB-LIBRARY-TIMEOUT-001: library / essence calls use a 120s floor; chat does not.

Callers: pytest only. No network. Synthetic router/config.
User instruction: implement the recommended timeout + stable-model walk order.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

import pytest
import yaml

from sai.models.provider_chain import order_models_for_library_walk
from sai.models.routing import ModelRouter
from sai.models.schema import ModelRequest, ModelResponse

pytestmark = pytest.mark.quick


class CaptureTimeout:
    def __init__(self, name: str = "qwen", model: str = "qwen-a") -> None:
        self.name, self.model = name, model
        self.timeouts: list[Optional[float]] = []

    def available(self) -> bool:
        return True

    def configured(self) -> bool:
        return True

    def generate_request(self, req: ModelRequest, **kwargs: Any) -> ModelResponse:
        self.timeouts.append(kwargs.get("timeout"))
        m = kwargs.get("model") or self.model
        return ModelResponse(text="ok", provider=self.name, model=m, status="ok", latency_ms=1.0)

    def generate(self, prompt: str, **kw: Any) -> ModelResponse:
        return self.generate_request(ModelRequest(prompt=prompt), **kw)


def _router(**cfg_extra: Any) -> tuple[ModelRouter, CaptureTimeout]:
    cfg = {
        "providers": {
            "mock": {"enabled": True},
            "qwen": {"model": "qwen-a", "model_chain": {"GENERAL": ["qwen-a"], "FAST": ["qwen-a"]},
                     "timeout_seconds": 60},
        },
        "routing_rules": {"library": ["qwen", "mock"], "default": ["qwen", "mock"]},
        "privacy_preference": {"balanced": {"allow": ["mock", "qwen"]}},
        "library_call_timeout_seconds": 120,
        **cfg_extra,
    }
    r = ModelRouter(config=cfg)
    spy = CaptureTimeout()
    r.providers = {"mock": CaptureTimeout("mock", "mock-v0"), "qwen": spy}
    r.model_sources = {"qwen": {"env_var": "QWEN_MODEL", "env_model": None, "config_model": "qwen-a"}}
    r.apply_settings()
    return r, spy


def test_library_call_timeout_floor_for_essence() -> None:
    r, spy = _router()
    assert r.library_call_timeout_seconds("essence") == 120.0
    assert r.library_call_timeout_seconds("default") is None
    assert r.library_call_timeout_seconds("chat") is None
    r.generate_request(ModelRequest(prompt="hi"), task_type="essence", provider="qwen",
                       allow_fallback=False, only_providers=frozenset({"qwen"}))
    assert spy.timeouts == [120.0]


def test_chat_keeps_adapter_default_timeout() -> None:
    r, spy = _router()
    r.generate_request(ModelRequest(prompt="hi"), task_type="default", provider="qwen",
                       allow_fallback=False, only_providers=frozenset({"qwen"}))
    assert spy.timeouts == [None]


def test_order_models_prefers_available_before_unknown() -> None:
    r, _spy = _router()
    r.health.record_success("qwen", "qwen-ok", latency_ms=10.0)
    r.health.record_failure("qwen", "qwen-dead", code="QUOTA_EXHAUSTED", message="x")
    ordered = order_models_for_library_walk(r, "qwen", ["qwen-new", "qwen-ok", "qwen-dead"])
    assert ordered[0] == "qwen-ok"
    assert ordered[-1] == "qwen-dead"


def test_domain_report_calls_get_their_own_floor() -> None:
    # DOMAIN-REPORT-P0-001: a report article timed out at the chat timeout on a real run.
    r, spy = _router()
    assert r.library_call_timeout_seconds("domain_report") == 300.0
    r2, _ = _router(domain_report_call_timeout_seconds=450)
    assert r2.library_call_timeout_seconds("domain_report") == 450.0
    r.generate_request(ModelRequest(prompt="hi"), task_type="domain_report", provider="qwen",
                       allow_fallback=False, only_providers=frozenset({"qwen"}))
    assert spy.timeouts == [300.0]


def test_a_refine_call_has_time_to_write_its_whole_output_limit() -> None:
    from sai.runtime import refine

    shipped = yaml.safe_load((Path(__file__).parents[1] / "config/models.yaml").read_text(encoding="utf-8"))
    r, _ = _router(refine_call_timeout_seconds=shipped["refine_call_timeout_seconds"])
    measured_tokens_per_second = 48
    assert r.library_call_timeout_seconds(refine.PURPOSE) > 1.5 * refine.MAX_OUTPUT_TOKENS / measured_tokens_per_second


class SlowThinker(CaptureTimeout):
    """A thinking model that answers after 96 s (one measured qwen3.8-max growth call). No sleep."""

    ANSWER_AFTER_S = 96.0

    def __init__(self) -> None:
        super().__init__()
        self.timeout = 60.0

    def generate_request(self, req: ModelRequest, **kwargs: Any) -> ModelResponse:
        self.timeouts.append(kwargs.get("timeout"))
        waited = kwargs.get("timeout") or self.timeout
        if waited < self.ANSWER_AFTER_S:
            return ModelResponse(text="", provider=self.name, model=kwargs.get("model") or self.model,
                                 status="error", error="timed out", error_code="TIMEOUT")
        return ModelResponse(text="{}", provider=self.name, model=kwargs.get("model") or self.model,
                             status="ok", latency_ms=self.ANSWER_AFTER_S * 1000)


def _growth_router() -> tuple[ModelRouter, SlowThinker]:
    r, _ = _router(routing_rules={"library": ["qwen", "mock"], "knowledge_extraction": ["qwen", "mock"],
                                  "default": ["qwen", "mock"]})
    slow = SlowThinker()
    r.providers["qwen"] = slow
    return r, slow


@pytest.mark.parametrize("origin", ["CONVERSATION", "ACTIVATED_SOURCE"])
@pytest.mark.parametrize("bound", [True, False])
def test_growth_extraction_waits_for_a_thinking_model(origin: str, bound: bool) -> None:
    from sai.cognition.growth_engine import GrowthInput, GrowthOrigin, KnowledgeGrowthEngine

    r, slow = _growth_router()
    engine = KnowledgeGrowthEngine(None, router=r, provider="qwen" if bound else None,
                                   models=["qwen-a"] if bound else None)
    response = engine._extract(GrowthInput(origin=GrowthOrigin(origin), text="一段文字", reference="t1"), [])
    assert slow.timeouts == [180.0]
    assert response.status == "ok"


def test_growth_floor_leaves_chat_and_library_alone() -> None:
    r, _ = _growth_router()
    assert r.library_call_timeout_seconds("knowledge_extraction") == 180.0
    assert r.library_call_timeout_seconds("library") == 120.0
    assert r.library_call_timeout_seconds("essence") == 120.0
    assert r.library_call_timeout_seconds("default") is None
    assert r.library_call_timeout_seconds("chat") is None
    slow = SlowThinker()
    r.providers["qwen"] = slow
    r.generate_request(ModelRequest(prompt="hi"), task_type="default", provider="qwen",
                       allow_fallback=False, only_providers=frozenset({"qwen"}))
    assert slow.timeouts == [None] and slow.timeout == 60.0
