"""Library / essence route selection: half-dead houses no longer trap the walk.

When every *observed* model of the first library provider last failed (quota /
timeout), never-tried siblings must not keep that house preferred while another
configured house still has an open route. The library model-chain walk also
skips lasting QUOTA models with no network call.

Callers: pytest only. Synthetic providers; no network; no real keys; no :8787.
User instruction: fix essence still showing no_model / quota while Groq is up.
"""

from __future__ import annotations

import json
from typing import Any, Optional

import pytest

from sai.models.provider_chain import answer_route, library_call, walk
from sai.models.routing import ModelRouter
from sai.models.schema import Capability, ModelRequest, ModelResponse, ProviderErrorCode
from sai.runtime import essence

pytestmark = pytest.mark.quick

QUOTA = ProviderErrorCode.QUOTA_EXHAUSTED.value
OK_JSON = json.dumps({
    "summary": "這些來源談血壓。",
    "logic": [{"text": "血壓需要控制。", "source_ids": ["s1"], "kind": "stated",
               "support": [{"source_id": "s1", "quote": "血壓"}]}],
    "stances": [{"source_id": "s1", "position": "血壓要控制。"}],
    "conflicts": [],
}, ensure_ascii=False)

SOURCES = [
    {"id": f"s{i}", "title": f"t{i}", "text": f"來源 {i} 談血壓與胰島素的控制。"}
    for i in range(1, 3)
]


class Fake:
    def __init__(self, name: str, model: str, *, reply: str = OK_JSON) -> None:
        self.name, self.model, self.reply = name, model, reply
        self.calls: list[str] = []

    def available(self) -> bool:
        return True

    def configured(self) -> bool:
        return True

    def generate_request(self, req: ModelRequest, model: Optional[str] = None, **_kwargs: Any) -> ModelResponse:
        m = model or self.model
        self.calls.append(m)
        return ModelResponse(
            text=self.reply, provider=self.name, model=m, status="ok", latency_ms=1.0,
            usage={"total_tokens": 10},
        )

    def generate(self, prompt: str, **kw: Any) -> ModelResponse:
        return self.generate_request(ModelRequest(prompt=prompt), **kw)


def _router(*, qwen_chain: list[str], groq_model: str = "groq-a") -> ModelRouter:
    cfg = {
        "providers": {
            "mock": {"enabled": True},
            "qwen": {
                "model": qwen_chain[0],
                "model_chain": {"GENERAL": qwen_chain, "FAST": qwen_chain},
            },
            "groq": {
                "model": groq_model,
                "model_chain": {"GENERAL": [groq_model], "FAST": [groq_model]},
            },
        },
        "routing_rules": {
            "library": ["qwen", "groq", "mock"],
            "default": ["qwen", "groq", "mock"],
        },
        "privacy_preference": {"balanced": {"allow": ["mock", "qwen", "groq"]}},
    }
    r = ModelRouter(config=cfg)
    r.providers = {
        "mock": Fake("mock", "mock-v0"),
        "qwen": Fake("qwen", qwen_chain[0]),
        "groq": Fake("groq", groq_model),
    }
    r.model_sources = {
        "qwen": {"env_var": "QWEN_MODEL", "env_model": None, "config_model": qwen_chain[0]},
        "groq": {"env_var": "GROQ_MODEL", "env_model": None, "config_model": groq_model},
    }
    r.apply_settings()
    # A saved Settings order with Qwen first; the built-in order would put Groq ahead.
    r.settings.update_chain(order=["qwen", "groq"], fallback={})
    return r


def test_depleted_qwen_with_untried_siblings_yields_to_available_groq() -> None:
    chain = ["qwen-dead", "qwen-untried"]
    r = _router(qwen_chain=chain)
    r.health.record_failure("qwen", "qwen-dead", code=QUOTA, message="free tier")
    r.health.record_success("groq", "groq-a", latency_ms=10.0)

    assert r.provider_chain_depleted("qwen", chain) is True
    route = r.active_answer_route(chain=True, task_type="library")
    assert route is not None
    assert route["provider"] == "groq"
    provider, model = answer_route(r, task_type="essence", capability=Capability.FAST.value)
    assert provider == "groq" and model == "groq-a"


def test_fresh_qwen_and_groq_still_prefers_library_order() -> None:
    r = _router(qwen_chain=["qwen-a", "qwen-b"])
    route = r.active_answer_route(chain=True, task_type="library")
    assert route is not None and route["provider"] == "qwen"


def test_walk_skips_lasting_quota_without_calling() -> None:
    """task_type default keeps chain order so the lasting refusal is first and skipped."""
    chain = ["qwen-dead", "qwen-ok"]
    r = _router(qwen_chain=chain)
    r.health.record_failure("qwen", "qwen-dead", code=QUOTA, message="free tier")
    req = ModelRequest(prompt="hi", capability=Capability.FAST.value, temperature=0, max_tokens=64)
    response, attempts, stop = walk(
        r, req, provider="qwen", models=chain, task_type="default",
    )
    assert stop is None
    assert response is not None and response.status == "ok"
    assert response.model == "qwen-ok"
    assert r.providers["qwen"].calls == ["qwen-ok"]
    assert attempts[0]["skipped_known"] is True and attempts[0]["error_code"] == QUOTA


def test_essence_uses_groq_when_qwen_chain_is_depleted() -> None:
    chain = ["qwen-dead", "qwen-untried"]
    r = _router(qwen_chain=chain)
    r.health.record_failure("qwen", "qwen-dead", code=QUOTA, message="free tier")
    r.health.record_success("groq", "groq-a", latency_ms=10.0)
    out = essence.synthesize(r, SOURCES, "血壓")
    assert out["ok"] is True
    assert r.providers["qwen"].calls == []
    assert r.providers["groq"].calls
    assert r.providers["mock"].calls == []


def test_library_call_metadata_marks_skipped_known() -> None:
    """Only qwen is configured so library_call must walk that house (and skip dead)."""
    chain = ["qwen-dead", "qwen-ok"]
    r = _router(qwen_chain=chain)
    r.providers["groq"].configured = lambda: False
    r.health.record_failure("qwen", "qwen-dead", code=QUOTA, message="free tier")
    req = ModelRequest(prompt="hi", capability=Capability.FAST.value, temperature=0, max_tokens=64)
    response = library_call(r, req, task_type="essence")
    assert response.status == "ok"
    assert response.provider == "qwen"
    assert r.providers["qwen"].calls == ["qwen-ok"]
    assert "qwen-dead" not in r.providers["qwen"].calls
