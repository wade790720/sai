"""The order of what other files keep: a row in shelves.jsonl for each. That file only grows, so a row written later
stands lower, whatever the clock says. The other file keeps the id of the row, never its number: a log that loses a row
renumbers the ones below it."""

from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from sai.jsonl_store import append_jsonl_lines, read_jsonl_safe
from sai.knowledge.ingestion.stored import ShelfLogBusy

_log = logging.getLogger(__name__)
#: Version of a shelves.jsonl row. Rows without `v` are version 1 and still load; their
#: `domain` and `topic` are no longer read by the library.
SHELF_VERSION = 2


def read_shelf_log(file: Path) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """`read_jsonl_safe` of shelves.jsonl. ShelfLogBusy when another program holds it."""
    try:
        return read_jsonl_safe(file)
    except PermissionError as exc:
        raise ShelfLogBusy(file.name) from exc


class ShelfMarks:
    def __init__(self, file: Path, workspace_id: str) -> None:
        self.file, self._workspace_id = file, workspace_id
        self._read: tuple[Any, dict[str, int]] = (None, {})

    def places(self) -> dict[str, int]:
        """Where each mark stands now, on the scale of `place` in `Library._stored_rows`. A lost mark is not in it."""
        try:
            stat = self.file.stat()
        except FileNotFoundError:
            return {}
        key, read = (stat.st_mtime_ns, stat.st_size), self._read
        if read[0] != key:
            rows, _stats = read_shelf_log(self.file)
            read = self._read = (key, {str(row["mark"]): n for n, row in enumerate(rows, 1) if row.get("mark")})
        return read[1]

    def write(self, *marks: str) -> None:
        at = datetime.now().astimezone().isoformat(timespec="seconds")
        row = {"v": SHELF_VERSION, "workspace_id": self._workspace_id, "at": at}
        self.file.parent.mkdir(parents=True, exist_ok=True)
        append_jsonl_lines(self.file, [json.dumps({**row, "mark": mark}) for mark in marks])

    def new(self) -> str:
        """The mark of files the person adds now. The import goes on when its row cannot be written: any delete then
        counts as later (`left_out`)."""
        mark = uuid4().hex
        try:
            self.write(mark)
        except OSError:
            _log.exception("the place of an import among the choices was not written")
        return mark
