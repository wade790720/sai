"""WORLD-001C — Knowledge Placement & Personal World Graph Projection.

PLACEMENT != TRUTH. Many-to-many. Unassigned is valid. A DomainCandidate is
never silently equated with a static Galaxy — KnowledgeCandidate.galaxy_id
(sai/cognition/projection.py) was audited and deliberately NOT reused: it is
single-valued and scoped to the static/governed galaxy set only.

Isolated in-memory stores. Items 17-23 (3D/KnowledgeCanvas projection) are
covered separately by ui/scripts/check-knowledge-merge.mjs (extended for
WORLD-001C), not here — see the WORLD-001C report. Items 27-30 (regression)
are proven by the full `pytest -q` run. Item 31 is `scripts/validate_docs.py`.
"""

from __future__ import annotations

from typing import Any

from sai.cognition.candidates import CandidateKind, KnowledgeCandidate, KnowledgeCandidateStore, reject_candidate
from sai.cognition.growth import GrowthDelta
from sai.cognition.growth_engine import GrowthOutcome
from sai.cognition.universe import UniverseRef
from sai.runtime.core import SaiCore
from sai.runtime.domain_candidate import DomainCandidateStore
from sai.runtime.domain_formation import DomainFormationService
from sai.runtime.domain_placement import DomainPlacementStore
from sai.runtime.domain_signal import DomainSignalStore
from sai.runtime.personal_context import PersonalContextStore
from sai.runtime.schema import SaiRequest
from sai.runtime.world_graph import PersonalWorldGraphService
from sai.runtime.world_router import PersonalWorldRouter, WorldRouterOutcome
from tests.test_living_003 import FakeRouter

WORKSPACE = "workspace.local-default"


def _stack() -> tuple[
    PersonalContextStore, DomainSignalStore, DomainCandidateStore, DomainPlacementStore,
    KnowledgeCandidateStore, DomainFormationService, PersonalWorldGraphService,
]:
    context = PersonalContextStore(persist=False)
    signals = DomainSignalStore(persist=False)
    domains = DomainCandidateStore(persist=False)
    placements = DomainPlacementStore(persist=False)
    knowledge = KnowledgeCandidateStore(persist=False)
    formation = DomainFormationService(
        workspace_id=WORKSPACE, personal_context=context, domain_signals=signals,
        domain_candidates=domains, knowledge_candidates=knowledge, domain_placements=placements, enabled=True,
    )
    graph = PersonalWorldGraphService(
        workspace_id=WORKSPACE, personal_context=context, domain_candidates=domains,
        domain_placements=placements, knowledge_candidates=knowledge,
    )
    return context, signals, domains, placements, knowledge, formation, graph


def _concept(name: str, *, source_refs: list[str] | None = None) -> KnowledgeCandidate:
    return KnowledgeCandidate(
        kind=CandidateKind.CONCEPT,
        owner=UniverseRef.for_workspace(WORKSPACE),
        title=name,
        payload={"canonical_name": name},
        provenance={"origin": "SOURCE_GROUNDED" if source_refs else "USER_STATEMENT", "source_refs": source_refs or [], "run_id": "run_1"},
    )


def _turn_outcome(signals: DomainSignalStore, *, label: str, origin: str, run_id: str, self_items: list[dict[str, Any]] | None = None) -> WorldRouterOutcome:
    signal = signals.record(workspace_id=WORKSPACE, label=label, origin=origin, reason="turn", run_id=run_id)
    return WorldRouterOutcome(ran=True, self_items_written=self_items or [], domain_signals_written=[{"id": signal.id, "label": signal.label, "origin": signal.origin}])


# =====================================================================
# 1-3. shared-turn placement: creation, idempotency, reinforcement
# =====================================================================


def test_shared_turn_creates_provisional_placement() -> None:
    _context, signals, domains, placements, knowledge, formation, _graph = _stack()
    concept = _concept("信任閉環")
    knowledge.append(concept)

    outcome = _turn_outcome(
        signals, label="Marketing", origin="USER_NAMED", run_id="run_1",
        self_items=[{"id": "ctx_1", "category": "GOAL"}],
    )
    result = formation.evaluate_turn(outcome, run_id="run_1", knowledge_created=[concept])

    assert len(result.placements) == 1
    placement = placements.list_all(workspace_id=WORKSPACE)[0]
    assert placement.knowledge_ref == concept.id
    assert placement.lifecycle == "CANDIDATE"
    assert placement.explicit is False


