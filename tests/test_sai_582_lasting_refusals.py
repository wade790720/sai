"""A chat turn skips routes that refused for good, and a refusal of the key covers every model of its provider.

Synthetic providers and a fake clock: no network, no keys.
"""

from __future__ import annotations

import json
import threading
import time
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from sai.models import secrets
from sai.models.provider_chain import walk
from sai.models.routing import ModelRouter
from sai.models.schema import ModelRequest
from tests.isolation import drop_server_core
from tests.test_model_chain_001 import Fake, _card, ask, router

EVERY = ("qwen-a", "qwen-b", "qwen-c")
SKIPPED = ("SKIPPED_COOLDOWN", "SKIPPED_REFUSED")


class Clock:
    def __init__(self) -> None:
        self.now = 1_000_000.0

    def __call__(self) -> float:
        return self.now


def _router(code: str, status: int = 403) -> tuple[ModelRouter, Clock]:
    clock = Clock()
    r = router({"qwen": {m: code for m in EVERY}}, clock=clock)
    r.providers["qwen"].status = status
    return r, clock


def test_used_up_quota_is_not_retried_when_its_cooldown_ends():
    r, clock = _router("QUOTA_EXHAUSTED")
    assert ask(r).provider == "local_openai_compatible"
    assert r.providers["qwen"].calls == list(EVERY)

    clock.now += 31 * 60
    r.providers["qwen"].calls.clear()
    res = ask(r)
    assert res.provider == "local_openai_compatible"
    assert r.providers["qwen"].calls == []
    skipped = [a for a in res.metadata["attempts"] if a["provider"] == "qwen"]
    assert [a["outcome"] for a in skipped] == ["SKIPPED_REFUSED"] * 3
    assert {a["error_code"] for a in skipped} == {"QUOTA_EXHAUSTED"}


def test_auth_failure_costs_one_call_not_one_per_turn():
    r, clock = _router("AUTH_FAILED", status=401)
    ask(r)
    for step in (0, 60, 7 * 3600):
        clock.now += step
        res = ask(r)
        assert res.provider == "local_openai_compatible"
    assert r.providers["qwen"].calls == ["qwen-a"]
    assert r.route_refusal("qwen", "qwen-c") == "AUTH_FAILED"


def test_billing_refusal_stops_the_walk_through_the_same_key():
    r, _ = _router("BILLING_REQUIRED")
    assert ask(r).provider == "local_openai_compatible"
    assert r.providers["qwen"].calls == ["qwen-a"]
    assert r.route_refusal("qwen", "qwen-b") == "BILLING_REQUIRED"


def test_library_walk_sends_nothing_to_a_provider_whose_key_was_refused():
    r, _ = _router("AUTH_FAILED", status=401)
    ask(r)
    res, _, _ = walk(r, ModelRequest(prompt="hi"), provider="qwen", models=list(EVERY), task_type="essence")
    assert res.status == "error" and res.error_code == "AUTH_FAILED"
    assert r.providers["qwen"].calls == ["qwen-a"]


def test_a_passing_connection_test_clears_the_mark_but_not_the_cooldown_of_the_refused_model():
    r, _ = _router("AUTH_FAILED", status=401)
    ask(r)
    r.providers["qwen"].script.clear()
    assert r.check_route("qwen", "qwen-b")["ok"] is True
    assert r.route_refusal("qwen", "qwen-a") == "AUTH_FAILED"
    assert r.route_refusal("qwen", "qwen-b") is None and r.route_refusal("qwen", "qwen-c") is None
    r.providers["qwen"].calls.clear()
    res = ask(r)
    assert (res.provider, res.model) == ("qwen", "qwen-b")


def test_a_bare_403_refuses_one_model_not_the_provider():
    # DashScope answers 403 AccessDenied for a model the account has not activated.
    clock = Clock()
    r = router({"qwen": {"qwen-a": "AUTH_FAILED"}}, clock=clock)
    ask(r)
    clock.now += 60
    r.providers["qwen"].calls.clear()
    assert (ask(r).provider, r.providers["qwen"].calls) == ("qwen", ["qwen-b"])

    assert r.check_route("qwen", "qwen-b")["ok"] is True
    for step in (60, 7 * 3600):
        clock.now += step
        r.providers["qwen"].calls.clear()
        res = ask(r)
        assert (res.model, r.providers["qwen"].calls) == ("qwen-b", ["qwen-b"])


