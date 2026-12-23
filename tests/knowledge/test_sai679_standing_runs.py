"""ADR-134 points 2, 5 and 11: refine, organise and a region's essence run under the standing grant without a consent
of their own; with the switch off each keeps its consent for one run.

Synthetic providers on a real router and a real HTTP server. No network, no keys, no paid calls.
"""

from __future__ import annotations

from typing import Any

from sai.jsonl_store import read_jsonl_safe
from sai.knowledge.standing_grant import fold_file
from sai.runtime import refine
from tests.knowledge import test_auto_growth as ag
from tests.knowledge.test_intake_collection import http, post

server = ag.server  # the runtime fixture of test_auto_growth


def _refine(base: str, sid: str, **body: Any) -> tuple[int, dict[str, Any]]:
    return post(base, f"/v1/library/sources/{sid}/refine", body)


def _state(base: str) -> dict[str, Any]:
    status, body = http("GET", f"{base}/v1/library/auto-growth/state")
    assert status == 200
    return body


def test_with_the_switch_on_refine_starts_at_once_on_the_grants_provider_and_counts_its_tokens(server) -> None:
    core, base, router = server
    grant = ag.turn_on(base)
    [sid] = ag.import_files(base, {"a.html": "甲"})
    assert _state(base) == {"ok": True, "on": True, "paused": False, "problem": None, "provider": "qwen"}

    status, doc = _refine(base, sid, standing=True)

    assert status == 200 and doc["status"] == "SUCCEEDED", doc
    assert router.providers["qwen"].steps == ["refine"]
    ag._others_untouched(router)
    assert (refine.saved(core.library, sid) or {}).get("provider") == "qwen"
    assert ag.view(base, sid)["refine"]["state"] == "done"
    assert ag.shown(base)["grant"]["used_tokens"] == 1000
    ag.drain(core)
    assert router.providers["qwen"].steps == ["refine", "growth"], "the queue does not refine it again"
    assert core.library_jobs.get_grant(grant["id"])["revoked_at"] is None


def test_with_the_switch_off_refine_still_asks_for_its_own_consent(server) -> None:
    _core, base, router = server
    [sid] = ag.import_files(base, {"a.html": "甲"})
    assert _state(base)["on"] is False

    assert _refine(base, sid, standing=True) == (409, {"ok": False, "error": "standing_off"})
    assert _refine(base, sid)[1]["error"] == "consent_required"
    assert router.providers["qwen"].calls == []
    preview = http("GET", f"{base}/v1/library/sources/{sid}/refine")[1]["preview"]
    status, doc = _refine(base, sid, consent={k: preview[k] for k in ("purpose", "provider", "chain", "scope")})
    assert status == 200 and doc["status"] == "SUCCEEDED"


def test_a_reached_cap_pauses_and_nothing_asks_per_item(server) -> None:
    _core, base, router = server
    ag.turn_on(base, max_tokens=1000)
    [sid] = ag.import_files(base, {"a.html": "甲"})
    assert _state(base)["paused"] is False

    status, body = _refine(base, sid, standing=True)

    assert status == 409 and body["error"] == "standing_stopped" and body["reason"] == "token_budget"
    shown = _state(base)
    assert shown["paused"] is True and shown["problem"]["reason"] == "token_budget"
    status, body = post(base, "/v1/essence", {"source_ids": [sid], "standing": True})
    assert body["error"] == "standing_stopped" and body["reason"] == "token_budget"
    assert router.providers["qwen"].calls == []
    assert ag.shown(base)["paused_line"] == "自動整理已暫停"


def test_a_lost_request_is_not_sent_again_by_itself(server, monkeypatch) -> None:
    core, base, router = server
    ag.turn_on(base)
    [sid] = ag.import_files(base, {"a.html": "甲"})
    ag.windows(core, monkeypatch, 3)
    router.providers["qwen"].errors = ["TIMEOUT"]

    _refine(base, sid, standing=True)

    assert router.providers["qwen"].calls == ["qwen-a"], "the other windows and the lost one wait for the person"
    assert ag.view(base, sid)["refine"]["state"] == "uncertain"
    assert {"source_id": sid, "step": "refine", "reason": "TIMEOUT"} in ag.shown(base)["uncertain"]