def test_same_turn_rerun_does_not_duplicate_placement() -> None:
    _context, signals, domains, placements, knowledge, formation, _graph = _stack()
    concept = _concept("信任閉環")
    knowledge.append(concept)
    outcome = _turn_outcome(signals, label="Marketing", origin="USER_NAMED", run_id="run_1", self_items=[{"id": "ctx_1", "category": "GOAL"}])

    formation.evaluate_turn(outcome, run_id="run_1", knowledge_created=[concept])
    formation.evaluate_turn(outcome, run_id="run_1", knowledge_created=[concept])
    formation.evaluate_turn(outcome, run_id="run_1", knowledge_created=[concept])

    assert len(placements.list_all(workspace_id=WORKSPACE)) == 1
    assert placements.list_all(workspace_id=WORKSPACE)[0].observation_count == 1


def test_second_independent_support_reinforces_same_placement() -> None:
    _context, signals, domains, placements, knowledge, formation, _graph = _stack()
    concept = _concept("信任閉環")
    knowledge.append(concept)
    outcome1 = _turn_outcome(signals, label="Marketing", origin="USER_NAMED", run_id="run_1", self_items=[{"id": "ctx_1", "category": "GOAL"}])
    formation.evaluate_turn(outcome1, run_id="run_1", knowledge_created=[concept])

    outcome2 = _turn_outcome(signals, label="Marketing", origin="USER_NAMED", run_id="run_2", self_items=[{"id": "ctx_1", "category": "GOAL"}])
    formation.evaluate_turn(outcome2, run_id="run_2", knowledge_created=[concept])

    placement = placements.list_all(workspace_id=WORKSPACE)[0]
    assert placement.observation_count == 2
    assert set(placement.support_refs) >= {"run_1", "run_2"}


# =====================================================================
# 4-5. many-to-many, no duplicate node identity
# =====================================================================


def test_one_knowledge_links_to_two_domains() -> None:
    _context, signals, domains, placements, knowledge, formation, graph = _stack()
    concept = _concept("價值閉環")
    knowledge.append(concept)
    outcome = WorldRouterOutcome(
        ran=True,
        self_items_written=[{"id": "ctx_1", "category": "GOAL"}],
        domain_signals_written=[
            {"id": signals.record(workspace_id=WORKSPACE, label="Marketing", origin="USER_NAMED", run_id="run_1").id, "label": "Marketing", "origin": "USER_NAMED"},
            {"id": signals.record(workspace_id=WORKSPACE, label="Product", origin="USER_NAMED", run_id="run_1").id, "label": "Product", "origin": "USER_NAMED"},
        ],
    )
    formation.evaluate_turn(outcome, run_id="run_1", knowledge_created=[concept])

    node_placements = placements.for_knowledge(workspace_id=WORKSPACE, knowledge_ref=concept.id)
    assert {p.domain_ref for p in node_placements}.__len__() == 2

    data = graph.build()
    node = next(n for n in data["knowledge_nodes"] if n["id"] == concept.id)
    assert len(node["domain_placements"]) == 2, "two placements, ONE knowledge node"
    assert sum(1 for n in data["knowledge_nodes"] if n["id"] == concept.id) == 1, "no duplicated identity"


# =====================================================================
# 6. zero placement -> unassigned, still visible
# =====================================================================


def test_knowledge_with_zero_placement_remains_unassigned() -> None:
    _context, _signals, _domains, _placements, knowledge, _formation, graph = _stack()
    concept = _concept("孤立概念")
    knowledge.append(concept)

    data = graph.build()
    node = next(n for n in data["knowledge_nodes"] if n["id"] == concept.id)
    assert node["domain_placements"] == []
    assert data["metadata"]["unassigned_knowledge_count"] == 1


# =====================================================================
# 7-8. source-growth placement + independence
# =====================================================================


