"""PROVIDERS-FREE-TIER-001 — multi-key rotation and the NVIDIA / Cerebras free-tier slots.

Fake HTTP transport only: no network, no real keys, no paid calls.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml

from sai.models.providers.openai_compatible import OpenAICompatibleProvider
from sai.models.routing import ModelRouter
from sai.models.schema import ModelRequest
from sai.models.secrets import get_api_keys, redact

REPO_CONFIG = Path(__file__).resolve().parents[1] / "config" / "models.yaml"
OK = {"choices": [{"message": {"content": "hi"}, "finish_reason": "stop"}], "usage": {"total_tokens": 3}}
QUOTA = (429, {"error": {"code": "insufficient_quota", "message": "quota exceeded"}})
RATE = (429, {"error": {"code": "rate_limit_exceeded", "message": "rate limit"}})


class FakeHTTP:
    """Answers per key: `script[key]` is "ok", "timeout", "5xx" or a (status, body) pair."""

    def __init__(self, script: dict[str, Any]):
        self.script = script
        self.keys: list[str] = []

    def __call__(self, timeout: float = 0) -> "FakeHTTP":
        return self

    def __enter__(self) -> "FakeHTTP":
        return self

    def __exit__(self, *_a: Any) -> None:
        return None

    def post(self, url: str, headers: dict[str, str], json: dict[str, Any]) -> httpx.Response:
        key = headers["Authorization"].removeprefix("Bearer ")
        self.keys.append(key)
        what = self.script[key]
        req = httpx.Request("POST", url)
        if what == "ok":
            return httpx.Response(200, json=OK, request=req)
        if what == "timeout":
            raise httpx.ReadTimeout("timed out", request=req)
        if what == "5xx":
            return httpx.Response(503, json={"error": {"message": "overloaded"}}, request=req)
        status, body = what
        return httpx.Response(status, json=body, request=req)


def provider(*keys: str) -> OpenAICompatibleProvider:
    return OpenAICompatibleProvider(name="nvidia", base_url="https://fake.invalid/v1", model="m", api_keys=list(keys))


def test_key1_quota_exhausted_then_key2_answers_and_stays_first() -> None:
    p, http = provider("key-one-aaaa", "key-two-bbbb"), FakeHTTP({"key-one-aaaa": QUOTA, "key-two-bbbb": "ok"})
    res = p.generate("q", http_client_factory=http)
    assert res.status == "ok" and res.text == "hi"
    assert http.keys == ["key-one-aaaa", "key-two-bbbb"]
    assert res.metadata["key_rotations"] == 1
    assert "key-one-aaaa" not in str(res.metadata) and "key-two-bbbb" not in str(res.metadata)
    p.generate("q", http_client_factory=http)  # sticky: the key that answered goes first
    assert http.keys[-1] == "key-two-bbbb" and len(http.keys) == 3


def test_rate_limited_rotates_too() -> None:
    p, http = provider("k1-aaaaaaaa", "k2-bbbbbbbb"), FakeHTTP({"k1-aaaaaaaa": RATE, "k2-bbbbbbbb": "ok"})
    assert p.generate("q", http_client_factory=http).status == "ok"
    assert http.keys == ["k1-aaaaaaaa", "k2-bbbbbbbb"]


@pytest.mark.parametrize("failure, code", [("timeout", "TIMEOUT"), ("5xx", "PROVIDER_ERROR")])
def test_timeout_and_5xx_do_not_switch_key(failure: str, code: str) -> None:
    p, http = provider("k1-aaaaaaaa", "k2-bbbbbbbb"), FakeHTTP({"k1-aaaaaaaa": failure, "k2-bbbbbbbb": "ok"})
    res = p.generate("q", http_client_factory=http)
    assert (res.status, res.error_code) == ("error", code)
    assert http.keys == ["k1-aaaaaaaa"]  # may already have been served: never resent


def test_every_key_refused_returns_the_refusal_so_the_model_chain_moves_on() -> None:
    p, http = provider("k1-aaaaaaaa", "k2-bbbbbbbb"), FakeHTTP({"k1-aaaaaaaa": QUOTA, "k2-bbbbbbbb": QUOTA})
    res = p.generate("q", http_client_factory=http)
    assert res.error_code == "QUOTA_EXHAUSTED" and http.keys == ["k1-aaaaaaaa", "k2-bbbbbbbb"]


def test_keys_come_from_name_and_numbered_suffixes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NVIDIA_API_KEY", "nv-first-11111111")
    monkeypatch.setenv("NVIDIA_API_KEY_3", "nv-third-33333333")  # a gap at _2 is skipped
    monkeypatch.setenv("NVIDIA_API_KEY_4", "nv-first-11111111")  # a duplicate is dropped
    assert get_api_keys("NVIDIA_API_KEY") == ["nv-first-11111111", "nv-third-33333333"]
    assert "nv-third-33333333" not in redact("error with nv-third-33333333 inside")


def _router(monkeypatch: pytest.MonkeyPatch) -> ModelRouter:
    monkeypatch.setenv("NVIDIA_API_KEY", "nv-first-11111111")
    monkeypatch.setenv("NVIDIA_API_KEY_2", "nv-second-2222222")
    monkeypatch.setenv("CEREBRAS_API_KEY", "cb-first-11111111")
    r = ModelRouter(config=yaml.safe_load(REPO_CONFIG.read_text(encoding="utf-8")))
    for name in list(r.providers):
        if name not in ("nvidia", "cerebras", "local_openai_compatible", "mock"):
            del r.providers[name]  # only the slots under test; no paid provider is reachable
    for name in ("nvidia", "cerebras"):
        monkeypatch.setattr(r.providers[name], "available", lambda: True)
    monkeypatch.setattr(r.providers["local_openai_compatible"], "available", lambda: True)
    r._availability_cache.clear()  # probes cached at construction would hide the patch
    return r


def test_free_providers_are_library_routable_under_balanced(monkeypatch: pytest.MonkeyPatch) -> None:
    r = _router(monkeypatch)
    assert r.providers["nvidia"].key_count == 2
    names = r.eligible_providers(task_type="library")
    assert "cerebras" in names and "nvidia" in names  # an ADR-087 grant may name either


def test_free_providers_are_blocked_under_local_only(monkeypatch: pytest.MonkeyPatch) -> None:
    r = _router(monkeypatch)
    names = r.eligible_providers(task_type="library", privacy_requirement="local_only")
    assert "nvidia" not in names and "cerebras" not in names


def test_router_call_rotates_nvidia_key_inside_one_model(monkeypatch: pytest.MonkeyPatch) -> None:
    r = _router(monkeypatch)
    http = FakeHTTP({"nv-first-11111111": QUOTA, "nv-second-2222222": "ok"})
    monkeypatch.setattr(httpx, "Client", http)
    res = r.generate_request(ModelRequest(prompt="q"), task_type="library", provider="nvidia",
                             allow_fallback=False, only_providers=frozenset({"nvidia"}))
    assert (res.status, res.provider) == ("ok", "nvidia")
    assert http.keys == ["nv-first-11111111", "nv-second-2222222"]
    res = r.generate_request(ModelRequest(prompt="q"), task_type="library", provider="nvidia",
                             privacy_requirement="local_only", allow_fallback=False,
                             only_providers=frozenset({"nvidia"}))
    assert res.status == "error" and len(http.keys) == 2  # local_only never reaches NVIDIA


def test_empty_key_list_is_not_configured() -> None:
    # Regression: an empty list once fell back to the adapter's "ollama" default and probed the network.
    p = OpenAICompatibleProvider(name="kimi", base_url="https://fake.invalid/v1", model="m", api_keys=[])
    assert not p.configured() and not p.available() and p.key_count == 0
