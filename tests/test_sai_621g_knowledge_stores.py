"""A candidate merge that fails part way, a merge whose keep left the store, copies stamped under
different UTC offsets, and two growth runs at once."""

from __future__ import annotations

import hashlib
import json
import threading
from pathlib import Path

import pytest
import yaml

from sai.cognition import candidates as candidates_module
from sai.cognition.candidates import CandidateKind, KnowledgeCandidate, KnowledgeCandidateStore
from sai.cognition.growth_engine import GrowthOutcome
from sai.cognition.universe import UniverseRef
from sai.errors import PersistenceError
from sai.knowledge.ingestion.collection import CollectionService
from sai.knowledge.models import Concept
from sai.knowledge.workspace_store import WorkspaceKnowledgeStore, archive_promoted_bundle
from sai.runtime.domain_placement import DomainPlacementStore
from sai.runtime.growth_service import GrowthService
from tests.knowledge.test_merge_durability import DEST, SCOPE, _merged_pair, _promote, _stage

OWNER = UniverseRef.for_workspace(SCOPE)


def _concept(store: KnowledgeCandidateStore, title: str, ref: str, citations: int) -> KnowledgeCandidate:
    return store.append(
        KnowledgeCandidate(
            kind=CandidateKind.CONCEPT,
            owner=OWNER,
            title=title,
            payload={"canonical_name": title, "aliases": []},
            provenance={"origin": "USER_STATEMENT"},
            source_refs=[ref],
            metadata={"citation_count": citations},
        )
    )


def _three(tmp_path: Path) -> tuple[KnowledgeCandidateStore, list[str]]:
    store = KnowledgeCandidateStore(persist_dir=tmp_path)
    rows = [_concept(store, "成本", "s1", 2), _concept(store, "費用", "s2", 3), _concept(store, "開銷", "s3", 4)]
    return store, [row.id for row in rows]


def _rows(store: KnowledgeCandidateStore, ids: list[str]) -> list[dict]:
    return [row.model_dump() for row in map(store.get, ids) if row is not None]


def _answers_as(store: KnowledgeCandidateStore, candidate_id: str) -> str:
    found = store.resolve(candidate_id)
    assert found is not None
    return found.id


@pytest.mark.parametrize("failing_write", [1, 2, 3])
def test_a_candidate_merge_whose_write_fails_part_way_changes_nothing_and_a_retry_completes(
    tmp_path: Path, monkeypatch, failing_write: int
):
    store, ids = _three(tmp_path)
    keep, first, second = ids
    before = _rows(store, ids)
    real = candidates_module.append_jsonl_line
    calls = []

    def fail_once(path, line):
        calls.append(line)
        if len(calls) == failing_write:
            raise OSError("injected: disk full")
        return real(path, line)

    with monkeypatch.context() as patch:
        patch.setattr(candidates_module, "append_jsonl_line", fail_once)
        with pytest.raises(PersistenceError):
            store.merge(keep, [first, second])

    for loaded in (store, KnowledgeCandidateStore(persist_dir=tmp_path)):
        assert _rows(loaded, ids) == before
        assert len(before) == 3 and _answers_as(loaded, first) == first and _answers_as(loaded, second) == second

    result = store.merge(keep, [first, second])
    assert result["citation_count"] == 9
    again = KnowledgeCandidateStore(persist_dir=tmp_path)
    kept = _rows(again, [keep])[0]
    assert kept["metadata"]["citation_count"] == 9 and kept["payload"]["aliases"] == ["費用", "開銷"]
    assert _answers_as(again, first) == keep and _answers_as(again, second) == keep


def test_a_candidate_merge_whose_placement_copy_fails_changes_no_row_and_a_retry_completes(tmp_path: Path, monkeypatch):
    store, ids = _three(tmp_path)
    keep, first, second = ids
    before = _rows(store, ids)
    placements = DomainPlacementStore(persist=False)
    placements.attach(workspace_id=SCOPE, knowledge_ref=second, domain_ref="domain.books")

    def refuse(**kwargs):
        raise OSError("injected: placement write failed")

    with monkeypatch.context() as patch:
        patch.setattr(placements, "attach", refuse)
        with pytest.raises(OSError):
            store.merge(keep, [first, second], placements=placements, workspace_id=SCOPE)
    assert _rows(KnowledgeCandidateStore(persist_dir=tmp_path), ids) == before
    assert _rows(store, ids) == before

    result = store.merge(keep, [first, second], placements=placements, workspace_id=SCOPE)
    assert [p.id for p in placements.for_knowledge(workspace_id=SCOPE, knowledge_ref=keep)] == result["placement_ids"]
    assert result["citation_count"] == 9


