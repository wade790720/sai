"""ACTIVITY-REAL-EVENTS: facts outside a chat run reach GET /v1/events with
their owner stamp, so Home's Recent activity can show that Sai grows."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from sai.runtime.cognition_job import PHASE_DOMAIN_FORMATION, PHASE_GROWTH, PHASE_WORLD
from sai.runtime.cognition_worker import CognitionWorker
from sai.runtime.core import SaiCore
from sai.runtime.daily import DailyStore
from sai.runtime.excerpts import ExcerptStore
from sai.runtime.outcome import OutcomeStore
from sai.runtime.personal_context import PersonalContextStore
from tests.test_excerpts_m2 import _body, _thread

DAY = "2026-10-21"
REVIEW = {"done": [], "deferred": [], "blocked": "", "learned": "one thing", "energy": 3}


def _core(tmp_path: Path) -> SaiCore:
    return SaiCore(prefer_mock=True, development_mode=True, workspace_id="workspace.local-default",
                   personal_context=PersonalContextStore(persist=True, persist_dir=tmp_path / "context"),
                   outcomes=OutcomeStore(persist=True, persist_dir=tmp_path / "outcomes"),
                   excerpts=ExcerptStore(persist=True, persist_dir=tmp_path / "highlights"),
                   daily=DailyStore(persist=True, persist_dir=tmp_path / "daily"))


def _feed(core: SaiCore) -> list[dict]:
    return core.recent_events(100)


def _types(core: SaiCore) -> list[str]:
    return [e["event_type"] for e in _feed(core)]


def test_plan_review_and_highlight_land_on_the_feed_once(tmp_path: Path) -> None:
    core = _core(tmp_path)
    pid = core.personal_context.create(category="PROJECT", title="Studio launch", content="ship",
                                       workspace_id=core.workspace_id).id
    item = {"text": "do it", "source": {"kind": "PROJECT", "ref": pid}}
    core.save_daily_plan(DAY, {"status": "CONFIRMED", "items": [item], "expected_revision": 0})
    core.save_daily_plan(DAY, {"status": "CONFIRMED", "items": [{**item, "text": "do it well"}], "expected_revision": 1})
    assert _types(core).count("daily.plan.confirmed") == 1

    core.save_daily_review(DAY, {**REVIEW, "expected_revision": None})
    core.save_daily_review(DAY, {**REVIEW, "learned": "edited", "expected_revision": 1})
    assert _types(core).count("daily.review.saved") == 1

    tid, uid, _ = _thread(core)
    core.create_excerpt(_body(tid, uid))
    assert _types(core).count("highlight.saved") == 1

    # B1: an unstamped run is invisible to every workspace.
    assert all(e["safe_metadata"].get("workspace_id") == core.workspace_id for e in _feed(core))
    assert all("quote" not in e["safe_metadata"] and "text" not in e["safe_metadata"] for e in _feed(core))


def test_growth_pass_reports_counts_only(tmp_path: Path) -> None:
    core = _core(tmp_path)
    worker = CognitionWorker(core=core)
    job = SimpleNamespace(id="cj_test", run_id="run_test")
    worker._note_growth(job, PHASE_GROWTH, {"created_ids": ["a", "b"]})
    worker._note_growth(job, PHASE_GROWTH, {"created_ids": []})
    worker._note_growth(job, PHASE_WORLD, {"self_items_written": [{"id": "x"}]})
    worker._note_growth(job, PHASE_DOMAIN_FORMATION, {"formed": [{"id": "d1", "label": "Money"}]})
    feed = [(e["event_type"], e["safe_metadata"]) for e in _feed(core)]
    # SAI-567: only the growth that created something also ends a grow job, named by the chat run.
    grow_done = {"job": "grow", "result": "done", "open": {"view": "city"}, "workspace_id": core.workspace_id}
    assert feed == [
        ("growth.candidates.created", {"count": 2, "workspace_id": core.workspace_id}),
        ("job.finished", grow_done),
        ("growth.domain.formed", {"count": 1, "workspace_id": core.workspace_id}),
    ]
    assert [e["run_id"] for e in core.job_events()] == ["job:grow:run_test"]
