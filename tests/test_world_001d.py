"""WORLD-001D: Personal World UX & Governance (backend).

Human-only governance: confirm/reject/rename/attach/detach. Every action
keeps the id and the audit history, and never changes Knowledge
authority/verification (KNOWLEDGE-TRUST-001).
"""

from __future__ import annotations

from collections.abc import Callable

from sai.cognition.candidates import CandidateKind, KnowledgeCandidate, KnowledgeCandidateStore
from sai.cognition.universe import UniverseRef
from sai.runtime.domain_candidate import DomainCandidate, DomainCandidateStore, DomainObservation, SupportKind
from sai.runtime.domain_placement import DomainPlacementStore, PlacementObservation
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


def test_confirm_inferred_self_preserves_id_and_provenance() -> None:
    store = PersonalContextStore(persist=False)
    item = store.create(category="VALUE", title="推測", content="使用者似乎重視自主性", origin="INFERRED", workspace_id=WORKSPACE)
    assert item.lifecycle == "CANDIDATE"

    confirmed = store.confirm(item.id)
    assert confirmed is not None
    assert confirmed.id == item.id
    assert confirmed.lifecycle == "CONFIRMED"
    assert confirmed.provenance == item.provenance
    assert confirmed.origin == item.origin == PersonalContextOrigin.INFERRED.value

    again = store.confirm(item.id)
    assert again is not None
    assert again.lifecycle == "CONFIRMED"


def test_reject_inferred_self_excludes_active_context() -> None:
    store = PersonalContextStore(persist=False)
    item = store.create(category="VALUE", title="推測", content="使用者似乎重視自主性", origin="INFERRED", workspace_id=WORKSPACE)
    store.reject(item.id, reason="not accurate")

    active = store.list_active(workspace_id=WORKSPACE)
    assert item.id not in [i.id for i in active]


def test_confirm_domain_preserves_id() -> None:
    domains = DomainCandidateStore(persist=False)
    obs = DomainObservation(support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="run_1", explicit_user_named=True)
    candidate = domains.form_or_reinforce(workspace_id=WORKSPACE, label="Design", observation=obs)
    assert candidate is not None

    confirmed = domains.confirm(candidate.id, workspace_id=WORKSPACE)
    assert confirmed is not None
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
    assert domain is not None
    placements.attach(workspace_id=WORKSPACE, knowledge_ref=concept.id, domain_ref=domain.id)

    domains.reject(domain.id, workspace_id=WORKSPACE, reason="not relevant")
    graph = PersonalWorldGraphService(workspace_id=WORKSPACE, personal_context=PersonalContextStore(persist=False), domain_candidates=domains, domain_placements=placements, knowledge_candidates=knowledge)
    data = graph.build()
    assert all(d["id"] != domain.id for d in data["domains"])
    assert data["placements"] == []
    assert len(placements.list_all(workspace_id=WORKSPACE)) == 1, "audit row survives"


def test_rename_domain_preserves_id_and_placements() -> None:
    domains = DomainCandidateStore(persist=False)
    placements = DomainPlacementStore(persist=False)
    knowledge = KnowledgeCandidateStore(persist=False)
    concept = _concept("信任閉環")
    knowledge.append(concept)
    obs = DomainObservation(support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="run_1", explicit_user_named=True)
    domain = domains.form_or_reinforce(workspace_id=WORKSPACE, label="Design", observation=obs)
    assert domain is not None
    placements.attach(workspace_id=WORKSPACE, knowledge_ref=concept.id, domain_ref=domain.id)

    renamed = domains.rename(domain.id, workspace_id=WORKSPACE, new_label="Product Design")
    assert renamed is not None
    assert renamed.id == domain.id
    assert renamed.label == "Product Design"
    assert "Design" in renamed.aliases

    graph = PersonalWorldGraphService(workspace_id=WORKSPACE, personal_context=PersonalContextStore(persist=False), domain_candidates=domains, domain_placements=placements, knowledge_candidates=knowledge)
    data = graph.build()
    assert data["placements"][0]["domain_ref"] == domain.id, "placement still points at the SAME domain id"
    assert data["domains"][0]["label"] == "Product Design"


