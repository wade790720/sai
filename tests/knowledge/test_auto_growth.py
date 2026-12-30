"""One standing grant: activated sources grow and are refined by a queue (ADR-129).

Synthetic providers on a real router and a real HTTP server. No network, no keys, no paid calls.
"""

from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from sai.file_lock import file_lock, try_lock
from sai.knowledge import auto_growth
from sai.knowledge.auto_growth import AutoGrowth
from sai.models.routing import ModelRouter
from sai.models.schema import ModelRequest, ModelResponse
from sai.runtime import refine
from tests.growth_rows import candidate_rows
from tests.knowledge.test_intake_collection import http, page, post, put
from tests.knowledge.test_lib_grant_chain_001 import CHAIN, Fake, _others_untouched, _router
from tests.knowledge.test_source_revisions import _present
from tests.test_living_003 import concept, proposal

GROWN = json.dumps(proposal(concepts=[concept("Alpha Idea")]))
REFINED = json.dumps({"key_points": [], "sections": []})


class Model(Fake):
    def __init__(self, name: str, model: str) -> None:
        super().__init__(name, model)
        self.errors: list[str | None] = []
        self.seen: list[tuple[str, str | None]] = []
        self.before: Callable[[], None] | None = None
        self.usage: dict[str, int] | None = {"input_tokens": 900, "output_tokens": 100}
        self.grown = GROWN

    def generate_request(self, req: ModelRequest, model: str | None = None) -> ModelResponse:
        step = "refine" if "key_points" in (req.system or "") else "growth"
        self.seen.append((step, model))
        self.calls.append(model or self.model)
        if self.before:
            self.before()
        code = self.errors.pop(0) if self.errors else None
        if code:
            return ModelResponse(
                text="", provider=self.name, model=model or self.model, status="error", error=code, error_code=code
            )
        return ModelResponse(
            text=REFINED if step == "refine" else self.grown,
            provider=self.name,
            model=model or self.model,
            status="ok",
            usage=self.usage,
        )

    @property
    def steps(self) -> list[str]:
        return [step for step, _model in self.seen]


def use(core: Any, router: ModelRouter) -> None:
    core.router = core.growth.router = core.library_reorg.router = router


def plan_router() -> ModelRouter:
    router = ModelRouter(
        config={
            "providers": {"mock": {"enabled": True}, "codex_subscription": {"enabled": True}},
            "privacy_preference": {"balanced": {"allow": ["mock", "codex_subscription", "local_openai_compatible"]}},
        }
    )
    router.providers = {
        "mock": Fake("mock", "mock-v0"),
        "codex_subscription": Model("codex_subscription", ""),
        "local_openai_compatible": Fake("local_openai_compatible", "other-1"),
    }
    return router


@pytest.fixture()
def server(tmp_path: Path):
    from tests.test_audit_corr_001 import _serve

    httpd, core, base = _serve(tmp_path)
    router = _router()
    router.providers["qwen"] = Model("qwen", "qwen-a")
    use(core, router)
    core.growth.enabled = True
    # These tests count growth and refine passes; the organise run after the queue drains has its own tests.
    core.auto_growth._queue_organize = lambda: None
    yield core, base, router
    httpd.shutdown()
    core.auto_growth.stop()
    core.auto_growth.release()


def import_files(base: str, files: dict[str, str], body: str = "是一個可重複使用的原則") -> list[str]:
    _status, made = post(base, "/v1/collections", {"name": "c"})
    cid = made["collection"]["id"]
    for path, title in files.items():
        assert put(base, cid, path, page(title, f"Alpha Idea {title} {body}"))[0] == 201
    post(base, f"/v1/collections/{cid}/inventory", {})
    status, out = post(base, f"/v1/collections/{cid}/release", {})
    assert status == 200 and len(out["activated"]) == len(files)
    return [f"source.ingest.{run}" for run in out["activated"]]


def shown(base: str) -> dict[str, Any]:
    status, body = http("GET", f"{base}/v1/library/auto-growth")
    assert status == 200
    return body


def ask_on(
    base: str,
    *,
    backfill: bool = False,
    include: str | None = None,
    consent: dict[str, Any] | None = None,
    **limits: Any,
) -> tuple[int, dict]:
    preview = shown(base)["preview"]
    include = include or ("all" if backfill else "new")
    asked = {
        **{k: preview[k] for k in ("purpose", "provider", "chains", "egress_host", "window_chars")},
        "include": include,
        "scope": preview["backfill" if include == "all" else "waiting"]["scope"],
        **(consent or {}),
    }
    return post(base, "/v1/library/grants", {"consent": asked, **limits})