def test_source_growth_builds_candidates_without_placement() -> None:
    # LIB-GROWTH-DOMAIN-CANDIDATES-001: growth supplies candidate signals; reorg places formally.
    _context, signals, domains, placements, knowledge, formation, _graph = _stack()
    concept = _concept("法規縫隙創業", source_refs=["youtube:vidA"])
    outcome = GrowthOutcome(delta=GrowthDelta(concepts_added=1), created=[concept])

    formation.evaluate_source_growth(outcome, source_ref="youtube:vidA", run_id="run_a")
    result = formation.evaluate_source_growth(outcome, source_ref="youtube:vidB", run_id="run_b")

    assert result.formed == []
    assert result.placements == []
    assert placements.list_all(workspace_id=WORKSPACE) == []
    assert any(c["label"] == "法規縫隙創業" for c in result.candidates)
    signal = signals.find_by_label(workspace_id=WORKSPACE, label="法規縫隙創業")
    assert set(signal.independence_keys) == {"youtube:vidA", "youtube:vidB"}


def test_same_video_variants_do_not_duplicate_independent_support() -> None:
    _context, signals, domains, placements, knowledge, formation, _graph = _stack()
    concept = _concept("法規縫隙創業", source_refs=["youtube:vid1"])
    outcome = GrowthOutcome(delta=GrowthDelta(concepts_added=1), created=[concept])

    formation.evaluate_source_growth(outcome, source_ref="youtube:vid1", run_id="run_variant_a")
    result = formation.evaluate_source_growth(outcome, source_ref="youtube:vid1", run_id="run_variant_b")

    assert result.placements == [], "one independence group — domain never forms, so no placement either"
    assert placements.list_all(workspace_id=WORKSPACE) == []


# =====================================================================
# 9. exact same knowledge/domain tuple is idempotent
# =====================================================================


def test_exact_tuple_idempotent_across_calls() -> None:
    _context, signals, domains, placements, knowledge, formation, _graph = _stack()
    concept = _concept("信任閉環")
    knowledge.append(concept)
    outcome = _turn_outcome(signals, label="Marketing", origin="USER_NAMED", run_id="run_1", self_items=[{"id": "ctx_1", "category": "GOAL"}])
    formation.evaluate_turn(outcome, run_id="run_1", knowledge_created=[concept])
    domain_id = domains.list_active(workspace_id=WORKSPACE)[0].id

    from sai.runtime.domain_placement import PlacementObservation
    from sai.runtime.domain_candidate import SupportKind

    for _ in range(3):
        placements.record_or_reinforce(
            workspace_id=WORKSPACE, knowledge_ref=concept.id, domain_ref=domain_id,
            observation=PlacementObservation(support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="run_1"),
        )
    all_rows = [p for p in placements.list_all(workspace_id=WORKSPACE) if p.knowledge_ref == concept.id and p.domain_ref == domain_id]
    assert len(all_rows) == 1
    assert all_rows[0].observation_count == 1


# =====================================================================
# 10-12. rejection hides from active graph, audit preserved
# =====================================================================


def test_rejected_domain_candidate_hidden_from_active_graph() -> None:
    _context, signals, domains, placements, knowledge, formation, graph = _stack()
    concept = _concept("信任閉環")
    knowledge.append(concept)
    outcome = _turn_outcome(signals, label="Marketing", origin="USER_NAMED", run_id="run_1", self_items=[{"id": "ctx_1", "category": "GOAL"}])
    formation.evaluate_turn(outcome, run_id="run_1", knowledge_created=[concept])
    domain_id = domains.list_active(workspace_id=WORKSPACE)[0].id

    domains.reject(domain_id, reason="not relevant")
    data = graph.build()

    assert all(d["id"] != domain_id for d in data["domains"])
    node = next(n for n in data["knowledge_nodes"] if n["id"] == concept.id)
    assert node["domain_placements"] == [], "placement into a rejected domain is hidden"


def test_rejected_knowledge_hidden_from_active_graph() -> None:
    _context, _signals, _domains, _placements, knowledge, _formation, graph = _stack()
    concept = _concept("將被拒絕的概念")
    knowledge.append(concept)
    reject_candidate(knowledge, concept.id, rejected_by="user", reason="wrong")

    data = graph.build()
    assert all(n["id"] != concept.id for n in data["knowledge_nodes"])