def test_quota_stays_per_model():
    r = router(clock=Clock())
    r.health.record_failure("qwen", "qwen-a", code="QUOTA_EXHAUSTED")
    assert r.route_refusal("qwen", "qwen-a") == "QUOTA_EXHAUSTED"
    assert r.route_refusal("qwen", "qwen-b") is None


def test_a_pinned_call_without_fallback_still_tries_after_the_cooldown():
    # Automatic growth spends a used up quota again on its own schedule.
    r, clock = _router("QUOTA_EXHAUSTED")
    ask(r)
    clock.now += 31 * 60
    r.providers["qwen"].calls.clear()
    ask(r, provider="qwen", allow_fallback=False)
    assert r.providers["qwen"].calls == ["qwen-a"]


@pytest.mark.parametrize(("code", "wait"), [("QUOTA_EXHAUSTED", 31 * 60), ("AUTH_FAILED", 6 * 3600 + 60)])
def test_the_gpt_subscription_is_tried_again_when_its_cooldown_ends(code, wait):
    # Its usage limit resets on its own, and a login check can fail for a moment (CHECK_FAILED is AUTH_FAILED).
    clock = Clock()
    r = router(clock=clock)
    r.config["privacy_preference"]["balanced"]["allow"].append("codex_subscription")
    codex = r.providers["codex_subscription"] = Fake("codex_subscription", "", {"": code})
    codex.status = None
    assert ask(r).provider == "qwen"
    assert codex.calls == [""]

    clock.now += wait
    codex.script.clear()
    res = ask(r)
    assert (res.provider, codex.calls) == ("codex_subscription", ["", ""])


def test_the_disclosed_route_is_the_one_chat_tries_first():
    for scripts in ({m: "QUOTA_EXHAUSTED" for m in EVERY}, {"qwen-a": "QUOTA_EXHAUSTED"}):
        clock = Clock()
        r = router({"qwen": scripts}, clock=clock)
        ask(r)
        clock.now += 31 * 60
        predicted = r.predicted_answer_route()
        res = ask(r)
        first = next(a for a in res.metadata["attempts"] if a["outcome"] not in SKIPPED)
        # SPEC model_chain.not_in_scope: the disclosure names the provider's model, the chain row names the next one.
        assert predicted["provider"] == first["provider"] == res.provider
        if res.provider == "qwen":
            assert _card(r)["chain_next"]["model"] == res.model == "qwen-b"
        else:
            assert predicted["model"] == first["model"]


def test_saving_a_key_lifts_the_providers_refusals(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from sai.runtime import server as srv

    monkeypatch.setattr(secrets, "_project_root", lambda: tmp_path)
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
    monkeypatch.setattr(ModelRouter, "_probe", lambda *_: False)  # the reloaded status would ask DashScope
    secrets.reset_dotenv_cache_for_tests()
    drop_server_core()  # a core an earlier test built in this worker reads another SAI_ROOT
    health = srv.get_core().router.health
    health.record_failure("qwen", "qwen-x", code="AUTH_FAILED", native_code="InvalidApiKey", http_status=401)
    health.record_failure("qwen", "qwen-y", code="QUOTA_EXHAUSTED")
    assert health.refusal("qwen", "qwen-y") == "QUOTA_EXHAUSTED" and health.key_mark("qwen") is not None

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.SaiRuntimeHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        host, port = httpd.server_address[:2]
        conn = HTTPConnection(str(host), int(port), timeout=15)
        headers = {"Origin": "http://127.0.0.1:5173", "Content-Type": "application/json"}
        conn.request("POST", "/v1/providers/keys", body=json.dumps({"qwen": "sk-test-582"}).encode(), headers=headers)
        r = conn.getresponse()
        assert (r.status, json.loads(r.read())["written"]) == (200, ["qwen"])
        conn.close()
        assert srv.get_core().router.health is health
        assert health.refusal("qwen", "qwen-x") is None and health.refusal("qwen", "qwen-y") is None
        state = health.get("qwen", "qwen-x")
        assert state is not None and state.health(time.time()) == "UNVERIFIED"
    finally:
        httpd.shutdown()
        httpd.server_close()
        drop_server_core()
        secrets.reset_dotenv_cache_for_tests()
