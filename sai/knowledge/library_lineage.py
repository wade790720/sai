"""Which sources of a Library are versions or same-bytes copies of one document."""

from __future__ import annotations

from collections.abc import Callable, Collection, Container, Iterable
from typing import Any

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


def build_lineage_index(
    current: dict[str, dict[str, Any]],
    find: Callable[[str], Any],
    versions: Callable[[Iterable[Any]], list[list[str]]] = lambda _sources: [],
    off: Container[str] = (),
    older: Collection[str] = (),
) -> dict[str, Any]:
    """`current` is the current shelf row of each source id, withdrawn ones included. `find` reads a source.
    `versions` gives the chains that the links of the sources do not tell (`listed_apart`). A source alone in one is a
    row of its own in the list, and still belongs to its document. Of the sources with one content the list has the first
    one, or the first that is not turned `off`: a file can have its earlier bytes again. `older`: the versions that one
    of another document replaced."""
    chains: dict[str, list[dict[str, Any]]] = {}
    copies: dict[str, list[tuple[bool, bool, bool, int, str]]] = {}
    firsts: dict[str, str] = {}
    lineage_of: dict[str, str] = {}
    revision_of: dict[str, int] = {}
    shelves = {sid: row for sid, row in current.items() if not row.get("withdrawn")}
    metas: dict[str, dict[str, Any]] = {}
    sources = {sid: source for sid in shelves if (source := find(sid)) is not None}
    told = versions(sources.values())
    drive = {sid: (ids[0], n) for ids in told if len(ids) > 1 for n, sid in enumerate(ids, 1)}
    apart = {ids[0]: ids[0] for ids in told if len(ids) == 1}
    for order, (sid, source) in enumerate(sources.items()):
        meta = metas[sid] = getattr(source, "metadata", None) or {}
        first = str(meta.get("same_bytes_as") or sid)
        firsts[sid] = first
        lineage_of[sid], revision_of[sid] = drive.get(sid) or (
            str(meta.get("lineage") or sid),
            int(meta.get("revision") or 1),
        )
        copies.setdefault(first, []).append((sid in off, sid in older, first != sid, order, sid))
        chains.setdefault(apart.get(sid, lineage_of[sid]), []).append(
            {
                "id": sid,
                "revision": revision_of[sid],
                "content_hash": meta.get("content_hash"),
                "imported_at": imported_at(source, None),
                **({"restored_from": str(meta["restored_from"])} if meta.get("restored_from") else {}),
            }
        )
    superseded = {sid for sid in older if sid in shelves}
    for rows in chains.values():
        rows.sort(key=lambda row: row["revision"])  # of two with one number, the one that came in last
        superseded.update(row["id"] for row in rows[:-1])
    hidden = set(superseded)
    for members in copies.values():
        hidden.update(sid for *_order, sid in sorted(members)[1:])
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
        "lineage_of": lineage_of | apart,
        "hidden": hidden,
        "superseded": superseded,
        "roots": roots,
        "rank": rank,
        "copies_of": copies_of,
    }
