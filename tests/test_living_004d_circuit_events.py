"""LIVING-004D — the runtime events the Research circuit is drawn from.

A stage exists only if an event proves it ran: evidence assessment and
synthesis get their own start events; a search provider appears only when a
request was actually sent (completed, or failed/abandoned after sending), never
when it was refused or not needed. MOCK provider only. TEST-ISOLATION-001/002.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path

from sai.runtime import research as R
from tests.test_living_004c_search import GRANT, LEAD_A, Q1, FakeBrave, _core, _go, _plan

TERMINAL = {"research.completed", "research.partial", "research.cancelled", "research.timed_out", "research.failed"}


def _types(core, run_id: str) -> list[str]:
    return [e.event_type for e in core.events.get_events_for_run(run_id)]


def _md(core, run_id: str, event_type: str) -> list[dict]:
    return [e.safe_metadata or {} for e in core.events.get_events_for_run(run_id) if e.event_type == event_type]


def test_every_stage_that_ran_has_its_event_in_order(tmp_path: Path) -> None:
    core = _core(tmp_path, brave=FakeBrave({Q1["query"]: [LEAD_A]}))
    resp, _ = _go(core, key="k-4dc-full1")
    t = _types(core, resp.run_id)
    order = ["research.started", "research.plan.completed", "research.search.completed",
             "research.source.acquire.started", "research.source.acquire.completed", "research.evidence.started",
             "research.ledger.completed", "research.synthesis.started", "research.completed", "core.run.completed"]
    idx = [t.index(x) for x in order]
    assert idx == sorted(idx), t
    assert sum(1 for x in t if x in TERMINAL) == 1
    done = _md(core, resp.run_id, "research.search.completed")
    assert done and all(m["provider"] == "brave" and "query" not in m for m in done)  # never the query text


def test_no_search_event_when_search_was_not_used_refused_or_blocked(tmp_path: Path) -> None:
    core = _core(tmp_path, brave=FakeBrave())
    r1, _ = _go(core, key="k-4dc-nocons", consent=None)                       # not consented
    core2 = _core(tmp_path / "b", brave=FakeBrave(), permit=False)
    r2, _ = _go(core2, key="k-4dc-noperm")                                    # refused before planning
    core3 = _core(tmp_path / "c", brave=FakeBrave(),
                  router=__import__("tests.test_living_004c_search", fromlist=["Scripted"]).Scripted(
                      plan=_plan({"query": "JEV wade@example.com", "origin": "USER_ORIGIN"})))
    r3, _ = _go(core3, key="k-4dc-block")                                     # blocked by the Gateway
    for core_, r in ((core, r1), (core2, r2), (core3, r3)):
        t = _types(core_, r.run_id)
        assert "research.search.completed" not in t and "research.search.failed" not in t, t
    assert _md(core3, r3.run_id, "research.search.refused")[0]["reason"] == "GATEWAY_PERSONAL_DATA"


def test_abandoned_search_is_reported_as_sent_not_refused(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setitem(R.BUDGET, "max_seconds", 0.4)
    gate = threading.Event()
    core = _core(tmp_path, brave=FakeBrave({Q1["query"]: [LEAD_A]}, on_search=lambda q: gate.wait(10)))
    try:
        resp, _ = _go(core, key="k-4dc-aband")
        [f] = _md(core, resp.run_id, "research.search.failed")
        assert f["reason"] == "ABANDONED" and f["provider"] == "brave"
        assert not any(m.get("reason") == "TIME_BUDGET" for m in _md(core, resp.run_id, "research.search.refused"))
        assert "research.synthesis.started" not in _types(core, resp.run_id)  # no synthesis after the deadline
        assert "research.timed_out" in _types(core, resp.run_id)
    finally:
        gate.set()
    time.sleep(0.2)


def test_cancelled_run_shows_no_later_stage(tmp_path: Path) -> None:
    holder: dict = {}
    core = _core(tmp_path, brave=FakeBrave({Q1["query"]: [LEAD_A]}, on_search=lambda q: holder["c"].research_cancel(
        client_turn_id="k-4dc-cancel")))
    holder["c"] = core
    resp, _ = _go(core, key="k-4dc-cancel")
    t = _types(core, resp.run_id)
    assert "research.cancelled" in t and "research.evidence.started" not in t and "research.synthesis.started" not in t


def test_replay_emits_no_research_activity(tmp_path: Path) -> None:
    core = _core(tmp_path, brave=FakeBrave({Q1["query"]: [LEAD_A]}))
    resp, thread = _go(core, key="k-4dc-replay")
    n = len(core.events.get_events_for_run(resp.run_id))
    again, _ = _go(core, key="k-4dc-replay", thread=thread["id"])
    assert again.metadata["turn"]["replayed"] and len(core.events.get_events_for_run(resp.run_id)) == n
    assert GRANT["provider"] == "brave"
