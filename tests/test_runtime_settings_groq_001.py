"""RUNTIME-SETTINGS-GROQ-001 — the "Llama 4" slot is the Groq provider, and
the model picker lists what a provider serves now, not a stale config list."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from sai.models import model_catalog
from sai.models.model_catalog import ModelCatalog, fetch_models
from sai.models.provider_settings import ProviderSettingsStore
from tests.test_provider_keys import isolated_env  # noqa: F401 — fixture

GROQ_LIVE = ["allam-2-7b", "canopylabs/orpheus-v1-english", "meta-llama/llama-prompt-guard-2-22m",
             "openai/gpt-oss-120b", "openai/gpt-oss-20b", "openai/gpt-oss-safeguard-20b",
             "qwen/qwen3.8-27b", "whisper-large-v3"]


def groq(model: str = "openai/gpt-oss-120b", key: str = "gsk_test"):
    return SimpleNamespace(name="groq", base_url="https://api.groq.com/openai/v1", api_key=key, model=model)


def fake_get(status: int = 200, ids=GROQ_LIVE, calls: list | None = None):
    def get(url, headers=None, timeout=None, params=None):
        if calls is not None:
            calls.append((url, headers))
        return httpx.Response(status, json={"data": [{"id": i} for i in ids]},
                              request=httpx.Request("GET", url))
    return get


def test_live_list_keeps_chat_models_only(monkeypatch) -> None:
    calls: list = []
    monkeypatch.setattr(model_catalog.httpx, "get", fake_get(calls=calls))
    assert fetch_models(groq()) == ["allam-2-7b", "openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3.8-27b"]
    url, headers = calls[0]
    assert url == "https://api.groq.com/openai/v1/models" and headers["Authorization"] == "Bearer gsk_test"


def test_retired_model_is_flagged_and_list_is_cached(monkeypatch) -> None:
    calls: list = []
    monkeypatch.setattr(model_catalog.httpx, "get", fake_get(calls=calls))
    cat = ModelCatalog()
    view = cat.view("groq", groq("meta-llama/llama-4-scout-17b-16e-instruct"), ["x"])
    assert view["source"] == "live" and view["current_listed"] is False
    cat.view("groq", groq(), ["x"])
    assert len(calls) == 1  # cached
    cat.view("groq", groq(), ["x"], refresh=True)
    assert len(calls) == 2


@pytest.mark.parametrize("status,code", [(401, "AUTH_FAILED"), (503, "HTTP_503")])
def test_failure_falls_back_to_config_and_says_so(monkeypatch, status, code) -> None:
    monkeypatch.setattr(model_catalog.httpx, "get", fake_get(status=status))
    view = ModelCatalog().view("groq", groq(), ["openai/gpt-oss-120b"])
    assert view == {"provider": "groq", "models": ["openai/gpt-oss-120b"], "source": "config",
                    "current_model": "openai/gpt-oss-120b", "current_listed": None, "error": code}
    assert ModelCatalog().view("groq", groq(key=""), ["a"])["error"] == "NOT_CONFIGURED"


def test_router_has_groq_not_llama4(isolated_env, monkeypatch) -> None:  # noqa: F811
    from sai.models.secrets import upsert_env_local
    from sai.models.routing import ModelRouter

    upsert_env_local("GROQ_API_KEY", "gsk_router_test_zzzz")
    router = ModelRouter()
    assert "llama4" not in router.providers
    assert router.providers["groq"].model == "openai/gpt-oss-120b"
    assert router.providers["groq"].base_url == "https://api.groq.com/openai/v1"


def test_old_llama4_settings_carry_only_the_switch(tmp_path: Path) -> None:
    path = tmp_path / "providers.json"
    path.write_text(json.dumps({"providers": {"llama4": {
        "model": "meta-llama/llama-4-scout-17b-16e-instruct", "enabled": False}}}), encoding="utf-8")
    store = ProviderSettingsStore(path)
    assert store.get("groq") == {"enabled": False} and store.get("llama4") == {}


def test_http_models_endpoint(tmp_path: Path, monkeypatch) -> None:
    import urllib.error
    import urllib.request

    from tests.test_audit_corr_001 import _serve

    monkeypatch.setattr(model_catalog.httpx, "get", fake_get())
    httpd, core, base = _serve(tmp_path)
    try:
        core.router.providers["groq"] = groq()

        def get(path):
            req = urllib.request.Request(base + path, headers={"Origin": "http://localhost:5173"})
            try:
                with urllib.request.urlopen(req, timeout=10) as r:
                    return r.status, json.loads(r.read())
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read())

        status, body = get("/v1/providers/groq/models")
        assert status == 200 and body["source"] == "live" and "openai/gpt-oss-120b" in body["models"]
        assert "gsk_test" not in json.dumps(body)
        assert get("/v1/providers/nope/models")[0] == 404
    finally:
        httpd.shutdown()


# -- RUNTIME-SETTINGS-MODELS-002: what each model last did survives a restart -----------


def test_route_health_persists_across_restart(tmp_path: Path) -> None:
    from sai.models.route_health import RouteHealth

    path = tmp_path / "route_health.json"
    clock = [1000.0]
    h = RouteHealth(clock=lambda: clock[0], path=path)
    h.record_success("qwen", "qwen-plus", 800.0)
    h.record_failure("qwen", "qwen-plus-latest", code="QUOTA_EXHAUSTED", native_code="AllocationQuota.FreeTierOnly",
                     message="free tier exhausted")
    again = RouteHealth(clock=lambda: clock[0], path=path)
    state = {r["model"]: (r["health"], r["last_error_code"]) for r in again.snapshot()}
    assert state == {"qwen-plus": ("AVAILABLE", None), "qwen-plus-latest": ("BLOCKED", "QUOTA_EXHAUSTED")}
    clock[0] += 3 * 3600  # cooldown over: no longer blocked, but still known to have failed
    assert {r["model"]: r["health"] for r in RouteHealth(clock=lambda: clock[0], path=path).snapshot()} == {
        "qwen-plus": "AVAILABLE", "qwen-plus-latest": "DEGRADED"}
    path.write_text("{not json", encoding="utf-8")
    assert RouteHealth(path=path).snapshot() == []  # corrupt file = nothing observed yet
