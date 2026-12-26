"""A job that waits for a model or a file goes on by itself, once, and what one failed run left does not hold up others.

Synthetic providers on the real router. No network, no keys, no paid calls.
"""

from __future__ import annotations

import time
from contextlib import nullcontext
from itertools import pairwise
from typing import Any

import pytest

from sai.knowledge import job_loop, library_reorg
from sai.knowledge.ingestion.stored import CollectionBusy
from sai.knowledge.library_jobs import (
    CANCELLED,
    FILE_UNREADABLE,
    NO_MODEL_YET,
    PENDING,
    READ_FAILED,
    RUNNING,
    SUCCEEDED,
    WAITING_APPROVAL,
)
from tests.knowledge import test_auto_growth as ag
from tests.knowledge.test_intake_collection import post
from tests.knowledge.test_sai229_chain_refusals import _new_job, _placed_by, _unplaced
from tests.knowledge.test_sai681_organize_places_unplaced import _answer_organize
from tests.knowledge.test_sai738_missed_pickup import _refined, _unreadable, _until

server = ag.server  # the runtime fixture of test_auto_growth


def _no_model(router: Any, patch: pytest.MonkeyPatch, why: str) -> None:
    """The provider does not answer its probe yet, or each model still cools down from before the start."""
    if why == "provider":
        patch.setattr(router, "eligible_providers", lambda **_kw: [])
    else:
        patch.setattr(router, "route_refusal", lambda _provider, _model: why)


def _interrupted(core: Any) -> dict[str, Any]:
    jobs = core.library_jobs
    job = jobs._save(_new_job(core), state=RUNNING)
    jobs.recover()
    return job


@pytest.mark.parametrize("why", ["provider", "RATE_LIMITED", "TIMEOUT", "QUOTA_EXHAUSTED"])
def test_a_job_a_stop_interrupted_waits_for_a_model_and_then_goes_on_once(
    server: Any, monkeypatch: pytest.MonkeyPatch, why: str
) -> None:
    core, router, region, [sid] = _refined(server, monkeypatch, "甲")
    core.auto_growth._queue_organize = lambda: None
    monkeypatch.setattr(job_loop, "MODEL_WAIT_S", 0.05)
    asked = _answer_organize(router, _placed_by(region))
    jobs, job = core.library_jobs, _interrupted(core)

    def state() -> tuple[str, str | None]:
        jobs._wake.set()  # the loop looks every 5 seconds without it
        now = jobs.get(job["id"])
        return now["state"], now["reason"]

    with monkeypatch.context() as patch:
        _no_model(router, patch, why)
        jobs.start()
        assert _until(lambda: state() == (PENDING, NO_MODEL_YET))
        rows = jobs.jobs_file.read_bytes()
        assert not _until_for(0.5, lambda: state() != (PENDING, NO_MODEL_YET))
        assert jobs.jobs_file.read_bytes() == rows and asked == [], "a look writes and sends nothing"
        assert not jobs.working() and jobs.job_sources() == {sid}

    assert _until(lambda: state()[0] == SUCCEEDED)
    ag.drain(core)
    assert asked == [sid] and _unplaced(core) == []


