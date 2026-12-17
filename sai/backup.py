"""Backups of the Workspace data folder (`<SAI_ROOT>/data`).

A backup is one zip with a manifest (path, size, sha256 per file). It is taken
while the runtime may be writing, so each file is read the way its writer
works:

- JSONL is append-only: bytes after the last newline are a write in progress
  and are left out (the manifest says so). Everything before it is complete.
- JSON and YAML are rewritten whole: read until two reads agree and parse.
- SQLite files use SQLite's online backup, never a byte copy.

Backups live outside the repository (default ~/SaiBackups, or SAI_BACKUP_DIR)
so deleting or re-cloning the checkout cannot take them with it. Nothing here
writes into `data/` except `restore(..., replace_live=True)`, which refuses
while any runtime has the data open and first moves the current folder aside.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import socket
import sqlite3
import tempfile
import time
import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterable, Optional

import yaml

from sai import erase

MANIFEST = "manifest.json"
FORMAT = "sai-backup/1"
PREFIX = "sai-data-"
#: Rebuildable or throwaway folders under data/.
EXCLUDED_DIRS = frozenset({"cache", "temp", "tmp", "__pycache__"})
EXCLUDED_SUFFIXES = (".tmp", ".lock", "-journal", "-wal", "-shm")
SQLITE_SUFFIXES = (".db", ".sqlite", ".sqlite3")
DEFAULT_KEEP = 14
DEFAULT_PORTS = (8787,)


class BackupError(RuntimeError):
    pass


def default_backup_dir() -> Path:
    env = os.environ.get("SAI_BACKUP_DIR")
    return Path(env).expanduser() if env else Path.home() / "SaiBackups"


def runtime_listening(ports: Iterable[int] = DEFAULT_PORTS, host: str = "127.0.0.1") -> list[int]:
    """Ports where something accepts a connection (a running runtime)."""
    out = []
    for port in ports:
        try:
            with socket.create_connection((host, int(port)), timeout=0.3):
                out.append(int(port))
        except OSError:
            continue
    return out


def require_runtime_stopped(port: int = DEFAULT_PORTS[0]) -> None:
    """Exit before a script writes data/ while a runtime may be running on it.

    The JSONL stores are not safe for two writer processes, and the runtime keeps rows
    in memory, so a script that rewrites or appends while it runs loses rows or leaves
    the runtime serving stale state. `port` is the port of the runtime that owns the
    data the script writes."""
    if runtime_listening([port]):
        raise SystemExit(
            f"STOPPED: a process is listening on 127.0.0.1:{port}, so Sai may be running on this data. "
            f"Stop Sai first, then run this again. Nothing was written. "
            f"(If this data belongs to a Sai on another port, pass --port <that port>.)")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _included(rel: Path) -> bool:
    if any(part in EXCLUDED_DIRS for part in rel.parts[:-1]):
        return False
    return not rel.name.endswith(EXCLUDED_SUFFIXES)


def _read_jsonl(path: Path) -> tuple[bytes, int]:
    data = path.read_bytes()
    cut = data.rfind(b"\n") + 1
    return data[:cut], len(data) - cut


def _read_whole(path: Path, attempts: int = 5) -> tuple[bytes, bool]:
    """Bytes of a JSON/YAML file that parse, read twice the same; (bytes, ok)."""
    last = b""
    for _ in range(attempts):
        first = path.read_bytes()
        second = path.read_bytes()
        last = second
        if first == second:
            try:
                text = second.decode("utf-8")
                json.loads(text) if path.suffix == ".json" else yaml.safe_load(text)
                return second, True
            except (UnicodeDecodeError, ValueError, yaml.YAMLError):
                pass
        time.sleep(0.05)
    return last, False


def _read_sqlite(path: Path) -> bytes:
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "copy.db"
        src = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        dst = sqlite3.connect(copy)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        return copy.read_bytes()


@dataclass
class BackupResult:
    path: Path
    files: int
    bytes: int
    trimmed: list[str]
    unsettled: list[str]
    runtime_running: list[int]
    pruned: list[Path]


def create_backup(data_dir: Path, dest_dir: Optional[Path] = None, *, keep: int = DEFAULT_KEEP,
                  ports: Iterable[int] = DEFAULT_PORTS, now: Optional[datetime] = None) -> BackupResult:
    data_dir = Path(data_dir).resolve()
    dest_dir = Path(dest_dir or default_backup_dir()).resolve()
    if not data_dir.is_dir():
        raise BackupError(f"no data folder at {data_dir}")
    if dest_dir == data_dir or data_dir in dest_dir.parents:
        raise BackupError("the backup folder must be outside the data folder")
    dest_dir.mkdir(parents=True, exist_ok=True)
    stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
    target = dest_dir / f"{PREFIX}{stamp}.zip"
    partial = target.with_suffix(".zip.partial")
    running = runtime_listening(ports)
    entries, trimmed, unsettled, total = [], [], [], 0
    with zipfile.ZipFile(partial, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for path in sorted(p for p in data_dir.rglob("*") if p.is_file()):
            rel = path.relative_to(data_dir)
            if not _included(rel):
                continue
            name = rel.as_posix()
            note = {}
            if path.suffix == ".jsonl":
                data, dropped = _read_jsonl(path)
                if dropped:
                    trimmed.append(name)
                    note["trimmed_tail_bytes"] = dropped
            elif path.suffix in (".json", ".yaml", ".yml"):
                data, ok = _read_whole(path)
                if not ok:
                    unsettled.append(name)
                    note["unsettled"] = True
            elif path.suffix in SQLITE_SUFFIXES:
                data = _read_sqlite(path)
                note["sqlite_online_backup"] = True
            else:
                data = path.read_bytes()
            zf.writestr(f"data/{name}", data)
            entries.append({"path": name, "bytes": len(data), "sha256": _sha256(data), **note})
            total += len(data)
        manifest = {
            "format": FORMAT,
            "created_at": (now or datetime.now()).astimezone().isoformat(timespec="seconds"),
            "data_dir": str(data_dir),
            "runtime_running_on_ports": running,
            "files": entries,
            "total_bytes": total,
        }
        zf.writestr(MANIFEST, json.dumps(manifest, ensure_ascii=False, indent=2))
    partial.replace(target)
    pruned = prune(dest_dir, keep)
    return BackupResult(target, len(entries), total, trimmed, unsettled, running, pruned)


def list_backups(dest_dir: Optional[Path] = None) -> list[Path]:
    dest_dir = Path(dest_dir or default_backup_dir())
    return sorted(dest_dir.glob(f"{PREFIX}*.zip")) if dest_dir.is_dir() else []


def prune(dest_dir: Path, keep: int) -> list[Path]:
    if keep < 1:
        raise BackupError("keep must be at least 1")
    old = list_backups(dest_dir)[:-keep]
    for path in old:
        path.unlink()
    return old


def read_manifest(archive: Path) -> dict:
    with zipfile.ZipFile(archive) as zf:
        return json.loads(zf.read(MANIFEST).decode("utf-8"))


def verify_backup(archive: Path) -> list[str]:
    """Problems found; an empty list means every file matches the manifest."""
    problems = []
    try:
        with zipfile.ZipFile(archive) as zf:
            manifest = json.loads(zf.read(MANIFEST).decode("utf-8"))
            if manifest.get("format") != FORMAT:
                problems.append(f"unknown format {manifest.get('format')!r}")
            names = {n for n in zf.namelist() if n != MANIFEST}
            listed = set()
            for entry in manifest.get("files", []):
                name = f"data/{entry['path']}"
                listed.add(name)
                if name not in names:
                    problems.append(f"missing {entry['path']}")
                    continue
                if _sha256(zf.read(name)) != entry["sha256"]:
                    problems.append(f"checksum differs: {entry['path']}")
            problems += [f"not in manifest: {n}" for n in sorted(names - listed)]
    except (zipfile.BadZipFile, KeyError, ValueError, OSError) as exc:
        problems.append(f"unreadable archive: {exc}")
    return problems


def restore_backup(
    archive: Path,
    *,
    to: Optional[Path] = None,
    data_dir: Optional[Path] = None,
    replace_live: bool = False,
    ports: Iterable[int] = (),
    now: Optional[datetime] = None,
) -> Path:
    """Restore into a new folder (`to`), or, with replace_live, into `data_dir`
    after moving the current folder aside. Always verifies first."""
    problems = verify_backup(archive)
    if problems:
        raise BackupError("backup does not verify: " + "; ".join(problems[:5]))
    if not replace_live:
        if to is None:
            raise BackupError("give a target folder, or replace_live with data_dir")
        target = Path(to)
        if target.exists() and any(target.iterdir()):
            raise BackupError(f"{target} is not empty")
        return _unpack(archive, target, replace_live=False, now=now)
    if data_dir is None:
        raise BackupError("replace_live needs data_dir")
    target = Path(data_dir)
    # Held until data/ is replaced, so no Sai starts on the data being moved aside.
    with erase.starting(target):
        if live := erase.runtimes(target):
            where = ", ".join(f"127.0.0.1:{port}" for port in live)
            raise BackupError(f"Sai has this data open on {where}; stop it before replacing live data")
        # A Sai started before SAI-578 holds no runtime lock; its port is the only sign of it.
        if running := runtime_listening(ports):
            raise BackupError(f"a runtime answers on port {running}; stop it before replacing live data")
        return _unpack(archive, target, replace_live=True, now=now)


def _unpack(archive: Path, target: Path, *, replace_live: bool, now: datetime | None) -> Path:
    staging = Path(
        tempfile.mkdtemp(prefix=f"{target.name}.restoring-", dir=target.parent if target.parent.exists() else None)
    )
    try:
        with zipfile.ZipFile(archive) as zf:
            for name in zf.namelist():
                if not name.startswith("data/"):
                    continue
                rel = Path(name[len("data/") :])
                # A drive-relative name (D:x) is not absolute, yet joining it switches drives on Windows.
                if rel.is_absolute() or rel.drive or ".." in rel.parts:
                    raise BackupError(f"unsafe path in archive: {name}")
                out = staging / rel
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(zf.read(name))
        if replace_live and target.exists():
            stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
            target.rename(target.with_name(f"{target.name}.before-restore-{stamp}"))
        elif target.exists():
            target.rmdir()
        if replace_live:
            erase.cancel(target)  # else the next start deletes what was just restored
        shutil.move(str(staging), str(target))
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
    return target


def check_data(data_dir: Path) -> list[dict]:
    """Per JSONL file: lines, lines that are not JSON, and a torn tail. Read-only."""
    report = []
    for path in sorted(Path(data_dir).rglob("*.jsonl")):
        rel = path.relative_to(data_dir)
        if not _included(rel):
            continue
        data = path.read_bytes()
        lines = data.split(b"\n")
        tail = lines.pop() if lines else b""
        bad = 0
        for line in lines:
            if not line.strip():
                continue
            try:
                json.loads(line)
            except ValueError:
                bad += 1
        report.append({"path": rel.as_posix(), "lines": sum(1 for x in lines if x.strip()),
                       "not_json": bad, "torn_tail_bytes": len(tail)})
    return report


__all__ = ["BackupError", "BackupResult", "check_data", "create_backup", "default_backup_dir", "list_backups",
           "prune", "read_manifest", "restore_backup", "runtime_listening", "verify_backup"]
