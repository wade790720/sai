"""The concepts and links that grew from one source of a Library, as its page lists them."""

from __future__ import annotations

from typing import Any

from sai.cognition.projection import display_title, merged_away
from sai.knowledge.independence import KeyResolver
from sai.knowledge.library_fields import refs
from sai.knowledge.personal_only import personal_only
from sai.vocabulary import REJECTED_STATUS


def _linked_candidates(library: Any, keys: set[str]) -> list[Any]:
    if library.candidates is None or not keys:
        return []
    from sai.cognition.universe import UniverseRef

    owner = UniverseRef.for_workspace(library.workspace_id)
    resolver = KeyResolver(find=library._find_source)
    rows = library.candidates.list(owner=owner, limit=100_000)
    live = (c for c in rows if c.status != REJECTED_STATUS and not merged_away(c))
    linked = [c for c in live if set(resolver.candidate_refs(c)) & keys]
    return personal_only(library).candidates(linked)


def grown(library: Any, source_id: str, source: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    keys = set(refs(source_id, source))
    concepts: list[dict[str, Any]] = []
    candidates: list[dict[str, Any]] = []
    linked = _linked_candidates(library, keys)
    names = _concept_names(library) if any(c.kind.value == "RELATION" for c in linked) else {}
    for candidate in linked:
        item = {
            "id": candidate.id,
            "title": display_title(candidate),  # never the internal "reinforced: cand_…" label
            "kind": candidate.kind.value,
            "status": candidate.status,
            "revision": int((candidate.metadata or {}).get("revision") or 0),
        }
        if candidate.kind.value == "RELATION":
            # Owner 2026-10-28: a relation shows as two names and a type, never "concept.x RELATED_TO concept.y".
            pay = candidate.payload or {}
            item["relation"] = {
                "from": _ref_name(library, pay.get("source_ref"), names),
                "to": _ref_name(library, pay.get("target_ref"), names),
                "type": str(pay.get("relation_type") or "RELATED_TO"),
            }
        (concepts if candidate.kind.value == "CONCEPT" else candidates).append(item)
    if library.knowledge is not None:
        known = {item["id"] for item in concepts}
        for bundle in library.knowledge.list_bundles(scope_id=library.workspace_id):
            for concept in bundle.concepts:
                if concept.id in known or concept.status == "MERGED" or source_id not in (concept.source_refs or []):
                    continue
                concepts.append(
                    {
                        "id": concept.id,
                        "title": concept.canonical_name,
                        "kind": "CONCEPT",
                        "status": concept.status,
                    }
                )
    return concepts, candidates


def _concept_names(library: Any) -> dict[str, str]:
    """Each concept's name by its own id (`concept.<slug>`), which is what a stored link names."""
    from sai.cognition.candidates import CandidateKind
    from sai.cognition.universe import UniverseRef

    bundles = library.knowledge.list_bundles(scope_id=library.workspace_id) if library.knowledge is not None else []
    names = {concept.id: concept.canonical_name for bundle in bundles for concept in bundle.concepts}
    owner = UniverseRef.for_workspace(library.workspace_id)
    rows = library.candidates.list(owner=owner, kind=CandidateKind.CONCEPT, limit=100_000)
    return names | {str(row.payload["id"]): display_title(row) for row in rows if (row.payload or {}).get("id")}


def _ref_name(library: Any, ref: Any, names: dict[str, str]) -> str:
    text = str(ref or "")
    if text.startswith("concept."):
        return names.get(text) or text[len("concept.") :]
    found = library.candidates.get(text) if library.candidates is not None and text else None
    return found.title if found is not None else text