def _answers_as_itself(store: WorkspaceKnowledgeStore) -> None:
    assert store.get_concept("concept.keep", scope_id=SCOPE) is None
    drop = store.get_concept("concept.drop", scope_id=SCOPE)
    assert drop is not None and drop.id == "concept.drop" and drop.source_refs == ["s2"]
    assert store.resolve_id(SCOPE, "concept.drop") == "concept.drop"
    assert drop.status is None and "merged_into" not in drop.metadata
    assert [c.id for c in store._live_concepts(SCOPE)] == ["concept.other", "concept.drop"]


def test_a_dropped_concept_answers_again_when_a_reread_source_no_longer_has_the_keep(tmp_path: Path):
    store = _merged_pair(tmp_path)
    _stage(tmp_path, "a", "s1", Concept(id="concept.other", canonical_name="價格", source_refs=["s1"]))
    _promote(tmp_path, "a")

    for loaded in (store, WorkspaceKnowledgeStore(persist_dir=tmp_path / "ws")):
        loaded.reload()
        assert loaded.stats()["skipped_files"] == 0
        _answers_as_itself(loaded)


def test_the_merge_holds_again_when_the_keep_comes_back(tmp_path: Path):
    store = _merged_pair(tmp_path)
    _stage(tmp_path, "a", "s1", Concept(id="concept.other", canonical_name="價格", source_refs=["s1"]))
    _promote(tmp_path, "a")
    store.reload()
    _stage(tmp_path, "c", "s3", Concept(id="concept.keep", canonical_name="定價", source_refs=["s3"]))
    _promote(tmp_path, "c")
    store.reload()

    keep = store.get_concept("concept.drop", scope_id=SCOPE)
    assert keep is not None and keep.id == "concept.keep"


def test_a_dropped_concept_answers_again_when_the_keep_bundle_is_archived(tmp_path: Path):
    store = _merged_pair(tmp_path)
    assert archive_promoted_bundle("a", destination_scope=DEST, workspace_root=tmp_path / "ws")
    store.reload()

    drop = store.get_concept("concept.drop", scope_id=SCOPE)
    assert drop is not None and drop.id == "concept.drop"


def _stored_concepts(root: Path) -> dict[str, dict]:
    files = sorted((root / "ws" / SCOPE).glob("*.yaml"))
    docs = [yaml.safe_load(file.read_text(encoding="utf-8")) for file in files]
    return {concept["id"]: concept for doc in docs for concept in doc["concepts"]}


def _marked_live(store: WorkspaceKnowledgeStore) -> list[str]:
    """What discovery, the retriever and growth read as live: they look only at the concept's own marks."""
    return [
        concept.id
        for bundle in store.list_bundles(scope_id=SCOPE)
        for concept in bundle.concepts
        if concept.status != "MERGED" and not concept.metadata.get("merged_into")
    ]


def test_a_merge_made_while_a_keep_is_gone_leaves_the_earlier_merge_in_the_file(tmp_path: Path):
    _stage(tmp_path, "a", "s1", Concept(id="concept.keep", canonical_name="定價", source_refs=["s1"]))
    _stage(
        tmp_path,
        "b",
        "s2",
        Concept(id="concept.drop", canonical_name="定价", source_refs=["s2"]),
        Concept(id="concept.x", canonical_name="折扣", source_refs=["s2"]),
        Concept(id="concept.y", canonical_name="折讓", source_refs=["s2"]),
    )
    _promote(tmp_path, "a")
    _promote(tmp_path, "b")
    store = WorkspaceKnowledgeStore(persist_dir=tmp_path / "ws")
    store.merge_concepts(scope_id=SCOPE, keep="concept.keep", drop=["concept.drop"])
    _stage(tmp_path, "a", "s1", Concept(id="concept.other", canonical_name="價格", source_refs=["s1"]))
    _promote(tmp_path, "a")

    store.merge_concepts(scope_id=SCOPE, keep="concept.y", drop=["concept.x"])

    for loaded in (store, WorkspaceKnowledgeStore(persist_dir=tmp_path / "ws")):
        drop = loaded.get_concept("concept.drop", scope_id=SCOPE)
        assert drop is not None and drop.id == "concept.drop"
        assert _marked_live(loaded) == ["concept.other", "concept.drop", "concept.y"]
    stored = _stored_concepts(tmp_path)["concept.drop"]
    assert stored["metadata"]["merged_into"] == "concept.keep" and stored["status"] == "MERGED"

    _stage(tmp_path, "c", "s3", Concept(id="concept.keep", canonical_name="定價", source_refs=["s3"]))
    _promote(tmp_path, "c")
    back = WorkspaceKnowledgeStore(persist_dir=tmp_path / "ws")
    answer = back.get_concept("concept.drop", scope_id=SCOPE)
    assert answer is not None and answer.id == "concept.keep"
    assert _marked_live(back) == ["concept.other", "concept.y", "concept.keep"]


