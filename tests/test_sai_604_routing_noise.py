from __future__ import annotations

from sai.models.model_sweep import FAILURE_FRESH_S, ModelSweep
from sai.models.provider_settings import ProviderSettingsStore
from sai.models.routing import ModelRouter
from tests.test_model_chain_001 import Fake as ChainFake
from tests.test_model_chain_001 import ask, router
from tests.test_model_status_live_001 import Clock, Fake, _setup
from tests.test_sai_582_lasting_refusals import Clock as ChatClock

QWEN = ["qwen-max", "qwen-plus", "qwen-turbo"]


def _swept(tmp_path) -> tuple[ModelRouter, ModelSweep, Fake, Clock]:
    clock = Clock()
    qwen = Fake("qwen", "qwen-plus", QWEN)
    groq = Fake("groq", "llama", ["llama"])
    r, sweep = _setup(tmp_path, clock, {"qwen": qwen, "groq": groq})
    r.health.record_failure("qwen", "qwen-plus", code="AUTH_FAILED", native_code="InvalidApiKey", http_status=401)
    clock.t += FAILURE_FRESH_S + 1
    return r, sweep, qwen, clock


def test_the_model_check_sends_nothing_to_a_provider_whose_key_was_refused(tmp_path):
    r, sweep, qwen, clock = _swept(tmp_path)
    sweep.run()
    assert qwen.calls == []
    assert r.providers["groq"].calls == ["llama"]

    clock.t += 24 * 3600
    sweep.run()
    assert qwen.calls == []


def test_a_lasting_refusal_of_one_model_is_not_checked_again(tmp_path):
    r, sweep, qwen, clock = _swept(tmp_path)
    r.health.forgive("qwen")
    r.health.record_failure("qwen", "qwen-max", code="QUOTA_EXHAUSTED", native_code="AllocationQuota.FreeTierOnly")
    clock.t += FAILURE_FRESH_S + 1
    sweep.run()
    assert sorted(qwen.calls) == ["qwen-plus", "qwen-turbo"]


def test_a_new_key_or_a_manual_check_still_reaches_the_provider(tmp_path):
    r, sweep, qwen, _ = _swept(tmp_path)
    assert r.check_route("qwen", "qwen-max")["ok"] is True
    assert qwen.calls == ["qwen-max"]

    qwen.calls.clear()
    r.health.record_failure("qwen", "qwen-plus", code="AUTH_FAILED", native_code="InvalidApiKey", http_status=401)
    r.health.forgive("qwen")
    sweep.run()
    assert sorted(qwen.calls) == sorted(QWEN)


def test_a_refused_provider_appears_once_in_the_attempts_of_a_turn():
    clock = ChatClock()
    r = router({"qwen": {m: "AUTH_FAILED" for m in ("qwen-a", "qwen-b", "qwen-c")}}, clock=clock)
    r.providers["qwen"].status = 401
    ask(r)
    for step in (0, 7 * 3600):
        clock.now += step
        res = ask(r)
        assert res.provider == "local_openai_compatible"
        assert [a["provider"] for a in res.metadata["attempts"]] == ["qwen", "local_openai_compatible"]
        assert [a["outcome"] for a in res.metadata["attempts"]][1] == "SUCCESS"
        assert res.metadata["model_switches"] == [
            {
                "provider": "qwen",
                "from": "qwen-a",
                "to": "l1",
                "to_provider": "local_openai_compatible",
                "reason": "AUTH_FAILED",
            }
        ]
    assert r.providers["qwen"].calls == ["qwen-a"]


def test_an_answer_past_a_cooling_main_route_says_which_model_answered():
    r = router({"qwen": {"qwen-a": "PROVIDER_ERROR"}}, chain={})
    first = ask(r)
    second = ask(r)
    assert r.providers["qwen"].calls == ["qwen-a"]
    assert second.metadata["attempts"][0]["outcome"] == "SKIPPED_COOLDOWN"
    row = {
        "provider": "qwen",
        "from": "qwen-a",
        "to": "l1",
        "to_provider": "local_openai_compatible",
        "reason": "PROVIDER_ERROR",
    }
    assert first.metadata["model_switches"] == second.metadata["model_switches"] == [row]


