"""LIVING-003-LIVE-003: Activated Source Growth Validation.

Growing the same activated run twice yields one GrowthEvent and one candidate.
The live smoke against ingest-20260917-183532-c86f27d9 wrote to the user's
real Personal Universe, so it is not an automated test. LIVING-003-LIVE-003B
added the per-run_id guard; test_living_003_live_003b.py holds its full suite.

Isolated, temp stores, FakeRouter, no real data touched, no paid call.
"""

from __future__ import annotations

from pathlib import Path

from tests.test_living_003 import TEST_GRANT, concept, proposal, service


def _grow_from_source_twice(tmp_path: Path):
    payload = proposal(concepts=[concept("法規縫隙創業", origin="SOURCE_GROUNDED")])
    svc = service(tmp_path, payload)

    first = svc.from_activated_source(
        grant=TEST_GRANT,
        run_id="ingest-run-x",
        text="a transcript about a regulatory-gap business",
        source_ref="youtube:videoX",
        title="test video",
        authority="MODEL_DERIVED",
        source_origin="YOUTUBE",
    )
    second = svc.from_activated_source(
        grant=TEST_GRANT,
        run_id="ingest-run-x",
        text="a transcript about a regulatory-gap business",
        source_ref="youtube:videoX",
        title="test video",
        authority="MODEL_DERIVED",
        source_origin="YOUTUBE",
    )
    return svc, first, second


def test_reactivation_with_an_uncooperative_model_no_longer_duplicates(tmp_path: Path) -> None:
    """LIVING-003-LIVE-003B: with a router that re-proposes the same concept,
    a second activation of one run_id adds no GrowthEvent and no candidate."""
    svc, first, second = _grow_from_source_twice(tmp_path)

    assert first.changed, "the first call still does the real work"
    assert not second.changed, "the second call contributes nothing new"
    assert second.already_grown is True
    assert first.event is not None and second.event is not None
    assert first.event.id == second.event.id, "the second call points back at the SAME event"

    events_for_run = [e for e in svc.recent_events(limit=50) if e.get("candidate_ids")]
    assert len(events_for_run) == 1, "exactly one durable GrowthEvent for this run_id"

    concepts = [c for c in svc.list_knowledge_nodes() if c["kind"] == "CONCEPT"]
    assert len(concepts) == 1, "no duplicate 法規縫隙創業 candidate"


def test_reactivation_source_ref_and_authority_survive_unchanged(tmp_path: Path) -> None:
    """Provenance on the one durable candidate is exactly what the first,
    real call wrote, untouched by the second, short-circuited call."""
    svc, first, _second = _grow_from_source_twice(tmp_path)
    node = next(c for c in svc.list_knowledge_nodes() if c["id"] in [x.id for x in first.created])
    assert node["provenance"]["source_refs"] == ["youtube:videoX"]
    assert node["provenance"]["origin"] == "SOURCE_GROUNDED"
    assert node["run_id"] == "ingest-run-x"