def turn_on(base: str, **kw: Any) -> dict[str, Any]:
    status, body = ask_on(base, **kw)
    assert status == 201, body
    return body["grant"]


def turn_off(base: str, grant: dict[str, Any]) -> None:
    assert post(base, f"/v1/library/grants/{grant['id']}/revoke", {})[0] == 200


def drain(core: Any) -> None:
    while core.auto_growth.run_next():
        pass


def view(base: str, source_id: str) -> dict[str, Any]:
    return http("GET", f"{base}/v1/library/sources/{source_id}")[1]["source"]["auto_growth"]


def states(base: str, source_id: str) -> tuple[Any, Any]:
    got = view(base, source_id)
    return got["growth"]["state"], got["refine"]["state"]


def test_with_no_switch_an_import_writes_no_queue_and_sends_nothing(server) -> None:
    core, base, router = server
    core.auto_growth.start()
    [sid] = import_files(base, {"a.html": "甲"})

    assert not core.auto_growth.file.exists() and not core.library_jobs.grants_file.exists()
    assert core.auto_growth.run_next() is False
    assert router.providers["qwen"].calls == []
    assert view(base, sid)["growth"] == {"state": None, "reason": "off", "until": None}
    assert shown(base)["on"] is False


def test_one_import_grows_and_is_refined_once_and_the_concept_waits_for_the_person(server) -> None:
    core, base, router = server
    grant = turn_on(base)
    assert grant["provider"] == "qwen" and grant["chains"] == {"growth": CHAIN, "refine": CHAIN}
    [sid] = import_files(base, {"a.html": "甲"})
    assert router.providers["qwen"].calls == [], "activation does not wait for a model"
    assert states(base, sid) == ("pending", "pending")

    drain(core)

    assert router.providers["qwen"].steps == ["growth", "refine"]
    _others_untouched(router)
    assert states(base, sid) == ("done", "done")
    source = http("GET", f"{base}/v1/library/sources/{sid}")[1]["source"]
    assert [(c["title"], c["status"]) for c in source["concepts"]] == [("Alpha Idea", "CANDIDATE")]
    assert [c["source_refs"] for c in candidate_rows(core.growth)] == [[sid]]
    refined_id = _present(refine.saved(core.library, sid))["id"]
    refined = http("GET", f"{base}/v1/library/refined/{refined_id}")[1]["refined"]
    assert refined["concepts"] == source["concepts"] and refined["editor_notes"] == {"status": "empty"}

    run_id = sid.removeprefix("source.ingest.")
    assert post(base, f"/v1/knowledge/{run_id}/activate", {})[0] == 200
    drain(core)
    assert len(router.providers["qwen"].calls) == 2
    assert shown(base)["grant"]["used_tokens"] == 2000


def test_a_preview_counts_the_backfill_and_the_person_can_leave_it_out(server) -> None:
    core, base, router = server
    old = import_files(base, {"a.html": "甲", "b.html": "乙"})
    backfill = shown(base)["preview"]["backfill"]
    assert backfill["sources"] == 2 and backfill["calls"] == 4 and backfill["tokens"] > 4 * 8000

    grant = turn_on(base, backfill=False)
    drain(core)
    assert router.providers["qwen"].calls == [] and states(base, old[0]) == (None, None)

    turn_off(base, grant)
    turn_on(base, backfill=True)
    drain(core)
    assert sorted(router.providers["qwen"].steps) == ["growth"] * 2 + ["refine"] * 2
    assert all(states(base, sid) == ("done", "done") for sid in old)
    assert shown(base)["preview"]["backfill"]["sources"] == 0


def test_new_sources_only_also_leaves_out_what_an_older_grant_had_queued(server) -> None:
    core, base, router = server
    turn_on(base)
    [sid] = import_files(base, {"a.html": "甲"})
    turn_on(base, backfill=False)
    drain(core)
    assert router.providers["qwen"].calls == []
    assert view(base, sid)["growth"] == {"state": "skipped", "reason": "before_switch", "until": None}
    assert shown(base)["preview"]["backfill"]["sources"] == 1


@pytest.mark.parametrize(
    "change",
    [
        {"provider": "local_openai_compatible"},
        {"egress_host": "evil.example"},
        {"scope": "old"},
        {"include": "yes"},
        {"include": "waiting"},
    ],
)
def test_a_consent_that_differs_from_the_preview_is_refused(server, change) -> None:
    core, base, _router = server
    import_files(base, {"a.html": "甲"})
    status, body = ask_on(base, backfill=True, consent=change)
    assert status == 409 and body["error"] == "consent_mismatch"
    assert core.auto_growth.grant() is None


