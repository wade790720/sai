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

    def __init__(self, reply=None, *, raises=None, status="ok", on_call=None) -> None:
        self.reply, self.raises, self.status, self.on_call = reply, raises, status, on_call
        self.calls = []
        self.providers = {"fakeprov": SimpleNamespace(base_url="https://api.fake.example/v1", model="fake-model")}

    def eligible_providers(self, **_kw):
        return list(self.providers)

    def model_chain(self, name, capability=None):
        return ["fake-model"]

    def generate_request(self, request, **kw):
        self.calls.append(kw)
        if self.on_call:
            self.on_call()
        if self.raises:
            raise self.raises
        return SimpleNamespace(status=self.status, text=self.reply, model="fake-model", provider="fakeprov",
                               error_code="RATE_LIMITED" if self.status != "ok" else None)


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
    return json.dumps({"proposals": [{"source_id": sid, "domain": "醫學", "topic": "護理", "title": f"T{i}"}
                                     for i, sid in enumerate(ids)]}, ensure_ascii=False)


def _consent(reorg):
    view = reorg.preview()
    return {"purpose": view["purpose"], "provider": view["provider"], "scope": view["scope"]}


def _job(jobs, reorg, **grant_kw):
    grant = jobs.grant(consent=_consent(reorg), **grant_kw)
    return grant, jobs.create(grant["id"])


# -- grants ---------------------------------------------------------------------------


def test_grant_binds_everything_and_never_widens(tmp_path):
    router = FakeRouter()
    jobs, reorg, _s, ids = _setup(tmp_path, router)
    grant = jobs.grant(consent=_consent(reorg), ttl_hours=500, max_calls=99)
    assert grant["purpose"] == "library_reorg" and grant["workspace_id"] == WS
    assert sorted(s["id"] for s in grant["sources"]) == sorted(ids) and all(s["content_hash"] for s in grant["sources"])
    assert (grant["provider"], grant["model"], grant["egress_host"]) == ("fakeprov", "fake-model", "api.fake.example")
    assert grant["max_calls"] == 3  # capped
    expires = datetime.fromisoformat(grant["expires_at"])
    assert expires - datetime.now(timezone.utc) <= timedelta(hours=MAX_TTL_HOURS, seconds=5)  # at most 24 hours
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
    assert router.calls == []  # a grant sends nothing


# -- the normal run -------------------------------------------------------------------


def test_a_job_runs_once_to_the_named_provider_and_model(tmp_path):
    router = FakeRouter()
    jobs, reorg, _s, ids = _setup(tmp_path, router)
    router.reply = _reply(ids)
    grant, job = _job(jobs, reorg)
    done = jobs.process(job["id"])
    assert done["state"] == SUCCEEDED and done["result"]["proposals"] == 2
    assert [p["status"] for p in done["phases"].values()] == [SUCCEEDED] * 3
    assert len(router.calls) == 1
    assert router.calls[0]["provider"] == "fakeprov" and router.calls[0]["model"] == "fake-model"
    assert router.calls[0]["only_providers"] == frozenset({"fakeprov"}) and router.calls[0]["allow_fallback"] is False
    assert all(p.get("job_id") == job["id"] for p in reorg.pending())
    assert jobs.get_grant(grant["id"])["used_calls"] == 1
    assert jobs.process(job["id"])["state"] == SUCCEEDED and len(router.calls) == 1  # a finished job does nothing


def test_writing_proposals_again_adds_no_duplicates(tmp_path):
    router = FakeRouter()
    jobs, reorg, _s, ids = _setup(tmp_path, router)
    router.reply = _reply(ids)
    _grant, job = _job(jobs, reorg)
    done = jobs.process(job["id"])
    # As if the process stopped after the proposals were written but before the job said so.
    jobs._save(done, state=PENDING, phases={**done["phases"], "write_proposals": {"status": PENDING, "attempts": 1,
                                                                                    "error": None}})
    again = jobs.process(job["id"])
    assert again["state"] == SUCCEEDED and len(router.calls) == 1  # the answer came from the checkpoint
    assert len(reorg.pending()) == 2


