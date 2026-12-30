"""Collection intake (INTAKE-COLLECTION-001): a folder, a zip or a multi-file
drop becomes one collection.

    upload (POST /v1/attachments with X-Sai-Collection; bytes only, never a
    local path) -> content-addressed blobs + each file's relative path
    -> inventory: every readable document staged through K-003A, unreadable
       files with a reason code, images an HTML page references kept as its
       figures, topics per folder, a triage proposal (Knowledge or Personal
       Context)
    -> release activates every staged document on the manual activate path,
       a file Sai triaged as Personal too (ADR-134 point 10); confirm writes
       Personal Context CANDIDATEs for Personal items, an Instagram export
       (never activated) included.
    A Library 匯入檔案 collection (loose_is_new) runs the release step at the end of
    inventory and read-images (the runtime route does it), so it is active on arrival.

Inventory calls no model and reads no image. read_images sends the images and
the pages of scanned PDFs to the vision routes the person approved (their text
becomes the source, image_ocr, MODEL_DERIVED); nothing else here calls a model. Release does not activate by
itself: the runtime route does, through the same promote path as a manual
activate. One document is one independence group (LIB-IDEAL-004): its versions and same-bytes copies share
the document root's key; two documents in one folder are two groups.
"""

from __future__ import annotations

import contextlib
import functools
import hashlib
import json
import logging
import os
import posixpath
import re
import secrets
import shutil
import sys
import tempfile
import threading
from collections.abc import Callable, Iterable
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

from sai.attachments.store import AttachmentStore, replace_when_free
from sai.erase import is_link
from sai.knowledge.ingestion import instagram
from sai.knowledge.ingestion.collection_paths import (
    _ext,
    _folder,
    _identity_path,
    _layout,
    _resolve,
    clean_path,
    identity_key,
)
from sai.knowledge.ingestion.collection_zip import expand_zip
from sai.knowledge.ingestion.intake import (
    IMAGE_NO_TEXT,
    PDF_NO_TEXT_LAYER,
    RENDER_FAILURES,
    IngestionIntakeError,
    OcrReader,
    load_source,
)
from sai.knowledge.ingestion.models import IngestionRequest, IngestionRun, IngestionRunStatus, IngestionSourceType
from sai.knowledge.ingestion.normalize import content_sha256, normalize_text, strip_boilerplate
from sai.knowledge.ingestion.pipeline import IngestionError, default_staging_root, run_ingestion
from sai.knowledge.ingestion.stored import (
    CONFIRMED,
    FIGURE,
    IMAGE,
    INVENTORIED,
    KNOWLEDGE,
    OPEN,
    PERSONAL,
    STAGED,
    UNREADABLE,
    UNSUPPORTED,
    CollectionBroken,
    CollectionBusy,
    CollectionError,
    CollectionGone,
    KeptFiles,
    activates,
    choices_in,
    independence,
    inherited_key,
    instant,
    is_own_run,
    leaving_runs,
    new_collection,
    opened,
    personal_among,
    read_beside_saves,
    read_leaving,
    sha_of,
    staged_metadata,
    stored_collections,
    summarize,
)
from sai.knowledge.ingestion.triage import triage_document, triage_image
from sai.knowledge.models import KnowledgeScope, KnowledgeScopeKind
from sai.knowledge.personal_only import known_as
from sai.knowledge.standing_grant import IMPORT_CONSENT
from sai.knowledge.taken_away import called_personal, left_out, personal_shas

if TYPE_CHECKING:
    from sai.knowledge.library import Library
    from sai.knowledge.shelf_marks import ShelfMarks

_log = logging.getLogger(__name__)

MB = 1024 * 1024
FILE_BYTES = 20 * MB
ZIP_BYTES = 300 * MB
ZIP_EXPANDED_BYTES = 600 * MB
MAX_FILES = 5000

DOC_TYPES = {
    ".html": IngestionSourceType.HTML, ".htm": IngestionSourceType.HTML, ".pdf": IngestionSourceType.PDF,
    ".md": IngestionSourceType.MARKDOWN, ".markdown": IngestionSourceType.MARKDOWN, ".txt": IngestionSourceType.TEXT,
}
IMAGE_EXT = frozenset({".jpg", ".jpeg", ".png", ".webp", ".gif"})
ZIP_EXT = ".zip"
#: What an item says of its source beside the run.
_KNOWN_BY = ("independence_key", "same_bytes_as", "revision_of", "revision", "lineage", "restored_from")


_ID = re.compile(r"col_(?:w[0-9a-f]{7}|[0-9a-f]{8})[0-9a-f]{12}")


class _CalledPersonal(Exception):
    """The person called these bytes Personal, so no reader gets them."""


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


