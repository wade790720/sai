"""What the other collections of a Workspace say about a file that comes in now."""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path
from typing import Any

from sai.knowledge.ingestion.collection_paths import _identity_path, identity_key
from sai.knowledge.ingestion.stored import (
    OPEN,
    PERSONAL,
    STAGED,
    KeptFiles,
    instant,
    is_own_run,
    stored_collections,
)

_log = logging.getLogger(__name__)


def prior_copies(
    root: Path, kept: KeptFiles, library: Any, workspace_id: str, collection_id: str
) -> dict[str, dict[str, Any]]:
    """Maps each blob sha to {run_id, independence_key} of its first staged copy in this Workspace's other collections.

    LIB-IDEAL-002: also maps "path:<uploaded path>" to the latest revision staged at that path ({run_id,
    independence_key, revision, lineage, path}). The uploaded path is a source's identity across re-imports. "personal:<sha>" marks bytes the person last routed to Personal.
    A copy or revision that is withdrawn is not in the map.
    """
    found: list[tuple[tuple[int, datetime], str, dict[str, str]]] = []
    revisions: list[tuple[int, tuple[int, datetime], str, dict[str, Any]]] = []
    places = kept.places_now(workspace_id)
    gone: set[str] = set()
    if library is not None:
        try:
            gone = library.withdrawn_ids(workspace_id)
        except Exception:
            _log.exception("library read before stage failed")
    for state in stored_collections(root, workspace_id):
        if state.get("id") == collection_id or state.get("status") == OPEN:
            continue  # AUDIT-004: an interrupted inventory's saved items may still be restaged
        files = state.get("files") or {}
        for item in state.get("items") or []:
            if not isinstance(item, dict) or item.get("status") != STAGED or not item.get("run_id"):
                continue
            if f"source.ingest.{item['run_id']}" in gone:
                continue
            if item.get("same_bytes_as"):
                continue
            uploaded = str(item.get("original_path") or item.get("path") or "")
            sha = (files.get(uploaded) or {}).get("sha")
            at = (places.get(str(state.get("added_mark")), 0), instant(state.get("inventoried_at")))
            if sha and not item.get("restored_from"):
                found.append(
                    (
                        at,
                        sha,
                        {
                            "run_id": item["run_id"],
                            "independence_key": str(item.get("independence_key") or ""),
                            "lineage": str(item.get("lineage") or f"source.ingest.{item['run_id']}"),
                        },
                    )
                )
            if uploaded and is_own_run(item["run_id"], str(state.get("id"))):  # else a source known by another path
                number = int(item.get("revision") or 1)
                revisions.append(
                    (
                        number,
                        at,
                        item["run_id"],
                        {
                            "run_id": item["run_id"],
                            "independence_key": str(item.get("independence_key") or ""),
                            "revision": number,
                            "path": _identity_path(str(state.get("id") or ""), uploaded, files.get(uploaded)),
                            "sha": sha,
                            "lineage": str(item.get("lineage") or f"source.ingest.{item['run_id']}"),
                        },
                    )
                )
    chosen = kept.choices(workspace_id).routes
    prior: dict[str, dict[str, Any]] = {f"personal:{sha}": {} for sha, to in chosen.items() if to == PERSONAL}
    for _at, sha, copy in sorted(found, key=lambda row: row[0]):
        prior.setdefault(sha, copy)
    for _n, _at, _rid, latest in sorted(revisions, key=lambda row: row[:3]):
        older = (prior.get(identity_key(latest["path"])) or {}).get("shas") or {}
        prior[identity_key(latest["path"])] = latest | {
            "shas": older | ({latest["sha"]: latest["run_id"]} if latest["sha"] and latest["sha"] not in older else {})
        }
    return prior
