"""SAI-CORE-INTEGRITY-FINAL-001 — W1 closure under Owner-approved OQ-030 / OQ-031.

Three Workspaces (local-default, workspace.a, workspace.b) share one set of
persisted stores in a synthetic root. Mock provider only; loopback HTTP on an
ephemeral port; no real data.

OQ-030: an unstamped legacy run belongs to local-default for reads AND writes;
a write to a missing run and to a foreign run answer the same; no Outcome,
Review, CASE or Pattern is created through a run this Workspace does not own.
OQ-031: status counts are this Workspace's only (filtered before counting),
shared-file line counters are omitted, and a foreign attachment id answers
exactly like a missing one.
"""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any, Optional

import pytest

from sai.attachments.service import AttachmentService
from sai.core.event_bus import EventBus
from sai.knowledge.ingestion import IngestionRequest, run_ingestion
from sai.knowledge.models import KnowledgeScope, KnowledgeScopeKind
from sai.runtime.core import SaiCore
from sai.runtime.events import RuntimeEventType
from sai.runtime.integrity import RunIntegrityRecord, RunIntegrityStore
from sai.runtime.memory import MemoryStore
from sai.runtime.outcome import OutcomeStore
from sai.runtime.personal_context import DEFAULT_WORKSPACE_ID
from sai.runtime.proposal import AdjustmentProposal, ProposalStore
from sai.runtime.review import SelfReviewStore
from sai.runtime.schema import SaiRequest
from sai.runtime.stream import RuntimeEventPublisher, RuntimeEventStore

A, B, D = "workspace.a", "workspace.b", DEFAULT_WORKSPACE_ID
LEGACY_RUN, LOST_RUN = "run_legacy_unstamped", "run_history_lost"


def _cores(root: Path) -> dict[str, SaiCore]:
    """Three runtimes over ONE set of persisted stores (a fresh call = a restart)."""
    events = RuntimeEventPublisher(
        bus=EventBus(), persist=True,
        store=RuntimeEventStore(persist=True, persist_dir=root / "events"),
        integrity_store=RunIntegrityStore(persist=True, persist_dir=root / "integrity"))
    shared = dict(
        events=events, persist_events=True,
        outcomes=OutcomeStore(persist=True, persist_dir=root / "outcomes"), persist_outcomes=True,
        memory=MemoryStore(persist=True, persist_dir=root / "memory"), persist_memory=True,
        reviews=SelfReviewStore(persist=True, persist_dir=root / "reviews"), persist_reviews=True,
        proposals=ProposalStore(persist=True, persist_dir=root / "proposals"), persist_proposals=True,
        attachments=AttachmentService(root=root / "attachments"),
    )
    return {ws: SaiCore(prefer_mock=True, development_mode=True, workspace_id=ws, **shared) for ws in (A, B, D)}


@pytest.fixture()
def world(tmp_path: Path) -> dict[str, Any]:
    cores = _cores(tmp_path)
    a_run = cores[A].handle(SaiRequest(input="A private planning task")).run_id
    b_run = cores[B].handle(SaiRequest(input="B private planning task")).run_id
    d_run = cores[D].handle(SaiRequest(input="default planning task")).run_id
    ev = cores[D].events
    ev.emit(run_id=LEGACY_RUN, event_type=RuntimeEventType.CORE_REQUEST_RECEIVED, safe_metadata={})
    ev.emit(run_id=LEGACY_RUN, event_type=RuntimeEventType.CORE_RUN_COMPLETED, safe_metadata={})
    # A finalized run whose events were lost: it exists, unstamped (MVP-004 still accepts an Outcome).
    ev.integrity_store.finalize(RunIntegrityRecord(run_id=LOST_RUN, expected_event_count=3, expected_max_sequence=3))
    out_a = cores[A].record_outcome(a_run, outcome_type="FAILURE", feedback="A-secret-feedback")
    out_b = cores[B].record_outcome(b_run, outcome_type="FAILURE", feedback="B-secret-feedback")
    return dict(root=tmp_path, cores=cores, a_run=a_run, b_run=b_run, d_run=d_run, out_a=out_a, out_b=out_b)


@pytest.fixture()
def http(monkeypatch):
    from sai.runtime import server as srv

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.SaiRuntimeHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"

    def call(core: SaiCore, method: str, path: str, body: Optional[dict] = None) -> tuple[int, Any]:
        monkeypatch.setattr(srv, "_CORE", core)
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Origin": "http://127.0.0.1:5173"}  # the UI origin; /preview refuses any other
        if data is not None:
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(base + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, json.loads(resp.read() or b"{}")
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read() or b"{}")

    yield call
    httpd.shutdown()
    httpd.server_close()


def _counts(core: SaiCore) -> tuple[int, int, int]:
    return core.outcomes.count(), core.memory.count(), len(core.reviews.list_recent(10**6))


