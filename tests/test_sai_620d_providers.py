"""Provider refusals: key rotation on a refused key, whole-word error rules, availability after a
key reload, late health marks from a replaced provider, the vision call log, and one model list
for choosing and walking a provider.

Synthetic providers and a fake HTTP transport: no network, no real keys.
"""

from __future__ import annotations

import threading
from typing import Any

import pytest

from sai.models import routing_select
from sai.models.errors import classify
from sai.models.provider_chain import answer_route
from sai.models.providers.openai_compatible import OpenAICompatibleProvider
from sai.models.routing import ModelRouter
from sai.models.schema import Capability, ImageInput, ModelRequest, ModelResponse
from sai.models.schema import ProviderErrorCode as E
from tests.test_providers_free_tier_001 import FakeHTTP

pytestmark = pytest.mark.quick

REVOKED = (401, {"error": {"code": "invalid_api_key", "message": "Incorrect API key provided"}})
UNPAID = (402, {"error": {"code": "billing_not_active", "message": "Your account is not active"}})


@pytest.mark.parametrize("refusal, code", [(REVOKED, "AUTH_FAILED"), (UNPAID, "BILLING_REQUIRED")])
def test_a_refused_first_key_moves_to_the_second_key(refusal: Any, code: str) -> None:
    p = OpenAICompatibleProvider(
        name="nvidia", base_url="https://fake.invalid/v1", model="m", api_keys=["k1-aaaaaaaa", "k2-bbbbbbbb"]
    )
    http = FakeHTTP({"k1-aaaaaaaa": refusal, "k2-bbbbbbbb": "ok"})
    res = p.generate("q", http_client_factory=http)
    assert res.status == "ok" and (res.metadata or {})["key_rotations"] == 1
    assert http.keys == ["k1-aaaaaaaa", "k2-bbbbbbbb"]
    p.generate("q", http_client_factory=http)
    assert http.keys[-1] == "k2-bbbbbbbb", "the key that answered is tried first next time"

    both = FakeHTTP({"k1-aaaaaaaa": refusal, "k2-bbbbbbbb": refusal})
    p._key_index = 0
    assert p.generate("q", http_client_factory=both).error_code == code
    assert both.keys == ["k1-aaaaaaaa", "k2-bbbbbbbb"]


REFUSAL_WORDINGS = [
    ("Credits exhausted", E.QUOTA_EXHAUSTED),
    ("Your credits are exhausted", E.QUOTA_EXHAUSTED),
    ("The free tier of the model has been exhausted. Please switch to a paid plan.", E.QUOTA_EXHAUSTED),
    ("free tier exhausted", E.QUOTA_EXHAUSTED),
    ("Resource exhausted", E.QUOTA_EXHAUSTED),
    ("Daily limit exhausted", E.QUOTA_EXHAUSTED),
    ("Token limit exhausted", E.QUOTA_EXHAUSTED),
    ("Your account has exhausted its monthly allowance", E.QUOTA_EXHAUSTED),
    ("QuotaExceeded", E.QUOTA_EXHAUSTED),
    ("quota exceeded", E.QUOTA_EXHAUSTED),
    ("The free quota has been exhausted.", E.QUOTA_EXHAUSTED),
    ("You exceeded your current quota, please check your plan", E.QUOTA_EXHAUSTED),
    ("insufficient balance", E.BILLING_REQUIRED),
    ("Insufficient credits", E.BILLING_REQUIRED),
    ("Account balance is insufficient", E.BILLING_REQUIRED),
    ("You have run out of credits", E.BILLING_REQUIRED),
    ("Your credit balance is too low", E.BILLING_REQUIRED),
    ("check your billing details", E.BILLING_REQUIRED),
]


@pytest.mark.parametrize("status", [0, 402, 500])
@pytest.mark.parametrize("message, code", REFUSAL_WORDINGS)
def test_quota_and_billing_wordings_hold_at_any_status(message: str, code: E, status: int) -> None:
    """Codex reports every message at status 0, and a 402 or 5xx body says what the status cannot."""
    assert classify(status, "", message) == code


@pytest.mark.parametrize("status", [0, 500])
@pytest.mark.parametrize(
    "message",
    [
        "context exhausted",
        "the retry budget was exhausted after 3 attempts",
        "retries exhausted",
        "could not generate limit report",
        "corporate limits apply to this workspace",
        "see the rebilling notes",
    ],
)
def test_other_uses_of_the_words_are_not_refusals(message: str, status: int) -> None:
    assert classify(status, "", message) == E.PROVIDER_ERROR


def test_a_bare_402_is_billing() -> None:
    assert classify(402, "", "") == E.BILLING_REQUIRED
    assert classify(402, "", "context exhausted") == E.BILLING_REQUIRED


@pytest.mark.parametrize(
    "message, code",
    [
        ("Rate limit reached for requests", E.RATE_LIMITED),
        ("You are being rate-limited", E.RATE_LIMITED),
        ("Too Many Requests", E.RATE_LIMITED),
        ("Incorrect API key provided", E.AUTH_FAILED),
    ],
)
def test_message_rules_match_whole_words(message: str, code: E) -> None:
    assert classify(500, "", message) == code


class Stub:
    supports_images = True

    def __init__(self, name: str, model: str = "m", *, up: bool = True, respond: Any = None) -> None:
        self.name, self.model, self.up, self.respond = name, model, up, respond
        self.probes = 0

    def enabled(self) -> bool:
        return True

    def configured(self) -> bool:
        return True

    def available(self) -> bool:
        self.probes += 1
        return self.up

    def generate_request(self, request: ModelRequest, model: str | None = None, **_kw: Any) -> ModelResponse:
        if self.respond is not None:
            return self.respond(model or self.model)
        return ModelResponse(text="ok", provider=self.name, model=model or self.model, usage={"total_tokens": 2})


