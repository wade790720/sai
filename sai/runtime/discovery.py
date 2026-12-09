"""TRIGGERED-DISCOVERY-001. At most two cross-domain hints.

A question that lands clearly in one domain can point at another
domain's source when they share a concept key or an alias. No model call and
no write.
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from sai.cognition.candidates import CandidateKind
from sai.cognition.universe import UniverseRef
from sai.knowledge.concept_key import concept_key
from sai.knowledge.independence import KeyResolver, source_independence_key
from sai.vocabulary import REJECTED_STATUS

_log = logging.getLogger(__name__)
MAX_HINTS = 2


def hints(hits: list[dict[str, Any]], catalog: list[dict[str, Any]]) -> list[dict[str, str]]:
    """The top two sources outside the winning domain that share a concept key."""
    counts: dict[str, int] = {}
    for hit in hits:
        domain = str(hit.get("domain") or "")
        if domain:
            counts[domain] = counts.get(domain, 0) + 1
    if not counts:
        return []
    ranked = sorted(counts, key=lambda name: (-counts[name], name))
    winner = ranked[0]
    if len(ranked) > 1 and counts[ranked[1]] >= counts[winner]:
        return []
    winner_keys: set[str] = set()
    for hit in hits:
        if str(hit.get("domain") or "") == winner:
            winner_keys.update(str(key) for key in (hit.get("keys") or []) if key)
    if not winner_keys:
        return []
    scored: list[tuple[int, float, dict[str, Any], str]] = []
    for row in catalog:
        if str(row.get("domain") or "") == winner:
            continue
        shared = winner_keys.intersection(str(key) for key in (row.get("keys") or []) if key)
        if not shared:
            continue
        scored.append((len(shared), float(row.get("score") or 0), row, sorted(shared)[0]))
    scored.sort(key=lambda item: (-item[0], -item[1], str(item[2].get("source_id") or "")))
    found: list[dict[str, str]] = []
    for _count, _score, row, key in scored[:MAX_HINTS]:
        sid = str(row.get("source_id") or "")
        if not sid:
            continue
        found.append({
            "source_id": sid,
            "title": str(row.get("title") or sid),
            "domain": str(row.get("domain") or ""),
            "shared": key,
        })
    return found


def _keys_by_source(core: Any) -> dict[str, set[str]]:
    knowledge = getattr(core, "knowledge", None)
    if knowledge is None or not hasattr(knowledge, "list_bundles"):
        return {}
    found: dict[str, set[str]] = {}
    index: dict[str, set[str]] = {}
    sources: list[Any] = []
    for bundle in knowledge.list_bundles(scope_id=getattr(core, "workspace_id", None)):
        for concept in getattr(bundle, "concepts", []) or []:
            if str(getattr(concept, "status", "") or "") == "MERGED":
                continue
            if (getattr(concept, "metadata", None) or {}).get("merged_into"):
                continue
            keys = {concept_key(str(getattr(concept, "canonical_name", "") or ""))}
            for alias in getattr(concept, "aliases", []) or []:
                keys.add(concept_key(str(alias)))
            keys.discard("")
            for ref in getattr(concept, "source_refs", []) or []:
                found.setdefault(str(ref), set()).update(keys)
        for source in getattr(bundle, "sources", []) or []:
            sid = str(getattr(source, "id", "") or "")
            if not sid:
                continue
            index.setdefault(sid, set()).add(sid)
            meta = getattr(source, "metadata", None) or {}
            if not isinstance(meta, dict):
                continue
            # LIB-IDEAL-004 key and the connector key. A stored folder key is never an index key.
            envelope = meta.get("source_envelope") or {}
            for indep in (source_independence_key(meta, sid),
                          envelope.get("external_ref") if isinstance(envelope, dict) else None):
                if indep:
                    index.setdefault(str(indep), set()).add(sid)
            sources.append(source)
    _read_concept_candidates(core, found, index, KeyResolver(sources))
    return found


def _read_concept_candidates(core: Any, found: dict[str, set[str]], index: dict[str, set[str]],
                             resolver: Optional[KeyResolver] = None) -> None:
    """Candidates of this Workspace. REJECTED and merged rows are skipped.

    A CONCEPT row holds only the source it grew from. A later source that speaks of the same concept
    is on a REINFORCEMENT, EVIDENCE or RELATION row, so that row's sources get the concept's keys too.
    """
    workspace_id = str(getattr(core, "workspace_id", "") or "")
    growth = getattr(core, "growth", None)
    store = getattr(growth, "candidates", None) if growth is not None else None
    if not workspace_id or store is None or not hasattr(store, "list"):
        return
    owner = UniverseRef.for_workspace(workspace_id)
    named: dict[str, set[str]] = {}
    rows = store.list(owner=owner, limit=100_000)
    for row in sorted(rows, key=lambda item: item.kind != CandidateKind.CONCEPT):
        row_owner = getattr(row, "owner", None)
        if row_owner is None or not hasattr(row_owner, "matches") or not row_owner.matches(owner):
            continue
        if str(getattr(row, "status", "") or "") == REJECTED_STATUS:
            continue
        if (getattr(row, "metadata", None) or {}).get("merged_into"):
            continue
        payload = getattr(row, "payload", None) or {}
        if row.kind == CandidateKind.CONCEPT:
            keys = {concept_key(str(getattr(row, "title", "") or ""))}
            keys.update(concept_key(alias) for alias in payload.get("aliases") or [] if isinstance(alias, str))
            keys.discard("")
            for ref in {row.id, payload.get("id")} - {None}:
                named.setdefault(ref, set()).update(keys)
        else:
            keys = {key for end in ("source_ref", "target_ref") for key in named.get(payload.get(end), ())}
        if not keys:
            continue
        # An old folder ref resolves through the candidate's own run (LIB-IDEAL-004).
        for ref in (resolver or KeyResolver()).keys(getattr(row, "source_refs", []) or [],
                                                     source_id=f"source.ingest.{row.run_id}" if getattr(row, "run_id", None) else None):
            for sid in index.get(str(ref), ()):
                found.setdefault(sid, set()).update(keys)


def collect(core: Any, question: str, basis: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Hints for one turn. Does not call a model and does not write."""
    library = getattr(core, "library", None)
    if library is None:
        return []
    keys = _keys_by_source(core)
    shelves = {
        str(item.get("id") or ""): item
        for item in library.list_sources()
        if item.get("id")
    }
    hits: list[dict[str, Any]] = []
    for item in basis or []:
        sid = str(item.get("source_id") or "")
        shelf = shelves.get(sid)
        if shelf is None:
            continue
        hits.append({
            "source_id": sid,
            "domain": (shelf.get("primary_region") or {}).get("name") or "",
            "keys": keys.get(sid, set()),
        })
    catalog = [
        {
            "source_id": sid,
            "title": shelf.get("title") or sid,
            "domain": (shelf.get("primary_region") or {}).get("name") or "",
            "keys": keys.get(sid, set()),
            "score": 0,
        }
        for sid, shelf in shelves.items()
    ]
    return hints(hits, catalog)


def safe_collect(core: Any, question: str, basis: list[dict[str, Any]]) -> list[dict[str, str]]:
    """collect, or nothing when the shelves cannot be read. Never raises."""
    try:
        return collect(core, question, basis or [])
    except Exception as exc:
        _log.warning("discovery skipped, shelves not read (%s)", type(exc).__name__)
        return []