class CollectionService:
    def __init__(self, *, persist: bool = False, root: Path | None = None, staging_root: Path | None = None) -> None:
        if root is None:
            if persist:
                from sai.paths import get_data_dir

                root = get_data_dir() / "collections"
            else:
                root = Path(tempfile.mkdtemp(prefix="sai-collections-"))
        self.root = Path(root)
        self._staging_root = staging_root
        self.blobs = AttachmentStore(root=self.root)
        self._lock = threading.RLock()
        self._saving = threading.Lock()
        self._releases: dict[str, threading.Lock] = {}
        self.library: Library | None = None
        self._kept = KeptFiles(self.root, lambda: self.staging_root, self._readable)
        self.unread, self.held, self.known = self._kept.unread, self._kept.held, self._kept.known
        self.unplaced, self.paths = self._kept.unplaced, self._kept.paths
        self._kept.places = lambda ws: marks.places() if (marks := self._shelf_marks(ws)) else {}
        self._kept.left_as_personal = lambda ws: called_personal(self.library, ws)
        self._parsed: dict[str, tuple[tuple[int, int, int], dict[str, Any]]] = {}

    def _readable(self) -> None:
        if self.library is not None:
            self.library._publish_archive()

    @property
    def staging_root(self) -> Path:
        return Path(self._staging_root) if self._staging_root else default_staging_root()

    def _state_path(self, collection_id: str) -> Path:
        if not _ID.fullmatch(collection_id or ""):
            raise CollectionError(404, "collection_not_found", "no such collection")
        return self.root / "state" / f"{collection_id}.json"

    def _load(self, collection_id: str, workspace_id: str) -> dict[str, Any]:
        path = self._state_path(collection_id)
        try:
            state = read_beside_saves(path, self._saving)
        except FileNotFoundError:
            state = None
        except (OSError, ValueError) as exc:
            if not self._kept.elsewhere(collection_id, workspace_id):
                raise (CollectionBroken if isinstance(exc, ValueError) else CollectionBusy)(path.name) from exc
            state = None
        # OQ-030: another workspace's collection answers like a missing one.
        if state is None or state["workspace_id"] != workspace_id:
            raise CollectionError(404, "collection_not_found", "no such collection")
        return state

    def _load_to_import(self, collection_id: str, workspace_id: str) -> dict[str, Any]:
        """The other held records stop this import too, so the answer names them with its own."""
        try:
            return self._load(collection_id, workspace_id)
        except CollectionBusy as own:
            raise CollectionBusy(*dict.fromkeys((*own.files, *self._kept.on_disk(workspace_id)[1]))) from own

    def _read_only(self, collection_id: str, workspace_id: str) -> dict[str, Any]:
        try:
            st = self._state_path(collection_id).stat()
            key = (st.st_size, st.st_mtime_ns, st.st_ino)
        except OSError:
            key = None
        cached = self._parsed.get(collection_id)
        if key is not None and cached is not None and cached[0] == key and cached[1].get("workspace_id") == workspace_id:
            return cached[1]
        try:
            state = self._load(collection_id, workspace_id)
        except CollectionError:
            self._parsed.pop(collection_id, None)
            raise
        if key is not None:
            self._parsed[collection_id] = (key, state)
        return state

    def original(self, workspace_id: str, uri: str) -> tuple[Path, str] | None:
        """The stored bytes of one collection file, by its source uri `collection:<id>/<path>`.

        Returns (blob path, file name), or None when the uri is not a collection file,
        the collection belongs to another workspace, or the blob is gone. A state file another
        program holds is CollectionBusy: nobody can tell yet whether the blob is there.
        """
        found = self._recorded(workspace_id, uri)
        return found if found is not None and found[0].is_file() else None

    def original_to_export(self, workspace_id: str, uri: str) -> tuple[Path, str] | None:
        """None only for a source that never had a stored original. One that cannot be found, for whatever reason,
        is CollectionBusy or CollectionBroken when its record does not name the bytes, and OSError when the bytes
        are gone, so an export never takes it for a source without one."""
        if not uri.startswith("collection:"):
            return None
        found = self._recorded(workspace_id, uri)
        if found is None:
            record = self.root / "state" / f"{uri.removeprefix('collection:').partition('/')[0]}.json"
            raise (CollectionBroken if record.exists() else CollectionGone)(record.name)
        found[0].stat()
        return found

    def _recorded(self, workspace_id: str, uri: str) -> tuple[Path, str] | None:
        """Where the record says the bytes are, and the file name."""
        if not isinstance(uri, str) or not uri.startswith("collection:"):
            return None
        collection_id, _, path = uri[len("collection:"):].partition("/")
        if not collection_id or not path or "/" in collection_id or "\\" in collection_id:
            return None
        try:
            state = self._read_only(collection_id, workspace_id)
        except CollectionBusy:
            raise
        except CollectionError:
            return None
        files = state["files"]
        entry = files.get(path)
        if entry is None:
            item = next((i for i in state["items"] if isinstance(i, dict) and i.get("path") == path), None)
            entry = files.get(str(item.get("original_path") or "")) if item else None
        try:
            return self.blobs.blob_path(str((entry or {}).get("sha"))), posixpath.basename(path)
        except ValueError:
            return None

    def _save(self, state: dict[str, Any]) -> None:
        path = self._state_path(state["id"])
        path.parent.mkdir(parents=True, exist_ok=True)
        for left in path.parent.glob(f"{path.stem}.*.tmp"):  # by a save that was killed
            with contextlib.suppress(OSError):
                left.unlink()
        tmp = path.with_suffix(f".{secrets.token_hex(4)}.tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        with self._saving:
            replace_when_free(tmp, path)
        self._kept.saved(state)

    def create(
        self, workspace_id: str, name: str = "", *, loose_is_new: bool = False, consent: str | None = None
    ) -> dict[str, Any]:
        state = new_collection(workspace_id, name, created_at=_now(), loose_is_new=loose_is_new, consent=consent)
        if marks := self._shelf_marks(workspace_id):
            state["added_mark"] = marks.new()
        with self._lock:
            self._save(state)
        return self.view(state)

    def _shelf_marks(self, workspace_id: str) -> ShelfMarks | None:
        return self.library.marks if self.library is not None and self.library.workspace_id == workspace_id else None

    def added_mark(self, collection_id: str, workspace_id: str) -> str:
        """`added` of `left_out`, empty for a collection from before it was kept."""
        return str(self._load(collection_id, workspace_id).get("added_mark") or "")

    def get(self, collection_id: str, workspace_id: str) -> dict[str, Any]:
        return self.view(self._load(collection_id, workspace_id))

    @staticmethod
    def view(state: dict[str, Any]) -> dict[str, Any]:
        return {k: state[k] for k in ("id", "name", "created_at", "status", "summary", "items")} | {
            "file_count": len(state["files"])}

    def add_file(self, collection_id: str, workspace_id: str, raw_path: str,
                 stream: Callable[[Callable[[bytes], None]], int], *, source: str = "") -> dict[str, Any]:
        """One uploaded file. A zip is expanded into the collection here; with
        source="instagram" it is an Instagram export and its posts become documents."""
        path = clean_path(raw_path)
        if source == "instagram":
            return self._add_instagram(collection_id, workspace_id, path, stream)
        if source:
            raise CollectionError(400, "source_unsupported", "this import source is not supported")
        with opened(self._lock, self._load_to_import, collection_id, workspace_id) as state:
            if state["status"] != OPEN:
                raise CollectionError(409, "collection_closed", "this collection already has its inventory")
            if len(state["files"]) >= MAX_FILES:
                raise CollectionError(413, "collection_too_many_files", f"a collection holds at most {MAX_FILES} files")
            loose = bool(state.get("loose_is_new")) and "/" not in path
        ext = _ext(path)
        if ext not in DOC_TYPES and ext not in IMAGE_EXT and ext != ZIP_EXT:
            stream(lambda _chunk: None)
            entry = {"sha": None, "size": 0, "reason": "type_unsupported"}
            return self._record(collection_id, workspace_id, {path: entry})[path] | {"path": path}
        limit = ZIP_BYTES if ext == ZIP_EXT else FILE_BYTES
        sha, size = self._store(stream, limit)
        if ext == ZIP_EXT:
            entries = expand_zip(self.blobs.blob_path(sha), posixpath.dirname(path), self._store)
            self._record(collection_id, workspace_id, entries)
            return {"path": path, "archive": True, "files": len(entries)}
        entry = {"sha": sha, "size": size, **({"loose": True} if loose else {})}
        return self._record(collection_id, workspace_id, {path: entry})[path] | {"path": path}

    def _add_instagram(self, collection_id: str, workspace_id: str, path: str,
                       stream: Callable[[Callable[[bytes], None]], int]) -> dict[str, Any]:
        if _ext(path) != ZIP_EXT:
            raise CollectionError(400, "archive_invalid", "an Instagram export is a .zip file")
        with opened(self._lock, self._load_to_import, collection_id, workspace_id) as state:
            if state["status"] != OPEN:
                raise CollectionError(409, "collection_closed", "this collection already has its inventory")
        sha, _size = self._store(stream, ZIP_BYTES)
        fresh: list[str] = []
        try:
            try:
                posts = instagram.parse_export(self.blobs.blob_path(sha))
            except instagram.InstagramImportError as exc:
                raise CollectionError(exc.status, exc.code, exc.message) from None
            entries: dict[str, dict[str, Any]] = {}
            for name, data in instagram.to_documents(posts).items():
                def feed(sink: Callable[[bytes], None], data: bytes = data) -> int:
                    sink(data)
                    return len(data)

                existed = self.blobs.blob_path(hashlib.sha256(data).hexdigest()).exists()
                doc_sha, size = self._store(feed, FILE_BYTES)
                if not existed:
                    fresh.append(doc_sha)
                entries[f"instagram/{name}"] = {"sha": doc_sha, "size": size, "source": "instagram"}
            self._record(collection_id, workspace_id, entries)
        except Exception:
            for doc_sha in fresh:
                self.blobs.delete_blob(doc_sha)
            raise
        finally:
            self.blobs.delete_blob(sha)
        return {"path": path, "archive": True, "files": len(entries), "posts": len(posts)}

    def _record(self, collection_id: str, workspace_id: str, entries: dict[str, dict[str, Any]]) -> dict[str, Any]:
        with opened(self._lock, self._load_to_import, collection_id, workspace_id) as state:
            if state["status"] != OPEN:
                raise CollectionError(409, "collection_closed", "this collection already has its inventory")
            state["files"].update(entries)
            if len(state["files"]) > MAX_FILES:
                raise CollectionError(413, "collection_too_many_files", f"a collection holds at most {MAX_FILES} files")
            self._save(state)
        return entries

    def _store(self, stream: Callable[[Callable[[bytes], None]], int], limit: int) -> tuple[str, int]:
        temp: Path | None
        temp, fh = self.blobs.open_temp()
        hasher = hashlib.sha256()
        seen = [0]

        def sink(chunk: bytes) -> None:
            seen[0] += len(chunk)
            if seen[0] > limit:
                raise CollectionError(413, "file_too_large", f"a file can be at most {limit // MB} MB")
            fh.write(chunk)
            hasher.update(chunk)

        try:
            try:
                stream(sink)
            finally:
                fh.close()
            if seen[0] <= 0:
                raise CollectionError(400, "file_empty", "the file is empty")
            sha = hasher.hexdigest()
            self.blobs.finalize(temp, sha)
            temp = None
            return sha, seen[0]
        finally:
            self.blobs.discard_temp(temp)

    def inventory(self, collection_id: str, workspace_id: str) -> dict[str, Any]:
        """Stage every readable document; report the rest. Runs once."""
        from sai.connectors.web.extract import extract_page

        with opened(self._lock, self._load_to_import, collection_id, workspace_id) as state:
            if state["status"] != OPEN:
                return self.view(state)
            if not state["files"]:
                raise CollectionError(400, "collection_empty", "nothing was uploaded to this collection")
            files, root = _layout(state)
            # WS-A: the same bytes staged earlier in this Workspace keep that copy's identity.
            prior = self._prior_copies(workspace_id, collection_id)

            pages: dict[str, Any] = {}
            figures: dict[str, list[str]] = {}
            for path, entry in files.items():
                if DOC_TYPES.get(_ext(path)) == IngestionSourceType.HTML and entry.get("sha"):
                    try:
                        html = self.blobs.blob_path(entry["sha"]).read_text(encoding="utf-8")
                    except (OSError, UnicodeDecodeError):
                        continue
                    pages[path] = extract_page(html, document=True, max_chars=sys.maxsize)
                    for img in pages[path].images:
                        target = _resolve(path, img["src"])
                        if target:
                            figures.setdefault(target, []).append(path)
            doc_folders = {_folder(p) for p in files if _ext(p) in DOC_TYPES}

            items = []
            scope = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=workspace_id)
            for n, (path, entry) in enumerate(sorted(files.items())):
                folder = _folder(path)
                item: dict[str, Any] = {"path": path, "original_path": entry.get("original_path", path),
                                        "folder": folder, "kind": _ext(path).lstrip(".") or "file"}
                ext = _ext(path)
                if entry.get("reason"):
                    item.update(status=UNSUPPORTED if entry["reason"] == "type_unsupported" else UNREADABLE,
                                reason=entry["reason"])
                elif ext in IMAGE_EXT:
                    if path in figures:
                        item.update(status=FIGURE, figure_of=figures[path])
                    else:
                        personal, signals = triage_image(path, folder in doc_folders)
                        if personal:
                            item.update(status=IMAGE, route_proposed=PERSONAL, route=PERSONAL,
                                        category="PREFERENCE", signals=signals)
                        else:
                            item.update(status=UNSUPPORTED, reason="image_not_knowledge")
                else:
                    item.update(self._stage(collection_id, n, path, folder, entry["sha"], scope,
                                            pages.get(path), files, root=root, prior=prior))
                    if entry.get("source") == "instagram" and item.get("status") == STAGED:
                        item.update(route_proposed=PERSONAL, route=PERSONAL, category=item.get("category") or "PREFERENCE",
                                    signals=[*item.get("signals", []), "instagram_export"])
                if f"personal:{entry.get('sha')}" in prior and item["status"] != FIGURE:
                    item["kept_personal"] = True  # an unread one too, so the import asks no consent for it
                items.append(item)
                if item.get("status") == STAGED:
                    # AUDIT-004: a kill loses at most the file in progress. The status stays OPEN.
                    state["items"] = items
                    self._save(state)

            state.update(status=INVENTORIED, items=items, summary=summarize(items), inventoried_at=_now())
            self._save(state)
            return self.view(state)

    def _prior_copies(self, workspace_id: str, collection_id: str) -> dict[str, dict[str, Any]]:
        """Maps each blob sha to {run_id, independence_key} of its first staged copy in this Workspace's other collections.

        LIB-IDEAL-002: also maps "path:<uploaded path>" to the latest revision staged at that path ({run_id,
        independence_key, revision, lineage, path}). The uploaded path is a source's identity across re-imports. "personal:<sha>" marks bytes the person last routed to Personal.
        A copy or revision that is withdrawn is not in the map.
        """
        found: list[tuple[tuple[int, datetime], str, dict[str, str]]] = []
        revisions: list[tuple[int, tuple[int, datetime], str, dict[str, Any]]] = []
        places = self._kept.places_now(workspace_id)
        gone: set[str] = set()
        if self.library is not None:
            try:
                gone = self.library.withdrawn_ids(workspace_id)
            except Exception:
                _log.exception("library read before stage failed")
        for state in stored_collections(self.root, workspace_id):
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
                    found.append((at, sha,
                                  {"run_id": item["run_id"], "independence_key": str(item.get("independence_key") or ""),
                                   "lineage": str(item.get("lineage") or f"source.ingest.{item['run_id']}")}))
                if uploaded and is_own_run(item["run_id"], str(state.get("id"))):  # else a source known by another path
                    number = int(item.get("revision") or 1)
                    revisions.append((number, at, item["run_id"], {
                        "run_id": item["run_id"], "independence_key": str(item.get("independence_key") or ""),
                        "revision": number, "path": _identity_path(str(state.get("id") or ""), uploaded, files.get(uploaded)),
                        "sha": sha,
                        "lineage": str(item.get("lineage") or f"source.ingest.{item['run_id']}")}))
        chosen = self._kept.choices(workspace_id).routes
        prior: dict[str, dict[str, Any]] = {f"personal:{sha}": {} for sha, to in chosen.items() if to == PERSONAL}
        for _at, sha, copy in sorted(found, key=lambda row: row[0]):
            prior.setdefault(sha, copy)
        for _n, _at, _rid, latest in sorted(revisions, key=lambda row: row[:3]):
            older = (prior.get(identity_key(latest["path"])) or {}).get("shas") or {}
            prior[identity_key(latest["path"])] = latest | {"shas": older | ({latest["sha"]: latest["run_id"]}
                                                                             if latest["sha"] and latest["sha"] not in older else {})}
        return prior

    def read_images(self, collection_id: str, workspace_id: str, ocr: OcrReader) -> dict[str, Any]:
        """Stage each image no page uses, and each scanned PDF page by page, their text read by `ocr`.

        An image without text, or a scan none of whose pages had text, stays out for good. A file the route could
        not read stays out with the reason until a later run reads it. Bytes the person called Personal, in any
        import, are not sent: the choice is read again before each call of `ocr`.
        """
        with opened(self._lock, self._load, collection_id, workspace_id) as state:
            if state["status"] == OPEN:
                raise CollectionError(409, "inventory_required", "build the inventory first")
            files, root = _layout(state)
            prior = self._prior_copies(workspace_id, collection_id)
            todo = [
                (n, i["path"], i["folder"])
                for n, i in enumerate(state["items"])
                if _needs_vision(i, files.get(i["path"]) or {})
            ]
        scope = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=workspace_id)
        # Same bytes share one blob path, so two copies of an image in the batch cost one vision call.
        ocr = functools.cache(ocr)
        # The vision calls run outside the service lock. The routes hold release_lock for read-images, confirm,
        # release and activate, and an item another writer changed meanwhile is not overwritten.
        # shortcut: the request waits for the whole batch, every page of every scan read in turn, and reports no
        # progress; move it to a job when a batch takes minutes (a 200-page scan takes about 12 minutes).
        for n, path, folder in todo:
            sha = files[path]["sha"]

            def read(page: Path, sha: str = sha) -> Any:
                with self._lock:
                    if self._kept.choices(workspace_id).routes.get(sha) == PERSONAL:
                        raise _CalledPersonal
                return ocr(page)

            try:
                new = self._stage(
                    collection_id, n, path, folder, sha, scope, None, files, root=root, prior=prior, ocr=read
                )
            except _CalledPersonal:
                new = {}
            with opened(self._lock, self._load, collection_id, workspace_id) as state:
                item = state["items"][n]
                if not _needs_vision(item, files.get(path) or {}):
                    continue
                for key in ("reason", "message", "route", "route_proposed", "category", "signals") if new else ():
                    item.pop(key, None)
                item.update(new)
                if item.get("route_by") == "owner" and item["status"] == STAGED:
                    item["route"] = KNOWLEDGE  # an image the person called Personal is not read
                # This step owns the result. A Personal choice made elsewhere during the reading is saved by now and
                # read here, or it waits for this lock and then finds the run in the saved item.
                item.pop("kept_personal", None)
                kept = self._kept.choices(workspace_id).routes.get(sha) == PERSONAL
                if kept:
                    item["kept_personal"] = True
                state["summary"] = summarize(state["items"])
                self._save(state)
                # Shelved after the save: a stop between the two leaves no shelf row without an item to withdraw it by.
                if item["status"] == STAGED and not kept:
                    self._shelve(item["run_id"], workspace_id)
        with self._lock:
            return self.view(self._load(collection_id, workspace_id))

    def _stage(
        self,
        collection_id: str,
        n: int,
        path: str,
        folder: str,
        sha: str,
        scope: KnowledgeScope,
        page: Any,
        files: dict[str, Any],
        *,
        root: str = "",
        prior: dict[str, dict[str, Any]] | None = None,
        reread_run_id: str = "",
        ocr: OcrReader | None = None,
    ) -> dict[str, Any]:
        source_type = IngestionSourceType.IMAGE if _ext(path) in IMAGE_EXT else DOC_TYPES[_ext(path)]
        stem = posixpath.splitext(posixpath.basename(path))[0]
        title = (page.title if page is not None and page.title else stem)[:300]
        figs = []
        if page is not None:
            for img in page.images:
                target = _resolve(path, img["src"])
                figs.append({"path": target, "src": img["src"], "alt": img["alt"],
                             "present": bool(target and target in files)})
        run_id = reread_run_id or f"{collection_id}-{n:04d}"
        # LIB-IDEAL-004: a new document is its own independence group, keyed by its root (its own id).
        key = f"source.ingest.{run_id}"
        copy = (prior or {}).get(sha)
        if copy is None:
            copy = (prior or {}).get(f"here:{sha}")
        # LIB-IDEAL-002: the same uploaded path with other bytes is a new revision. It is
        # the same witness, so it keeps the chain's independence key. Earlier versions
        # stay staged as they were, so a citation of one still resolves to it.
        uploaded = _identity_path(collection_id, str((files.get(path) or {}).get("original_path") or path), files.get(path))
        earlier = (prior or {}).get(identity_key(uploaded))
        if earlier is not None and not earlier.get("independence_key"):
            earlier = None
        restored = (earlier.get("shas") or {}).get(sha) if earlier is not None and sha != earlier.get("sha") else None
        same: dict[str, Any] = {}
        if copy is not None and copy.get("independence_key") and not restored:
            key = inherited_key(copy)
            same = {"same_bytes_as": f"source.ingest.{copy['run_id']}"}
        elif earlier is not None:
            key = inherited_key(earlier)
            same = {"revision_of": f"source.ingest.{earlier['run_id']}", "revision": int(earlier["revision"]) + 1,
                    "lineage": earlier["lineage"],
                    **({"restored_from": f"source.ingest.{restored}"} if restored else {})}
        request = IngestionRequest(
            source_path=str(self.blobs.blob_path(sha)),
            requested_destination_scope=scope,
            run_id=run_id,
            source_type=source_type,
            title=title,
            uri=f"collection:{collection_id}/{path}",
            metadata={
                "collection_id": collection_id,
                "collection_path": path,
                "collection_folder": folder,
                "independence_key": key,
                **same,
                **({"reread": True} if reread_run_id else {}),
                IMPORT_CONSENT: self._read_only(collection_id, scope.id).get("consent"),
                **({"collection_root": root} if root and not folder else {}),
                **({"figures": figs} if figs else {}),
            },
        )
        # AUDIT-004: an inventory killed part way leaves its staged folders behind; reuse them.
        art = self.staging_root / run_id
        try:
            done = json.loads((art / "manifest.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            done = None
        source = done.get("source") if isinstance(done, dict) else None
        if (
            isinstance(source, dict)
            and done.get("status") == IngestionRunStatus.STAGED.value
            and source.get("original_path") == str(Path(request.source_path).resolve())
            and source.get("uri") == request.uri
            and (art / "normalized.txt").is_file()
            and independence(staged_metadata(art)) == independence(request.metadata)
        ):
            run = IngestionRun.model_validate({k: v for k, v in done.items() if k in IngestionRun.model_fields})
            run.artifact_dir = str(art)
        else:
            if os.path.lexists(art) and is_link(art):
                art.unlink()  # only the link: what it points to is not Sai's to delete
            elif art.exists():
                if art.resolve().parent != self.staging_root.resolve():
                    raise CollectionError(500, "staging_path_invalid", "a staging folder is outside the staging root")
                shutil.rmtree(art)
            try:
                run = run_ingestion(request, staging_root=self.staging_root, ocr=ocr)
            except IngestionError as exc:
                return {"status": UNREADABLE, "reason": exc.code or "unreadable", "message": str(exc)[:300]}
        assert run.artifact_dir is not None  # set by run_ingestion, or just above
        text = Path(run.artifact_dir, "normalized.txt").read_text(encoding="utf-8")
        if prior is not None:
            prior.setdefault(f"here:{sha}", {"run_id": run.run_id, "independence_key": key})
            if "same_bytes_as" not in same:
                shas = (earlier or {}).get("shas") or {}
                prior[identity_key(uploaded)] = {
                    "run_id": run.run_id, "independence_key": key, "revision": int(same.get("revision") or 1),
                    "path": uploaded, "sha": sha, "lineage": same.get("lineage") or f"source.ingest.{run.run_id}",
                    "shas": shas | ({} if sha in shas else {sha: run.run_id})}
        if f"personal:{sha}" in (prior or {}):
            # The person moved these bytes out of the Library, so a new copy does not go on the shelf by itself.
            same = {**same, "kept_personal": True}
        elif ocr is None:  # read_images shelves what it read itself, once the item is saved
            self._shelve(run.run_id, scope.id)
        route, category, signals = triage_document(path, text)
        headings = [ln.lstrip("#").strip() for ln in text.splitlines() if ln.startswith("#")][:3]
        return {
            "status": STAGED,
            "run_id": run.run_id,
            "title": title,
            "headings": headings,
            **same,
            "independence_key": key,
            "figures": len(figs),
            "route_proposed": route,
            "route": route,
            "category": category,
            "signals": signals,
            "warnings": run.warnings,
            # INGEST-CLEAN-001: the source page says when the text looks garbled.
            "text_quality": run.text_quality,
        }

    def _shelve(self, run_id: str, workspace_id: str) -> None:
        if self.library is None:
            return
        try:
            self.library.on_staged(SimpleNamespace(artifact_dir=self.staging_root / run_id), workspace_id=workspace_id)
        except Exception:
            _log.exception("library shelve after stage failed")

    def reread(self, collection_id: str, workspace_id: str) -> dict[str, Any]:
        """Read the stored HTML originals again with today's reader.

        A Knowledge file whose text is different now gets a new revision of its source, staged and not
        yet activated. Release activates it, and the old text leaves Knowledge then.
        """
        from sai.connectors.web.extract import extract_page

        with opened(self._lock, self._load, collection_id, workspace_id) as state:
            if state["status"] == OPEN:
                raise CollectionError(409, "inventory_required", "build the inventory first")
            files, root = _layout(state)
            scope = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=workspace_id)
            gone: set[str] = (
                self.library.taken_away([f"source.ingest.{i.get('run_id')}" for i in state["items"]])
                if self.library is not None
                else set()
            )
            done, failed = [], []
            for n, item in enumerate(state["items"]):
                if item.get("kept_personal"):
                    continue
                path, entry = item["path"], files.get(item["path"]) or {}
                old_run = str(item.get("run_id") or "")
                old_id = f"source.ingest.{old_run}"
                if (item["status"] != STAGED or item.get("route") != KNOWLEDGE or item.get("same_bytes_as")
                        or DOC_TYPES.get(_ext(path)) != IngestionSourceType.HTML or not entry.get("sha") or old_id in gone):
                    continue
                revision = int(item.get("revision") or 1)
                run_id = f"{collection_id}-{n:04d}-r{revision + 1}"
                # A run stopped after staging left the new version in the library; that one is taken up again.
                if self.library is not None and self.library.latest_version(old_id) not in (old_id, f"source.ingest.{run_id}"):
                    continue
                blob = self.blobs.blob_path(entry["sha"])
                try:
                    loaded = load_source(blob, IngestionSourceType.HTML)
                    before = json.loads((self.staging_root / old_run / "manifest.json").read_text(encoding="utf-8"))
                    if content_sha256(normalize_text(strip_boilerplate(loaded.text)[0])) == before["content_hash"]:
                        continue
                    page = extract_page(blob.read_text(encoding="utf-8"), document=True, max_chars=sys.maxsize)
                except (IngestionIntakeError, OSError, ValueError, KeyError) as exc:
                    failed.append({"path": path, "error": str(exc)[:300]})
                    continue
                uploaded = _identity_path(collection_id, str(entry.get("original_path") or path), entry)
                earlier = {"run_id": old_run, "independence_key": str(item.get("independence_key") or old_id),
                           "revision": revision, "lineage": str(item.get("lineage") or old_id), "sha": entry["sha"]}
                new = self._stage(collection_id, n, path, item["folder"], entry["sha"], scope, page, files, root=root,
                                  prior={identity_key(uploaded): earlier}, reread_run_id=run_id)
                if new["status"] != STAGED:
                    failed.append({"path": path, "error": new["message"]})
                    continue
                if self.library is not None:
                    self.library.carry_names(old_id, f"source.ingest.{run_id}")
                item.update({k: v for k, v in new.items() if k not in ("route", "route_proposed", "category", "signals")},
                            activated=False)
                item.pop("restored_from", None)
                state["summary"] = summarize(state["items"])
                self._save(state)
                done.append(run_id)
            return {"collection": self.view(state), "reread": done, "failed": failed}

    def release_lock(self, collection_id: str) -> threading.Lock:
        """Held for a whole release, so a second one finds what the first left. Not `_lock`: growth calls models."""
        return self._releases.setdefault(collection_id, threading.Lock())

    def active_on_arrival(self, collection_id: str, workspace_id: str) -> bool:
        """A Library 匯入檔案 collection (loose_is_new): what it stages is activated with no release call."""
        return bool(self._load(collection_id, workspace_id).get("loose_is_new"))

    def knowledge_targets(
        self, collection_id: str, workspace_id: str, *, added: str | None = None
    ) -> list[dict[str, Any]]:
        """Staged documents not yet activated, Personal ones too (ADR-134 point 10), except those
        in `kept_out`. Inventory first."""
        state = self._load(collection_id, workspace_id)
        if state["status"] == OPEN:
            raise CollectionError(409, "inventory_required", "build the inventory first")
        return self._targets(state, added)

    def _marks(self, state: dict[str, Any], paths: Iterable[str]) -> dict[str, list[str]]:
        """The collection's `leaving` mark with these paths added: for each file called Personal, every stored run with
        its bytes, and the Library's versions and copies of it. It only grows: a source that already left is no longer
        linked to its document, so a second look would miss it."""
        held = self._kept.held(state["workspace_id"])
        marks = {path: set(runs) for path, runs in (state.get("leaving") or {}).items()}
        for item in state["items"]:
            if item["path"] not in marks and item["path"] not in paths:
                continue
            sha, runs = sha_of(item, state["files"]), marks.setdefault(item["path"], set())
            runs.update(run for run, other in held.items() if other == sha)
            if self.library is not None and item.get("run_id"):
                ids = self.library.whole_document(f"source.ingest.{item['run_id']}", personal=True)
                runs.update(sid.removeprefix("source.ingest.") for sid in ids)
        return {path: sorted(runs) for path, runs in marks.items()}

    def take_out_personal(self, collection_id: str, workspace_id: str) -> tuple[dict[str, set[str]], list[str]]:
        """The runs that leave for each marked path of this collection, no longer `activated` in any collection file,
        and the paths whose mark ends once they left. Bytes the person last called Knowledge stay. The route withdraws
        the runs and archives the promoted bundles. A run whose own collection file cannot be read waits, because a
        Knowledge choice in it would be missed: its path keeps the mark, and the next start finishes it."""
        with opened(self._lock, self._load, collection_id, workspace_id) as state:
            if not state.get("leaving"):
                return {}, []
            state["leaving"] = self._marks(state, ())
            self._save(state)
            unread = self.unread(workspace_id)
            gone = {run for run in leaving_runs(self._kept.of(workspace_id)[0]) if not unread.holds(run)}
            taken = {path: gone.intersection(runs) for path, runs in state["leaving"].items()}
            done = [path for path, runs in state["leaving"].items() if not any(map(unread.holds, runs))]
            for state in stored_collections(self.root, workspace_id):
                left = [i for i in state["items"] if i.get("activated") and i.get("run_id") in gone]
                for item in left:
                    item["activated"] = False
                if left:
                    state["summary"] = summarize(state["items"])
                    self._save(state)
            return taken, done

    def leaving(self, workspace_id: str) -> dict[str, dict[str, list[str]]]:
        return read_leaving(self.root, workspace_id)

    def leaving_ids(self, workspace_id: str) -> frozenset[str]:
        """The sources every reader leaves out although their withdrawal has not finished."""
        return self._kept.leaving_ids(workspace_id)

    def mark_left(self, collection_id: str, workspace_id: str, paths: Iterable[str]) -> None:
        """Ends the mark of these paths, whose runs have all been withdrawn."""
        with opened(self._lock, self._load, collection_id, workspace_id) as state:
            left = {path: runs for path, runs in state.pop("leaving", {}).items() if path not in paths}
            self._save(state | ({"leaving": left} if left else {}))

    def mark_still_active(self, workspace_id: str, active: set[str]) -> None:
        """Marks each file called Personal whose run is `active`: its withdrawal stopped before the mark existed."""
        with self._lock:
            choices = choices_in(self._kept.of(workspace_id)[0])
            if self.library is not None:  # a Drive copy has its original's SHA-256 too
                choices = choices._replace(held=personal_shas(self.library, active, choices.routes))
            for state, paths in list(personal_among(self.root, workspace_id, choices, active)):
                self._save(state | {"leaving": self._marks(state, paths)})

    def confirm(self, collection_id: str, workspace_id: str, routes: dict[str, str],
                personal_context: Any) -> dict[str, Any]:
        """The Owner's split, sent by the first run's Instagram import (its files become Personal Context only here)
        and by a correction that names files. Personal items become Personal Context CANDIDATEs
        (never confirmed here); everything else stays Knowledge staging. The same split sent again
        changes nothing, so a caller whose withdrawal failed can repeat the whole request. The save that stores
        a Personal choice also marks its file as `leaving`, until the route has withdrawn it."""
        with opened(self._lock, self._load, collection_id, workspace_id) as state:
            if state["status"] == OPEN:
                raise CollectionError(409, "inventory_required", "build the inventory first")
            if fixed := [i["path"] for i in state["items"] if i["status"] == FIGURE and i["path"] in routes]:
                raise CollectionError(
                    400, "figure_follows_page", f"a figure goes with its page, choose for the page: {fixed[0]}"
                )
            # A file no reader could read has bytes too, so the person can choose for it.
            named = [
                (item, want)
                for item in state["items"]
                if (want := routes.get(item["path"])) in (KNOWLEDGE, PERSONAL) and sha_of(item, state["files"])
            ]
            paths = [i["path"] for i, want in named if want == PERSONAL]
            leaving = {"leaving": self._marks(state, paths)} if paths else {}
            marks = self._shelf_marks(workspace_id)
            if state["status"] == CONFIRMED:
                if named and all(
                    i.get("route_by") == "owner" and (i.get("route") == PERSONAL) == (want == PERSONAL)
                    for i, want in named
                ):
                    again = marks is not None and self._kept.note_again(state, marks, personal=bool(paths))
                    if leaving or again:
                        self._save(state | leaving)
                    return self.view(state)
                raise CollectionError(409, "triage_confirmed", "the split was already confirmed")
            for item, want in named:
                item.update(route=want, route_by="owner")
                if want == PERSONAL and not item.get("category"):
                    item["category"] = "PREFERENCE"
                if want == KNOWLEDGE and item["status"] != STAGED:
                    item.pop("kept_personal", None)
                elif want == KNOWLEDGE and item.get("kept_personal") and self.library is not None:
                    before = known_as(self.library, str(sha_of(item, state["files"])), item["run_id"])
                    run = before.id.removeprefix("source.ingest.") if before is not None else ""
                    if before is not None and (self.staging_root / run).is_dir():
                        for key in _KNOWN_BY:
                            item.pop(key, None)
                        item.update({key: value for key in _KNOWN_BY if (value := before.metadata.get(key))})
                        item.update(run_id=run, title=before.title)
                if item["status"] == IMAGE and want == KNOWLEDGE:
                    item.update(status=UNSUPPORTED, reason="image_not_knowledge", route=None)
            # A confirm that failed part way saved no ids, so the notes it did create are found by their file.
            made = {
                note.metadata.get("collection_path"): note.id
                for note in personal_context.list_all(workspace_id=workspace_id)
                if note.metadata.get("collection_id") == collection_id
            }
            for item in state["items"]:
                if item.get("route") != PERSONAL:
                    continue
                if item["path"] in made:
                    item["personal_context_id"] = made[item["path"]]
                    continue
                if item["status"] != STAGED:
                    title = posixpath.basename(item["path"])
                    image = _ext(item["path"]) in IMAGE_EXT
                    label = "風格參考圖（style reference image）" if image else "沒有讀出文字的檔案"
                    content = f"{label}：{item['path']}"
                else:
                    title = item.get("title") or posixpath.basename(item["path"])
                    text = (self.staging_root / item["run_id"] / "normalized.txt").read_text(encoding="utf-8")
                    content = f"{title}\n\n{text[:600].strip()}"
                created = personal_context.create(
                    category=item["category"], title=title[:200], content=content, origin="INFERRED",
                    provenance="imported", workspace_id=workspace_id,
                    metadata={"source": "collection_intake", "collection_id": collection_id,
                              "collection_path": item["path"], "run_id": item.get("run_id"),
                              "signals": item.get("signals", [])},
                )
                item["personal_context_id"] = created.id
                item.setdefault("route_by", "sai")
            if named and marks:
                self._kept.note_choice(state, marks, personal=bool(paths))
            state.update(status=CONFIRMED, summary=summarize(state["items"]), confirmed_at=_now(), **leaving)
            self._save(state)
            return self.view(state)

    def unfinished(self, workspace_id: str) -> list[str]:
        """The collections with a staged document that is not active, one whose inventory a stop cut off included. With
        no file staged yet the person may still be uploading."""
        return [s["id"] for s in stored_collections(self.root, workspace_id) if any(map(activates, s["items"]))]

    def activation_targets(self, collection_id: str, workspace_id: str, folder: str | None) -> list[dict[str, Any]]:
        state = self._load(collection_id, workspace_id)
        if state["status"] != CONFIRMED:
            raise CollectionError(409, "triage_not_confirmed", "confirm the Knowledge / Personal Context split first")
        if folder is not None and folder not in {i["folder"] for i in state["items"]}:
            raise CollectionError(400, "folder_not_found", "no such folder in this collection")
        return [i for i in self._targets(state) if folder is None or i["folder"] == folder]

    def _targets(self, state: dict[str, Any], added: str | None = None) -> list[dict[str, Any]]:
        items = [i for i in state["items"] if activates(i)]
        out = self.kept_out(state["workspace_id"], [i["run_id"] for i in items], added)
        return [i for i in items if i["run_id"] not in out]

    def kept_out(self, workspace_id: str, run_ids: Iterable[str], added: str | None = None) -> dict[str, str]:
        """The runs that may not be active now, and why (`left_out`). It reads the choices on every call, because the
        person may have made one since the inventory."""
        choices = self._kept.choices(workspace_id)
        if self.library is None:
            return {run: PERSONAL for run in run_ids if choices.route(run) == PERSONAL}
        out = left_out(self.library, [f"source.ingest.{run}" for run in run_ids], choices, added)
        return {sid.removeprefix("source.ingest."): why for sid, why in out.items()}

    def mark_activated(self, collection_id: str, workspace_id: str, run_ids: list[str]) -> dict[str, Any]:
        with opened(self._lock, self._load, collection_id, workspace_id) as state:
            done = set(run_ids)
            for item in state["items"]:
                if item.get("run_id") in done:
                    item["activated"] = True
                    item.pop("kept_personal", None)
            state["summary"] = summarize(state["items"])
            self._save(state)
            return self.view(state)


def _needs_vision(item: dict[str, Any], entry: dict[str, Any]) -> bool:
    """An uploaded image no page uses, or a scanned PDF, not yet staged and not confirmed as Personal.

    No text, or more text than the output cap returns, is final: a second reading costs the same and ends the same.
    """
    reason = str(item.get("reason") or "")
    if reason in (IMAGE_NO_TEXT, "vision_output_truncated") or not entry.get("sha") or item.get("personal_context_id"):
        return False
    if _ext(item["path"]) == ".pdf":
        # A page render that timed out or crashed is tried again; a missing renderer (pdf_renderer_unavailable) is not.
        retry = reason in (PDF_NO_TEXT_LAYER, *RENDER_FAILURES.values()) or reason.startswith("vision_")
        return item["status"] == UNREADABLE and retry
    return (
        _ext(item["path"]) in IMAGE_EXT
        and not entry.get("reason")
        and item["status"] in (IMAGE, UNSUPPORTED, UNREADABLE)
    )


__all__ = ["CollectionError", "CollectionService", "clean_path"]
