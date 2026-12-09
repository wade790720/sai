"""SAI-555: a later file that the model maps onto an existing concept becomes one of its sources,
whichever way the model says so. No model is called; growth answers come from a fake router."""

from __future__ import annotations

from pathlib import Path

from sai.cognition.candidates import KnowledgeCandidate, KnowledgeCandidateStore
from sai.cognition.growth import GrowthEventStore
from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
from sai.runtime.growth_service import GrowthService
from tests.test_living_003 import TEST_GRANT, FakeRouter, concept, proposal
from tests.test_living_004r1 import build_workspace


def _grow(
    tmp_path: Path,
    store: KnowledgeCandidateStore,
    payload,
    source_ref: str,
    run_id: str,
    knowledge: WorkspaceKnowledgeStore | None = None,
):
    service = GrowthService(
        workspace_id="workspace.local-default",
        candidates=store,
        growth=GrowthEventStore(persist=True, persist_dir=tmp_path / "grow"),
        router=FakeRouter(payload),
        enabled=True,
        knowledge=knowledge,
    )
    return service.from_activated_source(
        grant=TEST_GRANT,
        run_id=run_id,
        text="the two-person rule covers kiln firing and glaze mixing",
        source_ref=source_ref,
        title=source_ref,
        authority="USER_SUPPLIED",
    )


def _first(tmp_path: Path) -> tuple[KnowledgeCandidateStore, KnowledgeCandidate]:
    store = KnowledgeCandidateStore(persist=True, persist_dir=tmp_path / "cand")
    out = _grow(
        tmp_path,
        store,
        proposal(concepts=[concept("Two-person rule", origin="SOURCE_GROUNDED")]),
        "file:aaaa",
        "ingest-a",
    )
    [first] = out.created
    assert first.source_refs == ["file:aaaa"]
    return store, first


def _stored(cid: str, tmp_path: Path) -> KnowledgeCandidate:
    """Read back from disk, so the merge is stored and not only held in memory."""
    stored = KnowledgeCandidateStore(persist=True, persist_dir=tmp_path / "cand").get(cid)
    assert stored is not None
    return stored


def _refs(cid: str, tmp_path: Path) -> list[str]:
    return list(_stored(cid, tmp_path).source_refs)


def _reuse(first: KnowledgeCandidate, ref: str | None = None):
    return proposal(concepts=[concept("Two-person rule", origin="SOURCE_GROUNDED", use_existing=ref or first.id)])


def test_use_existing_adds_the_second_file(tmp_path: Path) -> None:
    store, first = _first(tmp_path)
    out = _grow(tmp_path, store, _reuse(first), "file:bbbb", "ingest-b")
    assert out.rejected == []
    assert _refs(first.id, tmp_path) == ["file:aaaa", "file:bbbb"]


def test_use_existing_by_concept_id_adds_the_second_file(tmp_path: Path) -> None:
    store, first = _first(tmp_path)
    _grow(tmp_path, store, _reuse(first, first.payload["id"]), "file:bbbb", "ingest-b")
    assert _refs(first.id, tmp_path) == ["file:aaaa", "file:bbbb"]


def test_strengthen_adds_the_second_file(tmp_path: Path) -> None:
    store, first = _first(tmp_path)
    item = {"target": first.id, "note": "held up again", "origin": "SOURCE_GROUNDED", "rationale": "second file"}
    out = _grow(tmp_path, store, proposal(strengthen=[item]), "file:bbbb", "ingest-b")
    assert [c.kind.value for c in out.created] == ["REINFORCEMENT"]
    assert _refs(first.id, tmp_path) == ["file:aaaa", "file:bbbb"]


def test_same_name_on_a_confirmed_concept_adds_the_second_file(tmp_path: Path) -> None:
    store, first = _first(tmp_path)
    store.set_status(first.id, "CONFIRMED")
    _grow(
        tmp_path,
        store,
        proposal(concepts=[concept("Two-person rule", origin="SOURCE_GROUNDED")]),
        "file:bbbb",
        "ingest-b",
    )
    stored = _stored(first.id, tmp_path)
    assert stored.source_refs == ["file:aaaa", "file:bbbb"]
    assert stored.status == "CONFIRMED"


