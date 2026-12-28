"""A person sees before a press what is paid for again, and every source of a run is sent, or the screen says why not.

Each test that sends compares the sources of every request that left, in order. Synthetic providers on the real router.
No network, no keys, no paid calls.
"""

from __future__ import annotations

import json
import threading
import time
from contextlib import ExitStack
from typing import Any

import pytest

from sai.knowledge import auto_growth, job_loop, library_reorg
from sai.knowledge.library_jobs import (
    FILE_UNREADABLE,
    NO_MODEL_YET,
    PENDING,
    RUNNING,
    SUCCEEDED,
    WAITING_APPROVAL,
)
from sai.models.route_health import RouteHealth
from sai.models.schema import ModelRequest, ModelResponse
from tests.knowledge import test_auto_growth as ag
from tests.knowledge.test_intake_collection import http, post
from tests.knowledge.test_lib_grant_chain_001 import CHAIN
from tests.knowledge.test_sai229_chain_refusals import _new_job, _standing, _stop_after_one_batch, _unplaced
from tests.knowledge.test_sai736_paid_batch_once import NOT_JSON, NOTHING_FITS, _drain, _record, _runs_again
from tests.knowledge.test_sai738_missed_pickup import _refined, _unreadable
from tests.knowledge.test_sai738_waits_and_backoff import _interrupted, _no_model

server = ag.server  # the runtime fixture of test_auto_growth
LOCAL = "local_openai_compatible"
DAY = 86_400


def _offer(base: str) -> dict[str, Any]:
    """What the organise screen reads before a press."""
    status, view = http("GET", f"{base}/v1/library/reorganize/preview")
    assert status == 200
    return view


def _job_view(base: str, job: dict[str, Any]) -> dict[str, Any]:
    status, body = http("GET", f"{base}/v1/library/jobs/{job['id']}")
    assert status == 200
    return body["job"]


def _out_of_calls(core: Any, job: dict[str, Any]) -> dict[str, Any]:
    """The stopped job of `_stop_after_one_batch`, with a reason its own grant can still pay a retry for."""
    return core.library_jobs._save(job, reason="provider_unavailable")


def _wait_for_a_model(core: Any, router: Any) -> dict[str, Any]:
    """An interrupted job, back in line until one of its models can answer."""
    job = _interrupted(core)
    for model in CHAIN:
        router.health.record_failure("qwen", model, code="RATE_LIMITED", retry_after_s=300)
    waits = core.library_jobs.process(job["id"])
    assert (waits["state"], waits["reason"]) == (PENDING, NO_MODEL_YET) and core.library_jobs._waits(waits)
    return waits


# 1: what a press or a retry pays for again


