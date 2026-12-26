"""The Owner's provider order from Settings: order, fallback, persistence.
Fake providers only; nothing reaches a model."""
from __future__ import annotations

import json
from typing import Any

import pytest

from sai.models.provider_keys import control_view
from sai.models.provider_settings import CHAIN_VERSION, ProviderSettingsStore
from sai.models.routing import ModelRouter
from sai.models.schema import ModelRequest, ModelResponse

NAMES = ["anthropic", "openai", "qwen", "local_openai_compatible"]


class _Fake:
    def __init__(self, name: str, ok: bool = True) -> None:
        self.name, self.model, self.ok = name, f"{name}-m", ok
        self.calls = 0

    def available(self) -> bool:
        return True

    def configured(self) -> bool:
        return True

    def generate_request(self, request: ModelRequest, **_: Any) -> ModelResponse:
        self.calls += 1
        if self.ok:
            return ModelResponse(text="hi", provider=self.name, model=self.model, status="ok")
        return ModelResponse(text="", provider=self.name, model=self.model, status="error",
                             error="down", error_code="PROVIDER_ERROR")


class _Subscription(_Fake):
    def __init__(self, ok: bool, signed_in: bool) -> None:
        super().__init__(SUB, ok=ok)
        self.login_ok = signed_in

    def available(self) -> bool:
        return self.login_ok

    def configured(self) -> bool:
        return self.login_ok


def _router(store: ProviderSettingsStore | None = None, fail: tuple[str, ...] = ()) -> ModelRouter:
    r = ModelRouter(settings=store or ProviderSettingsStore())
    r.providers = {"mock": r.providers["mock"], **{n: _Fake(n, ok=n not in fail) for n in NAMES}}
    r.config = {
        **r.config,
        "privacy_preference": {"local_only": {"allow": ["local_openai_compatible"]},
                               "balanced": {"allow": NAMES + ["mock"]}},
    }
    r.health.record_success("local_openai_compatible", "seen", 1.0)
    return r


def chain(r: ModelRouter, privacy: str = "balanced") -> list[str]:
    return r._fallback_chain(provider=None, privacy_requirement=privacy)


def test_no_saved_order_keeps_the_built_in_order():
    assert chain(_router())[:3] == ["anthropic", "qwen", "local_openai_compatible"]


def test_saved_order_leads_the_chain_and_unnamed_keep_their_place():
    r = _router()
    r.settings.update_chain(order=["qwen", "openai"], fallback={})
    assert chain(r)[:4] == ["qwen", "openai", "anthropic", "local_openai_compatible"]


def test_answer_follows_saved_order():
    r = _router(fail=("qwen",))
    r.settings.update_chain(order=["qwen", "openai", "anthropic"], fallback={})
    out = r.generate_request(ModelRequest(prompt="x"))
    assert out.provider == "openai"
    assert r.providers["qwen"].calls >= 1 and r.providers["anthropic"].calls == 0


def test_provider_not_allowed_as_fallback_is_never_fallen_back_to():
    r = _router(fail=("qwen",))
    r.settings.update_chain(order=["qwen", "openai", "anthropic"], fallback={"openai": False})
    assert "openai" not in chain(r)
    assert r.generate_request(ModelRequest(prompt="x")).provider == "anthropic"
    assert r.providers["openai"].calls == 0


def test_provider_not_allowed_as_fallback_still_answers_when_it_leads():
    r = _router()
    r.settings.update_chain(order=["openai", "qwen"], fallback={"openai": False})
    assert r.generate_request(ModelRequest(prompt="x")).provider == "openai"


def test_lead_is_the_first_provider_switched_on():
    r = _router()
    r.settings.update("anthropic", enabled=False)
    r.settings.update_chain(order=["anthropic", "openai", "qwen"], fallback={"openai": False})
    assert chain(r)[:2] == ["anthropic", "openai"]