def _raises(fn) -> str:
    with pytest.raises(PermissionError) as err:
        fn()
    return str(err.value)


# ------------------------------------------------------------------ OQ-030


def test_legacy_run_write_allowed_for_local_default_only(world, http):
    a, d = world["cores"][A], world["cores"][D]
    before = _counts(a)
    status, body = http(a, "POST", f"/v1/runs/{LEGACY_RUN}/outcome", {"outcome_type": "SUCCESS", "feedback": "x"})
    assert (status, body) == (404, {"ok": False, "error": "not_found"})
    assert _counts(a) == before  # no Outcome, CASE/PATTERN or Review was created
    status, body = http(d, "POST", f"/v1/runs/{LEGACY_RUN}/outcome", {"outcome_type": "SUCCESS", "feedback": "legacy ok"})
    assert status == 200 and body["outcome"]["workspace_id"] == D
    if body.get("case_id"):  # any learning lands in the legacy owner's Workspace only
        assert d.memory.get(body["case_id"]).workspace_id == D
    assert d.get_outcome(LEGACY_RUN)["feedback"] == "legacy ok" and a.get_outcome(LEGACY_RUN) is None


def test_run_whose_events_were_all_lost_fails_closed_for_everyone(world):
    """A finalization record has no owner stamp, so no Workspace may write to such a run."""
    a, d = world["cores"][A], world["cores"][D]
    assert _raises(lambda: d.record_outcome(LOST_RUN, outcome_type="FAILURE")) == "run not found"
    assert _raises(lambda: a.record_outcome(LOST_RUN, outcome_type="FAILURE")) == "run not found"
    # Verifier F1: A's own run loses every event line; after a restart local-default must not adopt it.
    a_run = world["a_run"]
    for path in (world["root"] / "events").glob("*.jsonl"):
        lines = path.read_bytes().splitlines(keepends=True)
        path.write_bytes(b"".join(ln for ln in lines if a_run.encode() not in ln))
    cores = _cores(world["root"])
    before = cores[D].outcomes.count()
    for ws in (A, B, D):
        assert _raises(lambda: cores[ws].record_outcome(a_run, outcome_type="SUCCESS")) == "run not found"
    assert cores[D].outcomes.count() == before


def test_patch_with_bad_status_answers_foreign_like_missing(world, http):
    a, b = world["cores"][A], world["cores"][B]
    proposal = a.proposals.append(AdjustmentProposal(workspace_id=A, observation="A-private"))
    case_id = world["out_a"]["case_id"]
    for kind, own_id in (("proposals", proposal.id), ("memory", case_id)):
        got = http(b, "PATCH", f"/v1/{kind}/{own_id}", {"status": "BOGUS"})
        want = http(b, "PATCH", f"/v1/{kind}/nope_{kind}", {"status": "BOGUS"})
        assert got == want == (404, {"ok": False, "error": "not_found"}), kind


def test_cross_workspace_run_writes_create_nothing(world):
    a, b = world["cores"][A], world["cores"][B]
    before = _counts(b)
    assert _raises(lambda: b.record_outcome(world["a_run"], outcome_type="SUCCESS")) == "run not found"
    assert _raises(lambda: b.run_self_review(source_run_ids=[world["a_run"]])) == "run not found"
    assert _raises(lambda: b.run_self_review(outcome_ids=[world["out_a"]["outcome"]["id"]])) == "outcome not found"
    assert _raises(lambda: a.run_self_review(source_run_ids=[LEGACY_RUN])) == "run not found"
    assert _counts(b) == before
    assert not [m for m in b.memory.list_recent(10**6) if world["a_run"] in m.source_run_ids and m.workspace_id == B]


def test_missing_and_foreign_ids_answer_the_same(world, http):
    b, a_run, out_a = world["cores"][B], world["a_run"], world["out_a"]["outcome"]["id"]
    assert _raises(lambda: b.record_outcome("run_nope", outcome_type="SUCCESS")) == \
        _raises(lambda: b.record_outcome(a_run, outcome_type="SUCCESS"))
    assert http(b, "POST", f"/v1/runs/{a_run}/outcome", {"outcome_type": "SUCCESS"}) == \
        http(b, "POST", "/v1/runs/run_nope/outcome", {"outcome_type": "SUCCESS"}) == (404, {"ok": False, "error": "not_found"})
    assert http(b, "POST", "/v1/reviews", {"source_run_ids": [a_run]}) == \
        http(b, "POST", "/v1/reviews", {"source_run_ids": ["run_nope"]}) == (404, {"ok": False, "error": "not_found"})
    assert http(b, "POST", "/v1/reviews", {"outcome_ids": [out_a]}) == \
        http(b, "POST", "/v1/reviews", {"outcome_ids": ["out_nope"]}) == (404, {"ok": False, "error": "not_found"})
    assert http(b, "GET", f"/v1/runs/{a_run}/outcome") == http(b, "GET", "/v1/runs/run_nope/outcome")
    got, want = http(b, "GET", f"/v1/runs/{a_run}/summary"), http(b, "GET", "/v1/runs/run_nope/summary")
    got[1]["summary"]["run_id"] = want[1]["summary"]["run_id"] = "*"  # the asked id is echoed back
    assert got == want
    assert b.outcomes.get_latest_for_run("run_nope") is None  # a missing run is no longer written to


