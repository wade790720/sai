"""DAILY-RECALL-001: the evening review asks about one old highlight."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from sai.runtime.core import SaiCore
from sai.runtime.daily import DailyStore
from sai.runtime.excerpts import ExcerptStore
from sai.runtime.outcome import OutcomeStore
from sai.runtime.personal_context import PersonalContextStore
from tests.test_excerpts_m2 import _call
from tests.test_reset_context_workspace import _serve

WS = "workspace.local-default"
DAY = date(2026, 10, 25)
ANCHOR = {"kind": "chat", "thread_id": "thr_x", "message_id": "msg_x", "start": 0, "end": 4, "quote_hash": "h"}
REVIEW = {"done": [], "deferred": [], "blocked": "", "learned": "", "energy": 3}


def _core(tmp_path: Path, ws: str = WS, *, excerpts: ExcerptStore | None = None,
          daily: DailyStore | None = None) -> SaiCore:
    return SaiCore(prefer_mock=True, development_mode=True, workspace_id=ws,
                   personal_context=PersonalContextStore(persist=True, persist_dir=tmp_path / "context"),
                   outcomes=OutcomeStore(persist=True, persist_dir=tmp_path / "outcomes"),
                   excerpts=excerpts or ExcerptStore(persist=True, persist_dir=tmp_path / "highlights"),
                   daily=daily or DailyStore(persist=True, persist_dir=tmp_path / "daily"))


def _hl(core: SaiCore, quote: str, days_old: int, *, concept: str | None = None) -> str:
    e = core.excerpts.create(workspace_id=core.workspace_id, quote=quote, note="", intent="INSIGHT", anchor=ANCHOR,
                             quote_origin="USER_TEXT", link_ids=[],
                             filing={"concept_ref": concept, "status": "CONFIRMED" if concept else None,
                                     "origin": "USER" if concept else None})
    core.excerpts._current[e.id] = replace(e, created_at=f"{(DAY - timedelta(days=days_old)).isoformat()}T09:00:00+00:00")
    return e.id


def _d(n: int = 0) -> str:
    return (DAY + timedelta(days=n)).isoformat()


@pytest.fixture
def served(monkeypatch, tmp_path):
    core = _core(tmp_path)
    httpd, base = _serve(monkeypatch, core)
    yield core, base
    httpd.shutdown()


def _recall(base: str, day: str) -> dict | None:
    status, body = _call("GET", f"{base}/v1/daily/{day}/recall")
    assert status == 200, body
    return body["recall"]


def test_fourteen_day_rule(served):
    core, base = served
    young = _hl(core, "too new", 13)
    assert _recall(base, _d()) is None
    old = _hl(core, "old enough", 14)
    assert _recall(base, _d())["recall_id"] == old
    # Cited in an answer 5 days ago: recalled recently, so not asked.
    t = core.conversations.create_thread(workspace_id=WS, title="t")
    m = core.conversations.append_message(thread_id=t.id, role="ASSISTANT", content="a", workspace_id=WS,
                                          metadata={"excerpts_used": [{"excerpt_id": old}]})
    core.conversations._messages[m.id] = replace(m, created_at=f"{_d(-5)}T09:00:00+00:00")
    assert _recall(base, _d()) is None
    assert _recall(base, _d(1))["recall_id"] == young  # 14 days old tomorrow
    core.excerpts.delete(young, workspace_id=WS, expected_revision=1)
    assert _recall(base, _d(8)) is None  # 13 days after that answer
    assert _recall(base, _d(9))["recall_id"] == old  # 14 days after it



def test_priority_plan_or_project_then_unfiled_then_oldest(served):
    core, base = served
    oldest_filed = _hl(core, "filed long ago", 300, concept="concept.x")
    unfiled = _hl(core, "unfiled and old", 100)
    _hl(core, "unfiled but newer", 30)
    assert _recall(base, _d())["recall_id"] == unfiled
    core.personal_context.create(category="PROJECT", title="Studio launch", content="launch the studio website",
                                 workspace_id=WS)
    linked = _hl(core, "the studio website needs a launch checklist", 20, concept="concept.x")
    assert _recall(base, _d())["recall_id"] == linked
    planned = _hl(core, "something planned", 15)
    status, body = _call("PUT", f"{base}/v1/daily/{_d()}", {"status": "CONFIRMED", "expected_revision": 0, "items": [
        {"text": "do it", "source": {"kind": "EXCERPT", "ref": planned}}]})
    assert status == 200, body
    # Both tier 0: the one longest since recalled (linked, 20 days) beats planned (15 days).
    assert _recall(base, _d())["recall_id"] == linked
    assert oldest_filed not in {_recall(base, _d())["recall_id"]}


def test_one_per_day_and_never_asked_again(served):
    core, base = served
    a = _hl(core, "first old", 60)
    b = _hl(core, "second old", 50)
    assert _recall(base, _d())["recall_id"] == a
    status, body = _call("POST", f"{base}/v1/daily/{_d()}/recall", {"answer": "NOT_USED", "recall_id": a})
    assert status == 200, body
    assert _recall(base, _d()) is None  # the day was asked
    status, body = _call("POST", f"{base}/v1/daily/{_d()}/recall", {"answer": "USED"})
    assert status == 409 and body["error"] == "recall_already_answered"
    # The next day asks about another one: `a` was just recalled.
    assert _recall(base, _d(1))["recall_id"] == b
    # A restart reads the same answer back.
    again = DailyStore(persist=True, persist_dir=core.daily._dir)
    assert again.get_recall(WS, _d())["recall_id"] == a


def test_bad_answers_and_changed_candidate(served):
    core, base = served
    a = _hl(core, "old", 40)
    assert _call("POST", f"{base}/v1/daily/{_d()}/recall", {"answer": "MAYBE"})[1]["error"] == "invalid_answer"
    assert _call("POST", f"{base}/v1/daily/{_d()}/recall", {"answer": "USED", "recall_id": "exc_other"})[1][
        "error"] == "recall_changed"
    assert _call("GET", f"{base}/v1/daily/2026-02-30/recall")[1]["error"] == "invalid_date"
    core.excerpts.delete(a, workspace_id=WS, expected_revision=1)
    assert _call("POST", f"{base}/v1/daily/{_d()}/recall", {"answer": "USED"})[0] == 404


@pytest.mark.parametrize("answer,recalled,decided,archived", [
    ("USED", 1, 1, False), ("NOT_USED", 1, 0, False), ("NOT_NEEDED", 0, 0, True)])
def test_each_answer_lands_in_its_fields(served, answer, recalled, decided, archived):
    core, base = served
    eid = _hl(core, "an old line", 90)
    before = _call("GET", f"{base}/v1/metrics/north-star")[1]
    assert (before["recalled"], before["used_in_decision"], before["not_recalled_60d"]) == (0, 0, 1)
    status, body = _call("POST", f"{base}/v1/daily/{_d()}/review", REVIEW)
    assert status == 200, body
    status, body = _call("POST", f"{base}/v1/daily/{_d()}/recall", {"answer": answer, "recall_id": eid})
    assert status == 200, body
    assert body["recall"] == {"recall_id": eid, "answer": answer}
    assert body["review"]["metadata"] == {"recall": {"recall_id": eid, "answer": answer}}
    assert body["review"]["revision"] == 2
    # A later edit of the review keeps the answer.
    status, body = _call("POST", f"{base}/v1/daily/{_d()}/review", {**REVIEW, "energy": 4, "expected_revision": 2})
    assert body["review"]["metadata"]["recall"]["answer"] == answer
    after = _call("GET", f"{base}/v1/metrics/north-star")[1]
    assert (after["recalled"], after["used_in_decision"], after["not_recalled_60d"]) == (recalled, decided, 0)
    assert (core.excerpts.get_active(eid, WS) is None) is archived


def test_answer_before_review_is_copied_into_the_review(served):
    core, base = served
    eid = _hl(core, "old", 30)
    status, body = _call("POST", f"{base}/v1/daily/{_d()}/recall", {"answer": "USED"})
    assert status == 200 and body["review"] is None
    status, body = _call("POST", f"{base}/v1/daily/{_d()}/review", REVIEW)
    assert body["review"]["metadata"] == {"recall": {"recall_id": eid, "answer": "USED"}}


def test_not_visible_across_workspaces(monkeypatch, tmp_path):
    """W1: two Workspaces share one synthetic SAI_ROOT (the same stores)."""
    excerpts = ExcerptStore(persist=True, persist_dir=tmp_path / "highlights")
    daily = DailyStore(persist=True, persist_dir=tmp_path / "daily")
    mine = _core(tmp_path, excerpts=excerpts, daily=daily)
    eid = _hl(mine, "mine and old", 40)
    other = _core(tmp_path, ws="ws.other", excerpts=excerpts, daily=daily)
    httpd, base = _serve(monkeypatch, other)
    try:
        assert _recall(base, _d()) is None
        assert _call("POST", f"{base}/v1/daily/{_d()}/recall", {"answer": "NOT_NEEDED", "recall_id": eid})[0] == 404
        assert _call("GET", f"{base}/v1/metrics/north-star")[1]["recalled"] == 0
    finally:
        httpd.shutdown()
    assert mine.daily_recall(_d())["recall"]["recall_id"] == eid
    mine.answer_daily_recall(_d(), {"answer": "USED"})
    assert other.daily_recall(_d())["recall"] is None and other.north_star()["used_in_decision"] == 0
    assert mine.north_star()["used_in_decision"] == 1


def test_word_link_reaches_only_todays_plan_items_and_projects_active_in_30_days(served):
    core, base = served
    stale = core.personal_context.create(category="PROJECT", title="Studio launch",
                                         content="launch the studio website", workspace_id=WS)
    old = (datetime.now(timezone.utc) - timedelta(days=40)).isoformat(timespec="seconds")
    core.personal_context._current[stale.id] = replace(stale, updated_at=old)
    filed = _hl(core, "the studio website needs a launch checklist", 20, concept="concept.x")
    unfiled = _hl(core, "unrelated and unfiled", 15)
    # The only project sharing words was last touched 40 days ago: no link, so unfiled wins.
    assert _recall(base, _d())["recall_id"] == unfiled
    # A plan item whose TEXT shares the words links it (its source is an unrelated active project).
    other = core.personal_context.create(category="PROJECT", title="Taxes", content="file taxes", workspace_id=WS)
    status, body = _call("PUT", f"{base}/v1/daily/{_d()}", {"status": "CONFIRMED", "expected_revision": 0, "items": [
        {"text": "write the studio website launch checklist", "source": {"kind": "PROJECT", "ref": other.id}}]})
    assert status == 200, body
    assert _recall(base, _d())["recall_id"] == filed
    # The same plan does not link on another day: only today's plan counts.
    assert _recall(base, _d(1))["recall_id"] == unfiled


def test_local_date_boundary_at_2330(served):
    """Taipei (UTC+8). The evening review opens at 23:30 local on 10-24 (15:30 UTC)."""
    core, base = served
    day = "2026-10-24"
    eligible = _hl(core, "made at 23:30 local, 14 days before", 0)
    too_new = _hl(core, "made at 00:30 local, 13 days before", 0)
    core.excerpts._current[eligible] = replace(core.excerpts._current[eligible],
                                               created_at="2026-10-10T15:30:00+00:00")  # local 10-10 23:30
    core.excerpts._current[too_new] = replace(core.excerpts._current[too_new],
                                              created_at="2026-10-10T16:30:00+00:00")  # local 10-11 00:30
    status, body = _call("GET", f"{base}/v1/daily/{day}/recall?tz_offset_minutes=480")
    assert status == 200 and body["recall"]["recall_id"] == eligible
    core.excerpts.delete(eligible, workspace_id=WS, expected_revision=1)
    # By UTC date too_new is 10-10 (14 days); by local date it is 10-11 (13 days).
    assert _call("GET", f"{base}/v1/daily/{day}/recall?tz_offset_minutes=480")[1]["recall"] is None
    assert _call("GET", f"{base}/v1/daily/{day}/recall?tz_offset_minutes=0")[1]["recall"]["recall_id"] == too_new
    # An answer that cited it at 23:30 local on 10-24 is a recall on local 10-24, not 10-24 UTC + 1.
    t = core.conversations.create_thread(workspace_id=WS, title="t")
    m = core.conversations.append_message(thread_id=t.id, role="ASSISTANT", content="a", workspace_id=WS,
                                          metadata={"excerpts_used": [{"excerpt_id": too_new}]})
    core.conversations._messages[m.id] = replace(m, created_at="2026-10-24T15:30:00+00:00")
    assert _call("GET", f"{base}/v1/daily/2026-11-06/recall?tz_offset_minutes=480")[1]["recall"] is None
    assert _call("GET", f"{base}/v1/daily/2026-11-07/recall?tz_offset_minutes=480")[1]["recall"]["recall_id"] == too_new
    assert _call("GET", f"{base}/v1/daily/{day}/recall?tz_offset_minutes=900")[1]["error"] == "invalid_tz_offset"
    status, body = _call("POST", f"{base}/v1/daily/{day}/recall", {"answer": "USED", "tz_offset_minutes": "480"})
    assert status == 400 and body["error"] == "invalid_tz_offset"