def test_rename_collision_refused_not_silently_merged() -> None:
    domains = DomainCandidateStore(persist=False)
    a = domains.form_or_reinforce(workspace_id=WORKSPACE, label="Design", observation=DomainObservation(support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="run_1"))
    assert a is not None
    b = domains.form_or_reinforce(workspace_id=WORKSPACE, label="Marketing", observation=DomainObservation(support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="run_2"))
    assert b is not None

    import pytest

    with pytest.raises(ValueError):
        domains.rename(b.id, workspace_id=WORKSPACE, new_label="Design")

    kept_a = domains.get(a.id, workspace_id=WORKSPACE)
    kept_b = domains.get(b.id, workspace_id=WORKSPACE)
    assert kept_a is not None and kept_a.label == "Design"
    assert kept_b is not None and kept_b.label == "Marketing"


def test_form_or_reinforce_under_old_alias_reinforces_not_duplicates() -> None:
    domains = DomainCandidateStore(persist=False)
    obs = DomainObservation(support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="run_1", explicit_user_named=True)
    domain = domains.form_or_reinforce(workspace_id=WORKSPACE, label="Product Design", observation=obs)
    assert domain is not None
    domains.rename(domain.id, workspace_id=WORKSPACE, new_label="產品設計")

    again = domains.form_or_reinforce(
        workspace_id=WORKSPACE,
        label="Product Design",
        observation=DomainObservation(support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="run_2", explicit_user_named=True),
    )
    assert again is not None

    assert again.id == domain.id, "must reinforce the renamed candidate, not form a new one"
    assert again.label == "產品設計", "the current label survives; the old label is only an alias"
    assert again.observation_count == 2
    assert len(domains.list_active(workspace_id=WORKSPACE)) == 1, "no duplicate domain under the old alias"


def test_manual_attach_creates_explicit_user_placement() -> None:
    domains = DomainCandidateStore(persist=False)
    placements = DomainPlacementStore(persist=False)
    obs = DomainObservation(support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="run_1", explicit_user_named=True)
    domain = domains.form_or_reinforce(workspace_id=WORKSPACE, label="Design", observation=obs)
    assert domain is not None

    placement = placements.attach(workspace_id=WORKSPACE, knowledge_ref="cand_x", domain_ref=domain.id)
    assert placement.explicit is True
    assert placement.lifecycle == "CANDIDATE"
    assert placement.origin_mix.get("EXPLICIT_USER_NAMED") == 1


def test_manual_attach_idempotent() -> None:
    domains = DomainCandidateStore(persist=False)
    placements = DomainPlacementStore(persist=False)
    obs = DomainObservation(support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="run_1", explicit_user_named=True)
    domain = domains.form_or_reinforce(workspace_id=WORKSPACE, label="Design", observation=obs)
    assert domain is not None

    placements.attach(workspace_id=WORKSPACE, knowledge_ref="cand_x", domain_ref=domain.id)
    placements.attach(workspace_id=WORKSPACE, knowledge_ref="cand_x", domain_ref=domain.id)
    placements.attach(workspace_id=WORKSPACE, knowledge_ref="cand_x", domain_ref=domain.id)

    all_rows = [p for p in placements.list_all(workspace_id=WORKSPACE) if p.knowledge_ref == "cand_x" and p.domain_ref == domain.id]
    assert len(all_rows) == 1, "still one placement row, not three"


def test_manual_detach_hides_active_but_preserves_audit() -> None:
    domains = DomainCandidateStore(persist=False)
    placements = DomainPlacementStore(persist=False)
    knowledge = KnowledgeCandidateStore(persist=False)
    concept = _concept("信任閉環")
    knowledge.append(concept)
    obs = DomainObservation(support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="run_1", explicit_user_named=True)
    domain = domains.form_or_reinforce(workspace_id=WORKSPACE, label="Design", observation=obs)
    assert domain is not None
    placement = placements.attach(workspace_id=WORKSPACE, knowledge_ref=concept.id, domain_ref=domain.id)

    detached = placements.detach(placement.id, reason="wrong domain")
    assert detached is not None
    assert detached.lifecycle == "REJECTED"

    graph = PersonalWorldGraphService(workspace_id=WORKSPACE, personal_context=PersonalContextStore(persist=False), domain_candidates=domains, domain_placements=placements, knowledge_candidates=knowledge)
    data = graph.build()
    assert data["placements"] == []
    assert len(placements.list_all(workspace_id=WORKSPACE)) == 1, "row survives, never deleted"

    assert knowledge.get(concept.id) is not None
    assert domains.get(domain.id, workspace_id=WORKSPACE) is not None


