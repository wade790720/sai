"""Collection intake under /v1/collections, and the promote path every activation shares."""

from __future__ import annotations

import contextlib
import logging
import threading
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Any, cast
from urllib.parse import unquote

from sai.knowledge.ingestion.stored import PERSONAL
from sai.knowledge.models import KnowledgeScope, KnowledgeScopeKind
from sai.knowledge.personal_only import comes_with
from sai.knowledge.reach import beside, off_in_document, off_with, replaced_by
from sai.knowledge.same_file import the_same_file
from sai.knowledge.standing_grant import consent_id
from sai.knowledge.taken_away import (
    KNOWLEDGE_CHOSEN,
    RECLASSIFIED,
    TURNED_ON_BESIDE,
    file_is_off,
    list_drive_withdrawals,
    older_versions,
    replace_older,
    stay_off,
)
from sai.knowledge.workspace_store import WorkspaceKnowledgeError, archive_promoted_bundle, promote_bundle
from sai.runtime import http_input
from sai.runtime.core import SaiCore
from sai.runtime.routes._handler import Body, Handler, Qs

#: Two promotes of one run at the same time can leave neither file in place. A reload holds the files open, and
#: Windows then refuses to archive them.
_PROMOTE_LOCK = threading.Lock()


def _promote(core: Any, run_id: str, scope: KnowledgeScope) -> Any:
    """A re-read source takes the place of its older text in Knowledge."""
    with _PROMOTE_LOCK:
        bundle = promote_bundle(run_id, destination_scope=scope, workspace_root=core.knowledge.root)
        if scope.id == core.workspace_id and any(s.metadata.get("reread") for s in bundle.sources):
            for old in core.library.replaced_ids(f"source.ingest.{run_id}"):
                archive_promoted_bundle(
                    old.removeprefix("source.ingest."), destination_scope=scope, workspace_root=core.knowledge.root
                )
        return bundle


def _shelve_activated(core: Any, *bundles: Any) -> None:
    """Record activated bundles in the Library, then queue them for growth and refining. Neither waits for a model."""
    library = getattr(core, "library", None)
    if library is None:
        return
    added: list[str] = []
    for bundle in filter(None, bundles):
        try:
            added += [row["source_id"] for row in library.on_promoted(bundle)]
        except Exception:
            logging.getLogger("sai.runtime.server").exception("library record after promote failed")
    if added and getattr(core, "auto_growth", None) is not None:
        core.auto_growth.on_activated(added)


def turn_off(core: Any, source_id: str, same: Iterable[str] = ()) -> None:
    """停用 (ADR-138): every version of the file and every copy of their content leaves answers, growth and refining, and
    stays in the Library (ADR-159). The marks come first: a stop before the archive is finished at the next start.
    `same` as in `Library.delete`."""
    with the_same_file(core.library, source_id, same):
        ids = off_with(core.library, source_id)
        for sid in ids:
            core.library.add(sid, reason="late")  # its import failed to: a mark as first row is one set on arrival
        # The pressed one first: 重新啟用 asks which one that was (`_taken_along`).
        core.library.set_off([source_id, *(sid for sid in ids if sid != source_id)], True)
    archive_off(core)


def archive_off(core: Any) -> None:
    """Archives each turned-off source that is still in Knowledge, and the versions that a newer one replaced."""
    replace_older(core.library)
    scope = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=core.workspace_id)
    with _PROMOTE_LOCK:
        live = core.library.off_ids(core.library._stored_rows()) & core.library._active_ids()
        for sid in live:
            archive_promoted_bundle(
                sid.removeprefix("source.ingest."), destination_scope=scope, workspace_root=core.knowledge.root
            )
        if live:
            core.knowledge.reload()


def turn_on(core: Any, source_id: str) -> None:
    """Takes back what 停用 took out of this document. The marks go last, so a stop or a copy that cannot be read
    leaves the document off. An older version that has a path of its own (`beside`) comes into use alone."""
    alone = beside(core.library, source_id)
    ids = [source_id] if alone else sorted(off_in_document(core.library, source_id))
    if not ids:
        return
    left = core.collections.kept_out(core.workspace_id, [sid.removeprefix("source.ingest.") for sid in ids])
    ids = [sid for sid in ids if left.get(sid.removeprefix("source.ingest.")) != PERSONAL]
    scope = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=core.workspace_id)
    live = core.library._active_ids()
    runs = [sid.removeprefix("source.ingest.") for sid in ids if sid not in live]
    try:
        bundles = [(run, _promote(core, run, scope)) for run in runs]
    except Exception:
        with _PROMOTE_LOCK:
            core.knowledge.reload()
        archive_off(core)
        raise
    core.library.set_off(ids, False, on=TURNED_ON_BESIDE if alone else "turned_on")
    with _PROMOTE_LOCK:
        bundles = still_wanted(core, bundles)
    archive_off(core)  # a version that was off for the bytes of another file now takes the place of the older one
    _shelve_activated(core, *(bundle for _run, bundle in bundles))


