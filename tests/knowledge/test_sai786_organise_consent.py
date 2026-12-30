"""What the organise screen reads: the title of each source, how many naming calls a press can make, and what one run
leaves for a later press.

Synthetic providers on the real router. No network, no keys, no paid calls.
"""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any

import pytest

from sai.knowledge import library_jobs, library_reorg
from sai.knowledge.job_requests import estimate_tokens
from sai.knowledge.job_rows import ANSWERED, NO_MODEL_YET, PENDING, SUCCEEDED
from sai.knowledge.library_jobs import PROMPT_SLACK, LibraryJobs
from sai.knowledge.library_reorg import LibraryReorg
from sai.knowledge.taken_away import RECLASSIFIED
from tests.knowledge import test_auto_growth as ag
from tests.knowledge.test_sai229_chain_refusals import _new_job
from tests.knowledge.test_sai736_paid_batch_once import NOTHING_FITS, _record
from tests.knowledge.test_sai738_missed_pickup import _refined, _unreadable
from tests.knowledge.test_sai758_organise_tail import LOCAL, _job_view, _offer, _wait_for_a_model
from tests.knowledge.test_sai758_press_and_consent import _limited, _prompts

server = ag.server  # the runtime fixture of test_auto_growth


def _imported(server: Any, monkeypatch: pytest.MonkeyPatch, titles: str) -> tuple[Any, Any, list[str]]:
    core, router, _region, ids = _refined(server, monkeypatch, titles)
    ag.turn_off(server[1], core.auto_growth.grant())
    return core, router, ids


def _two_waiting_jobs(core: Any, router: Any, batches_each: int) -> None:
    jobs, job = core.library_jobs, _new_job(core)
    source = {s["id"]: s for s in job["inputs"]["sources"]}
    half = {job["id"]: job["batches"][:batches_each], "ljob_second": job["batches"][batches_each:]}
    for name, batches in half.items():
        inputs = {**job["inputs"], "sources": [source[sid] for b in batches for sid in b["source_ids"]]}
        jobs._append(jobs.jobs_file, {**job, "id": name, "batches": batches, "inputs": inputs})
    jobs.recover()
    _limited(router)
    assert {jobs.process(j["id"])["reason"] for j in jobs.list()} == {NO_MODEL_YET}