# -- ambiguous requests ---------------------------------------------------------------


def test_a_crash_while_the_request_is_out_is_never_resent(tmp_path):
    router = FakeRouter(raises=Crash())
    jobs, reorg, _s, ids = _setup(tmp_path, router)
    _grant, job = _job(jobs, reorg)
    with pytest.raises(Crash):
        jobs.process(job["id"])
    assert jobs.get(job["id"])["state"] == RUNNING and jobs.get(job["id"])["provider_call"]["status"] == "sent"
    # Restart: a new store over the same files.
    restarted = LibraryJobs(LibraryReorg(reorg.library, router=FakeRouter(_reply(ids))))
    assert restarted.recover() == [job["id"]]
    after = restarted.get(job["id"])
    assert after["state"] == PARTIAL and after["provider_call"]["status"] == AMBIGUOUS
    assert "may have been charged" in after["reason"]
    assert restarted.process(job["id"])["state"] == PARTIAL
    assert restarted.reorg.router.calls == []  # nothing resent on its own
    # Owner retry with the used-up grant: still no call.
    restarted.retry(job["id"])
    assert restarted.process(job["id"])["reason"] == "calls_used_up"
    assert restarted.reorg.router.calls == []
    # Owner retry with a new grant: one call.
    new_grant = restarted.grant(consent=_consent(restarted.reorg))
    restarted.retry(job["id"], grant_id=new_grant["id"])
    assert restarted.process(job["id"])["state"] == SUCCEEDED
    assert len(restarted.reorg.router.calls) == 1


def test_an_exception_from_the_call_is_ambiguous_not_retried(tmp_path):
    router = FakeRouter(raises=TimeoutError("read timed out"))
    jobs, reorg, _s, _ids = _setup(tmp_path, router)
    _grant, job = _job(jobs, reorg, max_calls=3)
    after = jobs.process(job["id"])
    assert after["state"] == PARTIAL and after["provider_call"]["status"] == AMBIGUOUS
    assert jobs.process(job["id"])["state"] == PARTIAL
    assert len(router.calls) == 1


def test_a_provider_error_fails_and_keeps_its_reason(tmp_path):
    router = FakeRouter(status="error")
    jobs, reorg, _s, ids = _setup(tmp_path, router)
    _grant, job = _job(jobs, reorg, max_calls=2)
    after = jobs.process(job["id"])
    assert after["state"] == FAILED and after["reason"] == "provider_error"
    assert after["phases"]["provider_call"]["error"] == "RATE_LIMITED"
    router.status, router.reply = "ok", _reply(ids)
    jobs.retry(job["id"])
    assert jobs.process(job["id"])["state"] == SUCCEEDED and len(router.calls) == 2


def test_a_reply_that_is_not_json_fails_and_writes_nothing(tmp_path):
    router = FakeRouter("no json here")
    jobs, reorg, _s, _ids = _setup(tmp_path, router)
    _grant, job = _job(jobs, reorg)
    assert jobs.process(job["id"])["reason"] == "not_json"
    assert reorg.pending() == []


# -- cancel -------------------------------------------------------------------------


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


# -- grant checks before the call ---------------------------------------------------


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
        jobs.create(grant["id"])  # no new job on a revoked grant


def test_budgets_are_checked_before_the_call(tmp_path):
    router = FakeRouter()
    jobs, reorg, _s, _ids = _setup(tmp_path, router)
    grant, job = _job(jobs, reorg, max_tokens=100)
    after = jobs.process(job["id"])
    assert after["state"] == WAITING_APPROVAL and after["reason"].startswith("token_budget")
    _grant, job2 = _job(jobs, reorg, max_cost_usd=0.0001, price_per_mtok_usd=15.0)
    assert jobs.process(job2["id"])["reason"].startswith("cost_budget")
    assert router.calls == [] and jobs.get_grant(grant["id"])["used_calls"] == 0


