"""One-way copy of library originals into a folder the Owner chose.

The folder is a projection, not a store. Serial numbers are computed from the
shelf order at export time and are not saved as shelf data. The ledger next
to the shelves records only the relative path and the hash Sai wrote, so a
later pass can rename folders and can refuse to overwrite a file someone edited.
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
from typing import Any, Callable, Optional

log = logging.getLogger(__name__)

VERSION = 1
_ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = re.compile(r"^(con|prn|aux|nul|com[1-9]|lpt[1-9])$", re.IGNORECASE)
_COMPONENT = 60
_FILE = 80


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


def assign_names(wanted: list[tuple[str, str]]) -> dict[str, str]:
    """First source id keeps the file name. Later ids get `name (2)`, `name (3)`, in id order.

    Comparison is case-insensitive so a second pass on Windows does not overwrite.
    """
    used: set[str] = set()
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
        """`(source id, relative posix path, bytes)` for each visible source. The path carries the serial."""
        library = self.library
        tree = library.tree()
        groups: dict[str, list[tuple[str, str, bytes]]] = {}
        seen: set[str] = set()
        for domain_index, domain in enumerate(tree.get("domains") or [], start=1):
            domain_name = f"{domain_index:02d}_{sanitize_component(str(domain.get('domain') or ''), fallback='未命名')}"
            for item in domain.get("direct_sources") or []:
                _add_group(groups, seen, library, self.read_upload, domain_name, "", str(item.get("id") or ""))
            for topic_index, topic in enumerate(domain.get("topics") or [], start=1):
                topic_name = f"{topic_index:02d}_{sanitize_component(str(topic.get('topic') or ''), fallback='未命名')}"
                for row in library.list_sources(domain=str(domain.get("domain") or ""), topic=str(topic.get("topic") or "")):
                    _add_group(groups, seen, library, self.read_upload, domain_name, topic_name, str(row.get("id") or ""))
        planned: list[tuple[str, str, bytes]] = []
        for folder, rows in groups.items():
            names = assign_names([(source_id, filename) for source_id, filename, _data in rows])
            data_of = {source_id: data for source_id, _filename, data in rows}
            for source_id, filename in names.items():
                rel = f"{folder}/{filename}" if folder else filename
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


def _add_group(groups: dict[str, list[tuple[str, str, bytes]]], seen: set[str], library: Any, read_upload: Callable,
               domain_name: str, topic_name: str, source_id: str) -> None:
    if not source_id or source_id in seen:
        return
    seen.add(source_id)
    source = library._find_source(source_id)
    if source is None:
        return
    filename, data = _bytes_for(source, read_upload, library)
    folder = f"{domain_name}/{topic_name}" if topic_name else domain_name
    groups.setdefault(folder, []).append((source_id, filename, data))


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