def still_wanted(core: Any, bundles: list[tuple[str, Any]], added: str | None = None) -> list[tuple[str, Any]]:
    """Archives what the person took away while it was promoted, and reads Knowledge again. Such a choice has either
    saved, and is read here, or waits for `_PROMOTE_LOCK`, which the caller holds."""
    scope = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=core.workspace_id)
    out = core.collections.kept_out(core.workspace_id, [r for r, _ in bundles], added) if bundles else {}
    for run_id in out:
        archive_promoted_bundle(run_id, destination_scope=scope, workspace_root=core.knowledge.root)
    core.knowledge.reload()
    return [(run_id, bundle) for run_id, bundle in bundles if run_id not in out]


def _bring_back(core: Any, source_ids: list[str]) -> list[dict[str, Any]]:
    """What left as Personal together with these sources and comes back with them, first: a stop in between leaves the
    import itself to the next start, and so does a file that another program holds (OSError). An older reading or
    version comes back to the Library, and only the last one to use. Returns what cannot come back, without a file whose
    bytes come in now."""
    library = core.library
    ids = comes_with(library, source_ids)
    if not ids:
        return []
    found = [source for sid in [*source_ids, *ids] if (source := library._find_source(sid))]
    replaced = {str(one.metadata.get("revision_of")) for one in found if one.metadata.get("reread")}
    off = stay_off(library, [*source_ids, *ids])  # first: a newer version that stays off replaces nothing
    replaced |= off | older_versions(library, [*source_ids, *ids])
    scope = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=core.workspace_id)
    bundles, failed = [], []
    held = library.held(core.workspace_id)
    arriving = {held.get(sid.removeprefix("source.ingest.")) for sid in source_ids}
    for sid in ids:
        run_id = sid.removeprefix("source.ingest.")
        try:
            if sid not in replaced:
                bundles.append((run_id, _promote(core, run_id, scope)))
        except (WorkspaceKnowledgeError, ValueError) as exc:
            if held.get(run_id) not in arriving:
                failed.append({"path": library.display_title(sid), "error": str(exc)})
    with _PROMOTE_LOCK:
        bundles = still_wanted(core, bundles)
        runs = [run_id for run_id, _bundle in bundles]
        for sid in replaced.intersection(ids).union(f"source.ingest.{run_id}" for run_id in runs):
            library.restore(sid, withdrawn_for=RECLASSIFIED, reason=KNOWLEDGE_CHOSEN)
        _mark_in_use(core, runs)
    archive_off(core)
    return failed


def _mark_in_use(core: Any, run_ids: list[str]) -> None:
    """In the collection each of these files was first imported with."""
    from sai.knowledge.ingestion.stored import CollectionError

    for run_id in run_ids:
        if run_id.startswith("col_"):
            with contextlib.suppress(CollectionError):
                core.collections.mark_activated(run_id.partition("-")[0], core.workspace_id, [run_id])