def test_same_name_on_a_candidate_adds_the_second_file(tmp_path: Path) -> None:
    store, first = _first(tmp_path)
    _grow(
        tmp_path,
        store,
        proposal(concepts=[concept("Two-person rule", origin="SOURCE_GROUNDED")]),
        "file:bbbb",
        "ingest-b",
    )
    assert _refs(first.id, tmp_path) == ["file:aaaa", "file:bbbb"]


def test_the_same_file_again_is_not_added_twice(tmp_path: Path) -> None:
    store, first = _first(tmp_path)
    rows = len(store._file().read_text(encoding="utf-8").splitlines())
    _grow(tmp_path, store, _reuse(first), "file:aaaa", "ingest-a2")
    assert _refs(first.id, tmp_path) == ["file:aaaa"]
    after = len(store._file().read_text(encoding="utf-8").splitlines())
    assert after == rows, "nothing new to cite writes no row"


def test_use_existing_on_an_activated_bundle_concept_writes_nothing(tmp_path: Path) -> None:
    knowledge = WorkspaceKnowledgeStore(persist_dir=build_workspace(tmp_path / "ws"))
    store = KnowledgeCandidateStore(persist=True, persist_dir=tmp_path / "cand")
    reuse = proposal(concepts=[concept("Cash Flow", origin="SOURCE_GROUNDED", use_existing="concept.cash_flow")])
    out = _grow(tmp_path, store, reuse, "file:bbbb", "ingest-b", knowledge=knowledge)
    assert out.rejected == []
    assert store.list(limit=100) == []


def test_a_merged_away_concept_cites_on_the_kept_one(tmp_path: Path) -> None:
    store, kept = _first(tmp_path)
    other = proposal(concepts=[concept("Four-eyes principle", origin="SOURCE_GROUNDED")])
    [dropped] = _grow(tmp_path, store, other, "file:cccc", "ingest-c").created
    store.merge(kept.id, [dropped.id])
    reuse = proposal(concepts=[concept("Four-eyes principle", origin="SOURCE_GROUNDED", use_existing=dropped.id)])
    _grow(tmp_path, store, reuse, "file:bbbb", "ingest-b")
    item = {"target": dropped.id, "note": "held up again", "origin": "SOURCE_GROUNDED", "rationale": "fourth file"}
    _grow(tmp_path, store, proposal(strengthen=[item]), "file:dddd", "ingest-d")
    assert _refs(kept.id, tmp_path) == ["file:aaaa", "file:cccc", "file:bbbb", "file:dddd"]


def test_a_rejected_keep_after_a_merge_gets_no_source(tmp_path: Path) -> None:
    store, kept = _first(tmp_path)
    other = proposal(concepts=[concept("Four-eyes principle", origin="SOURCE_GROUNDED")])
    [dropped] = _grow(tmp_path, store, other, "file:cccc", "ingest-c").created
    store.merge(kept.id, [dropped.id])
    store.set_status(kept.id, "REJECTED")
    before = _refs(kept.id, tmp_path)
    rows = len(store._file().read_text(encoding="utf-8").splitlines())
    reuse = proposal(concepts=[concept("Four-eyes principle", origin="SOURCE_GROUNDED", use_existing=dropped.id)])
    _grow(tmp_path, store, reuse, "file:bbbb", "ingest-b")
    assert _refs(kept.id, tmp_path) == before
    assert len(store._file().read_text(encoding="utf-8").splitlines()) == rows
    item = {"target": dropped.id, "note": "held up again", "origin": "SOURCE_GROUNDED", "rationale": "fourth file"}
    _grow(tmp_path, store, proposal(strengthen=[item]), "file:dddd", "ingest-d")
    assert _refs(kept.id, tmp_path) == before
    assert _stored(kept.id, tmp_path).status == "REJECTED"