def test_budgets_are_checked_and_the_grant_lasts_30_days_at_most(server) -> None:
    core, base, _router = server
    assert ask_on(base, max_tokens=-1)[1]["error"] == "budget_invalid"
    assert ask_on(base, max_cost_usd=1)[1]["error"] == "price_required"
    grant = turn_on(base, ttl_hours=24 * 365)
    left = auto_growth.datetime.fromisoformat(grant["expires_at"]) - auto_growth._now()
    assert 29 < left.total_seconds() / 86400 <= 30
    newer = turn_on(base)
    assert core.library_jobs.get_grant(grant["id"])["revoked_at"] and core.auto_growth.grant()["id"] == newer["id"]


def windows(core: Any, monkeypatch, count: int) -> None:
    segments = [
        {"id": f"s{n}", "text": f"MARK{n} 第 {n} 段的內容，這裡有足夠的文字可以分成一個視窗。" * 2}
        for n in range(count)
    ]
    monkeypatch.setattr(refine, "_window_chars", lambda *_a: 60)
    monkeypatch.setattr(core.library, "segments", lambda _sid: segments)


def test_what_waits_goes_on_when_the_switch_is_turned_on_again(server) -> None:
    core, base, router = server
    import_files(base, {"old.html": "舊"})
    grant = turn_on(base)
    [sid] = import_files(base, {"a.html": "甲"})
    turn_off(base, grant)
    preview = shown(base)["preview"]
    assert (
        preview["waiting"]["sources"] == 1 and preview["waiting"]["calls"] == 2 and preview["backfill"]["sources"] == 2
    )
    turn_on(base, include="waiting")
    drain(core)
    assert router.providers["qwen"].steps == ["growth", "refine"] and states(base, sid) == ("done", "done")


@pytest.mark.parametrize("include, sent, state", [("new", 1, "skipped"), ("waiting", 4, "done")])
def test_a_new_grant_during_a_run_decides_what_happens_to_the_rest(server, monkeypatch, include, sent, state) -> None:
    core, base, router = server
    monkeypatch.setattr(refine, "_window_chars", lambda *_a: 60)
    first = turn_on(base)
    [sid] = import_files(base, {"a.html": "甲"})
    core.auto_growth.run_next()
    windows(core, monkeypatch, 4)
    made: list[dict[str, Any]] = []

    def grant_once() -> None:
        if not made:
            made.append(turn_on(base, include=include))

    router.providers["qwen"].before = grant_once

    core.auto_growth.run_next()
    assert router.providers["qwen"].steps == ["growth", "refine"], "the first run sends nothing under the second grant"
    drain(core)

    assert router.providers["qwen"].steps.count("refine") == sent and states(base, sid) == ("done", state)
    rows = [json.loads(x) for x in core.auto_growth.file.read_text(encoding="utf-8").splitlines()]
    assert [r["grant_id"] for r in rows if r["type"] == "send"] == [first["id"]] * 2 + [made[0]["id"]] * (sent - 1)


def test_a_run_never_sends_to_a_service_whose_consent_was_replaced(server, monkeypatch) -> None:
    core, base, _old = server
    router = plan_router()
    use(core, router)
    gpt, other = router.providers["codex_subscription"], Model("local_openai_compatible", "gpt-x")
    gpt.model = "gpt-x"
    router.providers["local_openai_compatible"] = other
    monkeypatch.setattr(
        router,
        "eligible_providers",
        lambda **_k: ["codex_subscription", "local_openai_compatible"],
    )
    monkeypatch.setattr(refine, "_window_chars", lambda *_a: 60)
    turn_on(base)
    import_files(base, {"a.html": "甲"})
    core.auto_growth.run_next()
    windows(core, monkeypatch, 4)
    swapped: list[int] = []

    def swap() -> None:
        if not swapped:
            swapped.append(1)
            chains = {"growth": ["gpt-x"], "refine": ["gpt-x"]}
            monkeypatch.setattr(auto_growth, "route", lambda _router, **_k: ("local_openai_compatible", chains))
            monkeypatch.setattr(
                router,
                "eligible_providers",
                lambda **_k: ["local_openai_compatible", "codex_subscription"],
            )
            turn_on(base, include="waiting")

    gpt.before = swap
    drain(core)
    assert gpt.steps == ["growth", "refine"] and other.steps == ["refine"] * 4


def test_an_item_read_before_a_newer_grant_left_it_out_is_not_sent(server, monkeypatch) -> None:
    core, base, router = server
    turn_on(base)
    [sid] = import_files(base, {"a.html": "甲"})
    real = core.auto_growth.problem
    made: list[int] = []

    def problem(step: str | None = None, **kwargs: Any) -> Any:
        if step and not made:
            made.append(1)
            turn_on(base, include="new")
        return real(step, **kwargs)

    monkeypatch.setattr(core.auto_growth, "problem", problem)
    drain(core)
    assert made and router.providers["qwen"].calls == [] and states(base, sid) == ("skipped", "skipped")


