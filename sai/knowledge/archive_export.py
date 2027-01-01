"""One-way copy of library originals into a folder the person chose.

The folder is a projection, not a store. `plan_paths` maps each visible source to one
relative path, `<region>/<source folder>/<file>`; the folder sync and the zip both read
that plan. Nothing in the folder is read back.

Sai never renames or moves anything in the folder. The ledger (`archive.json`) records,
per source, the path Sai wrote and the hash of those bytes. Sai deletes or overwrites a
file only while its hash still equals the ledger hash for that path; every other file is
the person's. A layout change writes the new copy first, then records it, then removes
the old copy if nobody changed it. Each step is safe to run again after a crash: the
worst case is one extra copy.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import logging
import os
import re
import secrets
import stat as stat_module
import threading
import time
import zipfile
from collections.abc import Callable, Iterable
from pathlib import Path, PurePosixPath
from typing import Any

from sai.knowledge import archive_ledger
from sai.knowledge.archive_ledger import VERSION, clean_root, damaged_ledger, disk_error, fresh_ledger, stored_ledger
from sai.knowledge.archive_original import DamagedOriginal, Original, http_url, sha, stand_in
from sai.knowledge.ingestion.stored import CollectionBroken, CollectionBusy, CollectionGone, record_of
from sai.knowledge.library_lineage import build_lineage_index, imported_at, older_by_path
from sai.knowledge.primary_region import UNPLACED

log = logging.getLogger(__name__)

#: The list in a ZIP that lacks a file. A region is a folder, so no source has a path without one.
MISSING_LIST = "缺少的檔案.txt"
#: Seconds until the folder is tried again after a sync that left something out; doubled each time up to the second.
_AGAIN_FIRST, _AGAIN_MOST = 15.0, 600.0
_ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
#: Windows rejects these base names whatever follows the first dot (`CON.txt`, `nul.tar.gz`). Microsoft lists
#: COM1-9 and LPT1-9 with superscript 1-3; COM0 and LPT0 are not listed but are treated as reserved too.
_RESERVED = re.compile(r"^(con|prn|aux|nul|conin\$|conout\$|com[0-9¹²³]|lpt[0-9¹²³])$",
                       re.IGNORECASE)
_COMPONENT = 60
_FILE = 80
#: Classic Windows limits in UTF-16 units, without the terminating NUL: a file path and a folder path
#: (CreateDirectory keeps 12 units for an 8.3 name). Measured with the export root included.
_MAX_FILE = 259
_MAX_DIR = 247
_TEMP_NAME = re.compile(r"^\.~sai-[0-9a-f]{8}\.tmp$")
_TEMP = len(".~sai-01234567.tmp")
_LEDGER_TMP = re.compile(r"^archive\.\d+\.tmp$")


class UnsafePath(Exception):
    """A relative path that would leave the export root."""


def default_archive_path() -> Path:
    return Path.home() / "Documents" / "Sai 檔案庫"


def units(text: str) -> int:
    """Length in UTF-16 code units, which is what the Windows path limits count."""
    return len(text.encode("utf-16-le")) // 2


def _reserved(name: str) -> bool:
    return bool(_RESERVED.match(name.split(".", 1)[0].rstrip(" ")))


def _suffixed(base: str, suffix: str, limit: int) -> str:
    return base[: max(1, limit - len(suffix))].rstrip(" .") + suffix


def sanitize_component(label: str, *, fallback: str, limit: int = _COMPONENT) -> str:
    text = str(label or "").replace("..", "")
    text = _ILLEGAL.sub("_", text).strip(" .")
    if _reserved(text):
        text = f"_{text}"
    if len(text) > limit:
        text = text[:limit].rstrip(" .")
    return text or fallback


def sanitize_filename(name: str) -> str:
    base = PurePosixPath(str(name or "").replace("\\", "/")).name
    base = _ILLEGAL.sub("_", base.replace("..", "_")).strip(" .")
    if not base:
        return "file"
    if _reserved(base):
        base = f"_{base}"
    stem, ext = os.path.splitext(base)
    stem = stem.strip(" .") or "file"
    if len(stem) + len(ext) > _FILE:
        stem = stem[: max(1, _FILE - len(ext))].rstrip(" .") or "file"
    return f"{stem}{ext}"[:_FILE].rstrip(" .")


def assign_names(wanted: list[tuple[str, str]], taken: Iterable[str] = ()) -> dict[str, str]:
    """First source id keeps the file name. Later ids get `name (2)`, `name (3)`, in id order.

    Comparison is case-insensitive so a second pass on Windows does not overwrite. `taken`: names
    already used in the folder (its subfolders), which a file does not get.
    """
    used: set[str] = {name.lower() for name in taken}
    chosen: dict[str, str] = {}
    for source_id, name in sorted(wanted, key=lambda item: item[0]):
        candidate = name
        number = 2
        stem, ext = os.path.splitext(name)
        while candidate.lower() in used:
            candidate = _suffixed(stem, f" ({number}){ext}", _FILE)
            number += 1
            if number > 10000:
                candidate = _suffixed(stem, f" ({source_id}){ext}", _FILE)
                break
        used.add(candidate.lower())
        chosen[source_id] = candidate
    return chosen


def region_folders(names: dict[str, str]) -> dict[str, str]:
    """Region id -> folder name. `names` is the active regions in creation order.

    The older region keeps a shared name and a later one gets `name (2)`, so a new region never takes
    an existing folder. 未歸屬 is reserved for sources with no region; a region with that name gets
    `未歸屬 (2)`. Compared case-insensitively.
    """
    used = {UNPLACED.lower()}
    folders: dict[str, str] = {}
    for region_id, name in names.items():
        base = sanitize_component(name, fallback="未命名")
        candidate, number = base, 2
        while candidate.lower() in used:
            candidate = _suffixed(base, f" ({number})", _COMPONENT)
            number += 1
        used.add(candidate.lower())
        folders[region_id] = candidate
    return folders


def folder_levels(folder: str) -> list[str]:
    levels = (sanitize_component(part, fallback="") for part in str(folder or "").replace("\\", "/").split("/"))
    return [level for level in levels if level]


def fits(root_units: int, rel: str) -> bool:
    folder = rel.rsplit("/", 1)[0] if "/" in rel else ""
    return (root_units + 1 + units(folder) <= _MAX_DIR and root_units + 1 + units(rel) <= _MAX_FILE
            and root_units + 1 + units(folder) + 1 + _TEMP <= _MAX_FILE)


def plan_paths(
    entries: Iterable[tuple[str, str | None, str, str]],
    names: dict[str, str],
    root_units: int = 0,
    taken: Iterable[str] = (),
) -> dict[str, str]:
    """Source id -> relative posix path `<region>/<source folder levels>/<file>`.

    `entries`: (source id, primary region id or None, source folder, sanitized file name). The result
    depends only on its input, so the folder and the zip agree and a second run changes nothing.
    A path that does not `fit` under a root of `root_units` UTF-16 units drops its deepest
    source-folder levels; the caller refuses a path that still does not fit. Folders that differ only in
    case take the spelling of the smallest source id. Same file name in one folder: `assign_names`.
    `taken`: relative paths of files that stay, so no source gets one of them or a path that needs it gone.
    """
    staying = {rel.lower() for rel in taken}
    regions = region_folders(names)
    spelled: dict[str, str] = {}
    by_dir: dict[str, list[tuple[str, str]]] = {}
    for source_id, region_id, folder, filename in sorted(entries, key=lambda item: item[0]):
        parts = [regions.get(region_id, UNPLACED) if region_id else UNPLACED, *folder_levels(folder)]
        while len(parts) > 1 and (
            not fits(root_units, "/".join([*parts, filename]))
            or any("/".join(parts[:index]).lower() in staying for index in range(1, len(parts) + 1))
        ):
            parts.pop()
        for index in range(len(parts)):
            parts[index] = spelled.setdefault("/".join(parts[: index + 1]).lower(), parts[index])
        by_dir.setdefault("/".join(parts), []).append((source_id, filename))
    subfolders: dict[str, set[str]] = {}
    for path in [*by_dir, *staying]:
        parts = path.lower().split("/")
        for index in range(1, len(parts)):
            subfolders.setdefault("/".join(parts[:index]), set()).add(parts[index])
    paths: dict[str, str] = {}
    for directory, wanted in by_dir.items():
        for source_id, filename in assign_names(wanted, subfolders.get(directory.lower(), ())).items():
            paths[source_id] = f"{directory}/{filename}"
    return paths


def contained(root: Path, rel: str) -> Path:
    """The path under `root` for a relative posix path. Refuses `..`, absolutes and symlinks."""
    pure = PurePosixPath(rel)
    if pure.is_absolute() or not pure.parts or any(part in ("", ".", "..") for part in pure.parts):
        raise UnsafePath(rel)
    root_r = root.resolve()
    current = root_r
    for part in pure.parts:
        if part != sanitize_component(part, fallback=part, limit=255) and _ILLEGAL.search(part):
            raise UnsafePath(rel)
        nxt = current / part
        if nxt.is_symlink():
            raise UnsafePath(rel)
        if nxt.exists():
            try:
                nxt.resolve().relative_to(root_r)
            except ValueError as exc:
                raise UnsafePath(rel) from exc
        current = nxt
    try:
        current.resolve().relative_to(root_r)
    except ValueError as exc:
        raise UnsafePath(rel) from exc
    return current


def _sha_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class ArchiveExport:
    """Workspace-scoped. `read_upload(source)` returns None or `(file name, content)`. Content is the bytes,
    or the path of a stored file named by the SHA-256 of its bytes: one with other bytes is damaged, and counts as one
    that cannot be read. A stored original that cannot be had is an error (CollectionBusy, CollectionBroken, OSError),
    never None: None is written as a stand-in."""

    def __init__(self, library: Any, read_upload: Callable[[Any], tuple[str, bytes | Path] | None]) -> None:
        self.library = library
        self.read_upload = read_upload
        self._lock = threading.Lock()
        #: Held for each read or replace of the ledger file. On Windows a read beside os.replace raises
        #: PermissionError, and status() must not wait for a whole sync under `_lock`.
        self._ledger_io = threading.Lock()
        self.debounce = 0.5
        self._requests = threading.Lock()
        self._wanted = 0
        self._covered = 0
        #: A source was added, renamed or restored since the last plan, which `_regions_changed` cannot see.
        self._library_changed = False
        self._worker: threading.Thread | None = None
        self._regions_planned: tuple | None = None
        self._regions_used: tuple | None = None
        self._again: threading.Timer | None = None
        self._again_after = _AGAIN_FIRST
        #: The error of a sync that stopped before it could store one, until a later sync ends.
        self._stopped: dict[str, Any] | None = None

    @property
    def ledger_path(self) -> Path:
        return self.library.file.parent / "archive.json"

    def status(self) -> dict[str, Any]:
        state = self._load()
        default = str(default_archive_path())
        stored = str(state.get("path") or "")
        held = [row for row in state.get("held") or [] if isinstance(row, dict) and row.get("rel")]
        needs_path = bool(state.get("needs_path"))
        return {
            "enabled": bool(state.get("enabled")),
            "path": "" if needs_path else stored or default,
            "default_path": default,
            "path_is_default": not stored and not needs_path,
            "needs_path": needs_path,
            "last_error": self._stopped or state["last_error"],
            "import_again": list(state["import_again"]),
            "modified": [str(row["rel"]) for row in held if row.get("reason") == "modified"],
            "kept": list(state["kept"]),
            "blocked": [str(row["rel"]) for row in held if row.get("reason") == "occupied"],
        }

    def update(self, *, enabled: bool | None = None, path: str | None = None) -> dict[str, Any]:
        with self._lock:
            state = self._load()
            if path is not None:
                cleaned, before = clean_root(path), _root_of(state)
                if cleaned or not state.get("needs_path"):
                    state.update(path=cleaned, needs_path=False)
                if _root_of(state) != before:
                    state["moved"] = True
            if enabled is not None:
                state["enabled"] = bool(enabled)
            if state["enabled"] and state.get("needs_path"):
                state["enabled"] = False
            self._save(state)
        self.sync()
        return self.status()

    def sync(self) -> None:
        """Bring the folder in line with the library. Never raises: a disk error is `last_error`."""
        try:
            with self._lock:
                with self._requests:
                    wanted = self._wanted
                    self._library_changed = False
                try:
                    self._sync_locked()
                    self._stopped = None
                finally:
                    with self._requests:
                        self._covered = max(self._covered, wanted)
        except Exception:
            log.exception("archive export")
            self._stopped = {"code": "stopped"}
            self._ask_again(True)

    def request_sync(self, *, library_changed: bool = False) -> None:
        """Ask for a sync soon, on one background thread. Returns at once and never raises."""
        if not self.ledger_path.is_file():
            return
        with self._requests:
            self._wanted += 1
            self._library_changed = self._library_changed or library_changed
            if self._worker is None:
                self._worker = threading.Thread(target=self._drain, name="archive-export-sync", daemon=True)
                self._worker.start()

    def _ask_again(self, waiting: bool) -> None:
        """Nothing tells when an import record or the folder can be used again, so a sync that missed one asks for
        the next."""
        with self._requests:
            if not waiting:
                self._again_after = _AGAIN_FIRST
            elif self._again is None:
                self._again = threading.Timer(self._again_after, self._again_now)
                self._again.daemon = True
                self._again.start()
                self._again_after = min(self._again_after * 2, _AGAIN_MOST)

    def _again_now(self) -> None:
        with self._requests:
            self._again = None
        self.request_sync(library_changed=True)

    def _drain(self) -> None:
        while True:
            with self._requests:
                asked = self._wanted
            time.sleep(self.debounce)
            with self._requests:
                if self._covered >= self._wanted:
                    self._worker = None
                    return
                if self._wanted != asked:
                    continue  # More writes came in, as in an import: plan once, after they pause.
                wanted = self._wanted
                library_changed = self._library_changed
            if not library_changed and self._regions_used is not None and not self._regions_changed():
                with self._requests:
                    self._covered = max(self._covered, wanted)
                continue
            self.sync()

    def zip_bytes(self) -> tuple[bytes, list[tuple[str, str]]]:
        """Every current original of this library, in the same shape as the folder, and the (file name, import
        record) of each one that is not in it because Sai cannot read that record, or the stored original when
        the record is "". The ZIP lists those too. Withdrawn sources are absent."""
        with self._lock:
            state = self._load()
            unread = self._hidden()
            planned, _lost = self._planned(_root_units(_root_of(state)), state["entries"], unread)
        buffer = io.BytesIO()
        there = set()
        with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for source_id, rel, original in sorted(planned, key=lambda item: item[1]):
                try:
                    archive.writestr(rel, original.data)
                    there.add(source_id)
                except OSError:  # of the read: the ZIP is in memory
                    unread[source_id] = ""
            lost = unread.keys() - there - self._doubles(there, unread) if unread else ()
            missing = sorted((self._name(source_id), unread[source_id]) for source_id in lost)
            if missing:
                lines = [
                    f"{name}（讀不到{f'匯入紀錄 {record}' if record else ' Sai 存的原始檔'}）"
                    for name, record in missing
                ]
                head = f"這個 ZIP 不完整，少了 {len(missing)} 份原始檔："
                archive.writestr(MISSING_LIST, "\r\n".join([head, *lines, ""]).encode("utf-8-sig"))
        return buffer.getvalue(), missing

    def _hidden(self) -> dict[str, str]:
        return {source_id: record_of(source_id) for source_id in self.library.hidden_rows()}

    def _name(self, source_id: str) -> str:
        source = self.library._find_source(source_id)
        uri = str(getattr(source, "uri", "") or "")
        name = uri if uri.startswith("collection:") else self.library.display_title(source_id, source)
        return sanitize_filename(name)

    def _doubles(self, there: Iterable[str], unread: Iterable[str]) -> set[str]:
        """The sources in `unread` that nobody misses: the older versions, and those that were imported again. A version
        of a document in `there` then has the same bytes and name, and the same folder unless it came without one."""
        from sai.knowledge.library import source_folder

        library = self.library
        index = build_lineage_index(library._current_map() | library.hidden_rows(), library._find_source)
        held, documents = library.held(library.workspace_id), {index["roots"].get(source_id) for source_id in there}
        same = {*there, *(source_id for source_id, root in index["roots"].items() if root in documents)}
        file = {
            s: (held.get(s.removeprefix("source.ingest.")), self._name(s), source_folder(library._find_source(s)))
            for s in {*same, *unread}
        }
        files = {file[s] for s in same if file[s][0]}
        return {s for s in unread if s in index["hidden"] or files & {file[s], (*file[s][:2], "")}}

    def _failed(self, state: dict[str, Any], error: dict[str, Any]) -> None:
        state["last_error"] = error
        self._save(state)
        self._ask_again(True)

    def _sync_locked(self) -> None:
        for leftover in self.ledger_path.parent.glob("archive.*.tmp"):
            if _LEDGER_TMP.match(leftover.name) and leftover.is_file():
                with contextlib.suppress(OSError):
                    leftover.unlink()
        self._regions_used = None
        state = self._load()
        if not state.get("enabled"):
            return
        root = _root_of(state)
        try:
            root.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self._failed(state, disk_error(exc, str(root)))
            return
        if not root.is_dir():
            self._failed(state, {"code": "not_folder", "file": str(root)})
            return
        archive_ledger.leave_folder(state, root)
        root_units = _root_units(root)
        try:
            unread = self._hidden()
            found, lost = self._planned(root_units, state["entries"], unread, root)
            planned = {source_id: (rel, original) for source_id, rel, original in found}
        except (OSError, UnsafePath) as exc:
            self._failed(state, {"code": "outside"} if isinstance(exc, UnsafePath) else disk_error(exc, str(root)))
            return
        sync = _Sync(root, root_units, state, lambda: self._save(state))
        again = self._doubles(planned, lost) if lost else set()
        doubles = {source_id for source_id in again if lost[source_id]}
        state["import_again"] = sorted(self._name(source_id) for source_id in lost if source_id not in again)
        missed = {
            (
                record or self._name(source_id),
                "record" if record else "original",
                source_id in again,
                source_id not in lost,
            )
            for source_id, record in unread.items()
            if source_id not in doubles
        }
        sync.errors += [dict(zip(("file", "code", "again", "waits"), one, strict=True)) for one in sorted(missed)]
        try:
            sync.run(planned, unread, doubles)
        except OSError as exc:
            sync.errors.append(disk_error(exc, str(root)))
        errors = sync.errors
        if not errors and not any(row["reason"] == "occupied" for row in sync.held):
            self._regions_used = self._regions_planned
        state["held"] = sorted(sync.held, key=lambda row: (row["rel"], row["reason"], row["source_id"]))
        state["last_error"] = {**errors[0], "count": len(errors)} if errors else None
        self._save(state)
        self._ask_again(bool(errors))

    def _planned(
        self, root_units: int, ledger: dict[str, dict[str, str]], unread: dict[str, str], root: Path | None = None
    ) -> tuple[list[tuple[str, str, Original]], dict[str, bool]]:
        """`unread`: source id to the name of the import record that cannot be read, or "" when that is the stored
        original. A source found to be one is added to it and left out, and no other source gets its path in
        `ledger`. One that can be read by now is taken from it. `root` is the folder this plan is for: an original
        that has to be written there is read here, so one that cannot be read is found before any copy makes room.
        Returned beside the plan: the sources that no wait brings back, as their record or stored original is damaged
        or gone, each with whether the record is gone. Importing the file again brings them back."""
        from sai.knowledge.library import source_folder

        library = self.library
        rows = library._rows()
        ids, shelves, index, regions = library._catalog(rows)
        older = index["hidden"] - {source_id for source_id in older_by_path(library, index) if self._lost(source_id)}
        self._regions_planned = _regions_key(regions)
        titles = library._owner_titles(rows)
        original_of: dict[str, Original] = {}
        entries: list[tuple[str, str | None, str, str]] = []
        lost = {source_id: False for source_id in unread if self._lost(source_id)}
        for source_id in ids:
            source = library._find_source(source_id) if source_id not in older else None
            if source is None:
                continue
            try:
                filename, original = _original_for(source, self.read_upload, library, shelves.get(source_id), titles)
            except (CollectionBusy, CollectionBroken) as exc:
                unread[source_id] = exc.files[0]
                if isinstance(exc, CollectionBroken):
                    lost[source_id] = isinstance(exc, CollectionGone)
                continue
            except OSError as exc:
                unread[source_id] = ""
                if isinstance(exc, FileNotFoundError):
                    lost[source_id] = False
                continue
            unread.pop(source_id, None)
            lost.pop(source_id, None)
            original_of[source_id] = original
            entries.append((source_id, regions.primary.get(source_id), source_folder(source), filename))
        while True:
            taken = [row["rel"] for source_id, row in ledger.items() if source_id in unread]
            paths = plan_paths(entries, regions.names, root_units, taken)
            for rel in paths.values():
                if any(part in ("", ".", "..") for part in PurePosixPath(rel).parts):
                    raise UnsafePath(rel)
            faults = {
                source_id: fault
                for source_id, rel in paths.items()
                if root is not None
                and fits(root_units, rel)
                and not _in_place(ledger.get(source_id), rel, original_of[source_id], root)
                and (fault := original_of[source_id].fault) is not None
            }
            if not faults:
                return [(source_id, rel, original_of[source_id]) for source_id, rel in paths.items()], lost
            unread.update(dict.fromkeys(faults, ""))
            for_good = (DamagedOriginal, FileNotFoundError)
            lost |= {source_id: False for source_id, fault in faults.items() if isinstance(fault, for_good)}
            entries = [entry for entry in entries if entry[0] not in faults]

    def _lost(self, source_id: str) -> bool:
        """Whether the import record of a source that is hidden is damaged, not only held by another program."""
        try:
            self.read_upload(self.library._find_source(source_id))
        except CollectionBroken:
            return True
        except (CollectionBusy, OSError):
            pass
        return False

    def _regions_changed(self) -> bool:
        try:
            return _regions_key(self.library.region_index()) != self._regions_used
        except Exception:
            log.exception("archive export regions")
            return True

    def _load(self) -> dict[str, Any]:
        path = self.ledger_path
        with self._ledger_io:
            if not path.is_file():
                return fresh_ledger()
            text = path.read_bytes().decode("utf-8", errors="replace")
        try:
            raw = json.loads(text)
        except ValueError:
            log.warning("archive ledger unreadable: %s", path)
            return damaged_ledger(path, text)
        if not isinstance(raw, dict) or raw.get("v") != VERSION:
            log.warning("archive ledger unreadable: %s", path)
            return damaged_ledger(path, text)
        return stored_ledger(raw)

    def _save(self, state: dict[str, Any]) -> None:
        path = self.ledger_path
        path.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(
            {
                "v": VERSION,
                "enabled": bool(state.get("enabled")),
                "path": str(state.get("path") or ""),
                "needs_path": bool(state.get("needs_path")),
                "moved": bool(state.get("moved")),
                "last_error": state.get("last_error"),
                "entries": state.get("entries") or {},
                "cleanup": state.get("cleanup") or [],
                "making": state.get("making") or [],
                "kept": state.get("kept") or [],
                "held": state.get("held") or [],
                "import_again": state.get("import_again") or [],
            },
            ensure_ascii=False,
            sort_keys=True,
        ).encode("utf-8")
        with self._ledger_io:
            try:
                if path.read_bytes() == text:
                    return
            except OSError:
                pass
            _replace_durably(path.with_suffix(f".{os.getpid()}.tmp"), text, path)


_SAVE_EVERY = 100


class _Sync:
    def __init__(self, root: Path, root_units: int, state: dict[str, Any], save: Callable[[], None]) -> None:
        self.root = root
        self.root_units = root_units
        self.ledger: dict[str, dict[str, str]] = state["entries"]
        self.cleanup: list[dict[str, str]] = state["cleanup"]
        self.kept: list[str] = state["kept"]
        self.making: list[str] = state["making"]
        self._save_ledger = save
        self.unsaved = 0
        self.held: list[dict[str, str]] = []
        self.errors: list[dict[str, Any]] = []
        self.touched: set[str] = set()
        self.claimed_files: set[str] = set()
        self.claimed_folders: set[str] = set()

    def run(self, planned: dict[str, tuple[str, Original]], stays: Iterable[str], doubles: Iterable[str]) -> None:
        """`stays`: sources outside the plan whose copies are neither removed nor written, except those in `doubles`:
        such a copy goes once the plan has its bytes in the folder too."""
        tracked = [row["rel"] for row in self.ledger.values()] + [row["rel"] for row in self.cleanup]
        paths = [rel for rel, _original in planned.values()]
        made = [f"{folder}/*" for folder in self.making]  # by a sync that did not end
        _remove_temp_files(self.root, [*tracked, *made, *paths])
        self._drop_empty_dirs(self.making)
        parents = {parent for rel in paths if fits(self.root_units, rel) for parent in PurePosixPath(rel).parents}
        folders = {parent.as_posix() for parent in parents if parent.name}
        self.making[:] = sorted(folder for folder in folders if not (self.root / folder).is_dir())
        self.kept[:] = [rel for rel in self.kept if self._file(rel) is not None]
        for source_id in sorted(self.ledger):
            if source_id not in planned and source_id not in stays:
                self.cleanup.append(self.ledger.pop(source_id))
        self.save()
        self._clean()
        pending = sorted(planned)
        while pending:
            self.claimed_files.clear()
            self.claimed_folders.clear()
            for row in list(self.ledger.values()) + self.cleanup:
                self._claim(row["rel"])
            waiting = [sid for sid in pending if not self._step(sid, *planned[sid])]
            if not waiting and not self.errors:
                self.making.clear()
            self.save()
            self._clean()
            if len(waiting) < len(pending):
                pending = waiting
                continue
            victim = self._cycle(waiting, planned)
            if victim is None or not self._park(victim, *planned[victim]):
                for sid in waiting:
                    self.held.append({"source_id": sid, "rel": planned[sid][0], "reason": "occupied"})
                    self._note_if_edited(sid)
                break
            self.save()
            self._clean()
        there = {
            row["sha256"]
            for sid, row in self.ledger.items()
            if sid in planned and row.get("stat") is not None and row["stat"] == _stat_key(self.root / row["rel"])
        }
        for sid in [sid for sid in doubles if sid in self.ledger and self.ledger[sid]["sha256"] in there]:
            self.cleanup.append(self.ledger.pop(sid))
        self._clean()
        if not self.errors:
            self.making.clear()
        recorded = {row["rel"].lower() for row in self.ledger.values()}
        self.kept[:] = sorted({rel for rel in self.kept if rel.lower() not in recorded})

    def save(self) -> None:
        self._save_ledger()
        self.unsaved = 0

    def _wrote(self) -> None:
        self.unsaved += 1
        if self.unsaved >= _SAVE_EVERY:
            self.save()

    def _step(self, source_id: str, rel: str, original: Original) -> bool:
        if not fits(self.root_units, rel):
            self.errors.append({"code": "path_long", "file": rel})
            self._note_if_edited(source_id)
            return True
        previous = self.ledger.get(source_id)
        try:
            if _in_place(previous, rel, original, self.root):
                return True
            if previous is not None and self._same(previous["rel"], rel):
                self._refresh(source_id, rel, original)
                return True
            if self._claimed(rel):
                return False
            self._write_new(source_id, rel, original)
        except UnsafePath:
            self.errors.append({"code": "outside"})
        except OSError as exc:
            self.errors.append(disk_error(exc, rel))
            self._note_if_edited(source_id)
        return True

    def _refresh(self, source_id: str, rel: str, original: Original) -> None:
        dest = contained(self.root, rel)
        data = original.data
        digest = sha(data)
        entry = self.ledger[source_id]
        if not dest.exists() and not dest.is_symlink():
            dest.parent.mkdir(parents=True, exist_ok=True)
            if not _create(dest, data):
                self.held.append({"source_id": source_id, "rel": rel, "reason": "occupied"})
                return
        elif not dest.is_file() or dest.is_symlink():
            self.held.append({"source_id": source_id, "rel": rel, "reason": "occupied"})
            return
        else:
            current = _sha_file(dest)
            if current != digest and (current != entry["sha256"] or not _overwrite(dest, data, entry["sha256"])):
                self.held.append({"source_id": source_id, "rel": rel, "reason": "modified"})
                return
        self.ledger[source_id] = _recorded(rel, digest, original, dest)
        self._wrote()

    def _write_new(self, source_id: str, rel: str, original: Original) -> None:
        dest = contained(self.root, rel)
        data = original.data
        digest = sha(data)
        created = False
        if not dest.exists() and not dest.is_symlink():
            dest.parent.mkdir(parents=True, exist_ok=True)
            created = _create(dest, data)
        if not created and not (dest.is_file() and not dest.is_symlink() and _sha_file(dest) == digest):
            self.held.append({"source_id": source_id, "rel": rel, "reason": "occupied"})
            self._note_if_edited(source_id)
            return
        previous = self.ledger.get(source_id)
        self.ledger[source_id] = _recorded(rel, digest, original, dest)
        self._claim(rel)
        if previous is not None:
            self.cleanup.append(previous)
        self._wrote()

    def _clean(self) -> None:
        if not self.cleanup:
            return
        remaining: list[dict[str, str]] = []
        for row in self.cleanup:
            try:
                path = contained(self.root, row["rel"])
            except UnsafePath:
                continue
            if not path.exists() and not path.is_symlink():
                self.touched.add(row["rel"])
                continue
            if not path.is_file() or path.is_symlink() or _sha_file(path) != row["sha256"]:
                if row["rel"] not in self.kept:
                    self.kept.append(row["rel"])
                continue
            try:
                path.unlink()
            except OSError as exc:
                self.errors.append(disk_error(exc, row["rel"]))
                remaining.append(row)
                continue
            self.touched.add(row["rel"])
        self._drop_empty_dirs()  # before the ledger forgets the rows: after a crash they name these folders
        self.cleanup[:] = remaining
        self.save()

    def _cycle(self, waiting: list[str], planned: dict[str, tuple[str, Original]]) -> str | None:
        """A source whose old copy goes first, so that sources which wait only on each other can move. A source that
        waits for a path that stays is not one: its copy would be gone and nothing written."""
        going = set(waiting)
        while True:
            staying = [row["rel"].lower() for sid, row in self.ledger.items() if sid not in going]
            staying += [row["rel"].lower() for row in self.cleanup]
            stuck = {sid for sid in going if any(_overlaps(planned[sid][0].lower(), rel) for rel in staying)}
            if not stuck:
                break
            going -= stuck
        targets = {planned[sid][0].lower() for sid in going}
        for sid in sorted(going):
            entry = self.ledger.get(sid)
            if entry is not None and any(_overlaps(entry["rel"].lower(), target) for target in targets):
                return sid
        return None

    def _park(self, source_id: str, rel: str, original: Original) -> bool:
        """Its old copy makes room, after a new one stands in the root, where no planned path is: the ledger names that
        one until the source is written at `rel`. The name comes from the source, so a sync after a crash finds it. A
        copy that the person changed or removed needs none. False: another file has that name, and nothing changed."""
        previous = self.ledger[source_id]
        old = self._file(previous["rel"])
        if old is None or _sha_file(old) != previous["sha256"]:
            self.cleanup.append(self.ledger.pop(source_id))
            return True
        name = self._parked_name(source_id, rel.rpartition("/")[2])
        if not (self.root / name).exists():
            # A crash before the ledger names this copy leaves it to the next sync, which removes it.
            self.cleanup.append({"rel": name, "sha256": sha(original.data)})
            self.save()
        self._write_new(source_id, name, original)
        self.cleanup[:] = [row for row in self.cleanup if row["rel"] != name]
        return self.ledger[source_id] is not previous

    def _parked_name(self, source_id: str, name: str) -> str:
        """The name of the copy in the root. What follows a dot can be most of `name`, so it goes when it has no room."""
        mark, room, limit = f" ({sha(source_id.encode())[:8]})", _MAX_FILE - self.root_units - 1, len(name)
        stem, ext = os.path.splitext(name)
        if units(mark + ext) + 2 > room:
            stem, ext = name, ""
        while units(made := _suffixed(stem, mark + ext, limit)) > room:
            limit -= 1
        return made

    def _claimed(self, rel: str) -> bool:
        key = rel.lower()
        parts = key.split("/")
        return (key in self.claimed_files or key in self.claimed_folders
                or any("/".join(parts[:index]) in self.claimed_files for index in range(1, len(parts))))

    def _claim(self, rel: str) -> None:
        parts = rel.lower().split("/")
        self.claimed_files.add("/".join(parts))
        self.claimed_folders.update("/".join(parts[:index]) for index in range(1, len(parts)))

    def _same(self, recorded: str, rel: str) -> bool:
        if recorded == rel:
            return True
        if recorded.lower() != rel.lower():
            return False
        try:
            return os.path.samefile(contained(self.root, recorded), contained(self.root, rel))
        except (OSError, UnsafePath):
            return False

    def _file(self, rel: str) -> Path | None:
        try:
            path = contained(self.root, rel)
        except UnsafePath:
            return None
        return path if path.is_file() and not path.is_symlink() else None

    def _note_if_edited(self, source_id: str) -> None:
        entry = self.ledger.get(source_id)
        path = self._file(entry["rel"]) if entry else None
        if entry is None or path is None or _sha_file(path) == entry["sha256"]:
            return
        if not any(row["source_id"] == source_id and row["reason"] == "modified" for row in self.held):
            self.held.append({"source_id": source_id, "rel": entry["rel"], "reason": "modified"})

    def _drop_empty_dirs(self, made: Iterable[str] = ()) -> None:
        folders = {parent.as_posix() for rel in self.touched for parent in PurePosixPath(rel).parents if parent.name}
        folders.update(made)
        for folder in sorted(folders, key=lambda rel: -rel.count("/")):
            try:
                path = contained(self.root, folder)
            except UnsafePath:
                continue
            if path.is_dir() and not path.is_symlink():
                with contextlib.suppress(OSError):
                    path.rmdir()


def _overlaps(a: str, b: str) -> bool:
    return a == b or a.startswith(b + "/") or b.startswith(a + "/")


def _root_of(state: dict[str, Any]) -> Path:
    return Path(str(state.get("path") or "") or default_archive_path())


def _root_units(root: Path) -> int:
    return units(str(root.absolute()))


def _stat_key(path: Path) -> list[int] | None:
    try:
        st = os.lstat(path)
    except OSError:
        return None
    return [st.st_size, st.st_mtime_ns, st.st_ino] if stat_module.S_ISREG(st.st_mode) else None


def _in_place(entry: dict[str, Any] | None, rel: str, original: Original, root: Path) -> bool:
    """Whether the copy at `rel` is the one Sai wrote from this original, told without reading either."""
    return (
        entry is not None
        and entry["rel"] == rel
        and entry.get("src") == original.version
        and "stat" in entry
        and entry["stat"] == _stat_key(root / rel)
    )


def _recorded(rel: str, digest: str, original: Original, dest: Path) -> dict[str, Any]:
    row: dict[str, Any] = {"rel": rel, "sha256": digest}
    stat = _stat_key(dest)
    if stat is not None:
        row["src"], row["stat"] = original.version, stat
    return row


def _regions_key(regions: Any) -> tuple:
    return tuple(sorted(regions.primary.items())), tuple(sorted(regions.names.items()))


def _original_for(
    source: Any,
    read_upload: Callable[[Any], tuple[str, bytes | Path] | None],
    library: Any,
    row: dict[str, Any] | None,
    titles: dict[str, Any],
) -> tuple[str, Original]:
    uploaded = read_upload(source)
    if uploaded is not None:
        name, content = uploaded
        return sanitize_filename(name), Original.of(content)
    url = http_url(str(getattr(source, "uri", "") or ""))
    title = str(library.display_title(source.id, source, titles) or source.id)
    filename = title if title.lower().endswith(".md") else f"{title}.md"
    when = str(imported_at(source, row) or "")
    return sanitize_filename(filename), Original.of(stand_in(url, when))


def _replace_durably(tmp: Path, data: bytes, dest: Path) -> None:
    with tmp.open("wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, dest)


def _temp_copy(folder: Path, data: bytes) -> Path:
    while True:
        tmp = folder / f".~sai-{secrets.token_hex(4)}.tmp"
        try:
            handle = tmp.open("xb")
        except FileExistsError:
            continue
        with handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        return tmp


def _create(dest: Path, data: bytes) -> bool:
    tmp = _temp_copy(dest.parent, data)
    try:
        try:
            os.link(tmp, dest)
        except FileExistsError:
            return False
        except OSError:
            # shortcut: a folder without hard links (FAT, some shares). Windows rename refuses an existing
            # target; elsewhere a check-then-replace window remains. Upgrade if such folders matter on POSIX.
            if os.name == "nt":
                try:
                    os.rename(tmp, dest)
                except FileExistsError:
                    return False
            else:
                if dest.exists() or dest.is_symlink():
                    return False
                os.replace(tmp, dest)
        return True
    finally:
        if tmp.exists():
            tmp.unlink()


def _overwrite(dest: Path, data: bytes, expected: str) -> bool:
    tmp = _temp_copy(dest.parent, data)
    try:
        if not dest.is_file() or dest.is_symlink() or _sha_file(dest) != expected:
            return False
        os.replace(tmp, dest)
        return True
    finally:
        if tmp.exists():
            tmp.unlink()


def _remove_temp_files(root: Path, rels: Iterable[str]) -> None:
    folders = {rel.rpartition("/")[0] for rel in rels}
    for folder in {"", *folders}:
        try:
            path = contained(root, folder) if folder else root
        except UnsafePath:
            continue
        if not path.is_dir():
            continue
        for item in path.iterdir():
            if _TEMP_NAME.match(item.name) and item.is_file() and not item.is_symlink():
                with contextlib.suppress(OSError):
                    item.unlink()
