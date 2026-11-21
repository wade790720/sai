"""SAI-474: a background job that ends reaches the page on /v1/events?stream=jobs, with no content and no polling."""

from __future__ import annotations

import http.client
import json
import threading
from pathlib import Path
from typing import Any

import pytest

from sai.runtime import server as server_module
from tests.knowledge.test_library_jobs import FakeRouter, _feed, _html, _reply
from tests.test_audit_corr_001 import _serve

pytestmark = pytest.mark.quick

META = {"job", "result", "open", "workspace_id"}


def _staged(core: Any) -> str:
    ws = core.workspace_id
    cid = core.collections.create(ws, "c")["id"]
    core.collections.add_file(cid, ws, "d/a.html", _feed(_html("a", "血壓的私人筆記")))
    return next(f"source.ingest.{i['run_id']}" for i in core.collections.inventory(cid, ws)["items"]
                if i["status"] == "STAGED")


def _organise(core: Any) -> dict:
    jobs, reorg = core.library_jobs, core.library_reorg
    view = reorg.preview()
    grant = jobs.grant(consent={"purpose": view["purpose"], "provider": view["provider"], "scope": view["scope"]},
                       max_calls=2)
    return jobs.process(jobs.create(grant["id"])["id"])


class Stream:
    """One EventSource-like connection: reads `job` events off the socket as they arrive."""

    def __init__(self, base: str) -> None:
        host, port = base.removeprefix("http://").split(":")
        self.conn = http.client.HTTPConnection(host, int(port), timeout=10)
        self.conn.request("GET", "/v1/events?stream=jobs")
        self.resp = self.conn.getresponse()
        assert self.resp.status == 200 and self.resp.getheader("Content-Type").startswith("text/event-stream")

    def next(self) -> dict:
        fields: dict[str, str] = {}
        while True:
            line = self.resp.fp.readline().decode("utf-8").rstrip("\n")
            if line.startswith(":"):
                continue
            if not line:
                if fields:
                    assert fields["event"] == "job"
                    data = json.loads(fields["data"])
                    assert data["event_id"] == fields["id"]
                    return data
                continue
            key, _, value = line.partition(": ")
            fields[key] = value

    def close(self) -> None:
        self.conn.close()


def test_an_organise_run_that_fails_and_one_that_succeeds_each_end_once(tmp_path: Path) -> None:
    httpd, core, _base = _serve(tmp_path)
    try:
        sid = _staged(core)
        core.library_reorg.router = core.router = FakeRouter(status="error")
        failed = _organise(core)
        core.library_reorg.router = core.router = FakeRouter(_reply([sid]))
        core.library_jobs.retry(failed["id"])
        assert core.library_jobs.process(failed["id"])["state"] == "SUCCEEDED"
        core.library_jobs.process(failed["id"])  # a finished job does nothing, and says nothing again
        events = core.job_events()
        assert [(e["safe_metadata"]["job"], e["safe_metadata"]["result"]) for e in events] == [
            ("reorganise", "failed"), ("reorganise", "done")]
        for event in events:
            assert set(event["safe_metadata"]) == META and event["safe_metadata"]["open"] == {"view": "reorg"}
            assert "血壓" not in json.dumps(event, ensure_ascii=False)
    finally:
        httpd.shutdown()


def test_the_stream_pushes_an_ending_and_a_reconnect_misses_none(tmp_path: Path) -> None:
    httpd, core, base = _serve(tmp_path)
    try:
        core.note_job("refine", True, "src-1", {"view": "src", "id": "src-1"})
        first = Stream(base)
        replayed = first.next()
        assert replayed["safe_metadata"] == {"job": "refine", "result": "done", "open": {"view": "src", "id": "src-1"},
                                             "workspace_id": core.workspace_id}
        threading.Timer(0.2, core.note_job, ("import", False, "col-1", {"view": "lib"})).start()
        pushed = first.next()  # arrives while the connection waits: nothing polls
        assert (pushed["safe_metadata"]["job"], pushed["safe_metadata"]["result"]) == ("import", "failed")
        first.close()

        core.note_job("research", True, "rr-1", {"view": "chats", "id": "thread-1"})  # ends while cut off
        again = Stream(base)
        ids = [again.next()["event_id"] for _ in range(3)]
        again.close()
        assert ids == [replayed["event_id"], pushed["event_id"], ids[2]] and len(set(ids)) == 3
        assert core.job_events()[-1]["event_id"] == ids[2]
    finally:
        httpd.shutdown()