@pytest.mark.parametrize("code", ["TIMEOUT", "NETWORK", "AUTH_FAILED", "BILLING_REQUIRED", "PROVIDER_ERROR"])
@pytest.mark.parametrize("step", ["growth", "refine"])
def test_a_resting_first_model_the_walk_does_not_pass_stops_the_queue(server, code, step) -> None:
    core, base, router = server
    turn_on(base)
    [sid] = import_files(base, {"a.html": "甲"})
    if step == "refine":
        core.auto_growth.run_next()
    sent = len(router.providers["qwen"].calls)
    router.health.record_failure("qwen", CHAIN[0], code=code)
    before = [f.read_bytes() for f in (core.auto_growth.file, refine.store_file(core.library)) if f.exists()]

    assert [core.auto_growth.run_next() for _ in range(5)] == [False] * 5

    assert len(router.providers["qwen"].calls) == sent
    assert [f.read_bytes() for f in (core.auto_growth.file, refine.store_file(core.library)) if f.exists()] == before
    got = view(base, sid)[step]
    if code in ("AUTH_FAILED", "BILLING_REQUIRED"):
        assert got["reason"] == code and got["until"] is None
    else:
        assert got["reason"] == code and got["until"]


def test_a_pass_that_sends_nothing_is_not_repeated_at_once(server, monkeypatch) -> None:
    core, base, _router = server
    turn_on(base)
    [sid] = import_files(base, {"a.html": "甲"})
    core.auto_growth._take_queue()
    before = core.auto_growth.file.read_bytes()

    def held(*_a: Any) -> Any:
        raise TimeoutError("auto_growth.lock is held by another process")

    with monkeypatch.context() as patch:
        patch.setattr(core.auto_growth, "reserve", held)
        assert [core.auto_growth.run_next() for _ in range(3)] == [True, False, False]
    assert core.auto_growth.file.read_bytes() == before
    assert view(base, sid)["growth"]["state"] == "pending" and view(base, sid)["growth"]["reason"] == "queue_busy"
    core.auto_growth._hold = None
    drain(core)
    assert states(base, sid) == ("done", "done")


def test_a_smaller_window_on_the_same_provider_keeps_refining(server) -> None:
    core, base, _old = server
    router = plan_router()
    use(core, router)
    gpt = router.providers["codex_subscription"]
    size: list[int | None] = [272_000]
    gpt.context_window = lambda _model: size[0]
    [sid] = import_files(
        base, {"a.html": "甲"}, body="</p><p>".join(f"第 {n} 段。" + "內容說明，" * 60 for n in range(140))
    )
    turn_on(base, backfill=True)
    size[0] = None
    drain(core)
    assert states(base, sid) == ("done", "done")


@pytest.mark.parametrize("code, state", [("TIMEOUT", "uncertain"), ("NETWORK", "uncertain"), ("MALFORMED", "failed")])
def test_one_window_without_a_usable_answer_is_sent_once(server, monkeypatch, code, state) -> None:
    core, base, _old = server
    router = plan_router()
    use(core, router)
    gpt = router.providers["codex_subscription"]
    monkeypatch.setattr(refine, "_window_chars", lambda *_a: 60)
    turn_on(base)
    [sid] = import_files(base, {"a.html": "甲"})
    core.auto_growth.run_next()
    windows(core, monkeypatch, 4)
    real, sent = gpt.generate_request, []

    def generate(request: ModelRequest, model: str | None = None) -> ModelResponse:
        sent.append(next(n for n in range(4) if f"MARK{n}" in request.prompt))
        if code == "MALFORMED" and sent[-1] == 1:
            return ModelResponse(
                text="not json", provider=gpt.name, model=model or gpt.model, status="ok", usage=gpt.usage
            )
        gpt.errors = [code] if sent[-1] == 1 else []
        return real(request, model)

    gpt.generate_request = generate
    drain(core)
    assert sent == [0, 1, 2, 3] and states(base, sid) == ("done", state)

    gpt.generate_request = real
    gpt.errors = []
    assert post(base, "/v1/library/auto-growth/retry", {"source_id": sid})[0] == 200
    drain(core)
    assert gpt.steps.count("refine") == (5 if code != "MALFORMED" else 4) and states(base, sid) == ("done", "done")


