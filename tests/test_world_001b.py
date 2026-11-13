"""WORLD-001B — Dynamic Domain Formation.

DOMAIN CANDIDATE != GALAXY. FORMED != CONFIRMED. A one-off inferred topic
mention must not become a durable candidate; a REJECTED candidate must not
be silently recreated from the same old evidence; no fake scalar score
anywhere.

Isolated temp/in-memory stores. Items 21-23 (LIVING-003 / KNOWLEDGE-TRUST-001
/ WORLD-001A regressions) are proven by the full `pytest -q` run, not
duplicated here. Item 24 (docs validation) is `scripts/validate_docs.py`,
run separately — see the WORLD-001B report.
"""

from __future__ import annotations

from dataclasses import fields as dataclass_fields
from pathlib import Path
from typing import Any

from sai.cognition.candidates import KnowledgeCandidateStore
from sai.cognition.growth_engine import GrowthOutcome
from sai.cognition.growth import GrowthDelta
from sai.runtime.core import SaiCore
from sai.runtime.domain_candidate import DomainCandidate, DomainCandidateStore, normalize_label
from sai.runtime.domain_formation import DomainFormationService
from sai.runtime.domain_signal import DomainSignalStore
from sai.runtime.personal_context import PersonalContextStore
from sai.runtime.schema import SaiRequest
from sai.runtime.world_router import PersonalWorldRouter, WorldRouterOutcome
from tests.test_living_003 import FakeRouter

WORKSPACE = "workspace.local-default"


def _service(workspace_id: str = WORKSPACE) -> tuple[PersonalContextStore, DomainSignalStore, DomainCandidateStore, DomainFormationService]:
    context = PersonalContextStore(persist=False)
    signals = DomainSignalStore(persist=False)
    domains = DomainCandidateStore(persist=False)
    knowledge = KnowledgeCandidateStore(persist=False)
    formation = DomainFormationService(
        workspace_id=workspace_id,
        personal_context=context,
        domain_signals=signals,
        domain_candidates=domains,
        knowledge_candidates=knowledge,
        enabled=True,
    )
    return context, signals, domains, formation


def _turn_outcome(
    signals: DomainSignalStore,
    *,
    workspace_id: str = WORKSPACE,
    label: str,
    origin: str,
    run_id: str,
    self_items: list[dict[str, Any]] | None = None,
) -> WorldRouterOutcome:
    signal = signals.record(workspace_id=workspace_id, label=label, origin=origin, reason="turn", run_id=run_id)
    return WorldRouterOutcome(
        ran=True,
        self_items_written=self_items or [],
        domain_signals_written=[{"id": signal.id, "label": signal.label, "origin": signal.origin}],
    )


# =====================================================================
# 1. explicit user-named + strong Self -> one PROVISIONAL candidate
# =====================================================================


def test_explicit_named_with_strong_self_forms_provisional_candidate() -> None:
    _context, signals, domains, formation = _service()
    outcome = _turn_outcome(
        signals,
        label="Frontend Development",
        origin="USER_NAMED",
        run_id="run_1",
        self_items=[{"id": "ctx_1", "category": "PROJECT", "origin": "DECLARED"}],
    )
    result = formation.evaluate_turn(outcome)

    assert len(result.formed) == 1
    candidate = domains.list_active(workspace_id=WORKSPACE)[0]
    assert candidate.label == "Frontend Development"
    assert candidate.lifecycle == "CANDIDATE"  # PROVISIONAL
    assert candidate.explicit_user_named is True
    assert candidate.observation_count == 1


# =====================================================================
# 2-3. one isolated inferred signal -> nothing yet; second -> forms
# =====================================================================


def test_one_isolated_inferred_signal_does_not_form_candidate() -> None:
    _context, signals, domains, formation = _service()
    outcome = _turn_outcome(signals, label="Design", origin="INFERRED", run_id="run_1")
    result = formation.evaluate_turn(outcome)

    assert result.formed == []
    assert domains.list_active(workspace_id=WORKSPACE) == []


