"""A press asks about the sources never asked first, then resumes a stopped job, and only then asks again."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from sai.knowledge.library_jobs import SUCCEEDED, WAITING_APPROVAL
from tests.knowledge.test_library_jobs import WS, FakeRouter, _consent_of, _feed, _html, _job, _reject, _reply, _setup


def test_a_source_that_never_gets_a_suggestion_does_not_keep_a_stopped_job_waiting(tmp_path: Path) -> None:
    router = FakeRouter()
    jobs, reorg, service, ids = _setup(tmp_path, router)
    _grant, held = _job(jobs, reorg, max_tokens=100)
    assert jobs.process(held["id"])["state"] == WAITING_APPROVAL
    cid = service.create(WS, "later")["id"]
    service.add_file(cid, WS, "x/new.html", _feed(_html("new", "新的")))
    new = [f"source.ingest.{i['run_id']}" for i in service.inventory(cid, WS)["items"] if i["status"] == "STAGED"]
    router.reply = json.dumps({"proposals": []})

    def press() -> tuple[dict[str, Any], dict[str, Any]]:
        view = jobs.preview()
        return view, jobs.create(jobs.grant(consent=_consent_of(view))["id"])

    view, first = press()
    assert view["source_ids"] == new and view["asked_before"] == 0
    assert jobs.process(first["id"])["state"] == SUCCEEDED and reorg.pending() == []

    view, again = press()
    assert sorted(view["source_ids"]) == sorted(ids) and view["held"] == [] and view["asked_before"] == 0
    assert again["id"] == held["id"], "the asked source is not paid for again, and the stopped job goes on"
    router.reply = _reply(ids)
    assert jobs.process(held["id"])["state"] == SUCCEEDED and len(router.calls) == 2

    view, third = press()
    assert view["source_ids"] == new and view["asked_before"] == 1, "only the person's press asks about it again"
    assert third["id"] not in (first["id"], held["id"])


def test_a_press_asks_new_sources_before_those_already_asked_about(tmp_path: Path) -> None:
    router = FakeRouter()
    jobs, reorg, service, ids = _setup(tmp_path, router)
    router.reply = json.dumps({"proposals": []})
    _grant, job = _job(jobs, reorg)
    assert jobs.process(job["id"])["state"] == SUCCEEDED
    assert sorted(jobs.preview()["source_ids"]) == sorted(ids) and jobs.preview()["asked_before"] == 2
    cid = service.create(WS, "later")["id"]
    service.add_file(cid, WS, "x/new.html", _feed(_html("new", "新的")))
    new = [f"source.ingest.{i['run_id']}" for i in service.inventory(cid, WS)["items"] if i["status"] == "STAGED"]
    view = jobs.preview()
    assert view["source_ids"] == new and view["count"] == 1 and view["asked_before"] == 0 and view["held"] == []


def test_a_source_the_person_asked_for_again_is_not_kept_back(tmp_path: Path) -> None:
    router = FakeRouter()
    jobs, reorg, _service, ids = _setup(tmp_path, router)
    router.reply = _reply(ids[:1])
    _grant, job = _job(jobs, reorg)
    assert jobs.process(job["id"])["state"] == SUCCEEDED
    _reject(reorg, reorg.pending()[0]["id"])
    reorg.ask_again(ids[0])
    view = jobs.preview()
    assert view["source_ids"] == ids[:1] and view["asked_before"] == 0, "it goes before the one with no suggestion"
