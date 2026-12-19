from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from sai.changes import ChangeLogStore
from sai.models.schema import ModelResponse
from sai.runtime.core import SaiCore
from sai.runtime.weekly import WeeklyStore
from tests.test_excerpts_m2 import _call
from tests.test_reset_context_workspace import _serve
from tests.test_sync_call import returns_in_time, stuck_model


class Router:
    def __init__(self, text="", status="ok", mock=False, boom=False):
        self.text, self.status, self.mock, self.boom, self.calls = text, status, mock, boom, 0

    def generate_request(self, request, **_kw):
        self.calls += 1
        if self.boom:
            raise RuntimeError("provider down")
        return ModelResponse(text=self.text, provider="fake", model="m1", mock=self.mock, status=self.status)


@pytest.fixture
def api(monkeypatch):
    core = SaiCore(prefer_mock=True, development_mode=True)
    core.router = Router()
    core.prefer_mock = False
    httpd, base = _serve(monkeypatch, core)
    yield core, base
    httpd.shutdown()


def _change(core, at, summary="Imported: note", kind="source_imported", tenant=None):
    return ChangeLogStore().append({"id": f"chg_{at}", "tenant_id": tenant or core.workspace_id, "version": 1, "at": at,
                                    "kind": kind, "subject_kind": "source", "subject_id": "s", "summary": summary, "refs": []})


def _get(base, week="2026-11-04", offset=0):
    return _call("GET", f"{base}/v1/reviews/weekly?week={week}&tz_offset_minutes={offset}")[1]


def test_the_week_uses_the_person_local_boundaries(api):
    core, base = api
    _change(core, "2026-11-08T17:00:00+00:00")
    _change(core, "2026-11-01T17:00:00+00:00")
    assert _get(base, offset=0)["numbers"]["changes"] == 1
    taipei = _get(base, offset=480)
    assert taipei["week"] == {"start": "2026-11-02", "end": "2026-11-08"}
    assert [e["id"] for e in taipei["evidence"]] == ["chg_2026-11-01T17:00:00+00:00"]


def test_numbers_come_from_the_records_and_other_tenants_are_ignored(api):
    core, base = api
    ws = core.workspace_id
    _change(core, "2026-11-03T10:00:00+00:00")
    _change(core, "2026-11-04T10:00:00+00:00", tenant="workspace.someone-else")
    core.daily.save_review(ws, "2026-11-03", {"done": ["a", "b"], "deferred": [], "blocked": "", "learned": "slow is fine",
                                              "energy": 3}, expected_revision=None, record_learned=lambda *_: "out_1")
    core.daily.save_recall(ws, "2026-11-04", "exc_1", "USED")
    view = _get(base)
    assert view["numbers"] | {"changes_by_kind": None} == {
        "changes": 1, "changes_by_kind": None, "reviews": 1, "plans_confirmed": 0, "plan_items": 0,
        "plan_items_done": 0, "recall_answers": 1, "observations": 0, "empty": False}
    texts = " ".join(e["text"] for e in view["evidence"])
    assert "學到：slow is fine" in texts and "用上了" in texts
    assert view["summary"] is None
    change = next(e for e in view["evidence"] if e["kind"] == "change")
    assert change["change_kind"] == "source_imported" and change["subject_id"] == "s"
    assert view["numbers"]["changes"] == 1


def test_a_quiet_week_is_empty_and_never_calls_the_model(api):
    core, base = api
    _change(core, "2026-10-20T10:00:00+00:00")
    assert _get(base)["numbers"]["empty"] is True
    status, body = _call("POST", f"{base}/v1/reviews/weekly", {"week": "2026-11-04"})
    assert (status, body["error"]) == (409, "week_empty")
    assert core.router.calls == 0


def test_summary_keeps_only_cited_sentences_stores_once_and_goes_stale(api):
    core, base = api
    _change(core, "2026-11-03T10:00:00+00:00", summary="Imported: 睡眠筆記")
    core.router.text = "這週匯入了一份睡眠筆記。[E1]你一定很用功。這週沒有出現的事。[E9]"
    status, body = _call("POST", f"{base}/v1/reviews/weekly", {"week": "2026-11-04"})
    assert status == 200
    assert body["summary"]["sentences"] == [{"text": "這週匯入了一份睡眠筆記。", "cites": ["chg_2026-11-03T10:00:00+00:00"]}]
    assert body["summary"]["stale"] is False
    assert _call("POST", f"{base}/v1/reviews/weekly", {"week": "2026-11-04"})[0] == 200
    assert core.router.calls == 1
    row = json.loads(WeeklyStore().path.read_text("utf-8").splitlines()[0])
    assert (row["version"], row["tenant_id"], row["week"]) == (1, core.workspace_id, "2026-11-02")
    _change(core, "2026-11-05T10:00:00+00:00", summary="New concept")
    assert _get(base)["summary"]["stale"] is True