def test_second_distinct_inferred_observation_forms_candidate() -> None:
    _context, signals, domains, formation = _service()
    first = _turn_outcome(signals, label="Design", origin="INFERRED", run_id="run_1")
    assert formation.evaluate_turn(first).formed == []

    second = _turn_outcome(signals, label="Design", origin="INFERRED", run_id="run_2")
    result = formation.evaluate_turn(second)

    assert len(result.formed) == 1
    candidate = domains.list_active(workspace_id=WORKSPACE)[0]
    assert candidate.observation_count == 2
    assert set(candidate.observation_refs) == {"run_1", "run_2"}


# =====================================================================
# 4. same signal replayed twice -> not two observations
# =====================================================================


def test_replaying_the_same_signal_does_not_double_count() -> None:
    _context, signals, domains, formation = _service()
    outcome = _turn_outcome(signals, label="Design", origin="INFERRED", run_id="run_1")
    formation.evaluate_turn(outcome)
    formation.evaluate_turn(outcome)  # exact replay, same run_id
    formation.evaluate_turn(outcome)

    assert domains.list_active(workspace_id=WORKSPACE) == [], "still only one distinct run_id — never qualifies"


# =====================================================================
# 5. exact normalized duplicate labels -> one candidate
# =====================================================================


def test_exact_normalized_duplicate_labels_reinforce_one_candidate() -> None:
    _context, signals, domains, formation = _service()
    formation.evaluate_turn(
        _turn_outcome(signals, label="Design", origin="INFERRED", run_id="run_1")
    )
    formation.evaluate_turn(
        _turn_outcome(signals, label="  design  ", origin="INFERRED", run_id="run_2")
    )

    active = domains.list_active(workspace_id=WORKSPACE)
    assert len(active) == 1
    assert active[0].observation_count == 2


# =====================================================================
# 6. semantically similar but non-identical labels stay separate
# =====================================================================


def test_similar_but_non_identical_labels_are_not_merged() -> None:
    domains = DomainCandidateStore(persist=False)
    assert normalize_label("Software Development") != normalize_label("Development")
    from sai.runtime.domain_candidate import DomainObservation, SupportKind

    domains.form_or_reinforce(
        workspace_id=WORKSPACE,
        label="Software Development",
        observation=DomainObservation(support_kind=SupportKind.INFERRED_CONVERSATION_SIGNAL, observation_ref="r1"),
    )
    domains.form_or_reinforce(
        workspace_id=WORKSPACE,
        label="Development",
        observation=DomainObservation(support_kind=SupportKind.INFERRED_CONVERSATION_SIGNAL, observation_ref="r2"),
    )
    active = domains.list_active(workspace_id=WORKSPACE)
    assert {c.label for c in active} == {"Software Development", "Development"}


# =====================================================================
# 7-9. source independence: one run insufficient, variants = one group,
#      two independent runs eligible
# =====================================================================


def test_source_only_single_run_insufficient() -> None:
    # Source growth only records the candidate signal; a conversation turn naming it counts its sources.
    _context, signals, domains, formation = _service()
    outcome = GrowthOutcome(delta=GrowthDelta(concepts_added=1), created=[_fake_concept("法規縫隙創業")])
    result = formation.evaluate_source_growth(outcome, source_ref="youtube:vid1", run_id="run_a")

    assert result.formed == []
    assert formation.evaluate_turn(WorldRouterOutcome(domain_signals_written=[{"label": "法規縫隙創業"}])).formed == []
    assert domains.list_active(workspace_id=WORKSPACE) == []


