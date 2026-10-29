"""KNOWLEDGE-MERGE-001: the same concept, under another wording, is one candidate."""

from sai.cognition.candidates import CandidateKind, KnowledgeCandidate, KnowledgeCandidateStore
from sai.cognition.universe import UniverseRef
from sai.knowledge.concept_key import concept_key, same_concept


def test_key_folds_case_width_punctuation_and_traditional():
    assert concept_key("Machine Learning") == concept_key("machine-learning")
    assert concept_key("定價") == concept_key("定价")
    assert concept_key("ＡＩ") == concept_key("ai")
    assert concept_key("定價") != concept_key("成本")
    assert concept_key("---") == ""
    assert same_concept("AI", "人工智慧")
    assert same_concept("人工智能", "人工智慧")
    assert not same_concept("---", "---")


def _concept(title: str, *, refs: list[str] | None = None) -> KnowledgeCandidate:
    return KnowledgeCandidate(
        kind=CandidateKind.CONCEPT,
        owner=UniverseRef.for_workspace("workspace.local-default"),
        title=title,
        payload={"canonical_name": title, "aliases": []},
        provenance={"origin": "USER_STATEMENT", "run_id": "run-key"},
        source_refs=list(refs or []),
    )


def test_synonym_create_reinforces_the_existing_candidate():
    store = KnowledgeCandidateStore(persist=False)
    first = store.append(_concept("定價", refs=["source.a"]))
    second = store.append(_concept("定价", refs=["source.b"]))
    assert second.id == first.id
    concepts = store.list(kind=CandidateKind.CONCEPT)
    assert len(concepts) == 1
    assert concepts[0].source_refs == ["source.a", "source.b"]
    assert concepts[0].metadata["synonym_hits"] == 1
    assert "定价" in concepts[0].payload["aliases"]


def test_the_same_wording_on_another_run_stays_its_own_candidate():
    """Owner 2026-10-27: the same wording on another run reinforces the existing candidate.

    This replaces TRACK-A, which deduped only inside one run. Same-run retries still
    collapse through _find_same_run_candidate. A different workspace stays its own row.
    """
    store = KnowledgeCandidateStore(persist=False)
    first = store.append(_concept("Cash Flow", refs=["source.a"]))
    second = store.append(KnowledgeCandidate(
        kind=CandidateKind.CONCEPT,
        owner=UniverseRef.for_workspace("workspace.local-default"),
        title="Cash Flow",
        payload={"canonical_name": "Cash Flow", "aliases": []},
        provenance={"origin": "USER_STATEMENT", "run_id": "run-other"},
        run_id="run-other",
        source_refs=["source.b"],
    ))
    assert second.id == first.id
    kept = store.list(kind=CandidateKind.CONCEPT)
    assert len(kept) == 1
    assert kept[0].source_refs == ["source.a", "source.b"]


def test_a_different_universe_stays_separate():
    store = KnowledgeCandidateStore(persist=False)
    here = store.append(_concept("定價"))
    other = store.append(KnowledgeCandidate(
        kind=CandidateKind.CONCEPT,
        owner=UniverseRef.for_workspace("workspace.other"),
        title="定价",
        payload={"canonical_name": "定价"},
        provenance={"origin": "USER_STATEMENT", "run_id": "run-key"},
    ))
    assert other.id != here.id
    assert len(store.list(kind=CandidateKind.CONCEPT)) == 2


def test_symbols_that_carry_meaning_stay_in_the_key():
    """Acceptance 2026-10-29: C++ and C were one key."""
    assert not same_concept("C++", "C")
    assert not same_concept("C#", "C")
    assert not same_concept("F#", "F")
    assert not same_concept("C++", "C#")
    # the old equivalences still hold
    assert same_concept("Ｃ＋＋", "c++")
    assert same_concept("c#", "Ｃ＃")
    assert same_concept("「定價」", "定价")
    assert same_concept("#定價", "定价")
    assert same_concept("Machine-Learning!", "machine learning")
