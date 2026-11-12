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
import shutil
import threading
import uuid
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
#: A file being written is first written under this suffix, then replaced into place.
_WRITING = ".sai-tmp"
#: Room kept in every file path for the temporary suffix.
_TEMP = len(_WRITING)
#: Prefix of the staging names a move batch uses at the export root; each name is unique to its batch.
_STAGE = ".sai-move-"
#: The staging name the released version (before journals) used: `.sai-move-<n>`, folders only.
_LEGACY_STAGE = re.compile(r"^\.sai-move-\d+$")
#: The staging name a journaled batch uses: `.sai-move-<8 hex token>-<n>`.
_TOKEN_STAGE = re.compile(r"^\.sai-move-[0-9a-f]{8}-\d+$")
#: The marker a staged folder carries while its batch is open; it holds the row's staging name.
_MARK = ".sai-batch"
#: Where a move that cannot finish leaves what it carried, under the original names.
_INTERRUPTED = "搬移中斷"
#: The ledger's own temporary file, `archive.<pid>.tmp`, whatever process wrote it.
_LEDGER_TMP = re.compile(r"^archive\.\d+\.tmp$")
#: Read from a damaged ledger's text: the chosen path and each journal row's staging name and source.
_PATH_TEXT = re.compile(r'"path"\s*:\s*("(?:[^"\\]|\\.)*")')
_ROW_TEXT = re.compile(r'"tmp"\s*:\s*"(\.sai-move-[0-9a-f]{8}-\d+)"(?:\s*,\s*"src"\s*:\s*("(?:[^"\\]|\\.)*"))?')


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
        items = [{"path": path, "state": "moved"} for path in dict.fromkeys(state["interrupted"]) if Path(path).exists()]
        items += [{"path": tmp, "state": _orphan_state(Path(tmp))} for tmp in sorted(state["orphans"])]
        if state["moving"]:
            # A stopped batch: its rows stay journaled; the stop message points here.
            root = _root_of(state)
            items += [{"path": str(root / row["tmp"]), "state": "stopped"} for row in state["moving"]["rows"]
                      if row["state"] != "placed"]
        error = str(state.get("last_error") or "")
        for kind, text in (
                ("moved", f"個項目移到「{_INTERRUPTED}」資料夾，名稱不變。看過後可以自行搬走或刪除"),
                ("waiting", f"個搬到一半的項目還在等待：資料夾找不到或無法移動。資料夾回來後，Sai 會把它們移到「{_INTERRUPTED}」；"
                            "不再需要時可以按「知道了」"),
                ("missing", "個搬到一半的項目找不到了，可能已被移走。確認後可以按「知道了」")):
            found = [item["path"] for item in items if item["state"] == kind]
            if found:
                lead = f"找不到：{found[0]}。" if kind == "missing" else f"（{found[0]}）"
                error = f"{error} 上次搬移沒有完成：{len(found)} {text}。{lead}".strip()
        needs_path = bool(state.get("needs_path"))
        return {
            "enabled": bool(state.get("enabled")),
            # No folder is shown while the person must choose one, so the default never looks like their choice.
            "path": "" if needs_path else stored or default,
            "default_path": default,
            "path_is_default": not stored and not needs_path,
            "needs_path": needs_path,
            "interrupted": items,
            "last_error": error,
            "modified": [str(row.get("rel") or "") for row in held if row.get("reason") == "modified" and row.get("rel")],
            "blocked": [str(row.get("rel") or "") for row in held if row.get("reason") == "occupied" and row.get("rel")],
        }

    def update(self, *, enabled: Optional[bool] = None, path: Optional[str] = None,
               dismiss_interrupted: Iterable[str] = ()) -> dict[str, Any]:
        with self._lock:
            state = self._load()
            old_root = _root_of(state)
            dismiss = [str(item) for item in dismiss_interrupted]
            known = set(state["orphans"]) | set(state["interrupted"])
            if any(not item or not Path(item).is_absolute() or item not in known for item in dismiss):
                raise ValueError("dismiss_interrupted")
            for item in dismiss:
                # The person's own decision is the only other way a waiting row leaves the record.
                state["orphans"].pop(item, None)
                state["interrupted"] = [p for p in state["interrupted"] if p != item]
            if path is not None:
                cleaned = _clean_root(path)
                # A blank path means "the default", which is not a choice while the folder must be chosen again.
                if cleaned or not state.get("needs_path"):
                    state["path"] = cleaned
                    state["needs_path"] = False
            if enabled is not None:
                state["enabled"] = bool(enabled)
            if state["enabled"] and state.get("needs_path"):
                state["enabled"] = False
                state["last_error"] = "檔案庫紀錄損壞，看不出原本的匯出資料夾。請重新選擇匯出資料夾。"
            if state["moving"] and (not state["enabled"] or _root_of(state) != old_root):
                # The person's way out of a batch that cannot finish: what it staged becomes visible.
                _abandon(state, old_root)
            self._save(state)
            if state["orphans"]:
                errors: list[str] = []
                _uncover(state, errors)
                if errors:
                    state["last_error"] = errors[0]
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
        for leftover in self.ledger_path.parent.glob("archive.*.tmp"):
            if _LEDGER_TMP.match(leftover.name) and leftover.is_file():
                try:
                    leftover.unlink()  # a save that crashed before its replace, under any process id
                except OSError:
                    pass
        state = self._load()
        uncover_errors: list[str] = []
        if state["orphans"]:
            # Staged items from an abandoned batch, wherever their root is; also while export is off.
            _claim(state, _root_of(state))
            _uncover(state, uncover_errors)
            if not state.get("enabled") and uncover_errors:
                state["last_error"] = uncover_errors[0]
            self._save(state)
        if not state.get("enabled"):
            return
        root = _root_of(state)
        if not root.exists() and not root.is_symlink() and (
                state["moving"] or any(p == root or p in root.parents or root in p.parents for p in _protected(state))):
            # A new empty folder here would read as "the move finished" and lose the staged items.
            state["last_error"] = (f"找不到匯出資料夾 {root}。上次搬移還沒完成，Sai 不會重新建立這個資料夾。"
                                   "請把資料夾放回原處，或選擇另一個資料夾。")
            self._save(state)
            return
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
        errors: list[str] = list(uncover_errors)

        def save() -> None:
            # Journal and ledger paths live in one file and are written together.
            state["entries"] = ledger
            self._save(state)

        try:
            self._sync_steps(root, root_units, planned, state, ledger, held, errors, save)
        except OSError as exc:
            errors.append(str(exc))
        state["entries"] = ledger
        state["held"] = held
        state["interrupted"] = [path for path in state["interrupted"] if Path(path).exists()]
        state["last_error"] =(errors[0] if len(errors) == 1 else f"共 {len(errors)} 個問題，第一個：{errors[0]}") if errors else ""
        self._save(state)

    @staticmethod
    def _sync_steps(root: Path, root_units: int, planned: dict[str, tuple[str, bytes]], state: dict[str, Any],
                    ledger: dict[str, dict[str, str]], held: list[dict[str, str]], errors: list[str],
                    save: Callable[[], None]) -> None:
        sai_paths = {entry["rel"] for entry in ledger.values()} | {rel for rel, _data in planned.values()}
        _remove_temp_files(root, sai_paths)
        journaled = {row["tmp"] for row in state["moving"].get("rows", [])}
        for path in root.iterdir():
            if path.is_symlink() or str(path) in state["orphans"] or path.name in journaled:
                continue
            # Sai's own staging names with no row (the old layout, or a row the person dismissed): make them visible.
            if (_LEGACY_STAGE.match(path.name) and path.is_dir()) or _TOKEN_STAGE.match(path.name):
                state["orphans"][str(path)] = ""
        if state["orphans"]:
            _uncover(state, errors)
            save()
        if state["moving"] and not _run_batch(root, state, ledger, save, errors):
            _mark_all_edited(root, ledger, held)
            return
        protected = _protected(state)
        _delete_withdrawn(root, ledger, planned, held, errors)
        for moves in (lambda: _folder_moves(root, ledger, planned), lambda: _file_moves(root, ledger, planned, root_units)):
            found = moves()
            if found:
                state["moving"] = _new_batch(found, ledger)
                state["moving"]["root_id"] = _dir_id(root)
                save()
                if not _run_batch(root, state, ledger, save, errors):
                    _mark_all_edited(root, ledger, held)
                    return
        for source_id, (rel, data) in planned.items():
            if not fits(root_units, rel):
                errors.append(f"路徑太長，沒有寫出：{rel}。請選一個較短的匯出資料夾路徑。")
                _mark_if_edited(root, source_id, ledger, held)
                continue
            try:
                _place(root, source_id, rel, data, ledger, held, protected)
            except UnsafePath:
                errors.append("路徑不能離開檔案庫根目錄")
            except OSError as exc:
                errors.append(str(exc))
                _mark_if_edited(root, source_id, ledger, held)
        _drop_empty_dirs(root, sai_paths)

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
            return _fresh()
        text = ""
        try:
            text = path.read_bytes().decode("utf-8", errors="replace")
            raw = json.loads(text)
        except (OSError, ValueError):
            log.warning("archive ledger unreadable: %s", path)
            return _damaged(path, text)
        # A ledger with a journal Sai cannot read is damaged too: dropping the journal would strand staged files.
        if (not isinstance(raw, dict) or raw.get("v") != VERSION
                or (raw.get("moving") and not _journal(raw.get("moving")))):
            log.warning("archive ledger unreadable: %s", path)
            return _damaged(path, text)
        raw.setdefault("enabled", False)
        raw.setdefault("path", "")
        raw.setdefault("last_error", "")
        raw.setdefault("entries", {})
        raw.setdefault("held", [])
        raw["needs_path"] = bool(raw.get("needs_path"))
        # Added with no version change: an older ledger has no move journal and loads as empty.
        raw["moving"] = _journal(raw.get("moving"))
        orphans = raw.get("orphans")
        raw["orphans"] = {str(k): str(v) for k, v in orphans.items()} if isinstance(orphans, dict) else {}
        interrupted = raw.get("interrupted")
        raw["interrupted"] = [str(p) for p in interrupted] if isinstance(interrupted, list) else []
        return raw

    def _save(self, state: dict[str, Any]) -> None:
        path = self.ledger_path
        path.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(
            {"v": VERSION, "enabled": bool(state.get("enabled")), "path": str(state.get("path") or ""),
             "needs_path": bool(state.get("needs_path")),
             "last_error": str(state.get("last_error") or ""), "entries": state.get("entries") or {},
             "held": state.get("held") or [], "moving": state.get("moving") or {},
             "orphans": state.get("orphans") or {}, "interrupted": state.get("interrupted") or []},
            ensure_ascii=False,
        )
        _replace_durably(path.with_suffix(f".{os.getpid()}.tmp"), text.encode("utf-8"), path)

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


