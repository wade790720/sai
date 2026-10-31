"""LIVING-003-LIVE-003B — Source Activation Idempotency Guard.

`GrowthService.from_activated_source` previously had no structural guard
against re-processing the same `run_id`: only the model-mediated
`existing_context` dedup stood between a re-activation and a duplicate
GrowthEvent + duplicate candidates (documented in test_living_003_live_003.py
before the fix, still exercised there as a regression lock).

This file is the dedicated suite for the fix itself: a durable per-run_id
guard (`GrowthEventStore.for_run`) checked under a per-run_id
`threading.Lock` before any model call, in `GrowthService.from_activated_source`.

Isolated, temp stores, FakeRouter — no real data touched, no paid call.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any, Optional

from sai.models.schema import ModelResponse
from tests.test_living_003 import TEST_GRANT, FakeRouter, concept, proposal, service


def _activate(svc, *, run_id: str, text: str = "a transcript", source_ref: str = "youtube:v1",
              authority: str = "MODEL_DERIVED", source_origin: str = "YOUTUBE", title: str = "t"):
    return svc.from_activated_source(
        grant=TEST_GRANT,
        run_id=run_id,
        text=text,
        source_ref=source_ref,
        title=title,
        authority=authority,
        source_origin=source_origin,
    )


# =====================================================================
# 1-2. first activation: one model call, one GrowthEvent
# =====================================================================


def test_first_activation_makes_exactly_one_model_call(tmp_path: Path) -> None:
    payload = proposal(concepts=[concept("法規縫隙創業", origin="SOURCE_GROUNDED")])
    svc = service(tmp_path, payload)

    outcome = _activate(svc, run_id="run-1")

    assert outcome.changed
    assert len(svc.router.requests) == 1


def test_first_activation_creates_exactly_one_growth_event(tmp_path: Path) -> None:
    payload = proposal(concepts=[concept("法規縫隙創業", origin="SOURCE_GROUNDED")])
    svc = service(tmp_path, payload)

    outcome = _activate(svc, run_id="run-1")

    assert outcome.event is not None
    events = [e for e in svc.growth.list(owner=svc.ref, limit=50) if e.run_id == "run-1"]
    assert len(events) == 1


# =====================================================================
# 3. second activation of the same successful run: no-op
# =====================================================================


def test_second_activation_same_run_is_a_pure_noop(tmp_path: Path) -> None:
    payload = proposal(concepts=[concept("法規縫隙創業", origin="SOURCE_GROUNDED")])
    svc = service(tmp_path, payload)

    first = _activate(svc, run_id="run-1")
    second = _activate(svc, run_id="run-1")

    assert len(svc.router.requests) == 1, "the model is never asked a second time"
    assert second.already_grown is True
    assert not second.changed
    assert second.event.id == first.event.id
    assert len(svc.candidates.list(owner=svc.ref, limit=200)) == len(first.created)
    assert svc.totals() == svc.growth.total_for(svc.ref).model_dump(mode="json")


# =====================================================================
# 4. survives service/runtime reconstruction against the same persisted data
# =====================================================================


def test_idempotency_survives_service_reconstruction(tmp_path: Path) -> None:
    payload = proposal(concepts=[concept("法規縫隙創業", origin="SOURCE_GROUNDED")])
    svc1 = service(tmp_path, payload)
    first = _activate(svc1, run_id="run-1")

    # A brand-new GrowthService against the SAME tmp_path — service() always
    # points at tmp_path/"cand" and tmp_path/"grow", so this naturally
    # reloads from the same persisted stores, the way a fresh process would.
    svc2 = service(
        tmp_path,
        proposal(concepts=[concept("a different concept, if it were ever asked")]),
    )
    second = _activate(svc2, run_id="run-1")

    assert second.already_grown is True
    assert second.event.id == first.event.id
    assert len(svc2.router.requests) == 0, "reconstruction never even asks the model"


# =====================================================================
# 5. two different run_ids for the same external_id stay independent
# =====================================================================


def test_different_run_ids_same_external_id_both_activatable(tmp_path: Path) -> None:
    payload = proposal(concepts=[concept("法規縫隙創業", origin="SOURCE_GROUNDED")])
    svc = service(tmp_path, payload)

    first = _activate(svc, run_id="run-A", source_ref="youtube:sameVideo")
    second = _activate(svc, run_id="run-B", source_ref="youtube:sameVideo")

    assert first.changed and second.changed
    assert first.event.id != second.event.id
    assert len(svc.router.requests) == 2


# =====================================================================
# 6. same run_id stays idempotent even if the model would answer differently
# =====================================================================


def test_same_run_id_idempotent_regardless_of_what_the_model_would_say_next(tmp_path: Path) -> None:
    payload = proposal(concepts=[concept("法規縫隙創業", origin="SOURCE_GROUNDED")])
    svc = service(tmp_path, payload)
    first = _activate(svc, run_id="run-1")

    # Swap in a router that would propose something entirely different — the
    # guard must never let it be asked.
    svc.router = FakeRouter(proposal(concepts=[concept("一個完全不同的概念")]))
    second = _activate(svc, run_id="run-1")

    assert second.already_grown is True
    assert len(svc.router.requests) == 0, "the second, different-minded router is never invoked"
    concepts = [c for c in svc.list_knowledge_nodes() if c["kind"] == "CONCEPT"]
    assert len(concepts) == 1
    assert concepts[0]["title"].startswith("法規縫隙創業") or "法規縫隙創業" in concepts[0]["title"]


# =====================================================================
# 7-8. activated-but-growth-failed is not "grown"; retry actually runs
# =====================================================================


def test_failed_growth_is_not_marked_already_grown(tmp_path: Path) -> None:
    payload = proposal(concepts=[concept("法規縫隙創業", origin="SOURCE_GROUNDED")])
    svc = service(tmp_path, payload)
    svc.router = FakeRouter(payload, raises=RuntimeError("model boom"))

    outcome = _activate(svc, run_id="run-1")

    assert not outcome.ok
    assert outcome.delta.is_empty()
    assert svc.growth.for_run(svc.ref, "run-1") is None, "no durable event from a failed pass"


def test_retry_after_failure_runs_again_and_succeeds(tmp_path: Path) -> None:
    payload = proposal(concepts=[concept("法規縫隙創業", origin="SOURCE_GROUNDED")])
    svc = service(tmp_path, payload)
    svc.router = FakeRouter(payload, raises=RuntimeError("model boom"))
    failed = _activate(svc, run_id="run-1")
    assert not failed.ok

    svc.router = FakeRouter(payload)
    retried = _activate(svc, run_id="run-1")

    assert retried.ok and retried.changed
    assert len(svc.router.requests) == 1, "the retry is a real, single model call"
    events = [e for e in svc.growth.list(owner=svc.ref, limit=50) if e.run_id == "run-1"]
    assert len(events) == 1, "exactly one durable event, from the retry that actually succeeded"


# =====================================================================
# 9. no regression to authority / origin threading
# =====================================================================


def test_short_circuit_never_touches_authority_or_origin_params(tmp_path: Path) -> None:
    """The second call's authority/source_origin are for a model call that
    never happens — the durable candidate keeps exactly what the first,
    real call wrote."""
    payload = proposal(concepts=[concept("法規縫隙創業", origin="SOURCE_GROUNDED")])
    svc = service(tmp_path, payload)
    first = _activate(svc, run_id="run-1", authority="MODEL_DERIVED", source_origin="YOUTUBE")
    _activate(svc, run_id="run-1", authority="SOMETHING_ELSE", source_origin="NOTION")

    node = next(c for c in svc.list_knowledge_nodes() if c["id"] in [x.id for x in first.created])
    assert node["provenance"]["source_refs"] == ["youtube:v1"]
    assert node["provenance"]["origin"] == "SOURCE_GROUNDED"


# =====================================================================
# 10. no regression to GrowthDelta system-derived accounting
# =====================================================================


def test_no_double_counting_in_growth_delta_totals(tmp_path: Path) -> None:
    payload = proposal(concepts=[concept("法規縫隙創業", origin="SOURCE_GROUNDED")])
    svc = service(tmp_path, payload)
    _activate(svc, run_id="run-1")
    totals_after_first = svc.totals()

    _activate(svc, run_id="run-1")
    totals_after_second = svc.totals()

    assert totals_after_first == totals_after_second
    assert totals_after_first["concepts_added"] == 1


# =====================================================================
# concurrency (Scope E): two racing activations for the same run_id
# =====================================================================


class _SlowFakeRouter(FakeRouter):
    """Widens the race window so two threads are likely to overlap before
    either finishes, without relying on real network latency."""

    def generate_request(self, request: Any, **kwargs: Any) -> ModelResponse:
        time.sleep(0.05)
        return super().generate_request(request, **kwargs)


def test_concurrent_activations_same_run_id_only_one_wins(tmp_path: Path) -> None:
    payload = proposal(concepts=[concept("法規縫隙創業", origin="SOURCE_GROUNDED")])
    svc = service(tmp_path, payload)
    svc.router = _SlowFakeRouter(payload)

    results: list[Any] = []

    def worker() -> None:
        results.append(_activate(svc, run_id="run-race"))

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    changed = [r for r in results if r.changed]
    short_circuited = [r for r in results if r.already_grown]
    assert len(changed) == 1, "exactly one thread did the real work"
    assert len(short_circuited) == 1, "the other found it already grown"
    assert len(svc.router.requests) == 1, "the model was called exactly once, never raced"

    events = [e for e in svc.growth.list(owner=svc.ref, limit=50) if e.run_id == "run-race"]
    assert len(events) == 1
    concepts = [c for c in svc.list_knowledge_nodes() if c["kind"] == "CONCEPT"]
    assert len(concepts) == 1, "no duplicate candidate from the race"