@pytest.mark.parametrize("router,code,status", [
    (Router(boom=True), "model_failed", 502),
    (Router(status="error"), "model_failed", 502),
    (Router(text="這句是回聲。[E1]", mock=True), "no_model_available", 503),
    (Router(text="沒有依據的一句話。"), "no_usable_summary", 422),
])
def test_a_failed_summary_leaves_the_numbers(api, router, code, status):
    core, base = api
    _change(core, "2026-11-03T10:00:00+00:00")
    core.router = router
    got, body = _call("POST", f"{base}/v1/reviews/weekly", {"week": "2026-11-04"})
    assert (got, body["error"]) == (status, code)
    view = _get(base)
    assert view["numbers"]["changes"] == 1 and view["summary"] is None


def test_bad_input_is_rejected(api):
    _, base = api
    assert _call("GET", f"{base}/v1/reviews/weekly?week=yesterday")[0] == 400
    assert _call("GET", f"{base}/v1/reviews/weekly?tz_offset_minutes=9999")[0] == 400
    assert _call("POST", f"{base}/v1/reviews/weekly", {"tz_offset_minutes": "x"})[0] == 400
    assert _call("GET", f"{base}/v1/reviews/weekly")[0] == 200


def test_a_heavy_week_counts_every_change_but_sends_only_the_newest_evidence(api):
    core, base = api
    for n in range(60):
        _change(core, f"2026-11-03T10:{n:02d}:00+00:00")
    view = _get(base)
    assert view["numbers"]["changes"] == 60
    assert len(view["evidence"]) == 40 and view["evidence"][-1]["at"].endswith("10:59:00+00:00")


def test_personal_context_titles_never_reach_the_model_or_the_response(api):
    core, base = api
    _change(core, "2026-11-03T10:00:00+00:00", summary="Deleted HEALTH: 我的祕密病名", kind="personal_context_changed")
    _change(core, "2026-11-04T10:00:00+00:00", summary="Added GOAL: 未確認的推論", kind="personal_context_changed")
    prompts = []
    core.router.generate_request = lambda request, **_kw: (prompts.append(request.prompt), ModelResponse(
        text="這週改過個人脈絡。[E1]", provider="fake", model="m1", status="ok"))[1]
    status, body = _call("POST", f"{base}/v1/reviews/weekly", {"week": "2026-11-04"})
    assert status == 200 and body["numbers"]["changes"] == 2
    assert "祕密" not in prompts[0] and "未確認" not in prompts[0] and "改過個人脈絡" in prompts[0]
    assert "祕密" not in json.dumps(body, ensure_ascii=False) and "未確認" not in json.dumps(body, ensure_ascii=False)


def test_a_sentence_with_a_count_the_evidence_lacks_is_dropped(api):
    core, base = api
    _change(core, "2026-11-03T10:00:00+00:00", summary="Imported: 睡眠筆記")
    core.router.text = "這週匯入了 7 份筆記。[E1]這週共有 1 項變動。[E1]"
    body = _call("POST", f"{base}/v1/reviews/weekly", {"week": "2026-11-04"})[1]
    assert [s["text"] for s in body["summary"]["sentences"]] == ["這週共有 1 項變動。"]


def test_an_edited_day_review_marks_the_summary_stale(api):
    core, base = api
    ws = core.workspace_id
    save = lambda learned, rev: core.daily.save_review(ws, "2026-11-03", {"done": ["a"], "deferred": [], "blocked": "", "learned": learned,
                                                                         "energy": 3}, expected_revision=rev, record_learned=lambda *_: "out_1")
    save("first", None)
    core.router.text = "這週寫了每日回顧。[E1]"
    assert _call("POST", f"{base}/v1/reviews/weekly", {"week": "2026-11-04"})[1]["summary"]["stale"] is False
    rev = core.daily.list_reviews(ws)[0]
    save("second", getattr(rev, "revision", None))
    assert _get(base)["summary"]["stale"] is True


