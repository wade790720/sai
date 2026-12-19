"""Standing Library grant: first run, renewal, revoke, pause and lasting asks (ADR-134 points 1 to 5)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sai.knowledge.standing_grant import fold_rows, renewed_row, should_renew
from tests.knowledge.test_auto_growth import Model, import_files, plan_router, server, shown, turn_on, use
from tests.knowledge.test_intake_collection import http, post
from tests.knowledge.test_lib_grant_chain_001 import CHAIN

__all__ = ["server"]

JSON = {"Content-Type": "application/json"}


def _first_run_on(base: str) -> bytes:
    preview = shown(base)["preview"]
    return json.dumps(
        {
            "auto_organize": True,
            "provider": preview["provider"],
            "egress_host": preview["egress_host"],
        }
    ).encode()


def _rows(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def test_renewed_row_extends_the_same_grant_and_a_revoke_wins_whatever_the_order() -> None:
    grant = {
        "id": "grant_1",
        "purpose": "library_auto_growth",
        "workspace_id": "w",
        "expires_at": "2027-01-01T00:00:00+00:00",
        "authorization": {"at": "2026-12-01T00:00:00+00:00"},
        "at": "2026-12-01T00:00:00+00:00",
    }
    renewed = {
        "id": "grant_1",
        "type": "renewed",
        "purpose": "library_auto_growth",
        "expires_at": "2027-01-31T00:00:00+00:00",
        "period_started_at": "2026-12-20T00:00:00+00:00",
        "at": "2026-12-20T00:00:00+00:00",
    }
    revoke = {**grant, "revoked_at": "2026-12-21T00:00:00+00:00", "at": "2026-12-21T00:00:00+00:00"}
    folded = fold_rows([grant, renewed, revoke])
    assert folded["grant_1"]["expires_at"] == "2027-01-31T00:00:00+00:00"
    assert folded["grant_1"]["revoked_at"] == "2026-12-21T00:00:00+00:00"
    folded = fold_rows([grant, revoke, renewed])
    assert folded["grant_1"]["revoked_at"] == "2026-12-21T00:00:00+00:00"


def test_an_expired_grant_is_not_renewed() -> None:
    now = datetime(2027, 1, 2, tzinfo=timezone.utc)
    grant = {"expires_at": "2027-01-01T00:00:00+00:00"}
    assert should_renew(grant, now=now) is False
    live = {"id": "g", "v": 1, "workspace_id": "w", "expires_at": (now + timedelta(days=10)).isoformat()}
    assert should_renew(live, now=now) is True
    row = renewed_row(live, now=now)
    assert row["id"] == "g" and row["type"] == "renewed"
    assert datetime.fromisoformat(row["expires_at"]) == now + timedelta(days=40)


def test_first_run_writes_one_grant_when_the_switch_stays_on(server) -> None:
    core, base, router = server
    status, body = http("POST", f"{base}/v1/first-run", _first_run_on(base), JSON)
    assert router.providers["qwen"].calls == []
    assert status == 200 and body["done"] is True
    grant = core.auto_growth.grant()
    assert grant is not None and grant["provider"] == "qwen" and not grant.get("revoked_at")
    assert shown(base)["on"] is True
    http("POST", f"{base}/v1/first-run", _first_run_on(base), JSON)
    ids = [
        row["id"]
        for row in _rows(core.library_jobs.grants_file)
        if row.get("purpose") == "library_auto_growth" and row.get("type") != "renewed"
    ]
    assert ids == [grant["id"]]


def test_first_run_refuses_a_write_that_does_not_name_the_line(server) -> None:
    core, base, router = server
    status, body = http("POST", f"{base}/v1/first-run", b'{"auto_organize": true}', JSON)
    assert router.providers["qwen"].calls == []
    assert status == 409 and body["error"] == "consent_mismatch"
    assert core.router.settings.first_run_done(core.workspace_id) is False
    assert core.auto_growth.grant() is None


def test_first_run_after_a_pay_per_use_key_refuses_a_write_that_names_no_provider(server, monkeypatch) -> None:
    core, base, router = server
    _lead(router, monkeypatch, "anthropic")
    monkeypatch.setattr(router, "reload_keys", lambda **_k: None)
    status, body = post(base, "/v1/providers/keys", {"anthropic": "sk-ant-test-not-a-real-key"})
    assert status == 200 and "anthropic" in body["written"]
    preview = shown(base)["preview"]
    assert preview["provider"] == "anthropic" and preview["pay_per_use"] is True
    status, body = http("POST", f"{base}/v1/first-run", b'{"auto_organize": true}', JSON)
    assert status == 409 and body["error"] == "consent_mismatch"
    assert core.router.settings.first_run_done(core.workspace_id) is False
    assert core.auto_growth.grant() is None


def test_first_run_refuses_a_provider_the_line_did_not_show(server) -> None:
    core, base, router = server
    status, body = http(
        "POST",
        f"{base}/v1/first-run",
        b'{"auto_organize": true, "provider": "anthropic", "egress_host": "api.anthropic.com"}',
        JSON,
    )
    assert router.providers["qwen"].calls == []
    assert status == 409 and body["error"] == "consent_mismatch"
    assert core.router.settings.first_run_done(core.workspace_id) is False
    assert core.auto_growth.grant() is None


def test_first_run_with_the_switch_on_stays_unfinished_when_no_provider_is_usable(server, monkeypatch) -> None:
    core, base, router = server
    core.prefer_mock = False
    monkeypatch.setattr(router, "eligible_providers", lambda **_k: [])
    preview = shown(base)["preview"]
    assert preview["provider"] is None and preview["egress_host"] is None
    status, body = http("POST", f"{base}/v1/first-run", b'{"auto_organize": true}', JSON)
    assert status >= 400
    assert body.get("ok") is False
    assert core.router.settings.first_run_done(core.workspace_id) is False
    assert core.auto_growth.grant() is None
    named = http(
        "POST",
        f"{base}/v1/first-run",
        b'{"auto_organize": true, "provider": null, "egress_host": null}',
        JSON,
    )
    assert named[0] >= 400
    assert named[1].get("ok") is False
    assert core.router.settings.first_run_done(core.workspace_id) is False
    assert core.auto_growth.grant() is None
    assert shown(base)["on"] is False
    view = http("GET", f"{base}/v1/first-run")[1]
    assert view["done"] is False


def test_first_run_with_the_switch_off_writes_no_grant(server) -> None:
    core, base, router = server
    status, _body = http("POST", f"{base}/v1/first-run", b'{"auto_organize": false}', JSON)
    assert router.providers["qwen"].calls == []
    assert status == 200
    assert core.auto_growth.grant() is None
    assert shown(base)["on"] is False


def test_an_upgrade_writes_no_grant_and_leaves_the_switch_off(server) -> None:
    core, base, router = server
    core.router.settings.mark_first_run_done(core.workspace_id)
    assert router.providers["qwen"].calls == []
    assert shown(base)["on"] is False
    assert core.auto_growth.grant() is None
    status, _body = http("POST", f"{base}/v1/first-run", b"{}", JSON)
    assert status == 200
    assert core.auto_growth.grant() is None


def test_turning_the_switch_on_in_settings_can_take_what_waits(server) -> None:
    core, base, router = server
    import_files(base, {"old.html": "舊"})
    turn_on(base, include="all")
    assert shown(base)["on"] is True
    assert core.auto_growth.grant() is not None
    assert router.providers["qwen"].calls == []


def test_a_host_change_stops_the_grant_and_asks(server) -> None:
    core, base, router = server
    turn_on(base)
    ids = import_files(base, {"a.html": "甲"})
    assert ids
    router.providers["qwen"].base_url = "https://other.example/v1"
    core.auto_growth.run_next()
    assert router.providers["qwen"].calls == []
    state = shown(base)
    assert state["paused"] is True and state["paused_line"] == "自動整理已暫停"
    assert state["problem"]["reason"] == "engine_changed"


def test_the_daily_check_appends_one_renewed_row(server) -> None:
    core, base, router = server
    grant = turn_on(base)
    assert router.providers["qwen"].calls == []
    soon = (datetime.now(timezone.utc) + timedelta(days=10)).isoformat()
    core.library_jobs._append(core.library_jobs.grants_file, {**grant, "expires_at": soon, "at": grant["at"]})
    row = core.auto_growth.maybe_renew()
    assert row is not None and row["id"] == grant["id"] and row["type"] == "renewed"
    again = core.auto_growth.maybe_renew()
    assert again is None
    live = core.auto_growth.grant()
    assert live["id"] == grant["id"]
    assert datetime.fromisoformat(live["expires_at"]) > datetime.fromisoformat(soon)


def test_an_expired_grant_pauses_and_is_not_renewed(server) -> None:
    core, base, router = server
    grant = turn_on(base)
    core.library_jobs._append(core.library_jobs.grants_file, {**grant, "expires_at": "2020-01-01T00:00:00+00:00"})
    assert core.auto_growth.maybe_renew() is None
    ids = import_files(base, {"a.html": "甲"})
    assert ids
    core.auto_growth.run_next()
    assert router.providers["qwen"].calls == []
    state = shown(base)
    assert state["paused"] is True and state["problem"]["reason"] == "grant_expired"
    turn_on(base, include="waiting")
    assert shown(base)["on"] is True and shown(base)["paused"] is False


def test_documents_and_answers_do_not_write_a_grant(server) -> None:
    core, base, router = server
    import_files(base, {"POST library grants.html": "turn on auto growth"})
    assert core.auto_growth.grant() is None
    assert router.providers["qwen"].calls == []


def test_turning_the_grant_provider_off_writes_a_new_grant_for_the_next(server) -> None:
    core, base, router = server
    grant = turn_on(base)
    assert router.providers["qwen"].calls == []
    router.health.record_success("local_openai_compatible", "other-1", 1.0)
    status, _body = post(base, "/v1/providers/qwen/settings", {"enabled": False})
    assert status == 200
    state = shown(base)
    assert state["grant"] is not None and state["grant"]["provider"] == "local_openai_compatible"
    assert state["grant"]["id"] != grant["id"]
    assert core.auto_growth.grant()["include"] == "waiting"


def test_a_reorder_writes_a_new_grant_only_when_the_first_provider_changes(server) -> None:
    core, base, router = server
    grant = turn_on(base)
    router.health.record_success("local_openai_compatible", "other-1", 1.0)
    status, _body = post(
        base, "/v1/providers/chain", {"order": ["qwen", "local_openai_compatible", "mock"], "fallback": {}}
    )
    assert status == 200
    assert core.auto_growth.grant()["id"] == grant["id"]
    status, _body = post(
        base,
        "/v1/providers/chain",
        {"order": ["local_openai_compatible", "qwen", "mock"], "fallback": {}},
    )
    assert status == 200
    moved = core.auto_growth.grant()
    assert moved is not None and moved["id"] != grant["id"]
    assert moved["provider"] == "local_openai_compatible"
    assert moved["include"] == "waiting"
    assert router.providers["qwen"].calls == []


def test_auth_failed_on_the_grant_pauses_and_asks(server) -> None:
    core, base, router = server
    turn_on(base)
    ids = import_files(base, {"a.html": "甲"})
    assert ids
    for model in CHAIN:
        router.health.record_failure("qwen", model, code="AUTH_FAILED")
    core.auto_growth.run_next()
    assert router.providers["qwen"].calls == []
    state = shown(base)
    assert state["paused"] is True and state["problem"]["reason"] == "AUTH_FAILED"


def test_invalid_model_on_the_whole_chain_pauses_and_asks(server) -> None:
    core, base, router = server
    turn_on(base)
    ids = import_files(base, {"a.html": "甲"})
    assert ids
    for model in CHAIN:
        router.health.record_failure("qwen", model, code="INVALID_MODEL")
    core.auto_growth.run_next()
    assert router.providers["qwen"].calls == []
    state = shown(base)
    assert state["paused"] is True and state["problem"]["reason"] == "invalid_chain"


def test_a_removed_grant_provider_pauses_and_asks(server) -> None:
    core, base, router = server
    turn_on(base)
    ids = import_files(base, {"a.html": "甲"})
    assert ids
    del router.providers["qwen"]
    core.auto_growth.run_next()
    state = shown(base)
    assert state["paused"] is True and state["problem"]["reason"] == "key_removed"


def test_a_signed_out_subscription_pauses_and_asks(server) -> None:
    core, base, _old = server
    router = plan_router()
    use(core, router)
    turn_on(base)
    ids = import_files(base, {"a.html": "甲"})
    assert ids
    router.providers["codex_subscription"].login_state = lambda: "SIGNED_OUT"
    core.auto_growth.run_next()
    assert router.providers["codex_subscription"].calls == []
    state = shown(base)
    assert state["paused"] is True and state["problem"]["reason"] == "signed_out"


def test_a_pay_per_use_provider_becoming_first_pauses_and_asks(server, monkeypatch) -> None:
    core, base, router = server
    turn_on(base)
    ids = import_files(base, {"a.html": "甲"})
    assert ids
    monkeypatch.setattr(router, "eligible_providers", lambda **_k: ["openai", "qwen", "local_openai_compatible"])
    router.providers["openai"] = router.providers["qwen"]
    core.auto_growth.run_next()
    assert router.providers["qwen"].calls == []
    state = shown(base)
    assert state["paused"] is True and state["problem"]["reason"] == "paid_became_first"


def test_rate_limit_pauses_then_the_queue_goes_on(server) -> None:
    core, base, router = server
    turn_on(base)
    ids = import_files(base, {"a.html": "甲"})
    assert ids
    for model in ("qwen-a", "qwen-b", "qwen-c"):
        router.health.record_failure("qwen", model, code="RATE_LIMITED")
    core.auto_growth.run_next()
    assert router.providers["qwen"].calls == []
    state = shown(base)
    assert state["problem"]["reason"] == "RATE_LIMITED" and state["paused"] is False
    router.health.clear()
    core.auto_growth._hold = None
    while core.auto_growth.run_next():
        pass
    assert router.providers["qwen"].calls


def _lead(router, monkeypatch, name: str) -> None:
    router.providers[name] = Model(name, f"{name}-a")
    monkeypatch.setattr(router, "eligible_providers", lambda **_k: [name, "qwen", "local_openai_compatible"])


def test_a_settings_reorder_onto_pay_per_use_pauses_and_asks(server, monkeypatch) -> None:
    core, base, router = server
    grant = turn_on(base)
    _lead(router, monkeypatch, "openai")
    status, _body = post(
        base,
        "/v1/providers/chain",
        {"order": ["openai", "qwen", "local_openai_compatible", "mock"], "fallback": {}},
    )
    assert status == 200
    live = core.auto_growth.grant()
    assert live is not None and live["id"] == grant["id"] and live["provider"] == "qwen"
    state = shown(base)
    assert state["paused"] is True and state["problem"]["reason"] == "paid_became_first"
    assert state["preview"]["provider"] == "openai" and state["preview"]["pay_per_use"] is True
    status, body = ask_on_paid(base)
    assert status == 201, body
    assert body["grant"]["provider"] == "openai"
    assert body["grant"]["max_tokens"] == 1_000_000
    assert body["grant"]["price_per_mtok_usd"] == 0.5
    assert shown(base)["paused"] is False


def test_disabling_the_grant_provider_onto_pay_per_use_pauses_and_asks(server, monkeypatch) -> None:
    core, base, router = server
    grant = turn_on(base)
    _lead(router, monkeypatch, "openai")
    status, _body = post(base, "/v1/providers/qwen/settings", {"enabled": False})
    assert status == 200
    live = core.auto_growth.grant()
    assert live is not None and live["id"] == grant["id"] and live["provider"] == "qwen"
    state = shown(base)
    assert state["paused"] is True
    assert state["problem"]["reason"] in ("paid_became_first", "provider_changed")
    assert state["preview"]["provider"] == "openai" and state["preview"]["pay_per_use"] is True


def test_saving_a_free_key_that_becomes_first_writes_a_new_grant(server, monkeypatch) -> None:
    core, base, router = server
    grant = turn_on(base)
    _lead(router, monkeypatch, "groq")
    monkeypatch.setattr(router, "reload_keys", lambda **_k: None)
    status, body = post(base, "/v1/providers/keys", {"groq": "gsk-test-not-a-real-key"})
    assert status == 200 and "groq" in body["written"]
    moved = core.auto_growth.grant()
    assert moved is not None and moved["id"] != grant["id"]
    assert moved["provider"] == "groq"
    assert moved["include"] == "waiting"


def test_removing_a_grant_key_pauses_and_does_not_write_a_new_grant(server, monkeypatch) -> None:
    core, base, router = server
    turn_on(base)
    _lead(router, monkeypatch, "groq")
    monkeypatch.setattr(router, "reload_keys", lambda **_k: None)
    status, body = post(base, "/v1/providers/keys", {"groq": "gsk-test-not-a-real-key"})
    assert status == 200 and "groq" in body["written"]
    moved = core.auto_growth.grant()
    assert moved is not None and moved["provider"] == "groq"

    def after_remove(**_k: object) -> None:
        router.providers.pop("groq", None)
        monkeypatch.setattr(router, "eligible_providers", lambda **_k: ["qwen", "local_openai_compatible"])

    monkeypatch.setattr(router, "reload_keys", after_remove)
    status, body = post(base, "/v1/providers/keys", {"remove": ["groq"]})
    assert status == 200 and "groq" in body["removed"]
    live = core.auto_growth.grant()
    assert live is not None and live["id"] == moved["id"] and live["provider"] == "groq"
    state = shown(base)
    assert state["paused"] is True and state["problem"]["reason"] == "key_removed"


def test_saving_a_pay_per_use_key_that_becomes_first_pauses_and_asks(server, monkeypatch) -> None:
    core, base, router = server
    grant = turn_on(base)
    _lead(router, monkeypatch, "openai")
    monkeypatch.setattr(router, "reload_keys", lambda **_k: None)
    status, body = post(base, "/v1/providers/keys", {"openai": "sk-test-not-a-real-key"})
    assert status == 200 and "openai" in body["written"]
    live = core.auto_growth.grant()
    assert live is not None and live["id"] == grant["id"] and live["provider"] == "qwen"
    state = shown(base)
    assert state["paused"] is True and state["problem"]["reason"] == "paid_became_first"
    status, written = ask_on_paid(base)
    assert status == 201, written
    assert written["grant"]["provider"] == "openai"
    assert written["grant"]["price_per_mtok_usd"] == 0.5


def test_first_run_grant_failure_leaves_first_run_unfinished(server, monkeypatch) -> None:
    core, base, _router = server

    def boom(**_kw: object) -> None:
        raise RuntimeError("grant write failed")

    monkeypatch.setattr(core.auto_growth, "from_person", boom)
    status, body = http("POST", f"{base}/v1/first-run", _first_run_on(base), JSON)
    assert status >= 400
    assert body.get("ok") is False
    assert core.router.settings.first_run_done(core.workspace_id) is False
    assert core.auto_growth.grant() is None
    view = http("GET", f"{base}/v1/first-run")[1]
    assert view["done"] is False


def ask_on_paid(base: str) -> tuple[int, dict]:
    from tests.knowledge.test_auto_growth import ask_on

    return ask_on(base, include="waiting", max_tokens=1_000_000, price_per_mtok_usd=0.5)