def test_two_transcript_variants_of_same_video_stay_one_independence_group() -> None:
    _context, signals, domains, formation = _service()
    concept = _fake_concept("法規縫隙創業")
    outcome = GrowthOutcome(delta=GrowthDelta(concepts_added=1), created=[concept])

    formation.evaluate_source_growth(outcome, source_ref="youtube:vid1", run_id="run_variant_a")
    formation.evaluate_source_growth(outcome, source_ref="youtube:vid1", run_id="run_variant_b")

    signal = signals.find_by_label(workspace_id=WORKSPACE, label="法規縫隙創業")
    assert len(set(signal.independence_keys)) == 1, "two variants of one video = one independence group"
    assert formation.evaluate_turn(WorldRouterOutcome(domain_signals_written=[{"label": "法規縫隙創業"}])).formed == []
    assert domains.list_active(workspace_id=WORKSPACE) == [], "one independence group is not enough alone"


def test_two_genuinely_independent_source_runs_are_eligible() -> None:
    # Growth writes the candidate; a conversation turn naming the label forms the domain.
    from sai.runtime.domain_signal import is_growth_candidate

    _context, signals, domains, formation = _service()
    concept = _fake_concept("法規縫隙創業")
    outcome = GrowthOutcome(delta=GrowthDelta(concepts_added=1), created=[concept])

    formation.evaluate_source_growth(outcome, source_ref="youtube:vidA", run_id="run_a")
    result = formation.evaluate_source_growth(outcome, source_ref="youtube:vidB", run_id="run_b")

    assert result.formed == []
    signal = signals.find_by_label(workspace_id=WORKSPACE, label="法規縫隙創業")
    assert is_growth_candidate(signal)
    assert set(signal.independence_keys) == {"youtube:vidA", "youtube:vidB"}
    formed = formation.evaluate_turn(WorldRouterOutcome(domain_signals_written=[{"label": "法規縫隙創業"}])).formed
    assert formed
    candidate = domains.list_active(workspace_id=WORKSPACE)[0]
    assert set(candidate.independence_groups) == {"youtube:vidA", "youtube:vidB"}


# =====================================================================
# 10. source + user conversation support -> eligible
# =====================================================================


def test_source_plus_conversation_support_is_eligible() -> None:
    _context, signals, domains, formation = _service()
    concept = _fake_concept("信任閉環")
    src_outcome = GrowthOutcome(delta=GrowthDelta(concepts_added=1), created=[concept])
    first = formation.evaluate_source_growth(src_outcome, source_ref="youtube:vidX", run_id="run_src")
    assert first.formed == []

    turn = _turn_outcome(signals, label="信任閉環", origin="INFERRED", run_id="run_turn")
    result = formation.evaluate_turn(turn)

    assert len(result.formed) == 1
    candidate = domains.list_active(workspace_id=WORKSPACE)[0]
    assert candidate.independence_groups == ["youtube:vidX"]
    assert "run_turn" in candidate.observation_refs


# =====================================================================
# 11. Self + conversation support -> eligible (non-strong-category self item)
# =====================================================================


def test_self_plus_conversation_support_is_eligible() -> None:
    context, signals, domains, formation = _service()
    context.create(category="VALUE", title="極簡高級感", content="我喜歡極簡高級感", workspace_id=WORKSPACE)

    turn = _turn_outcome(signals, label="極簡高級感", origin="INFERRED", run_id="run_1")
    result = formation.evaluate_turn(turn)

    assert len(result.formed) == 1
    candidate = domains.list_active(workspace_id=WORKSPACE)[0]
    assert candidate.supporting_self_refs != []


# =====================================================================
# 12. transient debug signal -> no candidate
# =====================================================================


def test_transient_signal_produces_no_domain_candidate() -> None:
    """WORLD-001A's own looks_transient() already stops a debug turn from
    ever reaching PersonalWorldRouter's model call, so no DomainSignal is
    even recorded — this test proves the (redundant, correct) downstream
    behaviour: an empty domain_signals_written outcome forms nothing."""
    _context, _signals, domains, formation = _service()
    outcome = WorldRouterOutcome(ran=False, no_change_reason="transient turn")
    result = formation.evaluate_turn(outcome)

    assert result.formed == []
    assert domains.list_active(workspace_id=WORKSPACE) == []


