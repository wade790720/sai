"""MODEL-CHAIN-001 — a capability-ordered model chain inside one provider.

Synthetic providers only: no network, no keys, no paid calls. Numbers in the
test names are the spec's §8 tests.
"""

from __future__ import annotations

from typing import Any, Optional

from sai.models.provider_settings import ProviderSettingsStore
from sai.models.route_health import RouteHealth
from sai.models.routing import ModelRouter
from sai.models.schema import ModelRequest, ModelResponse

CHAIN = {"GENERAL": ["qwen-a", "qwen-b", "qwen-c"], "CODING": ["qwen-code", "qwen-a"]}


class Fake:
    """One provider; `script` maps a model id to the error code it answers with."""

    def __init__(self, name: str, model: str, script: Optional[dict[str, str]] = None, available: bool = True):
        self.name, self.model, self.script, self._available = name, model, dict(script or {}), available
        self.calls: list[str] = []

    def available(self) -> bool:
        return self._available

    def configured(self) -> bool:
        return self._available

    def generate_request(self, req: ModelRequest, model: Optional[str] = None) -> ModelResponse:
        m = model or self.model
        self.calls.append(m)
        code = self.script.get(m)
        if code is None:
            return ModelResponse(text=f"answer from {m}", provider=self.name, model=m, status="ok", latency_ms=1.0,
                                 usage={"total_tokens": 10})
        return ModelResponse(text="", provider=self.name, model=m, status="error", error=f"{code} from {m}",
                             error_code=code, latency_ms=1.0, metadata={"native_code": code.lower(), "http_status": 403})


def router(
    scripts: Optional[dict[str, dict[str, str]]] = None,
    *,
    chain: Optional[dict[str, list[str]]] = None,
    settings: Optional[ProviderSettingsStore] = None,
    clock: Any = None,
) -> ModelRouter:
    scripts = scripts or {}
    cfg = {
        "providers": {"mock": {"enabled": True}, "qwen": {"model": "qwen-a", "model_chain": CHAIN if chain is None else chain}},
        "routing_rules": {"default": ["qwen", "local_openai_compatible", "mock"]},
        "privacy_preference": {
            "local_only": {"allow": ["local_openai_compatible"]},
            "balanced": {"allow": ["mock", "qwen", "local_openai_compatible"]},
        },
    }
    r = ModelRouter(config=cfg, settings=settings, health=RouteHealth(clock) if clock else None)
    r.providers = {"mock": r.providers["mock"]}
    r.providers["qwen"] = Fake("qwen", "qwen-a", scripts.get("qwen"))
    r.providers["local_openai_compatible"] = Fake("local_openai_compatible", "l1", scripts.get("local_openai_compatible"))
    r.model_sources = {"qwen": {"env_var": "QWEN_MODEL", "env_model": None, "config_model": "qwen-a"}}
    r.apply_settings()
    return r


def ask(r: ModelRouter, capability: str = "GENERAL", **kw: Any) -> ModelResponse:
    return r.generate_request(ModelRequest(prompt="hi", capability=capability), **kw)


# ---------------------------------------------------------------- 8: no chain, no change


def test_8_provider_without_chain_is_its_model_for_every_capability():
    r = router(chain={})
    for cap in ("GENERAL", "REASONING", "CODING", "KNOWLEDGE_EXTRACTION", "VISUAL_DESIGN", "FAST", None):
        assert r.model_chain("qwen", cap) == ["qwen-a"]
        assert r.model_chain("local_openai_compatible", cap) == ["l1"]
    assert r.model_chain("mock") == [getattr(r.providers["mock"], "model", "mock")]


def test_8_chain_is_read_per_capability_and_model_leads_general():
    r = router()
    assert r.model_chain("qwen", "GENERAL") == ["qwen-a", "qwen-b", "qwen-c"]
    assert r.model_chain("qwen", "CODING") == ["qwen-code", "qwen-a"]  # config order: the config model does not jump ahead
    # MODEL-CHAIN-002: a capability with no chain of its own uses GENERAL (primary first).
    assert r.model_chain("qwen", "FAST") == ["qwen-a", "qwen-b", "qwen-c"]
    assert r.model_chain("qwen", "VISUAL_DESIGN") == ["qwen-a", "qwen-b", "qwen-c"]