def test_a_copy_of_the_dropped_id_in_another_bundle_keeps_its_own_marks(tmp_path: Path):
    """Concept ids are name slugs, so another source can hold its own concept.drop that nobody merged."""
    store = _merged_pair(tmp_path)
    _stage(
        tmp_path,
        "c",
        "s3",
        Concept(id="concept.drop", canonical_name="定价", source_refs=["s3"], status="CANDIDATE"),
        Concept(id="concept.x", canonical_name="折扣", source_refs=["s3"]),
        Concept(id="concept.y", canonical_name="折讓", source_refs=["s3"]),
    )
    _promote(tmp_path, "c")
    _stage(tmp_path, "a", "s1", Concept(id="concept.other", canonical_name="價格", source_refs=["s1"]))
    _promote(tmp_path, "a")

    store.merge_concepts(scope_id=SCOPE, keep="concept.y", drop=["concept.x"])

    files = sorted((tmp_path / "ws" / SCOPE).glob("*.yaml"))
    copies = {
        concept["source_refs"][0]: concept
        for doc in (yaml.safe_load(file.read_text(encoding="utf-8")) for file in files)
        for concept in doc["concepts"]
        if concept["id"] == "concept.drop"
    }
    assert copies["s2"]["metadata"]["merged_into"] == "concept.keep" and copies["s2"]["status"] == "MERGED"
    assert "merged_into" not in copies["s3"].get("metadata", {}) and copies["s3"]["status"] == "CANDIDATE"
    in_memory = [
        concept.status
        for bundle in store.list_bundles(scope_id=SCOPE)
        for concept in bundle.concepts
        if concept.id == "concept.drop" and concept.source_refs == ["s3"]
    ]
    assert in_memory == ["CANDIDATE"]


def test_a_revived_concept_merged_elsewhere_follows_the_new_merge(tmp_path: Path):
    store = _merged_pair(tmp_path)
    _stage(tmp_path, "a", "s1", Concept(id="concept.other", canonical_name="價格", source_refs=["s1"]))
    _promote(tmp_path, "a")

    store.merge_concepts(scope_id=SCOPE, keep="concept.other", drop=["concept.drop"])

    assert _stored_concepts(tmp_path)["concept.drop"]["metadata"]["merged_into"] == "concept.other"
    _stage(tmp_path, "c", "s3", Concept(id="concept.keep", canonical_name="定價", source_refs=["s3"]))
    _promote(tmp_path, "c")
    back = WorkspaceKnowledgeStore(persist_dir=tmp_path / "ws")
    assert back.resolve_id(SCOPE, "concept.drop") == "concept.other"
    assert _marked_live(back) == ["concept.other", "concept.keep"]


def _collection(root: Path, name: str, at: str, sha: str, run_id: str) -> None:
    state = {
        "id": name,
        "workspace_id": SCOPE,
        "status": "INVENTORIED",
        "inventoried_at": at,
        "files": {"book.md": {"sha": sha}},
        "items": [{"status": "STAGED", "run_id": run_id, "path": "book.md"}],
    }
    folder = root / "state"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.json").write_text(json.dumps(state), encoding="utf-8")


def test_the_first_copy_is_the_earliest_in_time_across_utc_offsets(tmp_path: Path):
    service = CollectionService(root=tmp_path)
    # 01:00 UTC, stamped in Taipei; as text it sorts after the 02:00 UTC stamp below.
    _collection(tmp_path, "col_taipei", "2026-12-17T09:00:00+08:00", "abc", "run_first")
    _collection(tmp_path, "col_utc", "2026-12-17T02:00:00+00:00", "abc", "run_second")
    _collection(tmp_path, "col_unstamped", "", "def", "run_unstamped")
    _collection(tmp_path, "col_stamped", "2026-12-17T02:00:00+00:00", "def", "run_stamped")

    prior = service._prior_copies(SCOPE, "col_new")

    assert prior["abc"]["run_id"] == "run_first"
    assert prior["def"]["run_id"] == "run_unstamped"


