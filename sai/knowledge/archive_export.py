"""One-way copy of library originals into a folder the Owner chose.

The folder is a projection, not a store. `plan_paths` maps each visible source to one
relative path, `<region>/<source folder>/<file>`, computed from the region index and the
source's import folder at export time; the folder sync and the zip both read that plan.
The ledger next to the library records only the relative path and the hash Sai wrote,
so a later pass can rename folders and can refuse to overwrite a file someone edited.
Nothing in the folder is read back.
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import re
import threading
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Iterable, Optional

from sai.knowledge.primary_region import UNPLACED

log = logging.getLogger(__name__)

VERSION = 1
_ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = re.compile(r"^(con|prn|aux|nul|com[1-9]|lpt[1-9])$", re.IGNORECASE)
_COMPONENT = 60
_FILE = 80
#: Longest relative path. With a root of about 40 characters it stays under the Windows 260 limit.
_PATH = 200


class UnsafePath(Exception):
    """A relative path that would leave the export root."""


def default_archive_path() -> Path:
    """The Documents folder, which Explorer shows as 文件, plus the archive name."""
    return Path.home() / "Documents" / "Sai 檔案庫"


def sanitize_component(label: str, *, fallback: str, limit: int = _COMPONENT) -> str:
    text = str(label or "").replace("..", "")
    text = _ILLEGAL.sub("_", text).strip(" .")
    if _RESERVED.match(text):
        text = f"_{text}"
    if len(text) > limit:
        text = text[:limit].rstrip(" .")
    return text or fallback


def sanitize_filename(name: str) -> str:
    base = PurePosixPath(str(name or "").replace("\\", "/")).name
    base = _ILLEGAL.sub("_", base.replace("..", "_")).strip(" .")
    if not base:
        return "file"
    stem, ext = os.path.splitext(base)
    if _RESERVED.match(stem):
        stem = f"_{stem}"
    stem = stem.strip(" .") or "file"
    if len(stem) + len(ext) > _FILE:
        stem = stem[: max(1, _FILE - len(ext))].rstrip(" .") or "file"
    return f"{stem}{ext}"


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
        while candidate.lower() in used:
            stem, ext = os.path.splitext(name)
            candidate = f"{stem} ({number}){ext}"
            number += 1
            if number > 10000:
                candidate = f"{stem} ({source_id}){ext}"
                break
        used.add(candidate.lower())
        chosen[source_id] = candidate
    return chosen


def region_folders(names: dict[str, str]) -> dict[str, str]:
    """Region id -> folder name. `names` is the active regions in creation order.

    The older region keeps a shared name and a later one gets `name (2)`, so a new region never moves
    an existing folder. 未歸屬 is reserved for sources with no region; a region with that name gets
    `未歸屬 (2)`. Compared case-insensitively.
    """
    used = {UNPLACED.lower()}
    folders: dict[str, str] = {}
    for region_id, name in names.items():
        base = sanitize_component(name, fallback="未命名")
        candidate, number = base, 2
        while candidate.lower() in used:
            candidate = f"{base} ({number})"
            number += 1
        used.add(candidate.lower())
        folders[region_id] = candidate
    return folders


def folder_levels(folder: str) -> list[str]:
    """The import folder as nested folder names. Empty, `.` and `..` levels are dropped."""
    levels = (sanitize_component(part, fallback="") for part in str(folder or "").replace("\\", "/").split("/"))
    return [level for level in levels if level]


def plan_paths(entries: Iterable[tuple[str, Optional[str], str, str]], names: dict[str, str]) -> dict[str, str]:
    """Source id -> relative posix path `<region>/<source folder levels>/<file>`.

    `entries`: (source id, primary region id or None, source folder, sanitized file name). The result
    depends only on its input, so the folder and the zip agree and a second run changes nothing.
    A path longer than `_PATH` drops its deepest source-folder levels. Folders that differ only in
    case take the spelling of the smallest source id. Same file name in one folder: `assign_names`.
    """
    regions = region_folders(names)
    spelled: dict[str, str] = {}
    by_dir: dict[str, list[tuple[str, str]]] = {}
    for source_id, region_id, folder, filename in sorted(entries, key=lambda item: item[0]):
        parts = [regions.get(region_id, UNPLACED) if region_id else UNPLACED, *folder_levels(folder)]
        while len(parts) > 1 and len("/".join(parts)) + 1 + len(filename) > _PATH:
            parts.pop()
        for index in range(len(parts)):
            parts[index] = spelled.setdefault("/".join(parts[: index + 1]).lower(), parts[index])
        by_dir.setdefault("/".join(parts), []).append((source_id, filename))
    subfolders: dict[str, set[str]] = {}
    for directory in by_dir:
        parts = directory.split("/")
        for index in range(1, len(parts)):
            subfolders.setdefault("/".join(parts[:index]), set()).add(parts[index])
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
    """Workspace-scoped. `read_upload(source)` returns `(file name, bytes)` or None."""

    def __init__(self, library: Any, read_upload: Callable[[Any], Optional[tuple[str, bytes]]]) -> None:
        self.library = library
        self.read_upload = read_upload
        self._lock = threading.Lock()

    @property
    def ledger_path(self) -> Path:
        return self.library.file.parent / "archive.json"

    def status(self) -> dict[str, Any]:
        state = self._load()
        default = str(default_archive_path())
        stored = str(state.get("path") or "")
        held = [row for row in state.get("held") or [] if isinstance(row, dict)]
        return {
            "enabled": bool(state.get("enabled")),
            "path": stored or default,
            "default_path": default,
            "path_is_default": not stored,
            "last_error": str(state.get("last_error") or ""),
            "modified": [str(row.get("rel") or "") for row in held if row.get("reason") == "modified" and row.get("rel")],
            "blocked": [str(row.get("rel") or "") for row in held if row.get("reason") == "occupied" and row.get("rel")],
        }

    def update(self, *, enabled: Optional[bool] = None, path: Optional[str] = None) -> dict[str, Any]:
        with self._lock:
            state = self._load()
            if path is not None:
                state["path"] = _clean_root(path)
            if enabled is not None:
                state["enabled"] = bool(enabled)
            self._save(state)
        self.sync()
        return self.status()

    def sync(self) -> None:
        """Bring the folder in line with the shelf. Never raises: a disk error is `last_error`."""
        try:
            with self._lock:
                self._sync_locked()
        except Exception:
            log.exception("archive export")
            self._note_error("檔案庫資料夾沒有寫入")

    def zip_bytes(self) -> bytes:
        """Every current original of this library, in the same shape as the folder. Withdrawn sources are absent."""
        with self._lock:
            planned = self._planned()
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for _source_id, rel, data in sorted(planned, key=lambda item: item[1]):
                archive.writestr(rel, data)
        return buffer.getvalue()

    def _sync_locked(self) -> None:
        state = self._load()
        if not state.get("enabled"):
            return
        root = Path(str(state.get("path") or "") or default_archive_path())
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
        try:
            planned = {source_id: (rel, data) for source_id, rel, data in self._planned()}
        except (OSError, UnsafePath) as exc:
            state["last_error"] = "路徑不能離開檔案庫根目錄" if isinstance(exc, UnsafePath) else str(exc)
            self._save(state)
            return
        ledger = _entries(state)
        held: list[dict[str, str]] = []
        error = ""
        try:
            _delete_withdrawn(root, ledger, planned, held)
            moves = _rename_directories(root, ledger, planned)
            for entry in ledger.values():
                entry["rel"] = _shift(entry["rel"], moves)
            for source_id, (rel, data) in planned.items():
                try:
                    _place(root, source_id, rel, data, ledger, held)
                except UnsafePath:
                    error = error or "路徑不能離開檔案庫根目錄"
                except OSError as exc:
                    error = error or str(exc)
            _drop_empty_dirs(root)
        except OSError as exc:
            error = str(exc)
        state["entries"] = ledger
        state["held"] = held
        state["last_error"] = error
        self._save(state)

    def _planned(self) -> list[tuple[str, str, bytes]]:
        """`(source id, relative posix path, bytes)` for each visible source, from `plan_paths`."""
        from sai.knowledge.library import source_folder

        library = self.library
        ids, _shelves, index, regions = library._catalog(library._rows())
        data_of: dict[str, bytes] = {}
        entries: list[tuple[str, Optional[str], str, str]] = []
        for source_id in ids:
            source = library._find_source(source_id) if source_id not in index["hidden"] else None
            if source is None:
                continue
            filename, data = _bytes_for(source, self.read_upload, library)
            data_of[source_id] = data
            entries.append((source_id, regions.primary.get(source_id), source_folder(source), filename))
        planned: list[tuple[str, str, bytes]] = []
        for source_id, rel in plan_paths(entries, regions.names).items():
            if any(part in ("", ".", "..") for part in PurePosixPath(rel).parts):
                raise UnsafePath(rel)
            planned.append((source_id, rel, data_of[source_id]))
        return planned

    def _load(self) -> dict[str, Any]:
        path = self.ledger_path
        if not path.is_file():
            return {"v": VERSION, "enabled": False, "path": "", "last_error": "", "entries": {}, "held": []}
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            log.warning("archive ledger unreadable: %s", path)
            return {"v": VERSION, "enabled": False, "path": "", "last_error": "", "entries": {}, "held": []}
        if not isinstance(raw, dict) or raw.get("v") != VERSION:
            log.warning("archive ledger version skipped: %s", path)
            return {"v": VERSION, "enabled": False, "path": "", "last_error": "檔案庫紀錄版本無法讀取", "entries": {}, "held": []}
        raw.setdefault("enabled", False)
        raw.setdefault("path", "")
        raw.setdefault("last_error", "")
        raw.setdefault("entries", {})
        raw.setdefault("held", [])
        return raw

    def _save(self, state: dict[str, Any]) -> None:
        path = self.ledger_path
        path.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(
            {"v": VERSION, "enabled": bool(state.get("enabled")), "path": str(state.get("path") or ""),
             "last_error": str(state.get("last_error") or ""), "entries": state.get("entries") or {},
             "held": state.get("held") or []},
            ensure_ascii=False,
        )
        tmp = path.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)

    def _note_error(self, message: str) -> None:
        try:
            with self._lock:
                state = self._load()
                state["last_error"] = message
                self._save(state)
        except OSError:
            log.exception("archive ledger")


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


def _entries(state: dict[str, Any]) -> dict[str, dict[str, str]]:
    found: dict[str, dict[str, str]] = {}
    raw = state.get("entries") or {}
    if not isinstance(raw, dict):
        return found
    for source_id, row in raw.items():
        if isinstance(source_id, str) and isinstance(row, dict) and row.get("rel") and row.get("sha256"):
            found[source_id] = {"rel": str(row["rel"]), "sha256": str(row["sha256"])}
    return found


def _bytes_for(source: Any, read_upload: Callable[[Any], Optional[tuple[str, bytes]]], library: Any) -> tuple[str, bytes]:
    uploaded = read_upload(source)
    if uploaded is not None:
        name, data = uploaded
        return sanitize_filename(name), data
    from sai.knowledge.library import _imported_at

    row = library._current(source.id)
    url = _http_url(str(getattr(source, "uri", "") or ""))
    title = str(library.display_title(source.id, source) or source.id)
    filename = title if title.lower().endswith(".md") else f"{title}.md"
    when = str(_imported_at(source, row) or "")
    return sanitize_filename(filename), stand_in(url, when)


def _delete_withdrawn(root: Path, ledger: dict[str, dict[str, str]], planned: dict[str, tuple[str, bytes]],
                      held: list[dict[str, str]]) -> None:
    for source_id in list(ledger):
        if source_id in planned:
            continue
        entry = ledger[source_id]
        try:
            path = contained(root, entry["rel"])
        except UnsafePath:
            ledger.pop(source_id, None)
            continue
        if not path.is_file():
            ledger.pop(source_id, None)
            continue
        if path.is_symlink() or _sha_file(path) != entry["sha256"]:
            held.append({"source_id": source_id, "rel": entry["rel"], "reason": "modified"})
            continue
        path.unlink()
        ledger.pop(source_id, None)


def _place(root: Path, source_id: str, rel: str, data: bytes, ledger: dict[str, dict[str, str]],
           held: list[dict[str, str]]) -> None:
    dest = contained(root, rel)
    dest.parent.mkdir(parents=True, exist_ok=True)
    digest = _sha(data)
    previous = ledger.get(source_id)
    if dest.is_file() and not dest.is_symlink():
        current = _sha_file(dest)
        if current == digest:
            ledger[source_id] = {"rel": rel, "sha256": digest}
            return
        if previous and previous.get("rel") == rel and current != previous.get("sha256"):
            held.append({"source_id": source_id, "rel": rel, "reason": "modified"})
            return
        if previous and current == previous.get("sha256"):
            _write(dest, data)
            ledger[source_id] = {"rel": rel, "sha256": digest}
            return
        held.append({"source_id": source_id, "rel": rel, "reason": "occupied"})
        return
    if previous and previous.get("rel") != rel:
        try:
            src = contained(root, previous["rel"])
        except UnsafePath:
            src = None
        if src is not None and src.is_file() and not src.is_symlink():
            current = _sha_file(src)
            if current != previous.get("sha256"):
                src.rename(dest)
                ledger[source_id] = {"rel": rel, "sha256": previous["sha256"]}
                held.append({"source_id": source_id, "rel": rel, "reason": "modified"})
                return
            src.rename(dest)
            if current != digest:
                _write(dest, data)
            ledger[source_id] = {"rel": rel, "sha256": digest}
            return
    if dest.exists():
        held.append({"source_id": source_id, "rel": rel, "reason": "occupied"})
        return
    _write(dest, data)
    ledger[source_id] = {"rel": rel, "sha256": digest}


def _write(dest: Path, data: bytes) -> None:
    tmp = dest.with_name(dest.name + ".sai-tmp")
    tmp.write_bytes(data)
    os.replace(tmp, dest)


def _rename_directories(root: Path, ledger: dict[str, dict[str, str]], planned: dict[str, tuple[str, bytes]]) -> list[tuple[str, str]]:
    files = [(ledger[sid]["rel"], planned[sid][0]) for sid in ledger if sid in planned]
    prefixes: set[str] = set()
    for src, _dst in files:
        parts = PurePosixPath(src).parts
        for index in range(1, len(parts)):
            prefixes.add("/".join(parts[:index]))
    moves: list[tuple[str, str]] = []
    for prefix in prefixes:
        heads: set[str] = set()
        matched = 0
        ok = True
        lead = prefix + "/"
        for src, dst in files:
            if src == prefix:
                rest = ""
            elif src.startswith(lead):
                rest = src[len(lead):]
            else:
                continue
            matched += 1
            if rest:
                tail = "/" + rest
                if not dst.endswith(tail):
                    ok = False
                    break
                heads.add(dst[: -len(tail)])
            else:
                heads.add(dst)
        if ok and matched and len(heads) == 1:
            head = next(iter(heads))
            if head and head != prefix:
                moves.append((prefix, head))
    moves = _drop_implied(moves)
    return _perform_renames(root, moves)


def _drop_implied(moves: list[tuple[str, str]]) -> list[tuple[str, str]]:
    kept: list[tuple[str, str]] = []
    for src, dst in sorted(moves, key=lambda item: (len(item[0]), item[0])):
        implied = False
        for parent_src, parent_dst in kept:
            lead = parent_src + "/"
            if src.startswith(lead) and dst == parent_dst + src[len(parent_src):]:
                implied = True
                break
        if not implied:
            kept.append((src, dst))
    return kept


def _perform_renames(root: Path, moves: list[tuple[str, str]]) -> list[tuple[str, str]]:
    staged: list[tuple[str, str, Path]] = []
    for index, (src, dst) in enumerate(moves):
        try:
            src_path = contained(root, src)
        except UnsafePath:
            continue
        if not src_path.is_dir() or src_path.is_symlink():
            continue
        tmp = root / f".sai-move-{index}"
        if tmp.exists():
            continue
        src_path.rename(tmp)
        staged.append((src, dst, tmp))
    done: list[tuple[str, str]] = []
    for src, dst, tmp in staged:
        try:
            dest = contained(root, dst)
        except UnsafePath:
            _restore(root, src, tmp)
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            _restore(root, src, tmp)
            continue
        tmp.rename(dest)
        done.append((src, dst))
    return done


def _restore(root: Path, src: str, tmp: Path) -> None:
    try:
        back = contained(root, src)
    except UnsafePath:
        return
    if not back.exists():
        tmp.rename(back)


def _shift(rel: str, moves: list[tuple[str, str]]) -> str:
    best: Optional[tuple[str, str]] = None
    for src, dst in moves:
        if rel == src or rel.startswith(src + "/"):
            if best is None or len(src) > len(best[0]):
                best = (src, dst)
    if best is None:
        return rel
    src, dst = best
    return dst + rel[len(src):]


def _drop_empty_dirs(root: Path) -> None:
    for directory, _dirs, _files in os.walk(root, topdown=False):
        path = Path(directory)
        if path == root or path.is_symlink() or path.name.startswith(".sai-move-"):
            continue
        try:
            path.rmdir()
        except OSError:
            pass