def test_reattach_after_detach_revives_placement() -> None:
    domains = DomainCandidateStore(persist=False)
    placements = DomainPlacementStore(persist=False)
    obs = DomainObservation(support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="run_1", explicit_user_named=True)
    domain = domains.form_or_reinforce(workspace_id=WORKSPACE, label="Design", observation=obs)
    assert domain is not None
    placement = placements.attach(workspace_id=WORKSPACE, knowledge_ref="cand_x", domain_ref=domain.id)
    placements.detach(placement.id)

    auto_obs = PlacementObservation(support_kind=SupportKind.INFERRED_CONVERSATION_SIGNAL, observation_ref="run_2")
    still_rejected = placements.record_or_reinforce(workspace_id=WORKSPACE, knowledge_ref="cand_x", domain_ref=domain.id, observation=auto_obs)
    assert still_rejected.lifecycle == "REJECTED"

    revived = placements.attach(workspace_id=WORKSPACE, knowledge_ref="cand_x", domain_ref=domain.id)
    assert revived.lifecycle == "CANDIDATE"
    assert revived.id == placement.id


def test_multi_domain_still_supported_after_governance_actions() -> None:
    domains = DomainCandidateStore(persist=False)
    placements = DomainPlacementStore(persist=False)
    obs1 = DomainObservation(support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="run_1", explicit_user_named=True)
    obs2 = DomainObservation(support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="run_2", explicit_user_named=True)
    d1 = domains.form_or_reinforce(workspace_id=WORKSPACE, label="Design", observation=obs1)
    assert d1 is not None
    d2 = domains.form_or_reinforce(workspace_id=WORKSPACE, label="Marketing", observation=obs2)
    assert d2 is not None
    domains.confirm(d1.id, workspace_id=WORKSPACE)

    placements.attach(workspace_id=WORKSPACE, knowledge_ref="cand_x", domain_ref=d1.id)
    placements.attach(workspace_id=WORKSPACE, knowledge_ref="cand_x", domain_ref=d2.id)

    refs = placements.for_knowledge(workspace_id=WORKSPACE, knowledge_ref="cand_x")
    assert {p.domain_ref for p in refs} == {d1.id, d2.id}


def test_invalid_rename_empty_label_rejected() -> None:
    domains = DomainCandidateStore(persist=False)
    obs = DomainObservation(support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="run_1", explicit_user_named=True)
    domain = domains.form_or_reinforce(workspace_id=WORKSPACE, label="Design", observation=obs)
    assert domain is not None

    import pytest

    with pytest.raises(ValueError):
        domains.rename(domain.id, workspace_id=WORKSPACE, new_label="   ")


def test_confirm_unknown_domain_id_returns_none_not_error() -> None:
    domains = DomainCandidateStore(persist=False)
    assert domains.confirm("dom_does_not_exist", workspace_id=WORKSPACE) is None
    assert domains.reject("dom_does_not_exist", workspace_id=WORKSPACE) is None


def test_cross_workspace_governance_isolation() -> None:
    domains = DomainCandidateStore(persist=False)
    obs = DomainObservation(support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="run_1", explicit_user_named=True)
    domain_a = domains.form_or_reinforce(workspace_id="workspace.a", label="Design", observation=obs)
    assert domain_a is not None

    domains.confirm(domain_a.id, workspace_id="workspace.a")
    graph_b = PersonalWorldGraphService(
        workspace_id="workspace.b",
        personal_context=PersonalContextStore(persist=False),
        domain_candidates=domains,
        domain_placements=DomainPlacementStore(persist=False),
    )
    assert graph_b.build()["domains"] == [], "workspace.b's graph never shows workspace.a's confirmed domain"


