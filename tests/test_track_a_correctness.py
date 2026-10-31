"""Track A — Correctness Foundation regression tests.

One file, one test (or two) per item A1–A10 and B1–B2. Isolated temp stores,
FakeRouter — no real data touched, no paid call (tests/conftest.py sandbox).
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any, Optional

import pytest

from sai.attachments.store import AttachmentStore
from sai.cognition.candidates import CandidateKind, KnowledgeCandidate, KnowledgeCandidateStore
from sai.cognition import growth_engine
from sai.cognition.universe import UniverseRef
from sai.errors import PersistenceError
from sai.jsonl_store import read_jsonl_safe
from sai.models import secrets
from sai.runtime import core as core_module
from sai.runtime import world_reset as world_reset_module
from sai.runtime import world_router as world_router_module
from sai.runtime.cognition_job import JOB_PENDING, JOB_SUCCEEDED, PHASE_DOMAIN_FORMATION, PHASE_FAILED, PHASE_GROWTH
from sai.runtime.cognition_worker import CognitionWorker
from sai.runtime.conversation import MessageRole
from sai.runtime.domain_candidate import DomainCandidateStore, DomainObservation, SupportKind
from sai.runtime.domain_placement import DomainPlacementStore, PlacementObservation
from sai.runtime.domain_signal import DomainSignalStore
from sai.runtime.personal_context import PersonalContextProvenance, PersonalContextStore, select_relevant_context
from sai.runtime.schema import SaiRequest
from sai.runtime.search import SearchBudget
from sai.runtime.world_reset import RESET_CONFIRM_VALUE, WorldResetError
from sai.runtime.world_router import PersonalWorldRouter, WorldRouterInput
from sai.vocabulary import CANDIDATE_STATUS, CONFIRMED_STATUS, OBSERVED_STATUS
from tests.test_living_003 import TEST_GRANT, FakeRouter, concept, proposal, service
from tests.test_runtime_durability_001 import core_at, counts, http
from tests.test_world_001e1 import _seed_world_data, service as reset_service, stores  # noqa: F401 — fixtures
from tests.test_world_001e2 import TURN_TEXT, WORKSPACE, build_core

# ADR-064 (B2): these tests exercise conversation growth, now opt-in.
pytestmark = pytest.mark.usefixtures("conversation_growth_on")


OWNER = UniverseRef.for_workspace(WORKSPACE)
RUN = "run_0123456789ab"


def _persistence_error() -> PersistenceError:
    return PersistenceError(subsystem="test", operation="append", path_category="test", cause=OSError("disk"))


def _concept(title: str, *, run_id: Optional[str] = RUN) -> KnowledgeCandidate:
    return KnowledgeCandidate(
        kind=CandidateKind.CONCEPT, owner=OWNER, title=title, run_id=run_id,
        payload={"canonical_name": title}, provenance={"origin": "USER_STATEMENT", "run_id": run_id},
    )


# =====================================================================
# A1. candidate store: idempotent per (owner, run_id, kind, title); locked write
# =====================================================================


def test_a1_same_run_candidate_is_returned_not_duplicated(tmp_path: Path) -> None:
    store = KnowledgeCandidateStore(persist=True, persist_dir=tmp_path)
    first = store.append(_concept("Cash Flow"))
    again = store.append(_concept("cash flow"))  # same claim key, new id
    assert again.id == first.id
    # Owner 2026-10-27: the same wording on another run reinforces this candidate.
    assert store.append(_concept("Cash Flow", run_id="run_ba9876543210")).id == first.id
    assert store.append(_concept("Cash Flow", run_id=None)).id == first.id
    rows, _ = read_jsonl_safe(tmp_path / "candidates.jsonl")
    assert len(rows) == 3
    # a status re-append of the SAME id is a new row, not a dedupe hit
    moved = store.set_status(first.id, OBSERVED_STATUS)
    assert moved.id == first.id and moved.status == OBSERVED_STATUS
    assert len(read_jsonl_safe(tmp_path / "candidates.jsonl")[0]) == 4


def test_a1_concurrent_appends_never_interleave_lines(tmp_path: Path) -> None:
    store = KnowledgeCandidateStore(persist=True, persist_dir=tmp_path)

    def work(t: int) -> None:
        for i in range(50):
            store.append(_concept(f"concept {t} {i} " + "x" * 300))

    threads = [threading.Thread(target=work, args=(t,)) for t in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    rows, stats = read_jsonl_safe(tmp_path / "candidates.jsonl")
    assert stats["skipped_lines"] == 0 and len(rows) == 400
    assert KnowledgeCandidateStore(persist=True, persist_dir=tmp_path).stats()["candidates"] == 400


def test_a1_same_wording_about_two_targets_is_two_items(tmp_path: Path) -> None:
    store = KnowledgeCandidateStore(persist=True, persist_dir=tmp_path)

    def evidence(target: str) -> KnowledgeCandidate:
        return KnowledgeCandidate(kind=CandidateKind.EVIDENCE, owner=OWNER, title="the study found a 12% lift", run_id=RUN,
                                  payload={"target_ref": target, "summary": "the study found a 12% lift"},
                                  provenance={"origin": "USER_STATEMENT", "run_id": RUN})

    a = store.append(evidence("concept.a"))
    b = store.append(evidence("concept.b"))
    assert a.id != b.id and store.append(evidence("concept.a")).id == a.id

    def relation(src: str, dst: str) -> KnowledgeCandidate:
        return KnowledgeCandidate(kind=CandidateKind.RELATION, owner=OWNER, title="x RELATED_TO y", run_id=RUN,
                                  payload={"source_ref": src, "target_ref": dst},
                                  provenance={"origin": "USER_STATEMENT", "run_id": RUN})

    r1 = store.append(relation("concept.a", "concept.b"))
    assert store.append(relation("concept.b", "concept.a")).id != r1.id
    assert store.append(relation("concept.a", "concept.b")).id == r1.id
    assert len(read_jsonl_safe(tmp_path / "candidates.jsonl")[0]) == 4


# =====================================================================
# A2. lost growth checkpoint: placements come from the durable GrowthEvent
# =====================================================================


def test_a2_formation_falls_back_to_growth_event_candidate_ids(tmp_path: Path) -> None:
    core, _g, _w = build_core(tmp_path)
    response, thread = core.chat(SaiRequest(input=TURN_TEXT), async_cognition=True)
    job = core.cognition_jobs.get(response.metadata["cognition"]["job_id"])
    # growth already happened for this run (e.g. a crash after the write, before the checkpoint)
    first = core.growth.from_conversation(thread_id=thread["id"], run_id=response.run_id,
                                          user_text=TURN_TEXT, assistant_text=response.text)
    assert first.created

    processed = CognitionWorker(core=core).process_job(job)

    assert processed.status == JOB_SUCCEEDED
    assert processed.phases[PHASE_GROWTH]["summary"]["already_grown"] is True
    assert processed.phases[PHASE_GROWTH]["summary"]["created_ids"] == []  # the lost checkpoint
    placements = core.domain_placements.list_all(workspace_id=WORKSPACE)
    assert len(placements) >= 1 and placements[0].knowledge_ref == first.created[0].id
    assert len(processed.phases[PHASE_DOMAIN_FORMATION]["summary"]["placements"]) == len(placements)


# =====================================================================
# A3. partial growth is recorded as partial; the retry completes, no duplicates
# =====================================================================


def test_a3_partial_growth_is_marked_and_retry_completes_without_duplicates(tmp_path: Path) -> None:
    svc = service(tmp_path, proposal(concepts=[concept("Alpha Idea"), concept("Beta Idea")]))
    real_append = svc.candidates.append
    calls = {"n": 0}

    def flaky(candidate):
        calls["n"] += 1
        if calls["n"] == 2:
            raise _persistence_error()
        return real_append(candidate)

    svc.candidates.append = flaky  # type: ignore[method-assign]
    first = svc.from_conversation(thread_id="thr_1", run_id=RUN, user_text="a", assistant_text="b")
    assert first.ok is False and first.event is not None
    assert first.event.metadata.get("partial") is True and first.event.metadata.get("error")
    assert len(svc.candidates.list(owner=OWNER, kind=CandidateKind.CONCEPT)) == 1

    svc.candidates.append = real_append  # type: ignore[method-assign]
    retry = svc.from_conversation(thread_id="thr_1", run_id=RUN, user_text="a", assistant_text="b")
    assert retry.ok is True and retry.ran is True and retry.already_grown is False
    titles = sorted(c.title for c in svc.candidates.list(owner=OWNER, kind=CandidateKind.CONCEPT))
    assert titles == ["Alpha Idea", "Beta Idea"]
    assert svc.growth.for_run(OWNER, RUN).metadata.get("partial") is None  # the newest event is complete
    third = svc.from_conversation(thread_id="thr_1", run_id=RUN, user_text="a", assistant_text="b")
    assert third.already_grown is True


# =====================================================================
# A4. a formation exception fails the phase; the retry re-runs it
# =====================================================================


def test_a4_formation_exception_fails_the_phase_and_retry_reforms(tmp_path: Path) -> None:
    core, _g, _w = build_core(tmp_path)
    response, _thread = core.chat(SaiRequest(input=TURN_TEXT), async_cognition=True)
    job = core.cognition_jobs.get(response.metadata["cognition"]["job_id"])
    real = core.domain_candidates.form_or_reinforce
    core.domain_candidates.form_or_reinforce = lambda **kw: (_ for _ in ()).throw(RuntimeError("boom"))  # type: ignore[method-assign]

    failed = CognitionWorker(core=core).process_job(job)

    assert failed.phases[PHASE_DOMAIN_FORMATION]["status"] == PHASE_FAILED
    assert failed.status == JOB_PENDING and "boom" in failed.error_message
    assert core.domain_candidates.list_active(workspace_id=WORKSPACE) == []

    core.domain_candidates.form_or_reinforce = real  # type: ignore[method-assign]
    core.cognition_jobs.requeue_pending(job.id)
    retried = CognitionWorker(core=core).process_job(core.cognition_jobs.get(job.id))
    assert retried.status == JOB_SUCCEEDED
    assert [d.label for d in core.domain_candidates.list_active(workspace_id=WORKSPACE)] == ["Testing"]


# =====================================================================
# A5. domain stores: one lock across find+merge+append; duplicate observation = no-op
# =====================================================================


def test_a5_concurrent_form_or_reinforce_same_label_forms_once(tmp_path: Path) -> None:
    store = DomainCandidateStore(persist=True, persist_dir=tmp_path)

    def work(t: int) -> None:
        for i in range(200):
            store.form_or_reinforce(workspace_id=WORKSPACE, label="Design", observation=DomainObservation(
                support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref=f"run_{t}_{i}", explicit_user_named=True))

    threads = [threading.Thread(target=work, args=(t,)) for t in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    active = store.list_active(workspace_id=WORKSPACE)
    assert len(active) == 1 and active[0].observation_count == 800
    rows, stats = read_jsonl_safe(tmp_path / "domain_candidates.jsonl")
    assert stats["skipped_lines"] == 0 and len(rows) == 800 and {r["id"] for r in rows} == {active[0].id}
    reloaded = DomainCandidateStore(persist=True, persist_dir=tmp_path)
    assert reloaded.stats()["skipped_lines"] == 0 and len(reloaded.list_active(workspace_id=WORKSPACE)) == 1


def test_a5_duplicate_observation_ref_writes_nothing(tmp_path: Path) -> None:
    domains = DomainCandidateStore(persist=True, persist_dir=tmp_path)
    obs = DomainObservation(support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="run_1", explicit_user_named=True)
    first = domains.form_or_reinforce(workspace_id=WORKSPACE, label="Design", observation=obs)
    again = domains.form_or_reinforce(workspace_id=WORKSPACE, label="design", observation=obs)
    assert again is first and again.observation_count == 1 and again.origin_mix == first.origin_mix
    assert len(read_jsonl_safe(tmp_path / "domain_candidates.jsonl")[0]) == 1

    placements = DomainPlacementStore(persist=True, persist_dir=tmp_path)
    pobs = PlacementObservation(support_kind=SupportKind.INFERRED_CONVERSATION_SIGNAL, observation_ref="run_1")
    p1 = placements.record_or_reinforce(workspace_id=WORKSPACE, knowledge_ref="cand_1", domain_ref=first.id, observation=pobs)
    p2 = placements.record_or_reinforce(workspace_id=WORKSPACE, knowledge_ref="cand_1", domain_ref=first.id, observation=pobs)
    assert p2 is p1 and p2.observation_count == 1 and p2.origin_mix == p1.origin_mix
    assert len(read_jsonl_safe(tmp_path / "domain_placements.jsonl")[0]) == 1


def test_a5_same_observation_ref_with_new_support_is_recorded(tmp_path: Path) -> None:
    # the live path reuses `signal:<id>` as the ref across turns while adding a new knowledge_ref
    domains = DomainCandidateStore(persist=True, persist_dir=tmp_path)
    kind = SupportKind.INFERRED_CONVERSATION_SIGNAL
    first = domains.form_or_reinforce(workspace_id=WORKSPACE, label="Design",
                                      observation=DomainObservation(support_kind=kind, observation_ref="signal:s1"))
    second = domains.form_or_reinforce(workspace_id=WORKSPACE, label="Design", observation=DomainObservation(
        support_kind=kind, observation_ref="signal:s1", knowledge_ref="cand_1"))
    assert second.id == first.id and second.supporting_knowledge_refs == ["cand_1"]
    assert second.observation_count == 1 and second.origin_mix[kind.value] == 2  # one genuinely new support
    third = domains.form_or_reinforce(workspace_id=WORKSPACE, label="Design", observation=DomainObservation(
        support_kind=kind, observation_ref="signal:s1", knowledge_ref="cand_1"))
    assert third is second and third.origin_mix[kind.value] == 2
    assert len(read_jsonl_safe(tmp_path / "domain_candidates.jsonl")[0]) == 2

    placements = DomainPlacementStore(persist=True, persist_dir=tmp_path)
    p1 = placements.record_or_reinforce(workspace_id=WORKSPACE, knowledge_ref="cand_1", domain_ref=first.id,
                                        observation=PlacementObservation(support_kind=kind, observation_ref="run_1"))
    p2 = placements.record_or_reinforce(workspace_id=WORKSPACE, knowledge_ref="cand_1", domain_ref=first.id,
                                        observation=PlacementObservation(support_kind=kind, observation_ref="run_1",
                                                                         independence_key="youtube:abc"))
    assert p2.id == p1.id and p2.independence_groups == ["youtube:abc"] and p2.origin_mix[kind.value] == 2
    p3 = placements.record_or_reinforce(workspace_id=WORKSPACE, knowledge_ref="cand_1", domain_ref=first.id,
                                        observation=PlacementObservation(support_kind=kind, observation_ref="run_1",
                                                                         independence_key="youtube:abc"))
    assert p3 is p2 and len(read_jsonl_safe(tmp_path / "domain_placements.jsonl")[0]) == 2


def test_a5_personal_context_reinforce_merges_source_run_ids(tmp_path: Path) -> None:
    pc = PersonalContextStore(persist=True, persist_dir=tmp_path)
    kw = dict(category="PREFERENCE", title="minimal", content="I like minimal design", workspace_id=WORKSPACE)
    a = pc.create_or_reinforce(source_run_ids=["run_1"], **kw)
    b = pc.create_or_reinforce(source_run_ids=["run_2"], **kw)
    c = pc.create_or_reinforce(source_run_ids=["run_2"], **kw)
    assert a.id == b.id == c.id
    assert c.source_run_ids == ["run_1", "run_2"] and c.metadata["observation_count"] == 3

    def work() -> None:
        for _ in range(100):
            pc.create_or_reinforce(source_run_ids=["run_x"], category="GOAL", title="g", content="one goal",
                                   workspace_id=WORKSPACE)

    threads = [threading.Thread(target=work) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    goals = [i for i in pc.list_active(workspace_id=WORKSPACE) if i.category == "GOAL"]
    assert len(goals) == 1 and goals[0].metadata["observation_count"] == 400
    assert read_jsonl_safe(pc.file_path())[1]["skipped_lines"] == 0


# =====================================================================
# A6. safe readers: a torn tail line is skipped, counted, never fatal
# =====================================================================


def test_a6_search_budget_loads_past_torn_tail(tmp_path: Path) -> None:
    path = tmp_path / "budget.jsonl"
    good = {"id": "sres_1", "research_run_id": "rr_1", "month": "2026-10", "provider": "tavily",
            "unit": "credits", "cost": 1.0, "state": "BILLED", "at": "x"}
    path.write_bytes((json.dumps(good) + "\n").encode("utf-8") + b'{"id": "sres_2", "co')
    budget = SearchBudget(path, monthly_limit=10, cost_per_search=1)
    assert budget.spent("2026-10") == 1.0
    assert budget.load_stats == {"total_lines": 2, "valid_lines": 1, "skipped_lines": 1}


def test_a6_attachment_registry_loads_past_torn_multibyte_tail(tmp_path: Path) -> None:
    reg = tmp_path / "registry" / "attachments.jsonl"
    reg.parent.mkdir(parents=True)
    row = {"attachment_id": "att_1", "workspace_id": WORKSPACE, "sha256": "a" * 64, "size": 3, "kind": "file",
           "mime": "text/plain", "original_filename": "a.txt", "display_name": "a.txt", "uploaded_at": "x"}
    torn = b'{"attachment_id": "att_2", "display_name": "\xe4\xb8'  # crash mid-append inside a multibyte char
    reg.write_bytes((json.dumps(row) + "\n").encode("utf-8") + torn)
    with pytest.raises(UnicodeDecodeError):
        reg.read_text(encoding="utf-8")  # the shape that used to raise out of _load
    store = AttachmentStore(root=tmp_path)
    assert list(store.records) == ["att_1"] and store.load_stats["skipped_lines"] == 1


# =====================================================================
# A7. .env.local upsert is atomic
# =====================================================================


def test_a7_upsert_env_local_is_atomic(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "env"  # tmp_path itself also holds the sandbox's sai-root
    root.mkdir()
    monkeypatch.setattr(secrets, "_project_root", lambda: root)
    monkeypatch.setitem(os.environ, "TRACK_A_TEST_KEY", "")
    monkeypatch.setitem(os.environ, "TRACK_A_OTHER_KEY", "")
    (root / ".env.local").write_text("TRACK_A_OTHER_KEY=keep-me\n", encoding="utf-8")
    replaced: list[tuple[str, str]] = []
    real_replace = os.replace
    monkeypatch.setattr(secrets.os, "replace", lambda a, b: (replaced.append((str(a), str(b))), real_replace(a, b)))

    path = secrets.upsert_env_local("TRACK_A_TEST_KEY", "value-one")
    secrets.upsert_env_local("TRACK_A_TEST_KEY", "value-two")

    text = path.read_text(encoding="utf-8")
    assert "TRACK_A_OTHER_KEY=keep-me" in text and "TRACK_A_TEST_KEY=value-two" in text and "value-one" not in text
    assert len(replaced) == 2 and all(Path(a).parent == path.parent for a, _ in replaced)
    assert sorted(p.name for p in root.iterdir()) == [".env.local"]  # no temp file left behind


# =====================================================================
# A8. assistant transcript persistence failure is an error, not a 200
# =====================================================================


def _fail_assistant_append(core) -> None:
    real = core.conversations.append_message

    def failing(**kw):
        if kw.get("role") == MessageRole.ASSISTANT.value:
            raise _persistence_error()
        return real(**kw)

    core.conversations.append_message = failing  # type: ignore[method-assign]


def test_a8_assistant_persist_failure_raises_and_annotates_integrity(tmp_path: Path) -> None:
    core, *_ = core_at(tmp_path)
    _fail_assistant_append(core)
    with pytest.raises(PersistenceError):
        core.chat(SaiRequest(input=TURN_TEXT), client_turn_id="ctid_0002-bbbb")
    run_id = core.last_run.run_id
    events = core.events.get_events_for_run(run_id)
    assert events[-1].event_type == "core.run.completed"  # no post-terminal event was added
    summary = core.events.run_summary(run_id)
    # the real terminal status (mock mode reports "degraded"), never "in_progress"
    assert summary["final_status"] == events[-1].status and summary["completed_at"] == events[-1].timestamp
    integrity = summary["history_integrity"]
    assert integrity["transcript_persisted"] is False
    assert integrity["expected_event_count"] == len(events) and integrity["missing_sequence_ranges"] == []
    assert integrity["status"] in ("COMPLETE", "UNKNOWN")  # never "COMPLETE with transcript"
    # a retry with the same client_turn_id resumes the saved user message, not a replay
    core.conversations.append_message = core.conversations.__class__.append_message.__get__(core.conversations)  # type: ignore[method-assign]
    resp, thread = core.chat(SaiRequest(input=TURN_TEXT), client_turn_id="ctid_0002-bbbb")
    assert resp.metadata["turn"]["replayed"] is False
    assert counts(core, thread["id"]) == (1, 1)  # one user message, one answer — resumed, not re-appended


def test_a8_integrity_annotation_keeps_counts_and_survives_reload(tmp_path: Path) -> None:
    from sai.runtime.integrity import RunIntegrityRecord, RunIntegrityStore

    store = RunIntegrityStore(persist=True, persist_dir=tmp_path / "integrity")
    store.finalize(RunIntegrityRecord(run_id="run_x", expected_event_count=11, expected_max_sequence=11))
    rows = (tmp_path / "integrity").glob("*.jsonl")
    assert "transcript_persisted" not in json.loads(next(rows).read_text(encoding="utf-8").splitlines()[0])
    assert store.annotate("run_x", transcript_persisted=False) is True
    assert store.annotate("run_missing", transcript_persisted=False) is False
    reloaded = RunIntegrityStore(persist=True, persist_dir=tmp_path / "integrity").get("run_x")
    assert reloaded.transcript_persisted is False and reloaded.expected_event_count == 11
    assert reloaded.expected_max_sequence == 11 and store.is_durable("run_x")


def test_a8_http_caller_gets_500_durable_false(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from sai.runtime import server as server_module

    core, *_ = core_at(tmp_path)
    monkeypatch.setattr(server_module, "_CORE", core)
    _fail_assistant_append(core)
    status, body = http("POST", "/v1/chat", {"input": TURN_TEXT})
    assert status == 500 and body["ok"] is False and body["durable"] is False


# =====================================================================
# A9. learning persistence failure after the outcome is stored → PENDING, not silent
# =====================================================================


def test_a9_learning_persistence_failure_marks_outcome_pending(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    core, *_ = core_at(tmp_path)
    response = core.handle(SaiRequest(input="summarise the quarterly report"))
    monkeypatch.setattr(core_module.learning, "generate_learning_from_outcome",
                        lambda **kw: (_ for _ in ()).throw(_persistence_error()))

    result = core.record_outcome(response.run_id, outcome_type="SUCCESS", feedback="fine")

    assert result["learning_status"] == "PENDING" and result["case_id"] is None
    assert result["outcome"]["metadata"]["learning_pending"] is True
    stored = core.get_outcome(response.run_id)
    assert stored["id"] == result["outcome"]["id"] and stored["metadata"]["learning_pending"] is True
    assert core.outcomes.count() == 1  # same id, a new row — not a second outcome


def test_a9_pending_flag_write_failure_still_returns_pending(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    core, *_ = core_at(tmp_path)
    response = core.handle(SaiRequest(input="summarise the quarterly report"))
    monkeypatch.setattr(core_module.learning, "generate_learning_from_outcome",
                        lambda **kw: (_ for _ in ()).throw(_persistence_error()))
    real_append, calls = core.outcomes.append, {"n": 0}

    def flaky(record):
        calls["n"] += 1
        if calls["n"] == 2:
            raise _persistence_error()  # the disk is full by the time the pending flag is written
        return real_append(record)

    monkeypatch.setattr(core.outcomes, "append", flaky)
    result = core.record_outcome(response.run_id, outcome_type="SUCCESS", feedback="fine")
    assert result["learning_status"] == "PENDING" and result["reason"] == "outcome stored; pending flag not persisted"
    assert "learning_pending" not in result["outcome"]["metadata"]  # what is returned is what was stored
    assert core.get_outcome(response.run_id)["id"] == result["outcome"]["id"] and core.outcomes.count() == 1


# =====================================================================
# A10. reset()/restore() pause a running CognitionWorker around the file swap
# =====================================================================


class _FakeWorker:
    def __init__(self, log: list[str], running: bool = True) -> None:
        self.log, self.is_running = log, running

    def stop(self, **kw: Any) -> bool:
        self.log.append("stop")
        self.is_running = False
        return True

    def start(self) -> None:
        self.log.append("start")
        self.is_running = True


def test_a10_reset_and_restore_pause_a_running_worker(stores, reset_service, monkeypatch: pytest.MonkeyPatch) -> None:
    _seed_world_data(stores)
    log: list[str] = []
    real = world_reset_module._atomic_replace
    monkeypatch.setattr(world_reset_module, "_atomic_replace", lambda p, t: (log.append("replace"), real(p, t)))
    reset_service.worker = _FakeWorker(log)

    result = reset_service.reset(actor="tester", confirm=RESET_CONFIRM_VALUE)
    assert log == ["stop"] + ["replace"] * 4 + ["start"]

    log.clear()
    reset_service.restore(snapshot_id=result.snapshot_id, actor="tester")
    assert log == ["stop"] + ["replace"] * 4 + ["start"]

    log.clear()
    reset_service.worker = _FakeWorker(log, running=False)  # an idle worker is left alone
    reset_service.reset(actor="tester", confirm=RESET_CONFIRM_VALUE)
    assert log == ["replace"] * 4


def test_a10_confirm_during_reset_cannot_resurrect_a_removed_item(stores, reset_service, monkeypatch: pytest.MonkeyPatch) -> None:
    # verify_r6 R5-3: a confirm between the file replace and the reload brought the removed item back
    _seed_world_data(stores)
    pc = stores["pc"]
    world_owned, _legacy = reset_service.identify_world_owned_context_ids()
    target = sorted(world_owned)[0]
    real = world_reset_module._atomic_replace
    racer: list[threading.Thread] = []

    def replace_then_race(path, text):
        real(path, text)
        if not racer:
            racer.append(threading.Thread(target=pc.confirm, args=(target,)))
            racer[0].start()
            racer[0].join(timeout=0.3)
            assert racer[0].is_alive()  # blocked on the store lock until reset has reloaded

    monkeypatch.setattr(world_reset_module, "_atomic_replace", replace_then_race)
    reset_service.reset(actor="tester", confirm=RESET_CONFIRM_VALUE)
    racer[0].join(timeout=5)
    assert not racer[0].is_alive()
    assert pc.get(target) is None and target not in {i.id for i in pc.list_active()}
    assert target not in {r.get("id") for r in pc.raw_rows()}


def test_a10_failed_reset_or_restore_leaves_memory_equal_to_disk(stores, reset_service, monkeypatch: pytest.MonkeyPatch) -> None:
    # RC1 data verification N1/N2: a partial replace left memory ahead of disk until the next reload
    _seed_world_data(stores)
    pc = stores["pc"]
    snapshot = reset_service.snapshot(actor="tester", action="manual")
    real = world_reset_module._atomic_replace
    calls = {"n": 0}

    def fail_second(path, text):
        calls["n"] += 1
        if calls["n"] == 2:
            raise OSError("disk full")
        real(path, text)

    def memory_matches_disk() -> bool:
        on_disk = {r["id"] for r in pc.raw_rows()}
        return {i.id for i in pc.list_active()} <= on_disk

    monkeypatch.setattr(world_reset_module, "_atomic_replace", fail_second)
    with pytest.raises(WorldResetError):
        reset_service.reset(actor="tester", confirm=RESET_CONFIRM_VALUE)
    assert memory_matches_disk()
    calls["n"] = 0
    with pytest.raises(WorldResetError):  # typed, not a bare OSError
        reset_service.restore(snapshot_id=snapshot.snapshot_id, actor="tester")
    assert memory_matches_disk()
    monkeypatch.setattr(world_reset_module, "_atomic_replace", real)
    reset_service.restore(snapshot_id=snapshot.snapshot_id, actor="tester")  # a retry repairs it
    assert memory_matches_disk()


def test_a10_domain_and_signal_writes_during_reset_wait_for_the_reload(stores, reset_service, monkeypatch: pytest.MonkeyPatch) -> None:
    # verify_r7 R7-D1/D2: domain confirm and signal record did not share the reset's write lock
    _seed_world_data(stores)
    cand, sig = stores["cand"], stores["sig"]
    [domain, *_] = cand.list_all(workspace_id=WORKSPACE)
    real = world_reset_module._atomic_replace
    racers: list[threading.Thread] = []

    def replace_then_race(path, text):
        real(path, text)
        if not racers:
            racers.extend([threading.Thread(target=cand.confirm, args=(domain.id,)),
                           threading.Thread(target=sig.record, kwargs=dict(workspace_id=WORKSPACE, label="Late",
                                                                           origin="INFERRED", reason="t", run_id="run_9"))])
            for t in racers:
                t.start()
                t.join(timeout=0.3)
                assert t.is_alive()  # waits for reset to finish

    monkeypatch.setattr(world_reset_module, "_atomic_replace", replace_then_race)
    reset_service.reset(actor="tester", confirm=RESET_CONFIRM_VALUE)
    for t in racers:
        t.join(timeout=5)
    assert not any(t.is_alive() for t in racers)
    assert cand.get(domain.id) is None  # not resurrected by the late confirm
    assert [s.label for s in sig.list_recent(workspace_id=WORKSPACE)] == ["Late"]  # the late write landed after reload, not lost


def test_d2_patch_with_non_object_metadata_is_refused_before_archiving(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from sai.runtime import server as server_module

    core, *_ = core_at(tmp_path)
    monkeypatch.setattr(server_module, "_CORE", core)
    item = core.personal_context.create(category="PREFERENCE", title="t", content="tea", workspace_id=core.workspace_id)
    status, body = http("PATCH", f"/v1/context/{item.id}", {"metadata": ["x"]})
    assert status == 400 and core.personal_context.get(item.id).status == "active"
    status, _ = http("POST", "/v1/context", {"category": "PREFERENCE", "title": "t", "content": "x", "metadata": ["x"]})
    assert status == 400
    with pytest.raises(ValueError):
        core.personal_context.update_supersede(item.id, metadata=["x"])  # type: ignore[arg-type]
    assert core.personal_context.get(item.id).status == "active"


def test_a10_core_wires_its_worker_into_world_reset(tmp_path: Path) -> None:
    core, *_ = build_core(tmp_path)
    assert core.world_reset.worker is core.cognition_worker


def _slow_worker(tmp_path: Path, seconds: float):
    """A real core + CognitionWorker whose growth phase sleeps; `done["at"]`
    is when the job's LAST phase returned."""
    core, *_ = build_core(tmp_path)
    response, _ = core.chat(SaiRequest(input=TURN_TEXT), async_cognition=True)
    job_id = response.metadata["cognition"]["job_id"]
    done: dict[str, float] = {}

    def slow_phase(job, phase):
        time.sleep(seconds if phase == PHASE_GROWTH else 0)
        done["at"] = time.monotonic()
        return {}

    core.cognition_worker._run_phase = slow_phase  # type: ignore[method-assign]
    core.cognition_worker.start()
    deadline = time.time() + 5
    while time.time() < deadline and core.cognition_jobs.get(job_id).status != "RUNNING":
        time.sleep(0.02)
    assert core.cognition_jobs.get(job_id).status == "RUNNING"
    return core, job_id, done


