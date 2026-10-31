"""V1-1-CLOSEOUT-001 — anthropic, openai and qwen leave the prototype.

The three adapters already share ``http_error_response``. This file proves the
shared classification drives the same model-chain move when the HTTP is mocked:

- a bad key skips the rest of that provider's chain
- quota, rate limit and a transient error switch to the next model
- INVALID_REQUEST is returned; another model is not asked

No live network and no real keys. ``model_switches`` keeps the MODEL-CHAIN-001
shape; this file does not add cases to the existing routing tests.
"""

from __future__ import annotations

import json
from typing import Any, Optional

import httpx
import pytest

from sai.models.providers import AnthropicProvider, OpenAICompatibleProvider, OpenAIProvider
from sai.models.routing import ModelRouter
from sai.models.schema import ModelRequest

PROVIDERS = ("anthropic", "openai", "qwen")
CASES = ("auth", "quota", "rate_limit", "transient", "invalid_request")

_MODELS = {
    "anthropic": ("claude-a", "claude-b"),
    "openai": ("gpt-a", "gpt-b"),
    "qwen": ("qwen-a", "qwen-b"),
}

# Anthropic has no allocation code. A credit balance that is too low is its
# quota failure, and the shared classifier names it BILLING_REQUIRED. OpenAI
# and DashScope name the same move QUOTA_EXHAUSTED. All three switch models.
_SWITCH_REASON = {
    "quota": {
        "anthropic": "BILLING_REQUIRED",
        "openai": "QUOTA_EXHAUSTED",
        "qwen": "QUOTA_EXHAUSTED",
    },
    "rate_limit": "RATE_LIMITED",
    "transient": "TIMEOUT",
}


def _fail_body(provider: str, case: str) -> tuple[int, dict[str, Any]]:
    if case == "auth":
        if provider == "anthropic":
            body: dict[str, Any] = {
                "type": "error",
                "error": {"type": "authentication_error", "message": "invalid x-api-key"},
            }
        elif provider == "openai":
            body = {
                "error": {
                    "message": "Incorrect API key provided",
                    "type": "invalid_request_error",
                    "code": "invalid_api_key",
                }
            }
        else:
            body = {"code": "InvalidApiKey", "message": "Invalid API-key provided."}
        return 401, body
    if case == "quota":
        if provider == "anthropic":
            return 400, {
                "type": "error",
                "error": {
                    "type": "invalid_request_error",
                    "message": "Your credit balance is too low to access the Anthropic API.",
                },
            }
        if provider == "openai":
            return 429, {
                "error": {
                    "message": "You exceeded your current quota, please check your plan and billing details.",
                    "type": "insufficient_quota",
                    "code": "insufficient_quota",
                }
            }
        # The message must not say quota or billing. Status 403 alone is
        # AUTH_FAILED; only AllocationQuota.FreeTierOnly makes this a quota miss.
        return 403, {
            "error": {
                "message": "This model cannot be called until the account is updated.",
                "type": "AllocationQuota.FreeTierOnly",
                "code": "AllocationQuota.FreeTierOnly",
            }
        }
    if case == "rate_limit":
        if provider == "anthropic":
            body = {"type": "error", "error": {"type": "rate_limit_error", "message": "too many requests"}}
        elif provider == "openai":
            body = {
                "error": {
                    "message": "Rate limit reached",
                    "type": "rate_limit_exceeded",
                    "code": "rate_limit_exceeded",
                }
            }
        else:
            body = {"code": "Throttling", "message": "too many requests"}
        return 429, body
    msg = "Unsupported parameter: temperature"
    if provider == "anthropic":
        body = {"type": "error", "error": {"type": "invalid_request_error", "message": msg}}
    elif provider == "openai":
        body = {"error": {"message": msg, "type": "invalid_request_error", "code": "invalid_request_error"}}
    else:
        body = {"code": "InvalidParameter", "message": msg}
    return 400, body


def _ok_body(provider: str, model: str) -> dict[str, Any]:
    if provider == "anthropic":
        return {
            "id": "msg_test",
            "model": model,
            "type": "message",
            "content": [{"type": "text", "text": "ok"}],
            "stop_reason": "end_turn",
        }
    if provider == "openai":
        return {"id": "resp_test", "model": model, "status": "completed", "output_text": "ok"}
    return {
        "model": model,
        "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
    }


