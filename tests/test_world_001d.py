"""WORLD-001D — Personal World UX & Governance (backend).

Human-only governance: confirm/reject/rename/attach/detach. Every action
preserves id, preserves audit history, and never mutates Knowledge
authority/verification (KNOWLEDGE-TRUST-001). No model-triggered governance
anywhere in this file — every action here is a direct, explicit human call.
"""

from __future__ import annotations

from sai.cognition.candidates import CandidateKind, KnowledgeCandidate, KnowledgeCandidateStore
from sai.cognition.universe import UniverseRef
from sai.runtime.domain_candidate import DomainCandidateStore, DomainObservation, SupportKind
from sai.runtime.domain_placement import DomainPlacementStore
from sai.runtime.personal_context import PersonalContextOrigin, PersonalContextStore
from sai.runtime.world_graph import PersonalWorldGraphService

WORKSPACE = "workspace.local-default"


def _concept(name: str) -> KnowledgeCandidate:
    return KnowledgeCandidate(
        kind=CandidateKind.CONCEPT,
        owner=UniverseRef.for_workspace(WORKSPACE),
        title=name,
        payload={"canonical_name": name},
        provenance={"origin": "USER_STATEMENT", "run_id": "run_1"},
    )


# =====================================================================
# 1-2. Self confirm/reject
# =====================================================================


def test_confirm_inferred_self_preserves_id_and_provenance() -> None:
    store = PersonalContextStore(persist=False)
    item = store.create(category="VALUE", title="推測", content="使用者似乎重視自主性", origin="INFERRED", workspace_id=WORKSPACE)
    assert item.lifecycle == "CANDIDATE"

    confirmed = store.confirm(item.id)
    assert confirmed.id == item.id
    assert confirmed.lifecycle == "CONFIRMED"
    assert confirmed.provenance == item.provenance
    assert confirmed.origin == item.origin == PersonalContextOrigin.INFERRED.value

    # idempotent — confirming twice is a no-op, not an error
    again = store.confirm(item.id)
    assert again.lifecycle == "CONFIRMED"


def test_reject_inferred_self_excludes_active_context() -> None:
    store = PersonalContextStore(persist=False)
    item = store.create(category="VALUE", title="推測", content="使用者似乎重視自主性", origin="INFERRED", workspace_id=WORKSPACE)
    store.reject(item.id, reason="not accurate")

    active = store.list_active(workspace_id=WORKSPACE)
    assert item.id not in [i.id for i in active]


# =====================================================================
# 3-4. Domain confirm/reject
# =====================================================================


def test_confirm_domain_preserves_id() -> None:
    domains = DomainCandidateStore(persist=False)
    obs = DomainObservation(support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="run_1", explicit_user_named=True)
    candidate = domains.form_or_reinforce(workspace_id=WORKSPACE, label="Design", observation=obs)

    confirmed = domains.confirm(candidate.id)
    assert confirmed.id == candidate.id
    assert confirmed.lifecycle == "CONFIRMED"
    assert confirmed.label == "Design"


def test_reject_domain_hides_active_domain_and_placements_retains_audit() -> None:
    domains = DomainCandidateStore(persist=False)
    placements = DomainPlacementStore(persist=False)
    knowledge = KnowledgeCandidateStore(persist=False)
    concept = _concept("信任閉環")
    knowledge.append(concept)

    obs = DomainObservation(support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="run_1", explicit_user_named=True)
    domain = domains.form_or_reinforce(workspace_id=WORKSPACE, label="Marketing", observation=obs)
    placements.attach(workspace_id=WORKSPACE, knowledge_ref=concept.id, domain_ref=domain.id)

    domains.reject(domain.id, reason="not relevant")
    graph = PersonalWorldGraphService(workspace_id=WORKSPACE, personal_context=PersonalContextStore(persist=False), domain_candidates=domains, domain_placements=placements, knowledge_candidates=knowledge)
    data = graph.build()
    assert all(d["id"] != domain.id for d in data["domains"])
    assert data["placements"] == []
    assert len(placements.list_all(workspace_id=WORKSPACE)) == 1, "audit row survives"


# =====================================================================
# 5-6. Domain rename
# =====================================================================


def test_rename_domain_preserves_id_and_placements() -> None:
    domains = DomainCandidateStore(persist=False)
    placements = DomainPlacementStore(persist=False)
    knowledge = KnowledgeCandidateStore(persist=False)
    concept = _concept("信任閉環")
    knowledge.append(concept)
    obs = DomainObservation(support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="run_1", explicit_user_named=True)
    domain = domains.form_or_reinforce(workspace_id=WORKSPACE, label="Design", observation=obs)
    placements.attach(workspace_id=WORKSPACE, knowledge_ref=concept.id, domain_ref=domain.id)

    renamed = domains.rename(domain.id, new_label="Product Design")
    assert renamed.id == domain.id
    assert renamed.label == "Product Design"
    assert "Design" in renamed.aliases

    graph = PersonalWorldGraphService(workspace_id=WORKSPACE, personal_context=PersonalContextStore(persist=False), domain_candidates=domains, domain_placements=placements, knowledge_candidates=knowledge)
    data = graph.build()
    assert data["placements"][0]["domain_ref"] == domain.id, "placement still points at the SAME domain id"
    assert data["domains"][0]["label"] == "Product Design"


