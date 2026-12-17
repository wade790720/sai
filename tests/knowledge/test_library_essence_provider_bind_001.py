"""LIBRARY-ESSENCE-PROVIDER-BIND-001 (ADR-087): every pack stays on the first provider.

Real ModelRouter path (active_answer_route → library_call / walk). No network, no keys.
"""

from __future__ import annotations

import json
from typing import Any, Optional

import pytest

from sai.models.provider_chain import library_call
from sai.models.routing import ModelRouter
from sai.models.schema import ModelRequest, ModelResponse
from sai.runtime import essence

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


def _local_first(r: ModelRouter) -> None:
    r.settings.update_chain(order=["local_openai_compatible", "qwen"], fallback={})


def test_rate_limited_first_provider_moves_to_the_next_in_the_same_call():
    r = _router(qwen_script={"qwen-a": "RATE_LIMITED"})
    out = essence.synthesize(r, SOURCES, "血壓")
    assert out["ok"] is True
    assert out["provider"] == "local_openai_compatible"
    assert r.providers["qwen"].calls == ["qwen-a"]
    assert r.providers["local_openai_compatible"].calls == ["other-1"]
    assert r.providers["mock"].calls == []


def test_a_used_up_chain_is_answered_by_the_next_provider_on_the_first_call():
    r = _router(qwen_script={"qwen-a": "QUOTA_EXHAUSTED", "qwen-b": "QUOTA_EXHAUSTED"}, qwen_chain=["qwen-a", "qwen-b"])
    req = ModelRequest(prompt="hi", capability="fast", max_tokens=8)
    response = library_call(r, req, task_type="essence")
    assert response.status == "ok"
    assert response.provider == "local_openai_compatible"
    assert [(a["provider"], a["model"]) for a in response.metadata["chain_attempts"]] == [
        ("qwen", "qwen-a"),
        ("qwen", "qwen-b"),
        ("local_openai_compatible", "other-1"),
    ]
    assert "chain_used_up" not in response.metadata


def test_billing_or_a_bad_key_moves_to_the_next_provider():
    for code in ("BILLING_REQUIRED", "AUTH_FAILED"):
        r = _router(qwen_script={"qwen-a": code})
        response = library_call(r, ModelRequest(prompt="hi", capability="fast", max_tokens=8), task_type="essence")
        assert response.provider == "local_openai_compatible", code
        assert r.providers["qwen"].calls == ["qwen-a"]


def test_every_provider_refusing_reports_the_last_refusal_and_never_reaches_mock():
    r = _router(qwen_script={"qwen-a": "QUOTA_EXHAUSTED"})
    r.providers["local_openai_compatible"].script = {"other-1": "QUOTA_EXHAUSTED"}
    response = library_call(r, ModelRequest(prompt="hi", capability="fast", max_tokens=8), task_type="essence")
    assert response.status == "error"
    assert response.error_code == "QUOTA_EXHAUSTED"
    assert r.providers["mock"].calls == []


def test_unbound_call_starts_at_the_first_provider_of_the_saved_order():
    r = _router()
    _local_first(r)
    response = library_call(r, ModelRequest(prompt="hi", capability="fast", max_tokens=8), task_type="essence")
    assert response.provider == "local_openai_compatible"
    assert r.providers["qwen"].calls == []


def test_a_grant_binds_the_first_usable_provider_of_the_saved_order():
    from sai.models.provider_chain import answer_route

    r = _router()
    assert answer_route(r, task_type="library_reorg", capability="fast")[0] == "qwen"
    _local_first(r)
    assert answer_route(r, task_type="library_reorg", capability="fast")[0] == "local_openai_compatible"
    r.health.record_failure("local_openai_compatible", "other-1", code="AUTH_FAILED", message="bad key")
    assert answer_route(r, task_type="library_reorg", capability="fast")[0] == "qwen"


def test_a_past_success_at_a_later_provider_never_outranks_the_saved_order():
    from sai.models.provider_chain import answer_route

    r = _router()
    r.settings.update_chain(order=["qwen", "local_openai_compatible"], fallback={})
    r.health.record_success("local_openai_compatible", "other-1", 1.0)
    assert answer_route(r, task_type="essence", capability="fast")[0] == "qwen"
    response = library_call(r, ModelRequest(prompt="hi", capability="fast", max_tokens=8), task_type="essence")
    assert response.provider == "qwen"
    assert r.providers["local_openai_compatible"].calls == []


def test_the_first_provider_leads_again_once_its_cooldown_ends(monkeypatch):
    from sai.models.provider_chain import answer_route

    r = _router(qwen_script={"qwen-a": "RATE_LIMITED"})
    r.settings.update_chain(order=["qwen", "local_openai_compatible"], fallback={})
    clock = [1000.0]
    monkeypatch.setattr(r.health, "_clock", lambda: clock[0])
    first = library_call(r, ModelRequest(prompt="hi", capability="fast", max_tokens=8), task_type="essence")
    assert first.provider == "local_openai_compatible"
    assert answer_route(r, task_type="essence", capability="fast")[0] == "local_openai_compatible"
    r.providers["qwen"].script = {}
    clock[0] += 24 * 3600
    assert answer_route(r, task_type="essence", capability="fast")[0] == "qwen"
    again = library_call(r, ModelRequest(prompt="hi", capability="fast", max_tokens=8), task_type="essence")
    assert again.provider == "qwen"