def _fresh() -> dict[str, Any]:
    return {"v": VERSION, "enabled": False, "path": "", "needs_path": False, "last_error": "", "entries": {},
            "held": [], "moving": {}, "orphans": {}, "interrupted": []}


def _damaged(path: Path, text: str) -> dict[str, Any]:
    """An empty, disabled ledger that keeps what the damaged text still shows: the chosen folder and the
    staging names of an unfinished move. Without a readable folder the person must choose one again."""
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
    root = _root_of(state)
    for tmp, src in _ROW_TEXT.findall(text):
        try:
            source = json.loads(src) if src else ""
        except ValueError:
            source = ""
        state["orphans"][str(root / tmp)] = source if isinstance(source, str) else ""
    return state


def _keep_damaged(path: Path) -> str:
    """Copy an unreadable ledger aside before anything can replace it, and say so in Settings."""
    try:
        copy = path.with_name(f"archive.damaged-{path.stat().st_mtime_ns}.json")
        if not copy.exists():
            shutil.copyfile(path, copy)
    except OSError:
        return "檔案庫紀錄無法讀取，匯出已停止，也沒能留下副本。請先備份 archive.json 再重新開啟匯出。"
    return f"檔案庫紀錄無法讀取，匯出已停止。損壞的紀錄另存為 {copy.name}；重新開啟匯出會從空的紀錄開始，不刪除也不覆蓋資料夾裡的檔案。"


