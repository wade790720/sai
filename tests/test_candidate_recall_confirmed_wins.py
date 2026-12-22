"""When two proposals share a title, recall keeps the one that scores higher, so the accepted one wins the tie."""

from __future__ import annotations

from types import SimpleNamespace
from typing import cast

from sai.cognition.candidates import CandidateKind, KnowledgeCandidate, KnowledgeCandidateStore
from sai.cognition.universe import UniverseRef
from sai.runtime.candidate_recall import retrieve_candidates
from sai.vocabulary import CANDIDATE_STATUS, CONFIRMED_STATUS

OWNER = UniverseRef.for_workspace("workspace.local-default")


def _concept(status: str, description: str) -> KnowledgeCandidate:
    return KnowledgeCandidate(
        kind=CandidateKind.CONCEPT,
        owner=OWNER,
        title="Cash flow forecasting",
        status=status,
        payload={"canonical_name": "Cash flow forecasting", "description": description},
    )


def test_the_confirmed_proposal_is_recalled_when_a_newer_unconfirmed_one_has_its_title() -> None:
    newer = _concept(CANDIDATE_STATUS, "a newer guess")
    accepted = _concept(CONFIRMED_STATUS, "what the person accepted")
    # The store lists newest first.
    store = cast(KnowledgeCandidateStore, SimpleNamespace(list=lambda **_kw: [newer, accepted]))

    got = retrieve_candidates(request_text="cash flow forecasting", owner=OWNER, store=store)

    assert [(c.id, c.status) for c in got] == [(accepted.id, CONFIRMED_STATUS)]


def test_of_two_unconfirmed_proposals_with_one_title_the_newer_is_kept() -> None:
    newer, older = _concept(CANDIDATE_STATUS, "newer"), _concept(CANDIDATE_STATUS, "older")
    store = cast(KnowledgeCandidateStore, SimpleNamespace(list=lambda **_kw: [newer, older]))

    got = retrieve_candidates(request_text="cash flow forecasting", owner=OWNER, store=store)

    assert [c.id for c in got] == [newer.id]
