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

import functools
import hashlib
import json
import logging
import posixpath
import re
import secrets
import shutil
import sys
import tempfile
import threading
import unicodedata
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Iterable
from urllib.parse import unquote, urlsplit

from sai.attachments.store import AttachmentStore, replace_when_free
from sai.knowledge.independence import is_folder_key
from sai.knowledge.ingestion import instagram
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
    CollectionBusy,
    CollectionError,
    KeptFiles,
    choices_in,
    instant,
    leaving_runs,
    personal_among,
    read_leaving,
    sha_of,
    stored_collections,
    summarize,
)
from sai.knowledge.ingestion.triage import triage_document, triage_image
from sai.knowledge.models import KnowledgeScope, KnowledgeScopeKind

_log = logging.getLogger(__name__)

MB = 1024 * 1024
FILE_BYTES = 20 * MB
ZIP_BYTES = 300 * MB
ZIP_EXPANDED_BYTES = 600 * MB
MAX_FILES = 5000
MAX_PATH_CHARS = 400
MAX_DEPTH = 16

DOC_TYPES = {
    ".html": IngestionSourceType.HTML, ".htm": IngestionSourceType.HTML, ".pdf": IngestionSourceType.PDF,
    ".md": IngestionSourceType.MARKDOWN, ".markdown": IngestionSourceType.MARKDOWN, ".txt": IngestionSourceType.TEXT,
}
IMAGE_EXT = frozenset({".jpg", ".jpeg", ".png", ".webp", ".gif"})
ZIP_EXT = ".zip"


_ID = re.compile(r"col_[0-9a-f]{20}")


class _CalledPersonal(Exception):
    """The person called these bytes Personal, so no reader gets them."""


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def clean_path(raw: str) -> str:
    """A relative path inside a collection. Never touches the filesystem:
    it is a label kept with the bytes, so anything path-like that could
    escape (absolute, drive, '..') is refused rather than resolved."""
    text = unicodedata.normalize("NFC", (raw or "").replace("\\", "/")).strip()
    if any(unicodedata.category(ch)[0] == "C" for ch in text):
        raise CollectionError(400, "invalid_path", "the path contains control characters")
    # Strip before the checks: " .." would pass them and then come out as "..".
    parts = [p for p in (s.strip() for s in text.split("/")) if p not in ("", ".")]
    if (not parts or text.startswith("/") or ":" in parts[0] or ".." in parts
            or len(parts) > MAX_DEPTH or len(text) > MAX_PATH_CHARS):
        raise CollectionError(400, "invalid_path", "not a relative path inside the collection")
    return "/".join(parts)


def _ext(path: str) -> str:
    return posixpath.splitext(path)[1].lower()


def _folder(path: str) -> str:
    return path.split("/", 1)[0] if "/" in path else ""


def _staged_metadata(art: Path) -> dict[str, Any] | None:
    import yaml

    try:
        data = yaml.safe_load((art / "staged_bundle.yaml").read_text(encoding="utf-8"))
        meta = data["sources"][0].get("metadata")
    except (OSError, ValueError, yaml.YAMLError, AttributeError, KeyError, IndexError, TypeError):
        return None
    return meta if isinstance(meta, dict) else None


def _independence(meta: dict[str, Any] | None) -> tuple | None:
    """AUDIT-004: the fields a reused staged folder must still agree on with this inventory."""
    if meta is None:
        return None
    figures = got if isinstance(got := meta.get("figures"), list) else []
    return (tuple(meta.get(k) for k in ("independence_key", "same_bytes_as", "revision_of", "lineage", "restored_from"))
            + (tuple(f.get("present") if isinstance(f, dict) else None for f in figures),))


def _inherited_key(entry: dict[str, Any]) -> str:
    """A folder key from before LIB-IDEAL-004 becomes that document's root."""
    key = str(entry.get("independence_key") or "")
    return str(entry.get("lineage") or key) if is_folder_key(key) else key


