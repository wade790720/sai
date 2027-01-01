"""The model chain of an organise run: which refusals move it on, what a skipped model costs, and how a lost batch ends.

Synthetic providers on the real router. No network, no keys, no paid calls.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from sai.knowledge import library_jobs, library_reorg
from sai.knowledge.library_jobs import FAILED, PARTIAL, SUCCEEDED, WAITING_APPROVAL
from sai.models.errors import classify, http_error_response, stream_error_response
from sai.models.provider_chain import CHAIN_SWITCH, walk
from sai.models.schema import ModelRequest, ModelResponse
from sai.models.schema import ProviderErrorCode as E
from tests.knowledge import test_auto_growth as ag
from tests.knowledge.test_lib_grant_chain_001 import CHAIN, _consent, _others_untouched, _router, _setup
from tests.knowledge.test_library_reorg import _region
from tests.knowledge.test_sai681_organize_places_unplaced import _answer_organize
from tests.knowledge.test_sai683_import_edges import _held_by_another_program
from tests.knowledge.test_sai_718_unreadable_collection_file import _forget, _path

server = ag.server  # the runtime fixture of test_auto_growth

HOUR = 3600.0


def _press(jobs: Any, reorg: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    grant = jobs.grant(consent=_consent(reorg, chain=CHAIN))
    return grant, jobs.process(jobs.create(grant["id"])["id"])


def _clocked(router: Any) -> list[float]:
    now = [1_000_000.0]
    router.health._clock = lambda: now[0]
    return now


@pytest.mark.parametrize("wait", [60.0, HOUR])
def test_a_model_with_a_used_up_quota_gets_no_request(tmp_path: Path, wait: float) -> None:
    router = _router()
    now = _clocked(router)
    jobs, reorg = _setup(tmp_path, router)
    job = jobs.create(jobs.grant(consent=_consent(reorg, chain=CHAIN))["id"])
    router.health.record_failure("qwen", "qwen-a", code="QUOTA_EXHAUSTED", native_code="AllocationQuota.FreeTierOnly")
    now[0] += wait

    done = jobs.process(job["id"])
    walk(router, ModelRequest(prompt="x"), provider="qwen", models=CHAIN, task_type="default")

    assert done["state"] == SUCCEEDED
    assert router.providers["qwen"].calls == ["qwen-b", "qwen-b"]
    _others_untouched(router)


@pytest.mark.parametrize("wait", [60.0, HOUR])
def test_a_used_up_model_is_not_tried_even_when_the_others_refuse(tmp_path: Path, wait: float) -> None:
    router = _router({"qwen-b": "RATE_LIMITED", "qwen-c": "RATE_LIMITED"})
    now = _clocked(router)
    jobs, reorg = _setup(tmp_path, router)
    job = jobs.create(jobs.grant(consent=_consent(reorg, chain=CHAIN))["id"])
    router.health.record_failure("qwen", "qwen-a", code="QUOTA_EXHAUSTED")
    now[0] += wait

    done = jobs.process(job["id"])

    assert router.providers["qwen"].calls == ["qwen-b", "qwen-c"]
    assert done["state"] == WAITING_APPROVAL


def test_no_free_quota_is_said_only_when_every_model_ran_out(tmp_path: Path) -> None:
    router = _router({"qwen-a": "QUOTA_EXHAUSTED", "qwen-b": "RATE_LIMITED", "qwen-c": "RATE_LIMITED"})
    jobs, reorg = _setup(tmp_path, router)
    _grant, done = _press(jobs, reorg)
    assert router.providers["qwen"].calls == CHAIN and done["reason"] == "model_chain_used_up"


@pytest.mark.parametrize("status", [500, 502, 503, 504, 529])
@pytest.mark.parametrize(
    "message",
    [
        "Resource has been exhausted",
        "upstream rate limit",
        "quota exceeded",
        "Too many requests",
        "check your billing details",
        "Incorrect API key provided",
        "The model gpt-x was decommissioned",
        "model x does not exist",
    ],
)
def test_a_5xx_is_not_a_refusal_whatever_its_message_says(status: int, message: str) -> None:
    assert classify(status, "", message) == E.PROVIDER_ERROR


@pytest.mark.parametrize(
    "status, native, message, code",
    [
        (429, "", "Resource has been exhausted", E.QUOTA_EXHAUSTED),
        (429, "", "slow down", E.RATE_LIMITED),
        (403, "AllocationQuota.FreeTierOnly", "", E.QUOTA_EXHAUSTED),
        (500, "insufficient_quota", "", E.QUOTA_EXHAUSTED),
        (503, "Throttling.RateQuota", "", E.RATE_LIMITED),
        (503, "model_not_found", "", E.PROVIDER_ERROR),
        (0, "", "Resource has been exhausted", E.QUOTA_EXHAUSTED),
    ],
)
def test_a_429_or_a_native_limit_code_is_still_a_refusal(status: int, native: str, message: str, code: E) -> None:
    assert classify(status, native, message) == code


def test_a_5xx_event_inside_a_stream_is_not_a_refusal() -> None:
    event = {"error": {"code": 503, "message": "Resource has been exhausted"}}
    failed = stream_error_response(event, provider="qwen", model="m", latency_ms=1.0)
    assert failed.error_code == E.PROVIDER_ERROR.value


@pytest.mark.parametrize("status, message", [(503, "Resource has been exhausted"), (500, "upstream rate limit")])
def test_a_5xx_that_mentions_a_limit_stops_the_chain(tmp_path: Path, status: int, message: str) -> None:
    router = _router()
    jobs, reorg = _setup(tmp_path, router)
    qwen = router.providers["qwen"]

    def fails(_req: ModelRequest, model: str | None = None) -> ModelResponse:
        qwen.calls.append(model)
        body = httpx.Response(status, json={"error": {"message": message}})
        return http_error_response(body, provider="qwen", model=model or "", latency_ms=1.0)

    qwen.generate_request = fails

    _grant, done = _press(jobs, reorg)

    assert qwen.calls == ["qwen-a"], "the request may have been served, so no other model gets it"
    assert done["batches"][0]["error_code"] == E.PROVIDER_ERROR.value
    _others_untouched(router)


def _all_cooling(tmp_path: Path, codes: tuple[str, str, str]) -> tuple[Any, dict[str, Any], dict[str, Any]]:
    router = _router()
    jobs, reorg = _setup(tmp_path, router)
    grant = jobs.grant(consent=_consent(reorg, chain=CHAIN))
    job = jobs.create(grant["id"])
    for model, code in zip(CHAIN, codes, strict=True):
        router.health.record_failure("qwen", model, code=code)
    done = jobs.process(job["id"])
    assert router.providers["qwen"].calls == []
    _others_untouched(router)
    return jobs, grant, done


COOLING = [
    (("QUOTA_EXHAUSTED",) * 3, "no_free_quota"),
    (("RATE_LIMITED",) * 3, "provider_unavailable"),
    (("QUOTA_EXHAUSTED", "RATE_LIMITED", "RATE_LIMITED"), "provider_unavailable"),
]


@pytest.mark.parametrize("codes, _reason", COOLING)
def test_a_run_whose_models_all_cool_down_pays_nothing(tmp_path: Path, codes: Any, _reason: str) -> None:
    jobs, grant, done = _all_cooling(tmp_path, codes)
    paid = jobs.get_grant(grant["id"])
    assert (paid["used_calls"], paid["used_tokens_est"]) == (0, 0)
    assert done["state"] == WAITING_APPROVAL and done["batches"][0]["calls"] == 0


@pytest.mark.parametrize("codes, reason", COOLING)
def test_a_model_passed_over_while_it_cools_down_is_recorded_as_such(tmp_path: Path, codes: Any, reason: str) -> None:
    _jobs, _grant, done = _all_cooling(tmp_path, codes)
    batch = done["batches"][0]
    assert [(a["model"], a["outcome"], a["error_code"]) for a in batch["attempts"]] == [
        (model, "SKIPPED_COOLDOWN", code) for model, code in zip(CHAIN, codes, strict=True)
    ]
    assert batch["reason"] == done["reason"] == reason


def test_the_walk_tells_a_cooldown_from_a_lasting_refusal() -> None:
    router = _router()
    now = _clocked(router)
    router.health.record_failure("qwen", "qwen-a", code="QUOTA_EXHAUSTED")
    now[0] += HOUR
    router.health.record_failure("qwen", "qwen-b", code="RATE_LIMITED")

    response, attempts, _stop = walk(
        router, ModelRequest(prompt="x"), provider="qwen", models=CHAIN, task_type="default"
    )

    assert response.model == "qwen-c" and router.providers["qwen"].calls == ["qwen-c"]
    assert [a.get("outcome") for a in attempts] == ["SKIPPED_REFUSED", "SKIPPED_COOLDOWN", None]
    assert {a["error_code"] for a in attempts[:2]} <= CHAIN_SWITCH


def _asked_ids(req: ModelRequest) -> list[str]:
    lines = req.prompt.split("CATALOGUE:\n", 1)[1].splitlines()
    return [json.loads(line)["id"] for line in lines if line.startswith("{")]


def test_a_timed_out_batch_gets_its_result_on_the_next_round(tmp_path: Path, monkeypatch: Any) -> None:
    """Only the lost batch goes out again, once, on the person's next press; the finished one is not paid twice."""
    monkeypatch.setattr(library_reorg, "BATCH_SIZE", 1)
    router = _router()
    jobs, reorg = _setup(tmp_path, router)
    qwen = router.providers["qwen"]
    sent: list[tuple[str, ...]] = []

    def generate_request(req: ModelRequest, model: str | None = None) -> ModelResponse:
        if "CATALOGUE:" not in req.prompt:
            return ModelResponse(text='{"regions": ["醫學"]}', provider="qwen", model=model or "", status="ok")
        ids = _asked_ids(req)
        sent.append(tuple(ids))
        if len(sent) == 1:
            return ModelResponse(
                text="", provider="qwen", model=model or "", status="error", error="timeout", error_code="TIMEOUT"
            )
        text = json.dumps({"proposals": [{"source_id": sid, "new_region": "醫學"} for sid in ids]}, ensure_ascii=False)
        return ModelResponse(text=text, provider="qwen", model=model or "", status="ok")

    qwen.generate_request = generate_request

    _grant, first = _press(jobs, reorg)
    assert first["state"] == PARTIAL and [b["status"] for b in first["batches"]] == [FAILED.lower(), "done"]
    assert first["batches"][0]["reason"] == "timed_out" and len(sent) == 2, "no other model gets the lost batch"
    assert jobs.process(first["id"])["state"] == PARTIAL and len(sent) == 2, "never sent again by itself"
    assert jobs.resend_batches(reorg.preview()["source_ids"]) == 1, "the screen warns before the next press"

    grant, second = _press(jobs, reorg)

    assert second["id"] == first["id"] and second["state"] == SUCCEEDED
    assert sent[2:] == [sent[0]], "the finished batch is not sent again"
    assert jobs.get_grant(grant["id"])["used_calls"] == 1
    assert len(reorg.pending()) == 2


