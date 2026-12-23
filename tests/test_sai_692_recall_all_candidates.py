"""Recall reads every candidate, however many newer rows the store holds."""

from __future__ import annotations

import pytest

from sai.cognition.candidates import CandidateKind, KnowledgeCandidate, KnowledgeCandidateStore
from sai.cognition.universe import UniverseRef
from sai.runtime.candidate_recall import retrieve_candidates
from sai.runtime.core import SaiCore
from sai.runtime.schema import SaiRequest

OWNER = UniverseRef.for_workspace("workspace.local-default")


def _row(kind: CandidateKind, title: str, **payload: str) -> KnowledgeCandidate:
    return KnowledgeCandidate(kind=kind, owner=OWNER, title=title, payload=payload)


@pytest.mark.parametrize("newer", [CandidateKind.RELATION, CandidateKind.EVIDENCE, CandidateKind.REINFORCEMENT])
def test_a_candidate_older_than_two_thousand_newer_rows_is_recalled(newer: CandidateKind) -> None:
    store = KnowledgeCandidateStore(persist=False)
    challenge = _row(CandidateKind.EVIDENCE, "a doubt", stance="CHALLENGES", target_ref="concept.cash")
    old = _row(CandidateKind.CONCEPT, "Cash flow forecasting", id="concept.cash")
    for row in (challenge, old):
        store.append(row)
    for n in range(2001):
        store.append(_row(newer, f"unrelated {n}"))

    got = retrieve_candidates(request_text="cash flow forecasting", owner=OWNER, store=store)

    assert [c.id for c in got] == [old.id]
    assert got[0].challenges == {"sai_inference": 1}


@pytest.fixture
def old_rows() -> tuple[SaiCore, KnowledgeCandidate]:
    """A concept and what strengthened and challenged it, all older than 2,001 other rows."""
    core = SaiCore(prefer_mock=True, development_mode=True, workspace_id=OWNER.workspace_id)
    core.growth.candidates = store = KnowledgeCandidateStore(persist=False)
    concept = store.append(_row(CandidateKind.CONCEPT, "Marshwick ledger", id="concept.ledger"))
    store.append(_row(CandidateKind.REINFORCEMENT, "again", target_ref="concept.ledger"))
    store.append(_row(CandidateKind.EVIDENCE, "a doubt", stance="CHALLENGES", target_ref="concept.ledger"))
    for n in range(2001):
        store.append(_row(CandidateKind.RELATION, f"unrelated {n}"))
    return core, concept


def test_the_growth_history_of_an_old_candidate_is_complete(old_rows: tuple[SaiCore, KnowledgeCandidate]) -> None:
    core, concept = old_rows
    opened = core.growth.get_candidate(concept.id)
    confirmed = core.growth.confirm(concept.id)
    for node in (opened, confirmed):
        assert node is not None
        assert sorted(h["kind"] for h in node["growth_history"]) == ["challenged", "strengthened"]


def test_the_title_of_an_old_candidate_stays_out_of_a_web_search(old_rows: tuple[SaiCore, KnowledgeCandidate]) -> None:
    core, concept = old_rows
    texts = core.research_service._private_search_texts(SaiRequest(input="q"), [])
    assert texts is not None and concept.title in texts