def test_8_chain_entries_are_cleaned():
    r = router(chain={"GENERAL": ["qwen-b", "", "qwen-b", 7, " qwen-c "], "CODING": "not-a-list"})
    assert r.model_chain("qwen", "GENERAL") == ["qwen-a", "qwen-b", "qwen-c"]
    # Malformed CODING is not an own chain → GENERAL (MODEL-CHAIN-002).
    assert r.model_chain("qwen", "CODING") == ["qwen-a", "qwen-b", "qwen-c"]


def test_002_own_one_model_chain_is_not_overridden_by_general():
    """GRANT-CHAIN N3 / MODEL-CHAIN-002: a capability that HAS a chain keeps it."""
    r = router(chain={"GENERAL": ["qwen-a", "qwen-b", "qwen-c"], "VISUAL_DESIGN": ["only-visual"]})
    assert r.model_chain("qwen", "VISUAL_DESIGN") == ["only-visual"]
    assert r.model_chain("qwen", "GENERAL") == ["qwen-a", "qwen-b", "qwen-c"]


def test_002_visual_design_without_own_chain_walks_general_then_errors_not_mock():
    """Acceptance: VISUAL_DESIGN uses GENERAL; full-chain QUOTA is an error, not mock."""
    r = router(
        {"qwen": {"qwen-a": "QUOTA_EXHAUSTED", "qwen-b": "QUOTA_EXHAUSTED", "qwen-c": "QUOTA_EXHAUSTED"}},
        chain={"GENERAL": ["qwen-a", "qwen-b", "qwen-c"]},
    )
    r.providers.pop("mock")
    r.providers["local_openai_compatible"]._available = False
    res = ask(r, capability="VISUAL_DESIGN")
    assert r.providers["qwen"].calls == ["qwen-a", "qwen-b", "qwen-c"]
    assert [s["to"] for s in res.metadata["model_switches"]] == ["qwen-b", "qwen-c"]
    assert res.status == "error" and res.error_code == "QUOTA_EXHAUSTED"
    assert res.mock is False

    r2 = router({"qwen": {"qwen-a": "QUOTA_EXHAUSTED"}}, chain={"GENERAL": ["qwen-a", "qwen-b", "qwen-c"]})
    r2.providers.pop("mock")
    r2.providers["local_openai_compatible"]._available = False
    ok = ask(r2, capability="VISUAL_DESIGN")
    assert r2.providers["qwen"].calls == ["qwen-a", "qwen-b"] and ok.model == "qwen-b"
    assert ok.status == "ok" and ok.mock is False


# ---------------------------------------------------------------- 1-5, 10: routing


def test_1_allocation_quota_moves_to_the_next_model_of_the_same_provider():
    r = router({"qwen": {"qwen-a": "QUOTA_EXHAUSTED"}})
    res = ask(r)
    assert (res.status, res.provider, res.model) == ("ok", "qwen", "qwen-b")
    assert r.providers["qwen"].calls == ["qwen-a", "qwen-b"]
    assert r.providers["local_openai_compatible"].calls == []
    meta = res.metadata
    assert meta["model_switches"] == [{"provider": "qwen", "from": "qwen-a", "to": "qwen-b", "reason": "QUOTA_EXHAUSTED"}]
    assert [(a["model"], a["outcome"]) for a in meta["attempts"]] == [("qwen-a", "FAILED"), ("qwen-b", "SUCCESS")]
    assert meta["attempted_providers"] == ["qwen"] and meta["degraded"] is False