def test_a_skipped_run_of_models_is_one_switch_to_the_model_that_answered():
    r = router({"qwen": {"qwen-a": "QUOTA_EXHAUSTED", "qwen-b": "QUOTA_EXHAUSTED"}})
    ask(r)
    r.providers["qwen"].calls.clear()
    res = ask(r)
    assert r.providers["qwen"].calls == ["qwen-c"]
    skipped = [{"provider": "qwen", "from": m, "reason": "QUOTA_EXHAUSTED"} for m in ("qwen-a", "qwen-b")]
    assert res.metadata["model_switches"] == [{**skipped[0], "to": "qwen-c", "to_provider": "qwen", "skipped": skipped}]


class _Windowed:
    def __init__(self, window: int | None) -> None:
        self.window = window

    def context_window(self, model: str) -> int | None:
        return self.window


def test_a_switch_away_from_a_larger_window_is_marked_as_fewer_sources():
    from sai.runtime.turn_finalize import note_fewer_sources

    row = {"provider": "codex_subscription", "from": "gpt-5.5", "to": "llama", "reason": "PROVIDER_ERROR"}
    big = {"codex_subscription": _Windowed(400_000)}
    assert note_fewer_sources([row], {"char_budget": 1500}, big) == [{**row, "fewer_sources": True}]
    assert note_fewer_sources([row], {"char_budget": 8000}, big) == [row]
    assert note_fewer_sources([row], {"char_budget": 1500}, {"codex_subscription": _Windowed(None)}) == [row]
    assert note_fewer_sources([row], None, big) == [row]


class _Subscription(ChainFake):
    def context_window(self, model: str) -> int | None:
        return 400_000


def test_a_cooling_subscription_behind_a_refused_key_is_named_as_the_cut_in_sources(tmp_path):
    from sai.runtime.knowledge_retriever import char_budget_for
    from sai.runtime.turn_finalize import note_fewer_sources

    settings = ProviderSettingsStore(tmp_path / "providers.json")
    settings.update_chain(order=["qwen", "codex_subscription", "local_openai_compatible"], fallback={})
    r = router({"qwen": {"qwen-a": "AUTH_FAILED"}}, chain={}, settings=settings)
    r.providers["qwen"].status = 401
    r.providers["codex_subscription"] = _Subscription("codex_subscription", "", {"": "QUOTA_EXHAUSTED"})
    r.providers["codex_subscription"].status = None
    r.config["privacy_preference"]["balanced"]["allow"].append("codex_subscription")
    ask(r)
    res = ask(r)
    assert r.providers["codex_subscription"].calls == [""]
    assert r.providers["qwen"].calls == ["qwen-a"]
    rows = note_fewer_sources(res.metadata["model_switches"], {"char_budget": char_budget_for(None)}, r.providers)
    assert [(x["provider"], x["from"], x["to"], x["reason"], x.get("fewer_sources")) for x in rows] == [
        ("codex_subscription", "", "l1", "QUOTA_EXHAUSTED", True)
    ]


def test_an_image_route_whose_key_was_refused_is_not_eligible(monkeypatch):
    from sai.paths import load_models_config

    monkeypatch.setenv("SAI_CODEX_SUBSCRIPTION", "0")
    cfg = load_models_config()
    cfg["vision"] = {**(cfg.get("vision") or {}), "enabled": True, "allow_fallback": True}
    r = ModelRouter(config=cfg)
    r.providers["qwen"].configured = lambda: True
    r.providers["groq"].configured = lambda: True
    r.health.record_failure("qwen", "qwen3.8-max", code="AUTH_FAILED", native_code="InvalidApiKey", http_status=401)
    routes = {x["provider"]: x for x in r.vision_routes()}
    assert routes["qwen"]["eligible"] is False and routes["qwen"]["reason"] == "REFUSED"
    assert routes["groq"]["eligible"] is True


def test_the_switch_reaches_the_stored_answer():
    from sai.runtime.core import SaiCore
    from sai.runtime.schema import SaiRequest

    r = router({"qwen": {"qwen-a": "PROVIDER_ERROR"}}, chain={})
    core = SaiCore(router=r, prefer_mock=False, development_mode=True, growth_enabled=False)
    core.chat(SaiRequest(input="hello"))
    response, thread = core.chat(SaiRequest(input="hello again"))
    row = {
        "provider": "qwen",
        "from": "qwen-a",
        "to": "l1",
        "to_provider": "local_openai_compatible",
        "reason": "PROVIDER_ERROR",
    }
    assert response.model == "l1" and response.metadata["model_switches"] == [row]
    assert core.run_summary(response.run_id)["model_switches"] == [row]
    assistant = [m for m in core.get_thread(thread["id"])["messages"] if m["role"] == "ASSISTANT"][-1]
    assert assistant["metadata"]["model_switches"] == [row]
