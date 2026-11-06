"""#25 regression tests. Synthetic adapter recorders; no network or paid calls."""
from __future__ import annotations

import pytest

from sai.models.routing import ModelRouter
from sai.models.schema import ModelRequest, ModelResponse, ProviderErrorCode

PINNED = "openai"
NAMES = ("anthropic", PINNED, "kimi", "groq", "qwen", "local_openai_compatible", "mock")


class Adapter:
    def __init__(self, name, calls):
        self.name, self.calls, self.model = name, calls, f"{name}-first"
        self.ready, self.code, self.raises = True, None, False

    def available(self):
        return self.ready

    def generate_request(self, request, **kwargs):
        return self.generate(request.prompt, **kwargs)

    def generate(self, prompt, **kwargs):
        self.calls.append((self.name, kwargs.get("model", self.model)))
        if self.raises:
            raise RuntimeError("synthetic invocation failure")
        return ModelResponse(text="" if self.code else "synthetic answer", provider=self.name,
                             model=kwargs.get("model", self.model), mock=self.name == "mock",
                             status="error" if self.code else "ok", error=self.code, error_code=self.code)


def _router():
    cfg = {"providers": {name: {"enabled": False} for name in NAMES},
           "routing_rules": {"default": list(NAMES)},
           "privacy_preference": {"balanced": {"allow": list(NAMES)},
                                  "local_only": {"allow": ["local_openai_compatible", "mock"]}}}
    cfg["providers"][PINNED]["model_chain"] = {"GENERAL": [f"{PINNED}-first", "second"]}
    router = ModelRouter(config=cfg)
    called = []
    router.providers = {name: Adapter(name, called) for name in NAMES}
    return router, called


def _pinned(router, **kwargs):
    return router.generate_request(ModelRequest(prompt="x"), provider=PINNED, allow_fallback=False, **kwargs)


def _unavailable(response, called):
    assert response.status == "error" and response.error_code == "NOT_CONFIGURED"
    assert response.metadata["attempted_providers"] == []
    assert called == []


def test_unconfigured_pinned_provider_calls_no_other_provider(monkeypatch):
    from sai.models.providers import OpenAIProvider

    router, called = _router()
    provider = OpenAIProvider()
    assert not provider.configured()  # suite sandbox removed every credential
    monkeypatch.setattr(provider, "generate_request", router.providers[PINNED].generate_request)
    monkeypatch.setattr(provider, "generate", router.providers[PINNED].generate)
    router.providers[PINNED] = provider
    _unavailable(_pinned(router), called)


def test_disabled_pinned_provider_calls_no_other_provider():
    router, called = _router()
    router.settings.update(PINNED, enabled=False)
    _unavailable(_pinned(router), called)


@pytest.mark.parametrize("privacy", ["balanced", "local_only"])
def test_ineligible_pinned_provider_calls_no_other_provider(monkeypatch, privacy):
    router, called = _router()
    if privacy == "balanced":
        monkeypatch.setattr(router, "provider_eligible", lambda name, **kw: name != PINNED)
    _unavailable(_pinned(router, privacy_requirement=privacy), called)


def test_unavailable_pinned_provider_calls_no_other_provider():
    router, called = _router()
    router.providers[PINNED].ready = False
    _unavailable(_pinned(router), called)


@pytest.mark.parametrize("pin", [PINNED, "unknown", ""])
def test_missing_pinned_provider_never_substitutes_mock(pin):
    router, called = _router()
    del router.providers[PINNED]
    _unavailable(router.generate_request(ModelRequest(prompt="x"), provider=pin, allow_fallback=False), called)


@pytest.mark.parametrize("state", ["EXPIRED", "NEARLY_USED"])
def test_over_quota_pinned_provider_calls_no_other_provider(monkeypatch, state):
    """ADR-077: early quota switching needs fallback + 2 models. A pin tries one.

    An actual quota refusal is returned without another model or provider.
    """
    router, called = _router()
    monkeypatch.setattr(router, "quota_state", lambda *_: state)
    router.providers[PINNED].code = "QUOTA_EXHAUSTED"
    response = _pinned(router)
    assert response.status == "error" and response.error_code == "QUOTA_EXHAUSTED"
    assert called == [(PINNED, f"{PINNED}-first")]


def test_cooldown_pinned_provider_calls_no_other_provider():
    router, called = _router()
    router.health.record_failure(PINNED, f"{PINNED}-first", code="QUOTA_EXHAUSTED", message="synthetic")
    response = _pinned(router)
    assert response.status == "error" and response.error_code == "QUOTA_EXHAUSTED"
    assert response.metadata["attempts"][0]["outcome"] == "SKIPPED_COOLDOWN"
    assert called == []


@pytest.mark.parametrize("code", [e.value for e in ProviderErrorCode])
def test_provider_invocation_failure_never_escapes_pin(code):
    router, called = _router()
    router.providers[PINNED].code = code
    response = _pinned(router)
    assert response.status == "error" and response.error_code == code
    assert response.metadata["attempted_providers"] == [PINNED]
    assert called == [(PINNED, f"{PINNED}-first")]


def test_provider_exception_never_escapes_pin():
    router, called = _router()
    router.providers[PINNED].raises = True
    response = _pinned(router)
    assert response.status == "error" and response.error_code == "UNKNOWN"
    assert called == [(PINNED, f"{PINNED}-first")]


