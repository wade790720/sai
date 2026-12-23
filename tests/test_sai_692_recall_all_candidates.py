"""Recall reads every candidate, however many newer rows the store holds."""

from __future__ import annotations

import pytest

from sai.cognition.candidates import CandidateKind, KnowledgeCandidate, KnowledgeCandidateStore
from sai.cognition.universe import UniverseRef
from sai.runtime.candidate_recall import retrieve_candidates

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
