"""CORE-WORKSPACE-READ-ISOLATION-001: one runtime reads only its own Workspace.

Three Workspaces share every store (one data/ dir, per-row workspace_id):
workspace.a, workspace.b and the legacy workspace.local-default. Each test
checks the direct SaiCore seam and the real HTTP route on a loopback
ephemeral port. Mock provider only; no real data, no network.

Contract:
  * lists hold only own rows, and the limit applies after the filter;
  * a foreign id answers exactly like an id that does not exist;
  * a client-sent workspace_id never widens what is read;
  * unstamped legacy rows belong to local-default only.
"""

from __future__ import annotations

import itertools
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from typing import Any

import pytest

from sai.core.event_bus import EventBus
from sai.runtime.cognition_job import CognitionJobStore
from sai.runtime.conversation import ConversationStore
from sai.runtime.core import SaiCore
from sai.runtime.domain_candidate import DomainCandidate, DomainCandidateStore
from sai.runtime.domain_placement import DomainPlacementStore
from sai.runtime.events import RuntimeEventType
from sai.runtime.outcome import OutcomeRecord, OutcomeStore
from sai.runtime.personal_context import DEFAULT_WORKSPACE_ID, PersonalContextStore
from sai.runtime.research import ResearchStore
from sai.runtime.schema import SaiRequest
from sai.runtime.stream import RuntimeEventPublisher

A, B, D = "workspace.a", "workspace.b", DEFAULT_WORKSPACE_ID
LEGACY_RUN = "run_legacy_unstamped"




@pytest.fixture(autouse=True)
def _event_clock(monkeypatch):
    from sai.runtime import stream

    tick = itertools.count()
    monkeypatch.setattr(stream, "_utcnow", lambda: f"2026-01-01T00:00:00.{next(tick):06d}+00:00")


@pytest.fixture()
def world() -> dict[str, Any]:
    events = RuntimeEventPublisher(bus=EventBus(), persist=False)
    outcomes = OutcomeStore(persist=False)
    conversations = ConversationStore(persist=False)
    personal_context = PersonalContextStore(persist=False)
    domain_candidates = DomainCandidateStore(persist=False)
    domain_placements = DomainPlacementStore(persist=False)
    cognition_jobs = CognitionJobStore(persist=False)
    research_store = ResearchStore(persist=False)
    cores = {
        ws: SaiCore(
            prefer_mock=True,
            development_mode=True,
            workspace_id=ws,
            events=events,
            outcomes=outcomes,
            conversations=conversations,
            personal_context=personal_context,
            domain_candidates=domain_candidates,
            domain_placements=domain_placements,
            cognition_jobs=cognition_jobs,
            research_store=research_store,
        )
        for ws in (A, B, D)
    }

    a_run = cores[A].handle(SaiRequest(input="A private task")).run_id
    b_runs = [cores[B].handle(SaiRequest(input=f"B private task {i}")).run_id for i in range(3)]
    events.emit(run_id=LEGACY_RUN, event_type=RuntimeEventType.CORE_REQUEST_RECEIVED, safe_metadata={})
    events.emit(run_id=LEGACY_RUN, event_type=RuntimeEventType.CORE_RUN_COMPLETED, safe_metadata={})

    out_a = cores[A].record_outcome(a_run, outcome_type="FAILURE", feedback="A-secret-feedback")["outcome"]
    out_b = [cores[B].record_outcome(r, outcome_type="SUCCESS", feedback="B-secret")["outcome"] for r in b_runs]
    legacy_out = outcomes.append(OutcomeRecord(run_id=LEGACY_RUN, feedback="legacy-feedback"))

    context = {
        ws: personal_context.create(category="GOAL", title=f"{ws}-goal", content="secret", workspace_id=ws)
        for ws in (A, B)
    }
    domain = {
        ws: domain_candidates._append_and_index(
            DomainCandidate(workspace_id=ws, label=f"{ws}-domain", normalized_label=f"{ws}-domain")
        )
        for ws in (A, B)
    }
    placement = {
        ws: domain_placements.attach(workspace_id=ws, knowledge_ref=f"k-{ws}", domain_ref=domain[ws].id)
        for ws in (A, B)
    }
    job = {
        ws: cognition_jobs.enqueue(
            run_id=f"run-{ws}", thread_id="t", workspace_id=ws, universe_id="u", user_text="secret", assistant_text="x"
        )
        for ws in (A, B)
    }
    research = {
        ws: research_store.save(
            {"research_run_id": f"rr-{ws}", "workspace_id": ws, "state": "COMPLETED", "request": f"{ws}-question"}
        )
        for ws in (A, B)
    }
    thread_b = cores[B].conversations.create_thread(workspace_id=B, title="B thread").to_safe_dict()
    return {
        "cores": cores,
        "shared": {
            "events": events,
            "domain_candidates": domain_candidates,
            "domain_placements": domain_placements,
            "personal_context": personal_context,
        },
        "a_run": a_run,
        "b_runs": b_runs,
        "out_a": out_a,
        "out_b": out_b,
        "legacy_out": legacy_out,
        "context": context,
        "domain": domain,
        "placement": placement,
        "job": job,
        "research": research,
        "thread_b": thread_b,
    }


