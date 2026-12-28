"""An answer that was paid for is written for every source it names, also for one whose file cannot be read just then.

Synthetic providers on the real router. No network, no keys, no paid calls.
"""

from __future__ import annotations

import errno
import json
import math
import time
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

from sai.knowledge import library_reorg
from sai.knowledge.library_jobs import (
    CANCELLED,
    FAILED,
    FILE_UNREADABLE,
    NO_MODEL_YET,
    PENDING,
    RUNNING,
    SUCCEEDED,
    WAITING_APPROVAL,
    LibraryJobs,
)
from sai.models.schema import ModelResponse
from tests.knowledge import test_auto_growth as ag
from tests.knowledge.test_intake_collection import post
from tests.knowledge.test_sai229_chain_refusals import _new_job, _unplaced
from tests.knowledge.test_sai736_paid_batch_once import _record
from tests.knowledge.test_sai738_missed_pickup import _refined, _unreadable, _until

server = ag.server  # the runtime fixture of test_auto_growth


class _Stop(BaseException):
    pass


def _stopped(server: Any, patch: pytest.MonkeyPatch, *answers: Any, size: int = 2) -> tuple[Any, Any, str, list[str]]:
    """Sai stopped after the model answered about both sources and before the answer was written."""
    core, router, region, ids = _refined(server, patch, "甲乙")
    ag.turn_off(server[1], core.auto_growth.grant())
    patch.setattr(library_reorg, "BATCH_SIZE", size)
    sent = _record(router, region, *answers)
    job = _new_job(core)

    with patch.context() as p:
        p.setattr(core.library_reorg, "_write", _stop)
        with pytest.raises(_Stop):
            core.library_jobs.process(job["id"])
    assert len(sent) == 1 and core.library_jobs.get(job["id"])["batches"][0]["status"] == "answered"
    return core, sent, job["id"], ids


def _look_again(jobs: LibraryJobs, job_id: str) -> dict[str, Any]:
    """The time of the next look has come."""
    jobs._looks.clear()
    assert not jobs._waits(jobs.get(job_id) or {})
    return jobs.process(job_id)


def _why(job: dict[str, Any], key: str) -> list[str]:
    return [sid for batch in job["batches"] for sid in batch.get(key) or []]


@pytest.mark.parametrize("stops_again", [False, True])
@pytest.mark.parametrize("hidden", [1, 2])
def test_a_paid_answer_waits_for_the_file_and_is_written_without_another_request(
    server: Any, monkeypatch: pytest.MonkeyPatch, hidden: int, stops_again: bool
) -> None:
    core, sent, job_id, ids = _stopped(server, monkeypatch)
    jobs = core.library_jobs
    jobs.recover()
    with _unreadable(core, *ids[:hidden]):
        waits = jobs.process(job_id)
        assert (waits["state"], waits["reason"]) == (PENDING, FILE_UNREADABLE)
        assert jobs._waits(waits) and not jobs.working()
        rows = jobs.jobs_file.read_bytes()
        jobs._looks.clear()
        assert jobs._waits(waits) and jobs.jobs_file.read_bytes() == rows, "nothing runs while the file is unreadable"
    assert _unplaced(core) == ids[:hidden], "the ones that can be read are written at once"
    if stops_again:
        jobs = LibraryJobs(core.library_reorg)
        jobs.recover()

    done = _look_again(jobs, job_id)

    assert done["state"] == SUCCEEDED and _unplaced(core) == [] and len(sent) == 1
    assert _why(done, "missing") == _why(done, "skipped") == []
    assert jobs.get_grant(done["grant_id"])["used_calls"] == 1


