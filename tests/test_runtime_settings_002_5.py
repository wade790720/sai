"""RUNTIME-SETTINGS-002.5 — no false DEGRADED after a successful answer.

The live case: Anthropic and OpenAI were cooling down after BILLING errors on
an earlier turn, Settings showed Qwen as the next route, Qwen answered on its
first try — and the run was still DEGRADED / BILLING_REQUIRED, because the
router judged the turn against a route it had skipped without a call.

No network, no paid calls: same MockTransport router as RUNTIME-SETTINGS-002.
"""

from __future__ import annotations

import httpx

from sai.models.schema import ProviderErrorCode as E
from sai.runtime.core import SaiCore
from sai.runtime.schema import SaiRequest
from tests.test_runtime_settings_002 import Qwen, _router, anthropic_no_credit, openai_no_quota


def _counting(handler):
    calls: list[int] = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return handler(request)

    return wrapped, calls


def _core(router, **kw) -> SaiCore:
    kw.setdefault("development_mode", False)
    return SaiCore(router=router, prefer_mock=False, growth_enabled=False, **kw)


def _status(core: SaiCore, resp) -> tuple[str, str]:
    return core.events.run_summary(resp.run_id)["final_status"], core.safe_status()["sai_core"]


def test_primary_succeeds_normally(monkeypatch):
    router = _router(monkeypatch, qwen_model="qwen-plus-latest")  # only qwen has a key
    core = _core(router)
    resp = core.handle(SaiRequest(input="hi"))
    assert (resp.provider, resp.status, resp.degraded) == ("qwen", "ok", False)
    assert resp.run.metadata.get("failure_code") is None
    assert _status(core, resp) == ("ok", "READY")


def test_live_fallback_is_degraded_then_stale_cooldown_is_not(monkeypatch):
    ant, ant_calls = _counting(anthropic_no_credit)
    oai, oai_calls = _counting(openai_no_quota)
    router = _router(monkeypatch, anthropic=ant, openai=oai, qwen_model="qwen-plus-latest")
    router.settings.update_chain(order=[], fallback={"anthropic": True, "openai": True})  # 可以當備援 ticked for both
    core = _core(router)

    # Turn 1: the preferred route really fails on this turn -> genuine fallback.
    first = core.handle(SaiRequest(input="one"))
    assert (first.provider, first.status, first.degraded) == ("qwen", "degraded", True)
    assert first.run.metadata["failed_provider"] == "anthropic"
    assert first.run.metadata["failure_code"] == E.BILLING_REQUIRED.value
    assert _status(core, first) == ("degraded", "DEGRADED")

    # Turn 2: those routes are cooling down from turn 1. No call is made to
    # them; the route Settings shows as next answers first try.
    second = core.handle(SaiRequest(input="two"))
    assert len(ant_calls) == 1 and len(oai_calls) == 1
    assert (second.provider, second.status, second.degraded) == ("qwen", "ok", False)
    meta = second.run.metadata
    assert second.run.preferred_provider == "qwen"
    assert meta.get("failure_code") is None and meta.get("failed_provider") is None
    # still visible, never hidden: the skipped routes stay in the attempt chain
    skipped = {a["provider"] for a in meta["attempts"] if a["outcome"] == "SKIPPED_COOLDOWN"}
    assert skipped == {"anthropic", "openai"}
    assert _status(core, second) == ("ok", "READY")


def test_all_providers_fail_is_an_error_not_success(monkeypatch):
    router = _router(monkeypatch, anthropic=anthropic_no_credit, openai=openai_no_quota,
                     qwen=Qwen(exhausted=("qwen-plus",)), qwen_model="qwen-plus")
    router.settings.update("mock", enabled=False)  # no development answer to hide behind
    core = _core(router)
    for text in ("one", "two"):  # live failures, then the same routes cooling down
        resp = core.handle(SaiRequest(input=text))
        assert resp.status == "error" and resp.degraded is True
        assert _status(core, resp)[0] == "error"


def test_development_mock_answer_is_never_success(monkeypatch):
    router = _router(monkeypatch, anthropic=anthropic_no_credit, qwen_model="qwen-plus")
    core = _core(router, development_mode=True)
    for text in ("one", "two"):  # text exists both times; it is mock text
        resp = core.handle(SaiRequest(input=text))
        assert resp.text and resp.provider == "mock"
        assert resp.status == "degraded" and resp.development_fallback is True
        assert resp.run.metadata.get("failure_code")  # the reason survives the hop to mock


def test_explicitly_requested_route_cooling_is_still_degraded(monkeypatch):
    router = _router(monkeypatch, anthropic=anthropic_no_credit, qwen_model="qwen-plus-latest")
    router.generate("warm up the cooldown")
    result = router.generate("hi", provider="anthropic")
    assert result.provider == "qwen"
    assert result.metadata["preferred_provider"] == "anthropic"
    assert result.metadata["degraded"] is True
    assert result.metadata["failure_code"] == E.BILLING_REQUIRED.value


def test_replay_returns_the_recorded_outcome(monkeypatch):
    ant, ant_calls = _counting(anthropic_no_credit)
    qwen = Qwen()
    router = _router(monkeypatch, anthropic=ant, qwen=qwen, qwen_model="qwen-plus-latest")
    core = _core(router)
    degraded, thread = core.chat(SaiRequest(input="one"), client_turn_id="k-degraded")
    clean, _ = core.chat(SaiRequest(input="two"), thread_id=thread["id"], client_turn_id="k-clean")
    assert (degraded.status, degraded.degraded) == ("degraded", True)
    assert (clean.status, clean.degraded) == ("ok", False)

    qwen_calls = len(qwen.calls)
    again_bad, _ = core.chat(SaiRequest(input="one"), thread_id=thread["id"], client_turn_id="k-degraded")
    again_ok, _ = core.chat(SaiRequest(input="two"), thread_id=thread["id"], client_turn_id="k-clean")
    assert again_bad.metadata["turn"]["replayed"] and again_ok.metadata["turn"]["replayed"]
    assert (again_bad.status, again_bad.degraded) == ("degraded", True)  # not rewritten by later health
    assert (again_ok.status, again_ok.degraded) == ("ok", False)
    assert len(ant_calls) == 1 and len(qwen.calls) == qwen_calls  # replay made no model call
