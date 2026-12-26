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

import hashlib
import io
import json
import logging
import os
import re
import secrets
import shutil
import stat as stat_module
import threading
import time
import zipfile
from collections.abc import Callable, Iterable
from pathlib import Path, PurePosixPath
from typing import Any

from sai.knowledge.ingestion.stored import CollectionBusy, record_of
from sai.knowledge.library_lineage import imported_at
from sai.knowledge.primary_region import UNPLACED

log = logging.getLogger(__name__)

VERSION = 1
#: Seconds until the folder is tried again after an import record could not be read; doubled each time up to the second.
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
_PATH_TEXT = re.compile(r'"path"\s*:\s*("(?:[^"\\]|\\.)*")')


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
    `taken`: relative paths that no source gets.
    """
    regions = region_folders(names)
    spelled: dict[str, str] = {}
    by_dir: dict[str, list[tuple[str, str]]] = {}
    for source_id, region_id, folder, filename in sorted(entries, key=lambda item: item[0]):
        parts = [regions.get(region_id, UNPLACED) if region_id else UNPLACED, *folder_levels(folder)]
        while len(parts) > 1 and not fits(root_units, "/".join([*parts, filename])):
            parts.pop()
        for index in range(len(parts)):
            parts[index] = spelled.setdefault("/".join(parts[: index + 1]).lower(), parts[index])
        by_dir.setdefault("/".join(parts), []).append((source_id, filename))
    subfolders: dict[str, set[str]] = {}
    for directory in by_dir:
        parts = directory.split("/")
        for index in range(1, len(parts)):
            subfolders.setdefault("/".join(parts[:index]), set()).add(parts[index])
    for rel in taken:
        directory, _, name = rel.rpartition("/")
        subfolders.setdefault(directory, set()).add(name)
    paths: dict[str, str] = {}
    for directory, wanted in by_dir.items():
        for source_id, filename in assign_names(wanted, subfolders.get(directory, ())).items():
            paths[source_id] = f"{directory}/{filename}"
    return paths


def stand_in(url: str, imported_at: str) -> bytes:
    return f"來源：{url}\n匯入時間：{imported_at}\n".encode("utf-8")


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


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _http_url(uri: str) -> str:
    text = uri.strip()
    return text if text.lower().startswith(("http://", "https://")) else ""


class ArchiveExport:
    """Workspace-scoped. `read_upload(source)` returns None or `(file name, content)`. Content is the bytes,
    or the path of a file whose bytes never change, such as a content-addressed blob."""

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

    @property
    def ledger_path(self) -> Path:
        return self.library.file.parent / "archive.json"

    def status(self) -> dict[str, Any]:
        state = self._load()
        default = str(default_archive_path())
        stored = str(state.get("path") or "")
        held = [row for row in state.get("held") or [] if isinstance(row, dict)]
        needs_path = bool(state.get("needs_path"))
        return {
            "enabled": bool(state.get("enabled")),
            "path": "" if needs_path else stored or default,
            "default_path": default,
            "path_is_default": not stored and not needs_path,
            "needs_path": needs_path,
            "last_error": str(state.get("last_error") or ""),
            "modified": [str(row.get("rel") or "") for row in held if row.get("reason") == "modified" and row.get("rel")],
            "kept": list(state["kept"]),
            "blocked": [str(row.get("rel") or "") for row in held if row.get("reason") == "occupied" and row.get("rel")],
        }

    def update(self, *, enabled: bool | None = None, path: str | None = None) -> dict[str, Any]:
        with self._lock:
            state = self._load()
            if path is not None:
                cleaned = _clean_root(path)
                if cleaned or not state.get("needs_path"):
                    state["path"] = cleaned
                    state["needs_path"] = False
            if enabled is not None:
                state["enabled"] = bool(enabled)
            if state["enabled"] and state.get("needs_path"):
                state["enabled"] = False
                state["last_error"] = "檔案庫紀錄損壞，看不出原本的匯出資料夾。請重新選擇匯出資料夾。"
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
                finally:
                    with self._requests:
                        self._covered = max(self._covered, wanted)
        except Exception:
            log.exception("archive export")
            self._note_error("檔案庫資料夾沒有寫入")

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
        """Nothing tells when an import record can be read again, so a sync that missed one asks for the next."""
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

    def zip_bytes(self) -> bytes:
        """Every current original of this library, in the same shape as the folder. Withdrawn sources are absent."""
        with self._lock:
            planned = self._planned(_root_units(_root_of(self._load())))
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for _source_id, rel, original in sorted(planned, key=lambda item: item[1]):
                archive.writestr(rel, original.data)
        return buffer.getvalue()

    def _sync_locked(self) -> None:
        for leftover in self.ledger_path.parent.glob("archive.*.tmp"):
            if _LEDGER_TMP.match(leftover.name) and leftover.is_file():
                try:
                    leftover.unlink()
                except OSError:
                    pass
        self._regions_used = None
        state = self._load()
        if not state.get("enabled"):
            return
        root = _root_of(state)
        try:
            root.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            state["last_error"] = str(exc)
            self._save(state)
            return
        if not root.is_dir():
            state["last_error"] = "檔案庫路徑不是資料夾"
            self._save(state)
            return
        root_units = _root_units(root)
        try:
            unread = {sid: record_of(sid) for sid in self.library.hidden_rows()}
            planned = {
                source_id: (rel, original)
                for source_id, rel, original in self._planned(root_units, state["entries"], unread)
            }
        except (OSError, UnsafePath) as exc:
            state["last_error"] = "路徑不能離開檔案庫根目錄" if isinstance(exc, UnsafePath) else str(exc)
            self._save(state)
            return
        sync = _Sync(root, root_units, state, lambda: self._save(state))
        sync.errors += [
            f"讀不到匯入紀錄 {name}，它的檔案先不更新。Sai 會自己再試。" for name in sorted(set(unread.values()))
        ]
        try:
            sync.run(planned, unread)
        except OSError as exc:
            sync.errors.append(str(exc))
        errors = sync.errors
        if not errors and not any(row["reason"] == "occupied" for row in sync.held):
            self._regions_used = self._regions_planned
        state["held"] = sorted(sync.held, key=lambda row: (row["rel"], row["reason"], row["source_id"]))
        state["last_error"] = (errors[0] if len(errors) == 1 else f"共 {len(errors)} 個問題，第一個：{errors[0]}") if errors else ""
        self._save(state)
        self._ask_again(bool(unread))

    def _planned(
        self, root_units: int = 0, ledger: dict[str, dict[str, str]] | None = None, unread: dict[str, str] | None = None
    ) -> list[tuple[str, str, _Original]]:
        """`unread`: source id to the name of its import record, for each one that cannot be read. A source found to
        be one is added to it and left out, and no other source gets its path in `ledger`. Without `unread` it is
        CollectionBusy."""
        from sai.knowledge.library import source_folder

        library = self.library
        rows = library._rows()
        ids, shelves, index, regions = library._catalog(rows)
        self._regions_planned = _regions_key(regions)
        titles = library._owner_titles(rows)
        original_of: dict[str, _Original] = {}
        entries: list[tuple[str, str | None, str, str]] = []
        for source_id in ids:
            source = library._find_source(source_id) if source_id not in index["hidden"] else None
            if source is None:
                continue
            try:
                filename, original = _original_for(source, self.read_upload, library, shelves.get(source_id), titles)
            except CollectionBusy as exc:
                if unread is None:
                    raise
                unread[source_id] = exc.files[0]
                continue
            original_of[source_id] = original
            entries.append((source_id, regions.primary.get(source_id), source_folder(source), filename))
        taken = [row["rel"] for source_id, row in (ledger or {}).items() if source_id in (unread or {})]
        planned: list[tuple[str, str, _Original]] = []
        for source_id, rel in plan_paths(entries, regions.names, root_units, taken).items():
            if any(part in ("", ".", "..") for part in PurePosixPath(rel).parts):
                raise UnsafePath(rel)
            planned.append((source_id, rel, original_of[source_id]))
        return planned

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
                return _fresh()
            text = path.read_bytes().decode("utf-8", errors="replace")
        try:
            raw = json.loads(text)
        except ValueError:
            log.warning("archive ledger unreadable: %s", path)
            return _damaged(path, text)
        if not isinstance(raw, dict) or raw.get("v") != VERSION:
            log.warning("archive ledger unreadable: %s", path)
            return _damaged(path, text)
        state = _fresh()
        state.update({key: raw[key] for key in ("enabled", "path", "last_error", "held") if key in raw})
        state["needs_path"] = bool(raw.get("needs_path"))
        state["entries"] = _entries(raw.get("entries"))
        state["cleanup"] = [row for row in (_row(item) for item in raw.get("cleanup") or []) if row]
        state["kept"] = [str(rel) for rel in raw.get("kept") or [] if isinstance(rel, str) and rel]
        return state

    def _save(self, state: dict[str, Any]) -> None:
        path = self.ledger_path
        path.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(
            {"v": VERSION, "enabled": bool(state.get("enabled")), "path": str(state.get("path") or ""),
             "needs_path": bool(state.get("needs_path")),
             "last_error": str(state.get("last_error") or ""), "entries": state.get("entries") or {},
             "cleanup": state.get("cleanup") or [], "kept": state.get("kept") or [],
             "held": state.get("held") or []},
            ensure_ascii=False, sort_keys=True,
        ).encode("utf-8")
        with self._ledger_io:
            try:
                if path.read_bytes() == text:
                    return
            except OSError:
                pass
            _replace_durably(path.with_suffix(f".{os.getpid()}.tmp"), text, path)

    def _note_error(self, message: str) -> None:
        try:
            with self._lock:
                state = self._load()
                state["last_error"] = message
                self._save(state)
        except OSError:
            log.exception("archive ledger")


_SAVE_EVERY = 100


class _Sync:
    def __init__(self, root: Path, root_units: int, state: dict[str, Any], save: Callable[[], None]) -> None:
        self.root = root
        self.root_units = root_units
        self.ledger: dict[str, dict[str, str]] = state["entries"]
        self.cleanup: list[dict[str, str]] = state["cleanup"]
        self.kept: list[str] = state["kept"]
        self._save_ledger = save
        self.unsaved = 0
        self.held: list[dict[str, str]] = []
        self.errors: list[str] = []
        self.touched: set[str] = set()
        self.claimed_files: set[str] = set()
        self.claimed_folders: set[str] = set()

    def run(self, planned: dict[str, tuple[str, _Original]], stays: Iterable[str] = ()) -> None:
        """`stays`: sources outside the plan whose copies are neither removed nor written."""
        tracked = [row["rel"] for row in self.ledger.values()] + [row["rel"] for row in self.cleanup]
        _remove_temp_files(self.root, tracked + [rel for rel, _original in planned.values()])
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
            self.save()
            self._clean()
            if len(waiting) < len(pending):
                pending = waiting
                continue
            victim = self._cycle(waiting, planned)
            if victim is None:
                for sid in waiting:
                    self.held.append({"source_id": sid, "rel": planned[sid][0], "reason": "occupied"})
                    self._note_if_edited(sid)
                break
            self.cleanup.append(self.ledger.pop(victim))
            self.save()
            self._clean()
        self._drop_empty_dirs()
        recorded = {row["rel"].lower() for row in self.ledger.values()}
        self.kept[:] = sorted({rel for rel in self.kept if rel.lower() not in recorded})

    def save(self) -> None:
        self._save_ledger()
        self.unsaved = 0

    def _wrote(self) -> None:
        self.unsaved += 1
        if self.unsaved >= _SAVE_EVERY:
            self.save()

    def _step(self, source_id: str, rel: str, original: _Original) -> bool:
        if not fits(self.root_units, rel):
            self.errors.append(f"路徑太長，沒有寫出：{rel}。請選一個較短的匯出資料夾路徑。")
            self._note_if_edited(source_id)
            return True
        previous = self.ledger.get(source_id)
        try:
            if previous is not None and previous["rel"] == rel and _unchanged(previous, original, self.root / rel):
                return True
            if previous is not None and self._same(previous["rel"], rel):
                self._refresh(source_id, rel, original)
                return True
            if self._claimed(rel):
                return False
            self._write_new(source_id, rel, original)
        except UnsafePath:
            self.errors.append("路徑不能離開檔案庫根目錄")
        except OSError as exc:
            self.errors.append(str(exc))
            self._note_if_edited(source_id)
        return True

    def _refresh(self, source_id: str, rel: str, original: _Original) -> None:
        dest = contained(self.root, rel)
        data = original.data
        digest = _sha(data)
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

    def _write_new(self, source_id: str, rel: str, original: _Original) -> None:
        dest = contained(self.root, rel)
        data = original.data
        digest = _sha(data)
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
                continue
            if not path.is_file() or path.is_symlink() or _sha_file(path) != row["sha256"]:
                if row["rel"] not in self.kept:
                    self.kept.append(row["rel"])
                continue
            try:
                path.unlink()
            except OSError as exc:
                self.errors.append(str(exc))
                remaining.append(row)
                continue
            self.touched.add(row["rel"])
        self.cleanup[:] = remaining
        self.save()

    def _cycle(self, waiting: list[str], planned: dict[str, tuple[str, _Original]]) -> str | None:
        targets = {planned[sid][0].lower() for sid in waiting}
        for sid in waiting:
            entry = self.ledger.get(sid)
            if entry is not None and any(_overlaps(entry["rel"].lower(), target) for target in targets):
                return sid
        return None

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

    def _drop_empty_dirs(self) -> None:
        folders = {"/".join(PurePosixPath(rel).parts[:index])
                   for rel in self.touched for index in range(1, len(PurePosixPath(rel).parts))}
        for folder in sorted(folders, key=lambda rel: -rel.count("/")):
            try:
                path = contained(self.root, folder)
            except UnsafePath:
                continue
            if path.is_dir() and not path.is_symlink():
                try:
                    path.rmdir()
                except OSError:
                    pass


def _overlaps(a: str, b: str) -> bool:
    return a == b or a.startswith(b + "/") or b.startswith(a + "/")


def _clean_root(text: str) -> str:
    raw = str(text or "").strip()
    if not raw:
        return ""
    if "\x00" in raw or any(ord(ch) < 32 for ch in raw):
        raise ValueError("path")
    path = Path(raw).expanduser()
    if not path.is_absolute():
        raise ValueError("path")
    return str(path)


def _fresh() -> dict[str, Any]:
    return {"v": VERSION, "enabled": False, "path": "", "needs_path": False, "last_error": "", "entries": {},
            "cleanup": [], "kept": [], "held": []}


def _damaged(path: Path, text: str) -> dict[str, Any]:
    state = _fresh()
    state["last_error"] = _keep_damaged(path)
    found = _PATH_TEXT.search(text)
    try:
        state["path"] = _clean_root(json.loads(found.group(1))) if found else ""
    except (ValueError, TypeError):
        found = None
    if found is None:
        state["needs_path"] = True
        state["last_error"] += " 也看不出原本的匯出資料夾，請重新選擇。"
    return state


def _keep_damaged(path: Path) -> str:
    try:
        copy = path.with_name(f"archive.damaged-{path.stat().st_mtime_ns}.json")
        if not copy.exists():
            shutil.copyfile(path, copy)
    except OSError:
        return "檔案庫紀錄無法讀取，匯出已停止，也沒能留下副本。請先備份 archive.json 再重新開啟匯出。"
    return f"檔案庫紀錄無法讀取，匯出已停止。損壞的紀錄另存為 {copy.name}；重新開啟匯出會從空的紀錄開始，不刪除也不覆蓋資料夾裡的檔案。"


def _root_of(state: dict[str, Any]) -> Path:
    return Path(str(state.get("path") or "") or default_archive_path())


def _root_units(root: Path) -> int:
    return units(str(root.absolute()))


def _row(raw: Any) -> dict[str, Any] | None:
    if not (isinstance(raw, dict) and raw.get("rel") and raw.get("sha256")):
        return None
    row: dict[str, Any] = {"rel": str(raw["rel"]), "sha256": str(raw["sha256"])}
    stat = raw.get("stat")
    if (isinstance(raw.get("src"), str) and isinstance(stat, list) and len(stat) == 3
            and all(type(n) is int for n in stat)):
        row["src"], row["stat"] = raw["src"], list(stat)
    return row


def _entries(raw: Any) -> dict[str, dict[str, str]]:
    found: dict[str, dict[str, str]] = {}
    if not isinstance(raw, dict):
        return found
    for source_id, item in raw.items():
        row = _row(item)
        if isinstance(source_id, str) and row:
            found[source_id] = row
    return found


class _Original:
    def __init__(self, version: str, load: Callable[[], bytes]) -> None:
        self.version = version
        self._load = load
        self._data: bytes | None = None

    @classmethod
    def of(cls, content: bytes | Path) -> _Original:
        if isinstance(content, (bytes, bytearray)):
            data = bytes(content)
            return cls(_sha(data), lambda: data)
        path = Path(content)
        return cls(f"file:{path}", path.read_bytes)

    @property
    def data(self) -> bytes:
        if self._data is None:
            self._data = self._load()
        return self._data


def _stat_key(path: Path) -> list[int] | None:
    try:
        st = os.lstat(path)
    except OSError:
        return None
    return [st.st_size, st.st_mtime_ns, st.st_ino] if stat_module.S_ISREG(st.st_mode) else None


def _unchanged(entry: dict[str, Any], original: _Original, dest: Path) -> bool:
    return entry.get("src") == original.version and "stat" in entry and entry["stat"] == _stat_key(dest)


def _recorded(rel: str, digest: str, original: _Original, dest: Path) -> dict[str, Any]:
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
) -> tuple[str, _Original]:
    uploaded = read_upload(source)
    if uploaded is not None:
        name, content = uploaded
        return sanitize_filename(name), _Original.of(content)
    url = _http_url(str(getattr(source, "uri", "") or ""))
    title = str(library.display_title(source.id, source, titles) or source.id)
    filename = title if title.lower().endswith(".md") else f"{title}.md"
    when = str(imported_at(source, row) or "")
    return sanitize_filename(filename), _Original.of(stand_in(url, when))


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
    folders = {rel.rsplit("/", 1)[0] for rel in rels if "/" in rel}
    for folder in folders:
        try:
            path = contained(root, folder)
        except UnsafePath:
            continue
        if not path.is_dir():
            continue
        for item in path.iterdir():
            if _TEMP_NAME.match(item.name) and item.is_file() and not item.is_symlink():
                try:
                    item.unlink()
                except OSError:
                    pass
