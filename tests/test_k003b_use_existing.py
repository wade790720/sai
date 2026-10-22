"""K-003B narrow repair (SAI-MVP-A-KNOWLEDGE-CLOSEOUT-001 Task B).

sai.cognition.growth_engine: a `use_existing` that names no usable Concept of
this Workspace is rejected with a reason, instead of being silently counted as
reuse. A real Concept is still reused, by Candidate store id or `concept.*` id.
test_living_003 test_am / test_ao keep their own contracts.

Synthetic data only, in the per-test SAI_ROOT sandbox (tests/conftest.py).
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import pytest

from sai.cognition.candidates import KnowledgeCandidateStore, reject_candidate
from sai.cognition.capabilities import CognitivePlane
from sai.cognition.growth import GrowthEventStore
from sai.cognition.growth_engine import KnowledgeGrowthEngine
from sai.cognition.universe import UniverseRef
from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
from tests.test_living_003 import FakeRouter, concept, conversation, proposal
from tests.test_living_004r1 import build_workspace

OTHER = "workspace.other"


def _engine(tmp_path: Path, payload, store: KnowledgeCandidateStore, *,
            knowledge: Optional[WorkspaceKnowledgeStore] = None, ref: Optional[UniverseRef] = None):
    plane = CognitivePlane(
        ref or UniverseRef.default(),
        candidates=store,
        growth=GrowthEventStore(persist=True, persist_dir=tmp_path / "g"),
        knowledge=knowledge,
        run_id="run_test",
    )
    return KnowledgeGrowthEngine(plane, router=FakeRouter(payload))


def _store(tmp_path: Path) -> KnowledgeCandidateStore:
    return KnowledgeCandidateStore(persist=True, persist_dir=tmp_path / "c")


def _seed(tmp_path: Path, store: KnowledgeCandidateStore, name: str, *, ref: Optional[UniverseRef] = None):
    [cand] = _engine(tmp_path, proposal(concepts=[concept(name)]), store, ref=ref).grow(conversation()).created
    return cand


def _reuse(name: str, ref: str, *, relate_to: Optional[str] = None):
    rel = [{"source": name, "target": relate_to, "origin": "USER_STATEMENT", "rationale": "x"}] if relate_to else []
    return proposal(concepts=[concept(name, use_existing=ref)], relations=rel)


def _reasons(outcome) -> list[str]:
    return [r["reason"] for r in outcome.rejected]


@pytest.mark.parametrize("ref", ["concept.invented_by_model", "cand_doesnotexist"])
def test_b1_unknown_use_existing_is_rejected_with_a_reason(tmp_path: Path, ref: str) -> None:
    """Old: silently skipped — not created, not rejected (a false 'reused')."""
    outcome = _engine(tmp_path, _reuse("Loss Aversion", ref), _store(tmp_path)).grow(conversation())
    assert outcome.delta.concepts_added == 0
    assert _reasons(outcome) == ["use_existing_not_found"]
    assert outcome.rejected[0]["ref"] == ref and outcome.rejected[0]["kind"] == "concept"


@pytest.mark.parametrize("use_payload_id", [True, False])
def test_b2_a_real_concept_is_reused_by_store_id_or_concept_id(tmp_path: Path, use_payload_id: bool) -> None:
    store = _store(tmp_path)
    cand = _seed(tmp_path, store, "Loss Aversion")
    other = _seed(tmp_path, store, "Scarcity")
    ref = cand.payload["id"] if use_payload_id else cand.id
    assert ref.startswith("concept.") == use_payload_id  # the two id spaces are distinct
    outcome = _engine(tmp_path, _reuse("Loss Aversion", ref, relate_to=other.id), store).grow(conversation())
    assert outcome.delta.concepts_added == 0 and outcome.rejected == []
    assert outcome.delta.relations_added == 1, "the name resolved to the reused Concept"


def test_b3_a_non_concept_id_is_not_a_concept(tmp_path: Path) -> None:
    store = _store(tmp_path)
    a, b = _seed(tmp_path, store, "Loss Aversion"), _seed(tmp_path, store, "Scarcity")
    [relation] = _engine(tmp_path, proposal(relations=[
        {"source": a.id, "target": b.id, "origin": "USER_STATEMENT", "rationale": "x"}]), store).grow(
        conversation()).created
    for ref in (relation.id, relation.payload["id"]):
        outcome = _engine(tmp_path, _reuse("Loss Aversion", ref), store).grow(conversation())
        assert _reasons(outcome) == ["use_existing_not_a_concept"], ref


def test_b4_a_rejected_concept_is_not_reusable(tmp_path: Path) -> None:
    store = _store(tmp_path)
    cand = _seed(tmp_path, store, "Loss Aversion")
    reject_candidate(store, cand.id, rejected_by="owner")
    for ref in (cand.id, cand.payload["id"]):
        outcome = _engine(tmp_path, _reuse("Loss Aversion", ref), store).grow(conversation())
        assert _reasons(outcome) == ["use_existing_rejected"], ref


def test_b5_a_concept_of_another_workspace_is_not_found(tmp_path: Path) -> None:
    store = _store(tmp_path)
    cand = _seed(tmp_path, store, "Loss Aversion", ref=UniverseRef.for_workspace(OTHER))
    for ref in (cand.id, cand.payload["id"]):
        outcome = _engine(tmp_path, _reuse("Loss Aversion", ref), store).grow(conversation())
        assert _reasons(outcome) == ["use_existing_not_found"], ref


def test_b6_an_activated_bundle_concept_is_reusable_but_its_source_is_not(tmp_path: Path) -> None:
    knowledge = WorkspaceKnowledgeStore(persist_dir=build_workspace(tmp_path / "ws"))
    store = _store(tmp_path)
    ok = _engine(tmp_path, _reuse("Cash Flow", "concept.cash_flow"), store, knowledge=knowledge).grow(conversation())
    assert ok.rejected == [] and ok.delta.concepts_added == 0
    bad = _engine(tmp_path, _reuse("Cash", "source.cash"), store, knowledge=knowledge).grow(conversation())
    assert _reasons(bad) == ["use_existing_not_a_concept"]


def test_b7_a_relation_naming_a_rejected_reuse_is_refused_not_created(tmp_path: Path) -> None:
    """F7: the name of a rejected use_existing never resolves, so a relation that
    names it is refused as dangling (before K-003B it pointed at the invented id)."""
    store = _store(tmp_path)
    other = _seed(tmp_path, store, "Scarcity")
    outcome = _engine(tmp_path, _reuse("Loss Aversion", "concept.invented", relate_to=other.id),
                      store).grow(conversation())
    assert outcome.delta.relations_added == 0
    assert [r["kind"] for r in outcome.rejected] == ["concept", "relation"]
    assert outcome.rejected[0]["reason"] == "use_existing_not_found"
