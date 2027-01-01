"""Two windows open on the same sources: a consent read before a request left never pays for that request again, and the
consent names only what its press works on.

Each test counts the requests that reach a synthetic provider. No network, no keys, no paid calls.
"""

from __future__ import annotations

from typing import Any

import pytest

from sai.knowledge.job_rows import (
    BATCH_DONE,
    BATCH_PENDING,
    FAILED,
    NO_MODEL_YET,
    PENDING,
    RUNNING,
    SUCCEEDED,
    WAITING_APPROVAL,
)
from sai.knowledge.library_reorg import ReorgError
from tests.knowledge import test_auto_growth as ag
from tests.knowledge.test_auto_growth import post
from tests.knowledge.test_sai229_chain_refusals import _cut_off, _new_job
from tests.knowledge.test_sai736_paid_batch_once import NOT_JSON, NOTHING_FITS, _record
from tests.knowledge.test_sai738_missed_pickup import _refined, _until
from tests.knowledge.test_sai758_organise_tail import _job_view, _offer
from tests.knowledge.test_sai758_press_and_consent import _prompts
from tests.knowledge.test_sai785_paid_answer_waits import _as_an_older_row, _stopped, _unplaced

server = ag.server  # the runtime fixture of test_auto_growth

CONSENT = ("purpose", "provider", "egress_host", "chain", "scope", "asked_times")


@pytest.fixture
def sources(server: Any, monkeypatch: pytest.MonkeyPatch) -> tuple[Any, str, Any, list[str]]:
    core, router, _region, ids = _refined(server, monkeypatch, "甲乙")
    ag.turn_off(server[1], core.auto_growth.grant())
    return core, server[1], router, ids


def _consent(view: dict[str, Any]) -> dict[str, Any]:
    return {k: view[k] for k in CONSENT if k in view}


