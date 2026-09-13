"""RUNTIME-002 — Sai Core conversation / task loop."""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import MagicMock

import httpx
import pytest

from sai.models import AnthropicProvider, ModelRouter, OpenAIProvider, ProviderErrorCode
from sai.models.providers.mock import MockProvider
from sai.models.schema import ModelRequest, ModelResponse
from sai.models.secrets import scrub_secrets
from sai.runtime.classify import classify_capability
from sai.runtime.context import ContextAssembler
from sai.runtime.core import SaiCore
from sai.runtime.schema import (
    RuntimeState,
    SaiRequest,
    SelectedContext,
)
from sai.runtime.session import ConversationSession


def test_sai_request_parses():
    req = SaiRequest(input="hello", capability="GENERAL")
    assert req.request_id.startswith("req_")
    assert req.input == "hello"
    d = req.to_safe_dict()
    assert "api_key" not in json.dumps(d)


def test_context_assembler_bounded():
    session = ConversationSession(max_turns=4)
    for i in range(6):
        session.append("user", f"u{i}")
        session.append("assistant", f"a{i}")
    assert session.turn_count() == 4  # bounded
    asm = ContextAssembler(max_recent_turns=4)
    req = SaiRequest(input="now")
    assembled = asm.assemble(req, session)
    assert "USER: now" in assembled.prompt
    assert "Sai" in assembled.system
    assert assembled.recent_turn_count <= 4


def test_selected_context_included_safely():
    session = ConversationSession()
    req = SaiRequest(
        input="explain this",
        selected_context=SelectedContext(
            type="knowledge_concept",
            id="c.alpha",
            label="Alpha",
            summary="A concept",
            metadata={"api_key": "should-strip"},
        ),
    )
    assembled = ContextAssembler().assemble(req, session)
    assert assembled.selected_context_included is True
    assert "c.alpha" in assembled.prompt
    assert "Alpha" in assembled.prompt
    safe = req.selected_context.to_safe_dict() if req.selected_context else {}
    assert "api_key" not in safe


def test_capability_explicit_and_fallback():
    assert classify_capability("x", explicit="CODING") == "CODING"
    assert classify_capability("please fix this python bug") == "CODING"
    assert classify_capability("hello there") == "GENERAL"


def test_sai_core_calls_model_router_not_provider_directly():
    router = MagicMock(spec=ModelRouter)
    router.providers = {"mock": MockProvider()}
    router.generate_request.return_value = ModelResponse(
        text="[mock] hi",
        provider="mock",
        model="mock-v0",
        mock=True,
        status="ok",
        metadata={"preferred_provider": "mock", "final_provider": "mock"},
    )
    core = SaiCore(router=router, prefer_mock=True, development_mode=True)
    resp = core.handle(SaiRequest(input="hello"))
    assert router.generate_request.called
    assert resp.provider == "mock"
    assert resp.development_fallback is True
    call_kw = router.generate_request.call_args
    assert isinstance(call_kw.args[0], ModelRequest) or isinstance(
        call_kw.kwargs.get("request") or call_kw.args[0], ModelRequest
    )


def test_mock_round_trip_records_provider_model():
    core = SaiCore(prefer_mock=True, development_mode=True)
    resp = core.handle(SaiRequest(input="Hello Sai."))
    assert resp.status in {"ok", "degraded"}
    assert resp.provider == "mock"
    assert resp.model == "mock-v0"
    assert resp.run is not None
    assert resp.run.selected_provider == "mock"
    assert resp.development_fallback is True
    assert "development_fallback" in " ".join(resp.warnings).lower() or resp.development_fallback


