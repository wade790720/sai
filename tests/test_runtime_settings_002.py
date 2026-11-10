"""RUNTIME-SETTINGS-002 — Provider Control Center & Router Health.

No network, no paid calls: every provider talks to an httpx.MockTransport.
The mandatory regression is the real case from 2026-09-18 — one DashScope key,
`qwen-plus` answering 403 AllocationQuota.FreeTierOnly, `qwen-plus-latest`
answering 200.
"""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Optional

import httpx
import pytest

from sai.models.errors import classify
from sai.models.provider_keys import control_view
from sai.models.provider_settings import ProviderSettingsStore
from sai.models.providers import AnthropicProvider, OpenAICompatibleProvider, OpenAIProvider
from sai.models.route_health import RouteHealth
from sai.models.routing import ModelRouter
from sai.models.schema import ProviderErrorCode as E
from sai.models.secrets import load_dotenv_once
from sai.models.usage import UsageLedger, normalize_usage

QWEN_KEY = "sk-ws-TESTKEY-never-print-this-0123456789"
ANT_KEY = "sk-ant-test-aaaaaaaaaaaaaaaa"
OAI_KEY = "sk-test-bbbbbbbbbbbbbbbbbbbb"

FREE_TIER_ONLY = {
    "error": {
        "message": "The free quota has been exhausted. To continue accessing the model on a "
        "paid basis, please complete your payment information.",
        "type": "AllocationQuota.FreeTierOnly",
        "code": "AllocationQuota.FreeTierOnly",
    }
}


def _chat_ok(model: str) -> dict[str, Any]:
    return {
        "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 9, "completion_tokens": 4, "total_tokens": 13},
        "model": model,
    }


class Qwen:
    """DashScope as observed: per-model allocation behind one key."""

    def __init__(self, exhausted: tuple[str, ...] = ("qwen-plus",)) -> None:
        self.exhausted = exhausted
        self.calls: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.method == "GET":  # availability probe
            return httpx.Response(200, json={"data": []})
        model = json.loads(request.content)["model"]
        self.calls.append(model)
        if model in self.exhausted:
            return httpx.Response(403, json=FREE_TIER_ONLY)
        return httpx.Response(200, json=_chat_ok(model))


def _counting(handler: Callable[[httpx.Request], httpx.Response]):
    calls: list[int] = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return handler(request)

    return wrapped, calls


def anthropic_no_credit(_: httpx.Request) -> httpx.Response:
    return httpx.Response(
        400,
        json={
            "type": "error",
            "error": {
                "type": "invalid_request_error",
                "message": "Your credit balance is too low to access the Anthropic API.",
            },
        },
    )


def openai_no_quota(_: httpx.Request) -> httpx.Response:
    return httpx.Response(
        429,
        json={
            "error": {
                "message": "You have no credits remaining.",
                "type": "insufficient_quota",
                "code": "insufficient_quota",
            }
        },
    )


