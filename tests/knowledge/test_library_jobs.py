"""LIBRARY-JOBS-001 (WS-B): grants, durable jobs, cancel, retry, recovery. Mock router only."""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from sai.knowledge.ingestion.collection import CollectionService
from sai.knowledge.library import Library
from sai.knowledge.library_jobs import (
    AMBIGUOUS, CANCELLED, FAILED, MAX_TTL_HOURS, PARTIAL, PENDING, RUNNING, SUCCEEDED, WAITING_APPROVAL, LibraryJobs,
)
from sai.knowledge.library_reorg import LibraryReorg, ReorgError

WS = "workspace.local-default"


class Crash(BaseException):
    """Stands in for the process dying while a request is out."""


class FakeRouter:
    """One network-looking provider. Records every call and its routing arguments."""

    def __init__(self, reply=None, *, raises=None, status="ok", on_call=None, error_code="RATE_LIMITED") -> None:
        self.reply, self.raises, self.status, self.on_call = reply, raises, status, on_call
        self.error_code = error_code
        self.refusal = None
        self.calls = []
        self.providers = {"fakeprov": SimpleNamespace(base_url="https://api.fake.example/v1", model="fake-model")}

    def eligible_providers(self, **_kw):
        return list(self.providers)

    def model_chain(self, name, capability=None):
        return ["fake-model"]

    def route_refusal(self, provider, model):
        return self.refusal

    def generate_request(self, request, **kw):
        self.calls.append(kw)
        if self.on_call:
            self.on_call()
        if self.raises:
            raise self.raises
        return SimpleNamespace(
            status=self.status,
            text=self.reply,
            model="fake-model",
            provider="fakeprov",
            error_code=self.error_code if self.status != "ok" else None,
        )


def _html(title, body):
    return f"<html><head><title>{title}</title></head><body><h1>{title}</h1><p>{body}</p></body></html>".encode()


def _feed(data):
    return lambda sink: (sink(data), len(data))[1]


def _setup(tmp_path, router, *, workspace=WS):
    staging = tmp_path / "staging"
    library = Library(workspace, root=tmp_path / "knowledge", staging_root=staging)
    service = CollectionService(root=tmp_path / "col", staging_root=staging)
    service.library = library
    cid = service.create(workspace, "c")["id"]
    for path, data in {"d/a.html": _html("a", "血壓"), "d/b.html": _html("b", "胰島素")}.items():
        service.add_file(cid, workspace, path, _feed(data))
    ids = [f"source.ingest.{i['run_id']}" for i in service.inventory(cid, workspace)["items"] if i["status"] == "STAGED"]
    reorg = LibraryReorg(library, router=router)
    return LibraryJobs(reorg), reorg, service, ids


def _reply(ids):
    return json.dumps({"proposals": [{"source_id": sid, "new_region": "醫學", "title": f"T{i}"}
                                     for i, sid in enumerate(ids)]}, ensure_ascii=False)


def _consent(reorg):
    view = reorg.preview()
    return {"purpose": view["purpose"], "provider": view["provider"], "scope": view["scope"]}


def _consent_of(view):
    return {"purpose": view["purpose"], "provider": view["provider"], "scope": view["scope"]}


def _job(jobs, reorg, **grant_kw):
    grant = jobs.grant(consent=_consent(reorg), **grant_kw)
    return grant, jobs.create(grant["id"])


def test_grant_binds_everything_and_never_widens(tmp_path):
    router = FakeRouter()
    jobs, reorg, _s, ids = _setup(tmp_path, router)
    grant = jobs.grant(consent=_consent(reorg), ttl_hours=500, max_calls=99)
    assert grant["purpose"] == "library_reorg" and grant["workspace_id"] == WS
    assert sorted(s["id"] for s in grant["sources"]) == sorted(ids) and all(s["content_hash"] for s in grant["sources"])
    assert (grant["provider"], grant["model"], grant["egress_host"]) == ("fakeprov", "fake-model", "api.fake.example")
    assert grant["max_calls"] == 3
    expires = datetime.fromisoformat(grant["expires_at"])
    assert expires - datetime.now(timezone.utc) <= timedelta(hours=MAX_TTL_HOURS, seconds=5)
    assert grant["authorization"]["actor"] == "owner" and grant["authorization"]["via"] == "POST /v1/library/grants"
    for bad in (None, True, {"purpose": "essence"}):
        with pytest.raises(ReorgError):
            jobs.grant(consent=bad)
    with pytest.raises(ReorgError) as err:
        jobs.grant(consent={**_consent(reorg), "provider": "openai"})
    assert err.value.code == "consent_mismatch"
    with pytest.raises(ReorgError) as err:
        jobs.grant(consent=_consent(reorg), max_cost_usd=0.5)
    assert err.value.code == "price_required"
    assert router.calls == []


def test_a_job_runs_once_to_the_named_provider_and_model(tmp_path):
    router = FakeRouter()
    jobs, reorg, _s, ids = _setup(tmp_path, router)
    router.reply = _reply(ids)
    grant, job = _job(jobs, reorg)
    done = jobs.process(job["id"])
    assert done["state"] == SUCCEEDED and done["result"]["proposals"] == 2
    assert [b["status"] for b in done["batches"]] == ["done"] and done["v"] == 2
    assert len(router.calls) == 1
    assert router.calls[0]["provider"] == "fakeprov" and router.calls[0]["model"] == "fake-model"
    assert router.calls[0]["only_providers"] == frozenset({"fakeprov"}) and router.calls[0]["allow_fallback"] is False
    assert all(p.get("job_id") == job["id"] for p in reorg.pending())
    assert jobs.get_grant(grant["id"])["used_calls"] == 1
    assert jobs.process(job["id"])["state"] == SUCCEEDED and len(router.calls) == 1


def test_writing_proposals_again_adds_no_duplicates(tmp_path):
    router = FakeRouter()
    jobs, reorg, _s, ids = _setup(tmp_path, router)
    router.reply = _reply(ids)
    _grant, job = _job(jobs, reorg)
    done = jobs.process(job["id"])
    jobs._save(done, state=PENDING, batches=[{**done["batches"][0], "status": "answered"}])
    again = jobs.process(job["id"])
    assert again["state"] == SUCCEEDED and len(router.calls) == 1
    assert len(reorg.pending()) == 2