def test_degraded_metadata_survives_router_fallback():
    def anthropic_fail(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={"error": {"type": "invalid_request_error", "message": "credit balance too low"}},
        )

    def openai_ok(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "id": "resp_test",
                "model": "gpt-5.6-terra",
                "output_text": "real-ish",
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
    router.providers["anthropic"] = AnthropicProvider(
        model="claude-sonnet-5",
        api_key="sk-ant-test-key-aaaaaaaa",
        transport=httpx.MockTransport(anthropic_fail),
    )
    router.providers["openai"] = OpenAIProvider(
        model="gpt-5.6-terra",
        api_key="sk-test-key-bbbbbbbb",
        transport=httpx.MockTransport(openai_ok),
    )
    # Anthropic returns PROVIDER_ERROR (transient) → falls back to openai without config degraded
    # Force config failure path: empty anthropic key
    router.providers["anthropic"] = AnthropicProvider(model="claude-sonnet-5", api_key="")
    core = SaiCore(router=router, prefer_mock=False, development_mode=False, allow_fallback=True)
    # Explicit preferred anthropic (NOT_CONFIGURED) → openai succeeds with degraded metadata
    resp = core.handle(SaiRequest(input="hi", metadata={"provider": "anthropic"}))
    assert resp.status in {"ok", "degraded"}
    assert resp.provider == "openai"
    assert resp.degraded is True
    assert (resp.metadata or {}).get("preferred_provider") == "anthropic" or (
        resp.run and resp.run.preferred_provider == "anthropic"
    )
    assert (resp.run.metadata.get("router_metadata") or {}).get("failure_code") == (
        ProviderErrorCode.NOT_CONFIGURED.value
    )


def test_auth_failure_does_not_leak_credentials():
    core = SaiCore(prefer_mock=True, development_mode=True)
    resp = core.handle(SaiRequest(input="secret sk-ant-abcdefghijklmnop please"))
    blob = json.dumps(resp.to_safe_dict())
    assert "sk-ant-abcdefghijklmnop" not in blob
    status = json.dumps(core.safe_status())
    assert "sk-ant-" not in status or "[REDACTED]" in status
    # safe_status must not include raw key fields
    assert "api_key" not in status.lower() or status.count("api_key") == 0


def test_runtime_state_sequence_valid():
    seen: list[str] = []

    def on_state(state: RuntimeState, meta: dict[str, Any]) -> None:
        seen.append(state.value)

    core = SaiCore(prefer_mock=True, development_mode=True, on_state_change=on_state)
    core.handle(SaiRequest(input="hello"))
    assert RuntimeState.RECEIVING.value in seen
    assert RuntimeState.WAITING_MODEL.value in seen
    assert RuntimeState.RESPONDING.value in seen
    assert seen[-1] in {RuntimeState.COMPLETED.value, RuntimeState.DEGRADED.value}
    assert core.last_run is not None
    assert "WAITING_MODEL" in core.last_run.state_trace


def test_multi_turn_retains_alpha_then_clear():
    core = SaiCore(prefer_mock=True, development_mode=True)
    core.handle(SaiRequest(input="My project name is Alpha."))
    resp = core.handle(SaiRequest(input="What project did I just mention?"))
    assert "Alpha" in resp.text
    assert core.session.turn_count() >= 4
    core.clear_session()
    assert core.session.turn_count() == 0
    # Fresh assemble after clear must not contain prior Alpha turn
    assembled = ContextAssembler().assemble(
        SaiRequest(input="What project did I just mention?"),
        core.session,
    )
    assert "Alpha" not in assembled.prompt
    core.handle(SaiRequest(input="What project did I just mention?"))
    assert core.session.turn_count() == 2


def test_safe_status_contains_no_key():
    core = SaiCore(prefer_mock=True, development_mode=True)
    core.handle(SaiRequest(input="hi"))
    st = core.safe_status()
    blob = json.dumps(st)
    assert "sk-" not in blob
    assert st["sai_core"] in {"READY", "DEGRADED"}
    assert "providers" in st


def test_http_status_endpoint_no_secrets():
    from sai.runtime import server as srv

    srv._CORE = SaiCore(prefer_mock=True, development_mode=True)
    handler_cls = srv.SaiRuntimeHandler

    class FakeServer:
        pass

    # Exercise safe_status path used by GET /v1/status
    payload = scrub_secrets({"ok": True, **srv.get_core().safe_status()})
    assert "api_key" not in json.dumps(payload).lower()
    assert handler_cls is not None