@pytest.fixture()
def http(monkeypatch):
    from sai.runtime import server as srv

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.SaiRuntimeHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"

    def call(core: SaiCore, method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
        monkeypatch.setattr(srv, "_CORE", core)
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(base + path, data=data, method=method,
                                     headers={"Content-Type": "application/json"} if data is not None else {})
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read() or b"{}")

    yield call
    httpd.shutdown()
    httpd.server_close()


def _ids(rows: list[dict], key: str = "id") -> set:
    return {r[key] for r in rows}




def test_foreign_run_outcome_reads_as_missing(world, http):
    b = world["cores"][B]
    assert b.get_outcome(world["a_run"]) is None
    assert http(b, "GET", f"/v1/runs/{world['a_run']}/outcome") == http(b, "GET", "/v1/runs/run_nope/outcome")




def test_recent_events_only_own_and_limit_after_filter(world, http):
    a = world["cores"][A]
    own = [e for e in a.recent_events(1000)]
    assert own and {e["run_id"] for e in own} == {world["a_run"]}
    assert {e["run_id"] for e in a.recent_events(2)} == {world["a_run"]}
    status, body = http(a, "GET", f"/v1/events?limit=2&workspace_id={B}")
    assert status == 200 and body["count"] == 2 and {e["run_id"] for e in body["events"]} == {world["a_run"]}


def test_foreign_run_events_and_summary_read_as_missing(world, http):
    b, a_run = world["cores"][B], world["a_run"]
    assert b.get_events_for_run(a_run) == []
    assert http(b, "GET", f"/v1/events?run_id={a_run}") == http(b, "GET", "/v1/events?run_id=run_nope")
    status, foreign = http(b, "GET", f"/v1/runs/{a_run}/summary")
    _, missing = http(b, "GET", "/v1/runs/run_nope/summary")
    assert status == 200 and foreign["summary"]["event_count"] == 0
    foreign["summary"]["run_id"] = missing["summary"]["run_id"]
    assert foreign == missing
    assert world["cores"][A].run_summary(a_run)["event_count"] > 0


def test_status_and_home_never_derive_from_a_foreign_run(world, http):
    fresh_b = SaiCore(prefer_mock=True, development_mode=True, workspace_id=B, events=world["shared"]["events"])
    fresh_c = SaiCore(prefer_mock=True, development_mode=True, workspace_id="workspace.c",
                      events=world["shared"]["events"])
    assert fresh_b.safe_status()["derived_from_events"] is True
    assert fresh_c.safe_status()["derived_from_events"] is False
    assert fresh_c.safe_status()["last_event_type"] is None


def test_foreign_run_writes_answer_404_without_owner_names(world, http):
    b, a_run = world["cores"][B], world["a_run"]
    status, body = http(b, "POST", f"/v1/runs/{a_run}/outcome", {"outcome_type": "SUCCESS", "feedback": "x"})
    assert status == 404 and A not in json.dumps(body)




def test_personal_context_and_world_lists_are_scoped(world, http):
    a = world["cores"][A]
    _, body = http(a, "GET", "/v1/world/domains?all=1")
    assert _ids(body["domains"]) == {world["domain"][A].id}
    _, body = http(a, "GET", "/v1/cognition/jobs?limit=1")
    assert _ids(body["jobs"]) == {world["job"][A].id}
    _, body = http(a, "GET", "/v1/research")
    assert _ids(body["runs"], "research_run_id") == {"rr-workspace.a"}