def test_another_workspace_never_hears_the_ending(tmp_path: Path) -> None:
    httpd, core, _base = _serve(tmp_path)
    try:
        heard: list[dict] = []
        stop = core.watch_jobs(heard.append)
        core.events.emit(run_id="job:refine:x", event_type="job.finished",
                         safe_metadata={"job": "refine", "workspace_id": "workspace.other"})
        core.note_job("refine", True, "mine", {"view": "src", "id": "mine"})
        stop()
        core.note_job("refine", True, "after", {"view": "src", "id": "after"})
        assert [e["run_id"] for e in heard] == ["job:refine:mine"]
        assert [e["run_id"] for e in core.job_events()] == ["job:refine:mine", "job:refine:after"]
    finally:
        httpd.shutdown()


@pytest.mark.parametrize("outcome", ["FAILED", "raise", "consent_mismatch"])
def test_a_refine_that_ran_reports_its_end_and_a_refusal_does_not(tmp_path: Path, monkeypatch, outcome: str) -> None:
    from sai.runtime import refine as refine_mod

    httpd, core, base = _serve(tmp_path)
    try:
        sid = _staged(core)

        def respond(*_a: Any, **_k: Any) -> dict:
            if outcome == "raise":
                raise RuntimeError("boom")
            return {"ok": False, "status": "FAILED"} if outcome == "FAILED" else {"ok": False, "error": outcome}

        monkeypatch.setattr(refine_mod, "respond", respond)
        host, port = base.removeprefix("http://").split(":")
        conn = http.client.HTTPConnection(host, int(port), timeout=10)
        conn.request("POST", f"/v1/library/sources/{sid}/refine", body=json.dumps({}),
                     headers={"Content-Type": "application/json", "Origin": "http://localhost:5173"})
        try:
            conn.getresponse().read()
        except ConnectionError:
            assert outcome == "raise"  # an uncaught error drops the connection, as before
        conn.close()
        ended = [(e["safe_metadata"]["job"], e["safe_metadata"]["result"], e["safe_metadata"]["open"])
                 for e in core.job_events()]
        assert ended == ([] if outcome == "consent_mismatch" else [("refine", "failed", {"view": "src", "id": sid})])
    finally:
        httpd.shutdown()
        server_module._CORE = None


def test_a_research_turn_reports_its_end_with_its_thread(tmp_path: Path) -> None:
    from tests.test_living_004b import _chat
    from tests.test_living_004b import _core as research_core

    core = research_core(tmp_path)
    _resp, thread = _chat(core, "幫我研究 JEV https://alpha.example/jev", "k-474-done")
    [ended] = core.job_events()
    assert ended["safe_metadata"]["job"] == "research" and ended["safe_metadata"]["result"] == "done"
    assert ended["safe_metadata"]["open"] == {"view": "chats", "id": thread["id"]}


def test_an_ending_is_replayed_after_more_than_the_recent_feed_of_other_events(tmp_path: Path) -> None:
    httpd, core, _base = _serve(tmp_path)
    try:
        core.note_job("reorganise", True, "j-1", {"view": "reorg"})
        for n in range(1001):  # one more than the shared recent feed holds
            core.note_event(f"chat:{n}", "core.turn.completed")
        assert all(e.event_type != "job.finished" for e in core.events.store.recent(None))
        assert [e["run_id"] for e in core.job_events()] == ["job:reorganise:j-1"]
    finally:
        httpd.shutdown()



def test_a_connect_reads_only_job_runs_also_after_a_restart(tmp_path: Path) -> None:
    """R2-S2: the replay walks the job runs, not every run ever stored."""
    from sai.runtime.events import RuntimeEventType
    from sai.runtime.integrity import RunIntegrityStore
    from sai.runtime.stream import RuntimeEventPublisher, RuntimeEventStore

    events = RuntimeEventPublisher(store=RuntimeEventStore(persist_dir=tmp_path),
                                   integrity_store=RunIntegrityStore(persist=False))
    for run in ("job:reorganise:j-1", "chat:1"):
        events.emit(run_id=run, event_type=RuntimeEventType.JOB_FINISHED, status="ok", source="test")
    assert events.store.job_run_ids() == ["job:reorganise:j-1"]
    assert RuntimeEventStore(persist_dir=tmp_path).job_run_ids() == ["job:reorganise:j-1"]