def _journal(raw: Any) -> dict[str, Any]:
    keys = {"tmp", "src", "dst", "state", "entries"}
    if (isinstance(raw, dict) and raw.get("direction") in ("forward", "back") and isinstance(raw.get("rows"), list)
            and all(isinstance(row, dict) and keys <= row.keys() and isinstance(row["entries"], dict)
                    and row["state"] in ("planned", "staged", "placed") for row in raw["rows"])):
        return raw
    return {}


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
           held: list[dict[str, str]], protected: Iterable[Path] = ()) -> None:
    """Write or check one file at its planned path. Moving a file Sai wrote is the move batch's job."""
    dest = contained(root, rel)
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
        _make_dir(dest.parent, protected)
        _write(dest, data)
        ledger[source_id] = {"rel": rel, "sha256": digest}
        return
    if previous and _sai_file(root, previous["rel"]) is not None:
        # The move batch did not move it (it failed or was rolled back): leave it where the ledger says.
        if dest.exists():
            held.append({"source_id": source_id, "rel": rel, "reason": "occupied"})
        _mark_if_edited(root, source_id, ledger, held)
        return
    if dest.exists():
        if dest.is_file() and not dest.is_symlink() and _sha_file(dest) == digest:
            ledger[source_id] = {"rel": rel, "sha256": digest}
            return
        held.append({"source_id": source_id, "rel": rel, "reason": "occupied"})
        return
    _make_dir(dest.parent, protected)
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
        held.append({"source_id": source_id, "rel": entry["rel"], "reason": "modified"})


