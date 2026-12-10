"""KNOWLEDGE-MERGE-001: an explicit merge keeps placements, citations and a log."""

import json
from pathlib import Path

import yaml

from sai.cognition.candidates import CandidateKind, KnowledgeCandidate, KnowledgeCandidateStore
from sai.cognition.universe import UniverseRef
from sai.knowledge.loader import load_knowledge_bundle
from sai.knowledge.models import (
    Concept,
    KnowledgeBundle,
    KnowledgeScope,
    KnowledgeScopeKind,
    Source,
    SourceKind,
)
from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
from sai.runtime.domain_placement import DomainPlacementStore


def _bundle(root: Path, scope_id: str) -> None:
    scope = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=scope_id)
    bundle = KnowledgeBundle(
        id="bundle.merge",
        scope=scope,
        created_at="2026-10-26T00:00:00+00:00",
        sources=[
            Source(id="s1", source_kind=SourceKind.ARTICLE, title="One"),
            Source(id="s2", source_kind=SourceKind.ARTICLE, title="Two"),
        ],
        concepts=[
            Concept(
                id="concept.keep", canonical_name="定價", aliases=["甲"], source_refs=["s1"],
                metadata={"citation_count": 2},
            ),
            Concept(
                id="concept.drop", canonical_name="定价", aliases=["丙"], source_refs=["s2"],
                metadata={"citation_count": 3},
            ),
        ],
    )
    folder = root / scope_id
    folder.mkdir(parents=True)
    (folder / "bundle.merge.yaml").write_text(
        yaml.safe_dump(bundle.model_dump(mode="json"), allow_unicode=True),
        encoding="utf-8",
    )


def test_workspace_merge_keeps_citations_placements_and_the_log(tmp_path: Path):
    scope = "workspace.local-default"
    _bundle(tmp_path, scope)
    store = WorkspaceKnowledgeStore(persist_dir=tmp_path)
    assert store.suggest_merges(scope_id=scope) == [{"key": "定价", "ids": ["concept.keep", "concept.drop"]}]
    assert len(store.get_concept("concept.keep", scope_id=scope).source_refs) == 1

    placements = DomainPlacementStore(persist=False)
    placements.attach(workspace_id=scope, knowledge_ref="concept.drop", domain_ref="domain.books")
    result = store.merge_concepts(
        scope_id=scope, keep="concept.keep", drop=["concept.drop"], placements=placements,
    )

    assert result["citation_count"] == 5
    assert result["source_refs"] == ["s1", "s2"]
    keep = store.get_concept("concept.drop", scope_id=scope)
    assert keep is not None and keep.id == "concept.keep"
    assert keep.metadata["citation_count"] == 5
    assert "丙" in keep.aliases and "定价" in keep.aliases
    assert store.suggest_merges(scope_id=scope) == []
    domains = [p.domain_ref for p in placements.for_knowledge(workspace_id=scope, knowledge_ref="concept.keep")]
    assert domains == ["domain.books"]

    log = (tmp_path / scope / "merges.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert len(log) == 1
    row = json.loads(log[0])
    assert row["keep"] == "concept.keep" and row["drop"] == ["concept.drop"] and row["citation_count"] == 5

    reloaded = WorkspaceKnowledgeStore(persist_dir=tmp_path)
    assert reloaded.resolve_id(scope, "concept.drop") == "concept.keep"
    again = reloaded.get_concept("concept.drop", scope_id=scope)
    assert again is not None and again.id == "concept.keep"


def test_candidate_merge_redirects_lookup_and_sums_citations():
    owner = UniverseRef.for_workspace("workspace.local-default")
    store = KnowledgeCandidateStore(persist=False)
    keep = store.append(KnowledgeCandidate(
        kind=CandidateKind.CONCEPT, owner=owner, title="成本",
        payload={"canonical_name": "成本", "aliases": []},
        provenance={"origin": "USER_STATEMENT", "run_id": "run-a"},
        source_refs=["s1"], metadata={"citation_count": 2},
    ))
    drop = store.append(KnowledgeCandidate(
        kind=CandidateKind.CONCEPT, owner=owner, title="費用",
        payload={"canonical_name": "費用", "aliases": ["花費"]},
        provenance={"origin": "USER_STATEMENT", "run_id": "run-b"},
        source_refs=["s2"], metadata={"citation_count": 3},
    ))
    assert drop.id != keep.id
    result = store.merge(keep.id, [drop.id])
    assert result["citation_count"] == 5
    assert store.resolve(drop.id).id == keep.id
    assert "花費" in store.get(keep.id).payload["aliases"]
    live = [c for c in store.list(kind=CandidateKind.CONCEPT) if not (c.metadata or {}).get("merged_into")]
    assert len(live) == 1


def test_workspace_merge_refuses_a_bad_drop_list_and_changes_nothing(tmp_path: Path):
    import pytest

    from sai.knowledge.workspace_store import WorkspaceKnowledgeError

    scope = "workspace.local-default"
    _bundle(tmp_path, scope)
    store = WorkspaceKnowledgeStore(persist_dir=tmp_path)
    files = {p.name: p.read_text(encoding="utf-8") for p in (tmp_path / scope).iterdir()}
    for drop in (["concept.drop", "concept.nope"], ["concept.drop", "concept.drop"], ["concept.drop", "concept.keep"]):
        with pytest.raises(WorkspaceKnowledgeError):
            store.merge_concepts(scope_id=scope, keep="concept.keep", drop=drop)
        assert {p.name: p.read_text(encoding="utf-8") for p in (tmp_path / scope).iterdir()} == files
        assert store.get_concept("concept.drop", scope_id=scope).id == "concept.drop"
        assert "定价" not in store.get_concept("concept.keep", scope_id=scope).aliases


def _write(root: Path, scope_id: str, bundle_id: str, sources: list[str], concepts: list[Concept]) -> Path:
    bundle = KnowledgeBundle(
        id=bundle_id,
        scope=KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=scope_id),
        created_at="2026-12-10T00:00:00+00:00",
        sources=[Source(id=sid, source_kind=SourceKind.ARTICLE, title=sid) for sid in sources],
        concepts=concepts,
    )
    path = root / scope_id / f"{bundle_id}.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(bundle.model_dump(mode="json"), allow_unicode=True), encoding="utf-8")
    return path