def _router(
    monkeypatch: pytest.MonkeyPatch,
    *,
    anthropic: Optional[Callable] = None,
    openai: Optional[Callable] = None,
    qwen: Optional[Qwen] = None,
    qwen_model: str = "qwen-plus",
    settings: Optional[ProviderSettingsStore] = None,
    usage: Optional[UsageLedger] = None,
    clock: Optional[Callable[[], float]] = None,
    env: Optional[dict[str, str]] = None,
) -> ModelRouter:
    load_dotenv_once()  # before clearing, so a later first-load cannot re-add them
    for var in ("QWEN_MODEL", "ANTHROPIC_MODEL", "OPENAI_MODEL", "KIMI_MODEL", "SAI_LOCAL_MODEL"):
        monkeypatch.delenv(var, raising=False)
    for var, value in (env or {}).items():
        monkeypatch.setenv(var, value)

    real_client = httpx.Client
    qwen_transport = httpx.MockTransport(qwen or Qwen())

    def client(*args: Any, transport: Any = None, **kwargs: Any) -> httpx.Client:
        return real_client(*args, transport=transport or qwen_transport, **kwargs)

    # Only the OpenAI-compatible adapter builds a bare client; the others pass
    # their own MockTransport, which this leaves alone.
    monkeypatch.setattr(httpx, "Client", client)

    router = ModelRouter(
        config={
            "providers": {
                "mock": {"enabled": True},
                "anthropic": {"enabled": True, "model": "claude-sonnet-5"},
                "openai": {"enabled": True, "model": "gpt-5.6-terra"},
                "kimi": {"enabled": True, "type": "openai_compatible", "api_key_env": "NOPE_KEY"},
                "qwen": {
                    "enabled": True,
                    "type": "openai_compatible",
                    "model": qwen_model,
                    "api_key_env": "NOPE_KEY",
                    "known_models": ["qwen-plus-latest", "qwen-plus"],
                },
                "local_openai_compatible": {"enabled": True, "model": "qwen2.5:7b"},
                "hermes": {"enabled": False},
            },
            "routing_rules": {"default": ["anthropic", "openai", "kimi", "qwen", "mock"]},
        },
        settings=settings,
        usage=usage,
        health=RouteHealth(clock) if clock else None,
    )
    router.providers["anthropic"] = AnthropicProvider(
        api_key=ANT_KEY if anthropic else "",
        transport=httpx.MockTransport(anthropic) if anthropic else None,
    )
    router.providers["openai"] = OpenAIProvider(
        api_key=OAI_KEY if openai else "",
        transport=httpx.MockTransport(openai) if openai else None,
    )
    router.providers["kimi"] = OpenAICompatibleProvider(
        name="kimi", base_url="https://kimi.invalid/v1", model="kimi-k3", api_key=""
    )
    router.providers["qwen"] = OpenAICompatibleProvider(
        name="qwen",
        base_url="https://dashscope-intl.invalid/compatible-mode/v1",
        model=qwen_model,
        api_key=QWEN_KEY,
    )
    # Local model off the chain: its probe is a real port.
    router.providers["local_openai_compatible"] = OpenAICompatibleProvider(
        name="local_openai_compatible", base_url="http://127.0.0.1:9/v1", model="qwen2.5:7b"
    )
    router.settings.update("local_openai_compatible", enabled=False)
    router.apply_settings()
    router.health.record_success("local_openai_compatible", "seen", 1.0)  # a local model that has answered before
    return router


# ---------------------------------------------------------------- ROUTER


def test_free_tier_only_is_quota_not_auth(monkeypatch):
    """The real bug: 403 + AllocationQuota.FreeTierOnly used to be AUTH_FAILED."""
    router = _router(monkeypatch)
    result = router.providers["qwen"].generate("hi")
    assert result.error_code == E.QUOTA_EXHAUSTED.value
    assert result.error_code != E.AUTH_FAILED.value
    assert result.metadata["http_status"] == 403
    assert result.metadata["native_code"] == "AllocationQuota.FreeTierOnly"
    assert "free quota has been exhausted" in result.error


@pytest.mark.parametrize(
    "status, body, expected",
    [
        (401, {"error": {"message": "Incorrect API key provided", "code": "invalid_api_key"}}, E.AUTH_FAILED),
        (401, {"code": "InvalidApiKey", "message": "Invalid API-key provided."}, E.AUTH_FAILED),
        (403, {"error": {"type": "permission_error", "message": "not allowed"}}, E.AUTH_FAILED),
        (429, {"error": {"type": "rate_limit_error", "message": "slow down"}}, E.RATE_LIMITED),
        (429, {"error": {"code": "insufficient_quota", "message": "no credits"}}, E.QUOTA_EXHAUSTED),
        (400, {"error": {"type": "invalid_request_error", "message": "Your credit balance is too low"}}, E.BILLING_REQUIRED),
        (404, {"error": {"type": "not_found_error", "message": "model: nope"}}, E.INVALID_MODEL),
        (400, {"error": {"message": "Unsupported parameter: 'temperature'"}}, E.INVALID_REQUEST),
        (529, {"error": {"type": "overloaded_error", "message": "Overloaded"}}, E.PROVIDER_ERROR),
    ],
)
def test_classification_reads_native_code_before_status(status, body, expected):
    from sai.models.errors import http_error_response

    r = httpx.Response(status, json=body)
    assert http_error_response(r, provider="p", model="m", latency_ms=1).error_code == expected.value