def test_local_only_ignores_the_order():
    r = _router()
    r.settings.update_chain(order=["anthropic", "openai", "qwen", "local_openai_compatible"],
                            fallback={"local_openai_compatible": False})
    assert chain(r, "local_only") == ["local_openai_compatible"]


def test_order_persists_with_a_version(tmp_path):
    path = tmp_path / "providers.json"
    ProviderSettingsStore(path).update_chain(order=["qwen"], fallback={"qwen": False})
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw["chain"] == {"version": CHAIN_VERSION, "order": ["qwen"], "fallback": {"qwen": False}}
    assert ProviderSettingsStore(path).get_chain() == {"order": ["qwen"], "fallback": {"qwen": False}}


def test_todays_file_without_chain_still_loads(tmp_path):
    path = tmp_path / "providers.json"
    path.write_text(json.dumps({"workspace_id": "local", "providers": {"qwen": {"enabled": True}}}),
                    encoding="utf-8")
    store = ProviderSettingsStore(path)
    assert store.get_chain() == {"order": [], "fallback": {}}
    assert store.get("qwen") == {"enabled": True}


@pytest.mark.parametrize("order,fallback", [
    ("qwen", {}), (["qwen", "qwen"], {}), (["Qwen!"], {}), (["qwen"], {"qwen": "no"}),
])
def test_bad_input_is_refused(order, fallback):
    with pytest.raises(ValueError):
        ProviderSettingsStore().update_chain(order=order, fallback=fallback)


def test_settings_view_follows_order_and_shows_billing():
    r = ModelRouter()
    names = [c["id"] for c in control_view(r)["providers"]]
    r.settings.update_chain(order=list(reversed(names)), fallback={names[0]: False})
    view = control_view(r)
    assert [c["id"] for c in view["providers"]] == list(reversed(names))
    assert view["fallback_order"] == list(reversed(names))
    by_id = {c["id"]: c for c in view["providers"]}
    assert by_id[names[0]]["fallback"] is False
    assert {c["billing"] for c in view["providers"]} <= {"subscription", "free", "paid", "local"}
    if "local_openai_compatible" in by_id:
        assert by_id["local_openai_compatible"]["billing"] == "local"
    if "anthropic" in by_id:
        assert by_id["anthropic"]["billing"] == "paid"


def test_nothing_saved_pay_per_use_is_not_a_fallback():
    r = _router(fail=("anthropic",))
    assert chain(r)[:3] == ["anthropic", "qwen", "local_openai_compatible"]
    assert r.generate_request(ModelRequest(prompt="x")).provider == "qwen"
    assert r.providers["openai"].calls == 0


def test_nothing_saved_pay_per_use_still_answers_when_it_leads():
    r = _router()
    assert r.generate_request(ModelRequest(prompt="x")).provider == "anthropic"


def test_nothing_saved_free_quota_subscription_and_local_stay_fallbacks():
    r = _router()
    r.providers["codex_subscription"] = _Fake("codex_subscription")
    for name in ("qwen", "local_openai_compatible", "codex_subscription"):
        assert r.fallback_allowed(name) is True
    for name in ("anthropic", "openai"):
        assert r.fallback_allowed(name) is False


def test_lead_needs_a_credential_so_one_pay_per_use_key_still_answers():
    r = _router()
    r.providers["anthropic"].configured = lambda: False
    r.providers["anthropic"].available = lambda: False
    assert r.generate_request(ModelRequest(prompt="x")).provider == "openai"
    assert r.predicted_answer_route()["provider"] == "openai"
    assert r.active_answer_route()["provider"] == "openai"


def test_saved_chain_keeps_a_pay_per_use_provider_as_fallback(tmp_path):
    path = tmp_path / "providers.json"
    ProviderSettingsStore(path).update_chain(order=["qwen", "openai", "anthropic"], fallback={"openai": True})
    before = path.read_bytes()
    r = _router(ProviderSettingsStore(path), fail=("qwen",))
    assert r.fallback_allowed("openai") is True
    assert r.generate_request(ModelRequest(prompt="x")).provider == "openai"
    assert path.read_bytes() == before


