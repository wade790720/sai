"""One conversation forms a region only with separate durable support (formation policy, rule 2):
a Self item or a Concept that names the label and does not come from the same conversation."""

from __future__ import annotations

from sai.cognition.candidates import CandidateKind, KnowledgeCandidate
from sai.cognition.universe import UniverseRef
from sai.runtime.domain_formation import DomainFormationService
from tests.test_world_001b import WORKSPACE, _service, _turn_outcome


def _add_concept(formation: DomainFormationService, title: str) -> KnowledgeCandidate:
    assert formation.knowledge_candidates is not None
    return formation.knowledge_candidates.append(
        KnowledgeCandidate(
            kind=CandidateKind.CONCEPT,
            owner=UniverseRef.for_workspace(WORKSPACE),
            title=title,
            payload={"canonical_name": title},
        )
    )


def test_a_self_item_that_shares_only_a_stopword_is_no_support() -> None:
    context, signals, domains, formation = _service()
    context.create(category="PREFERENCE", title="Coffee", content="a cup of tea in the morning", workspace_id=WORKSPACE)

    result = formation.evaluate_turn(_turn_outcome(signals, label="History of Rome", origin="INFERRED", run_id="run_1"))

    assert result.formed == [] and domains.list_active(workspace_id=WORKSPACE) == []


def test_a_self_item_that_shares_one_word_of_the_label_is_no_support() -> None:
    context, signals, _domains, formation = _service()
    context.create(category="INTEREST", title="Roman roads", content="I like Rome", workspace_id=WORKSPACE)

    result = formation.evaluate_turn(_turn_outcome(signals, label="History of Rome", origin="INFERRED", run_id="run_1"))

    assert result.formed == []


def test_a_guess_written_from_the_same_conversation_is_no_support() -> None:
    context, signals, domains, formation = _service()
    context.create(
        category="INTEREST",
        title="烘焙",
        content="烘焙",
        origin="INFERRED",
        workspace_id=WORKSPACE,
        source_run_ids=["run_1"],
    )

    result = formation.evaluate_turn(_turn_outcome(signals, label="烘焙", origin="INFERRED", run_id="run_1"))

    assert result.formed == [] and domains.list_active(workspace_id=WORKSPACE) == []


def test_a_statement_made_in_the_same_conversation_is_no_second_observation() -> None:
    context, signals, _domains, formation = _service()
    context.create(
        category="VALUE", title="烘焙", content="我喜歡烘焙", workspace_id=WORKSPACE, source_run_ids=["run_1"]
    )

    result = formation.evaluate_turn(_turn_outcome(signals, label="烘焙", origin="INFERRED", run_id="run_1"))

    assert result.formed == []


def test_a_confirmed_self_item_from_an_earlier_conversation_is_support() -> None:
    context, signals, _domains, formation = _service()
    item = context.create(
        category="VALUE", title="烘焙", content="我喜歡烘焙", workspace_id=WORKSPACE, source_run_ids=["run_0"]
    )

    result = formation.evaluate_turn(_turn_outcome(signals, label="烘焙", origin="INFERRED", run_id="run_1"))

    assert [c.supporting_self_refs for c in result.formed] == [[item.id]]


def test_a_concept_that_shares_only_a_stopword_is_no_support() -> None:
    _context, signals, _domains, formation = _service()
    _add_concept(formation, "Theory of Constraints")

    result = formation.evaluate_turn(_turn_outcome(signals, label="History of Rome", origin="INFERRED", run_id="run_1"))

    assert result.formed == []


def test_a_concept_that_names_the_label_is_support() -> None:
    _context, signals, _domains, formation = _service()
    concept = _add_concept(formation, "The history of ancient Rome")

    result = formation.evaluate_turn(_turn_outcome(signals, label="History of Rome", origin="INFERRED", run_id="run_1"))

    assert [c.supporting_knowledge_refs for c in result.formed] == [[concept.id]]


def test_a_concept_older_than_many_others_is_support() -> None:
    _context, signals, _domains, formation = _service()
    oldest = _add_concept(formation, "烘焙溫度")
    for n in range(200):
        _add_concept(formation, f"Topic {n}")

    result = formation.evaluate_turn(_turn_outcome(signals, label="烘焙", origin="INFERRED", run_id="run_1"))

    assert [c.supporting_knowledge_refs for c in result.formed] == [[oldest.id]]