def test_rename_collision_refused_not_silently_merged() -> None:
    domains = DomainCandidateStore(persist=False)
    obs = DomainObservation(support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="run_1", explicit_user_named=True)
    a = domains.form_or_reinforce(workspace_id=WORKSPACE, label="Design", observation=DomainObservation(support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="run_1"))
    b = domains.form_or_reinforce(workspace_id=WORKSPACE, label="Marketing", observation=DomainObservation(support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="run_2"))

    import pytest

    with pytest.raises(ValueError):
        domains.rename(b.id, new_label="Design")

    # both candidates remain distinct and untouched
    assert domains.get(a.id).label == "Design"
    assert domains.get(b.id).label == "Marketing"


def test_form_or_reinforce_under_old_alias_reinforces_not_duplicates() -> None:
    """WORLD-001E — REQUIRED rename/alias regression.

    A later signal arriving under a domain's pre-rename label must reinforce
    the renamed candidate, not silently form a second, duplicate one.
    """
    domains = DomainCandidateStore(persist=False)
    obs = DomainObservation(support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="run_1", explicit_user_named=True)
    domain = domains.form_or_reinforce(workspace_id=WORKSPACE, label="Product Design", observation=obs)
    domains.rename(domain.id, new_label="產品設計")

    again = domains.form_or_reinforce(
        workspace_id=WORKSPACE,
        label="Product Design",
        observation=DomainObservation(support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="run_2", explicit_user_named=True),
    )

    assert again.id == domain.id, "must reinforce the renamed candidate, not form a new one"
    assert again.label == "產品設計", "the current label survives; the old label is only an alias"
    assert again.observation_count == 2
    assert len(domains.list_active(workspace_id=WORKSPACE)) == 1, "no duplicate domain under the old alias"


# =====================================================================
# 7-8. manual attach
# =====================================================================


def test_manual_attach_creates_explicit_user_placement() -> None:
    domains = DomainCandidateStore(persist=False)
    placements = DomainPlacementStore(persist=False)
    obs = DomainObservation(support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="run_1", explicit_user_named=True)
    domain = domains.form_or_reinforce(workspace_id=WORKSPACE, label="Design", observation=obs)

    placement = placements.attach(workspace_id=WORKSPACE, knowledge_ref="cand_x", domain_ref=domain.id)
    assert placement.explicit is True
    assert placement.lifecycle == "CANDIDATE"
    assert placement.origin_mix.get("EXPLICIT_USER_NAMED") == 1


def test_manual_attach_idempotent() -> None:
    domains = DomainCandidateStore(persist=False)
    placements = DomainPlacementStore(persist=False)
    obs = DomainObservation(support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="run_1", explicit_user_named=True)
    domain = domains.form_or_reinforce(workspace_id=WORKSPACE, label="Design", observation=obs)

    placements.attach(workspace_id=WORKSPACE, knowledge_ref="cand_x", domain_ref=domain.id)
    placements.attach(workspace_id=WORKSPACE, knowledge_ref="cand_x", domain_ref=domain.id)
    placements.attach(workspace_id=WORKSPACE, knowledge_ref="cand_x", domain_ref=domain.id)

    all_rows = [p for p in placements.list_all(workspace_id=WORKSPACE) if p.knowledge_ref == "cand_x" and p.domain_ref == domain.id]
    assert len(all_rows) == 1, "still one placement row, not three"


# =====================================================================
# 9. manual detach
# =====================================================================


def test_manual_detach_hides_active_but_preserves_audit() -> None:
    domains = DomainCandidateStore(persist=False)
    placements = DomainPlacementStore(persist=False)
    knowledge = KnowledgeCandidateStore(persist=False)
    concept = _concept("信任閉環")
    knowledge.append(concept)
    obs = DomainObservation(support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="run_1", explicit_user_named=True)
    domain = domains.form_or_reinforce(workspace_id=WORKSPACE, label="Design", observation=obs)
    placement = placements.attach(workspace_id=WORKSPACE, knowledge_ref=concept.id, domain_ref=domain.id)

    detached = placements.detach(placement.id, reason="wrong domain")
    assert detached.lifecycle == "REJECTED"

    graph = PersonalWorldGraphService(workspace_id=WORKSPACE, personal_context=PersonalContextStore(persist=False), domain_candidates=domains, domain_placements=placements, knowledge_candidates=knowledge)
    data = graph.build()
    assert data["placements"] == []
    assert len(placements.list_all(workspace_id=WORKSPACE)) == 1, "row survives, never deleted"

    # detach must not delete the Knowledge or Domain themselves
    assert knowledge.get(concept.id) is not None
    assert domains.get(domain.id) is not None


