"""The store of refined documents (提煉稿): `refined.jsonl`, append-only, and an index of it in memory.

A draft row holds the whole document, so the file is megabytes long. The index keeps what the lists ask for: the draft
each source shows, its state, and where every draft stands in the file. It is built again when the size or the
modification time of the file changed. A document is read from its own line, so each caller gets its own copy.
"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sai.jsonl_store import append_jsonl_line, json_safe, read_jsonl_safe

AS_IS = "as_is"

_LOCK = threading.Lock()


@dataclass(frozen=True)
class Draft:
    """One stored result without its text. `start` and `end` are the bytes of its line."""

    start: int
    end: int
    source_id: str
    id: Any
    content_hash: Any
    pipeline: Any
    mode: Any
    status: Any
    at: Any
    error: Any
    partial: bool
    has_body: bool
    has_notes: bool


@dataclass
class Shown:
    """The draft a source shows, the newer run that failed or lost a part, and the part runs behind the draft."""

    draft: Draft
    newer_failed: dict[str, Any] | None = None
    behind: list[Draft] = field(default_factory=list)


@dataclass
class Index:
    """`touched` holds every source with a row of any kind, also one whose drafts were deleted."""

    touched: set[str] = field(default_factory=set)
    by_id: dict[str, Draft] = field(default_factory=dict)
    shown: dict[str, Shown] = field(default_factory=dict)


_INDEXES: dict[Path, tuple[tuple[int, int], Index]] = {}


def store_file(library: Any) -> Path:
    return Path(library.file).parent / "refined.jsonl"


def _rows(library: Any) -> list[dict[str, Any]]:
    with _LOCK:
        return read_jsonl_safe(store_file(library))[0]


def _append(library: Any, row: dict[str, Any]) -> None:
    path = store_file(library)
    line = json.dumps(json_safe(row), ensure_ascii=False)
    with _LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        append_jsonl_line(path, line)


def _draft(start: int, end: int, source_id: str, result: dict[str, Any]) -> Draft:
    body = result.get("body") or {}
    return Draft(
        start=start,
        end=end,
        source_id=source_id,
        id=result.get("id"),
        content_hash=result.get("content_hash"),
        pipeline=result.get("pipeline"),
        mode=result.get("mode"),
        status=result.get("status"),
        at=result.get("at"),
        error=result.get("error"),
        partial=bool(result.get("partial")),
        has_body=bool(body.get("sections") or body.get("paragraphs")),
        has_notes=(result.get("editor_notes") or {}).get("status", "empty") != "empty",
    )


def _stays(shown: Draft, newer: Draft) -> bool:
    """A run that lost a part does not replace the whole draft of the same text. An as-is draft holds no work of a
    model, so any model draft replaces it."""
    return newer.partial and not shown.partial and shown.mode != AS_IS and shown.content_hash == newer.content_hash


def _build(raw: bytes) -> Index:
    index = Index()
    drafts: list[Draft] = []
    end = 0
    for line in raw.splitlines(keepends=True):
        start, end = end, end + len(line)
        try:
            row = json.loads(line)
        except (ValueError, RecursionError):  # a torn or broken line is skipped, as in read_jsonl_safe
            continue
        if not isinstance(row, dict):
            continue
        source_id = str(row.get("source_id") or "")
        index.touched.add(source_id)
        if row.get("type") == "tombstone" and row.get("refined_id"):
            gone = row["refined_id"]
            hit = max((n for n, d in enumerate(drafts) if d.id == gone), default=-1)
            drafts = [
                d
                for n, d in enumerate(drafts)
                if d.id != gone and not (source_id and d.source_id == source_id and n < hit)
            ]
        elif row.get("type") == "result" and isinstance(row.get("result"), dict):
            drafts.append(_draft(start, end, source_id, row["result"]))
    for draft in drafts:
        index.by_id[str(draft.id)] = draft
        shown = index.shown.get(draft.source_id)
        if draft.has_body and not (shown and _stays(shown.draft, draft)):
            index.shown[draft.source_id] = Shown(draft)
        elif shown:
            shown.newer_failed = {"at": draft.at, "error": draft.error}
            if draft.has_body:
                shown.behind.append(draft)
    return index


def index_of(library: Any) -> Index:
    path = store_file(library)
    with _LOCK:
        try:
            stat = path.stat()
        except FileNotFoundError:
            return Index()
        key = (stat.st_size, stat.st_mtime_ns)
        kept = _INDEXES.get(path)
        if kept is None or kept[0] != key:
            kept = _INDEXES[path] = (key, _build(path.read_bytes()))
        return kept[1]


def read(library: Any, draft: Draft) -> dict[str, Any]:
    """The stored result itself."""
    with store_file(library).open("rb") as file:
        file.seek(draft.start)
        result: dict[str, Any] = json.loads(file.read(draft.end - draft.start))["result"]
    return result
