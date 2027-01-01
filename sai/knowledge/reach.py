"""How far a choice about one source reaches: what leaves with it, what comes back with it, and what its page says of the
newer version. `taken_away` says which version of a file is in use."""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable
from typing import Any

from sai.knowledge.ingestion.stored import PERSONAL
from sai.knowledge.taken_away import (
    _PREFIX,
    ARRIVED_OFF,
    _arrivals,
    _file_of,
    _file_versions,
    _is_copy,
    _listed_versions,
    _marked_on_arrival,
    _Originals,
    drive_file,
    file_is_off,
    last_marks,
    left_out,
    newer_version,
)


def _with_its_file(library: Any, source_id: str, ids: list[str]) -> list[str]:
    """`ids`, the document of this source, without what only a foreign version links to it: a copy of a version that
    came in off because another file has its bytes, and that was never in use, says nothing about the file of that
    version."""
    source = library._find_source(source_id)
    first = str(source.metadata["same_bytes_as"]) if _is_copy(source) else ""
    if first not in ids:
        return ids
    rows = library._stored_rows()
    marks = _arrivals(library, rows)
    told = [(n, row) for n, row in enumerate(rows) if row["source_id"] == first]
    came = next((n for n, _row in told if n in marks), None)
    used = any(n > (came or 0) and not (row.get("off") or row.get("withdrawn")) for n, row in told)
    if came is None or used or file_is_off(library, first, came):
        return ids
    originals = _Originals(library)
    return [sid for sid in ids if sid == source_id or originals.shas(sid) & originals.shas(source_id)]


def with_drive_copies(
    library: Any, source_id: str, linked: Callable[[str], list[str]], personal: bool = False
) -> list[str]:
    """The document of this source and what a Google Drive import ties to it: each version of the same Drive file, and
    each document with
    the same original, whether it came from Drive or from the computer. `linked` names one document's other ids.

    A source in the document passes on the bytes it certainly holds (`_Originals.sure`). What the choice only reached
    passes on the bytes it is known to hold, and nothing when equal text alone reached it. A version of a file from the
    computer that is off only because another file has its bytes leaves alone: that says nothing about its own file.
    `personal`: the choice is Personal (`_Originals.personal`)."""
    ids = _with_its_file(library, source_id, linked(source_id))
    hidden, rows = library.hidden_rows(), library._current_map()
    left = {sid for sid, row in rows.items() if row.get("withdrawn")}.difference(hidden)
    known = [*ids, *sorted({*rows, *hidden, *library._active_ids()} - left - {*ids})]
    files = {sid: name for sid in known if (name := drive_file(library._find_source(sid)))}
    if not files:
        return ids
    originals = _Originals(library, scans_too=personal)
    arrived = _marked_on_arrival(library, library._stored_rows())
    shas = {sid: originals.shas(sid) for sid in known}
    passed_on = {sid: originals.sure(sid) for sid in ids}
    while True:
        names = {files[sid] for sid in passed_on if sid in files}
        mine = {sha for own in passed_on.values() for sha in own}
        from_drive = {sha for sid, own in passed_on.items() if sid in files for sha in own}
        more = [
            sid
            for sid, own in shas.items()
            if sid not in passed_on and (files.get(sid) in names or own & (mine if sid in files else from_drive))
        ]
        if not more:
            return list(passed_on)
        for sid in more:
            sure = files.get(sid) in names or originals.shas(sid, exact=True) & mine
            alone = sid not in files and sid in arrived and not file_is_off(library, sid, arrived[sid])
            for one in [sid] if alone else linked(sid):
                passed_on.setdefault(one, originals.shas(one, exact=True) if sure else set())


def off_with(library: Any, source_id: str) -> list[str]:
    """What 停用 puts off: of the document of this source, what `deleted_with` takes. The newer version of another file,
    which only a copy of its older version ties to this one, stays in use (ADR-159)."""
    ids: list[str] = library.whole_document(source_id)
    if len(ids) == 1:
        return ids
    file = _file_of(source_id, _file_versions(library, by_path=True, repeats=True))
    return _of_file(library, file, ids, _Originals(library))


def deleted_with(library: Any, source_id: str) -> list[str]:
    """What leaves with a delete: the versions of this file and every copy of their content, the whole Drive file too when
    one of them is a copy. The other versions of another file, which only the links tie to it, stay."""
    file = _file_of(source_id, _file_versions(library, by_path=True, repeats=True))
    ids = [*dict.fromkeys(one for sid in (source_id, *file) for one in library.whole_document(sid))]
    return _of_file(library, file, ids, _Originals(library))


def personal_with(library: Any, source_id: str, chosen: float = math.inf) -> list[str]:
    """What leaves with a Personal: the whole document, the versions that came in under the path of this file and every
    copy of their content (ADR-158). `chosen`: the place of the choice in the shelf log, when a start finishes it. What
    came in since is not part of it."""
    files = _file_versions(library, [source_id], by_path=True, back=[source_id], repeats=True)
    file, ids = _file_of(source_id, files), library.whole_document(source_id, personal=True)
    more = [one for sid in file if sid not in ids for one in library.whole_document(sid, personal=True)]
    came: dict[str, int] = {}
    for row in library._stored_rows():
        came.setdefault(str(row["source_id"]), row["place"])
    ids = [*dict.fromkeys([*ids, *_of_file(library, file, more, _Originals(library, scans_too=True))])]
    return [sid for sid in ids if sid == source_id or came.get(sid, 0) <= chosen]