def test_own_outcome_still_learns(world):
    a = world["cores"][A]
    first = world["out_a"]
    assert first["learning_status"] == "CREATED" and a.memory.get(first["case_id"]).workspace_id == A
    second = a.record_outcome(a.handle(SaiRequest(input="A private planning task again")).run_id,
                              outcome_type="FAILURE", feedback="A-secret-feedback")
    assert second["learning_status"] == "CREATED"


def test_knowledge_activation_is_scoped_to_the_staging_owner(world, http, tmp_path: Path):
    src = tmp_path / "note.txt"
    src.write_text("Heron field notes about wetland birds and tidal flats.", encoding="utf-8")

    def stage(run_id: str, ws: Optional[str]) -> None:
        dest = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=ws) if ws else \
            KnowledgeScope(kind=KnowledgeScopeKind.KNOWLEDGE_PACK, id="pack.birds")
        assert run_ingestion(IngestionRequest(source_path=str(src), run_id=run_id,
                                              requested_destination_scope=dest)).status.value == "STAGED"

    stage("stage_b", B)
    stage("stage_pack", None)
    a, b, d = world["cores"][A], world["cores"][B], world["cores"][D]
    foreign = http(a, "POST", "/v1/knowledge/stage_b/activate", {})
    missing = http(a, "POST", "/v1/knowledge/stage_nope/activate", {})
    assert foreign[0] == missing[0] == 400
    assert foreign[1]["error"].replace("stage_b", "*") == missing[1]["error"].replace("stage_nope", "*")
    assert http(a, "POST", "/v1/knowledge/stage_pack/activate", {})[0] == 400  # unstamped -> local-default only
    assert http(b, "POST", "/v1/knowledge/stage_b/activate", {})[0] == 200
    assert http(d, "POST", "/v1/knowledge/stage_pack/activate", {})[0] == 200


def test_staging_run_ids_cannot_name_a_path():
    core = SaiCore(prefer_mock=True, development_mode=True)
    for crafted in ("", ".", "..", "../x", "..\\x", "C:\\x", "a/b"):
        assert core.staging_run_visible(crafted) is False


# ------------------------------------------------------------------ OQ-031


GLOBAL_COUNTERS = {"total_lines", "valid_lines", "files_scanned", "loaded_events", "loaded_runs",
                   "duplicate_events", "recent_buffer", "bundles_loaded", "skipped_files", "skipped_lines",
                   "write_errors"}


def test_status_counts_are_this_workspace_only(world, http):
    a, b = world["cores"][A], world["cores"][B]
    for _ in range(3):  # more foreign activity than own
        b.record_outcome(b.handle(SaiRequest(input="B more work")).run_id, outcome_type="SUCCESS")
    status = a.safe_status()
    assert status["outcomes"]["outcomes"] == 1
    assert status["runtime_history"]["runs_indexed"] == 1
    assert status["memory_store"]["records"] == len(a.memory.list_recent(10**6, workspace_id=A))
    for key in ("runtime_history", "memory_store", "outcomes", "self_reviews", "adjustment_proposals",
                "conversations", "personal_context", "workspace_knowledge"):
        assert not GLOBAL_COUNTERS & set(status[key]), key
    _, body = http(a, "GET", "/v1/system")
    counts = {s["id"]: s.get("count") for s in body["stores"]}
    assert counts["events"] == 1 and counts["memory"] == status["memory_store"]["records"]
    _, body = http(a, "GET", "/v1/status")
    assert body["outcomes"]["outcomes"] == 1


def test_degraded_flag_still_reports_store_health(world, http):
    a = world["cores"][A]
    a.memory._load_stats["skipped_lines"] = 2  # noqa: SLF001 — simulate a damaged shared line
    assert a.safe_status()["memory_store"]["degraded"] is True
    _, body = http(a, "GET", "/v1/system")
    assert next(s for s in body["stores"] if s["id"] == "memory")["state"] == "DEGRADED"


