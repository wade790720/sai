"""Personal World Graph: WORLD-001C.

A single, read-only projection over the pieces WORLD-001A/B/C built
separately: Self items, Domain Candidates, Knowledge, and the Domain
Placements bridging them. Nothing here writes anything. This module only
answers, for the current state of those stores:

    What domains are forming?          -> domains[]
    What knowledge belongs where?      -> knowledge_nodes[].domain_placements
    Where does an unplaced concept show? -> knowledge_nodes[].derived_region_ids (its sources' regions)
    What remains unassigned?           -> metadata.unassigned_knowledge_count
    Which region holds each source?    -> source_regions (the Library reads the same index)
    What is about me vs knowledge?     -> self_items[] vs knowledge_nodes[]
    Why does this relation exist?      -> placements[].formation_reason
    Where did it come from?            -> placements[].support_refs / origin_mix

Knowledge node visibility is sai.cognition.projection.project_knowledge_nodes,
the same REJECTED and REINFORCEMENT/CHALLENGE exclusions the Personal Universe
panel uses (LIVING-003-LIVE-002). A placement is included only when both of its
endpoints are visible. A REJECTED Domain or Knowledge object hides its
placements without changing the placement row (see domain_placement.py).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from sai.cognition.candidates import CandidateKind, KnowledgeCandidateStore
from sai.cognition.projection import project_knowledge_nodes
from sai.cognition.universe import DEFAULT_OWNER_ID, UniverseRef, universe_id_for_workspace
from sai.runtime.domain_candidate import DomainCandidateStore
from sai.runtime.domain_placement import DomainPlacementStore
from sai.runtime.personal_context import PersonalContextStore
from sai.vocabulary import REJECTED_STATUS

MAX_KNOWLEDGE_SCAN = 100_000


class PersonalWorldGraphService:
    """Owns nothing: every store it reads is owned and written elsewhere.
    Call `build()` per request; the result is not cached."""

    def __init__(
        self,
        *,
        workspace_id: str,
        personal_context: PersonalContextStore,
        domain_candidates: DomainCandidateStore,
        domain_placements: DomainPlacementStore | None = None,
        knowledge_candidates: KnowledgeCandidateStore | None = None,
    ) -> None:
        self.workspace_id = workspace_id
        self.personal_context = personal_context
        self.domain_candidates = domain_candidates
        self.domain_placements = domain_placements
        self.knowledge_candidates = knowledge_candidates
        self.key_resolver: Any | None = None
        self.region_index: Any | None = None
        #: Leaves out what only Personal files gave (sai.knowledge.personal_only). Set by SaiCore.
        self.shown: Callable[[list[Any]], list[Any]] = lambda rows: rows

    def build(self) -> dict[str, Any]:
        resolver = self.key_resolver() if self.key_resolver is not None else None
        self_items = [
            i.to_safe_dict() for i in self.personal_context.list_active(workspace_id=self.workspace_id)
        ]

        active_domains = self.domain_candidates.list_active(workspace_id=self.workspace_id)
        active_domain_ids = {d.id for d in active_domains}
        domains = [d.to_safe_dict(resolver) for d in active_domains]

        knowledge_nodes: list[dict[str, Any]] = []
        visible_knowledge_ids: set[str] = set()
        all_candidates: list[Any] = []
        if self.knowledge_candidates is not None:
            ref = UniverseRef.for_workspace(self.workspace_id)
            all_candidates = self.shown(self.knowledge_candidates.list(owner=ref, limit=MAX_KNOWLEDGE_SCAN))
            knowledge_nodes = project_knowledge_nodes(all_candidates)
            visible_knowledge_ids = {str(n.get("id")) for n in knowledge_nodes}

        placements: list[dict[str, Any]] = []
        #: A detach is the Owner's decision (SAI-554); a deleted region is not (SAI-558).
        ever_placed: set[str] = set()
        if self.domain_placements is not None:
            for p in self.domain_placements.list_all(workspace_id=self.workspace_id):
                if p.lifecycle == REJECTED_STATUS:
                    ever_placed.add(p.knowledge_ref)
                    continue
                if p.domain_ref not in active_domain_ids:
                    continue
                ever_placed.add(p.knowledge_ref)
                if p.knowledge_ref not in visible_knowledge_ids:
                    continue
                placements.append(p.to_safe_dict(resolver))

        placements_by_knowledge: dict[str, list[dict[str, Any]]] = {}
        for row in placements:
            placements_by_knowledge.setdefault(str(row["knowledge_ref"]), []).append(row)
        index = self.region_index() if self.region_index is not None else None
        by_id = {c.id: c for c in all_candidates}
        for node in knowledge_nodes:
            node["domain_placements"] = placements_by_knowledge.get(str(node.get("id")), [])
            # SAI-554: read-time only; growth and organising place the source, never the concept.
            candidate = by_id.get(str(node.get("id")))
            node["derived_region_ids"] = []
            if (
                index is not None
                and candidate is not None
                and candidate.kind == CandidateKind.CONCEPT
                and candidate.id not in ever_placed
            ):
                keys = resolver.candidate_refs(candidate) if resolver is not None else candidate.source_refs
                node["derived_region_ids"] = index.regions_of(keys)

        self_ref_to_domains: dict[str, list[str]] = {}
        for d in active_domains:
            for self_ref in d.supporting_self_refs:
                self_ref_to_domains.setdefault(self_ref, []).append(d.id)
        for item in self_items:
            item["supporting_domain_ids"] = self_ref_to_domains.get(str(item.get("id")), [])

        unassigned = sum(1 for n in knowledge_nodes if not n["domain_placements"] and not n["derived_region_ids"])
        source_regions = index.by_source() if index is not None else {}

        return {
            "owner_id": DEFAULT_OWNER_ID,
            "workspace_id": self.workspace_id,
            "universe_id": universe_id_for_workspace(self.workspace_id),
            "self_items": self_items,
            "domains": domains,
            "knowledge_nodes": knowledge_nodes,
            "placements": placements,
            "source_regions": source_regions,
            "metadata": {
                "self_item_count": len(self_items),
                "domain_count": len(domains),
                "knowledge_node_count": len(knowledge_nodes),
                "placement_count": len(placements),
                "unassigned_knowledge_count": unassigned,
            },
        }


__all__ = ["PersonalWorldGraphService"]
