"""LIVING-003-LIVE-003 — Activated Source Growth Validation.

The real-user live smoke (against ingest-20260917-183532-c86f27d9, a
MODEL_DERIVED Gemini YouTube transcript) is reported in the ticket response,
not here — it wrote to the user's real Personal Universe and cannot be
re-run as an automated test. What belongs here is the one gap the smoke's
Scope G asked about and no existing test already covered: what actually
happens if the same activated run is grown from twice.

Isolated, temp stores, FakeRouter — no real data touched, no paid call.

LIVING-003-LIVE-003B closed that gap with a structural per-run_id guard in
`GrowthService.from_activated_source`. The two tests below originally
documented the pre-fix bug (two GrowthEvents, two duplicate candidates for
one run_id, on an uncooperative router); they now lock in the fixed
behaviour instead. The full idempotency test suite lives in
test_living_003_live_003b.py — these two stay here because they are the
same scenario this ticket's live smoke actually exercised.
"""

from __future__ import annotations

from pathlib import Path

from tests.test_living_003 import TEST_GRANT, concept, proposal, service


def _grow_from_source_twice(tmp_path: Path):
    """Two `from_activated_source` calls for the SAME run_id and text, both
    against the same FakeRouter — the worst case this test exists to
    characterise: a router that (unlike the real extraction prompt, which is
    shown `existing_context` and told to reuse an id or report NO_CHANGE)
    just re-proposes the same concept blindly, as if it had never seen it.
    This is what a re-activation looks like if the model-mediated dedup that
    `GrowthService.existing_context()` sets up does not, in fact, catch it.
    """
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
    """Pre-LIVING-003-LIVE-003B, this router (which — unlike the real
    extraction prompt — is never shown `existing_context` and just
    re-proposes the same concept blindly) produced two GrowthEvents and two
    duplicate concept candidates for one run_id. The per-run_id structural
    guard now short-circuits the second call before the router is asked
    anything.
    """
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
    real call wrote — untouched by the second, short-circuited call."""
    svc, first, _second = _grow_from_source_twice(tmp_path)
    node = next(c for c in svc.list_knowledge_nodes() if c["id"] in [x.id for x in first.created])
    assert node["provenance"]["source_refs"] == ["youtube:videoX"]
    assert node["provenance"]["origin"] == "SOURCE_GROUNDED"
    assert node["run_id"] == "ingest-run-x"
