"""The import records whose content is damaged, and the person's way to remove one. Nothing repairs such a file, and
only the unchanged original brings its documents back."""

from __future__ import annotations

import shutil
from datetime import datetime, timezone
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Any

from sai.knowledge.ingestion.stored import (
    CONFIRMED,
    CollectionBroken,
    CollectionError,
    new_collection,
    record_of,
)

if TYPE_CHECKING:
    from sai.knowledge.ingestion.collection import CollectionService
    from sai.knowledge.library import Library


def _documents(library: Library, file: str) -> list[str]:
    """What only this record hides: what the Library listed, and what is in use without a row of its own there."""
    unread = library.unread(library.workspace_id)
    rowless = {source.id for source in library._unshelved(library._current_map(library._stored_rows()))}
    rows = library.hidden_rows().keys() | rowless
    return sorted(sid for sid in rows if record_of(sid) == file and unread.hides(sid))


def _name(library: Library, source_id: str) -> str:
    """The file name, as Settings has it in the list of files to import again."""
    source = library._find_source(source_id)
    return PurePosixPath(str(source.uri or "")).name if source is not None else source_id


def damaged_records(service: CollectionService, library: Library) -> list[dict[str, Any]]:
    """Each damaged record with the names of the documents that go with it. One that another program holds is not
    damaged: it comes back by itself."""
    found = []
    for cid in library.unread(library.workspace_id).ids:
        try:
            service.get(cid, library.workspace_id)
        except CollectionBroken:
            file = f"{cid}.json"
            found.append({"file": file, "documents": [_name(library, sid) for sid in _documents(library, file)]})
        except CollectionError:
            continue
    return found


def _let_go(library: Library, source_ids: list[str]) -> None:
    """The exported copies of these sources become files of the person, which no sync removes or overwrites: one can be
    the last copy they can open."""
    export = library.archive_export
    if export is None:
        return
    with export._lock:
        state = export._load()
        if [sid for sid in source_ids if state["entries"].pop(sid, None)]:
            export._save(state)


def remove_damaged(service: CollectionService, library: Library, file: str) -> bool:
    """Deletes the documents of this record and puts an empty record in its place. The stored originals and
    the exported copies stay, and so does a copy of the damaged file beside the new one. False: no damaged record has
    this name.

    The export lets go of the copies first, outside the locks that a sync needs while it holds its own. Then come the
    rows. A stop after them leaves the record in the list without documents, and the next press ends
    it. An empty record and no missing one: a run that no record tells of still names its original, so that a
    Personal choice about those bytes holds."""
    cid = file.removesuffix(".json")
    if cid not in library.unread(library.workspace_id).ids:
        return False
    try:
        service.get(cid, library.workspace_id)
        return False
    except CollectionBroken:
        _let_go(library, _documents(library, file))
    with service._lock:
        try:
            service.get(cid, library.workspace_id)
            return False
        except CollectionBroken:
            pass
        with library._lock:
            ids = _documents(library, file)
            for sid in ids:
                library._append(sid, by="owner", reason="deleted", withdrawn=True, copies=ids)
        path = service._state_path(cid)
        shutil.copyfile(path, path.with_suffix(f".damaged-{path.stat().st_mtime_ns}"))
        empty = new_collection(
            library.workspace_id, "", created_at=datetime.now(timezone.utc).isoformat(), loose_is_new=False
        )
        service._save({**empty, "id": cid, "status": CONFIRMED})
    library._unpublish_archive()
    return True