# =====================================================================
# 13. rejected candidate not silently recreated
# =====================================================================


def test_rejected_candidate_not_recreated_from_same_evidence() -> None:
    _context, signals, domains, formation = _service()
    formation.evaluate_turn(_turn_outcome(signals, label="Astrology", origin="INFERRED", run_id="run_1"))
    formation.evaluate_turn(_turn_outcome(signals, label="Astrology", origin="INFERRED", run_id="run_2"))
    candidate = domains.list_active(workspace_id=WORKSPACE)[0]
    domains.reject(candidate.id, reason="not relevant")

    # Same old signal, re-evaluated again — must not resurrect it.
    replay = formation.evaluate_turn(_turn_outcome(signals, label="Astrology", origin="INFERRED", run_id="run_2"))
    assert replay.formed == []
    assert domains.list_active(workspace_id=WORKSPACE) == []

    # Even brand-new distinct evidence for the same exact label is blocked —
    # no safe re-propose seam exists in v0.1 (ticket's own instruction).
    third = formation.evaluate_turn(_turn_outcome(signals, label="Astrology", origin="INFERRED", run_id="run_3"))
    assert third.formed == []
    assert domains.list_active(workspace_id=WORKSPACE) == []
    assert domains.was_rejected(workspace_id=WORKSPACE, label="Astrology")


# =====================================================================
# 14. no auto-confirm
# =====================================================================


def test_formed_candidates_never_auto_confirm() -> None:
    _context, signals, domains, formation = _service()
    formation.evaluate_turn(
        _turn_outcome(
            signals, label="Marketing", origin="USER_NAMED", run_id="run_1",
            self_items=[{"id": "ctx_1", "category": "GOAL", "origin": "DECLARED"}],
        )
    )
    candidate = domains.list_active(workspace_id=WORKSPACE)[0]
    assert candidate.lifecycle == "CANDIDATE"
    assert candidate.lifecycle != "CONFIRMED"


# =====================================================================
# 15. owner/workspace/universe isolation
# =====================================================================


def test_workspace_isolation() -> None:
    domains = DomainCandidateStore(persist=False)
    signals = DomainSignalStore(persist=False)
    context = PersonalContextStore(persist=False)
    formation_a = DomainFormationService(
        workspace_id="workspace.a", personal_context=context, domain_signals=signals, domain_candidates=domains, enabled=True
    )
    formation_b = DomainFormationService(
        workspace_id="workspace.b", personal_context=context, domain_signals=signals, domain_candidates=domains, enabled=True
    )
    formation_a.evaluate_turn(_turn_outcome(signals, workspace_id="workspace.a", label="Design", origin="USER_NAMED", run_id="r1", self_items=[{"id": "c1", "category": "PROJECT"}]))
    formation_b.evaluate_turn(_turn_outcome(signals, workspace_id="workspace.b", label="Marketing", origin="USER_NAMED", run_id="r2", self_items=[{"id": "c2", "category": "PROJECT"}]))

    assert {c.label for c in domains.list_active(workspace_id="workspace.a")} == {"Design"}
    assert {c.label for c in domains.list_active(workspace_id="workspace.b")} == {"Marketing"}

    from sai.cognition.universe import universe_id_for_workspace

    candidate = domains.list_active(workspace_id="workspace.a")[0]
    assert candidate.to_safe_dict()["universe_id"] == universe_id_for_workspace("workspace.a")


# =====================================================================
# 16. formation rerun is idempotent
# =====================================================================


