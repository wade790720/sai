"""LIVING-003-LIVE-002 — Confirmed Knowledge -> live Universe projection.

Candidate --confirm--> same object, now CONFIRMED. Never a second object.

    lifecycle_of()     PROVISIONAL vs CONFIRMED — display grouping only,
                        `status` stays the one source of truth.
    project_knowledge_nodes()  now excludes REJECTED too (rule 7).
    A stored galaxy_id loads and is not region membership.

Storage and CognitivePlane are unchanged — this is the projection boundary,
same as LIVING-003-LIVE-001.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from sai.cognition.candidates import CandidateKind, KnowledgeCandidate, KnowledgeCandidateStore
from sai.cognition.projection import (
    LIFECYCLE_CONFIRMED,
    LIFECYCLE_PROVISIONAL,
    is_visible_universe_node,
    lifecycle_of,
    project_knowledge_node,
    project_knowledge_nodes,
)
from sai.cognition.universe import PersonalUniverse, UniverseRef
from tests.test_living_003 import concept, conversation, proposal, service


def _grown_pair(tmp_path: Path):
    """The real live-smoke shape: 價值閉環 + 假性完備, one reinforcement."""
    svc = service(
        tmp_path,
        proposal(
            concepts=[concept("價值閉環"), concept("假性完備")],
            strengthen=[
                {
                    "target": "價值閉環",
                    "note": "從原則延伸到產品決策",
                    "origin": "ASSISTANT_INFERENCE",
                    "rationale": "reusable",
                }
            ],
        ),
    )
    svc.run(conversation("價值閉環與假性完備"))
    return svc


# ---------------------------------------------------------------- 1, 6, 7


def test_two_concepts_one_reinforcement_is_exactly_two_nodes(tmp_path: Path) -> None:
    svc = _grown_pair(tmp_path)
    nodes = svc.list_knowledge_nodes()
    assert len(nodes) == 2
    assert {n["title"] for n in nodes} == {"價值閉環", "假性完備"}


def test_reinforcement_never_a_node(tmp_path: Path) -> None:
    svc = _grown_pair(tmp_path)
    raw = svc.list_candidates()
    reinforce = next(c for c in raw if c["kind"] == "REINFORCEMENT")
    nodes = svc.list_knowledge_nodes()
    assert reinforce["id"] not in {n["id"] for n in nodes}


def test_challenge_never_a_node(tmp_path: Path) -> None:
    svc = service(
        tmp_path,
        proposal(
            concepts=[concept("Scarcity")],
            challenge=[
                {
                    "target": "Scarcity",
                    "summary": "pushback observed",
                    "origin": "PERSONAL_OBSERVATION",
                    "rationale": "a counterexample",
                }
            ],
        ),
    )
    svc.run(conversation("scarcity"))
    raw = svc.list_candidates()
    challenge = next(c for c in raw if c["kind"] == "EVIDENCE")
    nodes = svc.list_knowledge_nodes()
    assert challenge["id"] not in {n["id"] for n in nodes}
    assert len(nodes) == 1  # the Scarcity concept only


# --------------------------------------------------------------- 2, 3, 4, 5


def test_candidate_concept_is_provisional(tmp_path: Path) -> None:
    svc = _grown_pair(tmp_path)
    node = next(n for n in svc.list_knowledge_nodes() if n["title"] == "價值閉環")
    assert node["status"] == "CANDIDATE"
    assert node["lifecycle"] == LIFECYCLE_PROVISIONAL


def test_confirm_preserves_the_same_node_id(tmp_path: Path) -> None:
    svc = _grown_pair(tmp_path)
    before = next(n for n in svc.list_knowledge_nodes() if n["title"] == "價值閉環")
    confirmed = svc.confirm(before["id"])
    assert confirmed["id"] == before["id"]
    assert confirmed["status"] == "CONFIRMED"
    assert confirmed["lifecycle"] == LIFECYCLE_CONFIRMED
    assert confirmed["title"] == "價值閉環"


def test_confirmed_node_survives_reprojection(tmp_path: Path) -> None:
    """Real smoke shape: confirm, then read the universe again — same id,
    same title, no duplicate, on every subsequent read (a page refresh)."""
    svc = _grown_pair(tmp_path)
    before = next(n for n in svc.list_knowledge_nodes() if n["title"] == "價值閉環")
    svc.confirm(before["id"])

    for _ in range(3):  # three "refreshes"
        nodes = svc.list_knowledge_nodes()
        matches = [n for n in nodes if n["id"] == before["id"]]
        assert len(matches) == 1
        assert matches[0]["status"] == "CONFIRMED"
        assert matches[0]["lifecycle"] == LIFECYCLE_CONFIRMED


def test_confirmed_node_survives_a_persisted_store_reload(tmp_path: Path) -> None:
    """Not just the same in-memory object — a fresh store load from the same
    JSONL directory (what an actual runtime restart does) sees it too.
    `service()` points its stores at `tmp_path / "cand"` / `"grow"`, so a
    second call against the same `tmp_path` is exactly that: a reload."""
    svc = _grown_pair(tmp_path)
    before = next(n for n in svc.list_knowledge_nodes() if n["title"] == "價值閉環")
    svc.confirm(before["id"])

    reloaded = service(tmp_path, proposal())
    nodes = reloaded.list_knowledge_nodes()
    matches = [n for n in nodes if n["id"] == before["id"]]
    assert len(matches) == 1
    assert matches[0]["status"] == "CONFIRMED"


def test_rejected_concept_absent_from_universe(tmp_path: Path) -> None:
    svc = _grown_pair(tmp_path)
    other = next(n for n in svc.list_knowledge_nodes() if n["title"] == "假性完備")
    svc.reject(other["id"], reason="not useful here")
    ids = {n["id"] for n in svc.list_knowledge_nodes()}
    assert other["id"] not in ids
    # The projection-level rule, independent of the service:
    raw = [c for c in svc.candidates.list(owner=svc.ref, limit=100) if c.id == other["id"]]
    assert raw and raw[0].status == "REJECTED"
    assert not is_visible_universe_node(raw[0])


# --------------------------------------------------------------------- 8, 9


def test_live_nodes_need_no_region_list_on_the_universe(tmp_path: Path) -> None:
    svc = _grown_pair(tmp_path)
    assert "galaxies" not in PersonalUniverse.model_fields
    assert svc.list_knowledge_nodes()


# -------------------------------------------------------------- 10, 11 placement


def test_grown_concept_has_no_invented_region(tmp_path: Path) -> None:
    """Growth does not file a concept into a region by itself."""
    svc = _grown_pair(tmp_path)
    node = next(n for n in svc.list_knowledge_nodes() if n["title"] == "價值閉環")
    assert node.get("galaxy_id") is None
    assert "placement" not in node
    svc.confirm(node["id"])
    confirmed = next(n for n in svc.list_knowledge_nodes() if n["id"] == node["id"])
    assert confirmed.get("galaxy_id") is None
    assert "placement" not in confirmed


def test_legacy_galaxy_id_loads_and_is_ignored(tmp_path: Path) -> None:
    """An old candidate row with galaxy_id still loads. Nothing files it by that id."""
    ref = UniverseRef.default()
    row = KnowledgeCandidate(
        id="cand_legacy_galaxy",
        kind=CandidateKind.CONCEPT,
        owner=ref,
        title="Loss Aversion",
        status="CONFIRMED",
        galaxy_id="galaxy.marketing",
        payload={"id": "concept.loss", "canonical_name": "Loss Aversion"},
        provenance={"origin": "CONVERSATION"},
    )
    store = KnowledgeCandidateStore(persist=True, persist_dir=tmp_path / "c")
    store.append(row)
    reloaded = KnowledgeCandidateStore(persist=True, persist_dir=tmp_path / "c")
    loaded = reloaded.get("cand_legacy_galaxy")
    assert loaded is not None
    assert loaded.galaxy_id == "galaxy.marketing"
    node = project_knowledge_node(loaded)
    assert node["id"] == "cand_legacy_galaxy"
    assert node["galaxy_id"] == "galaxy.marketing"
    assert "placement" not in node
    assert "galaxies" not in PersonalUniverse.model_fields


def test_placement_deterministic_across_refresh(tmp_path: Path) -> None:
    svc = _grown_pair(tmp_path)
    node_id = next(n for n in svc.list_knowledge_nodes() if n["title"] == "價值閉環")["id"]
    first = next(n for n in svc.list_knowledge_nodes() if n["id"] == node_id)
    second = next(n for n in svc.list_knowledge_nodes() if n["id"] == node_id)
    assert first["id"] == second["id"]
    assert first["lifecycle"] == second["lifecycle"]
    assert "placement" not in first


# -------------------------------------------------------------------- 12


def test_inspector_keeps_provenance_status_and_growth_history(tmp_path: Path) -> None:
    svc = _grown_pair(tmp_path)
    node = next(n for n in svc.list_knowledge_nodes() if n["title"] == "價值閉環")
    inspected = svc.get_candidate(node["id"])
    assert inspected["status"] == "CANDIDATE"
    assert inspected["provenance"]["origin"] in {"USER_STATEMENT", "user_statement"}
    assert len(inspected["growth_history"]) == 1
    assert inspected["growth_history"][0]["kind"] == "strengthened"
    # No fabricated evidence or relations rode along.
    assert inspected["kind"] == "CONCEPT"

    svc.confirm(node["id"])
    after = svc.get_candidate(node["id"])
    assert after["status"] == "CONFIRMED"
    assert after["lifecycle"] == LIFECYCLE_CONFIRMED
    assert after["metadata"]["approved_by"] == "user"
    assert "approved_at" in after["metadata"]
    # History carried forward — confirming does not erase what came before.
    assert len(after["growth_history"]) == 1


# -------------------------------------------------------------------- 13


def test_confirm_creates_no_growth_event_and_no_delta(tmp_path: Path) -> None:
    """Rule 8: confirmation is governance, not growth."""
    svc = _grown_pair(tmp_path)
    node = next(n for n in svc.list_knowledge_nodes() if n["title"] == "價值閉環")

    totals_before = svc.totals()
    events_before = len(svc.recent_events(limit=100))

    svc.confirm(node["id"])

    assert svc.totals() == totals_before
    assert len(svc.recent_events(limit=100)) == events_before


def test_reject_also_creates_no_growth_event_and_no_delta(tmp_path: Path) -> None:
    svc = _grown_pair(tmp_path)
    node = next(n for n in svc.list_knowledge_nodes() if n["title"] == "假性完備")

    totals_before = svc.totals()
    events_before = len(svc.recent_events(limit=100))

    svc.reject(node["id"], reason="no")

    assert svc.totals() == totals_before
    assert len(svc.recent_events(limit=100)) == events_before


# --------------------------------------------------------------- lifecycle_of


@pytest.mark.parametrize(
    "status,expected",
    [
        ("CANDIDATE", LIFECYCLE_PROVISIONAL),
        ("OBSERVED", LIFECYCLE_PROVISIONAL),
        ("CONFIRMED", LIFECYCLE_CONFIRMED),
    ],
)
def test_lifecycle_of_status_mapping(status: str, expected: str) -> None:
    assert lifecycle_of({"kind": "CONCEPT", "status": status}) == expected


def test_project_knowledge_nodes_excludes_rejected_directly() -> None:
    """The projection function itself, no service involved — REJECTED never
    becomes a node regardless of caller (rule 7)."""
    rows = [
        {"id": "cand_a", "kind": "CONCEPT", "status": "CANDIDATE", "title": "A", "payload": {}},
        {"id": "cand_b", "kind": "CONCEPT", "status": "REJECTED", "title": "B", "payload": {}},
        {"id": "cand_c", "kind": "CONCEPT", "status": "CONFIRMED", "title": "C", "payload": {}},
    ]
    nodes = project_knowledge_nodes(rows)
    ids = {n["id"] for n in nodes}
    assert ids == {"cand_a", "cand_c"}


# ----------------------------------------------------------- non-goals guard


def test_no_cognitive_plane_capability_changes() -> None:
    """This ticket touches projection only — CognitivePlane's verb set is
    exactly what LIVING-001 shipped."""
    from sai.cognition.capabilities import CAPABILITIES

    assert "knowledge.confirm" not in CAPABILITIES
    assert "knowledge.reject" not in CAPABILITIES
    assert "galaxy.propose_promotion" in CAPABILITIES  # unchanged, still human-gated


def test_extraction_prompt_still_knows_nothing_of_galaxies() -> None:
    from sai.cognition.growth_engine import extraction_system_prompt

    assert "galaxy" not in extraction_system_prompt().lower()
