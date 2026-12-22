"""ACTIVITY-REAL-EVENTS: facts outside a chat run reach GET /v1/events with
their owner stamp, so Home's Recent activity can show that Sai grows."""

from __future__ import annotations

from types import SimpleNamespace

from sai.runtime.cognition_job import PHASE_DOMAIN_FORMATION, PHASE_GROWTH, PHASE_WORLD
from sai.runtime.cognition_worker import CognitionWorker
from sai.runtime.core import SaiCore


def _core() -> SaiCore:
    return SaiCore(prefer_mock=True, development_mode=True, workspace_id="workspace.local-default")


def _feed(core: SaiCore) -> list[dict]:
    return core.recent_events(100)


def test_growth_pass_reports_counts_only() -> None:
    core = _core()
    worker = CognitionWorker(core=core)
    job = SimpleNamespace(id="cj_test", run_id="run_test")
    # "c" is a known concept the pass met again: it is listed, and it is not counted as created.
    summary = {"created_ids": ["a", "b", "c"], "delta": {"concepts_added": 1, "evidence_added": 1}}
    worker._note_growth(job, PHASE_GROWTH, summary)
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