def test_a_source_the_standing_run_asked_about_is_named_before_a_stopped_job_goes_on(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, router, region = _standing(server, monkeypatch, "甲乙丙")
    sent = _record(router, region, lambda: None, NOTHING_FITS)
    stopped = _out_of_calls(core, _stop_after_one_batch(core, monkeypatch))
    _drain(core)
    assert sorted(sid for ids_sent in sent for sid in ids_sent) == sorted(
        sid for b in stopped["batches"] for sid in b["source_ids"]
    )
    [asked] = _unplaced(core)
    assert sent[1] == [asked], "the standing run asked about it, and the model gave no suggestion"

    view, job = _offer(server[1]), _job_view(server[1], stopped)

    assert (view["source_ids"], view["asked_before"], view["resend_batches"]) == ([asked], 1, 0)
    assert (job["retryable"], job.get("asked_before"), job["resend_batches"]) == (True, 1, 0)
    _runs_again(core, router)
    assert len(sent) == 3, "Sai does not send it again by itself"

    core.library_jobs.retry(stopped["id"])
    assert core.library_jobs.process(stopped["id"])["state"] == SUCCEEDED
    assert sent[3:] == [[asked]] and _unplaced(core) == []


def test_only_the_asked_part_of_a_stopped_job_is_counted(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, router, region = _standing(server, monkeypatch, "甲乙丙")
    _record(router, region, lambda: None)
    stopped = _out_of_calls(core, _stop_after_one_batch(core, monkeypatch))
    [asked] = stopped["batches"][1]["source_ids"]
    core.library_reorg.mark_asked([asked], answered=True)

    view, job = _offer(server[1]), _job_view(server[1], stopped)

    assert (view["count"], view["asked_before"]) == (2, 1)
    assert job.get("asked_before") == 1


def test_a_held_job_says_so_beside_its_own_retry(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, router, region = _standing(server, monkeypatch, "甲乙")
    _record(router, region, lambda: None, NOTHING_FITS)
    stopped = _out_of_calls(core, _stop_after_one_batch(core, monkeypatch))
    _drain(core)
    [asked] = _unplaced(core)
    ag.turn_off(server[1], core.auto_growth.grant())
    [new] = ag.import_files(server[1], {"new.html": "新"})

    view = _offer(server[1])

    assert (view["source_ids"], view["asked_before"]) == ([new], 0), "this press pays only for the new one"
    core.library_reorg.mark_asked([new], answered=True)
    view = _offer(server[1])
    assert (view["source_ids"], view["asked_before"]) == ([asked], 1)
    assert core.library_jobs.retry_offer(stopped).get("asked_before") == 1


def test_a_refused_request_is_not_called_asked_before(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, router, _region, _ids = _refined(server, monkeypatch, "甲")
    router.providers["qwen"].errors = ["QUOTA_EXHAUSTED"] * len(CHAIN)
    done = core.library_jobs.process(_new_job(core)["id"])
    assert done["state"] == WAITING_APPROVAL and done["batches"][0]["refused"]

    assert _job_view(server[1], done).get("asked_before") == 0 == _offer(server[1])["resend_batches"]


def test_a_retry_does_not_pay_for_a_source_that_has_a_suggestion(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, router, region = _standing(server, monkeypatch, "甲乙")

    def new_region() -> str:
        [sid] = sent[-1]
        return json.dumps({"proposals": [{"source_id": sid, "new_region": "旅行", "region_name": "旅行"}]})

    sent = _record(router, region, lambda: None, new_region)
    stopped = _out_of_calls(core, _stop_after_one_batch(core, monkeypatch))
    _drain(core)
    [suggested] = sent[1]
    assert [p["source_id"] for p in core.library_reorg.pending()] == [suggested]

    core.library_jobs.retry(stopped["id"])
    done = core.library_jobs.process(stopped["id"])

    assert done["state"] == SUCCEEDED and len(sent) == 2
    assert [p["source_id"] for p in core.library_reorg.pending()] == [suggested]


# 2: a batch with some sources that cannot be read


def _batch_of(size: int, patch: pytest.MonkeyPatch) -> None:
    patch.setattr(library_reorg, "BATCH_SIZE", size)


def test_the_unreadable_part_of_a_batch_is_sent_by_the_same_job_later(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, router, region, ids = _refined(server, monkeypatch, "甲乙丙丁")
    ag.turn_off(server[1], core.auto_growth.grant())
    _batch_of(2, monkeypatch)
    sent = _record(router, region)
    jobs = core.library_jobs
    job = jobs._save(_new_job(core), naming=None)
    held = [b["source_ids"][0] for b in job["batches"]]
    with _unreadable(core, *held):
        waits = jobs.process(job["id"])
        assert (waits["state"], waits["reason"]) == (PENDING, FILE_UNREADABLE) and jobs._waits(waits)
        assert sent == [[b["source_ids"][1]] for b in job["batches"]], "the ones that can be read go out"
        assert jobs.job_sources() == set(ids)

    jobs._looks.clear()  # the time to look has come
    assert not jobs._waits(waits)
    done = jobs.process(job["id"])

    assert done["state"] == SUCCEEDED and [sorted(s) for s in sent[2:]] == [sorted(held)]
    assert _unplaced(core) == [] and all(b["skipped"] == [] for b in done["batches"])
    assert jobs.get_grant(job["grant_id"])["used_calls"] == len(sent)


def test_a_file_that_becomes_unreadable_as_the_request_leaves_is_sent_later(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, router, region, [held, other] = _refined(server, monkeypatch, "甲乙")
    ag.turn_off(server[1], core.auto_growth.grant())
    _batch_of(2, monkeypatch)
    sent = _record(router, region)
    jobs, job = core.library_jobs, _new_job(core)
    real = core.library_reorg.build_request

    with ExitStack() as files:

        def built(*args: Any, **kwargs: Any) -> Any:
            request = real(*args, **kwargs)
            monkeypatch.setattr(core.library_reorg, "build_request", real)
            files.enter_context(_unreadable(core, held))
            return request

        monkeypatch.setattr(core.library_reorg, "build_request", built)
        waits = jobs.process(job["id"])
    assert sent == [[other]] and waits["reason"] == FILE_UNREADABLE

    assert jobs.process(job["id"])["state"] == SUCCEEDED
    assert sent == [[other], [held]] and _unplaced(core) == []


def test_a_paid_source_whose_file_is_lost_before_the_second_try_is_not_sent_again(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, router, region, ids = _refined(server, monkeypatch, "甲乙")
    ag.turn_off(server[1], core.auto_growth.grant())
    _batch_of(2, monkeypatch)
    with ExitStack() as files:

        def unusable() -> str:
            files.enter_context(_unreadable(core, ids[0]))
            return NOT_JSON

        sent = _record(router, region, unusable)
        jobs, job = core.library_jobs, _new_job(core)
        done = jobs.process(job["id"])

    assert sorted(sent[0]) == sorted(ids) and sent[1:] == [[ids[1]]]
    assert done["state"] == SUCCEEDED and len(sent) == 2, "both were paid for, so Sai sends neither again"


def test_a_job_with_no_call_left_for_the_unreadable_part_says_so(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, router, region, ids = _refined(server, monkeypatch, "甲乙")
    ag.turn_off(server[1], core.auto_growth.grant())
    _batch_of(2, monkeypatch)
    sent = _record(router, region)
    jobs = core.library_jobs
    view = jobs.preview()
    consent = {k: view[k] for k in ("purpose", "provider", "egress_host", "scope", "chain")}
    job = jobs.create(jobs.grant(consent=consent, max_calls=1)["id"])
    with _unreadable(core, ids[0]):
        done = jobs.process(job["id"])

    assert (done["state"], done["reason"]) == (WAITING_APPROVAL, "calls_used_up") and len(sent) == 1
    assert [b["source_ids"] for b in done["batches"] if b["status"] != "done"] == [[ids[0]]]


# 3, N2: a press while the job waits for a model


def test_a_press_with_another_service_takes_effect_while_the_job_waits(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, router, region, [sid] = _refined(server, monkeypatch, "甲")
    ag.turn_off(server[1], core.auto_growth.grant())
    waits, to_qwen = _wait_for_a_model(core, router), _record(router, region)
    sent: list[list[str]] = []

    def answer(req: ModelRequest, model: str | None = None) -> ModelResponse:
        sent.append([sid] if sid in req.prompt else [])
        placed = {"proposals": [{"source_id": sid, "region_id": region.id}]}
        return ModelResponse(text=json.dumps(placed), provider=LOCAL, model=model or "other-1", status="ok")

    router.providers[LOCAL].generate_request = answer
    assert _offer(server[1])["provider"] == LOCAL

    pressed = _new_job(core)

    assert (pressed["id"], pressed["provider"]) == (waits["id"], LOCAL)
    assert core.library_jobs.get_grant(pressed["grant_id"])["provider"] == LOCAL
    assert not core.library_jobs._waits(pressed)
    assert core.library_jobs.process(pressed["id"])["state"] == SUCCEEDED
    assert sent == [[sid]] and to_qwen == [] and _unplaced(core) == []


def test_a_press_while_a_job_runs_still_joins_it(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, router, region, [sid] = _refined(server, monkeypatch, "甲")
    ag.turn_off(server[1], core.auto_growth.grant())
    joined: list[dict[str, Any]] = []
    sent = _record(router, region, lambda: joined.append(_new_job(core)))
    job = _new_job(core)

    assert core.library_jobs.process(job["id"])["state"] == SUCCEEDED
    assert sent == [[sid]] and (joined[0]["id"], joined[0]["grant_id"]) == (job["id"], job["grant_id"])


def test_a_press_that_comes_as_the_waiting_job_starts_gets_the_grant_it_is_told(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, router, region, [sid] = _refined(server, monkeypatch, "甲")
    ag.turn_off(server[1], core.auto_growth.grant())
    waits = _wait_for_a_model(core, router)
    sent = _record(router, region)
    router.health.clear()
    jobs, real = core.library_jobs, core.library_jobs.get
    pressed: list[dict[str, Any]] = []
    press = threading.Thread(target=lambda: pressed.append(_new_job(core)))

    def read_then_pressed(job_id: str) -> Any:
        row = real(job_id)
        monkeypatch.setattr(jobs, "get", real)
        press.start()
        press.join(1)
        return row

    monkeypatch.setattr(jobs, "get", read_then_pressed)
    done = jobs.process(waits["id"])
    press.join(20)

    assert done["state"] == SUCCEEDED and sent == [[sid]]
    assert pressed[0]["id"] == done["id"] and pressed[0]["grant_id"] == done["grant_id"]


def test_a_press_for_other_sources_makes_the_wait_for_a_model_short_again(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, router, region, _ids = _refined(server, monkeypatch, "甲")
    ag.turn_off(server[1], core.auto_growth.grant())
    waits = _wait_for_a_model(core, router)
    jobs = core.library_jobs
    jobs._looks[waits["id"]] = (9, time.monotonic() - 12)
    _record(router, region)
    router.health.clear()
    assert jobs._waits(waits), "the next look is 288 seconds away"

    monkeypatch.setattr(job_loop.threading.Thread, "start", lambda _self: None)
    jobs.start()

    assert not jobs._waits(waits)


# 4: a service that keeps answering with a rate limit


@pytest.mark.parametrize("models", [1, 3, 14])
def test_a_waiting_source_gets_at_most_100_requests_a_day_under_a_rate_limit(
    server: Any, monkeypatch: pytest.MonkeyPatch, models: int
) -> None:
    core, _base, router = server
    chain = [f"m{n}" for n in range(models)]
    monkeypatch.setattr(router, "model_chain", lambda provider, capability=None: chain if provider == "qwen" else [])
    clock = [time.time()]
    monkeypatch.setattr(auto_growth.time, "time", lambda: clock[0])
    router.health._clock = lambda: clock[0]
    left: list[float] = []

    def refused(_req: ModelRequest, model: str | None = None) -> ModelResponse:
        left.append(clock[0])
        return ModelResponse(
            text="", provider="qwen", model=model or "", status="error", error_code="RATE_LIMITED", error="429"
        )

    router.providers["qwen"].generate_request = refused
    ag.turn_on(server[1])
    [sid] = ag.import_files(server[1], {"a.html": "甲"})
    start = clock[0]
    while clock[0] < start + 2 * DAY:
        ag.drain(core)
        clock[0] += 60
    days = [sum(start + n * DAY <= at < start + (n + 1) * DAY for at in left) for n in (0, 1)]
    print(f"RATE LIMIT, {models} models: requests on day 1 and day 2 = {days}")

    assert max(days) <= 100 and min(days) > 0
    shown = ag.view(server[1], sid)["growth"]
    assert (shown["state"], shown["reason"]) == ("pending", "RATE_LIMITED") and shown["until"]


@pytest.mark.parametrize("models", range(1, 15))
def test_no_chain_length_passes_100_requests_in_any_day(models: int) -> None:
    now = [0.0]
    health, left = RouteHealth(clock=lambda: now[0]), []
    while now[0] < 3 * DAY:
        for n in range(models):
            if health.resting("qwen", f"m{n}", models) is None:
                left.append(now[0])
                health.record_failure("qwen", f"m{n}", code="RATE_LIMITED")
        now[0] += 5
    assert max(sum(at <= other < at + DAY for other in left) for at in left) <= 100


def test_the_rest_after_rate_limits_ends_with_an_answer_or_a_new_key_and_spares_a_person() -> None:
    now = [1000.0]
    health = RouteHealth(clock=lambda: now[0])
    for _ in range(5):
        health.record_failure("qwen", "a", code="RATE_LIMITED")
    now[0] += 301
    assert health.cooling("qwen", "a") is None, "a person's own press may go"
    resting = health.resting("qwen", "a", 3)
    assert resting is not None and (resting.cooldown_until or 0) > now[0]

    health.forgive("qwen")
    assert health.resting("qwen", "a", 3) is None
    health.record_failure("qwen", "a", code="RATE_LIMITED")
    assert health.resting("qwen", "a", 3) is not None
    health.record_success("qwen", "a", 1.0)
    assert health.resting("qwen", "a", 3) is None


def test_a_press_goes_ahead_while_the_queue_rests(server: Any) -> None:
    core, base, router = server
    ag.turn_on(base)
    for _ in range(6):
        for model in CHAIN:
            router.health.record_failure("qwen", model, code="RATE_LIMITED")
    then = time.time() + 301
    router.health._clock = lambda: then
    assert core.auto_growth.problem("refine") is None
    assert core.auto_growth.status()["problem"]["reason"] == "RATE_LIMITED"


# 5: what was paid for and answered


def test_an_answered_batch_is_not_sent_again_by_a_restart_a_wait_or_the_queue(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, router, region, ids = _refined(server, monkeypatch, "甲乙")
    sent = _record(router, region, NOTHING_FITS)
    jobs, job = core.library_jobs, _new_job(core)
    monkeypatch.setattr(jobs, "_name_regions", lambda row: row)
    held = job["batches"][1]["source_ids"]
    with _unreadable(core, *held):
        assert jobs.process(job["id"])["reason"] == FILE_UNREADABLE
        jobs.recover()
        _runs_again(core, router)
    assert sent == [job["batches"][0]["source_ids"]]

    assert jobs.process(job["id"])["state"] == SUCCEEDED
    _runs_again(core, router)

    assert sent == [b["source_ids"] for b in job["batches"]] and sorted(
        sid for ids_sent in sent for sid in ids_sent
    ) == sorted(ids)


# N1, N3, N4


def test_a_withdrawn_consent_ends_the_wait_at_the_next_look(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, router, _region, _ids = _refined(server, monkeypatch, "甲")
    waits = _wait_for_a_model(core, router)
    jobs = core.library_jobs
    jobs._looks[waits["id"]] = (9, time.monotonic() - 12)
    assert jobs._waits(waits)

    jobs.revoke(waits["grant_id"])

    assert not jobs._waits(waits)
    assert jobs.process(waits["id"])["reason"] == "grant_revoked"


def test_a_pressed_retry_stops_when_no_model_can_answer(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, router, _region, _ids = _refined(server, monkeypatch, "甲")
    jobs, job = core.library_jobs, _interrupted(core)
    with monkeypatch.context() as patch:
        _no_model(router, patch, "AUTH_FAILED")
        assert jobs.process(job["id"])["state"] == WAITING_APPROVAL
    _no_model(router, monkeypatch, "provider")

    jobs.retry(job["id"])
    done = jobs.process(job["id"])

    assert (done["state"], done["reason"]) == (WAITING_APPROVAL, "provider_unavailable")


@pytest.mark.parametrize("when", ["before the run", "while it waits"])
def test_a_job_does_not_wait_for_the_file_of_a_source_turned_off(
    server: Any, monkeypatch: pytest.MonkeyPatch, when: str
) -> None:
    core, router, region, [off, other] = _refined(server, monkeypatch, "甲乙")
    ag.turn_off(server[1], core.auto_growth.grant())
    sent = _record(router, region)
    jobs, job = core.library_jobs, _new_job(core)
    jobs._save(job, state=RUNNING, naming=None)
    jobs.recover()

    def turn_off() -> None:
        assert post(server[1], f"/v1/library/sources/{off}/deactivate", {})[0] == 200

    if when == "before the run":
        turn_off()
    with _unreadable(core, off):
        done = jobs.process(job["id"])
        if when == "while it waits":
            assert done["reason"] == FILE_UNREADABLE and jobs._waits(done)
            core.library.set_off([off], True)
            jobs._looks.clear()
            assert not jobs._waits(done)
            done = jobs.process(job["id"])

    assert done["state"] == SUCCEEDED and sent == [[other]]