def test_classify_billing_vs_quota_wording():
    assert classify(400, "", "Your credit balance is too low") == E.BILLING_REQUIRED
    assert classify(403, "AllocationQuota.FreeTierOnly", "complete your payment information") == E.QUOTA_EXHAUSTED


def test_retry_after_sets_rate_limit_cooldown(monkeypatch):
    now = [1000.0]

    def limited(_: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"retry-after": "7"}, json={"error": {"type": "rate_limit_error"}})

    router = _router(monkeypatch, anthropic=limited, clock=lambda: now[0])
    router.generate("hi")
    state = router.health.get("anthropic", "claude-sonnet-5")
    assert state.last_error_code == E.RATE_LIMITED.value
    assert state.cooldown_until == pytest.approx(1007.0)


def test_attempt_chain_names_every_hop_and_the_real_root_cause(monkeypatch):
    router = _router(monkeypatch, anthropic=anthropic_no_credit, openai=openai_no_quota,
                     qwen_model="qwen-plus-latest")
    router.settings.update_chain(order=[], fallback={"anthropic": True, "openai": True})  # 可以當備援 ticked for both
    result = router.generate("hi")
    assert result.status == "ok" and result.provider == "qwen"
    meta = result.metadata
    hops = [(a["provider"], a["outcome"], a.get("error_code")) for a in meta["attempts"]]
    assert hops[:4] == [
        ("anthropic", "FAILED", E.BILLING_REQUIRED.value),
        ("openai", "FAILED", E.QUOTA_EXHAUSTED.value),
        ("kimi", "SKIPPED_UNAVAILABLE", E.NOT_CONFIGURED.value),
        ("qwen", "SUCCESS", None),
    ]
    assert meta["failed_provider"] == "anthropic"
    assert meta["failure_code"] == E.BILLING_REQUIRED.value
    assert meta["attempts"][3]["model"] == "qwen-plus-latest"


def test_total_failure_does_not_blame_kimi(monkeypatch):
    router = _router(monkeypatch, anthropic=anthropic_no_credit, openai=openai_no_quota)
    router.providers.pop("mock")
    result = router.generate("hi")
    assert result.status == "error"
    assert result.metadata["failed_provider"] == "anthropic"
    assert result.metadata["failure_code"] == E.BILLING_REQUIRED.value
    outcomes = {a["provider"]: a for a in result.metadata["attempts"]}
    assert outcomes["qwen"]["error_code"] == E.QUOTA_EXHAUSTED.value
    assert outcomes["qwen"]["native_code"] == "AllocationQuota.FreeTierOnly"


def test_cooldown_skips_the_network_call(monkeypatch):
    ant, ant_calls = _counting(anthropic_no_credit)
    oai, oai_calls = _counting(openai_no_quota)
    router = _router(monkeypatch, anthropic=ant, openai=oai, qwen_model="qwen-plus-latest")
    router.settings.update_chain(order=[], fallback={"anthropic": True, "openai": True})  # 可以當備援 ticked for both
    router.generate("one")
    second = router.generate("two")
    assert len(ant_calls) == 1 and len(oai_calls) == 1  # not paid again
    assert second.provider == "qwen"
    skipped = [a for a in second.metadata["attempts"] if a["outcome"] == "SKIPPED_COOLDOWN"]
    assert {a["provider"] for a in skipped} == {"anthropic", "openai"}
    assert skipped[0]["cooldown_until"]
    # Skipped is not failed: attempted_providers lists network calls only.
    assert "anthropic" not in second.metadata["attempted_providers"]


