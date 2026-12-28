import json
import threading
from pathlib import Path
from uuid import uuid4

import pytest
import yaml

from sai.knowledge import workspace_store
from sai.knowledge.models import Concept, KnowledgeScope, KnowledgeScopeKind
from sai.knowledge.workspace_store import (
    WorkspaceKnowledgeError,
    WorkspaceKnowledgeStore,
    archive_promoted_bundle,
    promote_bundle,
)
from sai.runtime.domain_placement import DomainPlacementStore
from tests.knowledge.test_merge import _bundle, _two_bundles
from tests.merged_concepts import live_concept

SCOPE = "workspace.local-default"
DEST = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=SCOPE)


def _files(root: Path) -> dict[str, str]:
    return {p.name: p.read_text(encoding="utf-8") for p in (root / SCOPE).iterdir()}


def _assert_unmerged(store: WorkspaceKnowledgeStore, placements: DomainPlacementStore) -> None:
    drop = live_concept(store, "concept.drop", scope_id=SCOPE)
    assert drop is not None and drop.id == "concept.drop"
    assert store.resolve_id(SCOPE, "concept.drop") == "concept.drop"
    keep = live_concept(store, "concept.keep", scope_id=SCOPE)
    assert keep is not None and "定价" not in keep.aliases
    assert placements.for_knowledge(workspace_id=SCOPE, knowledge_ref="concept.keep") == []


def test_a_merge_whose_bundle_write_fails_changes_nothing_and_a_retry_succeeds(tmp_path: Path, monkeypatch):
    _bundle(tmp_path, SCOPE)
    store = WorkspaceKnowledgeStore(persist_dir=tmp_path)
    placements = DomainPlacementStore(persist=False)
    placements.attach(workspace_id=SCOPE, knowledge_ref="concept.drop", domain_ref="domain.books")
    before = _files(tmp_path)

    def refuse(scope_id, bundle):
        raise OSError("injected: bundle write failed")

    with monkeypatch.context() as patch:
        patch.setattr(store, "_write_bundle", refuse)
        with pytest.raises(OSError):
            store.merge_concepts(scope_id=SCOPE, keep="concept.keep", drop=["concept.drop"], placements=placements)

    _assert_unmerged(store, placements)
    assert _files(tmp_path) == before
    assert not (tmp_path / SCOPE / "merges.jsonl").exists()

    result = store.merge_concepts(scope_id=SCOPE, keep="concept.keep", drop=["concept.drop"], placements=placements)
    assert result["citation_count"] == 5
    assert store.resolve_id(SCOPE, "concept.drop") == "concept.keep"
    assert [p.id for p in placements.for_knowledge(workspace_id=SCOPE, knowledge_ref="concept.keep")] == result[
        "placement_ids"
    ]
    assert len((tmp_path / SCOPE / "merges.jsonl").read_text(encoding="utf-8").splitlines()) == 1


def test_a_merge_that_fails_on_its_second_bundle_puts_the_first_back(tmp_path: Path, monkeypatch):
    _two_bundles(tmp_path, SCOPE, ["s1"])
    store = WorkspaceKnowledgeStore(persist_dir=tmp_path)
    placements = DomainPlacementStore(persist=False)
    real = store._write_bundle
    calls = []

    def second_fails(scope_id, bundle):
        calls.append(bundle.id)
        if len(calls) == 2:
            raise OSError("injected: second bundle write failed")
        real(scope_id, bundle)

    with monkeypatch.context() as patch:
        patch.setattr(store, "_write_bundle", second_fails)
        with pytest.raises(OSError):
            store.merge_concepts(scope_id=SCOPE, keep="concept.keep", drop=["concept.drop"], placements=placements)

    _assert_unmerged(store, placements)
    assert not (tmp_path / SCOPE / "merges.jsonl").exists()
    _assert_unmerged(WorkspaceKnowledgeStore(persist_dir=tmp_path), placements)

    store.merge_concepts(scope_id=SCOPE, keep="concept.keep", drop=["concept.drop"])
    again = WorkspaceKnowledgeStore(persist_dir=tmp_path)
    assert again.stats()["skipped_files"] == 0
    keep = live_concept(again, "concept.drop", scope_id=SCOPE)
    assert keep is not None and keep.source_refs == ["s1", "s2"]


