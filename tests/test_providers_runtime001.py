"""RUNTIME-001 — provider adapters + router (mocked; no real API keys required)."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from sai.models import (
    AnthropicProvider,
    ModelRequest,
    ModelRouter,
    ModelResponse,
    OpenAIProvider,
    ProviderErrorCode,
    scrub_secrets,
)
from sai.models.providers.anthropic import ANTHROPIC_API_URL
from sai.models.secrets import redact


def _anthropic_ok_handler(request: httpx.Request) -> httpx.Response:
    assert "x-api-key" in request.headers
    body = json.loads(request.content.decode())
    assert body["model"]
    assert body["messages"]
    return httpx.Response(
        200,
        json={
            "id": "msg_test",
            "model": body["model"],
            "content": [{"type": "text", "text": "SAI_OK"}],
            "usage": {"input_tokens": 8, "output_tokens": 3},
        },
    )


def _openai_ok_handler(request: httpx.Request) -> httpx.Response:
    assert request.headers.get("Authorization", "").startswith("Bearer ")
    body = json.loads(request.content.decode())
    assert body["model"]
    assert "input" in body
    return httpx.Response(
        200,
        json={
            "id": "resp_test",
            "model": body["model"],
            "output_text": "SAI_OK",
            "output": [
                {
                    "type": "message",
                    "content": [{"type": "output_text", "text": "SAI_OK"}],
                }
            ],
            "usage": {"input_tokens": 8, "output_tokens": 3},
        },
    )


def test_anthropic_adapter_normalizes_success():
    transport = httpx.MockTransport(_anthropic_ok_handler)
    p = AnthropicProvider(api_key="sk-ant-test-key-aaaaaaaa", transport=transport)
    result = p.generate_request(ModelRequest(prompt="Reply with exactly: SAI_OK", max_tokens=16))
    assert result.status == "ok"
    assert result.text == "SAI_OK"
    assert result.provider == "anthropic"
    assert result.usage is not None
    assert result.latency_ms is not None
    assert "sk-ant" not in json.dumps(result.to_safe_dict())


def test_openai_adapter_normalizes_success():
    transport = httpx.MockTransport(_openai_ok_handler)
    p = OpenAIProvider(api_key="sk-test-key-bbbbbbbb", transport=transport)
    result = p.generate_request(ModelRequest(prompt="Reply with exactly: SAI_OK", max_tokens=16))
    assert result.status == "ok"
    assert result.text == "SAI_OK"
    assert result.provider == "openai"
    assert result.usage is not None
    assert result.metadata and result.metadata.get("api") == "openai.responses"


def test_missing_anthropic_key_not_configured():
    p = AnthropicProvider(api_key="")
    result = p.generate("hi")
    assert result.error_code == ProviderErrorCode.NOT_CONFIGURED.value
    assert result.status == "not_configured"
    assert p.configured() is False


def test_missing_openai_key_not_configured():
    p = OpenAIProvider(api_key="")
    result = p.generate("hi")
    assert result.error_code == ProviderErrorCode.NOT_CONFIGURED.value
    assert p.configured() is False


def test_auth_failure_normalized_safely():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": "invalid x-api-key sk-ant-LEAKED123456"}})

    p = AnthropicProvider(api_key="sk-ant-test-key-aaaaaaaa", transport=httpx.MockTransport(handler))
    result = p.generate("hi")
    assert result.error_code == ProviderErrorCode.AUTH_FAILED.value
    assert "sk-ant-LEAKED" not in (result.error or "")
    assert "sk-ant-test" not in json.dumps(result.to_safe_dict())


def test_timeout_normalized():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.TimeoutException("timed out")

    p = OpenAIProvider(api_key="sk-test-key-bbbbbbbb", transport=httpx.MockTransport(handler))
    result = p.generate("hi")
    assert result.error_code == ProviderErrorCode.TIMEOUT.value


def test_invalid_model_normalized():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            404,
            json={"error": {"type": "not_found_error", "message": "model not found: nope"}},
        )

    p = AnthropicProvider(api_key="sk-ant-test-key-aaaaaaaa", transport=httpx.MockTransport(handler))
    result = p.generate("hi")
    assert result.error_code in {
        ProviderErrorCode.INVALID_MODEL.value,
        ProviderErrorCode.PROVIDER_ERROR.value,
    }


def test_api_key_never_in_response_serialization():
    transport = httpx.MockTransport(_anthropic_ok_handler)
    secret = "sk-ant-SUPERSECRETKEY99999"
    p = AnthropicProvider(api_key=secret, transport=transport)
    result = p.generate("hi")
    blob = json.dumps(result.to_safe_dict())
    assert secret not in blob
    assert "SUPERSECRET" not in blob


def test_router_can_select_anthropic():
    router = ModelRouter(
        config={
            "providers": {
                "mock": {"enabled": True},
                "anthropic": {"enabled": True, "model": "claude-test"},
                "openai": {"enabled": False},
                "local_openai_compatible": {"enabled": False},
                "hermes": {"enabled": False},
            },
            "routing_rules": {"default": ["anthropic", "mock"]},
            "privacy_preference": {"balanced": {"allow": ["anthropic", "mock"]}},
            "latency_preference": {"medium": {"prefer": ["anthropic"]}},
        }
    )
    # Inject configured mock transport provider
    router.providers["anthropic"] = AnthropicProvider(
        model="claude-test",
        api_key="sk-ant-test-key-aaaaaaaa",
        transport=httpx.MockTransport(_anthropic_ok_handler),
    )
    selected = router.route_model(provider="anthropic")
    assert selected.name == "anthropic"
    result = router.generate("hi", provider="anthropic", allow_fallback=False)
    assert result.provider == "anthropic"
    assert result.status == "ok"


def test_router_can_select_openai():
    router = ModelRouter(
        config={
            "providers": {
                "mock": {"enabled": True},
                "openai": {"enabled": True, "model": "gpt-test"},
                "anthropic": {"enabled": False},
                "local_openai_compatible": {"enabled": False},
                "hermes": {"enabled": False},
            },
            "routing_rules": {"default": ["openai", "mock"]},
            "privacy_preference": {"balanced": {"allow": ["openai", "mock"]}},
            "latency_preference": {"medium": {"prefer": ["openai"]}},
        }
    )
    router.providers["openai"] = OpenAIProvider(
        model="gpt-test",
        api_key="sk-test-key-bbbbbbbb",
        transport=httpx.MockTransport(_openai_ok_handler),
    )
    result = router.generate("hi", provider="openai", allow_fallback=False)
    assert result.provider == "openai"
    assert result.status == "ok"


def test_fallback_records_final_provider():
    def anthropic_fail(request: httpx.Request) -> httpx.Response:
        raise httpx.TimeoutException("timeout")

    router = ModelRouter(
        config={
            "providers": {
                "mock": {"enabled": True},
                "anthropic": {"enabled": True, "model": "claude-test"},
                "openai": {"enabled": True, "model": "gpt-test"},
                "local_openai_compatible": {"enabled": False},
                "hermes": {"enabled": False},
            },
            "routing_rules": {"default": ["anthropic", "openai", "mock"]},
            "privacy_preference": {
                "balanced": {"allow": ["anthropic", "openai", "mock"]}
            },
            "latency_preference": {"medium": {"prefer": ["anthropic", "openai"]}},
        }
    )
    router.providers["anthropic"] = AnthropicProvider(
        api_key="sk-ant-test-key-aaaaaaaa",
        transport=httpx.MockTransport(anthropic_fail),
    )
    router.providers["openai"] = OpenAIProvider(
        api_key="sk-test-key-bbbbbbbb",
        transport=httpx.MockTransport(_openai_ok_handler),
    )
    router.settings.update_chain(order=[], fallback={"anthropic": True, "openai": True})  # 可以當備援 ticked for both
    result = router.generate("hi", provider="anthropic", allow_fallback=True)
    assert result.status == "ok"
    assert result.provider == "openai"
    assert result.metadata
    assert "anthropic" in result.metadata.get("attempted_providers", [])
    assert result.metadata.get("final_provider") == "openai"


def test_provider_status_contains_no_credential_value():
    router = ModelRouter(
        config={
            "providers": {
                "mock": {"enabled": True},
                "anthropic": {"enabled": True, "model": "claude-test"},
                "openai": {"enabled": True, "model": "gpt-test"},
                "local_openai_compatible": {"enabled": False},
                "hermes": {"enabled": False},
            },
            "routing_rules": {"default": ["mock"]},
            "privacy_preference": {"balanced": {"allow": ["mock", "anthropic", "openai"]}},
            "latency_preference": {"medium": {"prefer": ["mock"]}},
        }
    )
    router.providers["anthropic"] = AnthropicProvider(
        api_key="sk-ant-test-key-aaaaaaaa",
        transport=httpx.MockTransport(_anthropic_ok_handler),
    )
    status = router.provider_statuses(live=False)
    blob = json.dumps(status)
    assert "sk-ant" not in blob
    assert "api_key" not in blob.lower() or "api_key_env" in blob.lower()
    # Ensure raw key absent
    assert "aaaaaaaa" not in blob


def test_redact_and_scrub():
    assert "[REDACTED]" in redact("failed sk-ant-abcdefghijklmnop")
    cleaned = scrub_secrets({"api_key": "secret", "msg": "ok sk-proj-abcdefghijklmnop"})
    assert "api_key" not in cleaned
    assert "[REDACTED]" in cleaned["msg"]


def test_scrub_redacts_a_configured_key_at_every_depth(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY_3", "plainkey12345")
    cleaned = scrub_secrets({"rows": [{"note": "uses plainkey12345 here"}, "plainkey12345"], "n": 3})
    assert cleaned == {"rows": [{"note": "uses [REDACTED] here"}, "[REDACTED]"], "n": 3}
    assert redact("plainkey12345") == "[REDACTED]"


def test_legacy_mock_router_still_works():
    """MODEL-CHAIN-002: local_only without a live local endpoint is an error;
    an explicit mock pin still answers."""
    router = ModelRouter()
    result = router.generate("hello", task_type="classification", privacy_requirement="local_only")
    assert result.status == "error" and result.mock is False
    pinned = router.generate("hello", task_type="classification", privacy_requirement="local_only", provider="mock")
    assert pinned.text and pinned.provider == "mock"