def _router(monkeypatch: pytest.MonkeyPatch, provider: str, case: str) -> tuple[ModelRouter, list[str]]:
    first, second = _MODELS[provider]
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"data": []})
        model = json.loads(request.content)["model"]
        calls.append(model)
        if model == second:
            return httpx.Response(200, json=_ok_body(provider, model))
        if case == "transient":
            raise httpx.TimeoutException("timed out")
        status, body = _fail_body(provider, case)
        return httpx.Response(status, json=body)

    transport = httpx.MockTransport(handler)
    real_client = httpx.Client

    def client(*args: Any, transport: Optional[httpx.BaseTransport] = None, **kwargs: Any) -> httpx.Client:
        return real_client(*args, transport=transport or httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(httpx, "Client", client)

    providers: dict[str, Any] = {
        "mock": {"enabled": True},
        "anthropic": {"enabled": False},
        "openai": {"enabled": False},
        "kimi": {"enabled": False},
        "groq": {"enabled": False},
        "qwen": {"enabled": False},
        "hermes": {"enabled": False},
        "local_openai_compatible": {"enabled": False},
    }
    providers[provider] = {
        "enabled": True,
        "model": first,
        "model_chain": {"GENERAL": [first, second]},
    }
    router = ModelRouter(
        config={
            "providers": providers,
            "routing_rules": {"default": [provider, "mock"]},
            "privacy_preference": {"balanced": {"allow": [provider, "mock"]}},
        }
    )
    if provider == "anthropic":
        built: Any = AnthropicProvider(model=first, api_key="sk-ant-test-exit-prototype", transport=transport)
    elif provider == "openai":
        built = OpenAIProvider(model=first, api_key="sk-test-exit-prototype", transport=transport)
    else:
        built = OpenAICompatibleProvider(
            name="qwen",
            base_url="https://dashscope.invalid/compatible-mode/v1",
            model=first,
            api_key="sk-qwen-test-exit-prototype",
        )
    router.providers[provider] = built
    return router, calls


@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize("case", CASES)
def test_three_adapters_leave_prototype_together(monkeypatch: pytest.MonkeyPatch, provider: str, case: str) -> None:
    first, second = _MODELS[provider]
    router, calls = _router(monkeypatch, provider, case)
    result = router.generate_request(ModelRequest(prompt="hi"))

    if case == "auth":
        assert calls == [first]
        # MODEL-CHAIN-002: AUTH_FAILED ends the provider; no silent hop to mock.
        assert result.status == "error" and result.error_code == "AUTH_FAILED"
        assert result.provider == provider and result.mock is False
        assert "model_switches" not in result.metadata
        failed = result.metadata["attempts"][0]
        assert (failed["provider"], failed["model"], failed["outcome"], failed["error_code"]) == (
            provider,
            first,
            "FAILED",
            "AUTH_FAILED",
        )
        return

    if case == "invalid_request":
        assert calls == [first]
        assert (result.status, result.provider, result.model, result.error_code) == (
            "error",
            provider,
            first,
            "INVALID_REQUEST",
        )
        assert "model_switches" not in result.metadata
        assert [a["provider"] for a in result.metadata["attempts"]] == [provider]
        return

    reason = _SWITCH_REASON[case]
    expected = reason[provider] if isinstance(reason, dict) else reason
    assert calls == [first, second]
    assert (result.status, result.provider, result.model) == ("ok", provider, second)
    assert result.metadata["model_switches"] == [
        {"provider": provider, "from": first, "to": second, "reason": expected}
    ]
    assert [(a["model"], a["outcome"]) for a in result.metadata["attempts"]] == [
        (first, "FAILED"),
        (second, "SUCCESS"),
    ]
    if case == "quota":
        failed = result.metadata["attempts"][0]
        if provider == "qwen":
            assert (failed["native_code"], failed["http_status"]) == ("AllocationQuota.FreeTierOnly", 403)
        elif provider == "openai":
            assert (failed["native_code"], failed["http_status"]) == ("insufficient_quota", 429)
        else:
            assert failed["http_status"] == 400
            assert "credit balance" in failed["message"].lower()
