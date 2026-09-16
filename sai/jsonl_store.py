"""Shared append-only JSONL read helper (MVP-001).

Used by both Runtime Event History (sai/runtime/history.py) and the
Memory Record store (sai/runtime/memory.py) — same "skip malformed lines,
never crash startup" contract, one implementation.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def read_jsonl_safe(path: Path) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Parse a JSONL file line by line. A malformed line is skipped, never raised.

    Returns (valid_dict_rows_in_file_order, stats) where stats has
    total_lines / valid_lines / skipped_lines.
    """
    rows: list[dict[str, Any]] = []
    total = 0
    skipped = 0
    if not path.exists():
        return rows, {"total_lines": 0, "valid_lines": 0, "skipped_lines": 0}
    try:
        raw = path.read_bytes()
    except Exception:  # noqa: BLE001 — unreadable file must not crash startup
        return rows, {"total_lines": 0, "valid_lines": 0, "skipped_lines": 0}

    # Decode per line, not per file (AUDIT-CORR-001 F05). Decoding the whole
    # file meant a single truncated multibyte tail — the normal shape of a
    # crash mid-append — raised UnicodeDecodeError for *everything*, so a
    # history of valid rows loaded as zero rows with zero reported errors.
    # Corruption must be partial and observable, never "there is no data".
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
        except Exception:  # noqa: BLE001 — one bad line must not stop the rest
            skipped += 1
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