def test_cooldown_is_bounded(monkeypatch):
    now = [0.0]
    ant, ant_calls = _counting(anthropic_no_credit)
    router = _router(monkeypatch, anthropic=ant, qwen_model="qwen-plus-latest", clock=lambda: now[0])
    router.generate("one")
    now[0] += 31 * 60  # past the billing cooldown
    router.generate("two")
    assert len(ant_calls) == 2


def test_model_level_cooldown_does_not_disable_the_provider(monkeypatch):
    """Mandatory regression: qwen-plus exhausted, qwen-plus-latest healthy."""
    qwen = Qwen()
    router = _router(monkeypatch, qwen=qwen, qwen_model="qwen-plus")
    first = router.generate("hi")
    # MODEL-CHAIN-002: exhausted real routes return an error, not a silent mock.
    assert first.status == "error" and first.mock is False
    assert first.provider == "qwen" and first.error_code == "QUOTA_EXHAUSTED"
    assert router.health.get("qwen", "qwen-plus").health(router.health._clock()) == "BLOCKED"

    router.settings.update("qwen", model="qwen-plus-latest")
    router.apply_settings()
    second = router.generate("hi")
    assert second.provider == "qwen" and second.model == "qwen-plus-latest"
    assert qwen.calls == ["qwen-plus", "qwen-plus-latest"]

    view = control_view(router)
    card = next(c for c in view["providers"] if c["id"] == "qwen")
    assert card["health"] == "AVAILABLE"
    blocked = card["other_routes"][0]
    assert (blocked["model"], blocked["health"]) == ("qwen-plus", "BLOCKED")
    assert blocked["last_error_category"] == "QUOTA_EXHAUSTED"
    assert blocked["last_provider_error_code"] == "AllocationQuota.FreeTierOnly"


def test_check_route_is_a_manual_recheck(monkeypatch):
    qwen = Qwen()
    router = _router(monkeypatch, qwen=qwen)
    router.generate("hi")
    assert router.health.cooling("qwen", "qwen-plus")
    qwen.exhausted = ()  # allocation topped up
    check = router.check_route("qwen")
    assert check["ok"] and check["model"] == "qwen-plus"
    assert router.health.cooling("qwen", "qwen-plus") is None


def test_check_route_reports_raw_native_error(monkeypatch):
    router = _router(monkeypatch)
    check = router.check_route("qwen", "qwen-plus")
    assert not check["ok"]
    assert check["error_code"] == E.QUOTA_EXHAUSTED.value
    assert check["native_code"] == "AllocationQuota.FreeTierOnly"
    assert check["http_status"] == 403


class QwenNoSystem(Qwen):
    """DashScope's qwen-mt-* as observed: any system message is a 400."""

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and any(
            m.get("role") == "system" for m in json.loads(request.content).get("messages", [])
        ):
            return httpx.Response(
                400,
                json={"error": {"code": "invalid_parameter_error", "type": "invalid_request_error",
                                "message": "<400> InternalError.Algo.InvalidParameter: Role must be in [user, assistant]"}},
            )
        return super().__call__(request)


def test_check_route_fails_a_model_that_rejects_system(monkeypatch):
    router = _router(monkeypatch, qwen=QwenNoSystem(exhausted=()), qwen_model="qwen-mt-flash")
    check = router.check_route("qwen", "qwen-mt-flash")
    assert check["ok"] is False
    assert check["error_code"] == E.INVALID_REQUEST.value
    assert "Role must be in [user, assistant]" in check["message"]