def test_changed_sources_need_a_new_grant(tmp_path):
    router = FakeRouter()
    jobs, reorg, service, _ids = _setup(tmp_path, router)
    _grant, job = _job(jobs, reorg)
    cid = service.create(WS, "later")["id"]
    service.add_file(cid, WS, "x/new.html", _feed(_html("new", "新的")))
    service.inventory(cid, WS)
    assert jobs.process(job["id"])["reason"] == "sources_changed"
    assert router.calls == []


def test_a_job_stopped_for_changed_sources_offers_a_new_job_not_a_dead_retry(tmp_path):
    """Independent acceptance 2026-10-29: retry of a sources_changed job could never succeed.
    The old grant covers the old source set and a new grant has another scope (ADR-083)."""
    router = FakeRouter()
    jobs, reorg, service, _ids = _setup(tmp_path, router)
    _grant, job = _job(jobs, reorg)
    cid = service.create(WS, "later")["id"]
    service.add_file(cid, WS, "x/new.html", _feed(_html("new", "新的")))
    new_ids = [f"source.ingest.{i['run_id']}" for i in service.inventory(cid, WS)["items"] if i["status"] == "STAGED"]
    stopped = jobs.process(job["id"])
    assert (stopped["state"], stopped["reason"]) == (WAITING_APPROVAL, "sources_changed")
    fresh = jobs.grant(consent=_consent(reorg))
    for grant_id in (None, fresh["id"]):  # neither the old grant nor a fresh one can revive this job
        with pytest.raises(ReorgError) as err:
            jobs.retry(job["id"], grant_id=grant_id)
        assert err.value.code == "sources_changed_new_job"
    assert jobs.get(job["id"])["state"] == WAITING_APPROVAL and router.calls == []
    # The way out: a new job under the fresh grant, for the new source set. Nothing is resent on its own.
    router.reply = _reply(_ids + new_ids)
    done = jobs.process(jobs.create(fresh["id"])["id"])
    assert done["state"] == SUCCEEDED and len(router.calls) == 1


def test_a_changed_egress_host_stops_the_call(tmp_path):
    router = FakeRouter()
    jobs, reorg, _s, _ids = _setup(tmp_path, router)
    _grant, job = _job(jobs, reorg)
    router.providers["fakeprov"].base_url = "https://elsewhere.example/v1"
    assert jobs.process(job["id"])["reason"] == "egress_host_changed"
    assert router.calls == []


# -- recovery, workspace, worker ----------------------------------------------------


def test_a_job_stopped_before_the_call_resumes_after_restart(tmp_path):
    router = FakeRouter()
    jobs, reorg, _s, ids = _setup(tmp_path, router)
    router.reply = _reply(ids)
    _grant, job = _job(jobs, reorg)
    jobs._save(job, state=RUNNING)  # died after starting, before sending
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
    assert all(r["max_calls"] == 1 and r["max_tokens"] == grant["max_tokens"] for r in rows)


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
        assert "checkpoint" not in get(f"/v1/library/jobs/{job_id}")["job"]  # the raw answer stays on disk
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


# -- AUDIT-005 ------------------------------------------------------------------------


def test_the_money_cap_counts_the_whole_grant(tmp_path):
    """AUDIT-005: three calls under one grant stop at the call that crosses the grant's money cap."""
    from sai.knowledge.library_jobs import estimate_tokens

    router = FakeRouter()
    jobs, reorg, _s, ids = _setup(tmp_path, router)
    router.reply = _reply(ids)
    tokens = estimate_tokens(reorg.build_request(reorg.catalogue()))
    # One call costs 0.4 of the cap: the first two fit, the third crosses it.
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
        sent = path == jobs.jobs_file and (row.get("provider_call") or {}).get("status") == "sent"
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
    assert after["state"] == PARTIAL and after["provider_call"]["status"] == AMBIGUOUS
    restarted.retry(job["id"])
    assert restarted.process(job["id"])["state"] == SUCCEEDED
    assert restarted.get_grant(grant["id"])["used_calls"] == 1