def test_the_standing_run_goes_on_after_a_lost_batch_and_a_press_ends_it(server: Any, monkeypatch: Any) -> None:
    monkeypatch.setattr(library_reorg, "BATCH_SIZE", 1)
    core, base, router = server
    del core.auto_growth._queue_organize
    region = _region(core, "健康")
    ag.turn_on(base)
    lost: list[str] = []

    def reply(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not lost:
            lost.extend(row["id"] for row in rows)
            raise TimeoutError("cut off")
        return [{"source_id": row["id"], "region_id": region.id} for row in rows]

    asked = _answer_organize(router, reply)
    both = ag.import_files(base, {"a.html": "甲", "b.html": "乙"})
    ag.drain(core)
    assert asked == lost and len(lost) == 1

    core.auto_growth._hold = None  # the wait after a lost request is over
    router.health.clear()
    ag.drain(core)

    [other] = set(both) - set(lost)
    assert asked == [*lost, other], "the batch that never left goes out; the lost one is not sent again by itself"
    assert core.library.page(other)["primary_region"]["id"] == region.id

    jobs, reorg = core.library_jobs, core.library_reorg
    view = reorg.preview()
    assert view["source_ids"] == lost
    consent = {k: view[k] for k in ("purpose", "provider", "egress_host", "scope", "chain", "asked_times")}
    done = jobs.process(jobs.create(jobs.grant(consent=consent)["id"])["id"])

    assert done["state"] == SUCCEEDED and asked == [*lost, other, *lost]
    assert core.library.page(lost[0])["primary_region"]["id"] == region.id


def _standing(server: Any, monkeypatch: Any, titles: str) -> tuple[Any, Any, Any]:
    """The standing run is on, each batch is one source, and the sources are imported but not organised yet."""
    monkeypatch.setattr(library_reorg, "BATCH_SIZE", 1)
    core, base, router = server
    del core.auto_growth._queue_organize
    region = _region(core, "健康")
    ag.turn_on(base)
    ag.import_files(base, {f"{i}.html": title for i, title in enumerate(titles)})
    return core, router, region


def _wait_is_over(core: Any, router: Any) -> None:
    core.auto_growth._hold = None
    core.auto_growth._spaced.clear()
    router.health.clear()


def _new_job(core: Any) -> dict[str, Any]:
    view = core.library_jobs.preview()
    consent = {k: view[k] for k in ("purpose", "provider", "egress_host", "scope", "chain", "asked_times")}
    return core.library_jobs.create(core.library_jobs.grant(consent=consent)["id"])


def _placed_by(region: Any, *steps: Any) -> Any:
    """A model that runs steps[n] while request n is out, then places its sources."""
    todo = list(steps)

    def reply(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        step = todo.pop(0) if todo else None
        if step:
            step()
        return [{"source_id": row["id"], "region_id": region.id} for row in rows]

    return reply


def _cut_off() -> None:
    raise TimeoutError("cut off")


def _unplaced(core: Any) -> list[str]:
    return [row["id"] for row in core.library_reorg.catalogue()]


def test_the_standing_run_sends_nothing_a_pressed_job_holds(server: Any, monkeypatch: Any) -> None:
    core, router, region = _standing(server, monkeypatch, "甲乙丙")

    def the_wait_ends() -> None:
        _wait_is_over(core, router)
        ag.drain(core)

    asked = _answer_organize(router, _placed_by(region, _cut_off, the_wait_ends))
    ag.drain(core)
    _wait_is_over(core, router)
    first = list(asked)
    job = _new_job(core)
    rest = [s["id"] for s in job["inputs"]["sources"]]
    assert len(first) == 1 and len(rest) == 2 and first[0] not in rest

    done = core.library_jobs.process(job["id"])
    ag.drain(core)

    assert asked == [*first, *rest], "one press sends each of its sources once"
    assert done["state"] == SUCCEEDED and _unplaced(core) == first


def test_a_source_a_pressed_job_holds_is_sent_once_when_the_lock_on_its_file_ends(
    server: Any, monkeypatch: Any
) -> None:
    core, router, region = _standing(server, monkeypatch, "甲")
    ag.import_files(server[1], {"b.html": "乙"})
    job = _new_job(core)
    shown, hidden = [sid for batch in job["batches"] for sid in batch["source_ids"]]
    lock = pytest.MonkeyPatch()

    def the_lock_ends() -> None:
        lock.undo()
        ag.drain(core)
        assert ag.states(server[1], hidden) == ("done", "done"), "its waiting refine starts again by itself"

    asked = _answer_organize(router, _placed_by(region, the_lock_ends))
    try:
        _forget(core)
        _held_by_another_program(lock, _path(core, hidden.removeprefix("source.ingest.").partition("-")[0]))
        ag.drain(core)
        assert asked == [] and hidden not in _unplaced(core)
        done = core.library_jobs.process(job["id"])
    finally:
        lock.undo()
    ag.drain(core)

    assert asked == [shown, hidden], "only the pressed job sends it"
    assert done["state"] == SUCCEEDED and _unplaced(core) == []


def test_a_press_during_a_standing_run_takes_only_what_is_not_out(server: Any, monkeypatch: Any) -> None:
    core, router, region = _standing(server, monkeypatch, "甲乙丙")
    jobs: list[dict[str, Any]] = []
    asked = _answer_organize(router, _placed_by(region, lambda: jobs.append(_new_job(core))))

    ag.drain(core)

    out = list(asked)
    rest = [s["id"] for s in jobs[0]["inputs"]["sources"]]
    assert len(out) == 1 and len(rest) == 2 and out[0] not in rest
    assert core.library_jobs.process(jobs[0]["id"])["state"] == SUCCEEDED
    ag.drain(core)
    assert asked == [*out, *rest] and _unplaced(core) == []


def _stop_after_one_batch(core: Any, monkeypatch: Any) -> dict[str, Any]:
    """A pressed job that stops at its token limit with its later batches never sent."""
    jobs, problems = core.library_jobs, [None, None, "token_budget"]  # asked before a request and as it leaves
    with monkeypatch.context() as patch:
        patch.setattr(library_jobs, "budget_problem", lambda *_a: problems.pop(0) if problems else None)
        patch.setattr(jobs, "_name_regions", lambda job: job)
        stopped = jobs.process(_new_job(core)["id"])
    assert stopped["state"] == WAITING_APPROVAL
    return stopped


def test_what_a_stopped_job_never_sent_gets_a_later_run(server: Any, monkeypatch: Any) -> None:
    core, router, region = _standing(server, monkeypatch, "甲乙丙")
    core.auto_growth._hold = None
    asked = _answer_organize(router, _placed_by(region, lambda: ag.drain(core)))

    _stop_after_one_batch(core, monkeypatch)
    assert len(asked) == 1
    ag.drain(core)

    assert len(asked) == len(set(asked)) == 3 and _unplaced(core) == []


def test_a_resumed_job_leaves_out_what_the_standing_run_has_out(server: Any, monkeypatch: Any) -> None:
    core, router, region = _standing(server, monkeypatch, "甲乙")
    jobs = core.library_jobs
    held: list[dict[str, Any]] = []

    def resume() -> None:
        jobs.process(jobs.retry(held[0]["id"])["id"])

    asked = _answer_organize(router, _placed_by(region, None, resume))
    held.append(_stop_after_one_batch(core, monkeypatch))
    ag.drain(core)

    assert len(asked) == len(set(asked)) == 2 and _unplaced(core) == []


def test_a_job_request_with_an_unknown_outcome_is_not_sent_by_the_standing_run(server: Any, monkeypatch: Any) -> None:
    core, router, region = _standing(server, monkeypatch, "甲")
    asked = _answer_organize(router, _placed_by(region))
    with monkeypatch.context() as patch:
        patch.setattr(router, "generate_request", lambda *_a, **_k: _cut_off())
        job = core.library_jobs.process(_new_job(core)["id"])
    assert [b["status"] for b in job["batches"]] == ["ambiguous"]

    ag.drain(core)

    assert asked == []


@pytest.mark.parametrize("failures", [1, 3])
def test_a_lost_batch_stays_unsent_while_its_mark_cannot_be_written(
    server: Any, monkeypatch: Any, failures: int
) -> None:
    core, router, region = _standing(server, monkeypatch, "甲乙")
    reorg, left = core.library_reorg, [None] * failures
    write = reorg.mark_asked

    def mark(ids: list[str]) -> None:
        if left:
            left.pop()
            raise PermissionError("held by a scanner")
        write(ids)

    monkeypatch.setattr(reorg, "mark_asked", mark)
    asked = _answer_organize(router, _placed_by(region, _cut_off))
    for _ in range(failures + 2):
        ag.drain(core)
        _wait_is_over(core, router)

    assert len(asked) == len(set(asked)) == 2
    assert not left and asked[0] in reorg.asked(), "the mark is tried again until it is on disk"
    assert _unplaced(core) == asked[:1]