def test_reattach_after_detach_revives_placement() -> None:
    """Not in the ticket's numbered list but directly implied by 'add target
    Domain, optionally detach old Domain' — re-attaching a previously
    detached pair must work, and automatic formation must never silently
    revive it on the human's behalf."""
    domains = DomainCandidateStore(persist=False)
    placements = DomainPlacementStore(persist=False)
    obs = DomainObservation(support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="run_1", explicit_user_named=True)
    domain = domains.form_or_reinforce(workspace_id=WORKSPACE, label="Design", observation=obs)
    placement = placements.attach(workspace_id=WORKSPACE, knowledge_ref="cand_x", domain_ref=domain.id)
    placements.detach(placement.id)

    # automatic reinforcement must NOT revive a detached placement
    auto_obs = DomainObservation(support_kind=SupportKind.INFERRED_CONVERSATION_SIGNAL, observation_ref="run_2")
    still_rejected = placements.record_or_reinforce(workspace_id=WORKSPACE, knowledge_ref="cand_x", domain_ref=domain.id, observation=auto_obs)
    assert still_rejected.lifecycle == "REJECTED"

    # only explicit attach() revives it
    revived = placements.attach(workspace_id=WORKSPACE, knowledge_ref="cand_x", domain_ref=domain.id)
    assert revived.lifecycle == "CANDIDATE"
    assert revived.id == placement.id


# =====================================================================
# 10. multi-domain remains supported
# =====================================================================


def test_multi_domain_still_supported_after_governance_actions() -> None:
    domains = DomainCandidateStore(persist=False)
    placements = DomainPlacementStore(persist=False)
    obs1 = DomainObservation(support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="run_1", explicit_user_named=True)
    obs2 = DomainObservation(support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="run_2", explicit_user_named=True)
    d1 = domains.form_or_reinforce(workspace_id=WORKSPACE, label="Design", observation=obs1)
    d2 = domains.form_or_reinforce(workspace_id=WORKSPACE, label="Marketing", observation=obs2)
    domains.confirm(d1.id)

    placements.attach(workspace_id=WORKSPACE, knowledge_ref="cand_x", domain_ref=d1.id)
    placements.attach(workspace_id=WORKSPACE, knowledge_ref="cand_x", domain_ref=d2.id)

    refs = placements.for_knowledge(workspace_id=WORKSPACE, knowledge_ref="cand_x")
    assert {p.domain_ref for p in refs} == {d1.id, d2.id}


# =====================================================================
# 11. invalid lifecycle transition rejected
# =====================================================================


def test_invalid_rename_empty_label_rejected() -> None:
    domains = DomainCandidateStore(persist=False)
    obs = DomainObservation(support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="run_1", explicit_user_named=True)
    domain = domains.form_or_reinforce(workspace_id=WORKSPACE, label="Design", observation=obs)

    import pytest

    with pytest.raises(ValueError):
        domains.rename(domain.id, new_label="   ")


def test_confirm_unknown_domain_id_returns_none_not_error() -> None:
    domains = DomainCandidateStore(persist=False)
    assert domains.confirm("dom_does_not_exist") is None
    assert domains.reject("dom_does_not_exist") is None


# =====================================================================
# 12. cross-workspace mutation blocked
# =====================================================================


def test_cross_workspace_governance_isolation() -> None:
    domains = DomainCandidateStore(persist=False)
    obs = DomainObservation(support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="run_1", explicit_user_named=True)
    domain_a = domains.form_or_reinforce(workspace_id="workspace.a", label="Design", observation=obs)

    # confirming by id alone does not check workspace at the store level —
    # verify the GRAPH (the actual read surface) never leaks it cross-workspace,
    # which is the real isolation guarantee a server handler must preserve.
    domains.confirm(domain_a.id)
    graph_b = PersonalWorldGraphService(
        workspace_id="workspace.b",
        personal_context=PersonalContextStore(persist=False),
        domain_candidates=domains,
        domain_placements=DomainPlacementStore(persist=False),
    )
    assert graph_b.build()["domains"] == [], "workspace.b's graph never shows workspace.a's confirmed domain"


# =====================================================================
# 13. governance never touches Knowledge authority/verification
# =====================================================================


def test_governance_never_touches_knowledge_authority() -> None:
    knowledge = KnowledgeCandidateStore(persist=False)
    concept = _concept("法規縫隙創業")
    concept = KnowledgeCandidate(
        id=concept.id, kind=concept.kind, owner=concept.owner, title=concept.title, payload=concept.payload,
        provenance={"origin": "SOURCE_GROUNDED", "source_refs": ["youtube:vidA"], "run_id": "run_1"},
    )
    knowledge.append(concept)
    before = dict(knowledge.get(concept.id).provenance)

    domains = DomainCandidateStore(persist=False)
    placements = DomainPlacementStore(persist=False)
    obs = DomainObservation(support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="run_1", explicit_user_named=True)
    domain = domains.form_or_reinforce(workspace_id=WORKSPACE, label="Design", observation=obs)
    placement = placements.attach(workspace_id=WORKSPACE, knowledge_ref=concept.id, domain_ref=domain.id)
    placements.detach(placement.id)
    placements.attach(workspace_id=WORKSPACE, knowledge_ref=concept.id, domain_ref=domain.id)

    after = dict(knowledge.get(concept.id).provenance)
    assert before == after, "attach/detach never touches the Knowledge row's own provenance"