def _stage(root: Path, run: str, source: str, *concepts: Concept) -> None:
    stage = root / "staging" / run
    stage.mkdir(parents=True, exist_ok=True)
    doc = {
        "id": f"bundle.staging.{run}",
        "version": "0.1",
        "title": run,
        "created_at": "2026-12-17T00:00:00+00:00",
        "scope": {"kind": "staging", "id": f"staging.{run}"},
        "sources": [
            {
                "id": source,
                "type": "SOURCE",
                "source_kind": "ARTICLE",
                "title": source,
                "metadata": {"reading_id": uuid4().hex},
            }
        ],
        "concepts": [concept.model_dump(mode="json") for concept in concepts],
    }
    (stage / "staged_bundle.yaml").write_text(yaml.safe_dump(doc, allow_unicode=True), encoding="utf-8")


def _promote(root: Path, run: str) -> None:
    promote_bundle(run, destination_scope=DEST, staging_root=root / "staging", workspace_root=root / "ws")


def _merged_pair(root: Path) -> WorkspaceKnowledgeStore:
    _stage(root, "a", "s1", Concept(id="concept.keep", canonical_name="定價", aliases=["甲"], source_refs=["s1"]))
    _stage(root, "b", "s2", Concept(id="concept.drop", canonical_name="定价", source_refs=["s2"]))
    _promote(root, "a")
    _promote(root, "b")
    store = WorkspaceKnowledgeStore(persist_dir=root / "ws")
    store.merge_concepts(scope_id=SCOPE, keep="concept.keep", drop=["concept.drop"])
    return store


def test_activating_a_merged_bundle_again_keeps_the_merge(tmp_path: Path):
    store = _merged_pair(tmp_path)
    _promote(tmp_path, "a")
    _promote(tmp_path, "b")

    for loaded in (store, WorkspaceKnowledgeStore(persist_dir=tmp_path / "ws")):
        loaded.reload()
        assert loaded.stats()["skipped_files"] == 0
        keep = live_concept(loaded, "concept.drop", scope_id=SCOPE)
        assert keep is not None and keep.id == "concept.keep"
        assert keep.aliases == ["甲", "定价"]
        assert keep.source_refs == ["s1", "s2"]
        assert keep.metadata["citation_count"] == 2
        dropped = [c for b in loaded.list_bundles(scope_id=SCOPE) for c in b.concepts if c.id == "concept.drop"]
        assert [c.metadata.get("merged_into") for c in dropped] == ["concept.keep"]


def test_activating_a_merged_bundle_again_is_refused_when_the_live_file_cannot_be_read(tmp_path: Path):
    _merged_pair(tmp_path)
    live = tmp_path / "ws" / SCOPE / "bundle.workspace.a.yaml"
    live.write_text("concepts: [", encoding="utf-8")

    with pytest.raises(WorkspaceKnowledgeError, match="merge"):
        _promote(tmp_path, "a")
    assert live.read_text(encoding="utf-8") == "concepts: ["


def _unmerged_pair(root: Path) -> WorkspaceKnowledgeStore:
    _stage(root, "a", "s1", Concept(id="concept.keep", canonical_name="定價", source_refs=["s1"]))
    _stage(root, "b", "s2", Concept(id="concept.drop", canonical_name="定价", source_refs=["s2"]))
    _promote(root, "a")
    _promote(root, "b")
    return WorkspaceKnowledgeStore(persist_dir=root / "ws")


