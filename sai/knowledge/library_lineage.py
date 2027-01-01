"""Which sources of a Library are versions or same-bytes copies of one document."""

from __future__ import annotations

from collections.abc import Callable, Collection, Container, Iterable, Mapping
from types import MappingProxyType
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


def _content_of(source_id: str, find: Callable[[str], Any]) -> str:
    """The first source with the content of this one. A file that got its earlier bytes again names the version that
    had them."""
    seen = [source_id]
    while True:
        meta = getattr(find(seen[-1]), "metadata", None) or {}
        before = str(meta.get("same_bytes_as") or meta.get("restored_from") or seen[-1])
        if before in seen:
            return seen[-1]
        seen.append(before)


def build_lineage_index(
    current: dict[str, dict[str, Any]],
    find: Callable[[str], Any],
    versions: Callable[[Iterable[Any]], list[list[str]]] = lambda _sources: [],
    off: Container[str] = (),
    files: Collection[list[str]] = (),
    repeated: Mapping[str, str] = MappingProxyType({}),
) -> dict[str, Any]:
    """`current` is the current shelf row of each source id, withdrawn ones included. `find` reads a source.
    `versions` gives the chains that the links of the sources do not tell (`listed_apart`). A source alone in one is a
    row of its own in the list, and still belongs to its document. `files`: the versions of each file that also its path
    tells, oldest first. The newest one is the row of that file, also when it is a copy. Of the other sources with one
    content the list has the first that no newer version replaced, and one that is not turned `off` if there is one.
    `repeated`: the copies that only repeat the version before them in their file, with that version.
    `content` names the first source with the content of each one, and `row_of` the one of them that the list shows."""
    chains: dict[str, list[dict[str, Any]]] = {}
    copies: dict[str, list[tuple[bool, bool, int, str]]] = {}
    firsts: dict[str, str] = {}
    lineage_of: dict[str, str] = {}
    revision_of: dict[str, int] = {}
    content: dict[str, str] = {}
    shelves = {sid: row for sid, row in current.items() if not row.get("withdrawn")}
    metas: dict[str, dict[str, Any]] = {}
    sources = {sid: source for sid in shelves if (source := find(sid)) is not None}
    told = versions(sources.values())
    drive = {sid: (ids[0], n) for ids in told if len(ids) > 1 for n, sid in enumerate(ids, 1)}
    apart = {ids[0]: ids[0] for ids in told if len(ids) == 1}
    chain_of = {sid: (ids[0], n) for ids in files for n, sid in enumerate(ids, 1)}
    for order, (sid, source) in enumerate(sources.items()):
        meta = metas[sid] = getattr(source, "metadata", None) or {}
        first = firsts[sid] = str(meta.get("same_bytes_as") or sid)
        lineage_of[sid], revision_of[sid] = drive.get(sid) or (
            str(meta.get("lineage") or sid),
            int(meta.get("revision") or 1),
        )
        content[sid] = _content_of(sid, find)
        copies.setdefault(content[sid], []).append((sid in off, first != sid, order, sid))
        line, number = chain_of.setdefault(sid, (apart.get(sid, lineage_of[sid]), revision_of[sid]))
        chains.setdefault(line, []).append(
            {
                "id": sid,
                "revision": number,
                "content_hash": meta.get("content_hash"),
                "imported_at": imported_at(source, None),
                **({"restored_from": str(meta["restored_from"])} if meta.get("restored_from") else {}),
            }
        )
    superseded: set[str] = set()
    rows_of_files: set[str] = set()
    for rows in chains.values():
        rows.sort(key=lambda row: row["revision"])  # of two with one number, the one that came in last
        rows_of_files.update(row["id"] for row in rows[1:][-1:])
        superseded.update(row["id"] for row in rows[:-1])
    hidden = superseded.union(repeated)
    row_of: dict[str, str] = {}
    for same, members in copies.items():
        (_old, (*_order, row_of[same])), *others = sorted(
            (one[-1] in superseded or one[-1] in repeated, one) for one in members
        )
        hidden.update(sid for _old, (*_order, sid) in others if sid not in rows_of_files)
    lines = {sid: line for sid, (line, _number) in chain_of.items()}
    roots: dict[str, str] = {}
    rank = {row["id"]: n for rows in chains.values() for n, row in enumerate(rows)}
    rank |= {sid: rank[version] for sid, version in repeated.items() if version in rank}
    copies_of: dict[str, list[str]] = {}
    for sid, first in firsts.items():
        roots[sid] = root_key(sid, metas[sid], current, find, lineage_of)
        if first != sid:
            copies_of.setdefault(first, []).append(sid)
    return {
        "chains": chains,
        "lineage_of": lines | {sid: lines[version] for sid, version in repeated.items() if version in lines},
        "hidden": hidden,
        "superseded": superseded,
        "roots": roots,
        "rank": rank,
        "content": content,
        "row_of": row_of,
        "copies_of": copies_of,
    }


def older_by_path(library: Any, index: dict[str, Any]) -> set[str]:
    """The older versions whose bytes no row of the list (`index`) has, and of which only the path of their file says
    that they are older: no import linked the newer one to them."""
    held = {f"source.ingest.{run}": sha for run, sha in library.held(library.workspace_id).items()}
    listed = {held.get(sid) for sid in index["content"] if sid not in index["hidden"]}
    alone = {sid for sid in index["superseded"] if held.get(sid) not in listed}
    return alone - build_lineage_index(library._current_map(), library._find_source)["hidden"] if alone else alone