def test_a_workspace_cannot_govern_another_workspace_domain() -> None:
    domains = DomainCandidateStore(persist=False)
    obs = DomainObservation(support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="run_1")
    mine = domains.form_or_reinforce(workspace_id="workspace.a", label="Design", observation=obs)
    theirs = domains.form_or_reinforce(workspace_id="workspace.b", label="Baking", observation=obs)
    assert mine is not None and theirs is not None
    before = domains.get(theirs.id, workspace_id="workspace.b")

    assert domains.get(theirs.id, workspace_id="workspace.a") is None
    assert domains.confirm(theirs.id, workspace_id="workspace.a") is None
    assert domains.reject(theirs.id, workspace_id="workspace.a") is None
    assert domains.rename(theirs.id, workspace_id="workspace.a", new_label="Cakes") is None
    assert domains.set_display_name(theirs.id, workspace_id="workspace.a", name="烘焙") is None
    assert domains.get(theirs.id, workspace_id="workspace.b") == before, "workspace.b's domain is unchanged"

    confirmed = domains.confirm(mine.id, workspace_id="workspace.a")
    assert confirmed is not None and confirmed.lifecycle == "CONFIRMED"


def test_listing_domains_never_returns_another_workspaces_rows() -> None:
    import pytest

    domains = DomainCandidateStore(persist=False)
    obs = DomainObservation(support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="run_1")
    domains.form_or_reinforce(workspace_id="workspace.a", label="Design", observation=obs)
    domains.form_or_reinforce(workspace_id="workspace.b", label="Baking", observation=obs)

    listings: tuple[Callable[..., list[DomainCandidate]], ...] = (domains.list_active, domains.list_all)
    for listing in listings:
        with pytest.raises(TypeError):
            listing()
        assert [d.label for d in listing(workspace_id="workspace.a")] == ["Design"]
        assert listing(workspace_id="") == [], "an empty id names no Workspace"


def test_governance_never_touches_knowledge_authority() -> None:
    knowledge = KnowledgeCandidateStore(persist=False)
    concept = _concept("法規縫隙創業")
    concept = KnowledgeCandidate(
        id=concept.id, kind=concept.kind, owner=concept.owner, title=concept.title, payload=concept.payload,
        provenance={"origin": "SOURCE_GROUNDED", "source_refs": ["youtube:vidA"], "run_id": "run_1"},
    )
    knowledge.append(concept)
    stored = knowledge.get(concept.id)
    assert stored is not None
    before = dict(stored.provenance)

    domains = DomainCandidateStore(persist=False)
    placements = DomainPlacementStore(persist=False)
    obs = DomainObservation(support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="run_1", explicit_user_named=True)
    domain = domains.form_or_reinforce(workspace_id=WORKSPACE, label="Design", observation=obs)
    assert domain is not None
    placement = placements.attach(workspace_id=WORKSPACE, knowledge_ref=concept.id, domain_ref=domain.id)
    placements.detach(placement.id)
    placements.attach(workspace_id=WORKSPACE, knowledge_ref=concept.id, domain_ref=domain.id)

    stored = knowledge.get(concept.id)
    assert stored is not None
    after = dict(stored.provenance)
    assert before == after, "attach/detach never touches the Knowledge row's own provenance"


def test_confirm_does_not_revive_a_rejected_domain() -> None:
    domains = DomainCandidateStore(persist=False)
    obs = DomainObservation(
        support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="run_1", explicit_user_named=True
    )
    candidate = domains.form_or_reinforce(workspace_id=WORKSPACE, label="Astrology", observation=obs)
    assert candidate is not None
    domains.reject(candidate.id, workspace_id=WORKSPACE)

    again = domains.confirm(candidate.id, workspace_id=WORKSPACE)
    assert again is not None and again.lifecycle == "REJECTED"
    assert domains.list_active(workspace_id=WORKSPACE) == []