@pytest.mark.parametrize("skip", ["disabled", "unavailable", "failure"])
def test_explicit_fallback_still_calls_another_provider(skip):
    router, called = _router()
    router.settings.update_chain(order=[], fallback={"anthropic": True, "openai": True})  # 可以當備援 ticked for both
    if skip == "disabled":
        router.settings.update(PINNED, enabled=False)
    elif skip == "unavailable":
        router.providers[PINNED].ready = False
    else:
        router.providers[PINNED].code = "AUTH_FAILED"
    response = router.generate_request(ModelRequest(prompt="x"), provider=PINNED, allow_fallback=True)
    assert response.status == "ok" and response.provider == "anthropic"
    expected = [(PINNED, f"{PINNED}-first")] if skip == "failure" else []
    assert called == expected + [("anthropic", "anthropic-first")]


@pytest.mark.parametrize("fallback", [False, True])
def test_unpinned_normal_routing_still_skips_unavailable_providers(fallback):
    router, called = _router()
    router.providers["anthropic"].ready = False
    response = router.generate_request(ModelRequest(prompt="x"), allow_fallback=fallback)
    assert response.status == "ok" and response.provider == PINNED
    assert called == [(PINNED, f"{PINNED}-first")]


@pytest.mark.parametrize("fallback", [False, True])
@pytest.mark.parametrize("allowed", [frozenset(), frozenset({"mock"}), frozenset({PINNED})])
def test_only_providers_already_holds_for_every_skip(fallback, allowed):
    router, called = _router()
    router.settings.update(PINNED, enabled=False)
    response = router.generate_request(ModelRequest(prompt="x"), provider=PINNED,
                                       allow_fallback=fallback, only_providers=allowed)
    if fallback and "mock" in allowed:
        assert response.status == "ok" and called == [("mock", "mock-first")]
    else:
        _unavailable(response, called)


def test_only_providers_and_privacy_intersect_even_with_fallback():
    router, called = _router()
    response = router.generate_request(ModelRequest(prompt="x"), provider=PINNED,
                                       privacy_requirement="local_only", allow_fallback=True,
                                       only_providers=frozenset({PINNED}))
    _unavailable(response, called)


def test_pin_success_uses_one_model_and_generate_wrapper_preserves_pin():
    router, called = _router()
    response = _pinned(router)
    assert response.status == "ok" and called == [(PINNED, f"{PINNED}-first")]
    called.clear()
    router.settings.update(PINNED, enabled=False)
    _unavailable(router.generate("x", provider=PINNED, allow_fallback=False), called)


def test_librarian_returns_no_model_without_calling_another_provider():
    from sai.runtime.librarian import judge

    router, called = _router()
    router.settings.update(PINNED, enabled=False)
    response = judge(router, "question", "answer", [{"cite_id": "S1", "title": "synthetic"}],
                     provider=PINNED, allow_fallback=False)
    assert response["reason"] == "no_model" and response["ran"] is False
    assert called == []


@pytest.mark.parametrize("reason", ["disabled", "unavailable", "error", "exception"])
def test_core_explicit_pin_returns_error_without_another_adapter(reason):
    from sai.runtime.core import SaiCore
    from sai.runtime.schema import SaiRequest

    router, called = _router()
    if reason == "disabled":
        router.settings.update(PINNED, enabled=False)
    elif reason == "unavailable":
        router.providers[PINNED].ready = False
    elif reason == "error":
        router.providers[PINNED].code = "QUOTA_EXHAUSTED"
    else:
        router.providers[PINNED].raises = True
    core = SaiCore(router=router, prefer_mock=False, allow_fallback=False,
                   development_mode=True, growth_enabled=False)
    response = core.handle(SaiRequest(input="hello", metadata={"provider": PINNED}))
    assert response.status == "error" and not response.development_fallback
    assert called == ([(PINNED, f"{PINNED}-first")] if reason in {"error", "exception"} else [])


def test_core_implicit_mock_pin_does_not_retry_a_disabled_mock():
    from sai.runtime.core import SaiCore
    from sai.runtime.schema import SaiRequest

    router, called = _router()
    router.settings.update("mock", enabled=False)
    core = SaiCore(router=router, prefer_mock=True, allow_fallback=False,
                   development_mode=True, growth_enabled=False)
    assert core.handle(SaiRequest(input="hello")).status == "error"
    assert called == []


def test_core_unpinned_development_rescue_is_preserved():
    from sai.runtime.core import SaiCore
    from sai.runtime.schema import SaiRequest

    router, called = _router()
    router.providers["anthropic"].code = "NETWORK"
    core = SaiCore(router=router, prefer_mock=False, allow_fallback=False,
                   development_mode=True, growth_enabled=False)
    response = core.handle(SaiRequest(input="hello"))
    assert response.development_fallback and response.status == "degraded"
    assert called == [("anthropic", "anthropic-first"), ("mock", "mock-first")]


def test_core_explicit_fallback_is_preserved():
    from sai.runtime.core import SaiCore
    from sai.runtime.schema import SaiRequest

    router, called = _router()
    router.settings.update(PINNED, enabled=False)
    core = SaiCore(router=router, prefer_mock=False, allow_fallback=True,
                   development_mode=True, growth_enabled=False)
    response = core.handle(SaiRequest(input="hello", metadata={"provider": PINNED}))
    assert response.provider == "anthropic" and not response.development_fallback
    assert called == [("anthropic", "anthropic-first")]


def test_research_stage_returns_no_result_without_another_adapter():
    from sai.runtime.research import ResearchCoordinator, ResearchStore, new_run

    router, called = _router()
    router.settings.update(PINNED, enabled=False)
    run = new_run(workspace_id="workspace.local-default", thread_id=None, client_turn_id=None,
                  sai_run_id="synthetic", trigger_origin="explicit", ui_mode=False, request_text="hello")
    coordinator = ResearchCoordinator(ResearchStore(), run, router=router, provider_hint=PINNED,
                                      allow_fallback=False, emit=lambda *a, **kw: None)
    assert coordinator.call("plan", "system", "question", structured=True) is None
    assert called == []