def _activate_collection(
    core: Any, collection_id: str, targets: list[dict[str, Any]], added: str | None = None
) -> dict[str, Any]:
    """`added` as in `left_out`, for a start that finishes their import. A file that Sai does not use, because it is off or
    because a newer version is in use, is not among the `activated`."""
    scope = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=core.workspace_id)
    known = getattr(core, "library", None) is not None
    bundles: list[tuple[str, Any]] = []
    targets = list({i["run_id"]: i for i in targets}.values())  # two names with one content can be one source
    sids = [f"source.ingest.{i['run_id']}" for i in targets]
    # Before the others come back: one that returns turned off says nothing about the file that the person chose now.
    out = stay_off(core.library, sids) if known else set[str]()
    try:
        failed = _bring_back(core, sids) if known else []
    except OSError as exc:
        waiting = [{"path": item["path"], "error": str(exc)} for item in targets]
        view = core.collections.get(collection_id, core.workspace_id)
        return {"collection": view, "activated": [], "failed": waiting}
    older = older_versions(core.library, sids) if known else set[str]()
    for item in targets:
        try:
            if f"source.ingest.{item['run_id']}" in out | older:
                continue
            bundles.append((item["run_id"], _promote(core, item["run_id"], scope)))
        except (WorkspaceKnowledgeError, OSError, ValueError) as exc:
            failed.append({"path": item["path"], "error": str(exc)})
    with _PROMOTE_LOCK:
        bundles = still_wanted(core, bundles, added)
        if known:
            for sid in older:
                if not core.library.restore(sid, withdrawn_for=RECLASSIFIED, reason=KNOWLEDGE_CHOSEN):
                    core.library.add(sid, reason="late")  # the report then says which newer version is in use
            for run_id, _bundle in bundles:
                if core.library.restore(f"source.ingest.{run_id}", withdrawn_for=RECLASSIFIED, reason=KNOWLEDGE_CHOSEN):
                    _mark_in_use(core, [run_id])
        _shelve_activated(core, *(bundle for _run, bundle in bundles))
        collection = core.collections.mark_activated(collection_id, core.workspace_id, [r for r, _ in bundles])
    if known:
        archive_off(core)  # a new version takes the place of the older one, also when it stays off
        from sai.runtime.staged_activation import bring_drive_back

        try:
            bring_drive_back(core)
        except Exception:  # the next start tries again
            logging.getLogger("sai.runtime.server").exception("a Google Drive file did not come back after Personal")
    return {"collection": collection, "activated": [r for r, _ in bundles], "failed": failed}


def _withdraw_personal(core: Any, collection_id: str) -> None:
    """Takes every file this collection has marked as leaving out of the Library and out of retrieval."""
    scope = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=core.workspace_id)
    with _PROMOTE_LOCK:
        taken, done = core.collections.take_out_personal(collection_id, core.workspace_id)
        leaving = {run_id for runs in taken.values() for run_id in runs}
        # All leave the Library first, so an archive that fails leaves none of them in use.
        for run_id in leaving:
            if getattr(core, "library", None) is not None:
                core.library.withdraw(f"source.ingest.{run_id}", reason=RECLASSIFIED)
        for run_id in leaving:
            archive_promoted_bundle(run_id, destination_scope=scope, workspace_root=core.knowledge.root)
        if leaving:
            core.knowledge.reload()
        if done:
            core.collections.mark_left(collection_id, core.workspace_id, done)


def finish_withdrawals(core: Any) -> None:
    """Withdraws what a stop, or a failure nobody repeated, left in use after its Personal choice was saved, and lists
    the Drive files that the older 停用 in Settings hid."""
    log = logging.getLogger("sai.runtime.server")
    try:
        active = {source.id for source in core.knowledge.list_sources(scope_id=core.workspace_id)}
        core.collections.mark_still_active(core.workspace_id, active)
    except Exception:
        log.exception("files called Personal before the mark existed were not checked")
    try:
        list_drive_withdrawals(core.library)
    except Exception:  # the next start tries again
        log.exception("Drive files turned off in Settings were not put back in the Library")
    for collection_id in core.collections.leaving(core.workspace_id):
        try:
            _withdraw_personal(core, collection_id)
        except Exception:  # the mark stays: readers leave the file out, and the next start tries again
            log.exception("withdrawal of %s not finished", collection_id)


def _names_the_collection(exc: Exception) -> bool:
    """Whether the request itself is refused. A held shelf log is not about the collection: its files are stored, so
    the activation failed like any other (SAI-683)."""
    from sai.knowledge.ingestion.stored import CollectionError, ShelfLogBusy

    return isinstance(exc, CollectionError) and not isinstance(exc, ShelfLogBusy)


def _imported(core: Any, collection_id: str, targets: Any) -> dict[str, Any]:
    """SAI-474: shelving an import is a background job the orb reports when it ends. With nothing to
    shelve no job ran, so nothing is reported; a first-run Instagram export leaves no Knowledge."""
    if not targets:
        return _activate_collection(core, collection_id, targets)
    try:
        out = _activate_collection(core, collection_id, targets)
    except Exception as exc:
        if _names_the_collection(exc):
            raise
        core.note_job("import", False, collection_id, {"view": "lib"})
        raise
    core.note_job("import", not out["failed"], collection_id, {"view": "lib"})
    return out