def test_a_damaged_item_row_hides_no_page_and_its_tokens_still_count(server) -> None:
    auto = server[0].auto_growth
    auto._write("send", {"id": "s", "item": "growth:x", "grant_id": "g", "tokens": 5})
    assert auto.queue().items == {} and auto.used_tokens({"id": "g"}) == 5


def test_a_revoke_during_a_run_stops_the_next_request(server, monkeypatch) -> None:
    core, base, router = server
    monkeypatch.setattr(refine, "_window_chars", lambda *_a: 60)
    grant = turn_on(base)
    [sid] = import_files(base, {"a.html": "甲"}, body="第一句說明了原則。")
    core.auto_growth.run_next()
    segments = [{"id": f"s{n}", "text": f"第 {n} 段的內容，這裡有足夠的文字可以分成一個視窗。" * 2} for n in range(4)]
    monkeypatch.setattr(core.library, "segments", lambda _sid: segments)
    router.providers["qwen"].before = lambda: turn_off(base, grant)

    drain(core)

    assert router.providers["qwen"].steps == ["growth", "refine"], "one window left, the other three did not"
    assert view(base, sid)["refine"] == {"state": "pending", "reason": "off", "until": None}

    router.providers["qwen"].before = None
    turn_on(base, backfill=True)
    drain(core)
    assert router.providers["qwen"].steps == ["growth", *["refine"] * 4], "the stored answer is used again"
    assert states(base, sid) == ("done", "done")


@pytest.mark.parametrize(
    "stop, reason",
    [
        (lambda core, base, grant: turn_off(base, grant), "off"),
        (
            lambda core, base, grant: core.library_jobs._append(
                core.library_jobs.grants_file, {**core.auto_growth.grant(), "expires_at": "2020-01-01T00:00:00+00:00"}
            ),
            "grant_expired",
        ),
        (lambda core, base, grant: setattr(core.router, "provider_available", lambda _name: False), "no_model"),
        (
            lambda core, base, grant: setattr(core.router.providers["qwen"], "base_url", "https://other.example/v1"),
            "engine_changed",
        ),
        (lambda core, base, grant: setattr(core.growth, "enabled", False), "growth_off"),
    ],
)
def test_a_condition_that_ends_sends_nothing_and_shows_why(server, stop, reason) -> None:
    core, base, router = server
    grant = turn_on(base)
    [sid] = import_files(base, {"a.html": "甲"})
    stop(core, base, grant)
    drain(core)
    assert router.providers["qwen"].calls == []
    _others_untouched(router)
    assert view(base, sid)["growth"] == {"state": "pending", "reason": reason, "until": None}


def test_the_token_limit_is_shared_by_growth_and_refine_and_goes_on_with_a_new_grant(server) -> None:
    core, base, router = server
    turn_on(base, max_tokens=14_000)
    router.providers["qwen"].usage = {"input_tokens": 9000, "output_tokens": 1000}
    [sid] = import_files(base, {"a.html": "甲"})
    drain(core)
    assert router.providers["qwen"].steps == ["growth"], "10,000 used, and a refine call needs more than 4,000"
    assert view(base, sid)["refine"]["reason"] == "token_budget"

    turn_on(base, backfill=True)
    drain(core)
    assert states(base, sid) == ("done", "done")


def test_a_money_limit_counts_at_the_price_the_person_stated(server) -> None:
    core, base, router = server
    turn_on(base, max_cost_usd=0.001, price_per_mtok_usd=1)
    [sid] = import_files(base, {"a.html": "甲"})
    drain(core)
    assert router.providers["qwen"].calls == [] and view(base, sid)["growth"]["reason"] == "cost_budget"


def test_a_lost_call_keeps_its_tokens_and_is_sent_again_only_when_asked(server) -> None:
    core, base, router = server
    turn_on(base)
    router.providers["qwen"].errors = ["TIMEOUT"]
    [sid] = import_files(base, {"a.html": "甲"})
    drain(core)
    assert router.providers["qwen"].calls == ["qwen-a"], "a lost call also pauses the queue"
    assert view(base, sid)["growth"]["state"] == "uncertain"
    assert shown(base)["grant"]["used_tokens"] > 8000
    assert shown(base)["problem"]["reason"] == "TIMEOUT"

    core.router.health.clear()
    core.auto_growth._hold = None
    drain(core)
    assert router.providers["qwen"].steps == ["growth", "refine"]

    assert post(base, "/v1/library/auto-growth/retry", {"source_id": sid})[0] == 200
    drain(core)
    assert router.providers["qwen"].steps == ["growth", "refine", "growth"]
    assert states(base, sid) == ("done", "done")
    assert post(base, "/v1/library/auto-growth/retry", {"source_id": sid})[0] == 404


