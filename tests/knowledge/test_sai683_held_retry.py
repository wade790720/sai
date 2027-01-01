"""The 重試 of a held organise job: what it sends again, and whether the job's own grant can still pay (SAI-683)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from sai.knowledge.ingestion.collection import CollectionService
from tests.knowledge.test_library_jobs import WS, _feed, _html, _two_batches_first_ambiguous


def test_a_held_job_says_what_its_retry_sends_again_and_whether_its_grant_can_pay(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _router, jobs, _reorg, ids, stopped = _two_batches_first_ambiguous(tmp_path, monkeypatch)
    service = CollectionService(root=tmp_path / "col", staging_root=tmp_path / "staging")
    service.library = jobs.library
    cid = service.create(WS, "later")["id"]
    service.add_file(cid, WS, "x/new.html", _feed(_html("new", "新的")))
    service.inventory(cid, WS)

    def offers() -> set[tuple[str, bool, int]]:
        held = jobs.preview()["held"]
        assert sorted(row["source_id"] for row in held) == sorted(ids)
        return {(row["job_id"], row["retryable"], row["resend_batches"]) for row in held}

    assert offers() == {(stopped["id"], True, 1)}
    grant = jobs.get_grant(stopped["grant_id"])
    jobs._append(jobs.grants_file, {**grant, "used_calls": grant["max_calls"]})
    assert offers() == {(stopped["id"], False, 0)}, "every call of the grant is used"
    jobs._append(jobs.grants_file, {**grant, "expires_at": "2020-01-01T00:00:00+00:00"})
    assert offers() == {(stopped["id"], False, 0)}, "the grant expired"
    jobs._append(jobs.grants_file, grant)
    assert offers() == {(stopped["id"], True, 1)}
    jobs.revoke(grant["id"])
    assert offers() == {(stopped["id"], False, 0)}, "the person revoked the grant"
    nothing = {"resend_batches": 0, "asked_before": 0, "asked_times": 0}
    assert jobs.retry_offer(jobs.get(stopped["id"])) == {"retryable": False, **nothing}


def test_the_retry_offer_is_worked_out_once_for_a_job_that_holds_several_sources(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _router, jobs, _reorg, ids, stopped = _two_batches_first_ambiguous(tmp_path, monkeypatch)
    service = CollectionService(root=tmp_path / "col", staging_root=tmp_path / "staging")
    service.library = jobs.library
    cid = service.create(WS, "later")["id"]
    service.add_file(cid, WS, "x/new.html", _feed(_html("new", "新的")))
    service.inventory(cid, WS)
    offered: list[str] = []
    real = jobs.retry_offer

    def counted(job: dict[str, Any]) -> Any:
        offered.append(job["id"])
        return real(job)

    monkeypatch.setattr(jobs, "retry_offer", counted)

    held = jobs.preview()["held"]

    assert len(ids) > 1 and sorted(row["source_id"] for row in held) == sorted(ids)
    assert offered == [stopped["id"]]