def test_formation_rerun_is_idempotent() -> None:
    _context, signals, domains, formation = _service()
    turn1 = _turn_outcome(signals, label="Design", origin="INFERRED", run_id="run_1")
    turn2 = _turn_outcome(signals, label="Design", origin="INFERRED", run_id="run_2")
    formation.evaluate_turn(turn1)
    formation.evaluate_turn(turn2)
    candidate_after_first_pass = domains.list_active(workspace_id=WORKSPACE)[0]

    # Re-run the exact same evaluation again — no new observations exist.
    formation.evaluate_turn(turn1)
    formation.evaluate_turn(turn2)
    active = domains.list_active(workspace_id=WORKSPACE)

    assert len(active) == 1, "still one candidate, not a duplicate"
    assert active[0].observation_count == candidate_after_first_pass.observation_count == 2


# =====================================================================
# 17. source-growth failure does not corrupt domain formation
# =====================================================================


def test_source_growth_failure_leaves_domain_formation_untouched() -> None:
    _context, signals, domains, formation = _service()
    failed_outcome = GrowthOutcome(ok=False, ran=False, error="boom", delta=GrowthDelta(), created=[])
    result = formation.evaluate_source_growth(failed_outcome, source_ref="youtube:vidZ", run_id="run_fail")

    assert result.formed == []
    assert domains.list_active(workspace_id=WORKSPACE) == []
    assert signals.list_recent(workspace_id=WORKSPACE) == []


# =====================================================================
# 18. domain formation failure does not fail chat
# =====================================================================


def test_domain_formation_failure_does_not_fail_chat() -> None:
    """DomainFormationService.evaluate_turn's own try/except (same discipline
    as GrowthService.run() / PersonalWorldRouter.route()) is what makes this
    safe — SaiCore.chat() does not wrap the call a second time, matching how
    neither of those two callers are double-wrapped either. A broken
    domain_candidates store proves the REAL evaluate_turn contains the
    failure rather than merely asserting a test double that bypasses it."""
    context = PersonalContextStore(persist=False)
    signals = DomainSignalStore(persist=False)

    class _BoomDomainCandidates(DomainCandidateStore):
        def form_or_reinforce(self, **kwargs):  # noqa: D102
            raise RuntimeError("store boom")

    formation = DomainFormationService(
        workspace_id=WORKSPACE,
        personal_context=context,
        domain_signals=signals,
        domain_candidates=_BoomDomainCandidates(persist=False),
        enabled=True,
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
    assert response.metadata["domain_formation"]["skipped"]
    assert "formation error" in response.metadata["domain_formation"]["skipped"][0]["reason"]


# =====================================================================
# 19. API/debug surface explains why candidate exists
# =====================================================================


def test_candidate_dict_explains_why_it_exists() -> None:
    _context, signals, domains, formation = _service()
    formation.evaluate_turn(
        _turn_outcome(
            signals, label="Marketing", origin="USER_NAMED", run_id="run_1",
            self_items=[{"id": "ctx_1", "category": "GOAL"}],
        )
    )
    candidate = domains.list_active(workspace_id=WORKSPACE)[0]
    data = candidate.to_safe_dict()

    assert data["formation_reason"]
    assert data["origin_mix"]
    assert data["supporting_signal_ids"]
    assert data["explicit_user_named"] is True
    assert data["lifecycle"] == "CANDIDATE"
    assert "owner_id" in data and "universe_id" in data


# =====================================================================
# 20. no fake scalar score field anywhere
# =====================================================================


def test_no_scalar_score_field_on_domain_candidate() -> None:
    field_names = {f.name for f in dataclass_fields(DomainCandidate)}
    forbidden = {"confidence", "score", "trust", "trust_score", "confidence_score"}
    assert not (field_names & forbidden)


def _fake_concept(name: str):
    from sai.cognition.candidates import CandidateKind, KnowledgeCandidate
    from sai.cognition.universe import UniverseRef

    return KnowledgeCandidate(
        kind=CandidateKind.CONCEPT,
        owner=UniverseRef.for_workspace(WORKSPACE),
        title=name,
        payload={"canonical_name": name},
        provenance={"origin": "SOURCE_GROUNDED", "source_refs": ["youtube:vid1"]},
    )