def test_saved_chain_without_a_switch_for_a_provider_is_unchanged():
    """A chain saved before this default: a provider it has no switch for stays a fallback."""
    r = _router(fail=("qwen",))
    r.settings.update_chain(order=["qwen"], fallback={})
    assert r.generate_request(ModelRequest(prompt="x")).provider == "anthropic"


def test_explicit_mock_still_answers_with_nothing_saved():
    r = _router()
    assert r.generate_request(ModelRequest(prompt="x"), provider="mock").provider == "mock"


def test_settings_view_shows_pay_per_use_off_before_anything_is_saved():
    cards = control_view(ModelRouter())["providers"]
    assert any(c["billing"] == "paid" for c in cards)
    for c in cards:
        assert c["fallback"] is (c["billing"] != "paid"), c["id"]


def test_a_named_pay_per_use_provider_is_still_eligible():
    """Library consent and the report's model pick ask who could serve, not who is a fallback."""
    r = _router()
    assert r.eligible_providers()[:4] == NAMES
    r.settings.update_chain(order=NAMES, fallback={"openai": False})
    assert "openai" in r.eligible_providers()


def test_settings_next_route_follows_the_fallback_rule(monkeypatch):
    r = ModelRouter()
    for name in ("anthropic", "openai"):
        monkeypatch.setattr(r.providers[name], "configured", lambda: True, raising=False)
    r.health.record_failure("anthropic", r.providers["anthropic"].model, code="BILLING_REQUIRED",
                            native_code=None, message="no credit", latency_ms=1, retry_after_s=None)
    nxt = control_view(r)["next_route"]
    assert nxt is None or nxt["provider"] != "openai"
    r.settings.update_chain(order=[], fallback={"openai": True})
    assert control_view(r)["next_route"]["provider"] == "openai"


SUB = "codex_subscription"


def _with_subscription(store: ProviderSettingsStore | None = None, signed_in: bool = True,
                       fail: tuple[str, ...] = ()) -> ModelRouter:
    r = _router(store, fail=fail)
    r.providers[SUB] = _Subscription(ok=SUB not in fail, signed_in=signed_in)
    for level in r.config["privacy_preference"].values():
        if "anthropic" in level["allow"]:
            level["allow"] = [*level["allow"], SUB]
    return r


def test_subscription_on_follows_a_saved_order_that_lists_it_third():
    r = _with_subscription()
    for name in ("groq", "nvidia"):
        r.providers[name] = _Fake(name)
    r.config["privacy_preference"]["balanced"]["allow"] += ["groq", "nvidia"]
    r.settings.update_chain(order=["groq", "nvidia", SUB], fallback={})
    assert chain(r)[:3] == ["groq", "nvidia", SUB]
    assert r.predicted_answer_route()["provider"] == "groq"
    assert r.generate_request(ModelRequest(prompt="x")).provider == "groq"
    assert r.providers[SUB].calls == 0


def test_a_saved_order_that_does_not_name_the_subscription_keeps_it_first():
    """Orders saved while it was pinned left it out; Settings showed it first, so it stays there."""
    r = _with_subscription()
    r.settings.update_chain(order=["qwen", "openai", "anthropic"], fallback={})
    assert chain(r)[:4] == [SUB, "qwen", "openai", "anthropic"]
    assert r.generate_request(ModelRequest(prompt="x")).provider == SUB


def test_subscription_on_leads_and_the_rest_keep_the_built_in_order_with_nothing_saved():
    """Nothing saved: the pay-per-use providers are not fallbacks, so they are not behind it."""
    assert chain(_with_subscription())[:3] == [SUB, "qwen", "local_openai_compatible"]


