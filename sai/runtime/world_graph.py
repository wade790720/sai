"""Personal World Graph — WORLD-001C.

A single, read-only projection over the pieces WORLD-001A/B/C built
separately: Self items, Domain Candidates, Knowledge, and the Domain
Placements bridging them. Nothing here writes anything — this module only
answers, for the current state of those stores:

    What domains are forming?          -> domains[]
    What knowledge belongs where?      -> knowledge_nodes[].domain_placements
    What remains unassigned?           -> metadata.unassigned_knowledge_count
    Which region holds each source?    -> source_regions (the Library reads the same index)
    What is about me vs knowledge?     -> self_items[] vs knowledge_nodes[]
    Why does this relation exist?      -> placements[].formation_reason
    Where did it come from?            -> placements[].support_refs / origin_mix

Knowledge node visibility reuses sai.cognition.projection.project_knowledge_nodes
verbatim — the SAME REJECTED-exclusion and REINFORCEMENT/CHALLENGE-exclusion
rules the existing Personal Universe panel already relies on (LIVING-003-LIVE-002),
rather than a second, competing notion of "what counts as a visible node."
A placement is included only when BOTH of its endpoints are currently
active/visible — a REJECTED Domain or Knowledge object hides its placements
from the graph without the placement ROW itself ever being touched (audit
history stays exactly as it was; see domain_placement.py's own docstring).
"""

from __future__ import annotations

from typing import Any, Optional

from sai.cognition.candidates import KnowledgeCandidateStore
from sai.cognition.projection import project_knowledge_nodes
from sai.cognition.universe import DEFAULT_OWNER_ID, UniverseRef, universe_id_for_workspace
from sai.runtime.domain_candidate import DomainCandidateStore
from sai.runtime.domain_placement import DomainPlacementStore
from sai.runtime.personal_context import PersonalContextStore
from sai.vocabulary import REJECTED_STATUS

MAX_KNOWLEDGE_SCAN = 2000


class PersonalWorldGraphService:
    """Owns nothing — every store it reads is owned and written elsewhere.
    Construction is cheap; call `build()` fresh per request rather than
    caching, since nothing here is expensive enough to warrant staleness."""

    def __init__(
        self,
        *,
        workspace_id: str,
        personal_context: PersonalContextStore,
        domain_candidates: DomainCandidateStore,
        domain_placements: Optional[DomainPlacementStore] = None,
        knowledge_candidates: Optional[KnowledgeCandidateStore] = None,
    ) -> None:
        self.workspace_id = workspace_id
        self.personal_context = personal_context
        self.domain_candidates = domain_candidates
        self.domain_placements = domain_placements
        self.knowledge_candidates = knowledge_candidates
        # LIB-IDEAL-004: builds a KeyResolver, set by SaiCore. Groups are served resolved.
        self.key_resolver: Optional[Any] = None
        #: Builds the library's RegionIndex, set by SaiCore: the Library and the star map read one answer.
        self.region_index: Optional[Any] = None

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
        if self.knowledge_candidates is not None:
            ref = UniverseRef.for_workspace(self.workspace_id)
            all_candidates = self.knowledge_candidates.list(owner=ref, limit=MAX_KNOWLEDGE_SCAN)
            knowledge_nodes = project_knowledge_nodes(list(all_candidates))
            visible_knowledge_ids = {str(n.get("id")) for n in knowledge_nodes}

        placements: list[dict[str, Any]] = []
        if self.domain_placements is not None:
            for p in self.domain_placements.list_all(workspace_id=self.workspace_id):
                if p.lifecycle == REJECTED_STATUS:
                    continue
                if p.domain_ref not in active_domain_ids:
                    continue
                if p.knowledge_ref not in visible_knowledge_ids:
                    continue
                placements.append(p.to_safe_dict(resolver))

        placements_by_knowledge: dict[str, list[dict[str, Any]]] = {}
        for p in placements:
            placements_by_knowledge.setdefault(str(p["knowledge_ref"]), []).append(p)
        for node in knowledge_nodes:
            node["domain_placements"] = placements_by_knowledge.get(str(node.get("id")), [])

        # Self items may reference a supporting DomainCandidate where WORLD-001B's
        # strong-explicit path already recorded one (self_ref appears in a
        # domain candidate's supporting_self_refs) — surfaced here without a
        # second store or a new relation type.
        self_ref_to_domains: dict[str, list[str]] = {}
        for d in active_domains:
            for self_ref in d.supporting_self_refs:
                self_ref_to_domains.setdefault(self_ref, []).append(d.id)
        for item in self_items:
            item["supporting_domain_ids"] = self_ref_to_domains.get(str(item.get("id")), [])

        unassigned = sum(1 for n in knowledge_nodes if not n.get("domain_placements"))
        # Library source id -> {primary_region_id, other_region_ids}; a null primary is 未歸屬.
        source_regions = self.region_index().by_source() if self.region_index is not None else {}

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