def _refused(name: str, model: str) -> ModelResponse:
    return ModelResponse(
        text="",
        provider=name,
        model=model,
        status="error",
        error="Incorrect API key provided",
        error_code=E.AUTH_FAILED.value,
        metadata={"http_status": 401, "native_code": "invalid_api_key"},
    )


def _router(config: dict[str, Any] | None = None, **providers: Stub) -> ModelRouter:
    r = ModelRouter(config=config or {"providers": {}})
    r.providers = dict(providers)
    return r


def test_availability_is_probed_again_after_a_key_reload(monkeypatch: pytest.MonkeyPatch) -> None:
    old, new = Stub("nvidia", up=True), Stub("nvidia", up=False)
    r = _router(nvidia=old)
    # Every object reports one id: the new provider landed on the freed address of the old one.
    monkeypatch.setattr(routing_select, "id", lambda _o: 7, raising=False)
    monkeypatch.setattr("sai.models.routing.id", lambda _o: 7, raising=False)
    assert r.provider_available("nvidia") is True
    monkeypatch.setattr(r, "_build_providers", lambda: {"nvidia": new})
    r.reload_keys()
    assert r.cached_available("nvidia") is None, "the old provider's result answered for the new one"
    assert r.provider_available("nvidia") is False and new.probes >= 1


def test_apply_settings_waits_for_a_reload_in_progress() -> None:
    r = _router(nvidia=Stub("nvidia"))
    done = threading.Event()

    def apply() -> None:
        r.apply_settings()
        done.set()

    with r._reload_lock:
        t = threading.Thread(target=apply, daemon=True)
        t.start()
        assert not done.wait(0.3), "apply_settings ran while a reload held the lock"
    assert done.wait(5)


def test_a_late_refusal_on_the_old_key_does_not_refuse_the_new_key(monkeypatch: pytest.MonkeyPatch) -> None:
    new = Stub("nvidia")
    r = _router()

    def key_saved_during_the_call(model: str) -> ModelResponse:
        monkeypatch.setattr(r, "_build_providers", lambda: {"nvidia": new})
        r.reload_keys(forgive=["nvidia"])
        return _refused("nvidia", model)

    r.providers = {"nvidia": Stub("nvidia", respond=key_saved_during_the_call)}
    res = r.generate_request(ModelRequest(prompt="q"), provider="nvidia", allow_fallback=False)
    assert res.error_code == E.AUTH_FAILED.value
    assert r.route_refusal("nvidia", "m") is None
    assert r.health.key_mark("nvidia") is None

    # The same refusal from the provider in use is still recorded.
    new.respond = lambda model: _refused("nvidia", model)
    r.generate_request(ModelRequest(prompt="q"), provider="nvidia", allow_fallback=False)
    assert r.route_refusal("nvidia", "m") == E.AUTH_FAILED.value


def test_a_new_key_lifts_the_refusal_of_the_old_one(monkeypatch: pytest.MonkeyPatch) -> None:
    r = _router(nvidia=Stub("nvidia", respond=lambda model: _refused("nvidia", model)))
    r.generate_request(ModelRequest(prompt="q"), provider="nvidia", allow_fallback=False)
    assert r.route_refusal("nvidia", "m") == E.AUTH_FAILED.value
    monkeypatch.setattr(r, "_build_providers", lambda: {"nvidia": Stub("nvidia")})
    r.reload_keys(forgive=["nvidia"])
    assert r.route_refusal("nvidia", "m") is None


def test_a_vision_call_is_written_to_the_call_log() -> None:
    r = _router({"providers": {"vis": {"vision_models": ["see-1"]}}}, vis=Stub("vis", "see-1"))
    req = ModelRequest(prompt="what is this", images=[ImageInput(mime="image/png", data=b"\x89PNG")])
    assert r.generate_vision(req, provider="vis", model="see-1").status == "ok"
    r.providers["vis"].respond = lambda model: _refused("vis", model)
    r.generate_vision(req, provider="vis", model="see-1")
    rows = [(row["task_type"], row["provider"], row["model"], row["ok"], row["error_code"]) for row in r.calls.rows()]
    assert rows == [("vision", "vis", "see-1", True, None), ("vision", "vis", "see-1", False, "AUTH_FAILED")]

    r.generate_vision(req, provider="vis", model="text-only")
    assert len(r.calls.rows()) == 2, "a refused route made no call, so it logs none"


def test_the_provider_is_chosen_from_the_chain_the_call_walks() -> None:
    cfg = {
        "providers": {
            "qwen": {"model": "general-1", "model_chain": {"GENERAL": ["general-1"], "FAST": ["fast-1"]}},
            "groq": {"model": "groq-a", "model_chain": {"GENERAL": ["groq-a"]}},
        },
        "routing_rules": {"library": ["qwen", "groq"], "default": ["qwen", "groq"]},
        "privacy_preference": {"balanced": {"allow": ["qwen", "groq"]}},
    }
    r = _router(cfg, qwen=Stub("qwen", "general-1"), groq=Stub("groq", "groq-a"))
    r.settings.update_chain(order=["qwen", "groq"], fallback={})
    r.health.record_failure("qwen", "general-1", code=E.QUOTA_EXHAUSTED.value, message="free tier")

    fast = Capability.FAST.value
    assert r.model_chain("qwen", fast) == ["fast-1"]
    assert answer_route(r, task_type="essence", capability=fast) == ("qwen", "fast-1")
    assert answer_route(r, task_type="essence", capability=Capability.GENERAL.value) == ("groq", "groq-a")