def test_subscription_off_leaves_the_saved_order_unchanged():
    r = _with_subscription()
    r.settings.update(SUB, enabled=False)
    r.settings.update_chain(order=["qwen", SUB, "openai", "anthropic"], fallback={})
    assert chain(r)[:3] == ["qwen", "openai", "anthropic"]
    assert r.generate_request(ModelRequest(prompt="x")).provider == "qwen"
    assert r.providers[SUB].calls == 0


def test_subscription_is_not_used_for_local_only():
    r = _with_subscription()
    r.settings.update_chain(order=["qwen", SUB], fallback={})
    assert chain(r, "local_only") == ["local_openai_compatible"]
    out = r.generate_request(ModelRequest(prompt="x"), privacy_requirement="local_only")
    assert out.provider == "local_openai_compatible" and r.providers[SUB].calls == 0


def test_subscription_signed_out_lets_the_next_provider_with_a_credential_lead():
    """On but signed out: it cannot answer, so it does not hold the lead. OpenAI
    is not a fallback here, so it answers only because it leads."""
    r = _with_subscription(signed_in=False)
    r.providers["qwen"].configured = lambda: False
    r.providers["qwen"].available = lambda: False
    r.settings.update_chain(order=["qwen", "openai", "anthropic"], fallback={"openai": False})
    assert chain(r)[:3] == [SUB, "qwen", "openai"]
    assert r.generate_request(ModelRequest(prompt="x")).provider == "openai"
    assert r.providers[SUB].calls == 0


def test_subscription_limit_does_not_fall_back_to_a_provider_that_is_not_a_fallback():
    r = _with_subscription(fail=(SUB,))
    r.settings.update_chain(order=["openai", "qwen"], fallback={"openai": False})
    assert "openai" not in chain(r)
    assert r.generate_request(ModelRequest(prompt="x")).provider == "qwen"
    assert r.providers["openai"].calls == 0


def test_saved_file_with_the_subscription_lower_loads_and_is_not_rewritten(tmp_path):
    path = tmp_path / "providers.json"
    path.write_text(
        json.dumps(
            {
                "workspace_id": "local",
                "providers": {SUB: {"enabled": True}},
                "chain": {"version": 1, "order": ["qwen", "anthropic", SUB, "openai"], "fallback": {"openai": True}},
            }
        ),
        encoding="utf-8",
    )
    before = path.read_bytes()
    r = _with_subscription(ProviderSettingsStore(path))
    assert chain(r)[:4] == ["qwen", "anthropic", SUB, "openai"]
    assert r.generate_request(ModelRequest(prompt="x")).provider == "qwen"
    assert path.read_bytes() == before


def test_saved_file_from_before_without_the_subscription_keeps_it_first_and_is_not_rewritten(tmp_path):
    path = tmp_path / "providers.json"
    path.write_text(
        json.dumps(
            {
                "workspace_id": "local",
                "providers": {SUB: {"enabled": True}},
                "chain": {"version": 1, "order": ["qwen", "anthropic", "openai"], "fallback": {"openai": True}},
            }
        ),
        encoding="utf-8",
    )
    before = path.read_bytes()
    r = _with_subscription(ProviderSettingsStore(path))
    assert [c["id"] for c in control_view(r)["providers"]][:4] == [SUB, "qwen", "anthropic", "openai"]
    assert chain(r)[:4] == [SUB, "qwen", "anthropic", "openai"]
    assert r.generate_request(ModelRequest(prompt="x")).provider == SUB
    assert path.read_bytes() == before


def test_settings_view_lists_the_subscription_where_the_saved_order_puts_it():
    r = ModelRouter()
    r.providers[SUB] = _Fake(SUB)
    names = [c["id"] for c in control_view(r)["providers"]]
    saved = [n for n in names if n != SUB] + [SUB]
    r.settings.update_chain(order=saved, fallback={})
    for enabled in (False, True):
        r.settings.update(SUB, enabled=enabled)
        view = control_view(r)
        assert [c["id"] for c in view["providers"]] == saved == view["fallback_order"]
        assert not any("pinned_first" in c for c in view["providers"])