def _of_file(library: Any, file: list[str], ids: list[str], originals: _Originals) -> list[str]:
    """Those of `ids` that are in this file or hold the content of one of its versions, and the whole Drive file when one
    of them does."""
    find = library._find_source
    if not (mine := {sha for sid in file for sha in originals.shas(sid)}):
        return ids
    names = {name for sid in ids if originals.shas(sid) & mine and (name := drive_file(find(sid)))}
    return [
        sid
        for sid in ids
        if sid in file or drive_file(find(sid)) in names or not (own := originals.shas(sid)) or own & mine
    ]


def off_in_document(library: Any, source_id: str) -> set[str]:
    """The turned-off sources among those that 停用 on this one reaches, without the older versions of a file
    and their copies: the newest version took their place. A copy the person asks about itself is in, and so is another
    file that 停用 took along (`_taken_along`), when the file that it went off with comes back."""
    off: set[str] = library.off_ids(library._stored_rows())
    if not off:
        return off
    off &= set(off_with(library, source_id))
    if not off:
        return off
    originals, whole = _Originals(library), frozenset(off)
    asked = originals.shas(source_id)
    mine = {sid for sid in library._linked_ids(source_id) if sid == source_id or originals.shas(sid) & asked}
    files = _listed_versions(library)
    along: dict[str, set[str]] = {}
    for *older, newest in files:
        if whole.isdisjoint(older):
            continue
        off.difference_update(older)
        old = {sha for sid in older for sha in originals.shas(sid)} - originals.shas(newest)
        copies = {sid for sid in off - mine - {newest} if originals.shas(sid) & old}
        along[newest] = copies & _taken_along(library, originals, [*older, newest], whole)
        off -= copies - along[newest]
    for newest in along.keys() & whole - off:
        off -= along[newest]
    return off


def _taken_along(library: Any, originals: _Originals, versions: list[str], off: frozenset[str]) -> set[str]:
    """Those of the sources in `off` that went off together with this file, after it was last in use. The order of the
    rows tells it. One that came in with the mark was off before. Not the one that the person pressed 停用 on, which the
    rows of the press name first. For a file from Drive only other Drive files count, and a copy from the computer waits
    in the Library as 已停用. For a file from the computer each copy counts, because the Library has no row for it, but
    none with the bytes that the person pressed 停用 on in another file."""
    since: dict[str, tuple[int, str]] = {}
    used: dict[str, int] = {}
    known: set[str] = set()
    for n, row in enumerate(library._stored_rows()):
        sid = str(row["source_id"])
        if row.get("off"):
            if row.get("reason") == ARRIVED_OFF and sid not in since:
                used.pop(sid, None)  # it has an import row, but it was never in use
            since.setdefault(sid, (n if sid in known else -1, str((row.get("copies") or [sid])[0])))
        elif "off" in row or row.get("withdrawn") or sid not in known:
            since.pop(sid, None)
            if sid in versions and not row.get("withdrawn"):
                used[sid] = n
        known.add(sid)
    last = max(used.values(), default=-1)
    went = {sid: pressed for sid, (n, pressed) in since.items() if n > last and sid in off and sid != pressed}
    if drive_file(library._find_source(versions[-1])):
        return {sid for sid in went if drive_file(library._find_source(sid))}
    return {
        sid for sid, pressed in went.items() if pressed in versions or not originals.shas(pressed) & originals.shas(sid)
    }


def beside(library: Any, source_id: str) -> bool:
    """Whether this older version came back with an import under a path where its file never was. The newer version is in
    use, and 重新啟用 on this one makes it the file at that path."""
    places = library.paths(library.workspace_id)
    _first, now, at = places.get(source_id.removeprefix(_PREFIX), ("", "", 0))
    if not at or source_id not in library.off_ids(library._stored_rows()):
        return False
    ids = next((ids for ids in _listed_versions(library) if source_id in ids[:-1]), [])
    return bool(ids) and all(
        now not in places.get(sid.removeprefix(_PREFIX), ())[:2] for sid in ids if sid != source_id
    )


def newer_in_use(library: Any, source_id: str) -> dict[str, Any]:
    """For the page of a source that is off: the `newer` version of its content, and whether 重新啟用 works on
    this one. `personal`: the person called its content Personal, so 重新啟用 cannot put it in use."""
    if left_out(library, [source_id]).get(source_id) == PERSONAL:
        return {"newer": None, "beside": False, "personal": True}
    if newer := newer_version(library, source_id):
        return {"newer": newer, "beside": beside(library, source_id)}
    arrived = last_marks(library._stored_rows()).get(source_id) == ARRIVED_OFF
    newer = replaced_by(library, [source_id]).get(source_id) if arrived else None
    return {"newer": newer, "beside": newer is not None}


def replaced_by(library: Any, source_ids: Iterable[str]) -> dict[str, str]:
    """The newest version of the file whose older version has the bytes of each of these sources, when it is not off."""
    originals, off = _Originals(library), library.off_ids(library._stored_rows())
    newest: dict[str, str] = {}
    for *older, last in _listed_versions(library):
        for sha in {sha for sid in older for sha in originals.shas(sid)} if last not in off else ():
            newest.setdefault(sha, last)
    return {sid: newest[sha] for sid in source_ids for sha in originals.shas(sid) if sha in newest}