def test_foreign_ids_read_as_missing_on_world_routes(world, http):
    a = world["cores"][A]
    d_b, p_b, c_b = world["domain"][B].id, world["placement"][B].id, world["context"][B].id
    assert http(a, "GET", f"/v1/cognition/jobs/{world['job'][B].id}") == http(a, "GET", "/v1/cognition/jobs/job_nope")
    assert http(a, "GET", "/v1/research/rr-workspace.b") == http(a, "GET", "/v1/research/rr-nope")
    assert http(a, "PATCH", f"/v1/world/domains/{d_b}", {"display_name": "stolen"}) == http(
        a, "PATCH", "/v1/world/domains/x", {"display_name": "stolen"}
    )
    assert http(a, "PATCH", f"/v1/world/placements/{p_b}", {"detach": True}) == http(
        a, "PATCH", "/v1/world/placements/x", {"detach": True}
    )
    for body in ({"reject": True}, {"confirm": True}, {"title": "stolen"}):
        assert http(a, "PATCH", f"/v1/context/{c_b}", body) == http(a, "PATCH", "/v1/context/x", body)
    assert http(a, "DELETE", f"/v1/context/{c_b}") == http(a, "DELETE", "/v1/context/x")
    assert world["shared"]["domain_candidates"].get(d_b, workspace_id=B).label == f"{B}-domain"
    assert world["shared"]["domain_candidates"].get(d_b, workspace_id=B).lifecycle == world["domain"][B].lifecycle
    assert world["shared"]["domain_placements"].get(p_b).lifecycle == world["placement"][B].lifecycle
    assert world["shared"]["personal_context"].get(c_b).status == "active"


def test_foreign_thread_reads_as_missing(world, http):
    a, tid = world["cores"][A], world["thread_b"]["id"]
    assert http(a, "GET", f"/v1/conversations/{tid}") == http(a, "GET", "/v1/conversations/thr_nope")
    assert http(a, "GET", f"/v1/conversations/{tid}/messages") == http(a, "GET", "/v1/conversations/thr_nope/messages")


def test_knowledge_activate_refuses_another_workspace_scope(world, http):
    status, body = http(world["cores"][A], "POST", "/v1/knowledge/run_x/activate",
                        {"destination_scope": {"kind": "workspace", "id": B}})
    assert status == 400 and body["error"] == "workspace_id does not match this runtime's active workspace"




def test_legacy_unstamped_rows_belong_to_local_default_only(world, http):
    a, d = world["cores"][A], world["cores"][D]
    assert d.get_events_for_run(LEGACY_RUN) and a.get_events_for_run(LEGACY_RUN) == []
    assert d.run_summary(LEGACY_RUN)["event_count"] == 2
    assert a.run_summary(LEGACY_RUN)["event_count"] == 0
    assert LEGACY_RUN in {e["run_id"] for e in d.recent_events(1000)}
    assert LEGACY_RUN not in {e["run_id"] for e in a.recent_events(1000)}
    assert d.get_outcome(LEGACY_RUN)["feedback"] == "legacy-feedback"
    assert a.get_outcome(LEGACY_RUN) is None
    _, body = http(a, "GET", f"/v1/runs/{LEGACY_RUN}/summary")
    assert body["summary"]["event_count"] == 0
    _, body = http(d, "GET", f"/v1/runs/{LEGACY_RUN}/summary")
    assert body["summary"]["event_count"] == 2


def test_single_workspace_default_behaviour_unchanged(http):
    core = SaiCore(prefer_mock=True, development_mode=True)
    runs = [core.handle(SaiRequest(input=f"task {i}")).run_id for i in range(3)]
    for r in runs:
        core.record_outcome(r, outcome_type="SUCCESS", feedback="ok")
    _, body = http(core, "GET", "/v1/events?limit=5")
    assert body["count"] == 5 and body["events"][-1]["run_id"] == runs[-1]
    _, body = http(core, "GET", f"/v1/runs/{runs[0]}/summary")
    assert body["summary"]["event_count"] > 0
    status = core.safe_status()
    assert status["derived_from_events"] is True and status["last_event_type"]
