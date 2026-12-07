"""LIVING-003-LIVE-001: Reinforcement Projection Semantics.

A knowledge object, a growth event and a reinforcement record are three different things.

Storage and CognitivePlane are unchanged. Projection is the boundary.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from sai.cognition.candidates import CandidateKind
from sai.cognition.projection import (
    display_title,
    humanize_ref,
    is_growth_event_record,
    is_knowledge_node,
    project_knowledge_nodes,
    project_receipt_created,
    title_leaks_internal_ref,
)
from tests.test_living_003 import conversation, engine_for, proposal, concept, service


def _grow_value_loop(tmp_path: Path):
    engine, _ = engine_for(
        tmp_path,
        proposal(
            concepts=[
                concept("價值閉環"),
                concept("假性完備"),
            ],
            strengthen=[
                {
                    "target": "價值閉環",
                    "note": "從原則延伸到產品決策",
                    "origin": "ASSISTANT_INFERENCE",
                    "rationale": "這個概念從原則延伸到實際產品決策",
                }
            ],
        ),
    )
    return engine.grow(conversation("價值閉環與假性完備"))


def test_emerging_count_excludes_reinforcement(tmp_path: Path) -> None:
    outcome = _grow_value_loop(tmp_path)
    assert outcome.delta.concepts_added == 2
    assert outcome.delta.concepts_strengthened == 1
    assert sum(1 for c in outcome.created if c.kind is CandidateKind.REINFORCEMENT) == 1
    nodes = project_knowledge_nodes(list(outcome.created))
    assert len(nodes) == 2
    titles = {n["title"] for n in nodes}
    assert titles == {"價值閉環", "假性完備"}


def test_reinforcement_is_not_a_knowledge_node(tmp_path: Path) -> None:
    outcome = _grow_value_loop(tmp_path)
    reinforce = next(c for c in outcome.created if c.kind is CandidateKind.REINFORCEMENT)
    assert is_growth_event_record(reinforce)
    assert not is_knowledge_node(reinforce)
    assert reinforce.title.startswith("reinforced:")


def test_internal_reinforced_string_never_in_projection(tmp_path: Path) -> None:
    outcome = _grow_value_loop(tmp_path)
    for node in project_knowledge_nodes(list(outcome.created)):
        assert not title_leaks_internal_ref(node["title"])
        assert "reinforced:" not in node["title"].lower()
        assert not node["title"].startswith("concept.")
    for item in project_receipt_created(list(outcome.created)):
        assert not title_leaks_internal_ref(item["title"])
        assert "reinforced:" not in item["title"].lower()


def test_target_inspector_shows_reinforcement_history(tmp_path: Path) -> None:
    outcome = _grow_value_loop(tmp_path)
    nodes = project_knowledge_nodes(list(outcome.created))
    target = next(n for n in nodes if n["title"] == "價值閉環")
    history = target["growth_history"]
    assert len(history) == 1
    assert history[0]["kind"] == "strengthened"
    assert history[0]["mark"] == "↑"
    assert target.get("recent_changes") == "↑ 這次對話強化"
    assert target["governable"] is True


def test_multiple_reinforcements_still_one_concept_node(tmp_path: Path) -> None:
    engine, plane = engine_for(
        tmp_path,
        proposal(
            concepts=[concept("Scarcity")],
            strengthen=[
                {
                    "target": "Scarcity",
                    "note": "first",
                    "origin": "USER_STATEMENT",
                    "rationale": "seen once",
                },
                {
                    "target": "Scarcity",
                    "note": "second",
                    "origin": "USER_STATEMENT",
                    "rationale": "seen twice",
                },
                {
                    "target": "Scarcity",
                    "note": "third",
                    "origin": "USER_STATEMENT",
                    "rationale": "seen thrice",
                },
            ],
        ),
    )
    outcome = engine.grow(conversation("scarcity again"))
    assert outcome.delta.concepts_strengthened == 3
    nodes = project_knowledge_nodes(list(outcome.created))
    assert len(nodes) == 1
    assert nodes[0]["title"] == "Scarcity"
    assert len(nodes[0]["growth_history"]) == 3
    assert nodes[0]["recent_changes"] == "↑ 已強化 3 次"


def test_challenge_does_not_create_extra_knowledge_node(tmp_path: Path) -> None:
    engine, _ = engine_for(
        tmp_path,
        proposal(
            concepts=[concept("Scarcity")],
            challenge=[
                {
                    "target": "Scarcity",
                    "summary": "too much scarcity produced pushback",
                    "origin": "PERSONAL_OBSERVATION",
                    "rationale": "a counterexample",
                }
            ],
        ),
    )
    outcome = engine.grow(conversation("scarcity"))
    assert outcome.delta.concepts_challenged == 1
    assert outcome.delta.evidence_added == 1
    nodes = project_knowledge_nodes(list(outcome.created))
    assert len(nodes) == 1
    assert nodes[0]["title"] == "Scarcity"
    hist = nodes[0]["growth_history"]
    assert len(hist) == 1
    assert hist[0]["kind"] == "challenged"
    assert not any(n["kind"] == "EVIDENCE" for n in nodes)
    assert not any(
        title_leaks_internal_ref(n["title"]) or n["title"].lower().startswith("challenged:")
        for n in nodes
    )


def test_recent_growth_delta_unchanged(tmp_path: Path) -> None:
    outcome = _grow_value_loop(tmp_path)
    d = outcome.delta
    assert d.concepts_added == 2
    assert d.concepts_strengthened == 1
    receipt = outcome.receipt()
    assert receipt is not None
    assert receipt["delta"]["concepts_added"] == 2
    assert receipt["delta"]["concepts_strengthened"] == 1
    assert len(receipt["created"]) == 2
    assert all(item["kind"] == "CONCEPT" for item in receipt["created"])


def test_confirm_reject_only_on_knowledge_candidate(tmp_path: Path) -> None:
    svc = service(
        tmp_path,
        proposal(
            concepts=[concept("價值閉環")],
            strengthen=[
                {
                    "target": "價值閉環",
                    "note": "again",
                    "origin": "USER_STATEMENT",
                    "rationale": "seen again",
                }
            ],
        ),
    )
    svc.run(conversation("價值閉環"))
    nodes = svc.list_knowledge_nodes()
    assert len(nodes) == 1
    concept_id = nodes[0]["id"]
    assert nodes[0]["governable"] is True

    raw = svc.list_candidates()
    reinforce = next(c for c in raw if c["kind"] == "REINFORCEMENT")
    with pytest.raises(KeyError):
        svc.confirm(reinforce["id"])
    with pytest.raises(KeyError):
        svc.reject(reinforce["id"])

    confirmed = svc.confirm(concept_id)
    assert confirmed["status"] == "CONFIRMED"
    assert confirmed["title"] == "價值閉環"


def test_candidate_lifecycle_unchanged_for_concepts(tmp_path: Path) -> None:
    svc = service(tmp_path, proposal(concepts=[concept("Interest Rate")]))
    svc.run(conversation("rates"))
    cand_id = svc.list_knowledge_nodes()[0]["id"]
    assert svc.get_candidate(cand_id)["status"] == "CANDIDATE"
    svc.reject(cand_id, reason="not useful")
    assert svc.get_candidate(cand_id)["status"] == "REJECTED"


def test_no_cognitive_plane_capability_changes() -> None:
    from sai.cognition.capabilities import CAPABILITIES

    assert "knowledge.strengthen" in CAPABILITIES
    assert "knowledge.confirm" not in CAPABILITIES
    assert "knowledge.reject" not in CAPABILITIES


def test_humanize_ref_hides_internal_prefix() -> None:
    assert humanize_ref("concept.價值閉環") == "價值閉環"
    assert humanize_ref("concept.Scarcity") == "Scarcity"
    assert display_title(
        {
            "kind": "CONCEPT",
            "title": "價值閉環",
            "payload": {"canonical_name": "價值閉環", "id": "concept.價值閉環"},
        }
    ) == "價值閉環"


def test_universe_api_projection_via_service(tmp_path: Path) -> None:
    """What /v1/universe exposes: Emerging nodes only."""
    svc = service(
        tmp_path,
        proposal(
            concepts=[concept("價值閉環"), concept("假性完備")],
            strengthen=[
                {
                    "target": "價值閉環",
                    "note": "notion case",
                    "origin": "ASSISTANT_INFERENCE",
                    "rationale": "classic evidence",
                }
            ],
        ),
    )
    svc.run(conversation("價值閉環與假性完備"))

    nodes = svc.list_knowledge_nodes()
    assert len(nodes) == 2
    titles = {n["title"] for n in nodes}
    assert titles == {"價值閉環", "假性完備"}
    assert all(not title_leaks_internal_ref(n["title"]) for n in nodes)
    totals = svc.totals()
    assert totals["concepts_added"] == 2
    assert totals["concepts_strengthened"] == 1
    assert len(svc.list_candidates()) == 3


def test_old_concepts_stay_in_the_universe_behind_newer_growth_records(tmp_path: Path) -> None:
    """SAI-520: growth records newer than a concept must not push it out of the list."""
    svc = service(tmp_path, proposal(concepts=[concept("價值閉環")]))
    svc.run(conversation("價值閉環"))
    first = svc.candidates.list(owner=svc.ref)[0]
    for i in range(250):
        svc.candidates.append(
            first.model_copy(
                update={"id": f"cand.record{i}", "run_id": f"run{i}", "kind": CandidateKind.REINFORCEMENT}
            )
        )
    assert [n["id"] for n in svc.list_knowledge_nodes()] == [first.id]
    assert [n["id"] for n in svc.list_knowledge_nodes(limit=1)] == [first.id]
