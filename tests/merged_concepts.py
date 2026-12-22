"""Test queries over merged concepts, read through the store's public methods."""

from __future__ import annotations

from sai.knowledge.models import Concept
from sai.knowledge.workspace_store import WorkspaceKnowledgeStore


def live_concepts(store: WorkspaceKnowledgeStore, scope_id: str) -> list[Concept]:
    """The concepts of a scope that still answer as themselves."""
    return [
        concept
        for bundle in store.list_bundles(scope_id=scope_id)
        for concept in bundle.concepts
        if not (concept.metadata or {}).get("merged_into") and store.resolve_id(scope_id, concept.id) == concept.id
    ]


def live_concept(store: WorkspaceKnowledgeStore, concept_id: str, *, scope_id: str) -> Concept | None:
    """The concept an id answers as after merges, or None when it is gone."""
    target = store.resolve_id(scope_id, concept_id)
    return next((c for c in live_concepts(store, scope_id) if c.id == target), None)