def test_observations_count_only_this_weeks_reviews(api):
    core, base = api
    ws = core.workspace_id
    for d in ("2026-10-26", "2026-10-27", "2026-10-28", "2026-10-29", "2026-11-03"):
        core.daily.save_review(ws, d, {"done": ["a"], "deferred": [], "blocked": "", "learned": "", "energy": 3},
                               expected_revision=None, record_learned=lambda *_: "out_1")
    view = _get(base)
    assert view["numbers"]["reviews"] == 1 and view["numbers"]["observations"] == 0


def test_a_week_at_the_edge_of_the_calendar_is_a_400_not_a_500(api):
    _, base = api
    seen: dict[int, int] = {}
    for week in ("9999-12-30", "0001-01-01"):
        for offset in (-840, 840):
            got = _call("GET", f"{base}/v1/reviews/weekly?week={week}&tz_offset_minutes={offset}")[0]
            assert got in (200, 400), (week, offset, got)
            seen[got] = seen.get(got, 0) + 1
    assert seen.get(400)


def test_two_concurrent_posts_pay_once(api):
    import threading
    import time
    core, base = api
    _change(core, "2026-11-03T10:00:00+00:00")
    slow = core.router.generate_request

    def delayed(request, **kw):
        time.sleep(0.3)
        return slow(request, **kw)
    core.router.generate_request = delayed
    core.router.text = "這週共有 1 項變動。[E1]"
    out = []
    threads = [threading.Thread(target=lambda: out.append(_call("POST", f"{base}/v1/reviews/weekly", {"week": "2026-11-04"})[0])) for _ in range(2)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert out == [200, 200] and core.router.calls == 1


def test_a_foreign_origin_is_refused_on_both_routes(api):
    core, base = api
    _change(core, "2026-11-03T10:00:00+00:00")
    assert _call("GET", f"{base}/v1/reviews/weekly", origin="https://evil.example") == (403, {"ok": False, "error": "forbidden_origin"})
    assert _call("POST", f"{base}/v1/reviews/weekly", {"week": "2026-11-04"}, origin="https://evil.example")[0] == 403
    assert core.router.calls == 0
    assert _get(base)["numbers"]["changes"] == 1


def test_a_rejected_name_never_reaches_the_model_but_an_accepted_one_does(api):
    core, base = api
    for at, kind, sid, name in (("2026-11-03T10:00:00+00:00", "concept_created", "c_zed", "New concept: 被拒的名字"),
                                ("2026-11-04T10:00:00+00:00", "concept_rejected", "c_zed", "Rejected concept: 被拒的名字"),
                                ("2026-11-06T10:00:00+00:00", "concept_created", "c_late", "New concept: 晚到的名字"),
                                ("2026-11-05T10:00:00+00:00", "concept_accepted", "c_ok", "Accepted concept: 採納的名字"),
                                ("2026-11-12T10:00:00+00:00", "concept_rejected", "c_late", "Rejected concept: 晚到的名字")):
        ChangeLogStore().append({"id": f"chg_{at}", "tenant_id": core.workspace_id, "version": 1, "at": at, "kind": kind,
                                 "subject_kind": "concept", "subject_id": sid, "summary": name, "refs": []})
    prompts = []
    core.router.generate_request = lambda request, **_kw: (prompts.append(request.prompt), ModelResponse(
        text="這週有變動。[E1]", provider="fake", model="m1", status="ok"))[1]
    status, body = _call("POST", f"{base}/v1/reviews/weekly", {"week": "2026-11-04"})
    assert status == 200 and "採納的名字" in prompts[0]
    assert "被拒的名字" not in prompts[0] and "晚到的名字" not in prompts[0]
    assert "被拒的名字" not in json.dumps(body, ensure_ascii=False)


def _at(monkeypatch, iso):
    from datetime import datetime

    from sai.runtime import weekly
    monkeypatch.setattr(weekly, "_now", lambda: datetime.fromisoformat(iso))


def _latest(base, offset=0):
    return _get(base, week="2026-11-04", offset=offset)["latest_ended_week"]


def _review(core, day):
    core.daily.save_review(core.workspace_id, day, {"done": ["a"], "deferred": [], "blocked": "", "learned": "", "energy": 3},
                           expected_revision=None, record_learned=lambda *_: "out_1")


def test_latest_ended_week_is_null_without_records_or_with_only_this_week(api, monkeypatch):
    core, base = api
    _at(monkeypatch, "2026-11-11T10:00:00+00:00")
    assert _latest(base) is None
    _change(core, "2026-11-10T10:00:00+00:00")
    assert _latest(base) is None


def test_latest_ended_week_is_last_week_when_it_has_a_record(api, monkeypatch):
    core, base = api
    _at(monkeypatch, "2026-11-11T10:00:00+00:00")
    _change(core, "2026-11-05T10:00:00+00:00")
    assert _latest(base) == "2026-11-02"


def test_an_older_week_counts_when_last_week_is_blank(api, monkeypatch):
    core, base = api
    _at(monkeypatch, "2026-11-18T10:00:00+00:00")
    _review(core, "2026-11-03")
    core.daily.save_recall(core.workspace_id, "2026-11-04", "exc_1", "USED")
    assert _latest(base) == "2026-11-02"


def test_a_record_in_a_later_week_wins_and_other_tenants_are_ignored(api, monkeypatch):
    core, base = api
    _at(monkeypatch, "2026-11-18T10:00:00+00:00")
    _review(core, "2026-11-03")
    _change(core, "2026-11-10T10:00:00+00:00")
    _change(core, "2026-11-12T10:00:00+00:00", tenant="workspace.someone-else")
    assert _latest(base) == "2026-11-09"


def test_sunday_night_in_the_persons_zone_has_not_ended_the_week(api, monkeypatch):
    core, base = api
    _change(core, "2026-11-08T10:00:00+00:00")
    _at(monkeypatch, "2026-11-08T15:00:00+00:00")
    assert _latest(base, offset=480) is None
    _at(monkeypatch, "2026-11-08T16:30:00+00:00")
    assert _latest(base, offset=480) == "2026-11-02"
    assert _latest(base, offset=0) is None


def test_learned_lists_this_weeks_candidates_with_the_same_actions(api):
    _core, base = api
    status, body = _call("POST", f"{base}/v1/growth/candidates", {"canonical_name": "Loss aversion"})
    assert status == 201, body
    view = _call("GET", f"{base}/v1/reviews/weekly?tz_offset_minutes=0")[1]
    titles = [row["title"] for row in view["learned"]]
    assert "Loss aversion" in titles
    row = next(item for item in view["learned"] if item["title"] == "Loss aversion")
    assert row["kind"] == "concept" and row["rejectable"] is True
    assert view["numbers"]["empty"] is False


def test_learned_link_shows_concept_titles_when_growth_stores_payload_ids(api):
    from sai.cognition.capabilities import CognitivePlane
    from sai.cognition.universe import UniverseRef

    core, base = api
    plane = CognitivePlane(
        UniverseRef.for_workspace(core.workspace_id),
        candidates=core.growth.candidates,
        growth=core.growth.growth,
        knowledge=core.growth.knowledge,
        run_id="run_weekly_growth",
    )
    prov = {"origin": "USER_STATEMENT", "run_id": "run_weekly_growth"}
    left = plane.propose_concept(canonical_name="Loss aversion", provenance=prov)
    right = plane.propose_concept(canonical_name="Anchoring", provenance=prov)
    plane.propose_relation(
        source_ref=str(left.payload["id"]),
        target_ref=str(right.payload["id"]),
        relation_type="SUPPORTS",
        provenance=prov,
    )
    view = _call("GET", f"{base}/v1/reviews/weekly?tz_offset_minutes=0")[1]
    links = [row for row in view["learned"] if row["kind"] == "link"]
    assert [row["title"] for row in links] == ["Loss aversion → Anchoring"]


def test_a_stuck_model_is_a_502_at_the_deadline_and_stores_nothing(api, monkeypatch):
    core, base = api
    _change(core, "2026-11-03T10:00:00+00:00")
    with stuck_model(monkeypatch) as stuck:
        core.router = stuck
        got, body = returns_in_time(lambda: _call("POST", f"{base}/v1/reviews/weekly", {"week": "2026-11-04"}))
    assert (got, body["error"]) == (502, "model_failed") and stuck.kwargs[0]["deadline_s"] == 0.2
    assert _get(base)["summary"] is None and WeeklyStore().latest(core.workspace_id, "2026-11-02") is None