def test_a_job_names_a_source_whose_file_cannot_be_read(server: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    core, _router, [lost, other] = _imported(server, monkeypatch, "甲乙")
    job = _new_job(core)
    with _unreadable(core, lost):
        core.library._cache.clear()
        assert lost not in {s["id"] for s in core.library.list_sources()}
        assert _job_view(server[1], job)["titles"] == {lost: "甲", other: "乙"}


@pytest.mark.parametrize("readable", [True, False])
@pytest.mark.parametrize("how", ["owner", RECLASSIFIED, "off"])
def test_a_job_does_not_name_a_source_the_person_took_away(
    server: Any, monkeypatch: pytest.MonkeyPatch, how: str, readable: bool
) -> None:
    core, _router, [gone, other] = _imported(server, monkeypatch, "甲乙")
    job = _new_job(core)
    if how == "off":
        core.library.set_off([gone], True)
    else:
        core.library.withdraw(gone, reason=how)
    with _unreadable(core, *([] if readable else [gone])):
        assert _job_view(server[1], job)["titles"] == {other: "乙"}


@pytest.mark.parametrize("batches_each", [1, 2])
def test_the_consent_names_the_naming_call_of_each_job_it_goes_on_with(
    server: Any, monkeypatch: pytest.MonkeyPatch, batches_each: int
) -> None:
    core, router, ids = _imported(server, monkeypatch, "甲乙丙丁"[: 2 * batches_each])
    _two_waiting_jobs(core, router, batches_each)
    one_job = core.library_jobs.get_grant(core.library_jobs.list()[0]["grant_id"])
    prompts = _prompts(router, LOCAL)
    jobs, view = core.library_jobs, _offer(server[1])

    pressed = _new_job(core)
    assert {jobs.process(j["id"])["state"] for j in jobs.list()} == {SUCCEEDED}

    naming = [p for p in prompts if "CATALOGUE:" not in p]
    assert (view["naming_calls"], len(naming)) == (2, 2)
    batches = 2 * batches_each
    assert view["max_calls"] == 2 + batches * (1 + library_reorg.RETRIES_PER_BATCH)
    grant = jobs.get_grant(pressed["grant_id"])
    assert grant["max_calls"] == view["max_calls"] and grant["used_calls"] == len(prompts) == 2 + batches
    assert grant["used_tokens_est"] <= grant["max_tokens"]
    names = core.library_reorg.naming_request(core.library_reorg.catalogue(ids))
    assert grant["max_tokens"] - one_job["max_tokens"] == PROMPT_SLACK + estimate_tokens(names)


def test_a_waiting_job_with_nothing_left_to_send_adds_no_naming_call(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, router, ids = _imported(server, monkeypatch, "甲乙丙")
    _two_waiting_jobs(core, router, 2)
    jobs = core.library_jobs
    job = next(j for j in jobs.list() if j["id"] != "ljob_second")
    # An answer this computer could not write yet, and a source the person turned off since.
    answered = {**job["batches"][0], "status": ANSWERED, "calls": 1}
    jobs._append(
        jobs.jobs_file,
        {**job, "batches": [answered, job["batches"][1]], "checkpoint": {"answers": {"0": NOTHING_FITS}}},
    )
    core.library.set_off([ids[1]], True)
    [new] = ag.import_files(server[1], {"new.html": "丁"})
    prompts = _prompts(router, LOCAL)

    view = _offer(server[1])
    _new_job(core)
    for j in jobs.list():
        jobs.process(j["id"])

    naming = [p for p in prompts if "CATALOGUE:" not in p]
    assert (sorted(view["source_ids"]), view["naming_calls"], len(naming)) == (sorted([ids[2], new]), 1, 1)


def test_the_screen_says_how_many_sources_are_left_for_a_later_press(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, router, ids = _imported(server, monkeypatch, "甲乙丙丁戊")
    assert (_offer(server[1])["count"], _offer(server[1])["over"]) == (5, 0)
    monkeypatch.setattr(library_reorg, "MAX_CATALOGUE", 2)

    view = _offer(server[1])
    assert (view["source_ids"], view["over"], view["later"], view["busy"]) == (ids[:2], 3, 0, 0)

    _prompts(router, "qwen")
    assert core.library_jobs.process(_new_job(core)["id"])["state"] == SUCCEEDED
    view = _offer(server[1])
    assert (view["source_ids"], view["over"], view["later"]) == (ids[2:4], 1, 2), "each is counted once"


def test_sources_that_were_all_asked_before_are_left_for_a_later_press_too(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, _router, ids = _imported(server, monkeypatch, "甲乙丙")
    core.library_reorg.mark_asked(ids, answered=True)
    monkeypatch.setattr(library_reorg, "MAX_CATALOGUE", 2)
    view = _offer(server[1])
    assert (view["source_ids"], view["over"], view["later"]) == (ids[:2], 1, 0)


def test_a_waiting_job_with_only_sources_behind_the_limit_is_listed(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, router, [old] = _imported(server, monkeypatch, "甲")
    waits = _wait_for_a_model(core, router)
    core.library_reorg.mark_asked([old], answered=True)  # an asked source stands behind the others
    new = [sid for n in "乙丙丁" for sid in ag.import_files(server[1], {f"{n}.html": n})]
    monkeypatch.setattr(library_reorg, "MAX_CATALOGUE", 2)

    view = _offer(server[1])

    assert [(h["source_id"], h["job_id"], h["job_state"]) for h in view["held"]] == [(old, waits["id"], PENDING)]
    assert (view["source_ids"], view["over"]) == (new[:2], 1), "the listed one is not counted again"
    pressed = _new_job(core)
    assert pressed["id"] != waits["id"]
    assert core.library_jobs.get(waits["id"])["grant_id"] == waits["grant_id"], "it keeps its own consent"


def test_a_source_behind_the_limit_is_not_among_those_the_consent_names(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, router, [first, behind] = _imported(server, monkeypatch, "甲乙")
    monkeypatch.setattr(library_reorg, "BATCH_SIZE", 2)
    _wait_for_a_model(core, router)
    monkeypatch.setattr(library_reorg, "MAX_CATALOGUE", 1)
    view = _offer(server[1])
    assert (view["source_ids"], view["over"], view["held"]) == ([first], 1, [])
    prompts = _prompts(router, LOCAL)

    done = core.library_jobs.process(_new_job(core)["id"])

    shown = _job_view(server[1], done)
    assert [b["skipped"] for b in shown["batches"]] == [[behind]] and all(behind not in p for p in prompts)
    assert [s["id"] for s in shown["inputs"]["sources"]] == [first], "the screen tells it from a changed source by this"
    assert _offer(server[1])["source_ids"] == [behind]


def _press(core: Any, base: str, sent: list[list[str]]) -> list[str]:
    """What one press sends. The preview, the consent and the requests have the same sources in the same order."""
    before, view = len(sent), _offer(base)
    job = _new_job(core)
    assert core.library_jobs.process(job["id"])["state"] == SUCCEEDED
    out = [sid for request in sent[before:] for sid in request]
    named = [s["id"] for s in core.library_jobs.get_grant(job["grant_id"])["sources"]]
    assert view["source_ids"] == named == out
    return out


def _nothing_fits(server: Any, monkeypatch: pytest.MonkeyPatch, titles: str) -> tuple[Any, list[str], list[list[str]]]:
    core, router, region, ids = _refined(server, monkeypatch, titles)
    ag.turn_off(server[1], core.auto_growth.grant())
    return core, ids, _record(router, region, *[NOTHING_FITS] * 40)


def test_each_press_sends_the_sources_the_press_before_it_left_over(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, ids, sent = _nothing_fits(server, monkeypatch, "甲乙丙丁戊")
    monkeypatch.setattr(library_reorg, "MAX_CATALOGUE", 3)
    pressed = [[ids.index(sid) for sid in _press(core, server[1], sent)] for _ in range(6)]
    assert pressed == [[0, 1, 2], [3, 4], [0, 1, 2], [3, 4, 0], [1, 2, 3], [4, 0, 1]]


def test_the_order_holds_over_new_deleted_and_changed_sources_a_restart_and_a_clock_that_goes_back(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, [a, b, c, d, e], sent = _nothing_fits(server, monkeypatch, "甲乙丙丁戊")
    monkeypatch.setattr(library_reorg, "MAX_CATALOGUE", 3)
    real, pressed = library_jobs._now, 0

    def press() -> list[str]:
        nonlocal pressed
        pressed += 1
        monkeypatch.setattr(library_jobs, "_now", lambda: real() - timedelta(days=pressed))
        return _press(core, server[1], sent)

    assert [press(), press()] == [[a, b, c], [d, e]]
    core.library.withdraw(a, reason="owner")
    [new] = ag.import_files(server[1], {"new.html": "己"})
    [changed] = ag.import_files(server[1], {"1.html": "乙"}, body="換了一個原則")
    assert b not in core.library_reorg.in_line(), "the older version is out"
    assert press() == [new, changed]

    core.library_reorg = LibraryReorg(core.library, router=core.library_reorg.router)
    core.library_jobs = LibraryJobs(core.library_reorg)
    assert [press(), press(), press()] == [[c, d, e], [new, changed, c], [d, e, new]]


@pytest.mark.parametrize("older_row", [False, True])
def test_a_source_the_standing_run_asked_about_later_goes_behind_the_ones_a_press_sent(
    server: Any, monkeypatch: pytest.MonkeyPatch, older_row: bool
) -> None:
    core, [a, b], sent = _nothing_fits(server, monkeypatch, "甲乙")
    _press(core, server[1], sent)
    [new] = ag.import_files(server[1], {"new.html": "丙"})
    reorg = core.library_reorg
    reorg.mark_asked([new])
    if older_row:  # from before `after` was written: it still counts as asked, once before the sources of the jobs
        rows = [json.loads(line) for line in reorg.file.read_text(encoding="utf-8").splitlines()]
        assert rows[-1].pop("after")
        reorg.file.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    assert reorg.in_line() == ([new, a, b] if older_row else [a, b, new])
    assert _press(core, server[1], sent) and reorg.in_line() == ([new, a, b] if older_row else [a, b, new])


def test_a_source_the_person_asked_for_again_goes_behind_the_ones_never_asked(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, _router, [a, b] = _imported(server, monkeypatch, "甲乙")
    reorg = core.library_reorg
    reorg._append({"id": "p1", "source_id": a, "status": "REJECTED", "v": library_reorg.PROPOSAL_VERSION})
    assert reorg.in_line() == [b]
    reorg.ask_again(a)
    assert reorg.in_line() == [b, a]


def test_a_source_that_a_standing_request_has_out_takes_no_place_in_the_run(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, _router, ids = _imported(server, monkeypatch, "甲乙丙丁")
    monkeypatch.setattr(library_reorg, "MAX_CATALOGUE", 2)
    monkeypatch.setattr(core.library_jobs, "_standing_out", lambda: {ids[0]})
    view = _offer(server[1])
    assert (view["source_ids"], view["over"], view["busy"]) == (ids[1:3], 1, 1)
