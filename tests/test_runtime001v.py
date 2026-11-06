"""RUNTIME-001V — model lifecycle, secrets precedence, degraded fallback."""

from __future__ import annotations

import json
import os
from pathlib import Path

import httpx
import pytest
import yaml

from sai.models import (
    AnthropicProvider,
    ModelRequest,
    ModelRouter,
    OpenAIProvider,
    ProviderErrorCode,
)
from sai.models.providers.anthropic import DEFAULT_HEALTH_MODEL as ANT_HEALTH
from sai.models.providers.anthropic import DEFAULT_MODEL as ANT_MAIN
from sai.models.providers.openai import DEFAULT_HEALTH_MODEL as OAI_HEALTH
from sai.models.providers.openai import DEFAULT_MODEL as OAI_MAIN
from sai.models.secrets import get_api_key, load_dotenv_once, reset_dotenv_cache_for_tests
from sai.paths import get_sai_root


def test_default_models_are_current_configurable_ids():
    assert ANT_MAIN == "claude-sonnet-5"
    assert ANT_HEALTH == "claude-haiku-4-5-20251001"
    assert OAI_MAIN == "gpt-5.6-terra"
    assert OAI_HEALTH == "gpt-5.6-luna"
    cfg = yaml.safe_load((get_sai_root() / "config" / "models.yaml").read_text(encoding="utf-8"))
    assert cfg["providers"]["anthropic"]["model"] == "claude-sonnet-5"
    assert cfg["providers"]["anthropic"]["health_model"] == "claude-haiku-4-5-20251001"
    assert cfg["providers"]["openai"]["model"] == "gpt-5.6-terra"
    assert cfg["providers"]["openai"]["health_model"] == "gpt-5.6-luna"
    assert "claude-sonnet-4-20250514" not in yaml.dump(cfg)


def test_health_model_used_for_smoke_not_main():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode())
        seen["model"] = body["model"]
        return httpx.Response(
            200,
            json={
                "id": "msg_test",
                "model": body["model"],
                "content": [{"type": "text", "text": "SAI_OK"}],
                "usage": {"input_tokens": 1, "output_tokens": 1},
            },
        )

    p = AnthropicProvider(
        model="claude-sonnet-5",
        health_model="claude-haiku-4-5-20251001",
        api_key="sk-ant-test-key-aaaaaaaa",
        transport=httpx.MockTransport(handler),
    )
    result = p.smoke_check()
    assert result.status == "ok"
    assert seen["model"] == "claude-haiku-4-5-20251001"
    assert p.model == "claude-sonnet-5"


def test_error_classification_sets():
    from sai.models.schema import CONFIGURATION_ERRORS, TRANSIENT_ERRORS

    assert ProviderErrorCode.NOT_CONFIGURED in CONFIGURATION_ERRORS
    assert ProviderErrorCode.AUTH_FAILED in CONFIGURATION_ERRORS
    assert ProviderErrorCode.INVALID_MODEL in CONFIGURATION_ERRORS
    assert ProviderErrorCode.NOT_CONFIGURED not in TRANSIENT_ERRORS
    assert ProviderErrorCode.TIMEOUT in TRANSIENT_ERRORS
    assert ProviderErrorCode.NETWORK in TRANSIENT_ERRORS
    assert ProviderErrorCode.RATE_LIMITED in TRANSIENT_ERRORS
    assert ProviderErrorCode.PROVIDER_ERROR in TRANSIENT_ERRORS


def test_not_configured_fallback_is_degraded_not_silent():
    def openai_ok(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "id": "resp_test",
                "model": "gpt-5.6-luna",
                "output_text": "SAI_OK",
                "usage": {"input_tokens": 1, "output_tokens": 1},
            },
        )

    router = ModelRouter(
        config={
            "providers": {
                "mock": {"enabled": True},
                "anthropic": {"enabled": True, "model": "claude-sonnet-5"},
                "openai": {"enabled": True, "model": "gpt-5.6-terra"},
                "local_openai_compatible": {"enabled": False},
                "hermes": {"enabled": False},
            },
            "routing_rules": {"default": ["anthropic", "openai", "mock"]},
            "privacy_preference": {"balanced": {"allow": ["anthropic", "openai", "mock"]}},
            "latency_preference": {"medium": {"prefer": ["anthropic", "openai"]}},
        }
    )
    # Preferred Anthropic has empty override → NOT_CONFIGURED (no env fallback)
    router.providers["anthropic"] = AnthropicProvider(
        model="claude-sonnet-5",
        api_key="",
    )
    router.providers["openai"] = OpenAIProvider(
        model="gpt-5.6-terra",
        health_model="gpt-5.6-luna",
        api_key="sk-test-key-bbbbbbbb",
        transport=httpx.MockTransport(openai_ok),
    )
    result = router.generate("hi", provider="anthropic", allow_fallback=True)
    assert result.status == "ok"
    assert result.provider == "openai"
    assert result.metadata
    assert result.metadata.get("degraded") is True
    assert result.metadata.get("failure_code") == ProviderErrorCode.NOT_CONFIGURED.value
    assert result.metadata.get("preferred_provider") == "anthropic"
    assert result.metadata.get("failed_provider") == "anthropic"
    assert result.metadata.get("final_provider") == "openai"
    statuses = router.provider_statuses(live=False)["providers"]
    assert statuses["anthropic"]["configured"] is False
    assert statuses["anthropic"]["available"] is False
    assert statuses["anthropic"].get("error_code") == ProviderErrorCode.NOT_CONFIGURED.value
    assert statuses["openai"]["configured"] is True