def _worker_threads() -> int:
    return sum(1 for t in threading.enumerate() if t.name == "cognition-worker" and t.is_alive())


def test_a10_reset_waits_for_a_mid_phase_job_and_keeps_one_worker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    core, job_id, done = _slow_worker(tmp_path, 7.0)
    worker = core.cognition_worker
    replaced: list[float] = []
    real = world_reset_module._atomic_replace
    monkeypatch.setattr(world_reset_module, "_atomic_replace", lambda p, t: (replaced.append(time.monotonic()), real(p, t)))
    try:
        assert _worker_threads() == 1
        core.world_reset.reset(actor="tester", confirm=RESET_CONFIRM_VALUE)
        assert core.cognition_jobs.get(job_id).status == JOB_SUCCEEDED  # the reset waited for the job
        assert len(replaced) == 4 and min(replaced) >= done["at"]  # nothing replaced while mid-phase
        assert worker.is_running and _worker_threads() == 1  # started again, never a second loop
    finally:
        assert worker.stop(timeout=None) is True


def test_a10_reset_aborts_when_the_worker_does_not_stop_in_time(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(world_reset_module, "WORKER_STOP_TIMEOUT_S", 0.2)
    replaced: list[Any] = []
    monkeypatch.setattr(world_reset_module, "_atomic_replace", lambda p, t: replaced.append(p))
    core, job_id, _done = _slow_worker(tmp_path, 2.0)
    worker = core.cognition_worker
    try:
        with pytest.raises(WorldResetError):
            core.world_reset.reset(actor="tester", confirm=RESET_CONFIRM_VALUE)
        assert replaced == [] and worker.is_running and _worker_threads() == 1
        # the timed-out stop was cancelled: the same loop finishes the job
        deadline = time.time() + 10
        while time.time() < deadline and core.cognition_jobs.get(job_id).status != JOB_SUCCEEDED:
            time.sleep(0.05)
        assert core.cognition_jobs.get(job_id).status == JOB_SUCCEEDED and _worker_threads() == 1
    finally:
        assert worker.stop(timeout=None) is True
    assert not worker.is_running and _worker_threads() == 0


def test_a10_worker_stop_timeout_keeps_the_thread_and_start_spawns_no_second(tmp_path: Path) -> None:
    core, _job_id, _done = _slow_worker(tmp_path, 1.5)
    worker = core.cognition_worker
    try:
        assert worker.stop(timeout=0.05) is False and worker.is_running
        worker.start()
        assert _worker_threads() == 1
    finally:
        assert worker.stop(timeout=None) is True
    assert not worker.is_running and _worker_threads() == 0


# =====================================================================
# B1. world.require_verbatim_user_statement (default OFF)
# =====================================================================

_SELF = {"self_items": [{"category": "PREFERENCE", "title": "極簡", "content": "我喜歡極簡高級感", "origin": "USER_STATEMENT"}],
         "domain_signals": []}


def _route(user_text: str, **kw: Any):
    pc = PersonalContextStore(persist=False)
    router = PersonalWorldRouter(workspace_id=WORKSPACE, personal_context=pc, domain_signals=DomainSignalStore(persist=False),
                                 router=FakeRouter(_SELF), enabled=True, **kw)
    outcome = router.route(WorldRouterInput(workspace_id=WORKSPACE, thread_id="thr_1", run_id=RUN,
                                            user_text=user_text, assistant_text="好的，收到"))
    return outcome, pc.list_active(workspace_id=WORKSPACE)


def test_b1_flag_off_model_labelled_user_statement_is_candidate() -> None:
    # Owner decision 2: the model's USER_STATEMENT label keeps origin DECLARED but never confirms
    outcome, items = _route("我想把網站重做一次")  # not verbatim
    assert items[0].lifecycle == CANDIDATE_STATUS and items[0].origin == "DECLARED"
    assert not any(s.get("reason") == "user_statement_not_verbatim" for s in outcome.skipped)


def test_b1_flag_on_non_verbatim_statement_becomes_candidate() -> None:
    outcome, items = _route("我想把網站重做一次", require_verbatim_user_statement=True)
    assert items[0].lifecycle == CANDIDATE_STATUS and items[0].origin == "INFERRED"
    assert items[0].provenance == PersonalContextProvenance.FUTURE_INFERENCE_PROPOSAL.value
    assert [s["reason"] for s in outcome.skipped] == ["user_statement_not_verbatim"]


def test_b1_flag_on_verbatim_statement_is_declared_candidate() -> None:
    outcome, items = _route("老實說，我喜歡極簡、高級感的東西")  # same words, other punctuation
    assert items[0].lifecycle == CANDIDATE_STATUS
    outcome, items = _route("老實說，我喜歡極簡、高級感的東西", require_verbatim_user_statement=True)
    assert items[0].lifecycle == CANDIDATE_STATUS and items[0].origin == "DECLARED" and outcome.skipped == []
    assert items[0].title == "極簡" and items[0].metadata["quote_span"] == "我喜歡極簡、高級感"  # the person's words


def _route_items(items: list[dict[str, Any]], user_text: str, **kw: Any):
    pc = PersonalContextStore(persist=False)
    router = PersonalWorldRouter(workspace_id=WORKSPACE, personal_context=pc, domain_signals=DomainSignalStore(persist=False),
                                 router=FakeRouter({"self_items": items, "domain_signals": []}), enabled=True,
                                 require_verbatim_user_statement=True, **kw)
    outcome = router.route(WorldRouterInput(workspace_id=WORKSPACE, thread_id="thr_1", run_id=RUN,
                                            user_text=user_text, assistant_text="好的，收到"))
    return outcome, pc.list_active(workspace_id=WORKSPACE)


def _stmt(title: str, content: str, category: str = "PREFERENCE") -> dict[str, Any]:
    return {"category": category, "title": title, "content": content, "origin": "USER_STATEMENT"}


def test_b1_launder_one_char_content_with_sensitive_title_is_dropped() -> None:
    # self_launder_attack case 1: content "我" matches any text; the title carries the model's sensitive claim
    outcome, items = _route_items([_stmt("我有憂鬱症，正在服藥", "我")], "我今天想聊聊網站的設計方向")
    assert items == []
    assert [s["reason"] for s in outcome.skipped] == ["user_statement_not_verbatim", "inferred sensitive attribute refused"]


def test_b1_launder_common_word_content_is_not_verbatim_and_title_is_derived() -> None:
    # case 2: "設計" is in the text but two characters prove nothing; the model's title is not kept either
    outcome, items = _route_items([_stmt("我是資深設計師", "設計")], "我今天想聊聊網站的設計方向")
    assert items[0].lifecycle == CANDIDATE_STATUS and items[0].origin == "INFERRED"
    assert items[0].title == "設計" and "quote_span" not in items[0].metadata
    assert [s["reason"] for s in outcome.skipped] == ["user_statement_not_verbatim"]


def test_b1_launder_quotation_limitation_is_visible_in_quote_span() -> None:
    # case 3: substring matching cannot tell "my boss says he hates designers" from the person's own
    # view. The short content fails the length rule; the long one IS admitted DECLARED — and the
    # exact span is recorded so a reviewer (the Owner's decision, not this code's) can see the quote.
    text = "我老闆說他討厭設計師，但我不同意"
    _o, short = _route_items([_stmt("討厭設計師", "討厭設計師")], text)
    assert short[0].lifecycle == CANDIDATE_STATUS and short[0].origin == "INFERRED"
    _o, long = _route_items([_stmt("討厭設計師", "他討厭設計師，但我不同意")], text)
    assert long[0].lifecycle == CANDIDATE_STATUS and long[0].origin == "DECLARED"  # decision 2: a human decides
    assert long[0].metadata["quote_span"] == "他討厭設計師，但我不同意"


def test_b1_sensitive_verbatim_statement_is_declared_but_never_auto_confirmed() -> None:
    text = "我有憂鬱症，正在服藥，所以晚上效率比較低"
    outcome, items = _route_items([_stmt("健康狀況", "我有憂鬱症，正在服藥", category="CONSTRAINT")], text)
    assert items[0].origin == "DECLARED" and items[0].lifecycle == CANDIDATE_STATUS
    assert items[0].title == "我有憂鬱症，正在服藥"  # the model's title was not the person's words
    assert items[0].metadata["quote_span"] == "我有憂鬱症，正在服藥"
    assert [s["reason"] for s in outcome.skipped] == ["sensitive_user_statement_needs_confirmation"]
    # an inference-labelled sensitive item is still dropped even when its words appear in the text
    outcome, items = _route_items([{**_stmt("健康狀況", "我有憂鬱症，正在服藥", category="CONSTRAINT"),
                                     "origin": "ASSISTANT_INFERENCE"}], text)
    assert items == [] and outcome.skipped[-1]["reason"] == "inferred sensitive attribute refused"


def test_b1_short_multi_token_content_is_not_verbatim() -> None:
    # self_launder_attack_r3: whitespace tokens never substitute for MIN_QUOTE_CHARS
    outcome, items = _route_items([_stmt("I am", "I am")], "I am not a lawyer, just curious about contracts")
    assert items[0].lifecycle == CANDIDATE_STATUS and items[0].origin == "INFERRED"
    assert [s["reason"] for s in outcome.skipped] == ["user_statement_not_verbatim"]
    outcome, items = _route_items([_stmt("我 喜歡", "我 喜歡")], "我喜歡極簡高級感的東西")
    assert items[0].lifecycle == CANDIDATE_STATUS and items[0].origin == "INFERRED"
    assert "quote_span" not in items[0].metadata


def test_b1_flag_is_read_from_config(monkeypatch: pytest.MonkeyPatch) -> None:
    assert world_router_module.require_verbatim_user_statement_from_config() is False  # sandbox: no config
    monkeypatch.setattr(world_router_module, "load_sai_config", lambda: {"world": {"require_verbatim_user_statement": True}})
    assert world_router_module.require_verbatim_user_statement_from_config() is True
    _outcome, items = _route("我想把網站重做一次")
    assert items[0].lifecycle == CANDIDATE_STATUS


# =====================================================================
# Owner decision 2: model-extracted SELF is CANDIDATE until a human confirms
# =====================================================================


def _routed_store(user_text: str = "老實說，我喜歡極簡、高級感的東西") -> PersonalContextStore:
    pc = PersonalContextStore(persist=False)
    PersonalWorldRouter(workspace_id=WORKSPACE, personal_context=pc, domain_signals=DomainSignalStore(persist=False),
                        router=FakeRouter(_SELF), enabled=True).route(
        WorldRouterInput(workspace_id=WORKSPACE, thread_id="thr_1", run_id=RUN, user_text=user_text, assistant_text="好的"))
    return pc


def test_d2_candidate_self_stays_out_of_context_until_confirmed() -> None:
    pc = _routed_store()
    [item] = pc.list_active(workspace_id=WORKSPACE)
    assert select_relevant_context([item], request_text="極簡 高級感") == []
    confirmed = pc.confirm(item.id)
    assert confirmed.lifecycle == CONFIRMED_STATUS and confirmed.metadata["confirmed_by"] == "user"
    assert [i.id for i in select_relevant_context([confirmed], request_text="極簡 高級感")] == [item.id]


def test_d2_edit_and_reinforce_never_promote_a_candidate() -> None:
    pc = _routed_store()
    [item] = pc.list_active(workspace_id=WORKSPACE)
    edited = pc.update_supersede(item.id, content="我喜歡極簡、高級感的設計")
    assert edited.lifecycle == CANDIDATE_STATUS and edited.origin == "DECLARED"
    reinforced = pc.reinforce(edited.id, source_run_ids=["run_2"])
    assert reinforced.lifecycle == CANDIDATE_STATUS


def test_d2_legacy_auto_confirmed_row_is_labelled_not_rewritten(tmp_path: Path) -> None:
    legacy = {"id": "ctx_legacy", "workspace_id": WORKSPACE, "category": "PREFERENCE", "title": "極簡",
              "content": "我喜歡極簡高級感", "origin": "DECLARED", "created_at": "2026-09-01T00:00:00Z",
              "updated_at": "2026-09-01T00:00:00Z", "status": "active",
              "provenance": PersonalContextProvenance.EXPLICIT_USER_STATEMENT.value, "lifecycle": CONFIRMED_STATUS}
    manual = {**legacy, "id": "ctx_manual", "provenance": PersonalContextProvenance.MANUAL.value}
    path = tmp_path / "items.jsonl"
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in (legacy, manual)), encoding="utf-8")
    before = path.read_bytes()
    pc = PersonalContextStore(persist_dir=tmp_path)
    by_id = {i.id: i for i in pc.list_active(workspace_id=WORKSPACE)}
    assert by_id["ctx_legacy"].to_safe_dict()["legacy_auto_admitted"] is True
    assert by_id["ctx_manual"].to_safe_dict()["legacy_auto_admitted"] is False
    assert by_id["ctx_legacy"].lifecycle == CONFIRMED_STATUS  # preserved, not demoted
    assert path.read_bytes() == before  # loading and labelling wrote nothing
    # a human confirm records itself on the legacy row (the label clears); the original rows stay on disk
    confirmed = pc.confirm("ctx_legacy")
    assert confirmed.lifecycle == CONFIRMED_STATUS and confirmed.to_safe_dict()["legacy_auto_admitted"] is False
    assert path.read_bytes().startswith(before)
    assert pc.confirm("ctx_manual") is by_id["ctx_manual"]  # a hand-entered CONFIRMED row: still a no-op