def test_1_the_switch_is_in_the_run_summary_and_on_the_message():
    from sai.runtime.core import SaiCore
    from sai.runtime.schema import SaiRequest

    r = router({"qwen": {"qwen-a": "QUOTA_EXHAUSTED"}})
    core = SaiCore(router=r, prefer_mock=False, development_mode=True, growth_enabled=False)
    response, thread = core.chat(SaiRequest(input="hello"))
    switch = {"provider": "qwen", "from": "qwen-a", "to": "qwen-b", "reason": "QUOTA_EXHAUSTED"}
    assert response.model == "qwen-b" and response.metadata["model_switches"] == [switch]
    summary = core.run_summary(response.run_id)
    assert summary["final_model"] == "qwen-b"
    assert summary["model_switches"] == [switch]
    detail = core.open_thread(thread["id"])
    assistant = [m for m in detail["messages"] if m["role"] == "ASSISTANT"][-1]
    assert assistant["metadata"]["model_switches"] == [switch]


def test_1_each_reason_that_belongs_to_the_model_moves_inside_the_provider():
    for code in ("QUOTA_EXHAUSTED", "BILLING_REQUIRED", "INVALID_MODEL", "RATE_LIMITED", "TIMEOUT", "NETWORK",
                 "PROVIDER_ERROR", "UNKNOWN"):
        r = router({"qwen": {"qwen-a": code}})
        res = ask(r)
        assert (res.provider, res.model) == ("qwen", "qwen-b"), code
        assert res.metadata["model_switches"][0]["reason"] == code


def test_1_a_cooling_model_is_skipped_without_a_call_and_the_switch_is_recorded():
    r = router({"qwen": {"qwen-a": "QUOTA_EXHAUSTED"}})
    ask(r)
    r.providers["qwen"].calls.clear()
    res = ask(r)
    assert r.providers["qwen"].calls == ["qwen-b"]
    assert res.metadata["attempts"][0]["outcome"] == "SKIPPED_COOLDOWN"
    assert res.metadata["model_switches"][0]["reason"] == "QUOTA_EXHAUSTED"


def test_1_the_capability_picks_the_chain():
    r = router({"qwen": {"qwen-code": "QUOTA_EXHAUSTED"}})
    res = ask(r, capability="CODING")
    assert r.providers["qwen"].calls == ["qwen-code", "qwen-a"] and res.model == "qwen-a"


def test_2_a_spent_chain_moves_to_the_next_provider_then_fails_as_before():
    every = {"qwen-a": "QUOTA_EXHAUSTED", "qwen-b": "QUOTA_EXHAUSTED", "qwen-c": "QUOTA_EXHAUSTED"}
    r = router({"qwen": every})
    res = ask(r)
    assert (res.provider, res.model) == ("local_openai_compatible", "l1")
    assert r.providers["qwen"].calls == ["qwen-a", "qwen-b", "qwen-c"]
    assert [s["to"] for s in res.metadata["model_switches"]] == ["qwen-b", "qwen-c"]  # never past the chain

    r = router({"qwen": every, "local_openai_compatible": {"l1": "QUOTA_EXHAUSTED"}})
    r.providers.pop("mock")
    res = ask(r)
    assert res.status == "error" and res.error_code == "QUOTA_EXHAUSTED"
    assert res.metadata["degraded"] is True and res.metadata["failed_provider"] == "qwen"
    assert len(res.metadata["attempts"]) == 4

    r = router()
    r.providers["local_openai_compatible"]._available = False
    res = ask(r, privacy_requirement="local_only")
    assert res.status == "error" and res.error_code == "NOT_CONFIGURED"  # the existing "nothing may serve this"
    assert r.providers["qwen"].calls == []


def test_3_auth_failure_skips_the_rest_of_the_chain():
    r = router({"qwen": {"qwen-a": "AUTH_FAILED"}})
    res = ask(r)
    assert r.providers["qwen"].calls == ["qwen-a"]
    assert (res.provider, res.model) == ("local_openai_compatible", "l1")
    assert "model_switches" not in res.metadata


def test_4_invalid_request_does_not_switch_and_returns_the_error():
    r = router({"qwen": {"qwen-a": "INVALID_REQUEST"}})
    res = ask(r)
    assert r.providers["qwen"].calls == ["qwen-a"] and r.providers["local_openai_compatible"].calls == []
    assert (res.status, res.error_code, res.model) == ("error", "INVALID_REQUEST", "qwen-a")
    assert res.error == "INVALID_REQUEST from qwen-a"