def test_check_reason_buckets():
    from sai.models.route_health import check_reason

    assert check_reason(E.RATE_LIMITED.value) == "rate_limit"
    assert check_reason(E.QUOTA_EXHAUSTED.value) == "quota"
    assert check_reason(E.BILLING_REQUIRED.value) == "quota"
    assert check_reason(E.AUTH_FAILED.value) == "auth"
    assert check_reason(E.TIMEOUT.value) == "provider_error"
    assert check_reason(E.NETWORK.value) == "provider_error"
    assert check_reason(E.UNKNOWN.value) == "provider_error"
    assert check_reason(E.INVALID_MODEL.value) == "provider_error"
    assert check_reason(E.PROVIDER_ERROR.value) == "provider_error"
    assert check_reason(E.NOT_CONFIGURED.value) is None
    assert check_reason(None) is None


def test_check_route_reports_expiry_reason_and_tokens(monkeypatch):
    qwen = Qwen()
    router = _router(monkeypatch, qwen=qwen)
    failed = router.check_route("qwen", "qwen-plus")
    assert failed["reason"] == "quota"
    assert failed["usage"] is None
    until = datetime.fromisoformat(failed["cooldown_until"])
    assert until > datetime.now(timezone.utc)

    qwen.exhausted = ()
    ok = router.check_route("qwen", "qwen-plus")
    assert ok["ok"] is True
    assert ok["reason"] is None
    assert ok["cooldown_until"] is None
    assert ok["usage"] == {"input_tokens": 9, "output_tokens": 4, "total_tokens": 13}
    assert router.health.cooling("qwen", "qwen-plus") is None


def test_settings_change_clears_cooldown(monkeypatch):
    ant, ant_calls = _counting(anthropic_no_credit)
    router = _router(monkeypatch, anthropic=ant, qwen_model="qwen-plus-latest")
    router.generate("one")
    assert router.health.cooling("anthropic", "claude-sonnet-5")
    router.health.clear("anthropic")
    router.generate("two")
    assert len(ant_calls) == 2


def test_disabled_route_is_skipped_and_not_blamed(monkeypatch):
    ant, ant_calls = _counting(anthropic_no_credit)
    router = _router(monkeypatch, anthropic=ant, qwen_model="qwen-plus-latest")
    router.settings.update("anthropic", enabled=False)
    result = router.generate("hi")
    assert ant_calls == []
    assert result.provider == "qwen"
    assert "anthropic" not in result.metadata["attempted_providers"]
    assert result.metadata.get("failed_provider") != "anthropic"
    # Pinned to the disabled provider explicitly: skipped, never called.
    pinned = router.generate("hi", provider="anthropic")
    assert pinned.metadata["attempts"][0]["outcome"] == "SKIPPED_DISABLED"
    assert ant_calls == []


# -------------------------------------------------------------- SETTINGS


def test_model_persists_and_reloads(monkeypatch, tmp_path: Path):
    path = tmp_path / "providers.json"
    _router(monkeypatch, settings=ProviderSettingsStore(path)).settings.update(
        "qwen", model="qwen-plus-latest"
    )
    reloaded = _router(monkeypatch, settings=ProviderSettingsStore(path))
    assert reloaded.providers["qwen"].model == "qwen-plus-latest"
    assert reloaded.model_source("qwen") == "settings"


def test_settings_file_holds_no_secret(monkeypatch, tmp_path: Path):
    path = tmp_path / "providers.json"
    router = _router(monkeypatch, settings=ProviderSettingsStore(path))
    router.settings.update("qwen", model="qwen-plus-latest", enabled=True)
    router.apply_settings()
    text = path.read_text(encoding="utf-8")
    assert QWEN_KEY not in text and "key" not in text.lower()
    # and a model change never touched the credential
    assert router.providers["qwen"].api_key == QWEN_KEY