def _upload_collection_file(h: Handler, core: Any) -> None:
    """INTAKE-COLLECTION-001: one file of a collection, through the same
    bounded upload reader. X-Sai-Path is the file's path inside the
    collection (percent-encoded UTF-8): a label kept with the bytes,
    never a path Sai opens."""
    from sai.knowledge.ingestion.collection import ZIP_BYTES, CollectionError

    limits = core.attachments.limits
    try:
        rel = unquote(h.headers.get("X-Sai-Path") or h.headers.get("X-Sai-Filename") or "", errors="strict")
    except UnicodeDecodeError:
        rel = ""

    def stream(sink: Callable[[bytes], None]) -> int:
        n = http_input.stream_body(
            h.rfile,
            cast("Mapping[str, str]", h.headers),
            h.connection,
            max_bytes=ZIP_BYTES,
            deadline_s=limits.upload_deadline_s * 5,
            required=True,
            sink=sink,
        )
        h._mark_body_consumed()
        return n

    try:
        declared = http_input.declared_length(cast("Mapping[str, str]", h.headers))
        if declared is None or h.headers.get("Transfer-Encoding"):
            stream(lambda _chunk: None)
        result = core.collections.add_file(
            h.headers.get("X-Sai-Collection", ""),
            core.workspace_id,
            rel,
            stream,
            source=h.headers.get("X-Sai-Source", ""),
        )
    except http_input.BodyError as exc:
        if exc.code == "body_too_large":
            h._json(413, {"ok": False, "error": "file_too_large", "message": "the file is too large"})
            return
        h._reject_body(exc)
        return
    except CollectionError as exc:
        h._json(exc.status, exc.payload())
        return
    h._json(201, {"ok": True, "collection_file": result})


def _on_arrival(core: Any, collection_id: str, view: dict[str, Any]) -> dict[str, Any]:
    """ADR-134 point 10: a Library import is active on arrival, through the release path. The files are
    stored by then, so an activation that fails is `activation_error` beside the collection, not a failed request;
    the next inventory of the collection tries it again."""
    if not core.collections.active_on_arrival(collection_id, core.workspace_id):
        return {"collection": view}
    try:
        with core.collections.release_lock(collection_id):
            targets = core.collections.knowledge_targets(collection_id, core.workspace_id)
            if not targets:
                return {"collection": view}
            out = _imported(core, collection_id, targets)
    except Exception as exc:
        if _names_the_collection(exc):
            raise
        logging.getLogger("sai.runtime.server").exception("%s was stored but not activated", collection_id)
        out = {"collection": core.collections.get(collection_id, core.workspace_id), "failed": []}
    else:
        if not out["failed"]:
            return {"collection": out["collection"]}
    error = {"error": "activation_failed", "failed": out["failed"]}
    return {"collection": out["collection"], "activation_error": error}


def _shown(core: Any, view: dict[str, Any]) -> dict[str, Any]:
    """The collection, with `off` on each file whose source is turned off (`newest`: the version in use of the file
    whose older version it is, `same_as_off`: a new version that only another file with its content keeps out), and
    every route its images could be sent to for reading, shown before anything is sent. `deleted`: the person deleted the
    source, so no choice on this import brings it back."""
    vision = getattr(core.attachments, "vision", None)
    off = core.library.off_ids() if getattr(core, "library", None) is not None else set()
    off &= {f"source.ingest.{i.get('run_id')}" for i in view["items"]}
    newest = replaced_by(core.library, off) if off else {}
    rows = core.library._current_map() if getattr(core, "library", None) is not None else {}
    gone = {sid for sid, row in rows.items() if row.get("withdrawn") and row.get("reason") != RECLASSIFIED}
    items = [
        {
            **{key: value for key, value in i.items() if key != "kept_personal"},
            "off": True,
            "newest": newest.get(sid),
            "same_as_off": bool(i.get("revision_of")) and not file_is_off(core.library, sid),
        }
        if (sid := f"source.ingest.{i.get('run_id')}") in off
        else {**i, "deleted": True}
        if sid in gone
        else i
        for i in view["items"]
    ]
    return {**view, "items": items, "vision_routes": vision.eligible() if vision is not None else []}


def _read_images(h: Handler, core: Any, collection_id: str, consent: Any) -> None:
    """The images go only to the routes the person ticked for this import (ADR-049), matched on provider, model
    and host, so a route that changed since is not covered."""
    vision = getattr(core.attachments, "vision", None)
    eligible = vision.eligible() if vision is not None else []
    approved = vision.approved_routes(eligible, consent) if vision is not None else []
    if vision is None or not approved:
        code = "vision_consent_required" if eligible else "vision_provider_unavailable"
        h._json(409, {"ok": False, "error": code, "message": "no approved route can read images"})
        return
    with core.collections.release_lock(collection_id):
        view = core.collections.read_images(collection_id, core.workspace_id, vision.reader(approved))
    body = _on_arrival(core, collection_id, view)
    h._json(200, {"ok": True, **body, "collection": _shown(core, body["collection"])})