def test_invalid_model_fallback_is_degraded_not_silent():
    def anthropic_invalid(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            404,
            json={"error": {"type": "not_found_error", "message": "model: bad-model"}},
        )

    def openai_ok(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "id": "resp_test",
                "model": "gpt-5.6-luna",
                "output_text": "SAI_OK",
                "usage": {"input_tokens": 1, "output_tokens": 1},
            },
        )

    router = ModelRouter(
        config={
            "providers": {
                "mock": {"enabled": True},
                "anthropic": {"enabled": True, "model": "bad-model"},
                "openai": {"enabled": True, "model": "gpt-5.6-terra"},
                "local_openai_compatible": {"enabled": False},
                "hermes": {"enabled": False},
            },
            "routing_rules": {"default": ["anthropic", "openai", "mock"]},
            "privacy_preference": {"balanced": {"allow": ["anthropic", "openai", "mock"]}},
            "latency_preference": {"medium": {"prefer": ["anthropic", "openai"]}},
        }
    )
    router.providers["anthropic"] = AnthropicProvider(
        model="bad-model",
        api_key="sk-ant-test-key-aaaaaaaa",
        transport=httpx.MockTransport(anthropic_invalid),
    )
    router.providers["openai"] = OpenAIProvider(
        model="gpt-5.6-terra",
        health_model="gpt-5.6-luna",
        api_key="sk-test-key-bbbbbbbb",
        transport=httpx.MockTransport(openai_ok),
    )
    router.settings.update_chain(order=[], fallback={"anthropic": True, "openai": True})  # 可以當備援 ticked for both
    result = router.generate("hi", provider="anthropic", allow_fallback=True)
    assert result.status == "ok"
    assert result.provider == "openai"
    assert result.metadata
    assert result.metadata.get("degraded") is True
    assert result.metadata.get("failure_code") == ProviderErrorCode.INVALID_MODEL.value
    assert result.metadata.get("preferred_provider") == "anthropic"
    assert result.metadata.get("failed_provider") == "anthropic"
    assert "anthropic" in result.metadata.get("attempted_providers", [])


def test_malformed_does_not_fallback():
    class Boom(AnthropicProvider):
        def generate_request(self, request, **kwargs):  # type: ignore[no-untyped-def]
            from sai.models.schema import ModelResponse

            return ModelResponse(
                text="",
                provider="anthropic",
                model="x",
                status="error",
                error="bad request shape",
                error_code=ProviderErrorCode.MALFORMED.value,
            )

    router = ModelRouter(
        config={
            "providers": {
                "mock": {"enabled": True},
                "anthropic": {"enabled": True},
                "openai": {"enabled": True},
                "local_openai_compatible": {"enabled": False},
                "hermes": {"enabled": False},
            },
            "routing_rules": {"default": ["anthropic", "openai", "mock"]},
            "privacy_preference": {"balanced": {"allow": ["anthropic", "openai", "mock"]}},
            "latency_preference": {"medium": {"prefer": ["anthropic"]}},
        }
    )
    router.providers["anthropic"] = Boom(api_key="sk-ant-test-key-aaaaaaaa")
    router.providers["openai"] = OpenAIProvider(api_key="sk-test-key-bbbbbbbb")
    result = router.generate("hi", provider="anthropic", allow_fallback=True)
    assert result.error_code == ProviderErrorCode.MALFORMED.value
    assert result.provider == "anthropic"
    assert result.metadata
    assert result.metadata.get("attempted_providers") == ["anthropic"]


def test_secret_precedence_process_over_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    reset_dotenv_cache_for_tests()
    monkeypatch.setenv("OPENAI_API_KEY", "from-process-abcdefgh")
    key = get_api_key("OPENAI_API_KEY")
    assert key == "from-process-abcdefgh"
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    reset_dotenv_cache_for_tests()


def test_env_local_overrides_dotenv_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    (tmp_path / ".env").write_text("RUNTIME001V_TEST_KEY=from-env-file-xxxx\n", encoding="utf-8")
    (tmp_path / ".env.local").write_text("RUNTIME001V_TEST_KEY=from-env-local-yyyy\n", encoding="utf-8")
    monkeypatch.delenv("RUNTIME001V_TEST_KEY", raising=False)
    monkeypatch.setattr("sai.models.secrets._project_root", lambda: tmp_path)
    reset_dotenv_cache_for_tests()
    assert get_api_key("RUNTIME001V_TEST_KEY") == "from-env-local-yyyy"
    monkeypatch.setenv("RUNTIME001V_TEST_KEY", "from-process-zzzzzzzz")
    reset_dotenv_cache_for_tests()
    assert get_api_key("RUNTIME001V_TEST_KEY") == "from-process-zzzzzzzz"
    monkeypatch.delenv("RUNTIME001V_TEST_KEY", raising=False)
    reset_dotenv_cache_for_tests()


def test_secret_redaction_still_works():
    from sai.models.secrets import redact, scrub_secrets

    assert "[REDACTED]" in redact("err sk-ant-abcdefghijklmnop")
    cleaned = scrub_secrets({"api_key": "x", "msg": "sk-proj-abcdefghijklmnop"})
    assert "api_key" not in cleaned


def test_gitignore_covers_env_local():
    text = (Path(__file__).resolve().parent.parent / ".gitignore").read_text(encoding="utf-8")  # repo file
    assert ".env" in text
    assert ".env.local" in text
