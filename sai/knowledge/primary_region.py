"""The primary region of a source: where it sits in the Library and the export.

The one classification is regions (`DomainCandidate`) and placements (`DomainPlacement`). A source
has no stored region. Its primary region is derived from the placements of the source and of the
concepts grown from it:

1. The active Owner placement of the document (any revision; `attach`, observation `manual:`) that was made last, by
   the order of the placement log.
2. Else the region with the most support, summing `observation_count` over those placements.
3. A tie goes to the region created first, so a new observation does not move an exported file.

Every reader builds one `RegionIndex` per request, so the Library and the star map never disagree.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

from sai.vocabulary import CONFIRMED_STATUS, REJECTED_STATUS

#: The display group for a source without a region. It is not a region and is never stored.
UNPLACED = "未歸屬"
_MANUAL = "manual:"


def is_owner_placement(placement: Any) -> bool:
    return any(str(ref).startswith(_MANUAL) for ref in getattr(placement, "observation_refs", None) or [])


def region_holds_owner_placement(domain_id: str, placements: Iterable[Any]) -> bool:
    return any(
        getattr(p, "domain_ref", None) == domain_id
        and getattr(p, "lifecycle", None) != REJECTED_STATUS
        and is_owner_placement(p)
        for p in placements
    )


def region_one_tap_rejectable(domain: Any, placements: Iterable[Any]) -> bool:
    """A one-tap reject is only for a region Sai grew. The person named it, renamed it,
    confirmed it, or placed a source in it: those stay."""
    if domain is None or getattr(domain, "lifecycle", None) in (REJECTED_STATUS, CONFIRMED_STATUS):
        return False
    if getattr(domain, "explicit_user_named", False) or getattr(domain, "display_name", None):
        return False
    return not region_holds_owner_placement(str(domain.id), placements)


@dataclass(frozen=True)
class RegionIndex:
    """source id -> its primary region id and its other region ids, plus the active regions."""

    #: Every source the index was built for, placed or not, in the order given.
    source_ids: tuple[str, ...] = ()
    primary: dict[str, str] = field(default_factory=dict)
    others: dict[str, tuple[str, ...]] = field(default_factory=dict)
    #: Active regions in creation order: id -> display name.
    names: dict[str, str] = field(default_factory=dict)
    #: source id -> the id of its active Owner placement on the primary region, if any.
    owner_placement: dict[str, str] = field(default_factory=dict)
    #: A key a concept cites a source by -> the sources it names.
    sources_of_key: dict[str, tuple[str, ...]] = field(default_factory=dict)
    #: region id -> its place in creation order.
    rank: dict[str, int] = field(default_factory=dict)

    def regions_of(self, keys: Iterable[str]) -> list[str]:
        """The primary regions of the sources these keys name, in region creation order."""
        found = {self.primary[sid] for key in keys for sid in self.sources_of_key.get(key, ()) if sid in self.primary}
        return sorted(found, key=self.rank.__getitem__)

    def by_source(self) -> dict[str, dict[str, Any]]:
        return {sid: self.of(sid) for sid in self.source_ids}

    def of(self, source_id: str) -> dict[str, Any]:
        return {"primary_region_id": self.primary.get(source_id),
                "other_region_ids": list(self.others.get(source_id, ()))}


def build_region_index(
    workspace_id: str,
    sources: Iterable[tuple[str, list[str]]],
    *,
    domains: Any,
    placements: Any,
    candidates: Any = None,
    candidate_refs: Callable[[Any], list[str]] | None = None,
    versions: dict[str, list[str]] | None = None,
) -> RegionIndex:
    """`sources`: (source id, the keys a concept cites it by). Reads each store once.

    A placement on the source id, or on another revision of the same document (`versions`: id -> every
    revision id), is the source's own; a concept counts when it cites any of the keys.
    """
    sources = list(sources)
    ids = tuple(sid for sid, _keys in sources)
    sources_of_key: dict[str, list[str]] = {}
    for sid, keys in sources:
        for key in keys:
            sources_of_key.setdefault(key, []).append(sid)
    keyed = {key: tuple(found) for key, found in sources_of_key.items()}
    if domains is None:
        return RegionIndex(source_ids=ids, sources_of_key=keyed)
    active = [d for d in domains.in_creation_order(workspace_id=workspace_id) if d.lifecycle != REJECTED_STATUS]
    names = {d.id: " ".join(str(d.display_name or d.label or "").split()) or d.id for d in active}
    rank = {dom_id: i for i, dom_id in enumerate(names)}
    by_ref: dict[str, list[Any]] = {}
    placed = placements.owner_order() if placements is not None else {}
    if placements is not None:
        for p in placements.list_all(workspace_id=workspace_id, limit=10**7):
            if p.lifecycle != REJECTED_STATUS and p.domain_ref in names:
                by_ref.setdefault(p.knowledge_ref, []).append(p)
    concepts_of_key: dict[str, list[str]] = {}
    if candidates is not None and candidate_refs is not None and by_ref:
        from sai.cognition.universe import UniverseRef

        owner = UniverseRef.for_workspace(workspace_id)
        for candidate in candidates.list(owner=owner, limit=10**6):
            if candidate.status == REJECTED_STATUS or candidate.id not in by_ref:
                continue
            for key in dict.fromkeys(candidate_refs(candidate)):
                concepts_of_key.setdefault(key, []).append(candidate.id)

    primary: dict[str, str] = {}
    others: dict[str, tuple[str, ...]] = {}
    owner_placement: dict[str, str] = {}
    for source_id, keys in sources:
        own = [p for ref in (versions or {}).get(source_id, [source_id]) for p in by_ref.get(ref, ())]
        refs = {c for key in keys for c in concepts_of_key.get(key, ())}
        found = {p.id: p for p in own}
        found.update((p.id, p) for ref in refs for p in by_ref.get(ref, ()))
        if not found:
            continue
        support: dict[str, int] = {}
        for p in found.values():
            support[p.domain_ref] = support.get(p.domain_ref, 0) + max(int(p.observation_count or 0), 1)
        manual = sorted((p for p in own if is_owner_placement(p)), key=lambda p: placed.get(p.id, 0))
        if manual:
            best = manual[-1].domain_ref
            owner_placement[source_id] = manual[-1].id
        else:
            best = min(support, key=lambda dom_id: (-support[dom_id], rank[dom_id]))
        primary[source_id] = best
        others[source_id] = tuple(sorted((d for d in support if d != best),
                                         key=lambda dom_id: (-support[dom_id], rank[dom_id])))
    return RegionIndex(
        source_ids=ids,
        primary=primary,
        others=others,
        names=names,
        owner_placement=owner_placement,
        sources_of_key=keyed,
        rank=rank,
    )


__all__ = [
    "UNPLACED",
    "RegionIndex",
    "build_region_index",
    "is_owner_placement",
    "region_holds_owner_placement",
    "region_one_tap_rejectable",
]
