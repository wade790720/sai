"""Weekly review (sai/runtime/weekly.py): local week, honest numbers, cited summary, no model for a quiet week."""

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
    _change(core, "2026-11-08T17:00:00+00:00")  # Monday 01:00 local in UTC+8: next week
    _change(core, "2026-11-01T17:00:00+00:00")  # Monday 01:00 local in UTC+8: this week
    assert _get(base, offset=0)["numbers"]["changes"] == 1  # in UTC the first is Sunday 11-08 and the second is last week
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
    assert core.router.calls == 1  # same evidence: the stored summary is returned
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
    assert _call("GET", f"{base}/v1/reviews/weekly")[0] == 200  # default: the current local week


def test_a_heavy_week_counts_every_change_but_sends_only_the_newest_evidence(api):
    core, base = api
    for n in range(60):
        _change(core, f"2026-11-03T10:{n:02d}:00+00:00")
    view = _get(base)
    assert view["numbers"]["changes"] == 60
    assert len(view["evidence"]) == 40 and view["evidence"][-1]["at"].endswith("10:59:00+00:00")