def test_5_local_only_never_calls_a_cloud_provider_or_its_chain():
    r = router({"qwen": {"qwen-a": "QUOTA_EXHAUSTED"}})
    res = ask(r, privacy_requirement="local_only")
    assert res.provider == "local_openai_compatible"
    assert r.providers["qwen"].calls == []
    assert all(a["provider"] != "qwen" for a in res.metadata["attempts"])
    ask(r, privacy_requirement="local_only", provider="qwen")  # not even by name
    assert r.providers["qwen"].calls == []


def test_10_no_fallback_does_not_switch_models():
    r = router({"qwen": {"qwen-a": "QUOTA_EXHAUSTED"}})
    res = ask(r, allow_fallback=False)
    assert r.providers["qwen"].calls == ["qwen-a"]
    assert (res.status, res.error_code) == ("error", "QUOTA_EXHAUSTED")
    assert "model_switches" not in res.metadata
    res = ask(r, allow_fallback=False)  # qwen-a now cools down: still no switch
    assert r.providers["qwen"].calls == ["qwen-a"] and res.metadata["attempts"][0]["outcome"] == "SKIPPED_COOLDOWN"


def test_10_no_fallback_calls_the_first_model_even_near_its_baseline():
    r = router()
    r.settings.update_quota("qwen", "qwen-a", total=1000, baseline_used=990)
    res = ask(r, allow_fallback=False)
    assert r.providers["qwen"].calls == ["qwen-a"] and res.status == "ok"


# ---------------------------------------------------------------- 6-7: SAI_TRACKED baseline


def _card(r: ModelRouter) -> dict[str, Any]:
    from sai.models.provider_keys import control_view

    return next(c for c in control_view(r)["providers"] if c["id"] == "qwen")


def test_6_a_model_at_95_percent_of_its_baseline_is_skipped_before_a_call():
    r = router()
    r.settings.update_quota("qwen", "qwen-a", total=1000, baseline_used=940)
    assert r.quota_state("qwen", "qwen-a") is None
    ask(r)  # qwen-a answers: 10 more tokens, 950 of 1000
    assert r.quota_state("qwen", "qwen-a") == "NEARLY_USED"
    r.providers["qwen"].calls.clear()
    res = ask(r)
    assert r.providers["qwen"].calls == ["qwen-b"] and res.model == "qwen-b"
    assert res.metadata["attempts"][0] == {"provider": "qwen", "model": "qwen-a", "outcome": "SKIPPED_QUOTA",
                                           "error_code": "QUOTA_EXHAUSTED", "quota_state": "NEARLY_USED"}
    assert res.metadata["model_switches"][0]["reason"] == "QUOTA_NEARLY_USED"
    assert _card(r)["usage_tracked_models"]["qwen-a"]["quota_state"] == "NEARLY_USED"


def test_6_an_expired_baseline_is_skipped_too():
    from datetime import date, timedelta

    r = router()
    r.settings.update_quota("qwen", "qwen-a", total=1000, baseline_used=0, expiration=date.today().isoformat())
    r.settings.update_quota("qwen", "qwen-b", total=1000, baseline_used=0,
                            expiration=(date.today() + timedelta(days=1)).isoformat())
    assert (r.quota_state("qwen", "qwen-a"), r.quota_state("qwen", "qwen-b")) == ("EXPIRED", None)
    res = ask(r)
    assert r.providers["qwen"].calls == ["qwen-b"]
    assert res.metadata["model_switches"][0]["reason"] == "QUOTA_EXPIRED"
    assert _card(r)["usage_tracked_models"]["qwen-a"]["quota_state"] == "EXPIRED"


def test_6_a_provider_without_a_chain_still_calls_its_only_model():
    r = router(chain={})
    r.settings.update_quota("qwen", "qwen-a", total=1000, baseline_used=1000)
    res = ask(r)
    assert r.providers["qwen"].calls == ["qwen-a"] and res.model == "qwen-a"


