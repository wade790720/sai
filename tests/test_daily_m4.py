"""SAI-V4-PRODUCTION-M4 (ADR-065): Daily Sync, evening review, year of activity."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from sai.runtime import daily as daily_mod
from sai.runtime import learning
from sai.runtime.core import SaiCore
from sai.runtime.daily import DailyStore
from sai.runtime.excerpts import Excerpt, ExcerptStore
from sai.runtime.outcome import OutcomeStore
from sai.runtime.personal_context import PersonalContextStore
from tests.test_excerpts_m2 import _call
from tests.test_reset_context_workspace import _serve

WS = "workspace.local-default"
DAY = "2026-10-21"
ANCHOR = {"kind": "chat", "thread_id": "thr_x", "message_id": "msg_x", "start": 0, "end": 4, "quote_hash": "h"}


def _core(tmp_path: Path, ws: str = WS) -> SaiCore:
    return SaiCore(prefer_mock=True, development_mode=True, workspace_id=ws,
                   personal_context=PersonalContextStore(persist=True, persist_dir=tmp_path / "context"),
                   outcomes=OutcomeStore(persist=True, persist_dir=tmp_path / "outcomes"),
                   excerpts=ExcerptStore(persist=True, persist_dir=tmp_path / "highlights"),
                   daily=DailyStore(persist=True, persist_dir=tmp_path / "daily"))


def _project(core: SaiCore, title: str = "Studio launch") -> str:
    return core.personal_context.create(category="PROJECT", title=title, content="ship the site",
                                        workspace_id=core.workspace_id).id


def _apply_highlight(core: SaiCore, intent: str = "APPLY") -> str:
    return core.excerpts.create(workspace_id=core.workspace_id, quote="keep six months of runway",
                                note="check runway before hiring", intent=intent, anchor=ANCHOR,
                                quote_origin="USER_TEXT", filing={"concept_ref": None, "status": None,
                                                                  "origin": None}, link_ids=[]).id


def _confirm(base: str, day: str, ref: str, rev: int = 0, kind: str = "PROJECT") -> tuple[int, dict]:
    return _call("PUT", f"{base}/v1/daily/{day}", {"status": "CONFIRMED", "expected_revision": rev,
                                                   "items": [{"text": "do it", "source": {"kind": kind, "ref": ref}}]})


@pytest.fixture
def served(monkeypatch, tmp_path):
    core = _core(tmp_path)
    httpd, base = _serve(monkeypatch, core)
    yield core, base
    httpd.shutdown()


def test_draft_is_empty_without_sources_and_writes_nothing(served, tmp_path):
    core, base = served
    _apply_highlight(core, intent="INSIGHT")  # not APPLY: not a source
    status, body = _call("POST", f"{base}/v1/daily/{DAY}/draft", {})
    assert status == 200 and body == {"ok": True, "plan": None, "reason": "NO_SOURCES"}
    assert not (tmp_path / "daily" / "plans.jsonl").exists()


def test_draft_from_project_and_apply_highlight(served, tmp_path):
    core, base = served
    pid = _project(core)
    eid = _apply_highlight(core)
    # an unconfirmed inference is not a source
    core.personal_context.create(category="PROJECT", title="guess", content="x", origin="INFERRED",
                                 workspace_id=WS)
    status, body = _call("POST", f"{base}/v1/daily/{DAY}/draft")
    assert status == 200, body
    items = body["plan"]["items"]
    assert {(i["source"]["kind"], i["source"]["ref"]) for i in items} == {("PROJECT", pid), ("EXCERPT", eid)}
    assert all(i["text"] and i["why"] for i in items)
    assert not (tmp_path / "daily" / "plans.jsonl").exists()
    assert _call("GET", f"{base}/v1/daily/{DAY}")[1] == {"ok": True, "plan": None, "review": None}


def test_confirm_patch_rest_and_revisions(served):
    core, base = served
    pid = _project(core)
    status, body = _confirm(base, DAY, pid)
    assert status == 200, body
    plan = body["plan"]
    assert plan["status"] == "CONFIRMED" and plan["revision"] == 1 and plan["items"][0]["done"] is False
    item_id = plan["items"][0]["id"]

    assert _confirm(base, DAY, pid, rev=0)[0] == 409  # stale
    status, body = _call("PATCH", f"{base}/v1/daily/{DAY}/items/{item_id}", {"done": True, "expected_revision": 1})
    assert status == 200 and body["plan"]["items"][0]["done"] is True and body["plan"]["revision"] == 2
    status, body = _call("PATCH", f"{base}/v1/daily/{DAY}/items/{item_id}", {"done": False, "expected_revision": 1})
    assert status == 409 and body["current_revision"] == 2
    assert _call("PATCH", f"{base}/v1/daily/{DAY}/items/itm_00000000", {"done": True, "expected_revision": 2})[0] == 404

    # re-confirming with the same item id keeps its done flag
    status, body = _call("PUT", f"{base}/v1/daily/{DAY}", {"status": "CONFIRMED", "expected_revision": 2, "items": [
        {"id": item_id, "text": "renamed", "source": {"kind": "PROJECT", "ref": pid}}]})
    assert status == 200 and body["plan"]["items"][0]["done"] is True

    status, body = _call("PUT", f"{base}/v1/daily/2026-10-24", {"status": "REST", "expected_revision": 0})
    assert status == 200 and body["plan"]["status"] == "REST" and body["plan"]["items"] == []
    assert _call("PUT", f"{base}/v1/daily/2026-10-25", {"status": "CONFIRMED", "expected_revision": 0,
                                                       "items": []})[0] == 400
    assert _call("PUT", f"{base}/v1/daily/2026-10-25", {"status": "REST", "items": []})[1]["error"] == \
        "expected_revision_required"


def test_forged_or_foreign_sources_are_refused(served, tmp_path):
    core, base = served
    assert _confirm(base, DAY, "ctx_doesnotexist")[0] == 400
    assert _confirm(base, DAY, "exc_doesnotexist", kind="EXCERPT")[0] == 400
    goal = core.personal_context.create(category="GOAL", title="g", content="g", workspace_id=WS).id
    assert _confirm(base, DAY, goal)[1]["error"] == "source_not_found"  # not a PROJECT
    foreign = core.personal_context.create(category="PROJECT", title="f", content="f", workspace_id="ws.other").id
    assert _confirm(base, DAY, foreign)[0] == 400
    status, body = _call("PUT", f"{base}/v1/daily/{DAY}", {"status": "CONFIRMED", "expected_revision": 0,
                                                           "items": [{"text": "x", "source": {"kind": "TASK",
                                                                                              "ref": "a"}}] * 1})
    assert status == 400
    assert _call("PUT", f"{base}/v1/daily/{DAY}", {"status": "CONFIRMED", "expected_revision": 0, "items": [
        {"text": "x", "source": {"kind": "PROJECT", "ref": _project(core)}}] * 4})[1]["error"] == "too_many_items"


def test_foreign_workspace_plan_is_not_found(monkeypatch, tmp_path):
    shared = DailyStore(persist=True, persist_dir=tmp_path / "daily")
    mine = _core(tmp_path)
    mine.daily = shared
    pid = _project(mine)
    plan = mine.save_daily_plan(DAY, {"status": "CONFIRMED", "expected_revision": 0,
                                      "items": [{"text": "x", "source": {"kind": "PROJECT", "ref": pid}}]})["plan"]
    other = _core(tmp_path / "o", ws="ws.other")
    other.daily = shared
    httpd, base = _serve(monkeypatch, other)
    try:
        assert _call("GET", f"{base}/v1/daily/{DAY}")[1]["plan"] is None
        status, _ = _call("PATCH", f"{base}/v1/daily/{DAY}/items/{plan['items'][0]['id']}",
                          {"done": True, "expected_revision": 1})
        assert status == 404
    finally:
        httpd.shutdown()


@pytest.mark.parametrize("bad", ["2026-02-30", "2026-13-01", "26-10-21", "2026-1-01", "2026-10-21x",
                                 "%EF%BC%92026-10-21", "20261021"])
def test_bad_dates_are_refused(served, bad):
    _, base = served
    for method, path, body in (("GET", f"/v1/daily/{bad}", None), ("POST", f"/v1/daily/{bad}/draft", {}),
                               ("PUT", f"/v1/daily/{bad}", {"status": "REST", "expected_revision": 0}),
                               ("POST", f"/v1/daily/{bad}/review", {"energy": 3})):
        status, resp = _call(method, f"{base}{path}", body)
        assert status == 400 and resp["error"] == "invalid_date", (method, path, resp)


def test_parse_date_rejects_non_ascii_digits():
    with pytest.raises(daily_mod.DailyError):
        daily_mod.parse_date("２０２６-10-21")


def test_writes_need_allowed_origin(served):
    _, base = served
    status, _ = _call("PUT", f"{base}/v1/daily/{DAY}", {"status": "REST", "expected_revision": 0},
                      origin="https://evil.example")
    assert status == 403


def test_review_records_reflection_outcome_without_run_learning(served, monkeypatch, tmp_path):
    core, base = served

    def boom(**_):
        raise AssertionError("run-based learning must not run for a review")

    monkeypatch.setattr(learning, "generate_learning_from_outcome", boom)
    body = {"done": ["wrote the plan"], "deferred": [], "blocked": "", "learned": "Mornings suit deep work.",
            "energy": 4}
    status, resp = _call("POST", f"{base}/v1/daily/{DAY}/review", body)
    assert status == 200, resp
    review = resp["review"]
    assert review["id"].startswith("drv_") and review["revision"] == 1 and review["outcome_id"]
    out = core.outcomes.get(review["outcome_id"])
    assert (out.origin, out.outcome_type, out.result, out.user_confirmed, out.run_id, out.review_id) == \
        ("DAILY_REVIEW", "REFLECTION", "Mornings suit deep work.", True, "", review["id"])
    assert core.memory.list_by_kind("CASE", workspace_id=WS, limit=100) == []

    # same sentence again: a new revision, no second Outcome
    status, resp = _call("POST", f"{base}/v1/daily/{DAY}/review", {**body, "energy": 5, "expected_revision": 1})
    assert status == 200 and resp["review"]["revision"] == 2 and resp["review"]["outcome_id"] == out.id
    assert core.outcomes.count() == 1
    assert _call("POST", f"{base}/v1/daily/{DAY}/review", {**body, "expected_revision": 1})[0] == 409

    # no learned sentence: no Outcome
    _call("POST", f"{base}/v1/daily/2026-10-22/review", {**body, "learned": ""})
    assert core.outcomes.count() == 1

    # GET /v1/outcomes still lists it; a run lookup never finds it; self-review refuses it
    status, listed = _call("GET", f"{base}/v1/outcomes")
    assert status == 200 and listed["outcomes"][0]["origin"] == "DAILY_REVIEW"
    assert core.outcomes.get_latest_for_run("") is None
    with pytest.raises(ValueError):
        core.run_self_review(outcome_ids=[out.id])

    # reload from disk
    reloaded = OutcomeStore(persist=True, persist_dir=tmp_path / "outcomes").get(out.id)
    assert reloaded.origin == "DAILY_REVIEW" and reloaded.review_id == review["id"]

    status, rows = _call("GET", f"{base}/v1/daily/reviews?limit=5")
    assert status == 200 and [r["date"] for r in rows["reviews"]] == ["2026-10-22", DAY]
    assert _call("GET", f"{base}/v1/daily/reviews?limit=0")[0] == 400


@pytest.mark.parametrize("bad", [{"energy": 0}, {"energy": 6}, {"energy": "3"}, {"energy": True},
                                 {"energy": 3, "done": ["x"] * 11}, {"energy": 3, "learned": "x" * 501},
                                 {"energy": 3, "done": "x"}])
def test_review_bounds(served, bad):
    _, base = served
    assert _call("POST", f"{base}/v1/daily/{DAY}/review", bad)[0] == 400


def test_active_projects_keeps_the_newest_three_within_thirty_days():
    from types import SimpleNamespace as P
    now = "2026-10-24T12:00:00+00:00"
    old = P(id="old", updated_at="2026-09-01T00:00:00+00:00")
    fresh = [P(id=f"p{i}", updated_at=f"2026-10-{10 + i:02d}T00:00:00+00:00") for i in range(5)]
    out = daily_mod.active_projects([old, *fresh], now=now)
    assert [p.id for p in out] == ["p4", "p3", "p2"]
    assert daily_mod.active_projects([old], now=now) == []


def test_old_outcome_rows_load_as_run(tmp_path):
    d = tmp_path / "outcomes"
    d.mkdir()
    (d / "outcomes.jsonl").write_text(json.dumps({"id": "out_old", "run_id": "run_1", "created_at": "2026-01-01",
                                                  "outcome_type": "SUCCESS"}) + "\n", encoding="utf-8")
    rec = OutcomeStore(persist=True, persist_dir=d).get("out_old")
    assert rec.origin == "RUN" and rec.review_id is None
    assert OutcomeStore(persist=True, persist_dir=d).get_latest_for_run("run_1").id == "out_old"


def _reviews(core: SaiCore, base: str, pid: str, days: list[str], energies: list[int]) -> dict:
    resp = {}
    for d, e in zip(days, energies):
        status, body = _confirm(base, d, pid)
        assert status == 200, body
        resp = _call("POST", f"{base}/v1/daily/{d}/review", {"energy": e})[1]
        assert resp["ok"], resp
    return resp


def test_inferences_after_four_reviews_respect_the_person(served):
    core, base = served
    pid = _project(core)
    # Mon, Tue, Wed 2026-10-19..21
    resp = _reviews(core, base, pid, ["2026-10-19", "2026-10-20", "2026-10-21"], [2, 5, 3])
    assert resp["inferences"] == []
    resp = _reviews(core, base, pid, ["2026-10-26"], [4])  # 4th review, Monday
    inf = {i["metadata"]["inference_key"]: i for i in resp["inferences"]}
    assert set(inf) == {"daily.plan_follow_through", "daily.energy_by_weekday"} and len(resp["inferences"]) <= 2
    follow = inf["daily.plan_follow_through"]
    assert (follow["origin"], follow["lifecycle"], follow["category"]) == ("INFERRED", "CANDIDATE", "PROFILE")
    assert follow["metadata"]["counts"] == {"days": 4, "planned": 4, "finished": 0}
    assert "4" in follow["content"] and len(follow["metadata"]["sources"]) == 4
    energy = inf["daily.energy_by_weekday"]
    assert energy["metadata"]["counts"]["weekday"] == 1 and "星期二" in energy["content"]

    # Sai refreshes its own untouched item in place (same id)
    item_id = core.daily.get_plan(WS, "2026-10-19").items[0]["id"]
    _call("PATCH", f"{base}/v1/daily/2026-10-19/items/{item_id}", {"done": True, "expected_revision": 1})
    resp = _reviews(core, base, pid, ["2026-10-27"], [1])
    again = {i["metadata"]["inference_key"]: i for i in resp["inferences"]}
    assert again["daily.plan_follow_through"]["id"] == follow["id"]
    assert again["daily.plan_follow_through"]["metadata"]["counts"]["finished"] == 1
    energy = again["daily.energy_by_weekday"]

    # the person edits one and confirms the other: neither is overwritten later
    status, edited = _call("PATCH", f"{base}/v1/context/{follow['id']}", {"content": "I finish what I plan."})
    assert status == 200
    assert _call("PATCH", f"{base}/v1/context/{energy['id']}", {"confirm": True})[0] == 200
    _reviews(core, base, pid, ["2026-10-28"], [5])
    assert core.personal_context.get(edited["item"]["id"]).content == "I finish what I plan."
    assert core.personal_context.get(energy["id"]).content == energy["content"]
    assert len([i for i in core.personal_context.list_active(workspace_id=WS)
                if i.metadata.get("inference_key")]) == 2

    # deletable through the existing route, and not written again afterwards
    assert _call("DELETE", f"{base}/v1/context/{energy['id']}")[0] == 200
    _reviews(core, base, pid, ["2026-10-29"], [3])
    assert not [i for i in core.personal_context.list_active(workspace_id=WS)
                if i.metadata.get("inference_key") == "daily.energy_by_weekday"]
    # re-saving a review with unchanged counts never reports the deleted observation
    resp = _call("POST", f"{base}/v1/daily/2026-10-29/review", {"energy": 3, "blocked": "meetings"})[1]
    assert "daily.energy_by_weekday" not in {i["metadata"]["inference_key"] for i in resp["inferences"]}


def test_activity_counts_and_tz_shift(served, tmp_path):
    core, base = served
    plans = [daily_mod.Plan(id="pln_a", workspace_id=WS, date="2026-10-20", items=[], status="REST"),
             daily_mod.Plan(id="pln_b", workspace_id=WS, date="2026-10-21", items=[], status="CONFIRMED")]
    reviews = [daily_mod.Review(id="drv_a", workspace_id=WS, date="2026-10-21", done=[], deferred=[], blocked="",
                                learned="", energy=3)]
    times = ["2026-10-21T20:00:00+00:00", "2026-10-21T10:00:00+00:00"]
    rows = daily_mod.activity(today=date(2026, 10, 22), days=3, offset_minutes=480, plans=plans, reviews=reviews,
                              capture_times=times)
    assert rows == [
        {"date": "2026-10-20", "captures": 0, "plan_confirmed": False, "reviewed": False, "rest": True},
        {"date": "2026-10-21", "captures": 1, "plan_confirmed": True, "reviewed": True, "rest": False},
        {"date": "2026-10-22", "captures": 1, "plan_confirmed": False, "reviewed": False, "rest": False},
    ]
    utc = daily_mod.activity(today=date(2026, 10, 22), days=3, offset_minutes=0, plans=[], reviews=[],
                             capture_times=times)
    assert [r["captures"] for r in utc] == [0, 2, 0]

    _apply_highlight(core)
    status, body = _call("GET", f"{base}/v1/activity/year")
    assert status == 200 and len(body["days"]) == 371 and sum(d["captures"] for d in body["days"]) == 1
    today = (datetime.now(timezone.utc) + timedelta(minutes=-300)).date().isoformat()
    status, body = _call("GET", f"{base}/v1/activity/year?days=7&tz_offset_minutes=-300")
    assert status == 200 and body["days"][-1]["date"] == today and len(body["days"]) == 7
    for q in ("days=0", "days=401", "days=x", "tz_offset_minutes=841", "tz_offset_minutes=-841",
              "tz_offset_minutes=1.5"):
        assert _call("GET", f"{base}/v1/activity/year?{q}")[0] == 400, q


def test_malformed_jsonl_is_skipped(tmp_path):
    d = tmp_path / "daily"
    d.mkdir()
    good = daily_mod.Plan(id="pln_ok", workspace_id=WS, date=DAY, items=[], status="REST").to_dict()
    (d / "plans.jsonl").write_text("\n".join([
        "{not json", json.dumps({**good, "date": "2026-02-30"}), json.dumps({**good, "status": "MAYBE"}),
        json.dumps({**good, "items": "x"}), json.dumps(good)]) + "\n", encoding="utf-8")
    (d / "reviews.jsonl").write_text(json.dumps({"id": "drv_x", "workspace_id": WS, "date": DAY, "done": [],
                                                 "deferred": [], "blocked": "", "learned": "",
                                                 "energy": 9}) + "\n", encoding="utf-8")
    store = DailyStore(persist=True, persist_dir=d)
    assert store.get_plan(WS, DAY).id == "pln_ok" and store.get_review(WS, DAY) is None
    assert store.stats()["skipped_lines"] == 5 and store.stats()["degraded"] is True