def _rows(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_a_save_writes_only_what_changed_and_each_answer_once(tmp_path):
    router = FakeRouter()
    jobs, reorg, _s, ids = _setup(tmp_path, router)
    router.reply = _reply(ids)
    grant, job = _job(jobs, reorg)
    done = jobs.process(job["id"])
    assert done["state"] == SUCCEEDED
    rows = _rows(jobs.jobs_file)
    assert "patch" not in rows[0] and all(r["patch"] == 1 and "checkpoint" not in r for r in rows[1:])
    assert [r["answers"] for r in rows if "answers" in r] == [{"0": router.reply}]
    assert all(set(r) == {"patch", "id", "used_calls", "used_tokens_est", "at"} for r in _rows(jobs.grants_file)[1:])
    restarted = LibraryJobs(reorg)
    assert restarted.get(job["id"]) == jobs.get(job["id"]) == done
    assert restarted.get(job["id"])["checkpoint"] == {"answers": {"0": router.reply}}
    assert restarted.get_grant(grant["id"])["used_calls"] == 1


def test_whole_job_rows_from_before_patches_still_load_and_run(tmp_path):
    """Rows shaped as every row was before SAI-620: each one whole, its answers in checkpoint."""
    router = FakeRouter()
    jobs, reorg, _s, ids = _setup(tmp_path, router)
    _grant, job = _job(jobs, reorg)
    answered = {
        **job,
        "state": RUNNING,
        "batches": [{**job["batches"][0], "status": "answered", "calls": 1, "model": "fake-model"}],
        "checkpoint": {"answers": {"0": _reply(ids)}},
    }
    jobs._append(jobs.jobs_file, answered)
    restarted = LibraryJobs(LibraryReorg(reorg.library, router=router))
    assert restarted.get(job["id"])["checkpoint"]["answers"] == {"0": _reply(ids)}
    assert restarted.recover() == [job["id"]]
    done = restarted.process(job["id"])
    assert done["state"] == SUCCEEDED and router.calls == [] and len(reorg.pending()) == 2
    assert LibraryJobs(reorg).get(job["id"]) == done


def test_reading_jobs_parses_the_file_once_until_it_changes(tmp_path, monkeypatch):
    from sai.knowledge import library_jobs

    router = FakeRouter()
    jobs, reorg, _s, ids = _setup(tmp_path, router)
    router.reply = _reply(ids)
    _grant, job = _job(jobs, reorg)
    jobs.process(job["id"])
    reads = []
    real = library_jobs.read_jsonl_safe
    monkeypatch.setattr(library_jobs, "read_jsonl_safe", lambda path: reads.append(path) or real(path))
    for _ in range(20):
        assert jobs.get(job["id"])["state"] == SUCCEEDED and len(jobs.list()) == 1
    jobs._save(jobs.get(job["id"]), reason="saved here")
    assert jobs.get(job["id"])["reason"] == "saved here" and reads == []
    other = LibraryJobs(reorg)
    other._save(other.get(job["id"]), reason="saved elsewhere")
    assert jobs.get(job["id"])["reason"] == "saved elsewhere" and jobs.jobs_file in reads


def test_a_patch_row_of_an_unknown_version_is_skipped(tmp_path):
    router = FakeRouter()
    jobs, reorg, _s, _ids = _setup(tmp_path, router)
    grant, job = _job(jobs, reorg)
    jobs._append(jobs.jobs_file, {"patch": 2, "id": job["id"], "state": SUCCEEDED})
    jobs._append(jobs.grants_file, {"patch": 2, "id": grant["id"], "used_calls": 99})
    restarted = LibraryJobs(reorg)
    assert restarted.get(job["id"])["state"] == PENDING
    assert restarted.get_grant(grant["id"])["used_calls"] == 0


def test_changing_a_returned_job_or_grant_changes_neither_the_cache_nor_the_next_save(tmp_path):
    router = FakeRouter()
    jobs, reorg, _s, _ids = _setup(tmp_path, router)
    grant, job = _job(jobs, reorg)
    jobs.get_grant(grant["id"])["used_calls"] = 7
    jobs.list()[0]["state"] = SUCCEEDED
    mine = jobs.get(job["id"])
    mine["batches"][0]["status"] = "done"
    assert jobs.get_grant(grant["id"])["used_calls"] == 0
    assert jobs.get(job["id"])["state"] == PENDING
    assert jobs.get(job["id"])["batches"][0]["status"] == "pending"
    jobs._save(jobs.get(job["id"]), batches=mine["batches"])
    assert LibraryJobs(reorg).get(job["id"])["batches"][0]["status"] == "done"


def test_a_crash_while_the_request_is_out_is_never_resent(tmp_path):
    router = FakeRouter(raises=Crash())
    jobs, reorg, _s, ids = _setup(tmp_path, router)
    _grant, job = _job(jobs, reorg, max_calls=1)
    with pytest.raises(Crash):
        jobs.process(job["id"])
    assert jobs.get(job["id"])["state"] == RUNNING and jobs.get(job["id"])["batches"][0]["status"] == "sent"
    restarted = LibraryJobs(LibraryReorg(reorg.library, router=FakeRouter(_reply(ids))))
    assert restarted.recover() == [job["id"]]
    after = restarted.get(job["id"])
    assert after["state"] == PARTIAL and after["batches"][0]["status"] == AMBIGUOUS
    assert "may have been charged" in after["reason"]
    assert restarted.process(job["id"])["state"] == PARTIAL
    assert restarted.reorg.router.calls == []
    restarted.retry(job["id"])
    assert restarted.process(job["id"])["reason"] == "calls_used_up"
    assert restarted.reorg.router.calls == []
    new_grant = restarted.grant(consent=_consent(restarted.reorg))
    restarted.retry(job["id"], grant_id=new_grant["id"])
    assert restarted.process(job["id"])["state"] == SUCCEEDED
    assert len(restarted.reorg.router.calls) == 1


def test_an_exception_from_the_call_is_ambiguous_not_retried(tmp_path):
    router = FakeRouter(raises=TimeoutError("read timed out"))
    jobs, reorg, _s, _ids = _setup(tmp_path, router)
    _grant, job = _job(jobs, reorg, max_calls=3)
    after = jobs.process(job["id"])
    assert after["state"] == PARTIAL and after["batches"][0]["status"] == AMBIGUOUS
    assert jobs.process(job["id"])["state"] == PARTIAL
    assert len(router.calls) == 1


def test_a_provider_error_fails_and_keeps_its_reason(tmp_path):
    router = FakeRouter(status="error")
    jobs, reorg, _s, ids = _setup(tmp_path, router)
    _grant, job = _job(jobs, reorg, max_calls=2)
    after = jobs.process(job["id"])
    assert after["state"] == FAILED and after["reason"] == "batches_failed"
    assert (after["batches"][0]["reason"], after["batches"][0]["error_code"]) == ("provider_error", "RATE_LIMITED")
    router.status, router.reply = "ok", _reply(ids)
    jobs.retry(job["id"])
    assert jobs.process(job["id"])["state"] == SUCCEEDED and len(router.calls) == 2


def test_a_reply_that_is_not_json_fails_and_writes_nothing(tmp_path):
    router = FakeRouter("no json here")
    jobs, reorg, _s, _ids = _setup(tmp_path, router)
    _grant, job = _job(jobs, reorg)
    done = jobs.process(job["id"])
    assert done["reason"] == "batches_failed" and done["batches"][0]["reason"] == "not_json"
    assert reorg.pending() == []


def test_cancel_before_the_run_sends_nothing(tmp_path):
    router = FakeRouter()
    jobs, reorg, _s, _ids = _setup(tmp_path, router)
    _grant, job = _job(jobs, reorg)
    assert jobs.cancel(job["id"])["state"] == CANCELLED
    assert jobs.process(job["id"])["state"] == CANCELLED and router.calls == []


def test_cancel_while_the_request_is_out_throws_the_answer_away(tmp_path):
    box = {}
    router = FakeRouter(on_call=lambda: box["jobs"].cancel(box["id"]))
    jobs, reorg, _s, ids = _setup(tmp_path, router)
    router.reply = _reply(ids)
    _grant, job = _job(jobs, reorg)
    box.update(jobs=jobs, id=job["id"])
    after = jobs.process(job["id"])
    assert after["state"] == CANCELLED and len(router.calls) == 1
    assert reorg.pending() == []


def test_a_revoked_or_expired_grant_stops_the_next_call(tmp_path):
    router = FakeRouter()
    jobs, reorg, _s, _ids = _setup(tmp_path, router)
    grant, job = _job(jobs, reorg)
    jobs.revoke(grant["id"])
    assert jobs.process(job["id"])["reason"] == "grant_revoked"
    grant2, job2 = _job(jobs, reorg)
    past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    jobs._append(jobs.grants_file, {**jobs.get_grant(grant2["id"]), "expires_at": past})
    assert jobs.process(job2["id"])["reason"] == "grant_expired"
    assert router.calls == []
    with pytest.raises(ReorgError):
        jobs.create(grant["id"])


def test_budgets_are_checked_before_the_call(tmp_path):
    router = FakeRouter()
    jobs, reorg, _s, _ids = _setup(tmp_path, router)
    grant, job = _job(jobs, reorg, max_tokens=100)
    after = jobs.process(job["id"])
    assert after["state"] == WAITING_APPROVAL and after["reason"].startswith("token_budget")
    _grant, job2 = _job(jobs, reorg, max_cost_usd=0.0001, price_per_mtok_usd=15.0)
    assert jobs.process(job2["id"])["reason"].startswith("cost_budget")
    assert router.calls == [] and jobs.get_grant(grant["id"])["used_calls"] == 0


def _organise_jobs(jobs):
    return [j for j in jobs.list(limit=100) if j.get("kind") == "library_reorg"]


@pytest.mark.parametrize("stopped", [WAITING_APPROVAL, FAILED, PARTIAL])
def test_a_press_on_sources_of_a_stopped_job_resumes_it_and_pays_once(tmp_path, stopped):
    """A waiting, failed or partial job still holds its sources: a second press resumes it under the new grant."""
    router = FakeRouter()
    jobs, reorg, _s, ids = _setup(tmp_path, router)
    router.reply = _reply(ids)
    grant, job = _job(jobs, reorg, max_tokens=100)
    assert jobs.process(job["id"])["state"] == WAITING_APPROVAL and router.calls == []
    if stopped != WAITING_APPROVAL:
        jobs._save(jobs.get(job["id"]), state=stopped)
    grant2, again = _job(jobs, reorg)
    assert again["id"] == job["id"] and again["state"] == PENDING and again["grant_id"] == grant2["id"]
    assert jobs.create(grant2["id"])["id"] == job["id"]
    assert jobs.process(job["id"])["state"] == SUCCEEDED and len(router.calls) == 1
    assert len(_organise_jobs(jobs)) == 1
    with pytest.raises(ReorgError):
        jobs.retry(job["id"])


def test_partial_overlap_refuses_the_held_sources_and_runs_only_the_new_ones(tmp_path, monkeypatch):
    """On a partial overlap the consent covers only the run a press starts: the free sources, their batches and
    their calls. The held sources are named with their job, and the run never sends more than that consent."""
    import sai.knowledge.library_reorg as lr

    monkeypatch.setattr(lr, "BATCH_SIZE", 1)
    router = FakeRouter()
    jobs, reorg, service, ids = _setup(tmp_path, router)
    _grant, held = _job(jobs, reorg, max_tokens=100)
    assert jobs.process(held["id"])["state"] == WAITING_APPROVAL
    cid = service.create(WS, "later")["id"]
    for name in ("new", "newer"):
        service.add_file(cid, WS, f"x/{name}.html", _feed(_html(name, name)))
    new = [f"source.ingest.{i['run_id']}" for i in service.inventory(cid, WS)["items"] if i["status"] == "STAGED"]
    assert reorg.preview()["batches"] == 4 and reorg.preview()["max_calls"] == 1 + 4 * 3
    view = jobs.preview()
    assert view["source_ids"] == reorg.preview(skip=ids)["source_ids"] and sorted(view["source_ids"]) == sorted(new)
    assert view["count"] == 2 and view["batches"] == 2 and view["max_calls"] == 1 + 2 * 3
    assert view["held"] == [{"source_id": sid, "job_id": held["id"], "job_state": WAITING_APPROVAL} for sid in ids]
    with pytest.raises(ReorgError) as stale:
        jobs.grant(consent=_consent(reorg))
    assert stale.value.code == "consent_mismatch"
    router.reply = _reply(new)
    grant2 = jobs.grant(consent=_consent_of(view))
    job = jobs.create(grant2["id"])
    assert sorted(s["id"] for s in grant2["sources"]) == sorted(new) and grant2["max_calls"] == view["max_calls"]
    assert job["id"] != held["id"] and [s["id"] for s in job["inputs"]["sources"]] == view["source_ids"]
    assert len(job["batches"]) == view["batches"] and job["inputs"]["held_by_jobs"] == {}
    router.reply = "not json"
    assert jobs.process(job["id"])["state"] == FAILED
    assert len(router.calls) == jobs.get_grant(grant2["id"])["used_calls"] <= view["max_calls"]


def test_a_source_held_after_the_grant_is_refused_and_never_sent(tmp_path):
    """A press between this preview and this press can take some of its sources: create() leaves them out,
    so the run sends less than its consent, never more."""
    router = FakeRouter()
    jobs, _reorg, service, ids = _setup(tmp_path, router)
    early = jobs.grant(consent=_consent_of(jobs.preview()))
    cid = service.create(WS, "later")["id"]
    service.add_file(cid, WS, "x/new.html", _feed(_html("new", "新的")))
    new = [f"source.ingest.{i['run_id']}" for i in service.inventory(cid, WS)["items"] if i["status"] == "STAGED"]
    view = jobs.preview()
    assert view["held"] == [] and sorted(view["source_ids"]) == sorted(ids + new)
    late = jobs.grant(consent=_consent_of(view))
    holder = jobs.create(early["id"])
    job = jobs.create(late["id"])
    assert job["id"] != holder["id"] and job["inputs"]["held_by_jobs"] == {sid: holder["id"] for sid in ids}
    assert [s["id"] for s in job["inputs"]["sources"]] == new and [b["source_ids"] for b in job["batches"]] == [new]
    assert router.calls == []
    sent = []
    send = router.generate_request
    router.generate_request = lambda request, **kw: (sent.append(repr(request)), send(request, **kw))[1]
    router.reply = _reply(new)
    assert jobs.process(job["id"])["state"] == SUCCEEDED
    assert sent and all(new[0] in text and not any(sid in text for sid in ids) for text in sent)
    assert len(router.calls) == jobs.get_grant(late["id"])["used_calls"] <= late["max_calls"]


def test_a_stopped_holder_resumes_on_the_first_press_after_every_free_source_has_a_suggestion(tmp_path):
    """While a free source still waits for a suggestion a press runs a new job for it; once none waits, the
    preview covers only the held sources and a press resumes their stopped job under the new grant."""
    router = FakeRouter()
    jobs, reorg, service, ids = _setup(tmp_path, router)
    _grant, held = _job(jobs, reorg, max_tokens=100)
    assert jobs.process(held["id"])["state"] == WAITING_APPROVAL
    cid = service.create(WS, "later")["id"]
    service.add_file(cid, WS, "x/new.html", _feed(_html("new", "新的")))
    new = [f"source.ingest.{i['run_id']}" for i in service.inventory(cid, WS)["items"] if i["status"] == "STAGED"]
    router.reply = _reply(new)
    first = jobs.create(jobs.grant(consent=_consent_of(jobs.preview()))["id"])
    assert first["id"] != held["id"] and jobs.process(first["id"])["state"] == SUCCEEDED
    view = jobs.preview()
    assert sorted(view["source_ids"]) == sorted(ids) and view["held"] == []
    router.reply = _reply(ids)
    grant3 = jobs.grant(consent=_consent_of(view))
    again = jobs.create(grant3["id"])
    assert again["id"] == held["id"] and again["grant_id"] == grant3["id"]
    assert jobs.process(held["id"])["state"] == SUCCEEDED
    assert len(router.calls) == 2 and sorted(p["source_id"] for p in reorg.pending()) == sorted(ids + new)


@pytest.mark.parametrize("leaves", ["withdraw", "move_to_region"])
def test_a_press_after_a_source_left_a_stopped_job_organises_the_rest_once(tmp_path, leaves):
    """A source of a waiting job leaves the preview: the next press resumes the job for the source still wanted."""
    from tests.knowledge.test_claim_store_library import regions

    router = FakeRouter()
    jobs, reorg, _s, ids = _setup(tmp_path, router)
    _g, job = _job(jobs, reorg, max_tokens=100)
    assert jobs.process(job["id"])["state"] == WAITING_APPROVAL
    if leaves == "withdraw":
        reorg.library.withdraw(ids[0], reason="owner")
    else:
        reorg.library.move_to_region(ids[0], regions(reorg.library, "護理")[0])
    assert reorg.preview()["source_ids"] == [ids[1]]
    router.reply = _reply([ids[1]])
    grant2, again = _job(jobs, reorg)
    assert again["id"] == job["id"] and again["state"] == PENDING and again["grant_id"] == grant2["id"]
    assert [s["id"] for s in again["inputs"]["sources"]] == [ids[1]]
    assert jobs.process(job["id"])["state"] == SUCCEEDED
    assert len(router.calls) == 1 and [p["source_id"] for p in reorg.pending()] == [ids[1]]
    assert len(_organise_jobs(jobs)) == 1 and len(router.calls) == 1


def test_a_source_dropped_on_one_resume_is_sent_when_a_later_press_covers_it(tmp_path, monkeypatch):
    """A source left the preview and was dropped on a resume; back in the preview, the next press sends it once."""
    import sai.knowledge.library_reorg as lr

    router = FakeRouter()
    jobs, reorg, _s, ids = _setup(tmp_path, router)
    _g, job = _job(jobs, reorg, max_tokens=100)
    assert jobs.process(job["id"])["state"] == WAITING_APPROVAL
    monkeypatch.setattr(lr, "MAX_CATALOGUE", 1)
    assert len(reorg.preview()["source_ids"]) == 1
    _g2, again = _job(jobs, reorg, max_tokens=100)
    assert again["id"] == job["id"] and len(again["inputs"]["sources"]) == 1
    assert jobs.process(job["id"])["state"] == WAITING_APPROVAL
    monkeypatch.setattr(lr, "MAX_CATALOGUE", 120)
    router.reply = _reply(ids)
    _g3, again = _job(jobs, reorg)
    assert again["id"] == job["id"] and sorted(s["id"] for s in again["inputs"]["sources"]) == sorted(ids)
    done = jobs.process(job["id"])
    assert done["state"] == SUCCEEDED and done["batches"][0]["skipped"] == []
    assert len(router.calls) == 1 and sorted(p["source_id"] for p in reorg.pending()) == sorted(ids)
    assert len(_organise_jobs(jobs)) == 1


def test_an_answered_batch_of_a_stopped_job_stays_held_until_it_is_written(tmp_path):
    """The answer of an answered batch is not written yet: a press resumes that job and does not pay again."""
    router = FakeRouter()
    jobs, reorg, _s, ids = _setup(tmp_path, router)
    _g, job = _job(jobs, reorg, max_tokens=100)
    job = jobs.process(job["id"])
    assert job["state"] == WAITING_APPROVAL
    jobs._save(job, batches=[{**job["batches"][0], "status": "answered"}])
    _g2, again = _job(jobs, reorg)
    assert again["id"] == job["id"] and again["batches"][0]["status"] == "answered"
    assert len(_organise_jobs(jobs)) == 1 and router.calls == []


def test_a_source_asked_about_again_after_its_batch_is_done_gets_a_new_job(tmp_path, monkeypatch):
    """A done batch is never resent, so a partial job does not hold its sources: asking again starts a new job."""
    import sai.knowledge.library_reorg as lr
    from tests.knowledge.test_claim_store_library import regions

    monkeypatch.setattr(lr, "BATCH_SIZE", 1)
    router = FakeRouter()
    jobs, reorg, _s, ids = _setup(tmp_path, router)
    naming, first_batch, second_batch = "ok", "ok", "error"
    call_statuses = iter([naming, first_batch, second_batch])

    def on_call():
        router.reply, router.status = _reply(ids), next(call_statuses)
    router.on_call = on_call
    _g, job = _job(jobs, reorg)
    job = jobs.process(job["id"])
    assert job["state"] == PARTIAL and len(job["batches"]) == 2
    done, failed = job["batches"][0]["source_ids"][0], job["batches"][1]["source_ids"][0]
    reorg.reject(next(p["id"] for p in reorg.pending() if p["source_id"] == done))
    reorg.ask_again(done)
    reorg.library.move_to_region(failed, regions(reorg.library, "護理")[0])
    assert reorg.preview()["source_ids"] == [done]
    router.on_call, router.status, router.reply = None, "ok", _reply([done])
    _g2, again = _job(jobs, reorg)
    assert again["id"] != job["id"] and [s["id"] for s in again["inputs"]["sources"]] == [done]
    assert again["inputs"]["held_by_jobs"] == {}
    assert jobs.process(again["id"])["state"] == SUCCEEDED
    assert jobs.get(job["id"])["state"] == PARTIAL
    assert len(router.calls) == 4 and [p["source_id"] for p in reorg.pending()] == [done]


def test_a_resume_under_a_new_grant_labels_suggestions_with_the_provider_that_ran(tmp_path, monkeypatch):
    """The engine changed between presses: the resumed run goes to the new grant's provider and says so."""
    router = FakeRouter()
    router.providers["prov2"] = router.providers["fakeprov"]
    real = router.generate_request
    router.generate_request = lambda request, **kw: SimpleNamespace(
        **{**vars(real(request, **kw)), "provider": kw.get("provider")})
    jobs, reorg, _s, ids = _setup(tmp_path, router)
    _g, job = _job(jobs, reorg, max_tokens=100)
    assert jobs.process(job["id"])["state"] == WAITING_APPROVAL and job["provider"] == "fakeprov"
    monkeypatch.setattr(reorg, "route", lambda: ("prov2", "fake-model"))
    router.reply = _reply(ids)
    grant2, again = _job(jobs, reorg)
    assert grant2["provider"] == "prov2" and again["id"] == job["id"] and again["provider"] == "prov2"
    assert jobs.process(job["id"])["state"] == SUCCEEDED
    assert [c.get("provider") for c in router.calls] == ["prov2"]
    assert {p["provider"] for p in reorg.pending()} == {"prov2"}


def test_a_run_sends_only_the_sources_and_versions_the_grant_covers(tmp_path):
    """A source added after the consent is not part of the run; a source gone since is skipped, not sent."""
    router = FakeRouter()
    jobs, reorg, service, ids = _setup(tmp_path, router)
    router.reply = _reply(ids)
    _grant, job = _job(jobs, reorg)
    cid = service.create(WS, "later")["id"]
    service.add_file(cid, WS, "x/new.html", _feed(_html("new", "新的")))
    service.inventory(cid, WS)
    reorg.library.withdraw(ids[1], reason="test")
    done = jobs.process(job["id"])
    assert done["state"] == SUCCEEDED and done["batches"][0]["skipped"] == [ids[1]]
    assert [p["source_id"] for p in reorg.pending()] == [ids[0]] and len(router.calls) == 1


def test_a_changed_egress_host_stops_the_call(tmp_path):
    router = FakeRouter()
    jobs, reorg, _s, _ids = _setup(tmp_path, router)
    _grant, job = _job(jobs, reorg)
    router.providers["fakeprov"].base_url = "https://elsewhere.example/v1"
    assert jobs.process(job["id"])["reason"] == "egress_host_changed"
    assert router.calls == []


def test_a_job_stopped_before_the_call_resumes_after_restart(tmp_path):
    router = FakeRouter()
    jobs, reorg, _s, ids = _setup(tmp_path, router)
    router.reply = _reply(ids)
    _grant, job = _job(jobs, reorg)
    jobs._save(job, state=RUNNING)
    restarted = LibraryJobs(reorg)
    restarted.recover()
    assert restarted.get(job["id"])["state"] == PENDING
    assert restarted.process(job["id"])["state"] == SUCCEEDED and len(router.calls) == 1


def test_another_workspace_cannot_see_use_or_cancel(tmp_path):
    router = FakeRouter()
    jobs, reorg, _s, _ids = _setup(tmp_path, router)
    grant, job = _job(jobs, reorg)
    other = LibraryJobs(LibraryReorg(Library("workspace.other", root=tmp_path / "knowledge",
                                             staging_root=tmp_path / "staging"), router=router))
    assert other.get(job["id"]) is None and other.get_grant(grant["id"]) is None and other.list() == []
    for action in (lambda: other.cancel(job["id"]), lambda: other.create(grant["id"]),
                   lambda: other.process(job["id"]), lambda: other.revoke(grant["id"])):
        with pytest.raises(ReorgError) as err:
            action()
        assert err.value.status == 404


def test_only_the_grant_route_writes_grants(tmp_path):
    router = FakeRouter()
    jobs, reorg, _s, _ids = _setup(tmp_path, router)
    router.reply = json.dumps({"proposals": [], "grant": {"max_calls": 99}, "max_tokens": 10 ** 9})
    grant, job = _job(jobs, reorg)
    jobs.process(job["id"])
    rows = [json.loads(line) for line in jobs.grants_file.read_text(encoding="utf-8").splitlines()]
    assert {r["id"] for r in rows} == {grant["id"]}
    assert all(
        r.get("max_calls", grant["max_calls"]) == grant["max_calls"]
        and r.get("max_tokens", grant["max_tokens"]) == grant["max_tokens"]
        for r in rows
    )


def test_the_worker_runs_pending_jobs_and_stops_when_idle(tmp_path):
    router = FakeRouter()
    jobs, reorg, _s, ids = _setup(tmp_path, router)
    router.reply = _reply(ids)
    _grant, job = _job(jobs, reorg)
    jobs.start()
    deadline = time.time() + 20
    while jobs.get(job["id"])["state"] != SUCCEEDED and time.time() < deadline:
        time.sleep(0.05)
    assert jobs.get(job["id"])["state"] == SUCCEEDED
    jobs._thread.join(timeout=10)
    assert not jobs._thread.is_alive()


def test_http_grant_job_cancel_and_status(monkeypatch, tmp_path):
    import urllib.request

    from sai.runtime import server as srv
    from sai.runtime.core import SaiCore
    from tests.test_runtime_settings_002 import _post

    core = SaiCore(prefer_mock=True, development_mode=True, workspace_id=WS, persist_knowledge=True)
    cid = core.collections.create(WS, "c")["id"]
    core.collections.add_file(cid, WS, "d/a.html", _feed(_html("a", "內容")))
    sid = next(f"source.ingest.{i['run_id']}" for i in core.collections.inventory(cid, WS)["items"]
               if i["status"] == "STAGED")
    core.router = FakeRouter(_reply([sid]))
    monkeypatch.setattr(srv, "_CORE", core)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.SaiRuntimeHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"

    def get(path):
        with urllib.request.urlopen(base + path, timeout=30) as resp:
            return json.loads(resp.read())

    try:
        view = get("/v1/library/reorganize/preview")
        assert view["resend_batches"] == 0
        consent = {"purpose": view["purpose"], "provider": view["provider"], "scope": view["scope"]}
        assert _post(f"{base}/v1/library/grants", {"consent": {**consent, "scope": "x"}})[0] == 409
        status, body = _post(f"{base}/v1/library/grants", {"consent": consent})
        assert status == 201
        grant = body["grant"]
        status, body = _post(f"{base}/v1/library/jobs", {"grant_id": grant["id"]})
        assert status == 201
        job_id = body["job"]["id"]
        deadline = time.time() + 20
        while get(f"/v1/library/jobs/{job_id}")["job"]["state"] not in (SUCCEEDED, FAILED) and time.time() < deadline:
            time.sleep(0.1)
        assert get(f"/v1/library/jobs/{job_id}")["job"]["state"] == SUCCEEDED
        assert get("/v1/library/proposals")["count"] == 1
        assert _post(f"{base}/v1/library/grants/{grant['id']}/revoke", {})[1]["grant"]["revoked_at"]
        assert _post(f"{base}/v1/library/jobs", {"grant_id": grant["id"]})[0] == 409
        assert _post(f"{base}/v1/library/jobs/nope/cancel", {})[0] == 404
        assert "checkpoint" not in get(f"/v1/library/jobs/{job_id}")["job"]
    finally:
        httpd.shutdown()


def test_the_grant_binds_the_engine_in_use(tmp_path):
    class Active(FakeRouter):
        def predicted_answer_route(self):
            return {"provider": "fakeprov", "model": "chat-model-now", "egress_host": "api.fake.example"}

    router = Active()
    jobs, reorg, _s, _ids = _setup(tmp_path, router)
    grant = jobs.grant(consent={**_consent(reorg), "model": "chat-model-now"})
    assert (grant["provider"], grant["model"]) == ("fakeprov", "chat-model-now")
    with pytest.raises(ReorgError) as err:
        jobs.grant(consent={**_consent(reorg), "model": "another-model"})
    assert err.value.code == "consent_mismatch"


def test_the_money_cap_counts_the_whole_grant(tmp_path):
    """AUDIT-005: three calls under one grant stop at the call that crosses the grant's money cap."""
    from sai.knowledge.library_jobs import estimate_tokens

    router = FakeRouter()
    jobs, reorg, _s, ids = _setup(tmp_path, router)
    router.reply = _reply(ids)
    tokens = estimate_tokens(reorg.build_request(reorg.catalogue()))
    grant = jobs.grant(consent=_consent(reorg), max_calls=3, max_cost_usd=tokens * 2.5 / 1_000_000,
                       price_per_mtok_usd=1.0)
    states = []
    for _ in range(3):
        job = jobs.create(grant["id"])
        done = jobs.process(job["id"])
        states.append((done["state"], (done["reason"] or "").split(":")[0]))
    assert states == [(SUCCEEDED, ""), (SUCCEEDED, ""), (WAITING_APPROVAL, "cost_budget")]
    assert len(router.calls) == 2 and jobs.get_grant(grant["id"])["used_calls"] == 2


def test_a_crash_between_sent_and_the_charge_pays_once(tmp_path):
    """AUDIT-005: a crash between the SENT row and the charge is AMBIGUOUS, and the Owner's retry pays once."""
    router = FakeRouter()
    jobs, reorg, _s, ids = _setup(tmp_path, router)
    router.reply = _reply(ids)
    grant, job = _job(jobs, reorg, max_calls=3)
    real_append = jobs._append
    pair = []

    def crash_on_the_second_of_the_pair(path, row):
        charge = path == jobs.grants_file and row.get("used_calls")
        sent = path == jobs.jobs_file and any(b.get("status") == "sent" for b in row.get("batches") or [])
        if charge or sent:
            pair.append(path)
            if len(pair) == 2:
                raise Crash()
        return real_append(path, row)

    jobs._append = crash_on_the_second_of_the_pair
    with pytest.raises(Crash):
        jobs.process(job["id"])
    restarted = LibraryJobs(LibraryReorg(reorg.library, router=router))
    assert restarted.recover() == [job["id"]]
    after = restarted.get(job["id"])
    assert after["state"] == PARTIAL and after["batches"][0]["status"] == AMBIGUOUS
    restarted.retry(job["id"])
    assert restarted.process(job["id"])["state"] == SUCCEEDED
    assert restarted.get_grant(grant["id"])["used_calls"] == 1


def test_old_domain_report_rows_load_and_never_run(tmp_path):
    """A domain_report job and grant from before the feature was removed stay inert: no call, no retry, no new grant."""
    router = FakeRouter()
    jobs, _reorg, _s, _ids = _setup(tmp_path, router)
    now = datetime.now(timezone.utc)
    grant = {"id": "grant_old", "purpose": "domain_report", "workspace_id": WS, "domain_id": "d", "question": "q",
             "scope": "s", "expires_at": (now + timedelta(hours=1)).isoformat(), "revoked_at": None, "used_calls": 0}
    base = {"workspace_id": WS, "kind": "domain_report", "grant_id": "grant_old", "inputs": {"scope": "s"},
            "phases": {}, "checkpoint": {}, "created_at": now.isoformat(), "at": now.isoformat()}
    rows = [{**base, "id": "ljob_run", "state": "RUNNING"}, {**base, "id": "ljob_new", "state": "PENDING"},
            {**base, "id": "ljob_fail", "state": "FAILED"}]
    jobs.grants_file.write_text(json.dumps(grant) + "\n", encoding="utf-8")
    jobs.jobs_file.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")

    restarted = LibraryJobs(jobs.reorg)
    assert {j["id"] for j in restarted.list()} == {"ljob_run", "ljob_new", "ljob_fail"}
    restarted.recover()
    with pytest.raises(ReorgError) as retry:
        restarted.retry("ljob_fail")
    assert retry.value.code == "outdated_job"
    for job_id in ("ljob_run", "ljob_new"):
        done = restarted.process(job_id)
        assert (done["state"], done["reason"]) == (FAILED, "outdated_job")
    assert _organise_jobs(restarted) == []
    with pytest.raises(ReorgError) as made:
        restarted.create("grant_old")
    assert made.value.code == "grant_wrong_purpose"
    with pytest.raises(ReorgError) as asked:
        restarted.grant(consent={"purpose": "domain_report"})
    assert asked.value.code == "consent_required"
    assert router.calls == []


def _two_batches_first_ambiguous(tmp_path, monkeypatch):
    """A PARTIAL job of two one-source batches: the first request went out and has no answer, the second waits."""
    import sai.knowledge.library_reorg as lr

    monkeypatch.setattr(lr, "BATCH_SIZE", 1)
    router = FakeRouter(raises=TimeoutError("read timed out"))
    jobs, reorg, _s, ids = _setup(tmp_path, router)
    _grant, job = _job(jobs, reorg)
    stopped = jobs.process(job["id"])
    assert stopped["state"] == PARTIAL and [b["status"] for b in stopped["batches"]] == [AMBIGUOUS, "pending"]
    router.raises = None
    return router, jobs, reorg, ids, stopped


def test_the_preview_counts_the_batches_a_press_sends_again(tmp_path, monkeypatch):
    """Before the consent the Owner sees how many batches may already be paid for and go out again."""
    fresh, fresh_reorg, _s, _ids = _setup(tmp_path / "fresh", FakeRouter())
    assert fresh.resend_batches(fresh_reorg.preview()["source_ids"]) == 0
    router, jobs, reorg, ids, stopped = _two_batches_first_ambiguous(tmp_path, monkeypatch)
    wanted = reorg.preview()["source_ids"]
    assert sorted(wanted) == sorted(ids) and jobs.resend_batches(wanted) == 1
    assert jobs.resend_batches(stopped["batches"][1]["source_ids"]) == 0
    router.reply = _reply(ids)
    _grant, again = _job(jobs, reorg)
    assert again["id"] == stopped["id"] and jobs.resend_batches(wanted) == 0
    assert jobs.process(again["id"])["state"] == SUCCEEDED and jobs.resend_batches(wanted) == 0


def test_the_preview_counts_timed_out_batches_too(tmp_path, monkeypatch):
    """A batch that timed out was charged, and a press sends it again. One that failed with no call was not,
    and a later run that refuses every model before the call does not forget the earlier charge."""
    import sai.knowledge.library_reorg as lr

    monkeypatch.setattr(lr, "BATCH_SIZE", 1)
    router = FakeRouter(status="error", error_code="TIMEOUT")
    router.on_call = lambda: len(router.calls) == 2 and setattr(router, "refusal", "TIMEOUT")
    jobs, reorg, _s, _ids = _setup(tmp_path, router)
    _grant, job = _job(jobs, reorg)
    stopped = jobs.process(job["id"])
    assert stopped["state"] == FAILED and len(router.calls) == 2
    assert [(b["reason"], b["calls"]) for b in stopped["batches"]] == [("timed_out", 1), ("timed_out", 0)]
    wanted = reorg.preview()["source_ids"]
    assert jobs.resend_batches(wanted) == 1
    _grant, again = _job(jobs, reorg)
    assert again["id"] == stopped["id"] and jobs.process(again["id"])["state"] == FAILED and len(router.calls) == 2
    assert jobs.resend_batches(wanted) == 1


def test_the_preview_still_counts_a_charged_batch_a_smaller_consent_did_not_reach(tmp_path, monkeypatch):
    """Testing guide step 3: both batches time out, a consent for 1 call runs the first, and the second,
    paid for in the first run, is still counted before the next consent."""
    import sai.knowledge.library_reorg as lr

    monkeypatch.setattr(lr, "BATCH_SIZE", 1)
    router = FakeRouter(status="error", error_code="TIMEOUT")
    jobs, reorg, _s, ids = _setup(tmp_path, router)
    _grant, job = _job(jobs, reorg)
    assert jobs.process(job["id"])["state"] == FAILED and jobs.resend_batches(reorg.preview()["source_ids"]) == 2
    router.status, router.reply = "ok", _reply(ids)
    _grant, again = _job(jobs, reorg, max_calls=1)
    after = jobs.process(again["id"])
    assert (after["state"], after["reason"]) == (WAITING_APPROVAL, "calls_used_up")
    assert [b["status"] for b in after["batches"]] == ["done", "pending"]
    wanted = reorg.preview()["source_ids"]
    assert wanted == after["batches"][1]["source_ids"] and jobs.resend_batches(wanted) == 1
    _grant, third = _job(jobs, reorg)
    assert jobs.process(third["id"])["state"] == SUCCEEDED and jobs.resend_batches(wanted) == 0


def test_the_preview_still_counts_an_ambiguous_batch_a_stopped_resume_did_not_reach(tmp_path, monkeypatch):
    """The resume stops for its token budget before it sends the ambiguous batch: the batch is still counted."""
    router, jobs, reorg, _ids, _stopped = _two_batches_first_ambiguous(tmp_path, monkeypatch)
    wanted = reorg.preview()["source_ids"]
    assert jobs.resend_batches(wanted) == 1
    before = len(router.calls)
    _grant, again = _job(jobs, reorg, max_tokens=1)
    after = jobs.process(again["id"])
    assert after["state"] == WAITING_APPROVAL and after["reason"].startswith("token_budget")
    assert len(router.calls) == before
    assert [b["status"] for b in after["batches"]] == ["pending", "pending"]
    assert jobs.resend_batches(wanted) == 1


def test_a_resumed_job_stops_at_the_calls_of_the_new_consent(tmp_path, monkeypatch):
    """The resumed job has more batches left than the new grant has calls: it stops there and says why."""
    router, jobs, reorg, ids, stopped = _two_batches_first_ambiguous(tmp_path, monkeypatch)
    before = len(router.calls)
    router.reply = _reply(ids)
    grant, again = _job(jobs, reorg, max_calls=1)
    assert again["id"] == stopped["id"] and grant["max_calls"] == 1
    after = jobs.process(again["id"])
    assert (after["state"], after["reason"]) == (WAITING_APPROVAL, "calls_used_up")
    assert [b["status"] for b in after["batches"]] == ["done", "pending"]
    assert len(router.calls) - before == 1 and jobs.get_grant(grant["id"])["used_calls"] == 1
    assert jobs.process(again["id"])["state"] == WAITING_APPROVAL and len(router.calls) - before == 1


def test_retry_refuses_a_job_whose_sources_another_unfinished_job_holds(tmp_path):
    """Rows from before one source had one unfinished job: two stopped jobs over the same sources. Only one runs."""
    router = FakeRouter()
    jobs, reorg, _s, ids = _setup(tmp_path, router)
    router.reply = _reply(ids)
    _grant, old = _job(jobs, reorg, max_tokens=100)
    old = jobs.process(old["id"])
    assert old["state"] == WAITING_APPROVAL
    later = (datetime.now(timezone.utc) + timedelta(seconds=1)).isoformat()
    twin = jobs._append(jobs.jobs_file, {**old, "id": "ljob_twin", "created_at": later})
    with pytest.raises(ReorgError) as held:
        jobs.retry(old["id"])
    assert (held.value.code, held.value.status) == ("sources_held", 409)
    assert jobs.get(old["id"])["state"] == WAITING_APPROVAL
    assert jobs.retry(twin["id"])["state"] == PENDING
    with pytest.raises(ReorgError) as moving:
        jobs.retry(old["id"])
    assert moving.value.code == "sources_held"
    jobs._append(jobs.grants_file, {**jobs.get_grant(twin["grant_id"]), "max_tokens": 10**9})
    assert jobs.process(twin["id"])["state"] == SUCCEEDED and len(router.calls) == 1
    with pytest.raises(ReorgError) as done:
        jobs.retry(old["id"])
    assert done.value.code == "sources_held" and jobs.get(old["id"])["state"] == WAITING_APPROVAL


def test_retry_runs_a_job_whose_newer_twin_was_cancelled(tmp_path):
    router = FakeRouter()
    jobs, reorg, _s, _ids = _setup(tmp_path, router)
    _grant, old = _job(jobs, reorg, max_tokens=100)
    old = jobs.process(old["id"])
    later = (datetime.now(timezone.utc) + timedelta(seconds=1)).isoformat()
    jobs._append(jobs.jobs_file, {**old, "id": "ljob_twin", "created_at": later, "state": CANCELLED})
    assert jobs.retry(old["id"])["state"] == PENDING


def test_retry_refuses_the_sources_a_cancelled_newer_twin_sent(tmp_path, monkeypatch):
    """The newer twin writes batch 1 and is cancelled while batch 2 is out, so both batches were paid for.
    The older job may not send them again."""
    import sai.knowledge.library_reorg as lr

    monkeypatch.setattr(lr, "BATCH_SIZE", 1)
    router = FakeRouter()
    jobs, reorg, _s, ids = _setup(tmp_path, router)
    router.reply = _reply(ids)
    _grant, old = _job(jobs, reorg, max_tokens=100)
    old = jobs.process(old["id"])
    assert old["state"] == WAITING_APPROVAL and router.calls == []
    later = (datetime.now(timezone.utc) + timedelta(seconds=1)).isoformat()
    twin = jobs._append(jobs.jobs_file, {**old, "id": "ljob_twin", "created_at": later})
    jobs._append(jobs.grants_file, {**jobs.get_grant(twin["grant_id"]), "max_tokens": 10**9})
    jobs.retry(twin["id"])
    router.on_call = lambda: len(router.calls) == 2 and jobs.cancel(twin["id"])
    cancelled = jobs.process(twin["id"])
    assert cancelled["state"] == CANCELLED and [b["status"] for b in cancelled["batches"]] == ["done", "answered"]
    with pytest.raises(ReorgError) as held:
        jobs.retry(old["id"])
    assert held.value.code == "sources_held" and jobs.get(old["id"])["state"] == WAITING_APPROVAL
    assert len(router.calls) == 2


def test_retry_refuses_a_source_a_newer_job_paid_for_and_a_later_press_dropped(tmp_path, monkeypatch):
    """The newer job is charged for X, a press resumes it over Y only, and it finishes. The older job,
    over X only, may not pay for X again."""
    import sai.knowledge.library_reorg as lr

    monkeypatch.setattr(lr, "BATCH_SIZE", 1)
    router = FakeRouter()
    jobs, reorg, _s, ids = _setup(tmp_path, router)
    router.reply = _reply(ids)
    first, old = _job(jobs, reorg, max_tokens=100)
    old = jobs.process(old["id"])
    assert old["state"] == WAITING_APPROVAL and router.calls == []
    later = (datetime.now(timezone.utc) + timedelta(seconds=1)).isoformat()
    newer = jobs._append(
        jobs.jobs_file,
        {
            **old,
            "id": "ljob_b",
            "created_at": later,
            "grant_id": jobs.grant(consent=_consent(reorg), max_calls=1)["id"],
        },
    )
    x = old["batches"][0]["source_ids"][0]
    jobs._append(
        jobs.jobs_file,
        {
            **old,
            "batches": old["batches"][:1],
            "inputs": {**old["inputs"], "sources": [s for s in old["inputs"]["sources"] if s["id"] == x]},
        },
    )
    jobs._append(jobs.grants_file, {**jobs.get_grant(first["id"]), "max_tokens": 10**9})
    jobs.retry(newer["id"])
    router.status, router.error_code = "error", "TIMEOUT"
    assert jobs.process(newer["id"])["reason"] == "calls_used_up"
    monkeypatch.setattr(lr, "MAX_CATALOGUE", 1)
    router.status = "ok"
    _g, resumed = _job(jobs, reorg)
    assert resumed["id"] == newer["id"] and x not in {s["id"] for s in resumed["inputs"]["sources"]}
    assert jobs.process(newer["id"])["state"] == SUCCEEDED
    sent = len(router.calls)
    with pytest.raises(ReorgError) as held:
        jobs.retry(old["id"])
    assert held.value.code == "sources_held" and len(router.calls) == sent


def test_retry_refuses_the_newer_job_while_an_older_one_runs(tmp_path):
    router = FakeRouter()
    jobs, reorg, _s, _ids = _setup(tmp_path, router)
    _grant, old = _job(jobs, reorg, max_tokens=100)
    old = jobs.process(old["id"])
    later = (datetime.now(timezone.utc) + timedelta(seconds=1)).isoformat()
    twin = jobs._append(jobs.jobs_file, {**old, "id": "ljob_twin", "created_at": later})
    jobs._save(old, state=PENDING)
    with pytest.raises(ReorgError) as held:
        jobs.retry(twin["id"])
    assert held.value.code == "sources_held" and router.calls == []