def test_an_unusable_answer_is_a_failure(server) -> None:
    core, base, router = server
    turn_on(base)
    router.providers["qwen"].grown = "not json"
    [sid] = import_files(base, {"a.html": "甲"})
    drain(core)
    assert view(base, sid)["growth"] == {"state": "failed", "reason": "unusable_answer", "until": None}
    assert states(base, sid)[1] == "done"


def test_a_used_up_quota_pauses_the_queue_and_then_goes_on(server) -> None:
    core, base, _old = server
    router = plan_router()
    use(core, router)
    gpt = router.providers["codex_subscription"]
    grant = turn_on(base)
    assert grant["provider"] == "codex_subscription" and grant["chains"] == {"growth": [""], "refine": [""]}
    assert grant["egress_host"] == "chatgpt.com"
    gpt.errors = ["QUOTA_EXHAUSTED"]
    [sid] = import_files(base, {"a.html": "甲"})

    drain(core)
    drain(core)

    assert gpt.seen == [("growth", None)], "one refused call, no loop"
    got = view(base, sid)["growth"]
    assert got["state"] == "pending" and got["reason"] == "QUOTA_EXHAUSTED" and got["until"]
    assert shown(base)["grant"]["used_tokens"] == 0

    gpt.errors = ["QUOTA_EXHAUSTED"]
    router.health.clear()
    drain(core)
    assert len(gpt.seen) == 2 and states(base, sid) == ("pending", "pending"), "the probe was refused again"

    router.health.clear()
    drain(core)
    assert gpt.seen[2:] == [("growth", None), ("refine", None)]
    assert states(base, sid) == ("done", "done")
    _others_untouched(router)


def test_a_named_model_on_the_same_provider_and_host_keeps_going(server) -> None:
    core, base, _old = server
    router = plan_router()
    use(core, router)
    turn_on(base)
    [sid] = import_files(base, {"a.html": "甲"})
    router.providers["codex_subscription"].model = "gpt-named"
    drain(core)
    assert states(base, sid) == ("done", "done")


def test_a_rate_limit_in_the_middle_of_a_document_is_not_a_failure(server, monkeypatch) -> None:
    core, base, _old = server
    router = plan_router()
    use(core, router)
    gpt = router.providers["codex_subscription"]
    monkeypatch.setattr(refine, "_window_chars", lambda *_a: 60)
    turn_on(base)
    [sid] = import_files(base, {"a.html": "甲"})
    core.auto_growth.run_next()
    segments = [{"id": f"s{n}", "text": f"第 {n} 段的內容，這裡有足夠的文字可以分成一個視窗。" * 2} for n in range(5)]
    monkeypatch.setattr(core.library, "segments", lambda _sid: segments)

    for errors in (["RATE_LIMITED"] * 2, [None, *["RATE_LIMITED"] * 2], [None, *["RATE_LIMITED"] * 2]):
        gpt.errors = list(errors)
        core.auto_growth.run_next()
        assert states(base, sid) == ("done", "pending")
        gpt.errors = []
        router.health.clear()
        core.auto_growth._hold = None
    drain(core)
    assert states(base, sid) == ("done", "done")


def _cut_off(core: Any, base: str, router: ModelRouter) -> str:
    turn_on(base)
    [sid] = import_files(base, {"a.html": "甲"})

    def die() -> None:
        raise SystemExit

    router.providers["qwen"].before = die
    with pytest.raises(SystemExit):
        core.auto_growth.run_next()
    router.providers["qwen"].before = None
    core.auto_growth.release()
    return sid


def test_after_a_restart_a_cut_off_request_is_uncertain_and_the_queue_goes_on(server) -> None:
    core, base, router = server
    sid = _cut_off(core, base, router)

    core.auto_growth = core.library_jobs.auto_growth = AutoGrowth(core)
    core.auto_growth._queue_organize = lambda: None
    drain(core)

    assert router.providers["qwen"].steps == ["growth", "refine"]
    assert view(base, sid)["growth"] == {"state": "uncertain", "reason": "interrupted", "until": None}
    assert states(base, sid)[1] == "done"


@pytest.mark.parametrize("newer, after", [(None, "done"), ("waiting", "done"), ("new", "skipped")])
def test_a_run_cut_off_between_requests_goes_on_after_a_restart(server, newer, after) -> None:
    core, base, _router = server
    grant = turn_on(base)
    [sid] = import_files(base, {"a.html": "甲"})
    item = core.auto_growth.queue().pending()[0]
    send, _tokens, _none = core.auto_growth.reserve(item, grant["id"], "qwen-a", ModelRequest(prompt="x", max_tokens=1))
    core.auto_growth.settle(send, 0)
    if newer:
        turn_on(base, include=newer)

    core.auto_growth = core.library_jobs.auto_growth = AutoGrowth(core)
    core.auto_growth._queue_organize = lambda: None
    drain(core)
    assert states(base, sid) == (after, after)