def test_placement_audit_history_preserved_after_rejection() -> None:
    """The placement ROW itself is untouched by a domain rejection — only
    the graph PROJECTION excludes it (domain_placement.py's own design)."""
    _context, signals, domains, placements, knowledge, formation, _graph = _stack()
    concept = _concept("信任閉環")
    knowledge.append(concept)
    outcome = _turn_outcome(signals, label="Marketing", origin="USER_NAMED", run_id="run_1", self_items=[{"id": "ctx_1", "category": "GOAL"}])
    formation.evaluate_turn(outcome, run_id="run_1", knowledge_created=[concept])
    domain_id = domains.list_active(workspace_id=WORKSPACE)[0].id

    domains.reject(domain_id, reason="not relevant")

    still_there = [p for p in placements.list_all(workspace_id=WORKSPACE) if p.domain_ref == domain_id]
    assert len(still_there) == 1
    assert still_there[0].observation_count == 1


# =====================================================================
# 13. placement never alters Knowledge authority/verification
# =====================================================================


def test_placement_does_not_alter_knowledge_authority() -> None:
    _context, signals, domains, placements, knowledge, formation, graph = _stack()
    concept = _concept("法規縫隙創業", source_refs=["youtube:vidA"])
    knowledge.append(concept)
    before = knowledge.get(concept.id)
    before_provenance = dict(before.provenance)

    outcome = GrowthOutcome(delta=GrowthDelta(concepts_added=1), created=[concept])
    formation.evaluate_source_growth(outcome, source_ref="youtube:vidA", run_id="run_a")
    formation.evaluate_source_growth(outcome, source_ref="youtube:vidB", run_id="run_b")

    after = knowledge.get(concept.id)
    assert after.provenance == before_provenance, "placement writes only DomainPlacement, never touches the Knowledge row"


# =====================================================================
# 14. Self stays separate from Knowledge
# =====================================================================


def test_self_stays_separate_from_knowledge_in_graph() -> None:
    context, _signals, _domains, _placements, knowledge, _formation, graph = _stack()
    context.create(category="PREFERENCE", title="極簡", content="我喜歡極簡風格", workspace_id=WORKSPACE)
    concept = _concept("信任閉環")
    knowledge.append(concept)

    data = graph.build()
    assert len(data["self_items"]) == 1
    assert len(data["knowledge_nodes"]) == 1
    assert data["self_items"][0]["id"] != data["knowledge_nodes"][0]["id"]
    assert "content" in data["self_items"][0] and "content" not in data["knowledge_nodes"][0]


# =====================================================================
# 15-16. scoping and no leaked paths/secrets
# =====================================================================


def test_graph_scoped_by_workspace() -> None:
    context = PersonalContextStore(persist=False)
    signals = DomainSignalStore(persist=False)
    domains = DomainCandidateStore(persist=False)
    placements = DomainPlacementStore(persist=False)
    knowledge = KnowledgeCandidateStore(persist=False)
    formation_a = DomainFormationService(workspace_id="workspace.a", personal_context=context, domain_signals=signals, domain_candidates=domains, domain_placements=placements, knowledge_candidates=knowledge, enabled=True)
    concept_a = KnowledgeCandidate(kind=CandidateKind.CONCEPT, owner=UniverseRef.for_workspace("workspace.a"), title="A概念", payload={"canonical_name": "A概念"}, provenance={"origin": "USER_STATEMENT", "run_id": "run_1"})
    knowledge.append(concept_a)
    outcome = WorldRouterOutcome(ran=True, self_items_written=[{"id": "c1", "category": "GOAL"}], domain_signals_written=[{"id": signals.record(workspace_id="workspace.a", label="Design", origin="USER_NAMED", run_id="run_1").id, "label": "Design", "origin": "USER_NAMED"}])
    formation_a.evaluate_turn(outcome, run_id="run_1", knowledge_created=[concept_a])

    graph_a = PersonalWorldGraphService(workspace_id="workspace.a", personal_context=context, domain_candidates=domains, domain_placements=placements, knowledge_candidates=knowledge).build()
    graph_b = PersonalWorldGraphService(workspace_id="workspace.b", personal_context=context, domain_candidates=domains, domain_placements=placements, knowledge_candidates=knowledge).build()

    assert graph_a["metadata"]["knowledge_node_count"] == 1
    assert graph_b["metadata"]["knowledge_node_count"] == 0
    assert graph_a["workspace_id"] == "workspace.a"


