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
#: A file moving to a new path waits under this suffix so a path another file is leaving is free first.
_MOVING = ".sai-moving"
_WRITING = ".sai-tmp"
#: Room kept in every file path for the longest temporary suffix Sai adds while moving or writing.
_TEMP = max(len(_MOVING), len(_WRITING))
_STAGE = ".sai-move-"


class UnsafePath(Exception):
    """A relative path that would leave the export root."""


def default_archive_path() -> Path:
    """The Documents folder, which Explorer shows as 文件, plus the archive name."""
    return Path.home() / "Documents" / "Sai 檔案庫"


def units(text: str) -> int:
    """Length in UTF-16 code units, which is what the Windows path limits count."""
    return len(text.encode("utf-16-le")) // 2


def _reserved(name: str) -> bool:
    return bool(_RESERVED.match(name.split(".", 1)[0].rstrip(" ")))


def _suffixed(base: str, suffix: str, limit: int) -> str:
    """`base` + `suffix`, with `base` cut so the whole name stays within `limit` characters."""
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
            candidate = _suffixed(base, f" ({number})", _COMPONENT)
            number += 1
        used.add(candidate.lower())
        folders[region_id] = candidate
    return folders


def folder_levels(folder: str) -> list[str]:
    """The import folder as nested folder names. Empty, `.` and `..` levels are dropped."""
    levels = (sanitize_component(part, fallback="") for part in str(folder or "").replace("\\", "/").split("/"))
    return [level for level in levels if level]


def fits(root_units: int, rel: str) -> bool:
    """True when `<root>/<rel>` and its folder stay within the classic Windows path limits."""
    folder = rel.rsplit("/", 1)[0] if "/" in rel else ""
    return root_units + 1 + units(folder) <= _MAX_DIR and root_units + 1 + units(rel) + _TEMP <= _MAX_FILE


