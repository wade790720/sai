"""What the person takes away between the mark of an organise request and its send does not leave, and leaves no trace of
a call: the last check of a job's router (`_Counted`) together with the rows it wrote.

Synthetic providers on the real router. No network, no keys, no paid calls.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from sai.knowledge import library_reorg
from sai.knowledge.ingestion.stored import CollectionBusy
from sai.knowledge.job_requests import _Counted
from sai.knowledge.library_jobs import READ_FAILED, SUCCEEDED
from tests.knowledge import test_auto_growth as ag
from tests.knowledge.test_intake_collection import post
from tests.knowledge.test_sai229_chain_refusals import _new_job, _placed_by, _unplaced
from tests.knowledge.test_sai681_organize_places_unplaced import _answer_organize
from tests.knowledge.test_sai736_paid_batch_once import NOT_JSON, _record
from tests.knowledge.test_sai738_missed_pickup import _refined

server = ag.server  # the runtime fixture of test_auto_growth


@pytest.fixture
def after_the_rows(monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """Runs steps[n] when the rows of counted request n are written and it has not left yet."""

    def install(*steps: Callable[[], None] | None) -> None:
        real, todo = _Counted.__init__, list(steps)

        def init(self: Any, router: Any, count: Any) -> None:
            def counted() -> Any:
                take_back = count()
                step = todo.pop(0) if todo else None
                if step:
                    step()
                return take_back

            real(self, router, counted)

        monkeypatch.setattr(_Counted, "__init__", init)

    return install


def _turn_off(base: str, sid: str) -> None:
    assert post(base, f"/v1/library/sources/{sid}/deactivate", {})[0] == 200


def _use(core: Any, job: dict[str, Any]) -> tuple[int, int]:
    grant = core.library_jobs.get_grant(job["grant_id"])
    return grant["used_calls"], grant["used_tokens_est"]


def test_a_batch_whose_only_source_is_taken_away_after_the_mark_is_not_sent_counted_or_charged(
    server: Any, monkeypatch: pytest.MonkeyPatch, after_the_rows: Any
) -> None:
    core, router, region, [sid] = _refined(server, monkeypatch, "甲")
    asked = _answer_organize(router, _placed_by(region))
    jobs, job = core.library_jobs, _new_job(core)
    after_the_rows(lambda: _turn_off(server[1], sid))

    done = jobs.process(job["id"])

    batch = done["batches"][0]
    assert asked == [] and _use(core, done) == (0, 0)
    assert (batch["status"], batch["calls"], batch["skipped"]) == ("done", 0, [sid])
    assert jobs._without_result() == set() and jobs.resend_batches([sid]) == 0
    assert sid not in core.library_reorg.asked()

    assert post(server[1], f"/v1/knowledge/{sid.removeprefix('source.ingest.')}/activate", {})[0] == 200
    ag.drain(core)
    assert asked == [sid] and _unplaced(core) == [], "it was never sent, so Sai organises it once it is in use again"


def test_a_batch_that_loses_one_source_after_the_mark_goes_out_with_the_other_and_pays_once(
    server: Any, monkeypatch: pytest.MonkeyPatch, after_the_rows: Any
) -> None:
    core, router, region, [gone, kept] = _refined(server, monkeypatch, "甲乙")
    monkeypatch.setattr(library_reorg, "BATCH_SIZE", 8)
    sent = _record(router, region)
    job = _new_job(core)
    after_the_rows(lambda: _turn_off(server[1], gone))

    done = core.library_jobs.process(job["id"])

    batch = done["batches"][0]
    assert sent == [[kept]] and done["state"] == SUCCEEDED
    assert (batch["calls"], batch["skipped"]) == (1, [gone]) and _use(core, done) == (1, batch["tokens_est"])
    assert gone not in core.library_reorg.asked() and kept in core.library_reorg.asked()


def test_a_retry_whose_source_is_taken_away_after_its_charge_keeps_only_the_paid_call(
    server: Any, monkeypatch: pytest.MonkeyPatch, after_the_rows: Any
) -> None:
    core, router, region, [sid] = _refined(server, monkeypatch, "甲")
    sent = _record(router, region, NOT_JSON)
    job = _new_job(core)
    after_the_rows(None, lambda: _turn_off(server[1], sid))

    done = core.library_jobs.process(job["id"])

    batch = done["batches"][0]
    assert sent == [[sid]] and batch["calls"] == 1 and _use(core, done) == (1, batch["tokens_est"])
    assert sid in core.library_reorg.asked(), "the first request did leave"


@pytest.mark.parametrize("both", [False, True])
def test_the_naming_call_leaves_without_a_source_taken_away_after_its_mark(
    server: Any, monkeypatch: pytest.MonkeyPatch, after_the_rows: Any, both: bool
) -> None:
    core, router, _region, [first, second] = _refined(server, monkeypatch, "甲乙")
    prompts: list[str] = []
    qwen = router.providers["qwen"]
    real = qwen.generate_request

    def record(req: Any, model: str | None = None) -> Any:
        prompts.append(req.prompt)
        return real(req, model)

    qwen.generate_request = record
    job = _new_job(core)
    assert job["naming"]["status"] == "pending"

    def choose() -> None:
        for sid in [first, second] if both else [first]:
            _turn_off(server[1], sid)

    after_the_rows(choose)

    done = core.library_jobs.process(job["id"])

    naming = [prompt for prompt in prompts if "TITLES:" in prompt and "CATALOGUE" not in prompt]
    assert [("甲" in prompt, "乙" in prompt) for prompt in naming] == ([] if both else [(False, True)])
    assert _use(core, done)[0] == len(prompts)
    if both:
        assert done["naming"] == {"status": "failed", "reason": "not_needed"} and _use(core, done) == (0, 0)


def test_a_last_check_that_cannot_read_a_file_sends_and_charges_nothing(
    server: Any, monkeypatch: pytest.MonkeyPatch, after_the_rows: Any
) -> None:
    core, router, region, [sid] = _refined(server, monkeypatch, "甲")
    asked = _answer_organize(router, _placed_by(region))
    job, read = _new_job(core), core.library.taken_away

    def busy() -> None:
        def raises(_ids: Any) -> Any:
            core.library.taken_away = read
            raise CollectionBusy("col_x.json")

        core.library.taken_away = raises

    after_the_rows(busy)
    done = core.library_jobs.process(job["id"])

    batch = done["batches"][0]
    assert asked == [] and _use(core, done) == (0, 0)
    assert (batch["status"], batch["reason"], batch["calls"]) == ("failed", READ_FAILED, 0)
    ag.drain(core)
    assert asked == [sid], "what did not leave is still organised by itself"


def test_planned_names_that_cannot_be_checked_end_the_batch_as_not_read(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, router, region, ids = _refined(server, monkeypatch, "甲乙")
    asked = _answer_organize(router, _placed_by(region))
    jobs, job = core.library_jobs, _new_job(core)
    names = {"status": "done", "names": ["開店"], "known": core.library_reorg.known_names(), "source_ids": ids}
    jobs._save(job, naming=names)
    fails = [CollectionBusy("col_x.json")]

    def names_changed(*_a: Any) -> bool:
        if fails:
            raise fails.pop()
        return False

    monkeypatch.setattr(core.library_reorg, "names_changed", names_changed)
    done = jobs.process(job["id"])

    assert [(b["status"], b.get("reason")) for b in done["batches"]] == [("failed", READ_FAILED), ("done", None)]
    assert len(asked) == 1 and _use(core, done)[0] == 1


def test_a_queue_run_whose_only_request_was_taken_back_sent_nothing(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, router, region, [sid] = _refined(server, monkeypatch, "甲")
    asked = _answer_organize(router, _placed_by(region))
    auto, runs = core.auto_growth, []
    real, space_out = auto.reserve, auto._space_out

    def reserve(*args: Any, **kwargs: Any) -> Any:
        out = real(*args, **kwargs)
        _turn_off(server[1], sid)
        return out

    def spaced(*args: Any, idle: bool) -> None:
        runs.append(idle)
        space_out(*args, idle=idle)

    monkeypatch.setattr(auto, "reserve", reserve)
    monkeypatch.setattr(auto, "_space_out", spaced)
    ag.drain(core)

    assert asked == [] and runs == [True]
