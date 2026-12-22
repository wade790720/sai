"""A growth receipt counts what a pass added, and a known concept as strengthened."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from sai.cognition.candidates import CandidateKind, approve_candidate
from sai.errors import PersistenceError
from tests.test_living_003 import FakeRouter, concept, proposal, service

pytestmark = pytest.mark.usefixtures("conversation_growth_on")

NOTE = {"target": "Pricing", "summary": "Seen in two shops", "origin": "USER_STATEMENT", "rationale": "reusable"}


def _turn(svc: Any, run_id: str) -> Any:
    return svc.from_conversation(thread_id="thr_1", run_id=run_id, user_text="a", assistant_text="b")


def _fail_append(monkeypatch: pytest.MonkeyPatch, svc: Any, on_call: int) -> None:
    real, calls = svc.candidates.append, []

    def append(candidate: Any) -> Any:
        calls.append(candidate)
        if len(calls) == on_call:
            raise PersistenceError(subsystem="test", operation="append", path_category="test", cause=OSError("disk"))
        return real(candidate)

    monkeypatch.setattr(svc.candidates, "append", append)


def test_a_concept_known_from_an_earlier_run_is_strengthened_not_added(tmp_path: Path) -> None:
    svc = service(tmp_path, proposal(concepts=[concept("Pricing")]))
    first = _turn(svc, "run_one")
    assert [row["id"] for row in first.receipt()["created"]] == [first.created[0].id]

    svc.router = FakeRouter(proposal(concepts=[concept("pricing"), concept("Churn")]))
    second = _turn(svc, "run_two")

    assert (second.delta.concepts_added, second.delta.concepts_strengthened) == (1, 1)
    assert [row["title"] for row in second.receipt()["created"]] == ["Churn"]
    assert svc.totals()["concepts_added"] == len(svc.candidates.list(kind=CandidateKind.CONCEPT)) == 2


def test_a_confirmed_concept_is_strengthened_too(tmp_path: Path) -> None:
    svc = service(tmp_path, proposal(concepts=[concept("Pricing")]))
    approve_candidate(svc.candidates, _turn(svc, "run_one").created[0].id, approved_by="owner")
    second = _turn(svc, "run_two")
    assert (second.delta.concepts_added, second.delta.concepts_strengthened) == (0, 1)
    assert second.receipt()["created"] == []


def test_a_strengthened_concept_still_reaches_domain_placement(tmp_path: Path) -> None:
    """The worker places the ids in created_ids, or the event's candidate_ids after a lost checkpoint."""
    svc = service(tmp_path, proposal(concepts=[concept("Pricing")]))
    known = _turn(svc, "run_one").created[0].id
    second = _turn(svc, "run_two")
    assert second.to_dict()["created_ids"] == [known]
    assert second.event.candidate_ids == [known]


def test_a_repeat_inside_one_pass_counts_once(tmp_path: Path) -> None:
    evidence = [NOTE, dict(NOTE)]
    svc = service(tmp_path, proposal(concepts=[concept("Pricing"), concept("pricing")], evidence=evidence))
    outcome = _turn(svc, "run_one")
    delta = outcome.delta
    assert (delta.concepts_added, delta.concepts_strengthened, delta.evidence_added) == (1, 0, 1)
    created = [row["id"] for row in outcome.receipt()["created"]]
    assert len(created) == len(set(created)) == 2


def test_a_retry_adds_only_what_the_failed_pass_did_not_count(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    svc = service(tmp_path, proposal(concepts=[concept("Alpha"), concept("Beta")]))
    _fail_append(monkeypatch, svc, on_call=2)
    assert _turn(svc, "run_one").delta.concepts_added == 1

    monkeypatch.undo()
    retry = _turn(svc, "run_one")
    assert (retry.delta.concepts_added, retry.delta.concepts_strengthened) == (1, 0)
    assert svc.totals()["concepts_added"] == 2


def test_a_retry_with_nothing_left_to_add_still_closes_the_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    svc = service(tmp_path, proposal(concepts=[concept("Alpha"), concept("Beta")]))
    _fail_append(monkeypatch, svc, on_call=2)
    first = _turn(svc, "run_one")

    monkeypatch.undo()
    svc.router = FakeRouter(proposal(concepts=[concept("Alpha")]))
    retry = _turn(svc, "run_one")
    assert retry.ok and retry.receipt() is None
    assert retry.event.candidate_ids == [first.created[0].id]
    assert _turn(svc, "run_one").already_grown is True
    assert len(svc.router.requests) == 1


def test_rows_no_event_counted_are_counted_by_the_retry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A process that ends between the row and its event leaves rows without a count."""
    svc = service(tmp_path, proposal(concepts=[concept("Alpha")]))
    monkeypatch.setattr(svc.growth, "append", lambda event: event)
    _turn(svc, "run_one")
    monkeypatch.undo()
    assert svc.totals()["concepts_added"] == 0

    assert _turn(svc, "run_one").delta.concepts_added == 1
    assert svc.totals()["concepts_added"] == 1


def test_a_retry_reads_the_growth_events_no_more_often_for_more_rows_met_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def reads(names: tuple[str, ...]) -> int:
        svc = service(tmp_path / str(len(names)), proposal(concepts=[concept(n) for n in names]))
        with monkeypatch.context() as patch:
            patch.setattr(svc.growth, "append", lambda event: event)
            _turn(svc, "run_one")
        real, seen = svc.growth.list, []

        def counted(**kw: Any) -> Any:
            seen.append(kw)
            return real(**kw)

        monkeypatch.setattr(svc.growth, "list", counted)
        assert _turn(svc, "run_one").delta.concepts_added == len(names)
        return len(seen)

    assert reads(("Alpha", "Beta", "Gamma")) == reads(("Alpha",))
