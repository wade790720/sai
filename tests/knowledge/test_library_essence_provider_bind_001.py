"""LIBRARY-ESSENCE-PROVIDER-BIND-001 (ADR-087): every pack stays on the first provider.

Real ModelRouter path (active_answer_route → library_call / walk). No network, no keys.
"""

from __future__ import annotations

import json
from typing import Any, Optional

from sai.models.routing import ModelRouter
from sai.models.schema import ModelRequest, ModelResponse
from sai.runtime import essence

# Four sources so pack_attempts offers three packs (generous → tight).
SOURCES = [
    {"id": f"s{i}", "title": f"t{i}", "text": f"來源 {i} 談血壓與胰島素的控制。"}
    for i in range(1, 5)
]

OK_JSON = json.dumps({
    "summary": "這些來源談血壓與胰島素。",
    "logic": [{"text": "血壓需要控制。", "source_ids": ["s1"], "kind": "stated",
               "support": [{"source_id": "s1", "quote": "血壓"}]}],
    "stances": [{"source_id": "s1", "position": "血壓要控制。"}],
    "conflicts": [],
}, ensure_ascii=False)


class Fake:
    """One provider. `script` maps a model to an error code; others answer `reply`."""

    def __init__(self, name: str, model: str, script: Optional[dict[str, str]] = None) -> None:
        self.name, self.model, self.script = name, model, dict(script or {})
        self.reply = OK_JSON
        self.calls: list[str] = []
        self.truncated_once = False

    def available(self) -> bool:
        return True

    def configured(self) -> bool:
        return True

    def generate_request(self, req: ModelRequest, model: Optional[str] = None, **_kwargs: Any) -> ModelResponse:
        m = model or self.model
        self.calls.append(m)
        if self.truncated_once:
            self.truncated_once = False
            return ModelResponse(
                text="", provider=self.name, model=m, status="ok", latency_ms=1.0,
                truncated=True, finish_reason="length",
            )
        code = self.script.get(m)
        if code is None:
            return ModelResponse(
                text=self.reply, provider=self.name, model=m, status="ok", latency_ms=1.0,
                usage={"total_tokens": 10},
            )
        return ModelResponse(
            text="", provider=self.name, model=m, status="error",
            error=f"{code} from {m}", error_code=code, latency_ms=1.0,
        )

    def generate(self, prompt: str, **kw: Any) -> ModelResponse:
        return self.generate_request(ModelRequest(prompt=prompt), **kw)


def _router(*, qwen_script: Optional[dict[str, str]] = None, qwen_chain: Optional[list[str]] = None) -> ModelRouter:
    """Qwen is preferred; local_openai_compatible is the second house. Real ModelRouter kinds."""
    chain = qwen_chain or ["qwen-a"]
    cfg = {
        "providers": {
            "mock": {"enabled": True},
            "qwen": {"model": chain[0], "model_chain": {"GENERAL": chain, "FAST": chain}},
            "local_openai_compatible": {
                "model": "other-1",
                "model_chain": {"GENERAL": ["other-1"], "FAST": ["other-1"]},
            },
        },
        "routing_rules": {"default": ["qwen", "local_openai_compatible", "mock"]},
        "privacy_preference": {"balanced": {"allow": ["mock", "qwen", "local_openai_compatible"]}},
    }
    r = ModelRouter(config=cfg)
    r.providers = {
        "mock": Fake("mock", "mock-v0"),
        "qwen": Fake("qwen", chain[0], qwen_script),
        "local_openai_compatible": Fake("local_openai_compatible", "other-1"),
    }
    r.model_sources = {
        "qwen": {"env_var": "QWEN_MODEL", "env_model": None, "config_model": chain[0]},
        "local_openai_compatible": {
            "env_var": "LOCAL_MODEL", "env_model": None, "config_model": "other-1",
        },
    }
    r.apply_settings()
    return r


def test_rate_limited_first_provider_never_sends_source_text_to_the_second():
    r = _router(qwen_script={"qwen-a": "RATE_LIMITED"})
    out = essence.synthesize(r, SOURCES, "血壓")
    assert out["ok"] is False
    assert out["error"] == "rate_limited"
    assert r.providers["local_openai_compatible"].calls == []
    assert r.providers["mock"].calls == []
    assert r.providers["qwen"].calls  # at least the first refusal


def test_timeout_first_provider_never_sends_source_text_to_the_second():
    r = _router(qwen_script={"qwen-a": "TIMEOUT"})
    out = essence.synthesize(r, SOURCES, "血壓")
    assert out["ok"] is False
    assert out["error"] == "no_model"
    assert r.providers["local_openai_compatible"].calls == []
    assert r.providers["mock"].calls == []


def test_truncated_retry_stays_on_the_first_provider():
    r = _router()
    r.providers["qwen"].truncated_once = True
    out = essence.synthesize(r, SOURCES, "血壓")
    assert out["ok"] is True
    assert r.providers["qwen"].calls == ["qwen-a", "qwen-a"]
    assert r.providers["local_openai_compatible"].calls == []
    assert r.providers["mock"].calls == []
