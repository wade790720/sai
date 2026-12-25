"""Sai never sends a paid organise batch again by itself, and a person sees what a press or a retry pays for again.

Each test compares the sources of every request that left, in order. Synthetic provider, no network.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import pytest

from sai.knowledge.library_jobs import CANCELLED, SUCCEEDED
from sai.models.schema import ModelRequest, ModelResponse
from tests.knowledge import test_auto_growth as ag
from tests.knowledge.test_sai229_chain_refusals import (
    _cut_off,
    _new_job,
    _standing,
    _stop_after_one_batch,
    _unplaced,
    _wait_is_over,
)

server = ag.server  # the runtime fixture of test_auto_growth

NOT_JSON = "Sorry, here is some prose."
NOTHING_FITS = json.dumps({"proposals": []})


def _record(router: Any, region: Any, *answers: str | Callable[[], str | None]) -> list[list[str]]:
    """Answer organise request n with answers[n], later ones by placing every source. Returns the batch of each."""
    provider, todo = router.providers["qwen"], list(answers)
    other_steps = provider.generate_request
    sent: list[list[str]] = []

    def generate_request(req: ModelRequest, model: str | None = None) -> ModelResponse:
        if '"proposals"' not in (req.system or ""):
            return other_steps(req, model)
        lines = req.prompt.split("CATALOGUE:\n", 1)[1].splitlines()
        ids = [json.loads(line)["id"] for line in lines if line.startswith("{")]
        sent.append(ids)
        answer = todo.pop(0) if todo else None
        text = answer() if callable(answer) else answer
        placed = {"proposals": [{"source_id": sid, "region_id": region.id} for sid in ids]}
        return ModelResponse(
            text=text or json.dumps(placed),
            provider="qwen",
            model=model or "qwen-a",
            status="ok",
            usage={"input_tokens": 500, "output_tokens": 50},
        )

    provider.generate_request = generate_request
    return sent


def _drain(core: Any) -> None:
    """The worker loop: it ends when the queue is empty or Sai stops."""
    while not core.auto_growth._stop.is_set() and core.auto_growth.run_next():
        pass


def _runs_again(core: Any, router: Any) -> None:
    """The next chance to send by itself: any wait is over and a run is due, as after a start or an import."""
    _wait_is_over(core, router)
    core.auto_growth._organize_due = True
    _drain(core)


def _offer(base: str) -> tuple[list[str], int, int]:
    """What the organise screen shows before a press."""
    status, view = ag.http("GET", f"{base}/v1/library/reorganize/preview")
    assert status == 200
    return view["source_ids"], view["resend_batches"], view["asked_before"]


def _limit(core: Any, tokens: int) -> None:
    grant = core.auto_growth.grant()
    core.library_jobs._append(core.library_jobs.grants_file, {**grant, "max_tokens": tokens})


def _no_tokens_left(core: Any, _base: str) -> Callable[[], None]:
    before = core.auto_growth.grant()["max_tokens"]
    _limit(core, core.auto_growth.used_tokens())
    return lambda: _limit(core, before)


def _switched_off(core: Any, base: str) -> Callable[[], None]:
    ag.turn_off(base, core.auto_growth.grant())

    def on_again() -> None:
        ag.turn_on(base, include="all")

    return on_again


def _sai_stops(core: Any, _base: str) -> Callable[[], None]:
    core.auto_growth._stop.set()
    return core.auto_growth._stop.clear


def _send_row_not_written(core: Any, _base: str) -> Callable[[], None]:
    patch = pytest.MonkeyPatch()

    def full(*_a: Any) -> Any:
        raise OSError("disk full")

    patch.setattr(core.auto_growth, "reserve", full)
    return patch.undo


STOPS = [_no_tokens_left, _switched_off, _sai_stops, _send_row_not_written]


@pytest.mark.parametrize("stop", STOPS)
def test_an_unusable_answer_whose_retry_may_not_leave_is_not_sent_again(
    server: Any, monkeypatch: pytest.MonkeyPatch, stop: Any
) -> None:
    core, router, region = _standing(server, monkeypatch, "甲乙")
    base, undo = server[1], []

    def unusable() -> str:
        undo.append(stop(core, base))
        return NOT_JSON

    sent = _record(router, region, unusable)
    _drain(core)
    [first] = sent
    undo[0]()

    _runs_again(core, router)

    second = sent[-1]
    assert sent == [first, second] and second != first, "only the batch that never left goes out by itself"
    assert _unplaced(core) == first, "the paid source stays under 未歸屬"
    assert _offer(base) == (first, 1, 1)

    assert core.library_jobs.process(_new_job(core)["id"])["state"] == SUCCEEDED
    assert sent == [first, second, first] and _unplaced(core) == []


@pytest.mark.parametrize("stop", [_no_tokens_left, _switched_off, _sai_stops])
def test_a_batch_stopped_before_it_left_continues_by_itself(
    server: Any, monkeypatch: pytest.MonkeyPatch, stop: Any
) -> None:
    core, router, region = _standing(server, monkeypatch, "甲乙")
    undo: list[Callable[[], None]] = []
    sent = _record(router, region, lambda: undo.append(stop(core, server[1])))
    _drain(core)
    [first] = sent
    waiting = _unplaced(core)
    assert len(waiting) == 1 and waiting != first
    assert _offer(server[1]) == (waiting, 0, 0), "nothing was paid for it"
    undo[0]()

    _runs_again(core, router)

    assert sent == [first, waiting] and _unplaced(core) == []


def test_an_unusable_answer_is_marked_before_its_retry_leaves(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, router, region = _standing(server, monkeypatch, "甲")
    left, write = [None], core.library_reorg.mark_asked

    def mark(*args: Any, **kwargs: Any) -> None:
        if left:
            left.pop()
            raise PermissionError("held by a scanner")
        write(*args, **kwargs)

    monkeypatch.setattr(core.library_reorg, "mark_asked", mark)
    sent = _record(router, region, NOT_JSON)
    _drain(core)
    _runs_again(core, router)

    assert len(sent) == 1 and _offer(server[1]) == (sent[0], 1, 1)


def _lost_from_a_stopped_job(server: Any, monkeypatch: pytest.MonkeyPatch) -> tuple[Any, Any, Any, list[list[str]]]:
    """A job stops after its first batch. The standing run then sends its second one and loses the answer."""
    core, router, region = _standing(server, monkeypatch, "甲乙")
    sent = _record(router, region, lambda: None, _cut_off)
    stopped = _stop_after_one_batch(core, monkeypatch)
    assert [b["calls"] for b in stopped["batches"]] == [1, 0]
    assert core.library_jobs.resend_batches(stopped["batches"][1]["source_ids"]) == 0
    _drain(core)
    assert sent == [b["source_ids"] for b in stopped["batches"]]
    return core, router, stopped, sent


def test_a_batch_the_standing_run_lost_is_counted_before_a_stopped_job_goes_on(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, router, stopped, sent = _lost_from_a_stopped_job(server, monkeypatch)
    lost = stopped["batches"][1]["source_ids"]
    _runs_again(core, router)
    assert len(sent) == 2, "Sai does not send it again by itself"

    assert core.library_jobs.retry_offer(stopped) == {"retryable": False, "resend_batches": 0}
    core.library_jobs._save(stopped, reason="calls_used_up")
    job = ag.http("GET", f"{server[1]}/v1/library/jobs/{stopped['id']}")[1]["job"]
    assert (job["retryable"], job["resend_batches"]) == (True, 1)
    assert _offer(server[1])[:2] == (lost, 1)

    again = _new_job(core)
    assert again["id"] == stopped["id"] and core.library_jobs.process(again["id"])["state"] == SUCCEEDED
    assert sent[2:] == [lost] and _unplaced(core) == []


def test_a_batch_lost_before_its_job_was_cancelled_is_counted_before_a_new_one(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, _router, stopped, _sent = _lost_from_a_stopped_job(server, monkeypatch)
    assert core.library_jobs.cancel(stopped["id"])["state"] == CANCELLED
    assert _offer(server[1]) == (stopped["batches"][1]["source_ids"], 1, 1)


def test_an_answer_without_a_suggestion_is_a_result(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, router, region = _standing(server, monkeypatch, "甲乙")
    sent = _record(router, region, NOT_JSON, NOTHING_FITS, *[NOT_JSON] * 6, NOTHING_FITS, NOTHING_FITS)
    _drain(core)
    answered, unusable = sent[1], sent[2]
    assert sent == [answered] * 2 + [unusable] * 6, "each of the three models is asked twice"
    jobs = core.library_jobs
    assert (jobs.resend_batches(answered), jobs.resend_batches(unusable)) == (0, 1)

    jobs.process(_new_job(core)["id"])

    ids, resend, asked_before = _offer(server[1])
    assert sorted(ids) == sorted(answered + unusable) and (resend, asked_before) == (0, 2)


def test_an_asked_row_from_before_this_version_still_loads(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, router, _region = _standing(server, monkeypatch, "甲")
    [sid] = _unplaced(core)
    row = {"v": 2, "id": "asked_1", "status": "ASKED", "source_ids": [sid], "at": "2026-12-20T00:00:00+00:00"}
    core.library_reorg.file.write_text(json.dumps(row) + "\n", encoding="utf-8")
    sent = _record(router, _region)

    _drain(core)

    assert sent == [] and _offer(server[1]) == ([sid], 1, 1), "it may be a lost request, so it is announced"
