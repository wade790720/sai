"""A source that waits is organised by itself once it can be, whatever kept it waiting, and a request that did not leave
is not counted, written as sent, or named as lost.

Synthetic providers on the real router. No network, no keys, no paid calls.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from sai.knowledge import library_reorg
from sai.knowledge.ingestion.stored import CollectionBusy
from sai.knowledge.library_jobs import CANCELLED, FILE_UNREADABLE, PARTIAL, PENDING, READ_FAILED, RUNNING, SUCCEEDED
from sai.knowledge.library_reorg import ReorgError
from sai.models.schema import ModelResponse
from sai.runtime.server import _build_core
from tests.knowledge import test_auto_growth as ag
from tests.knowledge.test_intake_collection import http, post
from tests.knowledge.test_lib_grant_chain_001 import CHAIN, _router, _setup
from tests.knowledge.test_library_reorg import _region
from tests.knowledge.test_sai229_chain_refusals import (
    _cut_off,
    _new_job,
    _placed_by,
    _press,
    _unplaced,
    _wait_is_over,
)
from tests.knowledge.test_sai681_organize_places_unplaced import _answer_organize
from tests.knowledge.test_sai683_import_edges import _held_by_another_program
from tests.knowledge.test_sai736_paid_batch_once import NOT_JSON, _record
from tests.knowledge.test_sai_718_unreadable_collection_file import _forget, _path

server = ag.server  # the runtime fixture of test_auto_growth


@contextmanager
def _unreadable(core: Any, *source_ids: str) -> Iterator[None]:
    """Sai started while another program holds the collection files of these sources."""
    _forget(core)
    with pytest.MonkeyPatch.context() as patch:
        for sid in source_ids:
            cid = sid.removeprefix("source.ingest.").partition("-")[0]
            _held_by_another_program(patch, _path(core, cid))
        yield


def _refined(server: Any, monkeypatch: pytest.MonkeyPatch, titles: str) -> tuple[Any, Any, Any, list[str]]:
    """Each source came in its own import and has its 筆記. Organising has not started."""
    monkeypatch.setattr(library_reorg, "BATCH_SIZE", 1)
    core, base, router = server
    region = _region(core, "健康")
    ag.turn_on(base)
    ids = [sid for n, title in enumerate(titles) for sid in ag.import_files(base, {f"{n}.html": title})]
    ag.drain(core)
    del core.auto_growth._queue_organize
    return core, router, region, ids


def _until(done: Callable[[], bool]) -> bool:
    end = time.monotonic() + 20
    while not done() and time.monotonic() < end:
        time.sleep(0.05)
    return done()


# 1
def test_a_source_turned_on_again_is_organised_without_another_file(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, router, region, [first, second] = _refined(server, monkeypatch, "甲乙")
    asked = _answer_organize(router, _placed_by(region))
    assert post(server[1], f"/v1/library/sources/{second}/deactivate", {})[0] == 200
    ag.drain(core)
    assert asked == [first]

    assert post(server[1], f"/v1/knowledge/{second.removeprefix('source.ingest.')}/activate", {})[0] == 200
    ag.drain(core)

    assert asked == [first, second] and _unplaced(core) == []


# 2
def test_what_a_stopped_job_held_from_a_waiting_run_is_organised(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, router, region, ids = _refined(server, monkeypatch, "甲乙")
    asked = _answer_organize(router, _placed_by(region))
    assert core.auto_growth._queue_organize() is not None
    job = _new_job(core)
    ag.drain(core)
    assert asked == []

    assert core.library_jobs.cancel(job["id"])["state"] == CANCELLED
    ag.drain(core)

    assert sorted(asked) == sorted(ids) and _unplaced(core) == []


# 3
def test_a_source_whose_file_becomes_readable_gets_its_region(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, router, region, [held, other] = _refined(server, monkeypatch, "甲乙")
    asked = _answer_organize(router, _placed_by(region))
    with _unreadable(core, held):
        ag.drain(core)
        assert asked == [other]

    ag.drain(core)

    assert asked == [other, held] and _unplaced(core) == []


def test_a_suggestion_for_a_source_whose_file_is_unreadable_waits_for_it(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, router, region, [sid] = _refined(server, monkeypatch, "甲")
    _answer_organize(router, _placed_by(region))
    with monkeypatch.context() as patch:
        patch.setattr(core.library_reorg, "place_unplaced", list)
        ag.drain(core)
    with _unreadable(core, sid):
        ag.drain(core)

    ag.drain(core)

    assert core.library.page(sid)["primary_region"]["id"] == region.id


# 4
def test_include_all_takes_the_documents_of_a_file_that_was_unreadable_when_it_was_turned_on(server: Any) -> None:
    core, base, router = server
    [held] = ag.import_files(base, {"a.html": "甲"})
    [other] = ag.import_files(base, {"b.html": "乙"})
    with _unreadable(core, held):
        ag.turn_on(base, include="all")
        ag.drain(core)
        assert ag.view(base, other)["refine"]["state"] == "done"
        sent = len(router.providers["qwen"].calls)

    ag.drain(core)

    assert ag.view(base, held)["refine"]["state"] == "done" and len(router.providers["qwen"].calls) == 2 * sent
    ag.drain(core)
    assert len(router.providers["qwen"].calls) == 2 * sent, "each document is queued once"


# 5
def test_a_batch_whose_file_is_unreadable_waits_and_goes_out_after_it(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, router, region, [held, other] = _refined(server, monkeypatch, "甲乙")
    core.auto_growth._queue_organize = lambda: None
    asked = _answer_organize(router, _placed_by(region))
    jobs, job = core.library_jobs, _new_job(core)
    with _unreadable(core, held):
        waits = jobs.process(job["id"])
        assert (waits["state"], waits["reason"]) == (PENDING, FILE_UNREADABLE) and asked == [other]
        assert jobs.get_grant(waits["grant_id"])["used_calls"] <= 2, "the batch that waits is not charged"
        rows = jobs.jobs_file.read_bytes()
        jobs.start()
        jobs._wake.set()
        time.sleep(0.5)
        assert jobs.jobs_file.read_bytes() == rows, "a job that waits is not tried in a loop"

    jobs._wake.set()

    assert _until(lambda: jobs.get(job["id"])["state"] == SUCCEEDED)
    assert asked == [other, held] and _unplaced(core) == []


def test_a_job_that_waits_for_a_file_does_not_hold_up_other_sources(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, router, region, [held] = _refined(server, monkeypatch, "甲")
    asked = _answer_organize(router, _placed_by(region))
    job = _new_job(core)
    [new] = ag.import_files(server[1], {"new.html": "乙"})
    with _unreadable(core, held):
        core.library_jobs.process(job["id"])
        ag.drain(core)
    assert asked == [new]


# 6
@pytest.mark.parametrize("state", [PENDING, RUNNING])
def test_a_job_that_a_stop_interrupted_goes_on_after_a_start(
    server: Any, monkeypatch: pytest.MonkeyPatch, state: str
) -> None:
    core, router, region, [sid] = _refined(server, monkeypatch, "甲")
    asked = _answer_organize(router, _placed_by(region))
    jobs = core.library_jobs
    job = jobs._save(_new_job(core), state=state)
    jobs.recover()
    assert asked == [] and jobs._thread is None, "only the live server starts the work"

    core.workers.start()
    try:
        assert _until(lambda: jobs.get(job["id"])["state"] == SUCCEEDED)
    finally:
        core.workers.stop()
    assert asked == [sid]


@pytest.mark.parametrize("gone", ["revoked", "sent"])
def test_a_start_sends_nothing_that_was_sent_or_has_no_grant(
    server: Any, monkeypatch: pytest.MonkeyPatch, gone: str
) -> None:
    core, router, region, [_sid] = _refined(server, monkeypatch, "甲")
    core.auto_growth._queue_organize = lambda: None
    asked = _answer_organize(router, _placed_by(region))
    jobs = core.library_jobs
    job = jobs._save(_new_job(core), state=RUNNING)
    if gone == "sent":
        jobs._batch(job, 0, status="sent", calls=1)
    else:
        jobs.revoke(job["grant_id"])
    jobs.recover()

    core.workers.start()
    try:
        assert _until(lambda: jobs.get(job["id"])["state"] not in (PENDING, RUNNING))
        assert _until(lambda: jobs._thread is None)
    finally:
        core.workers.stop()
    assert asked == []


def test_building_a_runtime_starts_no_organise_job() -> None:
    assert _build_core(prefer_mock=True).library_jobs._thread is None


# 7
def test_a_press_says_when_the_rest_only_cannot_be_sent_now(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, router, region, [sid] = _refined(server, monkeypatch, "甲")
    base, seen = server[1], []

    def press() -> None:
        view = http("GET", f"{base}/v1/library/reorganize/preview")[1]
        with pytest.raises(ReorgError) as refused:
            _new_job(core)
        seen.append((view["count"], view["busy"], refused.value.code))

    _answer_organize(router, _placed_by(region, press))
    with _unreadable(core, sid):
        press()
    ag.drain(core)
    press()

    assert seen == [(0, 1, "sources_busy"), (0, 1, "sources_busy"), (0, 0, "nothing_to_organize")]


def test_a_placed_source_whose_file_is_unreadable_is_not_waiting(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, router, region, [sid] = _refined(server, monkeypatch, "甲")
    _answer_organize(router, _placed_by(region))
    ag.drain(core)
    with _unreadable(core, sid):
        assert core.library_jobs.preview()["busy"] == 0


# 8
def test_a_retry_that_does_not_leave_is_not_counted(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, router, region, [sid] = _refined(server, monkeypatch, "甲")
    jobs = core.library_jobs

    def taken_away() -> str:
        assert post(server[1], f"/v1/library/sources/{sid}/deactivate", {})[0] == 200
        return NOT_JSON

    sent = _record(router, region, taken_away)
    done = jobs.process(_new_job(core)["id"])

    grant = jobs.get_grant(done["grant_id"])
    assert len(sent) == 1 and done["batches"][0]["calls"] == grant["used_calls"] == 1
    assert grant["used_tokens_est"] == done["batches"][0]["tokens_est"]


# 9
def test_a_resumed_batch_that_sends_nothing_keeps_the_record_of_its_paid_call(tmp_path: Path) -> None:
    router = _router({"qwen-a": "TIMEOUT"})
    jobs, reorg = _setup(tmp_path, router)
    _grant, first = _press(jobs, reorg)
    paid = first["batches"][0]
    assert [(a["model"], a["error_code"]) for a in paid["attempts"]] == [("qwen-a", "TIMEOUT")] and paid["calls"] == 1
    for model in CHAIN:
        router.health.record_failure("qwen", model, code="QUOTA_EXHAUSTED")

    again = jobs.process(jobs.retry(first["id"])["id"])

    batch = again["batches"][0]
    assert len(router.providers["qwen"].calls) == 1
    assert batch["attempts"][0] == paid["attempts"][0] and batch["calls"] == 1
    assert [a["model"] for a in batch["attempts"][1:]] == CHAIN


# 10
def test_a_read_that_fails_before_the_request_leaves_is_not_an_unknown_outcome(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, router, region, ids = _refined(server, monkeypatch, "甲乙")
    core.auto_growth._queue_organize = lambda: None
    asked = _answer_organize(router, _placed_by(region))
    jobs, job = core.library_jobs, _new_job(core)
    jobs._save(job, naming=None)
    read, fails = core.library.taken_away, [None]

    def taken_away(source_ids: list[str]) -> Any:
        if len(source_ids) == 1 and fails:
            fails.pop()
            raise CollectionBusy("col_x.json")
        return read(source_ids)

    monkeypatch.setattr(core.library, "taken_away", taken_away)
    done = jobs.process(job["id"])

    assert done["state"] == PARTIAL and done["reason"] == "batches_failed"
    assert [(b["status"], b.get("reason"), b["calls"]) for b in done["batches"]] == [
        ("failed", READ_FAILED, 0),
        ("done", None, 1),
    ]
    assert jobs.get_grant(done["grant_id"])["used_calls"] == 1
    del core.auto_growth._queue_organize
    ag.drain(core)
    assert sorted(asked) == sorted(ids), "what did not leave is still organised by itself"


# 11
def test_a_press_whose_last_count_cannot_be_written_is_not_uncertain_after_a_start(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, base, _ = server
    ag.turn_on(base)
    [sid] = ag.import_files(base, {"a.html": "甲"})
    ag.drain(core)
    auto = core.auto_growth
    with monkeypatch.context() as patch:

        def full(*_a: Any) -> None:
            raise OSError("disk full")

        patch.setattr(auto, "settle", full)
        status, _body = post(base, "/v1/essence", {"source_ids": [sid], "standing": True})
        assert status == 200
    auto.release()
    ag.drain(core)

    assert ag.shown(base)["uncertain"] == []


# SAI-736 review
def test_a_batch_another_job_lost_is_announced(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, router, region, _ids = _refined(server, monkeypatch, "甲乙")
    jobs = core.library_jobs
    sent = _record(router, region, lambda: None, _cut_off)
    lost = jobs.process(_new_job(core)["id"])
    assert lost["state"] == PARTIAL and jobs.cancel(lost["id"])["state"] == CANCELLED

    view = http("GET", f"{server[1]}/v1/library/reorganize/preview")[1]

    assert view["source_ids"] == sent[1] and view["resend_batches"] == 1


def test_a_lost_batch_whose_source_the_person_placed_is_not_announced(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, router, region, [sid] = _refined(server, monkeypatch, "甲")
    jobs = core.library_jobs
    _record(router, region, _cut_off)
    lost = jobs.process(_new_job(core)["id"])
    assert jobs.retry_offer(lost) == {"retryable": True, "resend_batches": 1, "asked_before": 0, "asked_times": 1}

    core.library.move_to_region(sid, region.id)

    assert jobs.retry_offer(lost)["resend_batches"] == 0


def test_a_batch_every_model_refused_is_not_announced_as_paid(tmp_path: Path) -> None:
    router = _router(dict.fromkeys(CHAIN, "RATE_LIMITED"))
    jobs, reorg = _setup(tmp_path, router)
    _grant, refused = _press(jobs, reorg)
    assert refused["batches"][0]["calls"] == 1 and refused["batches"][0]["refused"] is True
    jobs.cancel(refused["id"])

    assert jobs.resend_batches(reorg.preview()["source_ids"]) == 0

    # A row from before `refused` was written says nothing about what came back, so it counts.
    old = [{k: v for k, v in b.items() if k != "refused"} for b in refused["batches"]]
    jobs._save(jobs.get(refused["id"]), batches=old)
    assert jobs.resend_batches(reorg.preview()["source_ids"]) == 1


def test_a_failed_organise_run_starts_again_later_and_not_at_once(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, router, region, [sid] = _refined(server, monkeypatch, "甲")
    asked = _answer_organize(router, _placed_by(region))
    tried: list[int] = []

    def broken(*_a: Any, **_kw: Any) -> ModelResponse:
        tried.append(1)
        raise CollectionBusy("col_x.json")

    with monkeypatch.context() as patch:
        patch.setattr(core.library_reorg, "build_request", broken)
        ag.drain(core)
        ag.drain(core)
        assert len(tried) == 1 and asked == []

    _wait_is_over(core, router)
    ag.drain(core)

    assert asked == [sid]