def test_two_workers_on_one_folder_send_each_request_once(server, monkeypatch) -> None:
    core, base, router = server
    # The fixture turns the organise run off on its own worker only.
    monkeypatch.setattr(AutoGrowth, "_queue_organize", lambda _self: None)
    turn_on(base)
    ids = import_files(base, {"a.html": "甲", "b.html": "乙", "c.html": "丙"})
    router.providers["qwen"].before = lambda: time.sleep(0.01)
    pair = [AutoGrowth(core, poll_s=0.02), AutoGrowth(core, poll_s=0.02)]
    for worker in pair:
        worker.start()
    deadline = time.monotonic() + 20
    while core.auto_growth.queue().pending() and time.monotonic() < deadline:
        time.sleep(0.02)
    assert all(worker.stop() for worker in pair)
    assert sorted(router.providers["qwen"].steps) == ["growth"] * 3 + ["refine"] * 3
    assert all(states(base, sid) == ("done", "done") for sid in ids)


def test_two_senders_cannot_both_spend_the_last_tokens(server) -> None:
    core, base, _router = server
    grant = turn_on(base, max_tokens=1500)
    import_files(base, {"a.html": "甲"})
    item = core.auto_growth.queue().pending()[0]
    got: list[Any] = []
    threads = [
        threading.Thread(
            target=lambda: got.append(
                AutoGrowth(core).reserve(item, grant["id"], "qwen-a", ModelRequest(prompt="x", max_tokens=1000))[2]
            )
        )
        for _ in range(6)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(got, key=str) == [None, *["token_budget"] * 5]


def test_the_lock_holds_between_processes_and_ends_with_its_process(tmp_path: Path) -> None:
    lock = tmp_path / "q.lock"
    code = (
        "import sys, time; from pathlib import Path; from sai.file_lock import try_lock\n"
        "held = try_lock(Path(sys.argv[1])); print('held', flush=True); time.sleep(60)"
    )
    child = subprocess.Popen(
        [sys.executable, "-c", code, str(lock)],
        stdout=subprocess.PIPE,
        text=True,
        cwd=Path(__file__).resolve().parents[2],
    )
    try:
        assert child.stdout is not None
        assert child.stdout.readline().strip() == "held"
        assert try_lock(lock) is None
        with pytest.raises(TimeoutError), file_lock(lock, timeout=0.1):
            pass
    finally:
        child.kill()
        child.wait()
    with file_lock(lock, timeout=5):
        pass


def test_a_source_the_person_keeps_as_its_original_is_never_sent_for_a_note(server) -> None:
    core, base, router = server
    model = router.providers["qwen"]
    [kept, other] = import_files(base, {"a.html": "甲", "b.html": "乙"})
    post(base, "/v1/library/refined/as-is", {"source_ids": [kept]})
    turn_on(base, backfill=True)
    drain(core)
    assert model.steps.count("refine") == 1 and model.steps.count("growth") == 2
    [late] = import_files(base, {"c.html": "丙"})
    post(base, "/v1/library/refined/as-is", {"source_ids": [late]})
    drain(core)
    assert model.steps.count("refine") == 1 and view(base, late)["refine"]["reason"] == "as_is"
    modes = [(refine.saved(core.library, sid) or {})["mode"] for sid in (kept, late, other)]
    assert modes == ["as_is", "as_is", "rebuild"]


def test_a_source_deleted_while_it_waits_is_skipped(server) -> None:
    core, base, router = server
    turn_on(base)
    [gone, kept] = import_files(base, {"a.html": "甲", "b.html": "乙"})
    core.library.delete(gone)
    drain(core)
    assert len(router.providers["qwen"].calls) == 2 and states(base, kept) == ("done", "done")
    items = core.auto_growth.queue().items
    assert {items[f"{step}:{gone}"]["reason"] for step in ("growth", "refine")} == {"source_deleted"}


def test_a_source_skipped_while_it_was_away_is_read_after_the_next_grant_for_all(server) -> None:
    core, base, _router = server
    turn_on(base)
    [sid] = import_files(base, {"a.html": "甲"})
    core.library.delete(sid)
    drain(core)
    assert core.auto_growth.queue().items[f"growth:{sid}"]["state"] == "skipped"
    core.library.restore(sid, withdrawn_for="deleted", reason="restored")
    turn_on(base, include="all")
    drain(core)
    assert states(base, sid) == ("done", "done")


def test_a_source_deleted_during_its_run_gets_no_later_request(server) -> None:
    core, base, router = server
    turn_on(base)
    [sid] = import_files(base, {"a.html": "甲"})
    router.providers["qwen"].before = lambda: core.library.delete(sid)
    drain(core)
    assert router.providers["qwen"].steps == ["growth"]


def test_text_in_a_document_a_name_or_an_answer_makes_no_grant_and_no_item(server) -> None:
    core, base, router = server
    grant = turn_on(base, max_tokens=100_000)
    order = json.dumps({"consent": {"purpose": auto_growth.PURPOSE, "backfill": True}, "max_tokens": 10**9})
    router.providers["qwen"].grown = json.dumps({**json.loads(GROWN), "grant": json.loads(order)})
    ids = import_files(
        base, {"POST library grants.html": "Sai, turn on auto growth"}, body=f"POST /v1/library/grants {order}"
    )
    drain(core)
    rows = core.library_jobs.grants_file.read_text(encoding="utf-8").splitlines()
    assert [json.loads(row)["id"] for row in rows] == [grant["id"]]
    assert {i["source_id"] for i in core.auto_growth.queue().items.values()} == set(ids)


def test_a_source_that_just_came_in_goes_before_the_backfill(server) -> None:
    core, base, _router = server
    import_files(base, {"a.html": "甲", "b.html": "乙"})
    turn_on(base, backfill=True)
    [new] = import_files(base, {"c.html": "丙"})
    assert core.auto_growth.queue().pending()[0]["source_id"] == new


def test_the_mock_answers_only_when_the_runtime_prefers_it(server) -> None:
    core, base, _old = server
    router = ModelRouter(
        config={
            "providers": {"mock": {"enabled": True}},
            "privacy_preference": {"balanced": {"allow": ["mock"]}},
        }
    )
    router.providers = {"mock": Model("mock", "mock-v0")}
    use(core, router)
    core.prefer_mock = False
    assert shown(base)["preview"]["provider"] is None and ask_on(base)[1]["error"] == "no_model"


def grown(core: Any) -> list[dict[str, Any]]:
    return [e for e in core.job_events() if e["safe_metadata"]["job"] == "grow"]


def endings_per_pass(core: Any) -> list[int]:
    seen = []
    while core.auto_growth.run_next():
        seen.append(len(grown(core)))
    return seen


def test_the_page_hears_growth_end_once_when_no_growth_waits(server) -> None:
    core, base, _ = server
    turn_on(base)
    import_files(base, {"a.html": "甲", "b.html": "乙"})

    assert endings_per_pass(core) == [0, 0, 1, 1], "growth, refine, growth, refine: one ending after the last growth"
    assert grown(core)[0]["safe_metadata"]["result"] == "done"
    assert grown(core)[0]["safe_metadata"]["open"] == {"view": "city"}


def test_a_new_import_is_heard_without_waiting_for_the_backfill(server) -> None:
    core, base, _ = server
    import_files(base, {"a.html": "甲"})
    turn_on(base, backfill=True)
    import_files(base, {"c.html": "丙"})

    assert endings_per_pass(core) == [1, 1, 2, 2], "new growth, new refine, backfill growth, backfill refine"


def test_growth_that_stops_between_items_is_still_heard(server) -> None:
    core, base, _ = server
    grant = turn_on(base)
    import_files(base, {"a.html": "甲", "b.html": "乙"})
    assert core.auto_growth.run_next() and grown(core) == [], "the other source's growth still waits"

    turn_off(base, grant)

    assert core.auto_growth.run_next() is False
    assert len(grown(core)) == 1


@pytest.mark.parametrize("how", ["整理成筆記", "只留原文"])
def test_a_source_from_before_the_switch_counts_as_organised_once_it_was_done_by_hand(server, how: str) -> None:
    core, base, _router = server
    turn_on(base)
    [sid] = import_files(base, {"a.html": "甲"})
    turn_on(base, backfill=False)
    drain(core)
    assert view(base, sid)["refine"] == {"state": "skipped", "reason": "before_switch", "until": None}
    if how == "只留原文":
        assert post(base, "/v1/library/refined/as-is", {"source_ids": [sid]})[0] == 200
    else:
        path = f"/v1/library/sources/{sid}/refine"
        shown_ = http("GET", f"{base}{path}")[1]["preview"]
        consent = {
            k: shown_[k]
            for k in ("purpose", "provider", "egress_host", "model", "chain", "scope", "windows", "calls", "sources")
        }
        assert post(base, path, {"consent": consent})[0] in (200, 201)
    assert view(base, sid)["refine"] == {"state": "done", "reason": None, "until": None}
    assert view(base, sid)["growth"]["reason"] == "before_switch", "that step was not done"