def test_a_file_lost_while_the_answer_comes_does_not_lose_the_suggestion(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, router, region, ids = _refined(server, monkeypatch, "甲乙")
    ag.turn_off(server[1], core.auto_growth.grant())
    monkeypatch.setattr(library_reorg, "BATCH_SIZE", 2)
    jobs = core.library_jobs
    with ExitStack() as files:

        def lost() -> None:
            files.enter_context(_unreadable(core, ids[0]))

        sent = _record(router, region, lost)
        waits = jobs.process(_new_job(core)["id"])
        assert waits["reason"] == FILE_UNREADABLE
    assert _unplaced(core) == [ids[0]]

    assert _look_again(jobs, waits["id"])["state"] == SUCCEEDED
    assert _unplaced(core) == [] and len(sent) == 1


@pytest.mark.parametrize("change", ["edited", "deactivate", "delete"])
def test_a_source_that_changed_after_the_consent_gets_nothing_from_the_waiting_answer(
    server: Any, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    core, sent, job_id, ids = _stopped(server, monkeypatch)
    jobs, library = core.library_jobs, core.library
    jobs.recover()
    with _unreadable(core, ids[0]):
        jobs.process(job_id)
    if change == "edited":
        real = library.content_hash
        monkeypatch.setattr(library, "content_hash", lambda sid: "other" if sid == ids[0] else real(sid))
    else:
        assert post(server[1], f"/v1/library/sources/{ids[0]}/{change}", {"confirm": True})[0] == 200

    done = _look_again(jobs, job_id)

    assert done["state"] == SUCCEEDED and len(sent) == 1 and _why(done, "skipped") == [ids[0]]
    assert ids[0] not in {row.get("source_id") for row in core.library_reorg._current().values()}
    assert _why(done, "missing") == [], "the model did answer about it"


def test_only_a_readable_source_the_model_left_out_is_called_unanswered(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, sent, job_id, ids = _stopped(server, monkeypatch, json.dumps({"proposals": []}))
    jobs = core.library_jobs
    jobs.recover()
    with _unreadable(core, ids[0]):
        waits = jobs.process(job_id)
        assert _why(waits, "missing") == [ids[1]]

    done = _look_again(jobs, job_id)

    assert sorted(_why(done, "missing")) == sorted(ids) and len(sent) == 1
    assert jobs.preview()["asked_before"] == 2


@pytest.mark.parametrize("ends", ["expired", "calls_used_up"])
def test_an_answer_is_written_after_its_grant_ended(server: Any, monkeypatch: pytest.MonkeyPatch, ends: str) -> None:
    core, sent, job_id, ids = _stopped(server, monkeypatch)
    jobs = core.library_jobs
    grant = jobs.get_grant(jobs.get(job_id)["grant_id"]) or {}
    past = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    jobs._append(jobs.grants_file, {**grant, **({"expires_at": past} if ends == "expired" else {"max_calls": 1})})
    assert jobs.grant_problem(jobs.get_grant(grant["id"]))
    jobs.recover()
    with _unreadable(core, ids[0]):
        waits = jobs.process(job_id)
        assert (waits["state"], waits["reason"]) == (PENDING, FILE_UNREADABLE) and jobs._waits(waits)

    assert _look_again(jobs, job_id)["state"] == SUCCEEDED
    assert _unplaced(core) == [] and len(sent) == 1


def test_a_saved_answer_does_not_wait_for_a_model(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, sent, job_id, ids = _stopped(server, monkeypatch, size=1)
    router, jobs = server[2], core.library_jobs
    jobs.recover()
    first = sent[0][0]
    with _unreadable(core, first):
        for model in jobs.get_grant(jobs.get(job_id)["grant_id"])["chain"]:
            router.health.record_failure("qwen", model, code="QUOTA_EXHAUSTED")
        waits = jobs.process(job_id)
        assert (waits["state"], waits["reason"]) == (PENDING, NO_MODEL_YET) and _unplaced(core) == [
            sid for sid in ids if sid != first
        ]

    waits = _look_again(jobs, job_id)

    assert waits["reason"] == NO_MODEL_YET and _unplaced(core) == [sid for sid in ids if sid != first]
    assert len(sent) == 1


def test_a_press_with_another_consent_keeps_who_gave_the_saved_answer(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    named = {"region_id": None, "new_region": "旅行"}

    def answer() -> str:
        return json.dumps({"proposals": [{"source_id": sid, **named} for sid in sent_ids[0]]})

    sent_ids: list[list[str]] = []
    core, router, _region, ids = _refined(server, monkeypatch, "甲乙")
    ag.turn_off(server[1], core.auto_growth.grant())
    monkeypatch.setattr(library_reorg, "BATCH_SIZE", 2)
    sent_ids = _record(router, _region, answer)
    jobs = core.library_jobs
    with ExitStack() as files:
        real = core.library_reorg._write

        def write(*args: Any, **kwargs: Any) -> Any:
            files.enter_context(_unreadable(core, ids[0]))
            monkeypatch.setattr(core.library_reorg, "_write", real)
            return real(*args, **kwargs)

        monkeypatch.setattr(core.library_reorg, "_write", write)
        waits = jobs.process(_new_job(core)["id"])
    scope = waits["inputs"]["scope"]
    jobs._save(waits, provider="other", naming={"status": "failed", "names": ["別的"]},
               inputs={**waits["inputs"], "scope": "other"})  # fmt: skip

    _look_again(jobs, waits["id"])

    [mine] = [p for p in core.library_reorg.pending() if p["source_id"] == ids[0]]
    assert (mine["provider"], mine["consent_scope"], mine["to"]["new_region"]) == ("qwen", scope, "旅行")


def test_a_job_row_from_before_this_loads_and_is_written(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, sent, job_id, _ids = _stopped(server, monkeypatch)
    jobs = LibraryJobs(core.library_reorg)
    _as_an_older_row(jobs, job_id)
    jobs.recover()

    assert jobs.process(job_id)["state"] == SUCCEEDED and _unplaced(core) == [] and len(sent) == 1


def _ended(jobs: LibraryJobs) -> bool:
    return jobs._thread is None or not jobs._thread.is_alive()


def _as_an_older_row(jobs: LibraryJobs, job_id: str) -> None:
    old = jobs.get(job_id) or {}
    for batch in old["batches"]:
        batch.pop("asked_with", None)
        batch.pop("skipped", None)
    jobs._append(jobs.jobs_file, old)


@pytest.mark.parametrize("older_row", [False, True])
def test_a_press_changes_nothing_of_an_answer_that_waits_whole(
    server: Any, monkeypatch: pytest.MonkeyPatch, older_row: bool
) -> None:
    def plan(*names: str) -> None:
        monkeypatch.setattr(library_reorg.LibraryReorg, "read_names", lambda _self, _text: ([*names], None))

    def answer() -> str:
        return json.dumps({"proposals": [{"source_id": sent[0][0], "region_id": None, "new_region": "旅行"}]})

    sent: list[list[str]] = []
    core, router, region, _ids = _refined(server, monkeypatch, "甲乙丙")
    ag.turn_off(server[1], core.auto_growth.grant())
    monkeypatch.setattr(library_reorg, "BATCH_SIZE", 1)
    sent = _record(router, region, answer)
    plan("旅行", "烹飪")
    jobs, job = core.library_jobs, _new_job(core)
    scope, chain = job["inputs"]["scope"], jobs.get_grant(job["grant_id"])["chain"]
    with monkeypatch.context() as p:
        p.setattr(core.library_reorg, "_write", _stop)
        with pytest.raises(_Stop):
            jobs.process(job["id"])
    jobs.recover()
    with _unreadable(core, sent[0][0]):
        for model in chain:
            router.health.record_failure("qwen", model, code="QUOTA_EXHAUSTED")
        assert jobs.process(job["id"])["reason"] == NO_MODEL_YET
        router.health.clear()
        if older_row:
            _as_an_older_row(jobs, job["id"])
        plan("烹飪", "攝影")
        pressed = _new_job(core)
        assert pressed["id"] == job["id"] and pressed["inputs"]["scope"] != scope
        jobs.process(job["id"])
        jobs._save(jobs.get(job["id"]), provider="other")

    _look_again(jobs, job["id"])

    [mine] = [p for p in core.library_reorg.pending() if p["source_id"] == sent[0][0]]
    assert (mine["provider"], mine["consent_scope"], mine["to"]["new_region"]) == ("qwen", scope, "旅行")
    assert [batch for batch in sent if sent[0][0] in batch] == [sent[0]]


def _stop(*_a: Any, **_k: Any) -> None:
    raise _Stop


def test_a_stop_right_after_the_answer_is_saved_loses_nothing(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, router, region, _ids = _refined(server, monkeypatch, "甲乙")
    ag.turn_off(server[1], core.auto_growth.grant())
    monkeypatch.setattr(library_reorg, "BATCH_SIZE", 2)
    sent, jobs = _record(router, region), core.library_jobs
    job, real = _new_job(core), jobs._append

    def append(path: Any, row: dict[str, Any]) -> dict[str, Any]:
        real(path, row)
        if row.get("answers"):
            raise _Stop
        return row

    with monkeypatch.context() as p:
        p.setattr(jobs, "_append", append)
        with pytest.raises(_Stop):
            jobs.process(job["id"])
    jobs = LibraryJobs(core.library_reorg)
    jobs.recover()

    assert jobs.process(job["id"])["state"] == SUCCEEDED and _unplaced(core) == [] and len(sent) == 1


@pytest.mark.parametrize("person", ["grant_expired", "provider_unavailable", "no_free_quota"])
def test_a_job_that_waits_for_a_person_writes_its_saved_answer_by_itself(
    server: Any, monkeypatch: pytest.MonkeyPatch, person: str
) -> None:
    core, sent, job_id, ids = _stopped(server, monkeypatch, size=1)
    jobs, first = core.library_jobs, sent[0][0]
    grant = jobs.get_grant(jobs.get(job_id)["grant_id"]) or {}
    if person == "grant_expired":
        past = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
        jobs._append(jobs.grants_file, {**grant, "expires_at": past})
    else:
        code = "AUTH_FAILED" if person == "provider_unavailable" else "QUOTA_EXHAUSTED"
        for model in grant["chain"]:
            server[2].health.record_failure("qwen", model, code=code)
    # No recover(): a job that a person started stops for each of the three.
    jobs._save(jobs.get(job_id), state=PENDING)
    with _unreadable(core, first):
        waits = jobs.process(job_id)
        assert (waits["state"], waits["reason"]) == (WAITING_APPROVAL, person)
        rows = jobs.jobs_file.read_bytes()
        assert jobs._waits(waits) and jobs._waits(waits), "one look, then the wait"
        jobs._looks.clear()
        jobs.start()
        assert _until(lambda: job_id in jobs._looks) and not _ended(jobs)
        assert jobs.jobs_file.read_bytes() == rows
    jobs._looks.clear()
    jobs.start()

    assert _until(lambda: _unplaced(core) == [sid for sid in ids if sid != first])
    assert _until(lambda: _ended(jobs)), "nothing is left to wait for"
    left = jobs.get(job_id)
    assert (left["state"], left["reason"]) == (WAITING_APPROVAL, person) and len(sent) == 1
    assert [b["status"] for b in left["batches"]] == ["done", "pending" if person == "grant_expired" else "failed"]
    assert (jobs.get_grant(grant["id"]) or {})["used_calls"] == grant["used_calls"]


def test_a_failed_job_whose_last_answer_is_written_ends_as_done(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, sent, job_id, _ids = _stopped(server, monkeypatch)
    jobs = core.library_jobs
    jobs._save(jobs.get(job_id), state=FAILED, reason="internal_error")

    jobs.start()

    assert _until(lambda: jobs.get(job_id)["state"] == SUCCEEDED) and _until(lambda: _ended(jobs))
    assert _unplaced(core) == [] and len(sent) == 1


def test_a_file_that_comes_back_during_the_write_does_not_lose_the_suggestion(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, sent, job_id, ids = _stopped(server, monkeypatch)
    jobs, real = core.library_jobs, core.library_reorg._write
    jobs.recover()
    with ExitStack() as files:
        files.enter_context(_unreadable(core, ids[0]))

        def write(*args: Any, **kwargs: Any) -> Any:
            files.close()
            return real(*args, **kwargs)

        with monkeypatch.context() as p:
            p.setattr(core.library_reorg, "_write", write)
            waits = jobs.process(job_id)
    assert _why(waits, "missing") == _why(waits, "skipped") == []

    assert _look_again(jobs, job_id)["state"] == SUCCEEDED and _unplaced(core) == [] and len(sent) == 1


@pytest.mark.parametrize("ends", ["QUOTA_EXHAUSTED", "AUTH_FAILED", "no answer"])
def test_a_job_cancelled_while_a_request_is_out_writes_no_saved_answer(
    server: Any, monkeypatch: pytest.MonkeyPatch, ends: str
) -> None:
    core, router, region, _ids = _refined(server, monkeypatch, "甲乙")
    ag.turn_off(server[1], core.auto_growth.grant())
    jobs, provider, files = core.library_jobs, router.providers["qwen"], ExitStack()
    sent = _record(router, region, lambda: files.enter_context(_unreadable(core, sent[0][0])))
    job, answers, refused = _new_job(core), provider.generate_request, []

    def second_refused(req: Any, model: str | None = None) -> ModelResponse:
        if '"proposals"' not in (req.system or "") or not sent:
            return answers(req, model)
        refused.append(req)
        jobs.cancel(job["id"])
        return ModelResponse(
            text="",
            provider="qwen",
            model=model or "",
            status="error",
            error_code="TIMEOUT" if ends == "no answer" else ends,
            usage={},
        )

    monkeypatch.setattr(provider, "generate_request", second_refused)
    routed = router.generate_request

    def lost(req: Any, **kwargs: Any) -> Any:
        response = routed(req, **kwargs)
        if ends == "no answer" and refused:
            raise RuntimeError("connection lost")
        return response

    monkeypatch.setattr(router, "generate_request", lost)
    with files:
        left = jobs.process(job["id"])
    assert refused and "answered" in [b["status"] for b in left["batches"]]
    assert left["state"] == CANCELLED
    before = _unplaced(core)
    jobs._looks.clear()
    jobs.start()

    assert _until(lambda: _ended(jobs)), "nothing of a cancelled job waits"
    assert _unplaced(core) == before and sent[0][0] in before and jobs.get(job["id"]) == left


@pytest.mark.parametrize("found", ["sent", "ambiguous", "write_failed"])
def test_an_older_row_with_its_answer_saved_is_never_sent_again(
    server: Any, monkeypatch: pytest.MonkeyPatch, found: str
) -> None:
    core, sent, job_id, _ids = _stopped(server, monkeypatch)
    _as_an_older_row(core.library_jobs, job_id)
    old = core.library_jobs.get(job_id)
    old["batches"][0].update(status="failed" if found == "write_failed" else found, reason=found)
    if found != "sent":
        old.update(state="PARTIAL" if found == "ambiguous" else FAILED, reason="request_sent_no_answer: old text")
    core.library_jobs._append(core.library_jobs.jobs_file, old)
    jobs = LibraryJobs(core.library_reorg)
    jobs.recover()
    if found != "sent":
        assert jobs.process(job_id)["state"] == old["state"], "it waits for the person, as before"
        assert jobs.retry_offer(jobs.get(job_id) or {})["resend_batches"] == 0, "nothing is paid for again"
        jobs.retry(job_id)

    assert jobs.process(job_id)["state"] == SUCCEEDED and _unplaced(core) == [] and len(sent) == 1


def test_a_press_plans_no_request_for_an_older_row_with_its_answer_saved(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, sent, job_id, ids = _stopped(server, monkeypatch, size=1)
    jobs = core.library_jobs
    old = jobs.get(job_id)
    old["batches"][0].update(status="ambiguous", reason="ambiguous")
    jobs._append(jobs.jobs_file, {**old, "state": "PARTIAL", "reason": "request_sent_no_answer: old text"})
    [other] = [sid for sid in ids if sid != sent[0][0]]

    offer = jobs.preview()
    assert (offer["source_ids"], jobs.resend_batches(offer["source_ids"])) == ([other], 0)
    assert offer["saved_job"] is None, "a request is left to send"
    assert _new_job(core)["id"] == job_id and jobs.process(job_id)["state"] == SUCCEEDED

    assert _unplaced(core) == [] and sent == [[sent[0][0]], [other]]


@pytest.mark.parametrize("state", [PENDING, WAITING_APPROVAL])
def test_a_paid_answer_survives_failed_local_writes(server: Any, monkeypatch: pytest.MonkeyPatch, state: str) -> None:
    core, sent, job_id, _ids = _stopped(server, monkeypatch)
    jobs, tries = core.library_jobs, []

    def held(*_a: Any, **_k: Any) -> None:
        tries.append(1)
        raise PermissionError("held by another program")

    jobs._save(jobs.get(job_id), state=state, reason=None if state == PENDING else "grant_expired")
    with monkeypatch.context() as p:
        p.setattr(core.library_reorg, "_write", held)
        jobs.start()
        assert _until(lambda: len(tries) >= 3)
        time.sleep(1.5)
        assert len(tries) == 3, "the next look comes later"
        left = jobs.get(job_id)
        assert (left["state"], left["reason"]) == (state, FILE_UNREADABLE if state == PENDING else "grant_expired")
        assert [b["status"] for b in left["batches"]] == ["answered"]
    jobs._looks.clear()
    jobs.start()

    assert _until(lambda: jobs.get(job_id)["state"] == SUCCEEDED) and _unplaced(core) == [] and len(sent) == 1
    assert _until(lambda: _ended(jobs))


@pytest.mark.parametrize("full", ["before the run", "during the run"])
def test_a_full_disk_does_not_spin_and_keeps_the_paid_answer(
    server: Any, monkeypatch: pytest.MonkeyPatch, full: str
) -> None:
    core, sent, job_id, _ids = _stopped(server, monkeypatch)
    jobs = core.library_jobs
    jobs.recover()
    real, tries, disk = jobs._append, [], {"full": full == "before the run"}

    def write(*_a: Any, **_k: Any) -> None:
        disk["full"] = True
        raise OSError(errno.ENOSPC, "disk full")

    def append(path: Any, row: dict[str, Any]) -> dict[str, Any]:
        if disk["full"]:
            tries.append(1)
            raise OSError(errno.ENOSPC, "disk full")
        return real(path, row)

    monkeypatch.setattr(jobs, "_append", append)
    with monkeypatch.context() as p:
        p.setattr(core.library_reorg, "_write", write)
        jobs.start()
        assert _until(lambda: bool(tries))
        time.sleep(1.5)
        assert len(tries) <= 3 and not _ended(jobs)
    disk["full"] = False
    jobs._looks.clear()
    jobs.start()

    assert _until(lambda: jobs.get(job_id)["state"] == SUCCEEDED) and _unplaced(core) == [] and len(sent) == 1
    assert _until(lambda: _ended(jobs))


class _Disk:
    """Refuses the next `left` rows of the organise jobs."""

    def __init__(self, jobs: LibraryJobs, patch: pytest.MonkeyPatch) -> None:
        self.left, self.refused, self._real = 0.0, 0, jobs._append
        patch.setattr(jobs, "_append", self._append)

    def _append(self, path: Any, row: dict[str, Any]) -> dict[str, Any]:
        if self.left:
            self.left -= 1
            self.refused += 1
            raise OSError(errno.ENOSPC, "disk full")
        return self._real(path, row)


@pytest.mark.parametrize("full", [False, True])
@pytest.mark.parametrize("answer", ["names", "suggestions"])
def test_an_answer_whose_row_is_refused_goes_on_by_itself_without_another_request(
    server: Any, monkeypatch: pytest.MonkeyPatch, answer: str, full: bool
) -> None:
    core, router, region, _ids = _refined(server, monkeypatch, "甲乙")
    ag.turn_off(server[1], core.auto_growth.grant())
    monkeypatch.setattr(library_reorg.LibraryReorg, "read_names", lambda _self, _text: (["旅行"], None))
    jobs, provider, asked = core.library_jobs, router.providers["qwen"], []
    disk, sent = _Disk(jobs, monkeypatch), _record(router, region)
    answers = provider.generate_request

    def generate(req: Any, model: str | None = None) -> ModelResponse:
        out: ModelResponse = answers(req, model)
        asked.append("suggestions" if '"proposals"' in (req.system or "") else "names")
        if asked.count(answer) == 1 and asked[-1] == answer:
            disk.left = math.inf if full else 1
        return out

    monkeypatch.setattr(provider, "generate_request", generate)
    job = _new_job(core)
    jobs.start()
    assert _until(lambda: disk.refused >= (2 if full else 1))
    disk.left = 0

    assert _until(lambda: jobs.get(job["id"])["state"] == SUCCEEDED), "nobody asks for it"
    assert _unplaced(core) == [] and asked == ["names", "suggestions", "suggestions"] and len(sent) == 2
    assert jobs.get_grant(job["grant_id"])["used_calls"] == 3
    assert jobs.get(job["id"])["naming"]["names"] == ["旅行"]


def test_a_refused_row_does_not_lose_the_answer_when_a_source_was_left_out_of_the_request(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, router, region, ids = _refined(server, monkeypatch, "甲乙")
    ag.turn_off(server[1], core.auto_growth.grant())
    monkeypatch.setattr(library_reorg, "BATCH_SIZE", 2)
    jobs, files, charge = core.library_jobs, ExitStack(), core.library_jobs._charge
    disk = _Disk(jobs, monkeypatch)
    sent = _record(router, region, lambda: setattr(disk, "left", 1))
    job = _new_job(core)

    def lost_as_it_leaves(*args: Any, **kwargs: Any) -> None:
        monkeypatch.setattr(jobs, "_charge", charge)
        files.enter_context(_unreadable(core, ids[0]))
        charge(*args, **kwargs)

    monkeypatch.setattr(jobs, "_charge", lost_as_it_leaves)
    with files:
        jobs.start()
        assert _until(lambda: jobs.get(job["id"])["reason"] == FILE_UNREADABLE)
        assert disk.refused == 1 and sent == [[ids[1]]]
    assert _unplaced(core) == [ids[0]]

    assert _until(lambda: jobs.get(job["id"])["state"] == SUCCEEDED)
    assert _unplaced(core) == [] and sent == [[ids[1]], [ids[0]]]


def test_a_cancel_while_the_answer_cannot_be_saved_holds(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, router, region, ids = _refined(server, monkeypatch, "甲乙")
    ag.turn_off(server[1], core.auto_growth.grant())
    monkeypatch.setattr(library_reorg, "BATCH_SIZE", 2)
    jobs, disk = core.library_jobs, _Disk(core.library_jobs, monkeypatch)
    sent = _record(router, region, lambda: setattr(disk, "left", math.inf))
    job = _new_job(core)
    jobs.start()
    assert _until(lambda: disk.refused >= 2)
    disk.left = 0

    assert jobs.cancel(job["id"])["state"] == RUNNING

    assert _until(lambda: _ended(jobs)) and jobs.get(job["id"])["state"] == CANCELLED
    assert sorted(_unplaced(core)) == sorted(ids) and len(sent) == 1


def test_no_naming_request_leaves_after_a_cancel(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, _sent, job_id, _ids = _stopped(server, monkeypatch, size=1)
    jobs, write, asked = core.library_jobs, core.library_reorg._write, []
    job = jobs._save(jobs.get(job_id), state=PENDING, naming={"status": "pending"})
    grant = jobs.get_grant(job["grant_id"]) or {}
    more = {"max_calls": 9, "max_tokens": 10**7, "plan": {**grant["plan"], "naming_calls": 1}}
    jobs._append(jobs.grants_file, {**grant, **more})

    def cancelled(*args: Any, **kwargs: Any) -> Any:
        jobs.cancel(job_id)
        return write(*args, **kwargs)

    monkeypatch.setattr(core.library_reorg, "_write", cancelled)
    monkeypatch.setattr(server[2].providers["qwen"], "generate_request", lambda *a, **_k: asked.append(a))

    assert jobs.process(job_id)["state"] == CANCELLED and asked == []


def test_a_cancelled_run_whose_request_was_lost_in_a_stop_ends_as_cancelled(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, _sent, job_id, _ids = _stopped(server, monkeypatch, size=1)
    jobs = core.library_jobs
    first, second = jobs.get(job_id)["batches"]
    jobs._save(jobs.get(job_id), batches=[first, {**second, "status": "sent", "calls": 1}])
    jobs.cancel(job_id)

    jobs = LibraryJobs(core.library_reorg)
    jobs.recover()

    assert (jobs.get(job_id) or {})["state"] == CANCELLED


@pytest.mark.parametrize("ended", [False, True])
@pytest.mark.parametrize("found", ["ambiguous", "write_failed"])
def test_the_screen_is_told_that_an_older_row_only_has_to_be_written(
    server: Any, monkeypatch: pytest.MonkeyPatch, found: str, ended: bool
) -> None:
    core, sent, job_id, _ids = _stopped(server, monkeypatch)
    jobs = core.library_jobs
    _as_an_older_row(jobs, job_id)
    old = jobs.get(job_id)
    old["batches"][0].update(status="failed" if found == "write_failed" else found, reason=found)
    state, reason = ("PARTIAL", "request_sent_no_answer: x") if found == "ambiguous" else (FAILED, "batches_failed")
    jobs._append(jobs.jobs_file, {**old, "state": state, "reason": reason})
    if ended:
        jobs.revoke(old["grant_id"])

    _status, body = ag.http("GET", f"{server[1]}/v1/library/jobs/{job_id}")

    shown = body["job"]
    assert (shown["state"], shown["reason"], shown["batches"][0]["status"]) == (FAILED, "batches_failed", "answered")
    assert (shown["retryable"], shown["resend_batches"]) == (True, 0) and "checkpoint" not in shown
    assert jobs.preview()["saved_job"] == job_id
    assert jobs.get(job_id)["state"] == state, "showing it changes nothing"
    jobs.retry(job_id)
    assert jobs.process(job_id)["state"] == SUCCEEDED and _unplaced(core) == [] and len(sent) == 1
    assert jobs.preview()["saved_job"] is None