def identity_key(uploaded_path: str) -> str:
    """LIB-IDEAL-002: a source's identity across re-imports, as a prior-copies key.

    lower(), not casefold(): Windows (the Owner's system) folds case per character, so
    Report.pdf and report.pdf are one file, but Strasse.pdf and Straße.pdf are two;
    casefold() would merge them.
    """
    return f"path:{uploaded_path.lower()}"


def _identity_path(collection_id: str, uploaded: str, entry: dict[str, Any] | None) -> str:
    """A loose file (no folder, not from a zip) in a `loose_is_new` collection is its own
    original: its identity is scoped to its collection, so a later file with the same bare
    name is a new original, not a revision. A folder or zip path keeps LIB-IDEAL-002."""
    return f"{collection_id}/{uploaded}" if (entry or {}).get("loose") else uploaded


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
        self._releases: dict[str, threading.Lock] = {}
        self.library = None
        self._kept = KeptFiles(self.root, lambda: self.staging_root)
        self._parsed: dict[str, tuple[tuple[int, int, int], dict[str, Any]]] = {}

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
            state = json.loads(path.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            state = None
        except OSError as exc:
            if not self._kept.elsewhere(collection_id, workspace_id):
                raise CollectionBusy(path.name) from exc
            state = None
        # OQ-030: another workspace's collection answers like a missing one.
        if not isinstance(state, dict) or state.get("workspace_id") != workspace_id:
            raise CollectionError(404, "collection_not_found", "no such collection")
        return state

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
        the collection belongs to another workspace, or the blob is gone.
        """
        if not isinstance(uri, str) or not uri.startswith("collection:"):
            return None
        collection_id, _, path = uri[len("collection:"):].partition("/")
        if not collection_id or not path or "/" in collection_id or "\\" in collection_id:
            return None
        try:
            state = self._read_only(collection_id, workspace_id)
        except CollectionError:
            return None
        files = state.get("files") or {}
        entry = files.get(path)
        if entry is None:
            item = next((i for i in state.get("items") or [] if isinstance(i, dict) and i.get("path") == path), None)
            entry = files.get(str(item.get("original_path") or "")) if item else None
        sha = entry.get("sha") if isinstance(entry, dict) else None
        if not sha:
            return None
        try:
            blob = self.blobs.blob_path(sha)
        except ValueError:
            return None
        return (blob, posixpath.basename(path)) if blob.is_file() else None

    def _save(self, state: dict[str, Any]) -> None:
        path = self._state_path(state["id"])
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f".{secrets.token_hex(4)}.tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        replace_when_free(tmp, path)
        self._kept.saved(state)

    def create(self, workspace_id: str, name: str = "", *, loose_is_new: bool = False) -> dict[str, Any]:
        state = {"id": f"col_{secrets.token_hex(10)}", "workspace_id": workspace_id,
                 "name": str(name or "")[:120], "created_at": _now(), "status": OPEN,
                 "files": {}, "items": [], "summary": None, **({"loose_is_new": True} if loose_is_new else {})}
        with self._lock:
            self._save(state)
        return self.view(state)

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
        with self._lock:
            state = self._load(collection_id, workspace_id)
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
        with self._lock:
            state = self._load(collection_id, workspace_id)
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
        with self._lock:
            state = self._load(collection_id, workspace_id)
            if state["status"] != OPEN:
                raise CollectionError(409, "collection_closed", "this collection already has its inventory")
            state["files"].update(entries)
            if len(state["files"]) > MAX_FILES:
                raise CollectionError(413, "collection_too_many_files", f"a collection holds at most {MAX_FILES} files")
            self._save(state)
        return entries

    def _store(self, stream: Callable[[Callable[[bytes], None]], int], limit: int) -> tuple[str, int]:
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

        with self._lock:
            state = self._load(collection_id, workspace_id)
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

        LIB-IDEAL-002: also maps "path:<uploaded path>" to the latest revision staged at that
        path ({run_id, independence_key, revision, lineage, path}). The uploaded path is
        a source's identity across re-imports. "personal:<sha>" marks bytes the person last routed to Personal.
        A copy or revision that is withdrawn is not in the map.
        """
        found: list[tuple[datetime, str, dict[str, str]]] = []
        revisions: list[tuple[int, datetime, str, dict[str, Any]]] = []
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
                at = instant(state.get("inventoried_at"))
                if sha and not item.get("restored_from"):
                    found.append((at, sha,
                                  {"run_id": item["run_id"], "independence_key": str(item.get("independence_key") or ""),
                                   "lineage": str(item.get("lineage") or f"source.ingest.{item['run_id']}")}))
                if uploaded:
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
        with self._lock:
            state = self._load(collection_id, workspace_id)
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
            with self._lock:
                state = self._load(collection_id, workspace_id)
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
            key = _inherited_key(copy)
            same = {"same_bytes_as": f"source.ingest.{copy['run_id']}"}
        elif earlier is not None:
            key = _inherited_key(earlier)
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
            metadata={"collection_id": collection_id, "collection_path": path, "collection_folder": folder,
                      "independence_key": key, **same, **({"reread": True} if reread_run_id else {}),
                      **({"collection_root": root} if root and not folder else {}),
                      **({"figures": figs} if figs else {})},
        )
        # AUDIT-004: an inventory killed part way leaves its staged folders behind; reuse them.
        art = self.staging_root / run_id
        try:
            done = json.loads((art / "manifest.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            done = None
        source = done.get("source") if isinstance(done, dict) else None
        if (isinstance(source, dict) and done.get("status") == IngestionRunStatus.STAGED.value
                and source.get("original_path") == str(Path(request.source_path).resolve())
                and source.get("uri") == request.uri and (art / "normalized.txt").is_file()
                and _independence(_staged_metadata(art)) == _independence(request.metadata)):
            run = IngestionRun.model_validate({k: v for k, v in done.items() if k in IngestionRun.model_fields})
            run.artifact_dir = str(art)
        else:
            if art.exists():
                if art.resolve().parent != self.staging_root.resolve():
                    raise CollectionError(500, "staging_path_invalid", "a staging folder is outside the staging root")
                shutil.rmtree(art)
            try:
                run = run_ingestion(request, staging_root=self.staging_root, ocr=ocr)
            except IngestionError as exc:
                return {"status": UNREADABLE, "reason": exc.code or "unreadable", "message": str(exc)[:300]}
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
        return {"status": STAGED, "run_id": run.run_id, "title": title, "headings": headings, **same,
                "independence_key": key, "figures": len(figs), "route_proposed": route, "route": route,
                "category": category, "signals": signals, "warnings": run.warnings,
                # INGEST-CLEAN-001: a garbled source is held out of bulk activation.
                "text_quality": run.text_quality}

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

        with self._lock:
            state = self._load(collection_id, workspace_id)
            if state["status"] == OPEN:
                raise CollectionError(409, "inventory_required", "build the inventory first")
            files, root = _layout(state)
            scope = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=workspace_id)
            gone = self.library.withdrawn_ids(workspace_id) if self.library is not None else set()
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

    def knowledge_targets(self, collection_id: str, workspace_id: str) -> list[dict[str, Any]]:
        """Staged documents not yet activated, Personal ones too (ADR-134 point 10), except those
        in `kept_out`. Inventory first."""
        state = self._load(collection_id, workspace_id)
        if state["status"] == OPEN:
            raise CollectionError(409, "inventory_required", "build the inventory first")
        return self._targets(state)

    def _marks(self, state: dict[str, Any], paths: Iterable[str]) -> dict[str, list[str]]:
        """The collection's `leaving` mark with these paths added: for each file called Personal, every stored run with
        its bytes, and the Library's versions and copies of it. It only grows: a source that already left is no longer
        linked to its document, so a second look would miss it."""
        held = choices_in(self._kept.of(state["workspace_id"])[0]).held
        marks = {path: set(runs) for path, runs in (state.get("leaving") or {}).items()}
        for item in state["items"]:
            if item["path"] not in marks and item["path"] not in paths:
                continue
            sha, runs = sha_of(item, state["files"]), marks.setdefault(item["path"], set())
            runs.update(run for run, other in held.items() if other == sha)
            if self.library is not None and item.get("run_id"):
                ids = self.library.document_ids(f"source.ingest.{item['run_id']}")
                runs.update(sid.removeprefix("source.ingest.") for sid in ids)
        return {path: sorted(runs) for path, runs in marks.items()}

    def take_out_personal(self, collection_id: str, workspace_id: str) -> dict[str, set[str]]:
        """The runs that leave for each marked path of this collection, no longer `activated` in any collection file.
        Bytes the person last called Knowledge stay. The route withdraws them and archives the promoted bundles."""
        with self._lock:
            state = self._load(collection_id, workspace_id)
            if not state.get("leaving"):
                return {}
            state["leaving"] = self._marks(state, ())
            self._save(state)
            gone = leaving_runs(self._kept.of(workspace_id)[0])
            taken = {path: gone.intersection(runs) for path, runs in state["leaving"].items()}
            for state in stored_collections(self.root, workspace_id):
                left = [i for i in state["items"] if i.get("activated") and i.get("run_id") in gone]
                for item in left:
                    item["activated"] = False
                if left:
                    state["summary"] = summarize(state["items"])
                    self._save(state)
            return taken

    def leaving(self, workspace_id: str) -> dict[str, dict[str, list[str]]]:
        return read_leaving(self.root, workspace_id)

    def leaving_ids(self, workspace_id: str) -> frozenset[str]:
        """The sources every reader leaves out although their withdrawal has not finished."""
        return self._kept.leaving_ids(workspace_id)

    def mark_left(self, collection_id: str, workspace_id: str, paths: Iterable[str]) -> None:
        """Ends the mark of these paths, whose runs have all been withdrawn."""
        with self._lock:
            state = self._load(collection_id, workspace_id)
            left = {path: runs for path, runs in state.pop("leaving", {}).items() if path not in paths}
            self._save(state | ({"leaving": left} if left else {}))

    def mark_still_active(self, workspace_id: str, active: set[str]) -> None:
        """Marks each file called Personal whose run is `active`: its withdrawal stopped before the mark existed."""
        with self._lock:
            choices = choices_in(self._kept.of(workspace_id)[0])
            for state, paths in list(personal_among(self.root, workspace_id, choices, active)):
                self._save(state | {"leaving": self._marks(state, paths)})

    def confirm(self, collection_id: str, workspace_id: str, routes: dict[str, str],
                personal_context: Any) -> dict[str, Any]:
        """The Owner's split, sent by the first run's Instagram import (its files become Personal Context only here)
        and by a correction that names files. Personal items become Personal Context CANDIDATEs
        (never confirmed here); everything else stays Knowledge staging. The same split sent again
        changes nothing, so a caller whose withdrawal failed can repeat the whole request. The save that stores
        a Personal choice also marks its file as `leaving`, until the route has withdrawn it."""
        with self._lock:
            state = self._load(collection_id, workspace_id)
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
            if state["status"] == CONFIRMED:
                if named and all(
                    i.get("route_by") == "owner" and (i.get("route") == PERSONAL) == (want == PERSONAL)
                    for i, want in named
                ):
                    if leaving:
                        self._save(state | leaving)
                    return self.view(state)
                raise CollectionError(409, "triage_confirmed", "the split was already confirmed")
            for item, want in named:
                item.update(route=want, route_by="owner")
                if want == PERSONAL and not item.get("category"):
                    item["category"] = "PREFERENCE"
                if want == KNOWLEDGE and item["status"] != STAGED:
                    item.pop("kept_personal", None)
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
            state.update(status=CONFIRMED, summary=summarize(state["items"]), confirmed_at=_now(), **leaving)
            self._save(state)
            return self.view(state)

    def activation_targets(self, collection_id: str, workspace_id: str, folder: str | None) -> list[dict[str, Any]]:
        state = self._load(collection_id, workspace_id)
        if state["status"] != CONFIRMED:
            raise CollectionError(409, "triage_not_confirmed", "confirm the Knowledge / Personal Context split first")
        if folder is not None and folder not in {i["folder"] for i in state["items"]}:
            raise CollectionError(400, "folder_not_found", "no such folder in this collection")
        return [i for i in self._targets(state) if folder is None or i["folder"] == folder]

    def _targets(self, state: dict[str, Any]) -> list[dict[str, Any]]:
        items = [i for i in state["items"] if _activates(i)]
        out = self.kept_out(state["workspace_id"], [i["run_id"] for i in items])
        return [i for i in items if i["run_id"] not in out]

    def kept_out(self, workspace_id: str, run_ids: list[str]) -> set[str]:
        """Runs that may not be active now: Personal bytes, and a withdrawn run unless the person called its bytes
        Knowledge. It reads the choices on every call, because the person may have made one since the inventory."""
        choices = self._kept.choices(workspace_id)
        gone: set[str] = self.library.withdrawn_ids(workspace_id) if self.library is not None else set()
        return {
            run
            for run in run_ids
            if choices.route(run) == PERSONAL or (choices.route(run) != KNOWLEDGE and f"source.ingest.{run}" in gone)
        }

    def mark_activated(self, collection_id: str, workspace_id: str, run_ids: list[str]) -> dict[str, Any]:
        with self._lock:
            state = self._load(collection_id, workspace_id)
            done = set(run_ids)
            for item in state["items"]:
                if item.get("run_id") in done:
                    item["activated"] = True
                    item.pop("kept_personal", None)
            state["summary"] = summarize(state["items"])
            self._save(state)
            return self.view(state)


def _activates(item: dict[str, Any]) -> bool:
    """A staged document not yet active. A file Sai triaged as Personal is active too (ADR-134 point 10); one the
    Owner routed to Personal stays out, and an Instagram export stays Personal Context only.

    A confirmed item without `route_by` was confirmed on the card that ADR-134 removed. The card sent only the
    routes the person changed, so a proposal left as Personal was their choice too: it stays out."""
    if item["status"] != STAGED or item.get("activated"):
        return False
    if item.get("route") == KNOWLEDGE:
        return True
    return (
        item.get("route") == PERSONAL
        and item.get("route_proposed") == PERSONAL
        and (not item.get("personal_context_id") or item.get("route_by") == "sai")
        and "instagram_export" not in item.get("signals", [])
    )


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


def _resolve(html_path: str, src: str) -> str | None:
    parts = urlsplit(src)
    if parts.scheme or parts.netloc or not parts.path:
        return None
    joined = posixpath.normpath(posixpath.join(posixpath.dirname(html_path), unquote(parts.path)))
    try:
        return clean_path(joined)
    except CollectionError:
        return None


def _layout(state: dict[str, Any]) -> tuple[dict[str, dict[str, Any]], str]:
    """The files under their shown paths, and the shared folder that was cut from them ("" when none was)."""
    files = _strip_common_root(state["files"])
    first = next(iter(files.values()), {})
    return files, str(first.get("original_path") or "").split("/", 1)[0]


def _strip_common_root(files: dict[str, Any]) -> dict[str, Any]:
    heads = {p.split("/", 1)[0] for p in files}
    if len(heads) == 1 and all("/" in p for p in files):
        return {p.split("/", 1)[1]: e | {"original_path": p} for p, e in files.items()}
    return dict(files)


__all__ = ["CollectionError", "CollectionService", "clean_path"]
