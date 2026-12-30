"""What the organise screen reads: the title of each source, how many naming calls a press can make, and what one run
leaves for a later press.

Synthetic providers on the real router. No network, no keys, no paid calls.
"""

from __future__ import annotations

from typing import Any

import pytest

from sai.knowledge import library_reorg
from sai.knowledge.job_rows import NO_MODEL_YET, PENDING, SUCCEEDED
from sai.knowledge.taken_away import RECLASSIFIED
from tests.knowledge import test_auto_growth as ag
from tests.knowledge.test_sai229_chain_refusals import _new_job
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
    core, router, _ids = _imported(server, monkeypatch, "甲乙丙丁"[: 2 * batches_each])
    _two_waiting_jobs(core, router, batches_each)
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