def _agree(base: str, view: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    return post(base, "/v1/library/grants", {"consent": _consent(view)})


def _run(core: Any, grant: dict[str, Any]) -> dict[str, Any]:
    return core.library_jobs.process(core.library_jobs.create(grant["id"])["id"])


def test_an_old_consent_is_refused_after_the_other_window_got_no_suggestion(sources: Any) -> None:
    core, base, router, ids = sources
    prompts = _prompts(router, "qwen")
    first, second = _offer(base), _offer(base)

    assert _run(core, _agree(base, first)[1]["grant"])["state"] == SUCCEEDED
    assert len(prompts) == 3, "the region names, and one request for each source"
    status, body = _agree(base, second)

    assert (status, body["error"] if status != 201 else None) == (409, "consent_mismatch")
    assert len(prompts) == 3
    again = _offer(base)
    assert sorted(again["source_ids"]) == sorted(ids) and (again["asked_before"], again["asked_times"]) == (2, 2)
    assert _run(core, _agree(base, again)[1]["grant"])["state"] == SUCCEEDED
    assert len(prompts) == 6, "a person who read the new number may ask again"


def test_each_later_press_outdates_the_other_window_too(sources: Any) -> None:
    """The number of sources asked before stays 2 from now on; the number of requests does not."""
    core, base, router, _ids = sources
    prompts = _prompts(router, "qwen")
    _run(core, _agree(base, _offer(base))[1]["grant"])
    first, second = _offer(base), _offer(base)
    _run(core, _agree(base, first)[1]["grant"])
    assert _offer(base)["asked_before"] == second["asked_before"] == 2
    assert _agree(base, second)[0] == 409 and len(prompts) == 6
    assert _offer(base)["asked_times"] == 4


def test_a_consent_given_before_the_other_window_started_is_refused_at_the_start(sources: Any) -> None:
    core, base, router, _ids = sources
    prompts = _prompts(router, "qwen")
    first, second = (_agree(base, _offer(base))[1]["grant"] for _ in range(2))
    _run(core, first)
    assert post(base, "/v1/library/jobs", {"grant_id": second["id"]}) == (
        409,
        {"ok": False, "error": "consent_mismatch"},
    )
    assert len(prompts) == 3 and len(core.library_jobs.list()) == 1


def test_a_press_while_the_other_window_runs_joins_it_and_is_refused_once_that_ended(sources: Any) -> None:
    core, base, router, _ids = sources
    prompts, jobs = _prompts(router, "qwen"), core.library_jobs
    second = _offer(base)
    running = _new_job(core)
    joining, late = (_agree(base, second)[1]["grant"] for _ in range(2))
    assert jobs.create(joining["id"])["id"] == running["id"]
    jobs.process(running["id"])
    with pytest.raises(ReorgError, match="consent_mismatch"):
        jobs.create(late["id"])
    assert len(prompts) == 3


def test_a_press_joins_the_job_while_its_requests_are_out(sources: Any) -> None:
    core, base, router, _ids = sources
    jobs, grant = core.library_jobs, _agree(base, _offer(base))[1]["grant"]
    joined: list[str] = []

    def press_now() -> str:
        joined.append(jobs.create(grant["id"])["id"])
        return NOTHING_FITS

    prompts, job = _prompts(router, "qwen", press_now), _new_job(core)
    assert jobs.process(job["id"])["state"] == SUCCEEDED
    assert joined == [job["id"]] * 3 and len(prompts) == 3


def test_a_grant_row_from_before_the_number_still_starts_a_first_run_only(sources: Any) -> None:
    core, base, router, _ids = sources
    prompts, jobs = _prompts(router, "qwen"), core.library_jobs
    rows = [_agree(base, _offer(base))[1]["grant"]["id"] for _ in range(2)]
    for grant_id in rows:
        old = {k: v for k, v in jobs.get_grant(grant_id).items() if k != "asked_times"}
        jobs._append(jobs.grants_file, old)
        assert "asked_times" not in jobs.get_grant(grant_id)
    assert jobs.process(jobs.create(rows[0])["id"])["state"] == SUCCEEDED
    with pytest.raises(ReorgError, match="consent_mismatch"):
        jobs.create(rows[1])
    assert len(prompts) == 3


def test_a_retry_read_before_the_other_window_retried_is_refused(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, router, region, [sid] = _refined(server, monkeypatch, "甲")
    ag.turn_off(server[1], core.auto_growth.grant())
    jobs, base = core.library_jobs, server[1]
    sent = _record(router, region, _cut_off, _cut_off)
    job = jobs.process(_new_job(core)["id"])
    both = _job_view(base, job)
    assert both["retryable"] and both["resend_batches"] == 1

    jobs.process(jobs.retry(job["id"])["id"])
    assert jobs.get(job["id"])["state"] == FAILED and sent == [[sid], [sid]]
    path = f"/v1/library/jobs/{job['id']}/retry"
    refused = post(base, path, {"asked_times": both.get("asked_times")})

    assert refused == (409, {"ok": False, "error": "consent_mismatch"}) and len(sent) == 2
    assert _job_view(base, jobs.get(job["id"]))["asked_times"] == 2


def test_the_press_under_the_standing_grant_reads_the_number_too(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, router, _region, _ids = _refined(server, monkeypatch, "甲乙")
    base, prompts = server[1], _prompts(router, "qwen")
    view = _offer(base)
    old = {"standing": True, "scope": view["scope"], "asked_times": view.get("asked_times")}
    _run(core, post(base, "/v1/library/grants", {"consent": old})[1]["grant"])
    used = ag.shown(base)["grant"]["used_tokens"]
    assert post(base, "/v1/library/grants", {"consent": old}) == (409, {"ok": False, "error": "consent_mismatch"})
    assert len(prompts) == 3 and ag.shown(base)["grant"]["used_tokens"] == used, "a refused press costs no budget"
    assert post(base, "/v1/library/grants", {"consent": {**old, "asked_times": _offer(base)["asked_times"]}})[0] == 201


def test_a_standing_request_counts_once_whether_it_was_answered_or_not(sources: Any) -> None:
    reorg, ids = sources[0].library_reorg, sources[3]
    reorg.mark_asked(ids)
    reorg.mark_asked(ids[:1], answered=True)
    assert (reorg.times_asked(set(ids)), reorg.times_asked(set(ids[:1])), reorg.times_asked(set())) == (1, 1, 0)


@pytest.mark.parametrize("new_grant_retry", [False, True])
def test_a_press_that_only_writes_a_paid_answer_is_never_refused(
    server: Any, monkeypatch: pytest.MonkeyPatch, new_grant_retry: bool
) -> None:
    core, sent, job_id, _ids = _stopped(server, monkeypatch)
    jobs = core.library_jobs
    _as_an_older_row(jobs, job_id)
    old = jobs.get(job_id)
    old["batches"][0].update(status="ambiguous", reason="ambiguous")
    jobs._append(jobs.jobs_file, {**old, "state": "PARTIAL", "reason": "request_sent_no_answer: old text"})
    view = _offer(server[1])
    assert (view["saved_job"], view["asked_times"]) == (job_id, 0)

    grant = _agree(server[1], view)[1]["grant"]
    if new_grant_retry:
        jobs.retry(job_id, grant["id"])
    assert new_grant_retry or jobs.create(grant["id"])["id"] == job_id

    assert jobs.process(job_id)["state"] == SUCCEEDED and _unplaced(core) == [] and len(sent) == 1


@pytest.mark.parametrize("by", ["press", "press under a new grant as a retry", "the retry of the screen"])
@pytest.mark.parametrize("ended", [False, True])
@pytest.mark.parametrize("gone", ["placed", "deactivate"])
def test_the_paid_answer_is_written_although_the_source_of_an_open_batch_left_the_line(
    server: Any, monkeypatch: pytest.MonkeyPatch, gone: str, ended: bool, by: str
) -> None:
    """After a reset the answer of the first batch waits for a person, and the second batch has nothing left to send."""
    core, sent, job_id, _ids = _stopped(server, monkeypatch, size=1)
    jobs, base = core.library_jobs, server[1]
    jobs.recover()
    jobs.leave_to_the_person()
    job = jobs.get(job_id)
    [answered], [other] = (b["source_ids"] for b in job["batches"])
    if gone == "placed":
        core.library.move_to_region(other, next(iter(core.library_reorg.regions())))
    else:
        assert post(base, f"/v1/library/sources/{other}/deactivate", {})[0] == 200
    if ended:
        jobs.revoke(job["grant_id"])
    view, shown = _offer(base), _job_view(base, job)

    assert (view["saved_job"], view["source_ids"], view["asked_times"]) == (job_id, [answered], 0)
    assert (shown["retryable"], shown["asked_times"], shown["resend_batches"]) == (True, 0, 0)
    if by == "the retry of the screen":
        assert post(base, f"/v1/library/jobs/{job_id}/retry", {"asked_times": view["asked_times"]})[0] == 200
    else:
        grant = _agree(base, view)[1]["grant"]
        if by != "press":
            jobs._append(jobs.jobs_file, {**job, "inputs": {**job["inputs"], "scope": grant["scope"]}})
        assert (jobs.create(grant["id"]) if by == "press" else jobs.retry(job_id, grant["id"]))["id"] == job_id
    assert _until(lambda: jobs.process(job_id)["state"] == SUCCEEDED)
    assert len(sent) == 1 and answered not in _unplaced(core)


def test_a_retry_under_a_second_grant_from_the_same_preview_is_refused_once_the_first_one_sent(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, router, region, [_sid] = _refined(server, monkeypatch, "甲")
    ag.turn_off(server[1], core.auto_growth.grant())
    jobs, view = core.library_jobs, _offer(server[1])
    sent = _record(router, region, _cut_off)
    first, second = (_agree(server[1], view)[1]["grant"] for _ in range(2))
    job = _run(core, first)

    refused = post(server[1], f"/v1/library/jobs/{job['id']}/retry", {"grant_id": second["id"]})
    assert refused == (409, {"ok": False, "error": "consent_mismatch"}) and len(sent) == 1
    fresh = _agree(server[1], _offer(server[1]))[1]["grant"]
    assert jobs.retry(job["id"], fresh["id"])["state"] == PENDING


def test_an_older_retry_is_refused_although_the_other_window_got_an_answer_for_a_part(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The open batch left twice, and both batches together left twice before the other window retried."""
    core, router, region, _ids = _refined(server, monkeypatch, "甲乙")
    ag.turn_off(server[1], core.auto_growth.grant())
    jobs = core.library_jobs
    sent = _record(router, region, NOT_JSON, NOT_JSON, NOT_JSON, NOT_JSON, NOT_JSON, NOT_JSON, NOTHING_FITS, _cut_off)
    job = jobs.process(_new_job(core)["id"])
    assert (job["state"], len(sent)) == (FAILED, 6), "two batches, each with its two paid retries"
    jobs._append(jobs.grants_file, {**jobs.get_grant(job["grant_id"]), "used_calls": 0})
    older = jobs.retry_offer(job)
    jobs.process(jobs.retry(job["id"], asked_times=older["asked_times"])["id"])
    assert len(sent) == 8

    with pytest.raises(ReorgError, match="consent_mismatch"):
        jobs.retry(job["id"], asked_times=older["asked_times"])
    assert jobs.retry(job["id"], asked_times=jobs.retry_offer(jobs.get(job["id"]))["asked_times"])["state"] == PENDING


def _two_jobs(core: Any, working: dict[str, Any], stopped: dict[str, Any]) -> tuple[str, str]:
    """The sources of one press in two jobs, half each."""
    jobs, job = core.library_jobs, _new_job(core)
    source = {s["id"]: s for s in job["inputs"]["sources"]}
    half = len(job["batches"]) // 2
    parts = {job["id"]: (working, job["batches"][:half]), "ljob_stopped": (stopped, job["batches"][half:])}
    for name, (state, batches) in parts.items():
        inputs = {**job["inputs"], "sources": [source[sid] for b in batches for sid in b["source_ids"]]}
        jobs._append(jobs.jobs_file, {**job, "id": name, "naming": None, "batches": batches, "inputs": inputs, **state})
    return job["id"], "ljob_stopped"


@pytest.mark.parametrize("state", [PENDING, RUNNING])
@pytest.mark.parametrize("newer", ["stopped", "working"])
def test_the_consent_names_only_the_sources_of_the_job_it_joins(sources: Any, state: str, newer: str) -> None:
    core, base, _router, [a, b] = sources
    later = "2100-01-01T00:00:00+00:00"
    at: dict[str, dict[str, Any]] = {"working": {}, "stopped": {}, newer: {"created_at": later}}
    working, stopped = _two_jobs(
        core, {"state": state, **at["working"]}, {"state": WAITING_APPROVAL, "reason": "x", **at["stopped"]}
    )
    view = _offer(base)

    assert (view["source_ids"], view["count"], view["batches"]) == ([a], 1, 1)
    assert [(h["source_id"], h["job_id"], h["job_state"]) for h in view["held"]] == [(b, stopped, WAITING_APPROVAL)]
    assert (view["over"], view["later"], view["busy"], view["saved_job"]) == (0, 0, 0, None)
    grant = _agree(base, view)[1]["grant"]
    assert [s["id"] for s in grant["sources"]] == [a]
    assert core.library_jobs.create(grant["id"])["id"] == working


def test_a_source_the_running_job_is_done_with_is_not_named_as_one_it_will_take(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, _router, _region, [a, b, c] = _refined(server, monkeypatch, "甲乙丙")
    ag.turn_off(server[1], core.auto_growth.grant())
    jobs, job = core.library_jobs, _new_job(core)
    first, second, third = job["batches"]
    done = {**first, "status": BATCH_DONE, "calls": 1, "request_id": "req_1", "skipped": [], "missing": [a]}
    jobs._save(job, state=RUNNING, batches=[done, {**second, "status": "failed", "calls": 3}, third])
    assert third["status"] == BATCH_PENDING
    view = _offer(server[1])
    assert view["source_ids"] == [c] and {h["source_id"] for h in view["held"]} == {a, b}


@pytest.mark.parametrize("change", ["left out, then back in line", "changed"])
@pytest.mark.parametrize("out", [False, True])
def test_a_press_names_no_source_that_the_job_under_way_leaves_out(
    server: Any, monkeypatch: pytest.MonkeyPatch, out: bool, change: str
) -> None:
    core, router, region, [a, b] = _refined(server, monkeypatch, "甲乙")
    jobs, base = core.library_jobs, server[1]
    ag.turn_off(base, core.auto_growth.grant())
    monkeypatch.setattr(jobs, "wake", lambda: None)
    named: list[list[str]] = []

    def press() -> None:
        if change == "changed":
            real = core.library.content_hash
            monkeypatch.setattr(core.library, "content_hash", lambda sid: real(sid) + "new" * (sid == b))
        else:
            assert post(base, f"/v1/knowledge/{b.removeprefix('source.ingest.')}/activate", {})[0] == 200
        for _ in range(2):
            view = _offer(base)
            named.append(view["source_ids"])
            status, body = _agree(base, view)
            assert status == 201, body
            assert post(base, "/v1/library/jobs", {"grant_id": body["grant"]["id"]})[1]["job"]["id"] == job_id

    def answer() -> str:
        if out:
            press()
        return NOTHING_FITS

    sent = _record(router, region, _cut_off, _cut_off, answer, NOTHING_FITS)
    job_id = _new_job(core)["id"]
    jobs.process(job_id)
    router.health.clear()
    if len(sent) < 2:
        jobs.process(jobs.retry(job_id)["id"])
        router.health.clear()
    assert sent == [[a], [b]]
    if change != "changed":
        assert post(base, f"/v1/library/sources/{b}/deactivate", {})[0] == 200
    assert _agree(base, _offer(base))[0] == 201
    assert jobs.create(_agree(base, _offer(base))[1]["grant"]["id"])["state"] == PENDING
    if not out:
        press()
    jobs.process(job_id)
    assert named == [[a], [a]] and sent == [[a], [b], [a]]


@pytest.fixture
def two_with_b(server: Any, monkeypatch: pytest.MonkeyPatch) -> tuple[Any, str, Any, list[str], list[Any], str, str]:
    """The first job stopped before it sent the second source, and went on without it. That source came back, so a
    second job took it."""
    core, router, region, ids = _refined(server, monkeypatch, "甲乙")
    b, jobs, base = ids[1], core.library_jobs, server[1]
    ag.turn_off(base, core.auto_growth.grant())
    sent = _record(router, region)
    first = _new_job(core)
    jobs._save(first, state=WAITING_APPROVAL, reason="provider_unavailable")
    assert post(base, f"/v1/library/sources/{b}/deactivate", {})[0] == 200
    assert _new_job(core)["id"] == first["id"]
    assert post(base, f"/v1/knowledge/{b.removeprefix('source.ingest.')}/activate", {})[0] == 200
    second = _new_job(core)
    assert second["id"] != first["id"] and [s["id"] for s in second["inputs"]["sources"]] == [b]
    return core, base, region, ids, sent, first["id"], second["id"]


def test_a_source_that_another_job_under_way_has_is_not_named_for_the_job_that_waits(two_with_b: Any) -> None:
    core, base, _region, [a, b], sent, first, second = two_with_b
    jobs = core.library_jobs
    jobs._save(jobs.get(first), reason=NO_MODEL_YET)

    view = _offer(base)
    assert (view["source_ids"], [(h["source_id"], h["job_id"]) for h in view["held"]]) == ([a], [(b, second)])
    assert jobs.create(_agree(base, view)[1]["grant"]["id"])["id"] == first
    jobs.process(first)
    assert sent == [[a]]


@pytest.mark.parametrize("first_is_filed", [False, True])
def test_a_press_sends_a_source_that_two_jobs_waiting_for_a_model_both_have(
    two_with_b: Any, first_is_filed: bool
) -> None:
    core, base, region, [a, b], sent, first, second = two_with_b
    jobs = core.library_jobs
    for job_id in (first, second):
        jobs._save(jobs.get(job_id), reason=NO_MODEL_YET)
    if first_is_filed:
        core.library.move_to_region(a, region.id)

    view = _offer(base)
    assert sorted(view["source_ids"]) == sorted([b] if first_is_filed else [a, b])
    jobs.create(_agree(base, view)[1]["grant"]["id"])
    for job in reversed(jobs._jobs()):
        jobs.process(job["id"])
    assert sorted(sid for request in sent for sid in request) == sorted(view["source_ids"])


def test_a_source_left_out_of_a_saved_answer_is_not_named_as_one_it_writes(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, sent, job_id, [a, b] = _stopped(server, monkeypatch)
    jobs, base = core.library_jobs, server[1]
    jobs.recover()
    jobs.leave_to_the_person()
    job = jobs.get(job_id)
    jobs._save(job, batches=[{**job["batches"][0], "skipped": [b]}])

    view = _offer(base)
    assert (view["saved_job"], view["source_ids"], view["over"]) == (job_id, [a], 0)
    assert [(h["source_id"], h["job_id"]) for h in view["held"]] == [(b, job_id)]
    jobs.process(jobs.create(_agree(base, view)[1]["grant"]["id"])["id"])
    assert _unplaced(core) == [b] == _offer(base)["source_ids"] and len(sent) == 1