def plan_paths(entries: Iterable[tuple[str, Optional[str], str, str]], names: dict[str, str],
               root_units: int = 0) -> dict[str, str]:
    """Source id -> relative posix path `<region>/<source folder levels>/<file>`.

    `entries`: (source id, primary region id or None, source folder, sanitized file name). The result
    depends only on its input, so the folder and the zip agree and a second run changes nothing.
    A path that does not `fit` under a root of `root_units` UTF-16 units drops its deepest
    source-folder levels; the caller refuses a path that still does not fit. Folders that differ only in
    case take the spelling of the smallest source id. Same file name in one folder: `assign_names`.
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
            planned = self._planned(_root_units(_root_of(self._load())))
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for _source_id, rel, data in sorted(planned, key=lambda item: item[1]):
                archive.writestr(rel, data)
        return buffer.getvalue()

    def _sync_locked(self) -> None:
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
            planned = {source_id: (rel, data) for source_id, rel, data in self._planned(root_units)}
        except (OSError, UnsafePath) as exc:
            state["last_error"] = "路徑不能離開檔案庫根目錄" if isinstance(exc, UnsafePath) else str(exc)
            self._save(state)
            return
        ledger = _entries(state)
        held: list[dict[str, str]] = []
        errors: list[str] = []

        def journal(rows: list[dict[str, str]]) -> None:
            # Saved before any folder moves, so a crash leaves a record of where each staged folder belongs.
            state["moving"] = [*state.get("moving", []), *rows]
            state["entries"] = ledger
            self._save(state)

        try:
            _recover_folders(root, state, ledger, errors)
            _settle_files(root, ledger, errors)
            _delete_withdrawn(root, ledger, planned, held, errors)
            moves = _rename_directories(root, ledger, planned, state, journal, errors)
            for entry in ledger.values():
                entry["rel"] = _shift(entry["rel"], moves)
            _stage_files(root, ledger, planned, errors)
            for source_id, (rel, data) in planned.items():
                if not fits(root_units, rel):
                    errors.append(f"路徑太長，沒有寫出：{rel}。請選一個較短的匯出資料夾路徑。")
                    _mark_if_edited(root, source_id, ledger, held)
                    continue
                try:
                    _place(root, source_id, rel, data, ledger, held)
                except UnsafePath:
                    errors.append("路徑不能離開檔案庫根目錄")
                except OSError as exc:
                    errors.append(str(exc))
                    _mark_if_edited(root, source_id, ledger, held)
            _settle_files(root, ledger, errors)
            _drop_empty_dirs(root)
        except OSError as exc:
            errors.append(str(exc))
        state["entries"] = ledger
        state["held"] = held
        state["last_error"] = (errors[0] if len(errors) == 1 else f"共 {len(errors)} 個問題，第一個：{errors[0]}") if errors else ""
        self._save(state)

    def _planned(self, root_units: int = 0) -> list[tuple[str, str, bytes]]:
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
        for source_id, rel in plan_paths(entries, regions.names, root_units).items():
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
        # Added with no version change: an older ledger has no folder-move journal and loads as empty.
        raw["moving"] = [row for row in raw.get("moving") or [] if isinstance(row, dict)]
        return raw

    def _save(self, state: dict[str, Any]) -> None:
        path = self.ledger_path
        path.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(
            {"v": VERSION, "enabled": bool(state.get("enabled")), "path": str(state.get("path") or ""),
             "last_error": str(state.get("last_error") or ""), "entries": state.get("entries") or {},
             "held": state.get("held") or [], "moving": state.get("moving") or []},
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


def _root_of(state: dict[str, Any]) -> Path:
    return Path(str(state.get("path") or "") or default_archive_path())


def _root_units(root: Path) -> int:
    return units(str(root.absolute()))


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
                      held: list[dict[str, str]], errors: list[str]) -> None:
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
        try:
            path.unlink()
        except OSError as exc:
            errors.append(str(exc))
            continue
        ledger.pop(source_id, None)


def _place(root: Path, source_id: str, rel: str, data: bytes, ledger: dict[str, dict[str, str]],
           held: list[dict[str, str]]) -> None:
    dest = contained(root, rel)
    dest.parent.mkdir(parents=True, exist_ok=True)
    digest = _sha(data)
    previous = ledger.get(source_id)
    if previous and previous["rel"] == rel:
        if dest.is_file() and not dest.is_symlink():
            current = _sha_file(dest)
            if current != digest and current != previous["sha256"]:
                held.append({"source_id": source_id, "rel": rel, "reason": "modified"})
                return
            if current != digest:
                _write(dest, data)
            ledger[source_id] = {"rel": rel, "sha256": digest}
            return
        if dest.exists():
            held.append({"source_id": source_id, "rel": rel, "reason": "occupied"})
            return
        _write(dest, data)
        ledger[source_id] = {"rel": rel, "sha256": digest}
        return
    src = _sai_file(root, previous["rel"]) if previous else None
    if dest.exists():
        # Claim an identical file only when this source leaves no file of its own behind.
        if src is None and dest.is_file() and not dest.is_symlink() and _sha_file(dest) == digest:
            ledger[source_id] = {"rel": rel, "sha256": digest}
            return
        held.append({"source_id": source_id, "rel": rel, "reason": "occupied"})
        _mark_if_edited(root, source_id, ledger, held)
        return
    if src is not None and previous is not None:
        current = _sha_file(src)
        src.rename(dest)
        if current != previous["sha256"]:
            ledger[source_id] = {"rel": rel, "sha256": previous["sha256"]}
            held.append({"source_id": source_id, "rel": rel, "reason": "modified"})
            return
        if current != digest:
            _write(dest, data)
        ledger[source_id] = {"rel": rel, "sha256": digest}
        return
    _write(dest, data)
    ledger[source_id] = {"rel": rel, "sha256": digest}


def _sai_file(root: Path, rel: str) -> Optional[Path]:
    """The regular file at `rel`, or None."""
    try:
        path = contained(root, rel)
    except UnsafePath:
        return None
    return path if path.is_file() and not path.is_symlink() else None


def _mark_if_edited(root: Path, source_id: str, ledger: dict[str, dict[str, str]], held: list[dict[str, str]]) -> None:
    """Keep listing an edit by the person when this pass could not move or write the file."""
    entry = ledger.get(source_id)
    path = _sai_file(root, entry["rel"]) if entry else None
    if entry is None or path is None or _sha_file(path) == entry["sha256"]:
        return
    if not any(row["source_id"] == source_id and row["reason"] == "modified" for row in held):
        held.append({"source_id": source_id, "rel": _base(entry["rel"]), "reason": "modified"})


def _base(rel: str) -> str:
    return rel[: -len(_MOVING)] if rel.endswith(_MOVING) else rel


def _stage_files(root: Path, ledger: dict[str, dict[str, str]], planned: dict[str, tuple[str, bytes]],
                 errors: list[str]) -> None:
    """Move each Sai file whose path changes to a waiting name, so a path another file is leaving is free."""
    for source_id, entry in ledger.items():
        if source_id not in planned or planned[source_id][0] == entry["rel"]:
            continue
        src = _sai_file(root, entry["rel"])
        if src is None:
            continue
        tmp = src.with_name(src.name + _MOVING)
        if tmp.exists():
            continue
        try:
            src.rename(tmp)
        except OSError as exc:
            errors.append(str(exc))
            continue
        entry["rel"] += _MOVING


def _settle_files(root: Path, ledger: dict[str, dict[str, str]], errors: list[str]) -> None:
    """Put a file still under its waiting name back at its ledger path, after this pass or a crash."""
    for entry in ledger.values():
        base = _base(entry["rel"])
        tmp = _sai_file(root, base + _MOVING)
        try:
            dest = contained(root, base)
        except UnsafePath:
            continue
        if tmp is None or dest.exists():
            continue
        try:
            tmp.rename(dest)
        except OSError as exc:
            errors.append(str(exc))
            continue
        entry["rel"] = base


def _recover_folders(root: Path, state: dict[str, Any], ledger: dict[str, dict[str, str]], errors: list[str]) -> None:
    """Move every staged folder left by a crash or a failed move back to a real place, ledger included.

    A journaled folder goes back to its source path, else to its target, else to `<source> (n)`. A
    staged folder with no journal row (left by an older version) becomes a visible 搬移中斷 folder.
    A journaled move whose staged folder already reached its target (source gone, target present)
    only moves the ledger. All ledger moves apply at once to the paths saved before the crash.
    """
    rows = {str(row.get("tmp") or ""): row for row in state.get("moving") or []}
    left: list[dict[str, str]] = []
    shifts: list[tuple[str, str]] = []
    for name, row in rows.items():
        src, dst = str(row.get("src") or ""), str(row.get("dst") or "")
        if not name or not src or not dst or (root / name).exists():
            continue
        try:
            if contained(root, dst).exists() and not contained(root, src).exists():
                shifts.append((src, dst))
        except UnsafePath:
            continue
    for path in sorted(root.glob(_STAGE + "*")):
        if not path.is_dir() or path.is_symlink():
            continue
        row = rows.get(path.name)
        src = str(row.get("src") or "") if row else ""
        dst = str(row.get("dst") or "") if row else ""
        base = src or "搬移中斷"
        targets = [t for t in (src, dst) if t] or [base]
        targets += [f"{base} ({number})" for number in range(2, 100)]
        moved = False
        for target in targets:
            try:
                dest = contained(root, target)
            except UnsafePath:
                continue
            if dest.exists():
                continue
            try:
                dest.parent.mkdir(parents=True, exist_ok=True)
                path.rename(dest)
            except OSError as exc:
                errors.append(str(exc))
                break
            if src and target != src:
                shifts.append((src, target))
            moved = True
            break
        if not moved and row:
            left.append(row)
    for entry in ledger.values():
        entry["rel"] = _shift(entry["rel"], shifts)
    state["moving"] = left


def _write(dest: Path, data: bytes) -> None:
    tmp = dest.with_name(dest.name + _WRITING)
    tmp.write_bytes(data)
    os.replace(tmp, dest)


def _rename_directories(root: Path, ledger: dict[str, dict[str, str]], planned: dict[str, tuple[str, bytes]],
                        state: dict[str, Any], journal: Callable[[list[dict[str, str]]], None],
                        errors: list[str]) -> list[tuple[str, str]]:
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
    prior = list(state.get("moving", []))
    done, left = _perform_renames(root, moves, journal, errors)
    state["moving"] = [*prior, *left]
    return done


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


def _perform_renames(root: Path, moves: list[tuple[str, str]], journal: Callable[[list[dict[str, str]]], None],
                     errors: list[str]) -> tuple[list[tuple[str, str]], list[dict[str, str]]]:
    """Rename folders through staged names. Each move fails alone: a staged folder that cannot reach
    its target goes back to its source, and one that cannot go back stays journaled for the next pass."""
    if not moves:
        return [], []
    names: list[str] = []
    number = 0
    while len(names) < len(moves):
        if not (root / f"{_STAGE}{number}").exists():
            names.append(f"{_STAGE}{number}")
        number += 1
    rows = [{"tmp": name, "src": src, "dst": dst} for (src, dst), name in zip(moves, names)]
    journal(rows)
    staged: list[dict[str, str]] = []
    for row in rows:
        try:
            src_path = contained(root, row["src"])
        except UnsafePath:
            continue
        if not src_path.is_dir() or src_path.is_symlink():
            continue
        try:
            src_path.rename(root / row["tmp"])
        except OSError as exc:
            errors.append(str(exc))
            continue
        staged.append(row)
    done: list[tuple[str, str]] = []
    left: list[dict[str, str]] = []
    for row in staged:
        tmp = root / row["tmp"]
        try:
            dest = contained(root, row["dst"])
            if not dest.exists():
                dest.parent.mkdir(parents=True, exist_ok=True)
                tmp.rename(dest)
                done.append((row["src"], row["dst"]))
                continue
        except UnsafePath:
            pass
        except OSError as exc:
            errors.append(str(exc))
        if not _restore(root, row["src"], tmp, errors):
            left.append(row)
    return done, left


def _restore(root: Path, src: str, tmp: Path, errors: list[str]) -> bool:
    try:
        back = contained(root, src)
        if back.exists():
            return False
        back.parent.mkdir(parents=True, exist_ok=True)
        tmp.rename(back)
        return True
    except UnsafePath:
        return False
    except OSError as exc:
        errors.append(str(exc))
        return False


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
        if path == root or path.is_symlink() or path.name.startswith(_STAGE):
            continue
        try:
            path.rmdir()
        except OSError:
            pass
