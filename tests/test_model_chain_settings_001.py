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


def _router(store: ProviderSettingsStore | None = None, fail: tuple[str, ...] = ()) -> ModelRouter:
    r = ModelRouter(settings=store or ProviderSettingsStore())
    r.providers = {"mock": r.providers["mock"], **{n: _Fake(n, ok=n not in fail) for n in NAMES}}
    r.config = {
        **r.config,
        "routing_rules": {"default": NAMES + ["mock"]},
        "privacy_preference": {"local_only": {"allow": ["local_openai_compatible"]},
                               "balanced": {"allow": NAMES + ["mock"]}},
    }
    return r


def chain(r: ModelRouter, privacy: str = "balanced") -> list[str]:
    return r._fallback_chain(provider=None, task_type="default", capability=None,
                             latency_requirement="medium", privacy_requirement=privacy, complexity="low")


def test_no_saved_order_keeps_todays_chain():
    assert chain(_router())[:4] == NAMES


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