def test_a_regions_essence_goes_to_the_grants_provider_only(server) -> None:
    _core, base, router = server
    [sid] = ag.import_files(base, {"a.html": "甲"})
    assert post(base, "/v1/essence", {"source_ids": [sid], "standing": True})[1]["error"] == "standing_off"
    assert router.providers["qwen"].calls == []

    ag.turn_on(base)
    post(base, "/v1/essence", {"source_ids": [sid], "standing": True})

    assert router.providers["qwen"].calls and set(router.providers["qwen"].calls) <= set(ag.CHAIN)
    ag._others_untouched(router)
    assert ag.shown(base)["grant"]["used_tokens"] > 0


def test_organise_under_the_grant_needs_no_consent_and_counts_the_job_against_the_cap(server) -> None:
    core, base, _router = server
    core.auto_growth._organize_due = False
    ag.import_files(base, {"a.html": "甲", "b.html": "乙"})
    preview = http("GET", f"{base}/v1/library/reorganize/preview")[1]
    asked = {"consent": {"standing": True, "scope": preview["scope"]}, "max_calls": preview["max_calls"]}
    assert post(base, "/v1/library/grants", asked) == (409, {"ok": False, "error": "standing_off"})

    standing = ag.turn_on(base)
    status, body = post(base, "/v1/library/grants", asked)

    assert status == 201, body
    job_grant = body["grant"]
    assert job_grant["provider"] == standing["provider"] and job_grant["purpose"] == "library_reorg"
    (send,) = [r for r in read_jsonl_safe(core.auto_growth.file)[0] if r.get("type") == "send"]
    assert (send["item"], send["grant_id"]) == (f"organize-job:{job_grant['id']}", standing["id"])
    assert ag.shown(base)["grant"]["used_tokens"] == send["tokens"] == job_grant["max_tokens"]
    stale = {"consent": {"standing": True, "scope": "old"}}
    assert post(base, "/v1/library/grants", stale) == (409, {"ok": False, "error": "consent_mismatch"})


def test_organise_over_the_cap_leaves_no_usable_job_grant(server) -> None:
    core, base, _router = server
    ag.import_files(base, {"a.html": "甲"})
    ag.turn_on(base, max_tokens=10)
    preview = http("GET", f"{base}/v1/library/reorganize/preview")[1]
    status, body = post(base, "/v1/library/grants", {"consent": {"standing": True, "scope": preview["scope"]}})
    assert (status, body["error"]) == (409, "token_budget")
    reorg = [g for g in fold_file(core.library_jobs.grants_file).values() if g.get("purpose") == "library_reorg"]
    assert reorg and all(g.get("revoked_at") for g in reorg)


def test_an_essence_the_grants_provider_refuses_goes_to_no_other_provider(server) -> None:
    _core, base, router = server
    ag.turn_on(base)
    [sid] = ag.import_files(base, {"a.html": "甲"})
    router.providers["qwen"].errors = ["RATE_LIMITED"] * 10

    body = post(base, "/v1/essence", {"source_ids": [sid], "standing": True})[1]

    assert body["ok"] is False
    ag._others_untouched(router)


def test_an_empty_essence_under_the_grant_is_asked_of_no_other_model_or_provider(server) -> None:
    _core, base, router = server
    ag.turn_on(base)
    [sid] = ag.import_files(base, {"a.html": "甲"})
    router.providers["qwen"].grown = ""

    body = post(base, "/v1/essence", {"source_ids": [sid], "standing": True})[1]

    assert (body["ok"], body["error"]) == (False, "no_logic")
    assert router.providers["qwen"].calls == [ag.CHAIN[0]]
    ag._others_untouched(router)
    assert ag.shown(base)["grant"]["used_tokens"] == 1000


def _deactivate(core: Any, monkeypatch: Any, sid: str) -> None:
    real = core.library._active_ids
    monkeypatch.setattr(core.library, "_active_ids", lambda: real() - {sid})