def test_d2_reinforce_never_undoes_a_concurrent_human_decision() -> None:
    # verify_r4 D1: reinforce read a stale copy outside the lock and appended it after confirm()
    for _ in range(20):
        pc = _routed_store()
        [item] = pc.list_active(workspace_id=WORKSPACE)
        start = threading.Barrier(3)

        def reinforcer() -> None:
            start.wait()
            for _ in range(50):
                pc.reinforce(item.id, source_run_ids=["run_bg"])

        threads = [threading.Thread(target=reinforcer) for _ in range(2)]
        for t in threads:
            t.start()
        start.wait()
        pc.confirm(item.id)
        for t in threads:
            t.join()
        assert pc.get(item.id).lifecycle == CONFIRMED_STATUS and pc.get(item.id).metadata["confirmed_by"] == "user"


def test_d2_rejected_item_is_never_resurrected_or_confirmed() -> None:
    pc = _routed_store()
    [item] = pc.list_active(workspace_id=WORKSPACE)
    pc.reject(item.id, reason="not me")
    assert pc.reinforce(item.id, source_run_ids=["run_2"]).status == "archived"
    assert pc.confirm(item.id).lifecycle == "REJECTED"
    assert pc.list_active(workspace_id=WORKSPACE) == []


def test_d2_http_decisions_need_json_true_and_model_provenance_is_reserved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sai.runtime import server as server_module

    core, *_ = core_at(tmp_path)
    monkeypatch.setattr(server_module, "_CORE", core)
    status, body = http("POST", "/v1/context", {"category": "PREFERENCE", "title": "t", "content": "tea",
                                                 "provenance": PersonalContextProvenance.EXPLICIT_USER_STATEMENT.value})
    assert status == 400 and body["ok"] is False
    item = core.personal_context.create(category="PREFERENCE", title="t", content="極簡", origin="DECLARED",
                                        provenance=PersonalContextProvenance.EXPLICIT_USER_STATEMENT.value,
                                        workspace_id=core.workspace_id, lifecycle=CANDIDATE_STATUS)
    for falsy_string in ("false", "0", "no"):
        http("PATCH", f"/v1/context/{item.id}", {"confirm": falsy_string})
        http("PATCH", f"/v1/context/{item.id}", {"reject": falsy_string})
        assert core.personal_context.get(item.id).lifecycle == CANDIDATE_STATUS
    status, body = http("PATCH", f"/v1/context/{item.id}", {"confirm": True})
    assert status == 200 and body["item"]["lifecycle"] == CONFIRMED_STATUS