def _collection_route(h: Handler, core: Any, method: str, path: str, data: dict[str, Any]) -> None:
    """INTAKE-COLLECTION-001. Upload never activates; inventory activates only a Library import (ADR-134 point 10).
    release (INTAKE-ONEFLOW-001) activates Knowledge through the same
    activate path. activate itself still requires a confirmed split."""
    from sai.knowledge.ingestion.stored import CollectionBusy, CollectionError

    parts = path[len("/v1/collections") :].strip("/").split("/")
    try:
        if method == "GET" and len(parts) == 1 and parts[0]:
            view = core.collections.get(parts[0], core.workspace_id)
            h._json(200, {"ok": True, "collection": _shown(core, view)})
        elif method != "POST":
            h._json(404, {"ok": False, "error": "not_found"})
        elif parts == [""]:
            h._json(
                201,
                {
                    "ok": True,
                    "collection": core.collections.create(
                        core.workspace_id,
                        str(data.get("name") or ""),
                        loose_is_new=data.get("loose_is_new") is True,
                        consent=consent_id(core.auto_growth),
                    ),
                },
            )
        elif len(parts) == 2 and parts[1] == "inventory":
            body = _on_arrival(core, parts[0], core.collections.inventory(parts[0], core.workspace_id))
            h._json(200, {"ok": True, **body, "collection": _shown(core, body["collection"])})
        elif len(parts) == 2 and parts[1] == "read-images":
            _read_images(h, core, parts[0], data.get("vision_consent"))
        elif len(parts) == 2 and parts[1] == "confirm":
            routes = got if isinstance(got := data.get("routes"), dict) else {}
            normalized = {str(k): str(v) for k, v in routes.items()}
            with core.collections.release_lock(parts[0]):
                core.collections.confirm(parts[0], core.workspace_id, normalized, core.personal_context)
                try:
                    _withdraw_personal(core, parts[0])
                except Exception as exc:
                    # Readers follow the mark. The folder copy is a file, so it needs a sync to leave.
                    core.library.archive_export.request_sync(library_changed=True)
                    if isinstance(exc, PermissionError):
                        raise CollectionBusy(Path(exc.filename or f"{parts[0]}.json").name) from exc
                    raise
                if core.collections.unplaced(parts[0], core.workspace_id):
                    raise CollectionBusy(core.library.marks.file.name)
                view = core.collections.get(parts[0], core.workspace_id)
            h._json(200, {"ok": True, "collection": _shown(core, view)})
        elif len(parts) == 2 and parts[1] == "reread":
            h._json(200, {"ok": True, **core.collections.reread(parts[0], core.workspace_id)})
        elif len(parts) == 2 and parts[1] == "release":
            current = core.collections.get(parts[0], core.workspace_id)
            if current["status"] == "OPEN":
                core.collections.inventory(parts[0], core.workspace_id)
            with core.collections.release_lock(parts[0]):
                targets = core.collections.knowledge_targets(parts[0], core.workspace_id)
                out = _imported(core, parts[0], targets)
            h._json(200, {"ok": True, **out, "collection": _shown(core, out["collection"])})
        elif len(parts) == 2 and parts[1] == "activate":
            folder = data.get("folder")
            with core.collections.release_lock(parts[0]):
                targets = core.collections.activation_targets(
                    parts[0], core.workspace_id, None if folder is None else str(folder)
                )
                out = _imported(core, parts[0], targets)
            h._json(200, {"ok": True, **out, "collection": _shown(core, out["collection"])})
        else:
            h._json(404, {"ok": False, "error": "not_found"})
    except CollectionError as exc:
        h._json(exc.status, exc.payload())


def handle(h: Handler, core: SaiCore, method: str, path: str, qs: Qs, data: Body) -> None:
    if method == "GET" and path.startswith("/v1/collections/"):
        _collection_route(h, core, "GET", path, {})
        return

    if method == "POST" and (path == "/v1/collections" or path.startswith("/v1/collections/")):
        _collection_route(h, core, "POST", path, data)
        return

    h._json(404, {"ok": False, "error": "not_found"})