@pytest.mark.parametrize(
    "code, recover",
    [
        ("AUTH_FAILED", lambda r, clock: r.health.forgive("qwen")),
        ("RATE_LIMITED", lambda r, clock: r.health.clear("qwen")),
        ("INVALID_REQUEST", lambda r, clock: clock.__setitem__(0, clock[0] + 24 * 3600)),
    ],
    ids=["new-key-after-auth-failed", "settings-saved-after-rate-limit", "one-invalid-request"],
)
def test_the_first_provider_leads_again_once_nothing_refuses_it(monkeypatch, code, recover):
    from sai.models.provider_chain import answer_route

    r = _router(qwen_script={"qwen-a": code})
    r.settings.update_chain(order=["qwen", "local_openai_compatible"], fallback={})
    clock = [1000.0]
    monkeypatch.setattr(r.health, "_clock", lambda: clock[0])
    library_call(r, ModelRequest(prompt="hi", capability="fast", max_tokens=8), task_type="essence")
    r.providers["qwen"].script = {}
    recover(r, clock)
    assert r.route_refusal("qwen", "qwen-a") is None
    assert answer_route(r, task_type="essence", capability="fast")[0] == "qwen"


def test_the_next_provider_answers_after_the_first_ones_cooldowns_end_mid_walk(monkeypatch):
    chain = [f"q{i}" for i in range(14)]
    r = _router(qwen_script={m: "RATE_LIMITED" for m in chain}, qwen_chain=chain)
    clock = [1000.0]
    monkeypatch.setattr(r.health, "_clock", lambda: clock[0])
    refuse = r.providers["qwen"].generate_request

    def slow(req: ModelRequest, model: str | None = None, **kw: Any) -> ModelResponse:
        clock[0] += 2.0
        return refuse(req, model=model, **kw)

    r.providers["qwen"].generate_request = slow
    response = library_call(r, ModelRequest(prompt="hi", capability="fast", max_tokens=8), task_type="essence")
    assert response.provider == "local_openai_compatible"
    assert r.providers["local_openai_compatible"].calls == ["other-1"]


def test_a_retry_after_of_zero_still_moves_to_the_next_provider():
    r = _router(qwen_script={"qwen-a": "RATE_LIMITED"})
    refuse = r.providers["qwen"].generate_request

    def retry_now(req: ModelRequest, model: str | None = None, **kw: Any) -> ModelResponse:
        out = refuse(req, model=model, **kw)
        out.metadata = {"retry_after_s": 0.0, "http_status": 429}
        return out

    r.providers["qwen"].generate_request = retry_now
    response = library_call(r, ModelRequest(prompt="hi", capability="fast", max_tokens=8), task_type="essence")
    assert response.provider == "local_openai_compatible"
    assert r.providers["qwen"].calls == ["qwen-a"]


def test_a_first_provider_that_fails_its_probe_moves_to_the_next():
    r = _router()
    r.providers["qwen"].available = lambda: False
    response = library_call(r, ModelRequest(prompt="hi", capability="fast", max_tokens=8), task_type="essence")
    assert response.status == "ok"
    assert response.provider == "local_openai_compatible"
    assert r.providers["qwen"].calls == []


def test_every_network_provider_failing_its_probe_never_reaches_mock():
    r = _router()
    r.providers["qwen"].available = lambda: False
    r.providers["local_openai_compatible"].available = lambda: False
    response = library_call(r, ModelRequest(prompt="hi", capability="fast", max_tokens=8), task_type="essence")
    assert response.status == "error"
    assert response.error_code == "NOT_CONFIGURED"
    assert r.providers["mock"].calls == []
    assert essence.synthesize(r, SOURCES, "血壓")["error"] == "no_model"
    assert r.providers["mock"].calls == []


def test_a_refusing_mock_only_order_returns_after_one_attempt():
    cfg = {
        "providers": {"mock": {"enabled": True}},
        "routing_rules": {"default": ["mock"]},
        "privacy_preference": {"balanced": {"allow": ["mock"]}},
    }
    r = ModelRouter(config=cfg)
    mock = Fake("mock", "mock-v0", {"mock-v0": "RATE_LIMITED"})
    refuse = mock.generate_request

    def bounded(req: ModelRequest, model: str | None = None, **kw: Any) -> ModelResponse:
        assert len(mock.calls) < 3, "the walk keeps picking mock"
        return refuse(req, model=model, **kw)

    mock.generate_request = bounded
    r.providers = {"mock": mock}
    r.model_sources = {}
    r.apply_settings()
    response = library_call(r, ModelRequest(prompt="hi", capability="fast", max_tokens=8), task_type="essence")
    assert response.error_code == "RATE_LIMITED"
    assert mock.calls == ["mock-v0"]