def test_a_look_that_fails_does_not_end_the_wait(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, router, region, [sid] = _refined(server, monkeypatch, "甲")
    core.auto_growth._queue_organize = lambda: None
    monkeypatch.setattr(job_loop, "MODEL_WAIT_S", 0.05)
    asked = _answer_organize(router, _placed_by(region))
    jobs, job = core.library_jobs, _interrupted(core)
    real = jobs._waits
    failed: list[str] = []

    def held_once(row: dict[str, Any]) -> bool:
        if row.get("reason") == NO_MODEL_YET and not failed:
            failed.append(row["id"])
            raise PermissionError("another program holds grants.jsonl")
        return bool(real(row))

    monkeypatch.setattr(jobs, "_waits", held_once)
    with monkeypatch.context() as patch:
        _no_model(router, patch, "provider")
        jobs.start()
        assert _until(lambda: jobs._wake.set() or bool(failed))
    assert _until(lambda: jobs._wake.set() or jobs.get(job["id"])["state"] == SUCCEEDED)
    assert asked == [sid]


@pytest.mark.parametrize("waits_for", [FILE_UNREADABLE, NO_MODEL_YET])
def test_a_cancel_that_arrives_as_the_wait_begins_is_carried_out(
    server: Any, monkeypatch: pytest.MonkeyPatch, waits_for: str
) -> None:
    core, router, _region, [sid] = _refined(server, monkeypatch, "甲")
    jobs, job = core.library_jobs, _interrupted(core)
    if waits_for == NO_MODEL_YET:
        _no_model(router, monkeypatch, "provider")
    name = "_no_model_yet" if waits_for == NO_MODEL_YET else "_place"
    real = getattr(jobs, name)

    def cancelled_meanwhile(*args: Any) -> Any:
        jobs.cancel(job["id"])
        return real(*args)

    monkeypatch.setattr(jobs, name, cancelled_meanwhile)
    with _unreadable(core, sid) if waits_for == FILE_UNREADABLE else nullcontext():
        done = jobs.process(job["id"])
    assert (done["state"], jobs.get(job["id"])["state"]) == (CANCELLED, CANCELLED) and jobs.job_sources() == set()


def _until_for(seconds: float, done: Any) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if done():
            return True
        time.sleep(0.02)
    return False


@pytest.mark.parametrize("why", ["AUTH_FAILED", "a person pressed"])
def test_a_job_that_needs_a_person_stops_when_no_model_can_answer(
    server: Any, monkeypatch: pytest.MonkeyPatch, why: str
) -> None:
    core, router, _region, _ids = _refined(server, monkeypatch, "甲")
    pressed = why == "a person pressed"
    job = _new_job(core) if pressed else _interrupted(core)
    _no_model(router, monkeypatch, "provider" if pressed else why)

    done = core.library_jobs.process(job["id"])

    assert (done["state"], done["reason"]) == (WAITING_APPROVAL, "provider_unavailable")


def test_the_looks_for_a_model_get_rarer(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, router, _region, _ids = _refined(server, monkeypatch, "甲")
    _no_model(router, monkeypatch, "provider")
    jobs, job = core.library_jobs, _interrupted(core)
    waits = jobs.process(job["id"])
    jobs._looks.clear()
    looks: list[float] = []
    clock = [1000.0]
    real = jobs._no_model_yet

    def look(row: dict[str, Any]) -> bool:
        looks.append(clock[0])
        return bool(real(row))

    monkeypatch.setattr(jobs, "_no_model_yet", look)
    monkeypatch.setattr(job_loop.time, "monotonic", lambda: clock[0])
    while clock[0] < 1000 + 3600:
        assert jobs._waits(waits)
        clock[0] += 5
    assert looks[:5] == [1000, 1005, 1015, 1035, 1075] and len(looks) < 20
    assert max(b - a for a, b in pairwise(looks)) == job_loop.MODEL_WAIT_CAP_S


@pytest.mark.parametrize("waits_for", [FILE_UNREADABLE, NO_MODEL_YET])
def test_a_job_that_waits_says_so_when_its_grant_ends(
    server: Any, monkeypatch: pytest.MonkeyPatch, waits_for: str
) -> None:
    core, router, _region, [sid] = _refined(server, monkeypatch, "甲")
    jobs, job = core.library_jobs, _interrupted(core)
    if waits_for == NO_MODEL_YET:
        _no_model(router, monkeypatch, "provider")
    with _unreadable(core, *([sid] if waits_for == FILE_UNREADABLE else [])):
        waits = jobs.process(job["id"])
        assert waits["reason"] == waits_for and jobs._waits(waits)
        jobs._looks.clear()
        grant = jobs.get_grant(job["grant_id"])
        jobs._append(jobs.grants_file, {**grant, "expires_at": "2020-01-01T00:00:00+00:00"})

        assert not jobs._waits(waits)
        done = jobs.process(job["id"])

    assert (done["state"], done["reason"]) == (WAITING_APPROVAL, "grant_expired")
    assert jobs.job_sources() == set(), "the standing run may take the source"


def test_a_source_a_job_keeps_while_it_waits_for_a_file_is_sent_once(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, router, region, [held, other] = _refined(server, monkeypatch, "甲乙")
    asked = _answer_organize(router, _placed_by(region))
    jobs, job = core.library_jobs, _new_job(core)
    with _unreadable(core, held):
        assert jobs.process(job["id"])["reason"] == FILE_UNREADABLE
        ag.drain(core)
    ag.drain(core)  # the file can be read, and the job has not looked yet
    assert asked == [other], "the queue leaves the source to the job"

    assert jobs.process(job["id"])["state"] == SUCCEEDED
    ag.drain(core)

    assert asked == [other, held] and _unplaced(core) == []


@pytest.mark.parametrize("gone", ["deactivate", "copy"])
def test_an_unreadable_source_that_no_run_would_take_is_not_said_to_wait(
    server: Any, monkeypatch: pytest.MonkeyPatch, gone: str
) -> None:
    core, router, region, [first, second] = _refined(server, monkeypatch, "甲甲" if gone == "copy" else "甲乙")
    _answer_organize(router, _placed_by(region))
    if gone == "deactivate":
        assert post(server[1], f"/v1/library/sources/{second}/deactivate", {})[0] == 200
    ag.drain(core)
    assert core.library.page(first)["primary_region"]["id"] == region.id
    with _unreadable(core, second):
        assert second in core.library.hidden_rows()
        assert core.library_jobs.preview()["busy"] == 0


def _broken_organise(core: Any, patch: pytest.MonkeyPatch, rounds: int) -> None:
    def broken(*_a: Any, **_kw: Any) -> Any:
        raise PermissionError("x")

    patch.setattr(core.library_reorg, "build_request", broken)
    for _ in range(rounds):
        core.auto_growth._spaced = {sid: (tries, 0.0) for sid, (tries, _at) in core.auto_growth._spaced.items()}
        ag.drain(core)


def test_new_material_does_not_wait_behind_a_source_whose_run_failed(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, router, region, [old] = _refined(server, monkeypatch, "甲")
    asked = _answer_organize(router, _placed_by(region))
    with monkeypatch.context() as patch:
        _broken_organise(core, patch, 8)
    assert core.auto_growth._spaced[old][0] == 8

    [new] = ag.import_files(server[1], {"new.html": "乙"})
    ag.drain(core)

    assert asked == [new], "the source whose runs failed still waits"
    assert core.auto_growth._spaced[old][0] == 8


def test_turning_the_switch_off_and_on_starts_again(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, router, region, [sid] = _refined(server, monkeypatch, "甲")
    asked = _answer_organize(router, _placed_by(region))
    with monkeypatch.context() as patch:
        _broken_organise(core, patch, 8)
    ag.drain(core)
    assert asked == []

    ag.turn_off(server[1], core.auto_growth.grant())
    ag.turn_on(server[1], include="all")
    ag.drain(core)

    assert asked == [sid]


def test_new_material_under_a_spent_grant_is_not_sent(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, router, region, _ids = _refined(server, monkeypatch, "甲")
    asked = _answer_organize(router, _placed_by(region))
    with monkeypatch.context() as patch:
        _broken_organise(core, patch, 1)
    ag.import_files(server[1], {"new.html": "乙"})
    grant = core.auto_growth.grant()
    core.library_jobs._append(
        core.library_jobs.grants_file, {**grant, "max_tokens": core.auto_growth.used_tokens(grant)}
    )
    ag.drain(core)
    assert asked == []


@pytest.mark.parametrize("error", [PermissionError("locked"), CollectionBusy("x")])
def test_a_charge_that_cannot_be_written_sends_nothing_and_the_queue_takes_the_source(
    server: Any, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    core, router, region, ids = _refined(server, monkeypatch, "甲乙")
    monkeypatch.setattr(library_reorg, "BATCH_SIZE", 1)
    asked = _answer_organize(router, _placed_by(region))
    jobs = core.library_jobs
    job = jobs._save(_new_job(core), naming=None)
    real, fails = jobs._charge, [error]

    def charge(*args: Any, **kwargs: Any) -> None:
        if fails:
            raise fails.pop()
        real(*args, **kwargs)

    monkeypatch.setattr(jobs, "_charge", charge)
    done = jobs.process(job["id"])

    assert [(b["status"], b.get("reason"), b["calls"]) for b in done["batches"]] == [
        ("failed", READ_FAILED, 0),
        ("done", None, 1),
    ]
    assert len(asked) == 1 and jobs.get_grant(done["grant_id"])["used_calls"] == 1
    ag.drain(core)
    assert sorted(asked) == sorted(ids) and _unplaced(core) == []
