"""KNOWLEDGE-MERGE-001: an explicit merge keeps placements, citations and a log."""

import json
from pathlib import Path

import yaml

from sai.cognition.candidates import CandidateKind, KnowledgeCandidate, KnowledgeCandidateStore
from sai.cognition.universe import UniverseRef
from sai.knowledge.models import (
    Claim,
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
        claims=[Claim(id="claim.one", statement="A claim that stays with the concept.")],
        concepts=[
            Concept(
                id="concept.keep", canonical_name="定價", aliases=["甲"], source_refs=["s1"],
                metadata={"citation_count": 2},
            ),
            Concept(
                id="concept.drop", canonical_name="定价", aliases=["丙"], source_refs=["s2"],
                claim_refs=["claim.one"], metadata={"citation_count": 3},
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
    # Already split, and still two until someone merges them.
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
    assert keep.claim_refs == ["claim.one"]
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
    # Different keys: creating them does not merge them.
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
