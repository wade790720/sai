"""MVP-004 — Outcome Capture -> Case Learning -> Pattern/Procedure Candidates.

Restart is simulated the same way MVP-001/002/003 and FOUNDATION-CORR-002 do:
drop the object graph, construct fresh stores pointed at the same directories.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from sai.core.event_bus import EventBus
from sai.runtime import learning
from sai.runtime.core import SaiCore
from sai.runtime.integrity import RunIntegrityStore
from sai.runtime.memory import MemoryRecord, MemoryStore
from sai.runtime.personal_context import DEFAULT_WORKSPACE_ID
from sai.runtime.schema import SaiRequest
from sai.runtime.stream import RuntimeEventPublisher, RuntimeEventStore
from sai.runtime.outcome import OutcomeStore


def _build_core(tmp_path: Path, *, workspace_id: str = DEFAULT_WORKSPACE_ID, prefer_mock: bool = True):
    dirs = {
        "events": tmp_path / "events",
        "integrity": tmp_path / "integrity",
        "memory": tmp_path / "memory",
        "outcomes": tmp_path / "outcomes",
    }
    store = RuntimeEventStore(persist=True, persist_dir=dirs["events"])
    integrity_store = RunIntegrityStore(persist=True, persist_dir=dirs["integrity"])
    pub = RuntimeEventPublisher(bus=EventBus(), store=store, persist=True, integrity_store=integrity_store)
    memory = MemoryStore(persist=True, persist_dir=dirs["memory"])
    outcomes = OutcomeStore(persist=True, persist_dir=dirs["outcomes"])
    core = SaiCore(
        prefer_mock=prefer_mock,
        development_mode=True,
        events=pub,
        persist_events=True,
        memory=memory,
        persist_memory=True,
        outcomes=outcomes,
        persist_outcomes=True,
        workspace_id=workspace_id,
    )
    return core, dirs


def _reload_core(dirs: dict, *, workspace_id: str = DEFAULT_WORKSPACE_ID, prefer_mock: bool = True) -> SaiCore:
    store = RuntimeEventStore(persist=True, persist_dir=dirs["events"])
    integrity_store = RunIntegrityStore(persist=True, persist_dir=dirs["integrity"])
    pub = RuntimeEventPublisher(bus=EventBus(), store=store, persist=True, integrity_store=integrity_store)
    memory = MemoryStore(persist=True, persist_dir=dirs["memory"])
    outcomes = OutcomeStore(persist=True, persist_dir=dirs["outcomes"])
    return SaiCore(
        prefer_mock=prefer_mock,
        development_mode=True,
        events=pub,
        persist_events=True,
        memory=memory,
        persist_memory=True,
        outcomes=outcomes,
        persist_outcomes=True,
        workspace_id=workspace_id,
    )


def _rewrite_events_keeping_sequences(events_dir: Path, run_id: str, keep_seqs: set[int]) -> None:
    jsonl_file = next(events_dir.glob("*.jsonl"))
    lines = jsonl_file.read_text(encoding="utf-8").splitlines()
    kept = []
    for line in lines:
        row = json.loads(line)
        if row["run_id"] == run_id and row["sequence"] not in keep_seqs:
            continue
        kept.append(line)
    jsonl_file.write_text("\n".join(kept) + ("\n" if kept else ""), encoding="utf-8")


def _outcome_run(core: SaiCore, text: str, outcome_type: str, feedback: str, *, capability: str | None = None):
    resp = core.handle(SaiRequest(input=text, capability=capability))
    result = core.record_outcome(resp.run_id, outcome_type=outcome_type, feedback=feedback)
    return resp.run_id, result


# 1/4/5/6/7. trusted outcome -> CASE created, persists, references run/outcome, no hidden prompt.
def test_trusted_outcome_creates_case_and_persists(tmp_path: Path):
    core, dirs = _build_core(tmp_path)
    resp = core.handle(SaiRequest(input="please redesign the whole ui at once"))
    run_id = resp.run_id

    result = core.record_outcome(
        run_id,
        outcome_type="REJECTED",
        feedback="The result changed too much at once.",
        user_confirmed=True,
    )
    assert result["learning_status"] == "CREATED"
    assert result["reason"] is None
    case_id = result["case_id"]
    assert case_id is not None

    reloaded = _reload_core(dirs)
    outcome = reloaded.get_outcome(run_id)
    assert outcome is not None  # 4. Outcome persists
    assert outcome["outcome_type"] == "REJECTED"
    assert outcome["feedback"] == "The result changed too much at once."

    case = reloaded.memory.get(case_id)
    assert case is not None  # 5. CASE persists
    assert case.kind == "CASE"
    assert case.status == "OBSERVED"

    assert case.metadata["run_id"] == run_id  # 6. references run/outcome
    assert case.metadata["outcome_id"] == outcome["id"]
    assert run_id in case.source_run_ids

    blob = json.dumps({"content": case.content, "metadata": case.metadata})
    assert "please redesign the whole ui at once" not in blob  # 7. no raw prompt / hidden CoT


# 2. incomplete history -> outcome stored, learning skipped.
def test_incomplete_history_skips_learning_but_stores_outcome(tmp_path: Path):
    core, dirs = _build_core(tmp_path)
    resp = core.handle(SaiRequest(input="hello"))
    run_id = resp.run_id
    all_seqs = {e.sequence for e in core.events.get_events_for_run(run_id)}
    middle = sorted(all_seqs)[len(all_seqs) // 2]
    _rewrite_events_keeping_sequences(dirs["events"], run_id, all_seqs - {middle})

    reloaded = _reload_core(dirs)
    result = reloaded.record_outcome(run_id, outcome_type="FAILURE", feedback="broke")
    assert result["learning_status"] == "SKIPPED"
    assert result["reason"] == "INCOMPLETE_RUNTIME_HISTORY"
    assert result["case_id"] is None
    assert result["pattern_id"] is None
    assert reloaded.get_outcome(run_id) is not None  # still stored
    cases = [c for c in reloaded.memory.list_by_kind("CASE") if run_id in c.source_run_ids]
    assert cases == []


# 3. unknown history (no manifest, no detectable gap) -> outcome stored, learning skipped.
def test_unknown_history_skips_learning_but_stores_outcome(tmp_path: Path):
    core, dirs = _build_core(tmp_path)
    resp = core.handle(SaiRequest(input="hello"))
    run_id = resp.run_id
    shutil.rmtree(dirs["integrity"])  # simulate: predates finalization, pure sequence stays contiguous

    reloaded = _reload_core(dirs)
    assert reloaded.events.history_integrity(run_id)["status"] == "UNKNOWN"

    result = reloaded.record_outcome(run_id, outcome_type="SUCCESS", feedback="fine")
    assert result["learning_status"] == "SKIPPED"
    assert result["reason"] == "UNTRUSTED_RUNTIME_HISTORY"
    assert reloaded.get_outcome(run_id) is not None
    cases = [c for c in reloaded.memory.list_by_kind("CASE") if run_id in c.source_run_ids]
    assert cases == []


# 9. one CASE alone does not produce a Pattern.
def test_one_case_alone_does_not_produce_pattern(tmp_path: Path):
    core, _ = _build_core(tmp_path)
    _, result = _outcome_run(
        core, "redo the whole ui", "REJECTED", "too much at once", capability="VISUAL_DESIGN"
    )
    assert result["pattern_id"] is None
    assert core.memory.list_by_kind("PATTERN") == []


# 8/10/11/12. repeated similar CASEs -> Pattern Candidate, evidence, bounded confidence, never auto-CONFIRMED.
def test_repeated_similar_cases_produce_pattern_candidate(tmp_path: Path):
    core, _ = _build_core(tmp_path)
    _, r1 = _outcome_run(
        core,
        "redo the whole ui layout",
        "REJECTED",
        "The UI redesign changed too much at once.",
        capability="VISUAL_DESIGN",
    )
    assert r1["pattern_id"] is None
    _, r2 = _outcome_run(
        core,
        "redesign the whole ui palette",
        "REJECTED",
        "Another broad UI redesign was rejected.",
        capability="VISUAL_DESIGN",
    )
    assert r2["pattern_id"] is not None

    patterns = core.memory.list_by_kind("PATTERN")
    assert len(patterns) == 1
    pattern = patterns[0]
    assert pattern.status == "CANDIDATE"  # 12. never auto-CONFIRMED
    evidence = pattern.metadata["evidence_case_ids"]
    assert set(evidence) == {r1["case_id"], r2["case_id"]}  # 10. evidence_case_ids present
    assert 0.0 < pattern.metadata["confidence"] <= 0.8  # 11. bounded, explainable confidence
    assert pattern.metadata["confidence"] == 0.55  # 2 cases -> documented MVP threshold value


# 13. workspace isolation for learning.
def test_pattern_and_learning_respect_workspace_isolation(tmp_path: Path):
    core_a, dirs = _build_core(tmp_path, workspace_id="workspace.A")
    _outcome_run(core_a, "redo whole ui", "REJECTED", "UI redesign rejected", capability="VISUAL_DESIGN")
    _outcome_run(core_a, "redo whole ui again", "REJECTED", "Another UI redesign rejected", capability="VISUAL_DESIGN")
    assert len(core_a.memory.list_by_kind("PATTERN", workspace_id="workspace.A")) == 1

    core_b = _reload_core(dirs, workspace_id="workspace.B")
    assert core_b.memory.list_by_kind("CASE", workspace_id="workspace.B") == []
    assert core_b.memory.list_by_kind("PATTERN", workspace_id="workspace.B") == []
    assert core_b.memory.count() == 3  # loaded (2 CASE + 1 PATTERN) but all scoped to workspace.A

    items = learning.retrieve_learned_experience(
        request_text="ui redesign", workspace_id="workspace.B", memory=core_b.memory
    )
    assert items == []


# 14. Procedure Candidate only via explicit/minimal safe seam.
def test_procedure_candidate_requires_explicit_seam(tmp_path: Path):
    core, _ = _build_core(tmp_path)
    _, r1 = _outcome_run(
        core, "ship the change", "ACCEPTED", "Incremental refinement accepted.", capability="VISUAL_DESIGN"
    )
    assert core.memory.list_by_kind("PROCEDURE") == []  # never automatic

    item = core.create_procedure_candidate(
        title="Reference -> Confirm -> Local test -> Expand",
        content="Curated successful workflow observed across accepted cases.",
        evidence_case_ids=[r1["case_id"]],
    )
    assert item["kind"] == "PROCEDURE"
    assert item["status"] == "CANDIDATE"
    assert item["metadata"]["evidence_case_ids"] == [r1["case_id"]]

    with pytest.raises(ValueError):
        core.create_procedure_candidate(title="x", content="y", evidence_case_ids=["mem_nonexistent"])
    with pytest.raises(ValueError):
        core.create_procedure_candidate(title="x", content="y", evidence_case_ids=[])


# 15. learned memory retrieval is bounded (count + char budget).
def test_retrieve_learned_experience_is_bounded(tmp_path: Path):
    memory = MemoryStore(persist=False)
    for i in range(10):
        memory.append(
            MemoryRecord(
                kind="CASE",
                workspace_id=DEFAULT_WORKSPACE_ID,
                title=f"visual design case {i}",
                content="ui redesign rejected too much at once " * 5,
                status="OBSERVED",
            )
        )
    items = learning.retrieve_learned_experience(
        request_text="ui redesign", workspace_id=DEFAULT_WORKSPACE_ID, memory=memory
    )
    assert len(items) <= learning.DEFAULT_MAX_CASES
    total_chars = sum(len(i.title) + len(i.excerpt) for i in items)
    assert total_chars <= learning.DEFAULT_CHAR_BUDGET


# 16/17/18. ContextAssembler keeps Learned Experience separate; RuntimeEvent + run_summary carry refs only.
def test_context_assembler_and_runtime_trace_expose_memory_refs_only(tmp_path: Path):
    core, _ = _build_core(tmp_path)
    _outcome_run(
        core,
        "redo the whole ui layout",
        "REJECTED",
        "The UI redesign changed too much at once.",
        capability="VISUAL_DESIGN",
    )
    _outcome_run(
        core,
        "redesign the whole ui palette",
        "REJECTED",
        "Another broad UI redesign was rejected.",
        capability="VISUAL_DESIGN",
    )

    assembled = core.assembler.assemble(SaiRequest(input="how should I change the ui next"), core.session)
    assert assembled.memory_used  # 16/17: bounded refs only
    for ref in assembled.memory_used:
        assert set(ref.keys()) == {"id", "kind", "status"}
    assert "Learned Experience" in assembled.prompt

    resp = core.handle(SaiRequest(input="how should I change the ui next time"))
    events = core.get_events_for_run(resp.run_id)
    assembled_event = next(e for e in events if e["event_type"] == "core.context.assembled")
    memory_used = assembled_event["safe_metadata"]["memory_used"]
    assert memory_used
    for ref in memory_used:
        assert set(ref.keys()) == {"id", "kind", "status"}
    blob = json.dumps(assembled_event)
    assert "too much at once" not in blob  # 17. no full memory body in RuntimeEvent

    summary = core.run_summary(resp.run_id)  # 18. run_summary exposes memory_used
    assert summary["memory_used"] == memory_used


# 19. rejected pattern is never retrieved.
def test_rejected_pattern_not_retrieved(tmp_path: Path):
    core, _ = _build_core(tmp_path)
    _outcome_run(
        core,
        "redo the whole ui layout",
        "REJECTED",
        "The UI redesign changed too much at once.",
        capability="VISUAL_DESIGN",
    )
    _, r2 = _outcome_run(
        core,
        "redesign the whole ui palette",
        "REJECTED",
        "Another broad UI redesign was rejected.",
        capability="VISUAL_DESIGN",
    )
    pattern_id = r2["pattern_id"]
    assert pattern_id is not None

    core.confirm_memory(pattern_id, "REJECTED")
    items = learning.retrieve_learned_experience(
        request_text="ui redesign", workspace_id=core.workspace_id, memory=core.memory
    )
    assert all(i.id != pattern_id for i in items)


# 20. confirmed/candidate confirm-or-reject seam semantics.
def test_confirm_and_reject_seam_semantics(tmp_path: Path):
    core, _ = _build_core(tmp_path)
    _outcome_run(
        core,
        "redo the whole ui layout",
        "REJECTED",
        "The UI redesign changed too much at once.",
        capability="VISUAL_DESIGN",
    )
    _, r2 = _outcome_run(
        core,
        "redesign the whole ui palette",
        "REJECTED",
        "Another broad UI redesign was rejected.",
        capability="VISUAL_DESIGN",
    )
    pattern_id = r2["pattern_id"]

    confirmed = core.confirm_memory(pattern_id, "confirmed")
    assert confirmed["status"] == "CONFIRMED"

    with pytest.raises(ValueError):  # CASE can never be confirmed/rejected
        core.confirm_memory(r2["case_id"], "CONFIRMED")
    with pytest.raises(ValueError):  # only CONFIRMED/REJECTED are valid targets
        core.confirm_memory(pattern_id, "MAYBE")
    with pytest.raises(KeyError):
        core.confirm_memory("mem_doesnotexist", "CONFIRMED")


# 21. restart restores Outcome + CASE + PATTERN, retrievable by a future request.
def test_restart_restores_outcome_case_and_pattern(tmp_path: Path):
    core, dirs = _build_core(tmp_path)
    _, r1 = _outcome_run(
        core,
        "redo the whole ui layout",
        "REJECTED",
        "The UI redesign changed too much at once.",
        capability="VISUAL_DESIGN",
    )
    run_id2, r2 = _outcome_run(
        core,
        "redesign the whole ui palette",
        "REJECTED",
        "Another broad UI redesign was rejected.",
        capability="VISUAL_DESIGN",
    )

    reloaded = _reload_core(dirs)
    assert reloaded.get_outcome(run_id2) is not None
    assert reloaded.memory.get(r1["case_id"]) is not None
    assert reloaded.memory.get(r2["case_id"]) is not None
    pattern = reloaded.memory.get(r2["pattern_id"])
    assert pattern is not None and pattern.kind == "PATTERN"

    items = learning.retrieve_learned_experience(
        request_text="ui redesign", workspace_id=reloaded.workspace_id, memory=reloaded.memory
    )
    assert any(i.id == pattern.id for i in items)


# Acceptance A — single Outcome creates one CASE, no Pattern yet.
def test_acceptance_scenario_a_single_case(tmp_path: Path):
    core, _ = _build_core(tmp_path)
    resp = core.handle(SaiRequest(input="please do a full redesign"))
    result = core.record_outcome(
        resp.run_id, outcome_type="REJECTED", feedback="The result changed too much at once."
    )
    assert result["learning_status"] == "CREATED"
    assert result["case_id"] is not None
    assert result["pattern_id"] is None


# Acceptance B — repeated similar CASEs produce a Pattern Candidate; an unrelated
# ACCEPTED case does not join that group (different outcome direction).
def test_acceptance_scenario_b_repeated_cases_produce_pattern(tmp_path: Path):
    core, _ = _build_core(tmp_path)
    _outcome_run(
        core, "broad ui redesign v1", "REJECTED", "Broad redesign rejected.", capability="VISUAL_DESIGN"
    )
    _, r2 = _outcome_run(
        core, "broad ui redesign v2", "REJECTED", "Broad redesign rejected again.", capability="VISUAL_DESIGN"
    )
    _, r3 = _outcome_run(
        core, "incremental ui tweak", "ACCEPTED", "Incremental refinement accepted.", capability="VISUAL_DESIGN"
    )
    assert r2["pattern_id"] is not None
    assert r3["pattern_id"] is None  # ACCEPTED does not join the REJECTED group

    pattern = core.memory.get(r2["pattern_id"])
    assert pattern.status == "CANDIDATE"
    assert len(pattern.metadata["evidence_case_ids"]) == 2


# Acceptance C — future request retrieves the Pattern as Learned Experience.
def test_acceptance_scenario_c_future_use_reflects_pattern(tmp_path: Path):
    core, _ = _build_core(tmp_path)
    _outcome_run(
        core,
        "redo the whole ui layout",
        "REJECTED",
        "The UI redesign changed too much at once, prefer incremental changes.",
        capability="VISUAL_DESIGN",
    )
    _, r2 = _outcome_run(
        core,
        "redesign the whole ui palette",
        "REJECTED",
        "Another broad UI redesign was rejected in favor of incremental refinement.",
        capability="VISUAL_DESIGN",
    )
    assert r2["pattern_id"] is not None

    resp = core.handle(SaiRequest(input="我應該怎麼修改下一版介面？"))
    summary = core.run_summary(resp.run_id)
    assert summary["memory_used"]
    assert any(ref["kind"] == "PATTERN" for ref in summary["memory_used"])


# Trust gate acceptance — untrusted history never produces automatic learning.
def test_trust_gate_acceptance_untrusted_history_never_learns(tmp_path: Path):
    core, dirs = _build_core(tmp_path)
    resp = core.handle(SaiRequest(input="hello"))
    run_id = resp.run_id
    all_seqs = {e.sequence for e in core.events.get_events_for_run(run_id)}
    _rewrite_events_keeping_sequences(dirs["events"], run_id, all_seqs - {2})

    reloaded = _reload_core(dirs)
    result = reloaded.record_outcome(run_id, outcome_type="SUCCESS", feedback="looked fine")
    assert result["learning_status"] == "SKIPPED"
    assert result["reason"] in {"INCOMPLETE_RUNTIME_HISTORY", "UNTRUSTED_RUNTIME_HISTORY"}
    assert reloaded.memory.count() == 0