def test_graph_has_no_filesystem_paths_or_secrets() -> None:
    import json

    _context, signals, domains, placements, knowledge, formation, graph = _stack()
    concept = _concept("信任閉環")
    knowledge.append(concept)
    outcome = _turn_outcome(signals, label="Marketing", origin="USER_NAMED", run_id="run_1", self_items=[{"id": "ctx_1", "category": "GOAL"}])
    formation.evaluate_turn(outcome, run_id="run_1", knowledge_created=[concept])

    dumped = json.dumps(graph.build())
    lowered = dumped.lower()
    for forbidden in ("c:\\", "c:/users", "/users/", "api_key", "password", "secret", ".jsonl"):
        assert forbidden not in lowered


# =====================================================================
# 24. no REINFORCEMENT/CHALLENGE pseudo-node in the graph
# =====================================================================


def test_no_reinforcement_pseudo_node_in_graph() -> None:
    _context, _signals, _domains, _placements, knowledge, _formation, graph = _stack()
    concept = _concept("信任閉環")
    knowledge.append(concept)
    reinforcement = KnowledgeCandidate(
        kind=CandidateKind.REINFORCEMENT,
        owner=UniverseRef.for_workspace(WORKSPACE),
        title=f"reinforced: {concept.id}",
        payload={"target_ref": concept.id, "note": ""},
        provenance={"origin": "SOURCE_GROUNDED", "run_id": "run_1"},
    )
    knowledge.append(reinforcement)

    data = graph.build()
    assert all(n["id"] != reinforcement.id for n in data["knowledge_nodes"])
    assert len(data["knowledge_nodes"]) == 1


# =====================================================================
# 25. placement failure does not fail chat
# =====================================================================


def test_placement_failure_does_not_fail_chat() -> None:
    context = PersonalContextStore(persist=False)
    signals = DomainSignalStore(persist=False)
    domains = DomainCandidateStore(persist=False)
    knowledge = KnowledgeCandidateStore(persist=False)

    class _BoomPlacements(DomainPlacementStore):
        def record_or_reinforce(self, **kwargs):  # noqa: D102
            raise RuntimeError("placement boom")

    formation = DomainFormationService(
        workspace_id=WORKSPACE, personal_context=context, domain_signals=signals,
        domain_candidates=domains, knowledge_candidates=knowledge,
        domain_placements=_BoomPlacements(persist=False), enabled=True,
    )
    world = PersonalWorldRouter(
        workspace_id=WORKSPACE, personal_context=context, domain_signals=signals,
        router=FakeRouter({
            "self_items": [{"category": "PROJECT", "title": "前端開發", "content": "我正在做前端開發", "origin": "USER_STATEMENT"}],
            "domain_signals": [{"label": "Frontend Development", "origin": "USER_NAMED", "reason": "x"}],
        }),
        enabled=True,
    )
    core = SaiCore(prefer_mock=True, development_mode=True, world=world, domain_formation=formation, personal_context=context)

    response, _thread = core.chat(SaiRequest(input="我正在做前端開發"))
    assert response.status != "error"
    assert response.text
    assert response.metadata["domain_formation"]["skipped"] or response.metadata["domain_formation"]["formed"]


# =====================================================================
# 26. no extra ordinary-turn model call introduced
# =====================================================================


def test_no_extra_model_call_for_placement() -> None:
    """DomainFormationService.evaluate_turn/evaluate_source_growth make zero
    model calls of their own (placement is derived from shared run_id /
    independence_key, never a new prompt) — proven by never touching a
    router at all; the class has no router attribute."""
    assert not hasattr(DomainFormationService, "router")
    _context, signals, domains, placements, knowledge, formation, _graph = _stack()
    assert not hasattr(formation, "router")
