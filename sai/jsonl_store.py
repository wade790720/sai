"""Shared append-only JSONL helpers (MVP-001, CORE-APPEND-INTEGRITY-001).

`append_jsonl_line` is the one append seam for canonical JSONL stores.
"""

from __future__ import annotations

import contextlib
import glob
import json
import logging
import os
import shutil
import threading
from pathlib import Path
from typing import Any

_log = logging.getLogger(__name__)

_append_locks: dict[str, threading.Lock] = {}
_append_locks_guard = threading.Lock()


def _append_lock(path: Path) -> threading.Lock:
    key = os.path.normcase(str(Path(path).resolve()))
    with _append_locks_guard:
        lock = _append_locks.get(key)
        if lock is None:
            lock = _append_locks[key] = threading.Lock()
        return lock


def append_jsonl_line(path: Path, line: str | bytes) -> bool:
    """`append_jsonl_lines` for one record."""
    return append_jsonl_lines(path, [line])


def append_jsonl_lines(path: Path, lines: list[str | bytes]) -> bool:
    """Append JSONL records to `path` in one write (CORE-APPEND-INTEGRITY-001).

    Each line is one serialized JSON value (str or UTF-8 bytes); a trailing
    newline is optional and added when missing. Returns True when the file
    ended in a torn (unterminated) last line, which is then terminated with
    a single b"\\n" so this record cannot join it and be lost on reload.

    Guarantees:
    - Existing bytes are never rewritten; only that one b"\\n" may be added.
    - Tail check + write are atomic between threads of this process (lock per
      resolved path). The record goes to the OS in one unbuffered write call.
    - Any OSError (open, write, short write; disk full) propagates. The caller must
      not publish the record to RAM; a partial write is a torn tail that the
      next append terminates and the reader skips.
    Not guaranteed:
    - A failed write is indeterminate, not proven absent: if every byte except
      the final newline reached the OS, the next append terminates that line and
      the record loads after restart (at-least-once; callers must not rely on a
      raised append meaning "never stored").
    - No fsync: data reaches the OS, not the disk. A process crash keeps it;
      power loss may not (Owner decision F1 "no fsync" is still open).
    - Multi-process writers on one file are not supported.
    """
    data = b""
    for line in lines:
        record = line.encode("utf-8") if isinstance(line, str) else bytes(line)
        if not record.endswith(b"\n"):
            record += b"\n"
        if b"\n" in record[:-1] or b"\r" in record:
            raise ValueError("a JSONL record must be a single line")
        data += record
    repaired = False
    with _append_lock(path):
        # Unbuffered: no bytes wait in a Python buffer that a later close() could
        # still write after we already reported failure to the caller.
        with Path(path).open("ab+", buffering=0) as f:
            f.seek(0, 2)
            if f.tell():
                f.seek(-1, 2)
                if f.read(1) != b"\n":
                    data = b"\n" + data
                    repaired = True
            written = f.write(data)
            if written != len(data):
                raise OSError(f"short write: {written} of {len(data)} bytes")
    if repaired:
        _log.warning("jsonl append: terminated a torn last line in %s", Path(path).name)
    return repaired


def safe_text(value: Any) -> str:
    """The text as is when it encodes as UTF-8; otherwise every lone surrogate replaced by U+FFFD."""
    text = str(value or "")
    try:
        text.encode("utf-8")
        return text
    except UnicodeError:
        return text.encode("utf-8", "surrogatepass").decode("utf-8", "replace")


def json_safe(value: Any) -> Any:
    """A copy that encodes as UTF-8 JSON: strings fixed with safe_text, containers walked, anything else that
    JSON cannot hold written as its text."""
    if isinstance(value, str):
        return safe_text(value)
    if isinstance(value, dict):
        return {safe_text(k): json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(v) for v in value]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return safe_text(repr(value))


def read_jsonl_safe(path: Path, skipped_raw: list[bytes] | None = None) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Parse a JSONL file line by line. A malformed line is skipped, never raised.

    Returns (valid_dict_rows_in_file_order, stats) where stats has
    total_lines / valid_lines / skipped_lines. `skipped_raw` receives each skipped line. A missing file is no data; any
    other OSError propagates, so a file that could not be read never looks empty.
    Code that rewrites a file in place must hold the store's lock against readers:
    on Windows a read beside an os.replace of the same file raises.
    """
    rows: list[dict[str, Any]] = []
    total = 0
    skipped = 0
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return rows, {"total_lines": 0, "valid_lines": 0, "skipped_lines": 0}

    # Decode per line, not per file (AUDIT-CORR-001 F05): a torn multibyte tail from a crash
    # mid-append must skip one row, not load the whole history as zero rows.
    for raw_line in raw.splitlines():
        if not raw_line.strip():
            continue
        total += 1
        try:
            line = raw_line.decode("utf-8").strip()
            obj = json.loads(line)
            if not isinstance(obj, dict):
                raise ValueError("not a JSON object")
            rows.append(obj)
        except (ValueError, RecursionError):  # bad UTF-8, bad JSON, a non-object, or nesting too deep
            skipped += 1
            if skipped_raw is not None:
                skipped_raw.append(raw_line)
    return rows, {
        "total_lines": total,
        "valid_lines": len(rows),
        "skipped_lines": skipped,
    }


def read_jsonl_dir_safe(dir_path: Path, *, pattern: str = "*.jsonl") -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Read every JSONL file in a directory, sorted by filename (chronological
    for our YYYY-MM-DD.jsonl convention), concatenating rows in file order.
    """
    rows: list[dict[str, Any]] = []
    total_files = 0
    total_lines = 0
    skipped_lines = 0
    if not dir_path.exists():
        return rows, {"files_scanned": 0, "total_lines": 0, "skipped_lines": 0}
    for file_path in sorted(dir_path.glob(pattern)):
        total_files += 1
        file_rows, stats = read_jsonl_safe(file_path)
        rows.extend(file_rows)
        total_lines += stats["total_lines"]
        skipped_lines += stats["skipped_lines"]
    return rows, {
        "files_scanned": total_files,
        "total_lines": total_lines,
        "skipped_lines": skipped_lines,
    }


def keep_unreadable(path: Path) -> Path | None:
    """Copy a whole-file store that did not parse to `<name>.<mtime_ns>.unreadable`, before a save replaces it.

    The name comes from the file's modification time, so each start with the same broken file keeps one
    copy. None when no copy could be made: the caller must then not replace the file.
    """
    tmp: Path | None = None
    try:
        aside = path.with_name(f"{path.name}.{path.stat().st_mtime_ns}.unreadable")
        if not aside.exists():
            tmp = aside.with_name(aside.name + ".tmp")
            shutil.copyfile(path, tmp)
            os.replace(tmp, aside)
        return aside
    except OSError:
        _log.exception("could not keep a copy of unreadable %s", path)
        if tmp is not None:
            with contextlib.suppress(OSError):
                tmp.unlink()
        return None


def newest_unreadable(path: Path) -> Path | None:
    """The newest copy `keep_unreadable` made of this file at an earlier start, or None."""
    copies = list(path.parent.glob(f"{glob.escape(path.name)}.*.unreadable"))
    return max(copies, key=lambda p: p.stat().st_mtime_ns) if copies else None
