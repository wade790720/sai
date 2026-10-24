"""MVP-005 — Self Review -> evidence-based Adjustment Proposal.

Restart is simulated the same way MVP-001..004 do: drop the object graph,
construct fresh stores pointed at the same directories.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from sai.core.event_bus import EventBus
from sai.runtime.core import SaiCore
from sai.runtime.integrity import RunIntegrityStore
from sai.runtime.memory import MemoryStore
from sai.runtime.outcome import OutcomeStore
from sai.runtime.personal_context import DEFAULT_WORKSPACE_ID
from sai.runtime.proposal import ProposalStore
from sai.runtime.review import SelfReviewStore
from sai.runtime.schema import SaiRequest
from sai.runtime.stream import RuntimeEventPublisher, RuntimeEventStore

_REPO_ROOT = Path(__file__).resolve().parent.parent


def _build_core(tmp_path: Path, *, workspace_id: str = DEFAULT_WORKSPACE_ID, prefer_mock: bool = True):
    dirs = {
        "events": tmp_path / "events",
        "integrity": tmp_path / "integrity",
        "memory": tmp_path / "memory",
        "outcomes": tmp_path / "outcomes",
        "reviews": tmp_path / "reviews",
        "proposals": tmp_path / "proposals",
    }
    store = RuntimeEventStore(persist=True, persist_dir=dirs["events"])
    integrity_store = RunIntegrityStore(persist=True, persist_dir=dirs["integrity"])
    pub = RuntimeEventPublisher(bus=EventBus(), store=store, persist=True, integrity_store=integrity_store)
    core = SaiCore(
        prefer_mock=prefer_mock,
        development_mode=True,
        events=pub,
        persist_events=True,
        memory=MemoryStore(persist=True, persist_dir=dirs["memory"]),
        persist_memory=True,
        outcomes=OutcomeStore(persist=True, persist_dir=dirs["outcomes"]),
        persist_outcomes=True,
        reviews=SelfReviewStore(persist=True, persist_dir=dirs["reviews"]),
        persist_reviews=True,
        proposals=ProposalStore(persist=True, persist_dir=dirs["proposals"]),
        persist_proposals=True,
        workspace_id=workspace_id,
    )
    return core, dirs


def _reload_core(dirs: dict, *, workspace_id: str = DEFAULT_WORKSPACE_ID, prefer_mock: bool = True) -> SaiCore:
    store = RuntimeEventStore(persist=True, persist_dir=dirs["events"])
    integrity_store = RunIntegrityStore(persist=True, persist_dir=dirs["integrity"])
    pub = RuntimeEventPublisher(bus=EventBus(), store=store, persist=True, integrity_store=integrity_store)
    return SaiCore(
        prefer_mock=prefer_mock,
        development_mode=True,
        events=pub,
        persist_events=True,
        memory=MemoryStore(persist=True, persist_dir=dirs["memory"]),
        persist_memory=True,
        outcomes=OutcomeStore(persist=True, persist_dir=dirs["outcomes"]),
        persist_outcomes=True,
        reviews=SelfReviewStore(persist=True, persist_dir=dirs["reviews"]),
        persist_reviews=True,
        proposals=ProposalStore(persist=True, persist_dir=dirs["proposals"]),
        persist_proposals=True,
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


def _outcome_run(
    core: SaiCore,
    text: str,
    outcome_type: str,
    feedback: str,
    *,
    capability: str | None = None,
    user_confirmed: bool = False,
):
    resp = core.handle(SaiRequest(input=text, capability=capability))
    result = core.record_outcome(
        resp.run_id, outcome_type=outcome_type, feedback=feedback, user_confirmed=user_confirmed
    )
    return resp.run_id, result


def _two_repeated_rejections(core: SaiCore):
    r1, _ = _outcome_run(
        core, "redo the whole ui layout", "REJECTED", "The UI redesign changed too much at once.",
        capability="VISUAL_DESIGN",
    )
    r2, _ = _outcome_run(
        core, "redesign the whole ui palette", "REJECTED", "Another broad UI redesign was rejected.",
        capability="VISUAL_DESIGN",
    )
    return r1, r2


# 1. trusted evidence creates SelfReview.
def test_trusted_evidence_creates_self_review(tmp_path: Path):
    core, _ = _build_core(tmp_path)
    run_id, _ = _outcome_run(core, "do a task", "SUCCESS", "")
    result = core.run_self_review(source_run_ids=[run_id])
    assert result["review"]["source_run_ids"] == [run_id]
    assert result["review"]["review_status"] in {"COMPLETED", "INSUFFICIENT_EVIDENCE"}


# 2/19. untrusted-only evidence skips review; trust gate enforced per run.
def test_untrusted_only_evidence_skips_review(tmp_path: Path):
    core, dirs = _build_core(tmp_path)
    resp = core.handle(SaiRequest(input="hello"))
    run_id = resp.run_id
    all_seqs = {e.sequence for e in core.events.get_events_for_run(run_id)}
    middle = sorted(all_seqs)[len(all_seqs) // 2]
    _rewrite_events_keeping_sequences(dirs["events"], run_id, all_seqs - {middle})

    reloaded = _reload_core(dirs)
    result = reloaded.run_self_review(source_run_ids=[run_id])
    assert result["review"]["review_status"] == "SKIPPED"
    assert result["proposal"] is None


def test_mixed_trust_only_trustworthy_runs_contribute(tmp_path: Path):
    core, dirs = _build_core(tmp_path)
    r1, _ = _outcome_run(
        core, "redo the whole ui layout", "REJECTED", "too much at once", capability="VISUAL_DESIGN"
    )
    resp2 = core.handle(SaiRequest(input="redo the whole ui again", capability="VISUAL_DESIGN"))
    r2 = resp2.run_id
    core.record_outcome(r2, outcome_type="REJECTED", feedback="still too broad")
    all_seqs = {e.sequence for e in core.events.get_events_for_run(r2)}
    middle = sorted(all_seqs)[len(all_seqs) // 2]
    _rewrite_events_keeping_sequences(dirs["events"], r2, all_seqs - {middle})

    reloaded = _reload_core(dirs)
    result = reloaded.run_self_review(source_run_ids=[r1, r2])
    assert result["review"]["source_run_ids"] == [r1]  # r2 excluded — its history is untrustworthy
    assert result["proposal"] is None  # a lone non-explicit REJECTED case is not enough evidence


# 3/6/7. repeated rejected cases generate a PROPOSED, requires_approval proposal.
def test_repeated_rejected_cases_generate_proposal(tmp_path: Path):
    core, _ = _build_core(tmp_path)
    r1, r2 = _two_repeated_rejections(core)
    result = core.run_self_review(source_run_ids=[r1, r2])
    assert result["review"]["review_status"] == "COMPLETED"
    assert result["review"]["review_type"] == "REPEATED_FAILURE"
    proposal = result["proposal"]
    assert proposal is not None
    assert proposal["status"] == "PROPOSED"
    assert proposal["requires_approval"] is True
    assert proposal["target_scope"] == "WORKFLOW"


# 4. a single, non-explicit, weak case does not automatically propose.
def test_single_weak_ambiguous_case_does_not_propose(tmp_path: Path):
    core, _ = _build_core(tmp_path)
    r1, _ = _outcome_run(core, "do a task", "REJECTED", "", user_confirmed=False)
    result = core.run_self_review(source_run_ids=[r1])
    assert result["proposal"] is None
    assert result["review"]["review_status"] == "INSUFFICIENT_EVIDENCE"


# 5. explicit user correction alone may generate a proposal.
def test_explicit_user_correction_generates_proposal(tmp_path: Path):
    core, _ = _build_core(tmp_path)
    r1, _ = _outcome_run(
        core, "redo the whole ui", "REJECTED", "不要再大改 UI", capability="VISUAL_DESIGN", user_confirmed=True
    )
    result = core.run_self_review(source_run_ids=[r1])
    assert result["review"]["review_status"] == "COMPLETED"
    proposal = result["proposal"]
    assert proposal is not None
    assert proposal["confidence"] == 0.60  # MVP-005 §9: single explicit correction


# 8/9/10/11. proposal generation never mutates config, source, Personal Context, or Knowledge.
def test_proposal_generation_never_mutates_config_source_context_or_knowledge(tmp_path: Path):
    core, _ = _build_core(tmp_path)
    config_path = _REPO_ROOT / "config" / "sai.yaml"
    source_path = _REPO_ROOT / "sai" / "runtime" / "self_review.py"
    before_config_mtime = config_path.stat().st_mtime
    before_source_hash = hashlib.sha256(source_path.read_bytes()).hexdigest()
    before_pc = [i.to_safe_dict() for i in core.personal_context.list_active()]
    before_knowledge = [s.id for s in core.knowledge.list_sources()]

    r1, r2 = _two_repeated_rejections(core)
    result = core.run_self_review(source_run_ids=[r1, r2])
    assert result["proposal"] is not None

    assert config_path.stat().st_mtime == before_config_mtime  # 8. config untouched
    assert hashlib.sha256(source_path.read_bytes()).hexdigest() == before_source_hash  # 9. source untouched
    assert [i.to_safe_dict() for i in core.personal_context.list_active()] == before_pc  # 10.
    assert [s.id for s in core.knowledge.list_sources()] == before_knowledge  # 11.


# 12. APPROVED records status only — no execution side effects.
def test_approved_records_status_only(tmp_path: Path):
    core, _ = _build_core(tmp_path)
    r1, r2 = _two_repeated_rejections(core)
    result = core.run_self_review(source_run_ids=[r1, r2])
    proposal_id = result["proposal"]["id"]

    config_path = _REPO_ROOT / "config" / "sai.yaml"
    before_mtime = config_path.stat().st_mtime
    before_pc = [i.to_safe_dict() for i in core.personal_context.list_active()]
    before_prefer_mock = core.prefer_mock

    approved = core.update_proposal_status(proposal_id, "approved")
    assert approved["status"] == "APPROVED"

    assert config_path.stat().st_mtime == before_mtime
    assert [i.to_safe_dict() for i in core.personal_context.list_active()] == before_pc
    assert core.prefer_mock == before_prefer_mock  # no ModelRouter/provider mutation


# 13. APPLIED cannot be set through the MVP-005 endpoint.
def test_applied_cannot_be_set_through_mvp_endpoint(tmp_path: Path):
    core, _ = _build_core(tmp_path)
    r1, r2 = _two_repeated_rejections(core)
    result = core.run_self_review(source_run_ids=[r1, r2])
    proposal_id = result["proposal"]["id"]

    with pytest.raises(ValueError):
        core.update_proposal_status(proposal_id, "APPLIED")
    assert core.get_proposal(proposal_id)["status"] == "PROPOSED"  # unchanged


# 14. a REJECTED proposal persists.
def test_rejected_proposal_persists(tmp_path: Path):
    core, dirs = _build_core(tmp_path)
    r1, r2 = _two_repeated_rejections(core)
    result = core.run_self_review(source_run_ids=[r1, r2])
    proposal_id = result["proposal"]["id"]
    core.update_proposal_status(proposal_id, "REJECTED")

    reloaded = _reload_core(dirs)
    proposal = reloaded.get_proposal(proposal_id)
    assert proposal["status"] == "REJECTED"


# 15. workspace isolation.
def test_workspace_isolation_for_reviews_and_proposals(tmp_path: Path):
    core_a, dirs = _build_core(tmp_path, workspace_id="workspace.A")
    r1, r2 = _two_repeated_rejections(core_a)
    result = core_a.run_self_review(source_run_ids=[r1, r2])
    assert result["proposal"] is not None

    core_b = _reload_core(dirs, workspace_id="workspace.B")
    assert core_b.list_proposals() == []
    assert core_b.reviews.list_recent(workspace_id="workspace.B") == []


# 16/17. duplicate proposal suppression, evidence refs merged/preserved.
def test_duplicate_proposal_suppression_and_evidence_merge(tmp_path: Path):
    core, _ = _build_core(tmp_path)
    r1, r2 = _two_repeated_rejections(core)
    result1 = core.run_self_review(source_run_ids=[r1, r2])
    proposal_id_1 = result1["proposal"]["id"]
    review_id_1 = result1["review"]["id"]

    r3, _ = _outcome_run(
        core, "redesign ui again a third time", "REJECTED", "again too broad", capability="VISUAL_DESIGN"
    )
    result2 = core.run_self_review(source_run_ids=[r1, r2, r3])
    proposal_id_2 = result2["proposal"]["id"]

    assert proposal_id_1 == proposal_id_2  # merged, not a new duplicate
    proposals = core.list_proposals(status="PROPOSED")
    assert len(proposals) == 1
    assert set(proposals[0]["source_run_ids"]) == {r1, r2, r3}
    # review_ids is internal metadata (PROPOSAL-ZH-TW-001 allow-list): read it from the store
    stored = core.proposals.get(proposals[0]["id"]).metadata
    assert review_id_1 in stored["review_ids"]
    assert result2["review"]["id"] in stored["review_ids"]


def test_evidence_refs_preserved_on_proposal(tmp_path: Path):
    core, _ = _build_core(tmp_path)
    r1, o1 = _outcome_run(
        core, "redo the whole ui layout", "REJECTED", "The UI redesign changed too much at once.",
        capability="VISUAL_DESIGN",
    )
    r2, o2 = _outcome_run(
        core, "redesign the whole ui palette", "REJECTED", "Another broad UI redesign was rejected.",
        capability="VISUAL_DESIGN",
    )
    result = core.run_self_review(source_run_ids=[r1, r2])
    proposal = result["proposal"]
    assert proposal["source_review_id"] == result["review"]["id"]
    assert set(proposal["source_run_ids"]) == {r1, r2}
    assert set(proposal["evidence"]["run_ids"]) == {r1, r2}
    assert set(proposal["evidence"]["outcome_ids"]) == {o1["outcome"]["id"], o2["outcome"]["id"]}


# 18. review/proposal restart persistence.
def test_review_and_proposal_restart_persistence(tmp_path: Path):
    core, dirs = _build_core(tmp_path)
    r1, r2 = _two_repeated_rejections(core)
    result = core.run_self_review(source_run_ids=[r1, r2])
    review_id = result["review"]["id"]
    proposal_id = result["proposal"]["id"]
    core.update_proposal_status(proposal_id, "APPROVED")

    reloaded = _reload_core(dirs)
    review = reloaded.get_review(review_id)
    assert review is not None
    assert set(review["source_run_ids"]) == {r1, r2}

    proposal = reloaded.get_proposal(proposal_id)
    assert proposal is not None
    assert proposal["status"] == "APPROVED"
    assert set(proposal["source_run_ids"]) == {r1, r2}


# 24. status exposes counts only, never evidence content.
def test_status_exposes_counts_only(tmp_path: Path):
    core, _ = _build_core(tmp_path)
    r1, r2 = _two_repeated_rejections(core)
    core.run_self_review(source_run_ids=[r1, r2])

    status = core.safe_status()
    assert status["self_reviews"]["total"] >= 1
    assert status["adjustment_proposals"]["proposed"] >= 1
    blob = json.dumps(status)
    assert "too much at once" not in blob