def test_essence_under_the_grant_leaves_an_inactive_source_out(server, monkeypatch) -> None:
    core, base, router = server
    ag.turn_on(base)
    off, on = ag.import_files(base, {"a.html": "甲", "b.html": "乙"})
    _deactivate(core, monkeypatch, off)

    body = post(base, "/v1/essence", {"source_ids": [off], "standing": True})[1]
    assert body == {"ok": False, "error": "standing_uncovered", "reason": "source_not_active"}
    assert router.providers["qwen"].calls == []

    sent: list[str] = []
    qwen = router.providers["qwen"]
    real = qwen.generate_request

    def seen(req: Any, model: str | None = None) -> Any:
        sent.append(str(req))
        return real(req, model)

    monkeypatch.setattr(qwen, "generate_request", seen)
    body = post(base, "/v1/essence", {"source_ids": [off, on], "standing": True})[1]
    assert [(row["id"], row["reason"]) for row in body["unread"]] == [(off, "not_active")]
    assert sent and "乙" in " ".join(sent) and "甲" not in " ".join(sent)


def test_organise_under_the_grant_refuses_when_an_inactive_source_is_in_the_run(server, monkeypatch) -> None:
    core, base, _router = server
    core.auto_growth._organize_due = False
    ag.turn_on(base)
    [sid, _other] = ag.import_files(base, {"a.html": "甲", "b.html": "乙"})
    _deactivate(core, monkeypatch, sid)
    preview = http("GET", f"{base}/v1/library/reorganize/preview")[1]
    assert sid in preview["source_ids"]

    asked = {"consent": {"standing": True, "scope": preview["scope"]}}
    assert post(base, "/v1/library/grants", asked) == (409, {"ok": False, "error": "standing_uncovered"})
    assert not [g for g in fold_file(core.library_jobs.grants_file).values() if g.get("purpose") == "library_reorg"]


def test_a_refused_standing_refine_puts_the_queued_item_back_in_line(server) -> None:
    core, base, router = server
    ag.turn_on(base)
    [sid] = ag.import_files(base, {"a.html": "甲"})
    assert core.auto_growth._take_queue()  # the worker thread holds its lock in a running Sai
    router.providers["qwen"].errors = ["RATE_LIMITED"] * 10

    assert _refine(base, sid, standing=True)[0] == 409
    assert core.auto_growth.queue().items[f"refine:{sid}"]["state"] == "pending"

    router.providers["qwen"].errors = []
    core.auto_growth._hold = None
    ag.drain(core)
    assert ag.view(base, sid)["refine"]["state"] == "done"


def test_a_refine_on_a_source_the_grant_does_not_cover_holds_nothing_else(server, monkeypatch) -> None:
    core, base, router = server
    ag.turn_on(base)
    off, on = ag.import_files(base, {"a.html": "甲", "b.html": "乙"})
    _deactivate(core, monkeypatch, off)

    status, body = _refine(base, off, standing=True)

    assert (status, body) == (409, {"ok": False, "error": "standing_uncovered", "reason": "source_not_active"})
    assert router.providers["qwen"].calls == []
    assert core.auto_growth.problem() is None
    ag.drain(core)
    assert ag.states(base, on) == ("done", "done")


def test_revoking_the_standing_grant_stops_the_organise_job_it_gave(server) -> None:
    core, base, _router = server
    core.auto_growth._organize_due = False
    standing = ag.turn_on(base)
    ag.import_files(base, {"a.html": "甲", "b.html": "乙"})
    preview = http("GET", f"{base}/v1/library/reorganize/preview")[1]
    job_grant = post(base, "/v1/library/grants", {"consent": {"standing": True, "scope": preview["scope"]}})[1]["grant"]
    jobs = core.library_jobs
    assert jobs.grant_problem(jobs.get_grant(job_grant["id"])) is None

    ag.turn_off(base, standing)

    assert jobs.grant_problem(jobs.get_grant(job_grant["id"])) == "grant_revoked"


def test_an_essence_whose_outcome_is_unknown_is_recorded_and_not_sent_again(server) -> None:
    core, base, router = server
    ag.turn_on(base)
    [sid] = ag.import_files(base, {"a.html": "甲"})
    router.providers["qwen"].errors = ["TIMEOUT"] * 10

    body = post(base, "/v1/essence", {"source_ids": [sid], "standing": True})[1]

    assert body["error"] == "uncertain"
    assert router.providers["qwen"].calls == ["qwen-a"]
    rows = [i for i in core.auto_growth.queue().items.values() if i["step"] == "essence"]
    assert [(i["state"], i["reason"]) for i in rows] == [("uncertain", "TIMEOUT")]
    assert not [i for i in core.auto_growth.queue().pending() if i["step"] == "essence"], "never queued to send again"
    assert ag.shown(base)["uncertain"] == [], "an essence of named sources has no region to show"