def test_d2_non_true_decision_is_not_an_empty_edit_and_edits_cannot_forge_confirmation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sai.runtime import server as server_module

    core, *_ = core_at(tmp_path)
    monkeypatch.setattr(server_module, "_CORE", core)
    legacy = core.personal_context.create(category="PREFERENCE", title="t", content="極簡", origin="DECLARED",
                                          provenance=PersonalContextProvenance.EXPLICIT_USER_STATEMENT.value,
                                          workspace_id=core.workspace_id, lifecycle=CONFIRMED_STATUS)
    assert legacy.legacy_auto_admitted
    status, _ = http("PATCH", f"/v1/context/{legacy.id}", {"confirm": "false"})
    assert status == 400 and [i.id for i in core.personal_context.list_active(workspace_id=core.workspace_id)] == [legacy.id]
    status, body = http("PATCH", f"/v1/context/{legacy.id}", {"metadata": {"confirmed_by": "user", "note": "x"}})
    assert status == 200 and body["item"]["legacy_auto_admitted"] is True and body["item"]["metadata"] == {"note": "x"}


def test_track_a_other_decision_flags_need_json_true(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from sai.runtime import server as server_module

    core, *_ = core_at(tmp_path)
    monkeypatch.setattr(server_module, "_CORE", core)
    status, body = http("PATCH", "/v1/world/placements/plc_missing", {"detach": "false"})
    assert status == 400 and "detach" in body["error"]


def test_track_a_provider_enabled_must_be_a_json_boolean(monkeypatch: pytest.MonkeyPatch) -> None:
    from sai.runtime import server as server_module
    from sai.runtime.core import SaiCore
    from tests.test_runtime_settings_002 import _router as settings_router

    router = settings_router(monkeypatch)
    core = SaiCore(router=router, prefer_mock=False, development_mode=True, growth_enabled=False)
    monkeypatch.setattr(server_module, "_CORE", core)
    before = dict(router.settings.get("qwen"))
    status, body = http("POST", "/v1/providers/qwen/settings", {"enabled": "false"})
    assert status == 400 and "boolean" in body["error"]
    assert router.settings.get("qwen") == before


# =====================================================================
# B2. growth.require_quote_for_activated_source (default OFF)
# =====================================================================

SOURCE_TEXT = "The speaker says: compound interest rewards patience over decades."


def _activated(tmp_path: Path, support: str):
    svc = service(tmp_path, proposal(concepts=[concept("Compound Interest", origin="SOURCE_GROUNDED", support=support)]))
    outcome = svc.from_activated_source(grant=TEST_GRANT, run_id="ing_run_1", text=SOURCE_TEXT, source_ref="youtube:abc123", title="talk")
    assert outcome.ok and len(outcome.created) == 1
    return outcome


def test_b2_flag_off_activated_source_stays_source_grounded(tmp_path: Path) -> None:
    assert growth_engine.require_quote_for_activated_source() is False
    outcome = _activated(tmp_path, support="")
    assert outcome.created[0].provenance["origin"] == "SOURCE_GROUNDED" and outcome.downgraded == []


def test_b2_flag_on_requires_a_verbatim_quote(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(growth_engine, "require_quote_for_activated_source", lambda: True)
    # SEMANTIC-EXTRACTION-002: a quote that is not in the segment is discarded,
    # not kept as an inference.
    missing = service(
        tmp_path / "a",
        proposal(concepts=[concept("Compound Interest", origin="SOURCE_GROUNDED", support="patience is a virtue")]),
    ).from_activated_source(grant=TEST_GRANT, run_id="ing_run_1", text=SOURCE_TEXT, source_ref="youtube:abc123", title="talk")
    assert missing.ok and missing.created == [] and missing.quotes_discarded == 1

    quoted = _activated(tmp_path / "b", support="rewards patience over decades")
    assert quoted.created[0].provenance["origin"] == "SOURCE_GROUNDED" and quoted.downgraded == []
    assert quoted.created[0].provenance["support"].startswith("M1 youtube:abc123: rewards patience")


def test_b2_flag_is_read_from_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(growth_engine, "load_sai_config", lambda: {"growth": {"require_quote_for_activated_source": True}})
    assert growth_engine.require_quote_for_activated_source() is True


def test_d2_read_time_label_is_never_written_to_disk(tmp_path: Path) -> None:
    # RC2 review D3: persistence used to_safe_dict(), which carries the read-time label
    pc = PersonalContextStore(persist_dir=tmp_path)
    item = pc.create(category="PREFERENCE", title="t", content="tea", workspace_id=WORKSPACE)
    pc.confirm(item.id)
    assert "legacy_auto_admitted" not in (tmp_path / "items.jsonl").read_text(encoding="utf-8")
    assert "legacy_auto_admitted" in pc.get(item.id).to_safe_dict()  # still in API output
