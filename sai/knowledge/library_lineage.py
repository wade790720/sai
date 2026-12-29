"""Which sources of a Library are versions or same-bytes copies of one document."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from sai.knowledge.taken_away import drive_versions

#: Prefix of the root key of a copy whose first version was withdrawn.
WITHDRAWN_ROOT = "withdrawn:"


def imported_at(source: Any, row: dict[str, Any] | None) -> str | None:
    retrieved = getattr(source, "retrieved_at", None) if source is not None else None
    if retrieved:
        return str(retrieved)
    return None if row is None else row.get("at")


def root_key(
    sid: str,
    meta: dict[str, Any],
    rows: dict[str, dict[str, Any]],
    find: Callable[[str], Any],
    lineage_of: dict[str, str] | None = None,
) -> str:
    first = str(meta.get("same_bytes_as") or sid)
    if (rows.get(first) or {}).get("withdrawn"):
        return WITHDRAWN_ROOT + first
    if lineage_of and first in lineage_of:
        return lineage_of[first]
    first_meta = meta if first == sid else (getattr(find(first), "metadata", None) or {})
    return str(first_meta.get("lineage") or first)


def _drive_chains(
    sources: dict[str, Any], find: Callable[[str], Any], newest_only: Callable[[list[list[str]]], list[list[str]]]
) -> dict[str, tuple[str, int]]:
    """The first version and the number of each version of a Drive file that the person once took away."""
    return {
        sid: (ids[0], n)
        for ids in newest_only(drive_versions(sources.values(), find))
        if len(ids) > 1
        for n, sid in enumerate(ids, 1)
    }


def build_lineage_index(
    current: dict[str, dict[str, Any]],
    find: Callable[[str], Any],
    newest_only: Callable[[list[list[str]]], list[list[str]]] = lambda _files: [],
) -> dict[str, Any]:
    """`current` is the current shelf row of each source id, withdrawn ones included. `find` reads a source.
    `newest_only` is `taken_away.newest_only`."""
    chains: dict[str, list[dict[str, Any]]] = {}
    copies: dict[str, list[tuple[bool, int, str]]] = {}
    firsts: dict[str, str] = {}
    lineage_of: dict[str, str] = {}
    revision_of: dict[str, int] = {}
    shelves = {sid: row for sid, row in current.items() if not row.get("withdrawn")}
    metas: dict[str, dict[str, Any]] = {}
    sources = {sid: source for sid in shelves if (source := find(sid)) is not None}
    drive = _drive_chains(sources, find, newest_only)
    for order, (sid, source) in enumerate(sources.items()):
        meta = metas[sid] = getattr(source, "metadata", None) or {}
        first = str(meta.get("same_bytes_as") or sid)
        firsts[sid] = first
        lineage_of[sid], revision_of[sid] = drive.get(sid) or (
            str(meta.get("lineage") or sid),
            int(meta.get("revision") or 1),
        )
        copies.setdefault(first, []).append((first != sid, order, sid))
        chains.setdefault(lineage_of[sid], []).append(
            {
                "id": sid,
                "revision": revision_of[sid],
                "content_hash": meta.get("content_hash"),
                "imported_at": imported_at(source, None),
                **({"restored_from": str(meta["restored_from"])} if meta.get("restored_from") else {}),
            }
        )
    superseded: set[str] = set()
    for rows in chains.values():
        rows.sort(key=lambda row: (row["revision"], row["id"]))
        superseded.update(row["id"] for row in rows[:-1])
    hidden = set(superseded)
    for members in copies.values():
        hidden.update(sid for _copy, _at, sid in sorted(members)[1:])
    roots: dict[str, str] = {}
    rank: dict[str, int] = {}
    copies_of: dict[str, list[str]] = {}
    for sid, first in firsts.items():
        roots[sid] = root_key(sid, metas[sid], current, find, lineage_of)
        rank[sid] = revision_of.get(first, 1)
        if first != sid:
            copies_of.setdefault(first, []).append(sid)
    return {
        "chains": chains,
        "lineage_of": lineage_of,
        "hidden": hidden,
        "superseded": superseded,
        "roots": roots,
        "rank": rank,
        "copies_of": copies_of,
    }
