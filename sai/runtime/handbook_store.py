"""The two files of the handbooks (跨書整理), append-only, beside shelves.jsonl.

- handbook_jobs.jsonl: small rows, the latest per job id wins. A progress poll reads only this file.
- handbooks.jsonl: `step` (one model answer, stored before the next call), `handbook` (one version, the latest row
  per id wins) and `reply` (what the person answered; the latest per question wins, an empty text takes it back).

Every row carries `v` and `workspace_id`. A row of another version or another Workspace is not read.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sai.jsonl_store import append_jsonl_line, json_safe, read_jsonl_safe

ROW_VERSION = 1
JOBS, BOOKS = "handbook_jobs.jsonl", "handbooks.jsonl"

_LOCK = threading.Lock()


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def path(library: Any, name: str) -> Path:
    return Path(library.file).parent / name


def append(library: Any, name: str, row: dict[str, Any]) -> dict[str, Any]:
    stamped = {"v": ROW_VERSION, "workspace_id": library.workspace_id, "at": now(), **row}
    file = path(library, name)
    with _LOCK:
        file.parent.mkdir(parents=True, exist_ok=True)
        append_jsonl_line(file, json.dumps(json_safe(stamped), ensure_ascii=False))
    return stamped


def rows(library: Any, name: str) -> list[dict[str, Any]]:
    """shortcut: reads the whole file each time; index it like refined.jsonl when it passes some 50 MB."""
    with _LOCK:
        found = read_jsonl_safe(path(library, name))[0]
    return [r for r in found if r.get("v") == ROW_VERSION and r.get("workspace_id") == library.workspace_id]


def jobs(library: Any) -> dict[str, dict[str, Any]]:
    return {str(row["id"]): row for row in rows(library, JOBS) if row.get("id")}


def steps(library: Any, job_ids: list[str]) -> dict[str, dict[str, Any]]:
    """The stored answers of these jobs by step name; the latest wins."""
    return {str(r["step"]): r for r in rows(library, BOOKS) if r.get("type") == "step" and r.get("job_id") in job_ids}


def handbooks(library: Any) -> dict[str, dict[str, Any]]:
    return {str(row["id"]): row for row in rows(library, BOOKS) if row.get("type") == "handbook" and row.get("id")}


def replies(library: Any, key: str) -> list[dict[str, Any]]:
    """The person's answers for one target, in the order the questions were first answered."""
    latest: dict[str, dict[str, Any]] = {}
    for row in rows(library, BOOKS):
        if row.get("type") == "reply" and row.get("key") == key:
            latest[str(row["question_id"])] = row
    return [row for row in latest.values() if row.get("text")]