def _mark_all_edited(root: Path, ledger: dict[str, dict[str, str]], held: list[dict[str, str]]) -> None:
    for source_id in sorted(ledger):
        _mark_if_edited(root, source_id, ledger, held)


def _replace_durably(tmp: Path, data: bytes, dest: Path) -> None:
    """Write `tmp`, force it to disk, then replace `dest`, so a crash leaves the old or the new bytes."""
    with tmp.open("wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, dest)


def _write(dest: Path, data: bytes) -> None:
    _replace_durably(dest.with_name(dest.name + _WRITING), data, dest)


def _remove_temp_files(root: Path, rels: Iterable[str]) -> None:
    """Delete half-written files a crash left inside `_write`: only `<path>.sai-tmp` for a path Sai
    tracks or plans, never another file that happens to end the same way."""
    for rel in rels:
        try:
            path = contained(root, rel + _WRITING)
        except UnsafePath:
            continue
        if path.is_file() and not path.is_symlink():
            try:
                path.unlink()
            except OSError:
                pass


def _free_name(folder: Path, name: str) -> Path:
    stem, ext = os.path.splitext(name)
    candidate, number = folder / name, 2
    while candidate.exists() or candidate.is_symlink():
        candidate = folder / f"{stem} ({number}){ext}"
        number += 1
    return candidate


def _uncover(state: dict[str, Any], errors: list[str]) -> None:
    """Move each staged item in `state["orphans"]` (absolute staging path -> its source, or "") into a
    visible 搬移中斷 folder beside it, under its source's last name, and list it in `interrupted`.

    A row leaves the record only here, after Sai moved its item (the caller saves next), or when the
    person dismisses it. A row whose root is unreachable, whose move fails, or whose staging name is
    gone stays and is listed; it is tried again on every sync and settings change."""
    for tmp, src in sorted(state["orphans"].items()):
        path = Path(tmp)
        if not path.parent.is_dir() or path.is_symlink() or not path.exists():
            continue
        folder = path.parent / _INTERRUPTED
        if folder.exists() and (folder.is_symlink() or not folder.is_dir()):
            folder = _free_name(path.parent, _INTERRUPTED)
        dest = _free_name(folder, PurePosixPath(src).name if src else path.name.lstrip("."))
        _unstamp(path, {"tmp": path.name})
        try:
            folder.mkdir(exist_ok=True)
            path.rename(dest)
        except OSError:
            log.warning("archive export: could not uncover %s", path, exc_info=True)
            errors.append(f"上次沒有完成的搬移，有項目沒能移到「{_INTERRUPTED}」（{path.parent}）。"
                          "Sai 會在下次同步或重新開啟匯出時再試。")
            continue
        state["orphans"].pop(tmp)
        if str(dest) not in state["interrupted"]:
            state["interrupted"].append(str(dest))


def _abandon(state: dict[str, Any], root: Path) -> None:
    """End a pending batch as the person asked: every row whose item may still be staged becomes a waiting row.

    A row is left out only on evidence: it was placed, or this folder holds the batch (a staging name
    is here) and the row never staged, or its target holds its marker or hash (placed, not yet written)."""
    rows = state["moving"]["rows"]
    here = root.is_dir() and _same_root(state["moving"], root)
    evidenced = here and any((root / row["tmp"]).exists() for row in rows)
    for row in rows:
        tmp = root / row["tmp"]
        if row["state"] == "placed":
            pass
        elif tmp.exists() or tmp.is_symlink():
            state["orphans"][str(tmp)] = row["src"]
        elif evidenced and (row["state"] == "planned" or _holds_safely(root, row["dst"], row)):
            pass
        else:
            state["orphans"][str(tmp)] = row["src"]
        if here:
            for rel in (row["dst"], row["src"]):
                try:
                    _unstamp(contained(root, rel), row)
                except UnsafePath:
                    pass
    state["moving"] = {}


def _holds_safely(root: Path, rel: str, row: dict[str, Any]) -> bool:
    try:
        return _holds(contained(root, rel), row)
    except UnsafePath:
        return False


def _dir_id(path: Path) -> Optional[list[int]]:
    """The folder's identity (volume and file id), which a rename keeps and a new folder does not share."""
    try:
        info = os.stat(path)
    except OSError:
        return None
    return [info.st_dev, info.st_ino] if info.st_ino else None


def _same_root(batch: dict[str, Any], root: Path) -> bool:
    """False when the journal names a root folder and the folder at `root` now is provably another one.
    True proves nothing: an unknown or reused identity passes, so `_run_batch` needs its own evidence."""
    recorded = batch.get("root_id")
    current = _dir_id(root)
    return not recorded or current is None or list(recorded) == current


def _orphan_state(path: Path) -> str:
    """`waiting`: its folder is unreachable or the item is still there; `missing`: the folder is there, the item is not."""
    if not path.parent.is_dir() or path.exists() or path.is_symlink():
        return "waiting"
    return "missing"


def _claim(state: dict[str, Any], root: Path) -> None:
    """A staging name of a waiting row found at the current root (the person chose the moved folder) is that row."""
    if not state["orphans"] or not root.is_dir():
        return
    names = {path.name for path in root.iterdir() if _TOKEN_STAGE.match(path.name)}
    for tmp in list(state["orphans"]):
        path = Path(tmp)
        here = root / path.name
        if path.name in names and path != here and not path.exists() and str(here) not in state["orphans"]:
            state["orphans"][str(here)] = state["orphans"].pop(tmp)


def _protected(state: dict[str, Any]) -> list[Path]:
    """Folders of waiting rows that are missing now. Sai never creates them: a new empty one would hide the move."""
    return [Path(tmp).parent for tmp in state["orphans"] if not Path(tmp).parent.exists()]


def _make_dir(folder: Path, protected: Iterable[Path]) -> None:
    for missing in protected:
        if (missing == folder or missing in folder.parents) and not missing.exists():
            raise OSError(f"沒有寫入 {folder}：這會重新建立上次搬移還在等待的資料夾 {missing}。"
                          "請把那個資料夾放回原處，或按「知道了」後再試。")
    folder.mkdir(parents=True, exist_ok=True)


def _folder_moves(root: Path, ledger: dict[str, dict[str, str]], planned: dict[str, tuple[str, bytes]]) -> list[tuple[str, str]]:
    """Whole folders to rename: every Sai file under the source goes to one new folder with the same tail."""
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
    return _feasible(root, moves, folders=True)


def _file_moves(root: Path, ledger: dict[str, dict[str, str]], planned: dict[str, tuple[str, bytes]],
                root_units: int) -> list[tuple[str, str]]:
    moves = [(ledger[sid]["rel"], planned[sid][0]) for sid in sorted(ledger)
             if sid in planned and ledger[sid]["rel"] != planned[sid][0] and fits(root_units, planned[sid][0])]
    return _feasible(root, moves, folders=False)


def _nested(a: str, b: str) -> bool:
    return a.startswith(b + "/") or b.startswith(a + "/")


def _feasible(root: Path, moves: list[tuple[str, str]], *, folders: bool) -> list[tuple[str, str]]:
    """Moves one batch can carry out. Sources exist; a target is free or is another move's source;
    no two moves share a target; no move's paths nest inside another move's paths (a nested move is
    left to the per-file pass)."""
    srcs = {src.lower() for src, _dst in moves}
    targets = [dst.lower() for _src, dst in moves]
    kept: list[tuple[str, str]] = []
    for src, dst in moves:
        if targets.count(dst.lower()) > 1:
            continue
        if folders and any(_nested(x.lower(), y.lower()) for o_src, o_dst in moves if (o_src, o_dst) != (src, dst)
                           for x in (src, dst) for y in (o_src, o_dst)):
            continue
        try:
            src_path, dst_path = contained(root, src), contained(root, dst)
        except UnsafePath:
            continue
        if src_path.is_symlink() or not (src_path.is_dir() if folders else src_path.is_file()):
            continue
        if dst_path.exists() and dst.lower() not in srcs:
            continue
        kept.append((src, dst))
    # A target freed by a dropped move is no longer free.
    while True:
        live = {src.lower() for src, _dst in kept}
        trimmed = [(src, dst) for src, dst in kept if not contained(root, dst).exists() or dst.lower() in live]
        if len(trimmed) == len(kept):
            return kept
        kept = trimmed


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


def _new_batch(moves: list[tuple[str, str]], ledger: dict[str, dict[str, str]]) -> dict[str, Any]:
    """The journal for one set of moves. Each row names its own staging folder and the ledger paths
    it changes, so placing a row and moving its ledger paths are one ledger write."""
    token = uuid.uuid4().hex[:8]
    rows = []
    for index, (src, dst) in enumerate(moves):
        lead = src + "/"
        entries = {sid: dst + entry["rel"][len(src):] for sid, entry in ledger.items()
                   if entry["rel"] == src or entry["rel"].startswith(lead)}
        rows.append({"tmp": f"{_STAGE}{token}-{index}", "src": src, "dst": dst, "state": "planned", "entries": entries})
    return {"direction": "forward", "rows": rows}


def _run_batch(root: Path, state: dict[str, Any], ledger: dict[str, dict[str, str]], save: Callable[[], None],
               errors: list[str]) -> bool:
    """Carry the journaled batch in `state["moving"]` to its end and clear it.

    Forward: stage every source (planned -> staged), then place every staged item at its target
    (staged -> placed, with its ledger paths in the same write). Staging stamps the item with evidence
    Sai wrote itself: a `.sai-batch` marker holding the row's staging name inside a folder, or the
    hash of a file. A rename that fails while staging turns the batch back.

    Recovery fails closed. A planned row whose staging name exists was staged. A staged row whose
    staging name is gone counts as placed (or returned, going back) only when its target (or source)
    holds that row's evidence. A planned row whose source is gone turns the batch back only when this
    folder shows that it holds the batch (some staging name is here); otherwise the folder may be
    another one at the same path. The folder identity recorded with the batch is one more check, never
    the only one. Anything unproven stops the batch: nothing more is renamed, the journal stays, status
    lists its staged rows, and turning export off or choosing another folder keeps every row the
    evidence cannot clear. Returns False when the batch stopped.
    """
    batch = state["moving"]
    rows = batch["rows"]
    forward = batch["direction"] == "forward"
    if not _same_root(batch, root):
        errors.append(f"匯出資料夾 {root} 不是上次搬移時的那個資料夾，搬移還沒完成，已停止同步。"
                      "請把原本的資料夾放回原處，或選擇另一個資料夾；搬到一半的項目會列在下面。")
        return False

    def stop(row: dict[str, Any], what: str) -> bool:
        errors.append(f"檔案庫資料夾的搬移紀錄和磁碟不一致（{row['src']} → {row['dst']}：{what}），已停止同步。"
                      f"要結束這次搬移，請關閉再開啟匯出，或選擇另一個資料夾；搬到一半的項目會列在下面，"
                      f"找得到的會移到「{_INTERRUPTED}」，名稱不變。")
        save()
        return False

    try:
        inferred = False
        for row in rows:
            tmp = root / row["tmp"]
            if row["state"] == "planned" and tmp.exists():
                _stamp(tmp, row)
                row["state"] = "staged"
                inferred = True
            elif row["state"] == "staged" and not tmp.exists():
                if not _holds(contained(root, row["dst"] if forward else row["src"]), row):
                    return stop(row, "暫存項目不見了，目標也沒有這次搬移的記號")
                row["state"] = "placed" if forward else "planned"
                if forward:
                    _apply(row, ledger)
                inferred = True
            elif row["state"] == "staged":
                _stamp(tmp, row)
        if inferred:
            save()  # write what the evidence showed before renaming anything else
        if forward:
            for row in rows:
                if row["state"] != "planned":
                    continue
                src = contained(root, row["src"])
                if not src.exists() or src.is_symlink():
                    if not any((root / other["tmp"]).exists() for other in rows):
                        return stop(row, "原位不在，也看不出這就是上次搬移的資料夾")
                    # Nothing of this row moved yet: turn the batch back; the next plan works from the disk.
                    batch["direction"] = "back"
                    save()
                    return _run_batch(root, state, ledger, save, errors)
                try:
                    src.rename(root / row["tmp"])
                except OSError as exc:
                    errors.append(str(exc))
                    batch["direction"] = "back"
                    save()
                    return _run_batch(root, state, ledger, save, errors)
                _stamp(root / row["tmp"], row)
                row["state"] = "staged"
                save()
            for row in rows:
                if row["state"] != "staged":
                    continue
                dst = contained(root, row["dst"])
                if dst.exists():
                    return stop(row, "目標已經有東西")
                try:
                    _make_dir(dst.parent, _protected(state))
                    (root / row["tmp"]).rename(dst)
                except OSError as exc:
                    errors.append(str(exc))
                    save()
                    return False
                row["state"] = "placed"
                _apply(row, ledger)
                save()
        else:
            for row in reversed(rows):
                if row["state"] == "placed":
                    return stop(row, "已放好的資料夾不能退回")
                if row["state"] != "staged":
                    continue
                src = contained(root, row["src"])
                if src.exists():
                    return stop(row, "原位已經有東西")
                try:
                    (root / row["tmp"]).rename(src)
                except OSError as exc:
                    errors.append(str(exc))
                    save()
                    return False
                row["state"] = "planned"
                save()
        for row in rows:  # the markers are only needed while the batch is open
            _unstamp(contained(root, row["dst"]), row)
            _unstamp(contained(root, row["src"]), row)
    except UnsafePath:
        errors.append("路徑不能離開檔案庫根目錄")
        save()
        return False
    state["moving"] = {}
    save()
    return True


def _stamp(item: Path, row: dict[str, Any]) -> None:
    """Mark a staged item with evidence Sai wrote: a marker inside a folder, or the hash of a file."""
    if item.is_dir() and not item.is_symlink():
        marker = item / _MARK
        if not marker.is_file() or marker.read_text(encoding="utf-8", errors="replace") != row["tmp"]:
            marker.write_text(row["tmp"], encoding="utf-8")
    elif item.is_file() and not item.is_symlink() and not row.get("sha"):
        row["sha"] = _sha_file(item)


def _holds(path: Path, row: dict[str, Any]) -> bool:
    """True only when `path` holds this row's item, shown by the evidence `_stamp` wrote."""
    if path.is_symlink():
        return False
    if row.get("sha"):
        return path.is_file() and _sha_file(path) == row["sha"]
    try:
        marker = path / _MARK
        return marker.is_file() and marker.read_text(encoding="utf-8", errors="replace") == row["tmp"]
    except OSError:
        return False


def _unstamp(path: Path, row: dict[str, Any]) -> None:
    if not row.get("sha") and _holds(path, row):
        try:
            (path / _MARK).unlink()
        except OSError:
            pass


def _apply(row: dict[str, Any], ledger: dict[str, dict[str, str]]) -> None:
    for source_id, rel in row["entries"].items():
        if source_id in ledger:
            ledger[source_id]["rel"] = rel


def _drop_empty_dirs(root: Path, rels: Iterable[str]) -> None:
    """Remove the folders of Sai's own paths (tracked before this pass, or planned) that are now empty.
    An empty folder the person made elsewhere stays."""
    folders = {"/".join(PurePosixPath(rel).parts[:index]) for rel in rels for index in range(1, len(PurePosixPath(rel).parts))}
    for folder in sorted(folders, key=lambda rel: -rel.count("/")):
        try:
            path = contained(root, folder)
        except UnsafePath:
            continue
        if path.is_dir() and not path.is_symlink():
            try:
                path.rmdir()
            except OSError:
                pass