def _two_bundles(root: Path, scope_id: str, keep_refs: list[str]) -> Path:
    _write(root, scope_id, "bundle.b", ["s2"], [Concept(id="concept.drop", canonical_name="定价", source_refs=["s2"])])
    return _write(
        root, scope_id, "bundle.a", ["s1"], [Concept(id="concept.keep", canonical_name="定價", source_refs=keep_refs)]
    )


def _keep_refs(store: WorkspaceKnowledgeStore, scope_id: str) -> list[str]:
    keep = store.get_concept("concept.keep", scope_id=scope_id)
    assert keep is not None
    return keep.source_refs


def test_a_merge_across_bundles_keeps_every_bundle_loadable(tmp_path: Path):
    scope = "workspace.local-default"
    _two_bundles(tmp_path, scope, ["s1"])
    store = WorkspaceKnowledgeStore(persist_dir=tmp_path)
    result = store.merge_concepts(scope_id=scope, keep="concept.keep", drop=["concept.drop"])
    assert result["source_refs"] == ["s1", "s2"]
    assert _keep_refs(store, scope) == ["s1", "s2"]
    load_knowledge_bundle(tmp_path / scope / "bundle.a.yaml", validate=True)

    reloaded = WorkspaceKnowledgeStore(persist_dir=tmp_path)
    assert reloaded.stats()["skipped_files"] == 0
    assert {b.id for b in reloaded.list_bundles(scope_id=scope)} == {"bundle.a", "bundle.b"}
    keep = reloaded.get_concept("concept.drop", scope_id=scope)
    assert keep is not None and keep.id == "concept.keep" and keep.source_refs == ["s1", "s2"]

    _write(
        tmp_path, scope, "bundle.c", ["s3"], [Concept(id="concept.third", canonical_name="價格", source_refs=["s3"])]
    )
    reloaded.reload()
    reloaded.merge_concepts(scope_id=scope, keep="concept.keep", drop=["concept.third"])
    again = WorkspaceKnowledgeStore(persist_dir=tmp_path)
    assert again.stats()["skipped_files"] == 0
    assert _keep_refs(again, scope) == ["s1", "s2", "s3"]


def test_a_bundle_broken_by_an_earlier_cross_bundle_merge_loads_again(tmp_path: Path):
    scope = "workspace.local-default"
    broken = _two_bundles(tmp_path, scope, ["s1", "s2"])
    log = tmp_path / scope / "merges.jsonl"
    log.write_text(
        json.dumps({"keep": "concept.keep", "drop": ["concept.drop"], "source_refs": ["s1", "s2"]}) + "\n",
        encoding="utf-8",
    )
    before = {p.name: p.read_text(encoding="utf-8") for p in (tmp_path / scope).iterdir()}

    store = WorkspaceKnowledgeStore(persist_dir=tmp_path)
    assert store.stats()["skipped_files"] == 0
    assert _keep_refs(store, scope) == ["s1", "s2"]
    assert {p.name: p.read_text(encoding="utf-8") for p in (tmp_path / scope).iterdir()} == before
    assert broken.exists()


def test_a_source_ref_no_merge_explains_still_skips_the_bundle(tmp_path: Path):
    scope = "workspace.local-default"
    _two_bundles(tmp_path, scope, ["s1", "s2"])
    store = WorkspaceKnowledgeStore(persist_dir=tmp_path)
    assert store.stats()["skipped_files"] == 1
    assert store.get_concept("concept.keep", scope_id=scope) is None


def test_a_merged_source_ref_no_merge_gave_is_dropped_on_load(tmp_path: Path, caplog):
    scope = "workspace.local-default"
    _two_bundles(tmp_path, scope, ["s1"])
    WorkspaceKnowledgeStore(persist_dir=tmp_path).merge_concepts(
        scope_id=scope, keep="concept.keep", drop=["concept.drop"]
    )
    path = tmp_path / scope / "bundle.a.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    data["concepts"][0]["metadata"]["merged_source_refs"] = ["s2", "typo"]
    data["concepts"].append({"id": "concept.other", "canonical_name": "售價", "source_refs": ["s1"]})
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")

    store = WorkspaceKnowledgeStore(persist_dir=tmp_path)
    assert store.stats()["skipped_files"] == 0
    assert _keep_refs(store, scope) == ["s1", "s2"]
    assert "typo" in caplog.text

    _write(
        tmp_path, scope, "bundle.c", ["s3"], [Concept(id="concept.third", canonical_name="價格", source_refs=["s3"])]
    )
    store.reload()
    store.merge_concepts(scope_id=scope, keep="concept.other", drop=["concept.third"])
    keep = yaml.safe_load(path.read_text(encoding="utf-8"))["concepts"][0]
    assert "typo" in keep["metadata"]["merged_source_refs"]
    assert "typo" not in keep["source_refs"]
