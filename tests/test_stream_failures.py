"""A stream that fails or stops short is a failed call, never an empty or cut answer reported as success."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from sai.models.providers.openai_compatible import OpenAICompatibleProvider
from sai.models.routing import ModelRouter
from sai.models.schema import ModelRequest, ModelResponse

pytestmark = pytest.mark.quick

RATE_LIMIT = {"error": {"message": "Rate limit reached", "type": "tokens", "code": "rate_limit_exceeded"}}
_Client = httpx.Client


def _delta(text: str, finish: str | None = None) -> dict[str, Any]:
    return {"choices": [{"delta": {"content": text}, "finish_reason": finish}]}


def _sse(*events: Any) -> httpx.Response:
    body = "".join(f"data: {e if isinstance(e, str) else json.dumps(e)}\n\n" for e in events)
    return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=body.encode())


def _client_factory(handler: Callable[[httpx.Request], httpx.Response]) -> Callable[..., httpx.Client]:
    return lambda **kw: _Client(transport=httpx.MockTransport(handler), **kw)


def _stream(*events: Any) -> tuple[ModelResponse, list[str]]:
    seen: list[str] = []
    provider = OpenAICompatibleProvider("local", "http://x/v1", "m", api_key="k")
    result = provider.generate(
        "hi", on_chunk=seen.append, http_client_factory=_client_factory(lambda _r: _sse(*events))
    )
    return result, seen


@pytest.mark.parametrize(
    "event, code",
    [
        (RATE_LIMIT, "RATE_LIMITED"),
        ({"error": {"message": "slow down", "code": 429}}, "RATE_LIMITED"),
        ({"error": {"message": "no", "status_code": 401}}, "AUTH_FAILED"),
        ({"error": {"message": "backend crashed"}}, "PROVIDER_ERROR"),
        ({"error": "quota exceeded"}, "QUOTA_EXHAUSTED"),
    ],
)
def test_an_error_event_is_a_classified_failure(event: dict[str, Any], code: str) -> None:
    result, seen = _stream(event, "[DONE]")
    assert (result.status, result.error_code, result.text, seen) == ("error", code, "", [])
    assert (result.metadata or {})["streamed"] is False


def test_an_error_event_after_text_keeps_the_text_and_says_it_was_sent() -> None:
    result, seen = _stream(_delta("Hello"), RATE_LIMIT)
    assert (result.status, result.error_code, result.text, seen) == ("error", "RATE_LIMITED", "Hello", ["Hello"])
    assert (result.metadata or {})["streamed"] is True


@pytest.mark.parametrize("events", [[], [_delta("Hello")]])
def test_a_stream_without_an_end_marker_is_a_network_failure(events: list[Any]) -> None:
    result, seen = _stream(*events)
    assert (result.status, result.error_code) == ("error", "NETWORK")
    assert (result.metadata or {})["streamed"] is bool(seen)


@pytest.mark.parametrize("events", [[_delta("Hello", "stop")], [_delta("Hello"), "[DONE]"]])
def test_either_end_marker_completes_the_answer(events: list[Any]) -> None:
    result, _seen = _stream(*events)
    assert (result.status, result.text) == ("ok", "Hello")


def test_an_event_that_is_not_an_object_is_skipped() -> None:
    result, seen = _stream(_delta("Hel"), "5", "null", "[1]", _delta("lo", "stop"))
    assert (result.status, result.text, seen) == ("ok", "Hello", ["Hel", "lo"])


def test_a_malformed_event_after_text_still_says_text_was_sent() -> None:
    result, seen = _stream(_delta("Hello"), {"choices": [7]})
    assert (result.status, result.text, seen) == ("error", "Hello", ["Hello"])
    assert (result.metadata or {})["streamed"] is True


def _router(monkeypatch: pytest.MonkeyPatch, groq: list[Any]) -> tuple[ModelRouter, list[str]]:
    called: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"data": []})
        called.append(request.url.host)
        return _sse(*groq) if "groq" in request.url.host else _sse(_delta("real answer", "stop"))

    monkeypatch.setattr(httpx, "Client", _client_factory(handler))
    providers: dict[str, Any] = {n: {"enabled": False} for n in ("local_openai_compatible", "anthropic", "openai")}
    for name in ("groq", "cerebras"):
        monkeypatch.setenv(f"{name.upper()}_API_KEY", "k-test")
        providers[name] = {"enabled": True, "api_key_env": f"{name.upper()}_API_KEY"}
    return ModelRouter(config={"providers": providers, "routing_rules": {"default": ["groq", "cerebras"]}}), called


def test_the_router_falls_back_when_the_stream_carries_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    router, called = _router(monkeypatch, [RATE_LIMIT])
    seen: list[str] = []
    result = router.generate_request(ModelRequest(prompt="x"), on_chunk=seen.append)
    assert (result.status, result.text, seen) == ("ok", "real answer", ["real answer"])
    assert called == ["api.groq.com", "api.cerebras.ai"]
    failed = router.health.get("groq", router.providers["groq"].model)
    assert failed is not None and failed.last_error_code == "RATE_LIMITED" and failed.last_success_at is None


def test_the_router_never_appends_a_second_answer_to_text_already_sent(monkeypatch: pytest.MonkeyPatch) -> None:
    router, called = _router(monkeypatch, [_delta("Hello"), {"choices": [7]}])
    seen: list[str] = []
    result = router.generate_request(ModelRequest(prompt="x"), on_chunk=seen.append)
    assert (result.status, seen, called) == ("error", ["Hello"], ["api.groq.com"])