def test_precedence_settings_over_environment_is_shown(monkeypatch):
    router = _router(monkeypatch, env={"QWEN_MODEL": "qwen-plus-latest"})
    assert router.providers["qwen"].model == "qwen-plus-latest"
    assert router.model_source("qwen") == "environment"

    router.settings.update("qwen", model="qwen-plus-2025-12-01")
    router.apply_settings()
    card = next(c for c in control_view(router)["providers"] if c["id"] == "qwen")
    assert card["model"] == "qwen-plus-2025-12-01"
    assert card["model_source"] == "settings"
    assert card["env_overridden"] is True
    assert card["env_model"] == "qwen-plus-latest"


def test_invalid_model_id_rejected():
    store = ProviderSettingsStore()
    with pytest.raises(ValueError):
        store.update("qwen", model="qwen plus; rm -rf /")


def test_local_and_cloud_qwen_are_distinct(monkeypatch):
    view = control_view(_router(monkeypatch))
    cards = {c["id"]: c for c in view["providers"]}
    assert cards["local_openai_compatible"]["kind"] == "local"
    assert cards["local_openai_compatible"]["model"] == "qwen2.5:7b"
    assert cards["qwen"]["kind"] == "cloud"
    assert cards["qwen"]["credential"]["env"] == "DASHSCOPE_API_KEY"
    assert cards["local_openai_compatible"]["credential"] is None


def test_control_view_never_carries_a_key(monkeypatch):
    router = _router(monkeypatch, anthropic=anthropic_no_credit, openai=openai_no_quota)
    router.generate("hi")
    blob = json.dumps(control_view(router))
    for key in (QWEN_KEY, ANT_KEY, OAI_KEY):
        assert key not in blob


# ----------------------------------------------------------------- USAGE


def test_observed_usage_recorded_per_route(monkeypatch, tmp_path: Path):
    ledger_path = tmp_path / "observed.jsonl"
    router = _router(monkeypatch, qwen_model="qwen-plus-latest", usage=UsageLedger(ledger_path))
    router.generate("hi")
    router.generate("again")
    [row] = UsageLedger(ledger_path).summary()  # survives reload
    assert (row["provider"], row["model"], row["requests"]) == ("qwen", "qwen-plus-latest", 2)
    assert (row["input_tokens"], row["output_tokens"]) == (18, 8)
    assert QWEN_KEY not in ledger_path.read_text(encoding="utf-8")


def test_mock_answers_are_not_counted_as_usage(monkeypatch):
    router = _router(monkeypatch)  # qwen-plus exhausted → mock answers
    router.generate("hi")
    assert router.usage.summary() == []


@pytest.mark.parametrize(
    "usage, expected",
    [
        ({"input_tokens": 5, "output_tokens": 2, "input_tokens_details": {"cached_tokens": 3}}, (5, 2, 3)),
        ({"input_tokens": 5, "output_tokens": 2, "cache_read_input_tokens": 4}, (5, 2, 4)),
        ({"prompt_tokens": 9, "completion_tokens": 4, "prompt_tokens_details": {"cached_tokens": 1}}, (9, 4, 1)),
        (None, (0, 0, 0)),
    ],
)
def test_usage_shapes_normalize(usage, expected):
    assert normalize_usage(usage) == expected


def test_no_provider_reported_quota_is_invented(monkeypatch):
    router = _router(monkeypatch, qwen_model="qwen-plus-latest")
    router.generate("hi")
    for card in control_view(router)["providers"]:
        assert card["usage_provider_reported"] is None
        assert card["usage_capability"]


def test_openai_and_anthropic_usage_need_admin_keys(monkeypatch):
    cards = {c["id"]: c for c in control_view(_router(monkeypatch))["providers"]}
    assert "admin" in cards["openai"]["usage_capability"].lower()
    assert "admin" in cards["anthropic"]["usage_capability"].lower()


# ------------------------------------------------------------------ CORE