def test_the_latest_revision_at_a_path_is_the_latest_in_time_across_utc_offsets(tmp_path: Path):
    service = CollectionService(root=tmp_path)
    _collection(tmp_path, "col_taipei", "2026-12-17T09:00:00+08:00", "abc", "run_first")
    _collection(tmp_path, "col_utc", "2026-12-17T02:00:00+00:00", "xyz", "run_second")

    prior = service._prior_copies(SCOPE, "col_new")

    latest = next(row for key, row in prior.items() if key.startswith("path:"))
    assert latest["run_id"] == "run_second"


def _same_stripe_run_ids() -> tuple[str, str]:
    """Two run ids the 64-lock table this replaced put on one lock."""
    first = "ing_run_0"
    stripe = hashlib.sha256(first.encode()).digest()[0] % 64
    for n in range(1, 10_000):
        other = f"ing_run_{n}"
        if hashlib.sha256(other.encode()).digest()[0] % 64 == stripe:
            return first, other
    raise AssertionError("no second run id on that stripe")


def _service_with_a_held_model_call(
    monkeypatch, held_run: str
) -> tuple[GrowthService, threading.Event, threading.Event, list[str]]:
    svc = GrowthService(workspace_id=SCOPE, enabled=True, conversation_enabled=True)
    in_model_call, let_go = threading.Event(), threading.Event()
    passes: list[str] = []

    def run(growth_input, **kwargs):
        passes.append(growth_input.run_id)
        if growth_input.run_id == held_run and len(passes) == 1:
            in_model_call.set()
            assert let_go.wait(10)
        return GrowthOutcome(ran=True)

    monkeypatch.setattr(svc, "run", run)
    return svc, in_model_call, let_go, passes


GRANT = {"provider": "alpha", "chain": ["a1"]}


def test_a_growth_run_does_not_wait_for_another_runs_model_call(monkeypatch):
    slow, quick = _same_stripe_run_ids()
    svc, in_model_call, let_go, _passes = _service_with_a_held_model_call(monkeypatch, slow)
    done: list[GrowthOutcome] = []

    first = threading.Thread(
        target=lambda: svc.from_activated_source(run_id=slow, text="t", source_ref="web:a", grant=GRANT)
    )
    second = threading.Thread(
        target=lambda: done.append(svc.from_activated_source(run_id=quick, text="t", source_ref="web:b", grant=GRANT))
    )
    first.start()
    assert in_model_call.wait(10)
    second.start()
    second.join(3)
    finished_beside_the_held_call = not second.is_alive()
    let_go.set()
    first.join(10)
    second.join(10)

    assert finished_beside_the_held_call
    assert done and done[0].ran


def test_a_second_call_for_the_same_run_waits_for_the_first(monkeypatch):
    svc, in_model_call, let_go, passes = _service_with_a_held_model_call(monkeypatch, "ing_run_same")

    def call():
        svc.from_conversation(thread_id="t", run_id="ing_run_same", user_text="u", assistant_text="a")

    first, second = threading.Thread(target=call), threading.Thread(target=call)
    first.start()
    assert in_model_call.wait(10)
    second.start()
    second.join(0.5)
    started_beside_the_first = len(passes) > 1
    let_go.set()
    first.join(10)
    second.join(10)

    assert not started_beside_the_first
    assert passes == ["ing_run_same", "ing_run_same"]
    assert not svc._runs_in_flight


def test_a_growth_pass_that_raises_lets_the_next_call_for_that_run_in(monkeypatch):
    svc = GrowthService(workspace_id=SCOPE, enabled=True, conversation_enabled=True)

    def boom(growth_input, **kwargs):
        raise RuntimeError("injected: model call failed")

    monkeypatch.setattr(svc, "run", boom)
    with pytest.raises(RuntimeError):
        svc.from_activated_source(run_id="ing_run_raises", text="t", source_ref="web:a", grant=GRANT)
    assert not svc._runs_in_flight

    monkeypatch.setattr(svc, "run", lambda growth_input, **kwargs: GrowthOutcome(ran=True))
    done: list[GrowthOutcome] = []
    retry = threading.Thread(
        target=lambda: done.append(
            svc.from_activated_source(run_id="ing_run_raises", text="t", source_ref="web:a", grant=GRANT)
        ),
        daemon=True,
    )
    retry.start()
    retry.join(10)
    assert done and done[0].ran