def test_a_merge_before_the_reload_that_follows_an_archive_leaves_the_bundle_archived(tmp_path: Path):
    store = _unmerged_pair(tmp_path)
    live = tmp_path / "ws" / SCOPE / "bundle.workspace.a.yaml"
    assert archive_promoted_bundle("a", destination_scope=DEST, workspace_root=tmp_path / "ws")

    with pytest.raises(WorkspaceKnowledgeError, match="concept not found"):
        store.merge_concepts(scope_id=SCOPE, keep="concept.keep", drop=["concept.drop"])

    assert not live.exists()
    assert not (tmp_path / "ws" / SCOPE / "merges.jsonl").exists()
    store.reload()
    assert [b.id for b in store.list_bundles(scope_id=SCOPE)] == ["bundle.workspace.b"]


def test_a_merge_before_the_reload_that_follows_a_repeat_activation_keeps_the_new_text(tmp_path: Path):
    store = _unmerged_pair(tmp_path)
    _stage(
        tmp_path,
        "a",
        "s1",
        Concept(id="concept.keep", canonical_name="定價", source_refs=["s1"]),
        Concept(id="concept.added", canonical_name="新", source_refs=["s1"]),
    )
    _promote(tmp_path, "a")

    store.merge_concepts(scope_id=SCOPE, keep="concept.keep", drop=["concept.drop"])

    for loaded in (store, WorkspaceKnowledgeStore(persist_dir=tmp_path / "ws")):
        loaded.reload()
        assert live_concept(loaded, "concept.added", scope_id=SCOPE) is not None
        keep = live_concept(loaded, "concept.drop", scope_id=SCOPE)
        assert keep is not None and keep.id == "concept.keep" and keep.source_refs == ["s1", "s2"]


@pytest.mark.parametrize("writer", ["merge", "promote", "archive"])
def test_a_merge_an_activation_or_an_archive_waits_for_a_reload_in_progress(tmp_path: Path, monkeypatch, writer: str):
    _stage(tmp_path, "a", "s1", Concept(id="concept.keep", canonical_name="定價", source_refs=["s1"]))
    _stage(tmp_path, "b", "s1", Concept(id="concept.drop", canonical_name="定价", source_refs=["s1"]))
    _stage(tmp_path, "c", "s3", Concept(id="concept.new", canonical_name="價格", source_refs=["s3"]))
    _promote(tmp_path, "a")
    _promote(tmp_path, "b")
    store = WorkspaceKnowledgeStore(persist_dir=tmp_path / "ws")

    scanning, go_on = threading.Event(), threading.Event()
    real = workspace_store.load_knowledge_bundle

    def held_scan(path, **kwargs):
        bundle = real(path, **kwargs)
        if threading.current_thread() is reload_thread:
            scanning.set()
            go_on.wait(10)
        return bundle

    def write() -> None:
        if writer == "merge":
            store.merge_concepts(scope_id=SCOPE, keep="concept.keep", drop=["concept.drop"])
        elif writer == "promote":
            _promote(tmp_path, "c")
        else:
            archive_promoted_bundle("b", destination_scope=DEST, workspace_root=tmp_path / "ws")

    monkeypatch.setattr(workspace_store, "load_knowledge_bundle", held_scan)
    reload_thread = threading.Thread(target=store.reload)
    write_thread = threading.Thread(target=write)
    reload_thread.start()
    assert scanning.wait(10)
    write_thread.start()
    write_thread.join(1)
    finished_beside_the_reload = not write_thread.is_alive()
    go_on.set()
    reload_thread.join(10)
    write_thread.join(10)

    assert not finished_beside_the_reload
    if writer == "merge":
        keep = live_concept(store, "concept.drop", scope_id=SCOPE)
        assert keep is not None and keep.id == "concept.keep" and "定价" in keep.aliases
        on_disk = json.dumps(yaml.safe_load((tmp_path / "ws" / SCOPE / "bundle.workspace.a.yaml").read_text("utf-8")))
        assert "\\u5b9a\\u4ef7" in on_disk
    else:
        store.reload()
        ids = [b.id for b in store.list_bundles(scope_id=SCOPE)]
        expected = ["a", "b", "c"] if writer == "promote" else ["a"]
        assert ids == [f"bundle.workspace.{run}" for run in expected]