def test_foreign_attachment_reads_exactly_like_a_missing_one(world, http):
    a, b = world["cores"][A], world["cores"][B]
    data = b"B-private attachment text"

    def stream(sink):
        sink(data)
        return len(data)

    rec = b.attachments.upload(stream, declared_length=len(data), filename="b.txt", workspace_id=B)
    missing_id = rec.attachment_id[:-4] + ("0000" if not rec.attachment_id.endswith("0000") else "1111")
    for method, suffix in (("GET", ""), ("GET", "/preview"), ("DELETE", "")):
        got = http(a, method, f"/v1/attachments/{rec.attachment_id}{suffix}")
        want = http(a, method, f"/v1/attachments/{missing_id}{suffix}")
        assert got[0] == want[0] == 404, (method, suffix)
        assert json.dumps(got[1]).replace(rec.attachment_id, "*") == json.dumps(want[1]).replace(missing_id, "*")
        assert B not in json.dumps(got[1])
    assert http(b, "GET", f"/v1/attachments/{rec.attachment_id}")[0] == 200  # the owner still reads it


# ------------------------------------------------------------- restart


def test_isolation_holds_after_restart(world):
    cores = _cores(world["root"])  # new runtimes over the same files
    a, d = cores[A], cores[D]
    assert _raises(lambda: a.record_outcome(world["b_run"], outcome_type="SUCCESS")) == "run not found"
    assert _raises(lambda: a.record_outcome(LEGACY_RUN, outcome_type="SUCCESS")) == "run not found"
    assert d.record_outcome(LEGACY_RUN, outcome_type="SUCCESS")["outcome"]["workspace_id"] == D
    assert [o["feedback"] for o in a.list_outcomes(50)] == ["A-secret-feedback"]
    assert a.safe_status()["outcomes"]["outcomes"] == 1


# ------------------------------------------------- B1 (Codex PREMERGE-VERIFY-001)


def _drop_event_lines(root: Path, run_id: str, *, keep_every_other: bool = False) -> None:
    """Synthetic fixture surgery only: remove a run's event lines (all, or every other one)."""
    for path in (root / "events").glob("*.jsonl"):
        out, seen = [], 0
        for ln in path.read_bytes().splitlines(keepends=True):
            if run_id.encode() in ln:
                seen += 1
                if not (keep_every_other and seen % 2):
                    continue
            out.append(ln)
        path.write_bytes(b"".join(out))


def _neutral(summary: dict) -> str:
    return json.dumps({**summary, "run_id": "*"}, sort_keys=True)


def test_b1_lost_foreign_run_summary_reads_exactly_like_a_missing_run(world, http):
    root, b_run = world["root"], world["b_run"]
    _drop_event_lines(root, b_run)  # B's events gone; its integrity record stays
    cores = _cores(root)  # restart
    a, b, d = cores[A], cores[B], cores[D]
    before = (d.outcomes.count(), d.memory.count())
    missing = d.run_summary("run_definitely_missing")
    assert missing["history_integrity"]["status"] == "UNKNOWN"
    for core in (d, a, b):  # no surviving ownership evidence: hidden from every Workspace, its owner too
        assert _neutral(core.run_summary(b_run)) == _neutral(missing)
        got = http(core, "GET", f"/v1/runs/{b_run}/summary")
        want = http(core, "GET", "/v1/runs/run_definitely_missing/summary")
        assert got[0] == want[0] == 200
        assert _neutral(got[1]["summary"]) == _neutral(want[1]["summary"])
        override = http(core, "GET", f"/v1/runs/{b_run}/summary?workspace_id={B}")
        assert _neutral(override[1]["summary"]) == _neutral(want[1]["summary"])
        assert core.get_events_for_run(b_run) == [] and b_run not in {r["run_id"] for r in core.list_runs(50)}
    assert (d.outcomes.count(), d.memory.count()) == before  # reading changed nothing


def test_b1_keeps_legacy_and_owned_incomplete_runs_visible_to_their_owner(world, http):
    root, a_run = world["root"], world["a_run"]
    _drop_event_lines(root, a_run, keep_every_other=True)  # A's history incomplete, owner stamp survives
    cores = _cores(root)
    a, b, d = cores[A], cores[B], cores[D]
    own = a.run_summary(a_run)
    assert own["event_count"] > 0 and own["history_integrity"]["status"] == "INCOMPLETE"
    missing = _neutral(b.run_summary("run_definitely_missing"))
    assert _neutral(b.run_summary(a_run)) == missing and _neutral(d.run_summary(a_run)) == missing
    # MVP-004: the owner may still record an Outcome; learning stays off.
    assert a.record_outcome(a_run, outcome_type="FAILURE")["learning_status"] == "SKIPPED"
    # Legacy run with surviving unstamped events: local-default only.
    assert d.run_summary(LEGACY_RUN)["event_count"] == 2
    assert _neutral(a.run_summary(LEGACY_RUN)) == _neutral(a.run_summary("run_definitely_missing"))
    _, body = http(d, "GET", f"/v1/runs/{LEGACY_RUN}/summary")
    assert body["summary"]["event_count"] == 2