def test_run_metadata_keeps_the_attempt_chain(monkeypatch):
    from sai.runtime.core import SaiCore
    from sai.runtime.schema import SaiRequest

    router = _router(monkeypatch, anthropic=anthropic_no_credit, openai=openai_no_quota)
    router.settings.update_chain(order=[], fallback={"anthropic": True, "openai": True})  # 可以當備援 ticked for both
    core = SaiCore(router=router, prefer_mock=False, development_mode=True, growth_enabled=False)
    resp = core.handle(SaiRequest(input="hi"))
    meta = resp.run.metadata
    assert meta["failed_provider"] == "anthropic"
    assert meta["failure_code"] == E.BILLING_REQUIRED.value
    providers = [a["provider"] for a in meta["attempts"]]
    assert providers[:4] == ["anthropic", "openai", "kimi", "qwen"]


def test_active_is_the_last_route_that_answered(monkeypatch):
    router = _router(monkeypatch, anthropic=anthropic_no_credit, qwen_model="qwen-plus-latest")
    assert control_view(router)["active"] is None
    router.generate("hi")
    view = control_view(router)
    assert (view["active"]["provider"], view["active"]["model"]) == ("qwen", "qwen-plus-latest")
    assert view["next_route"]["provider"] == "qwen"  # anthropic is cooling down
    assert view["unavailable_routes"] == 1


# ---------------------------------------------------------------- SERVER


def _post(url: str, body: dict, origin: Optional[str] = "http://localhost:5173") -> tuple[int, dict]:
    headers = {"Content-Type": "application/json"}
    if origin:
        headers["Origin"] = origin
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"{}")


def test_http_apply_model_switches_without_restart(monkeypatch):
    from sai.runtime import server as server_module
    from sai.runtime.core import SaiCore

    router = _router(monkeypatch)
    core = SaiCore(router=router, prefer_mock=False, development_mode=True, growth_enabled=False)
    monkeypatch.setattr(server_module, "_CORE", core)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server_module.SaiRuntimeHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        status, body = _post(f"{base}/v1/providers/qwen/settings", {"model": "qwen-plus"})
        assert status == 200
        assert body["check"]["error_code"] == E.QUOTA_EXHAUSTED.value
        assert body["check"]["native_code"] == "AllocationQuota.FreeTierOnly"

        status, body = _post(f"{base}/v1/providers/qwen/settings", {"model": "qwen-plus-latest"})
        assert status == 200 and body["check"]["ok"] is True
        card = next(c for c in body["providers"] if c["id"] == "qwen")
        assert (card["model"], card["model_source"], card["health"]) == (
            "qwen-plus-latest", "settings", "AVAILABLE",
        )
        # switching away does not un-block the exhausted route
        [old] = card["other_routes"]
        assert (old["model"], old["health"]) == ("qwen-plus", "BLOCKED")
        assert QWEN_KEY not in json.dumps(body)

        # the same live core now answers on the new model
        assert core.router.generate("hi").model == "qwen-plus-latest"

        # a foreign page cannot switch models
        status, _ = _post(
            f"{base}/v1/providers/qwen/settings", {"model": "qwen-plus"}, origin="https://evil.example"
        )
        assert status == 403
        assert core.router.providers["qwen"].model == "qwen-plus-latest"

        status, _ = _post(f"{base}/v1/providers/mock/settings", {"enabled": False})
        assert status == 404
    finally:
        httpd.shutdown()


def test_http_check_includes_expiry_and_reason(monkeypatch):
    from sai.runtime import server as server_module
    from sai.runtime.core import SaiCore

    router = _router(monkeypatch)
    core = SaiCore(router=router, prefer_mock=False, development_mode=True, growth_enabled=False)
    monkeypatch.setattr(server_module, "_CORE", core)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server_module.SaiRuntimeHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        status, body = _post(f"{base}/v1/providers/qwen/check", {"model": "qwen-plus"})
        assert status == 200
        check = body["check"]
        assert check["reason"] == "quota"
        assert check["error_code"] == E.QUOTA_EXHAUSTED.value
        until = datetime.fromisoformat(check["cooldown_until"])
        assert until > datetime.now(timezone.utc)
    finally:
        httpd.shutdown()