def test_7_allocation_quota_cools_down_until_its_end_date():
    from datetime import datetime

    now = [1_000_000.0]
    r = router({"qwen": {"qwen-a": "QUOTA_EXHAUSTED", "qwen-b": "QUOTA_EXHAUSTED"}}, clock=lambda: now[0])
    r.settings.update_quota("qwen", "qwen-a", total=1_000_000, baseline_used=0, expiration="2099-12-14",
                            window="allocation")
    assert r.settings.get_quota("qwen", "qwen-a")["window"] == "allocation"
    ask(r)
    assert r.health.get("qwen", "qwen-a").cooldown_until == datetime(2099, 12, 14).timestamp()
    assert r.health.get("qwen", "qwen-b").cooldown_until == now[0] + 30 * 60  # no baseline: the old 30 minutes
    r.health.clear("qwen", "qwen-a")  # Recheck / a settings change still lifts it
    assert r.health.cooling("qwen", "qwen-a") is None


def test_7_window_accepts_only_allocation():
    import pytest

    with pytest.raises(ValueError):
        ProviderSettingsStore().update_quota("qwen", "qwen-a", total=1, baseline_used=0, window="monthly")


# ---------------------------------------------------------------- 9: Settings


def test_9_a_model_chosen_in_settings_leads_the_chain_after_a_restart(tmp_path):
    path = tmp_path / "providers.json"
    r = router(settings=ProviderSettingsStore(path))
    r.settings.update("qwen", model="qwen-c")  # what POST /v1/providers/qwen/settings stores
    r.apply_settings()
    assert r.model_chain("qwen", "GENERAL") == ["qwen-c", "qwen-a", "qwen-b"]

    again = router(settings=ProviderSettingsStore(path))  # a new process reads the same file
    assert again.model_chain("qwen", "GENERAL") == ["qwen-c", "qwen-a", "qwen-b"]
    assert again.model_chain("qwen", "CODING") == ["qwen-code", "qwen-a"]  # qwen-c is not in that chain
    ask(again)
    assert again.providers["qwen"].calls == ["qwen-c"]

    again.settings.update("qwen", model="qwen-a")  # chosen, and listed in CODING: it moves to the front there too
    again.apply_settings()
    assert again.model_chain("qwen", "CODING") == ["qwen-a", "qwen-code"]


def test_9_settings_view_shows_each_chain_and_the_model_in_use():
    from datetime import date

    r = router({"qwen": {"qwen-a": "QUOTA_EXHAUSTED"}})
    r.settings.update_quota("qwen", "qwen-a", total=1000, baseline_used=0, expiration="2099-12-14", window="allocation")
    ask(r)
    card = _card(r)
    general = next(c for c in card["model_chain"] if c["capability"] == "GENERAL")
    assert [m["model"] for m in general["models"]] == ["qwen-a", "qwen-b", "qwen-c"]
    a, b, _ = general["models"]
    assert a["first"] is True and a["health"] == "BLOCKED" and a["last_error_code"] == "QUOTA_EXHAUSTED"
    assert a["expiration"] == "2099-12-14" and "in_use" not in a
    assert b["in_use"] is True and b["health"] == "AVAILABLE"
    assert [c["capability"] for c in card["model_chain"]] == ["GENERAL", "CODING"]
    assert card["chain_next"] == {"model": "qwen-b", "position": 2, "length": 3}
    from sai.models.provider_keys import control_view

    assert control_view(r)["next_route"] == {"provider": "qwen", "model": "qwen-b", "chain_position": 2, "chain_length": 3}
    assert date.today().isoformat() < "2099-12-14"


def test_9_a_provider_without_a_chain_has_an_empty_chain_view():
    card = _card(router(chain={}))
    assert card["model_chain"] == [] and card["chain_next"] is None


def test_an_explicit_model_is_one_model():
    r = router({"qwen": {"qwen-b": "QUOTA_EXHAUSTED"}})
    res = ask(r, provider="qwen", model="qwen-b")
    assert r.providers["qwen"].calls == ["qwen-b"] and res.provider == "local_openai_compatible"
