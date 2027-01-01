"""The stored research runs: one row per state change, references and hashes only."""

from __future__ import annotations

import builtins
import json
import re
import threading
from collections.abc import Collection, Iterable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sai.errors import PersistenceError
from sai.jsonl_store import append_jsonl_line, read_jsonl_safe
from sai.runtime.search import PrivateText

#: Every run that a line names, also where a cut ends the id.
_NAMED = re.compile(rb'"research_run_id": "([^"]*)')
TERMINAL = frozenset({"COMPLETED", "PARTIAL", "CANCELLED", "TIMED_OUT", "FAILED"})


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _loses_a_request(line: bytes, whole: Collection[str]) -> bool:
    """Whether a line that cannot be read may hold a request that is nowhere else. Every row of a run holds its request,
    and begins with the id, so a cut row costs nothing when each run it names has a whole row. Two rows can share a line,
    and a power loss leaves zero bytes where rows were."""
    ids = [name.decode("utf-8", "replace") for name in _NAMED.findall(line)]
    return not _NAMED.match(line, 1) or b"\0" in line or not all(i in whole for i in ids)


class ResearchStore:
    """Append-only JSONL, one row per state change, last row per id wins
    (the Candidate store's discipline). References and hashes only, never
    source bodies (they live content-addressed in the Read-Now store)."""

    def __init__(self, *, persist: bool = False, persist_dir: Path | None = None) -> None:
        self._lock = threading.RLock()
        self._persist = persist
        self._dir = persist_dir
        self._by_id: dict[str, dict[str, Any]] = {}
        #: Lines of the file whose request may be nowhere else.
        self._unread = 0
        if persist:
            skipped: builtins.list[bytes] = []
            rows, _stats = read_jsonl_safe(self._file(), skipped)
            named = [row for row in rows if row.get("research_run_id") and isinstance(row["research_run_id"], str)]
            self._by_id = {row["research_run_id"]: row for row in named}
            self._unread = len(rows) - len(named) + sum(_loses_a_request(line, self._by_id) for line in skipped)

    def _file(self) -> Path:
        from sai.paths import get_data_dir

        d = self._dir if self._dir is not None else get_data_dir() / "research"
        d.mkdir(parents=True, exist_ok=True)
        return d / "runs.jsonl"

    def save(self, run: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            rid = run["research_run_id"]
            cur = self._by_id.get(rid) or {}
            if cur.get("cancellation_requested_at") and not run.get("cancellation_requested_at"):
                run["cancellation_requested_at"] = cur["cancellation_requested_at"]
            run["updated_at"] = utc_now()
            row = json.loads(json.dumps(run, ensure_ascii=False, default=str))
            if self._persist:
                try:
                    append_jsonl_line(self._file(), json.dumps(row, ensure_ascii=False))
                except OSError as exc:
                    raise PersistenceError(
                        subsystem="research_store", operation="append", path_category="research", cause=exc
                    ) from exc
            self._by_id[rid] = row
            return dict(row)

    def get(self, research_run_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._by_id.get(research_run_id)
            return json.loads(json.dumps(row)) if row else None

    def list(self, *, workspace_id: str, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            rows = [r for r in reversed(self._by_id.values()) if r.get("workspace_id") == workspace_id]
        return [json.loads(json.dumps(r)) for r in rows[:limit]]

    def requests(self, *, workspace_id: str, except_turn: str | None) -> Iterable[PrivateText]:
        """What every run in the Workspace but one turn's own keeps of its request (stored_request), not copied.
        Raises when a request may be missing from the answer: a search that goes out anyway could carry its words."""
        with self._lock:
            every = [*self._by_id.values()]
        if self._unread or not all(r.get("workspace_id") and isinstance(r["workspace_id"], str) for r in every):
            raise ValueError("a research record cannot be read")
        here = [r for r in every if r["workspace_id"] == workspace_id]
        rows = [r for r in here if except_turn is None or r.get("client_turn_id") != except_turn]
        if not all(isinstance(r.get("request"), str) for r in rows):
            raise TypeError("request is not text")
        terms = [r["request_terms"] for r in rows if "request_schema" in r or "request_terms" in r]
        # A word out of place would not be found. Sorting fails on a mix of kinds, so the first word tells the kind.
        if not all(isinstance(t, list) and t == sorted(t) and (not t or isinstance(t[0], str)) for t in terms):
            raise TypeError("request_terms is not a sorted list of words")
        return [*{r["request"] for r in rows}, *terms]

    def by_turn(self, *, workspace_id: str, client_turn_id: str) -> dict[str, Any] | None:
        rows = self.list(workspace_id=workspace_id, limit=100_000)
        return next((r for r in rows if r.get("client_turn_id") == client_turn_id), None)

    def request_cancel(self, research_run_id: str) -> dict[str, Any] | None:
        """Idempotent: the first request's timestamp stands; a terminal run is left exactly as it is."""
        with self._lock:  # the worker may finish the run at any moment; a stale row must not land after its last one
            run = self.get(research_run_id)
            if run is None or run.get("state") in TERMINAL or run.get("cancellation_requested_at"):
                return run
            run["cancellation_requested_at"] = utc_now()
            return self.save(run)

    def cancel_requested(self, research_run_id: str) -> bool:
        run = self.get(research_run_id)
        return bool(run and run.get("cancellation_requested_at"))

    def interrupt_open(self) -> builtins.list[str]:
        """After a restart nothing resumes: each unfinished run ends as FAILED with RUNTIME_RESTART."""
        closed = []
        with self._lock:
            open_rows = [dict(r) for r in self._by_id.values() if r.get("state") not in TERMINAL]
        for row in open_rows:
            if row.get("state") not in TERMINAL:
                row = dict(
                    row,
                    state="FAILED",
                    stop_reason="RUNTIME_RESTART",
                    terminal_at=utc_now(),
                    cancellation_outcome=row.get("cancellation_outcome")
                    or ("INTERRUPTED" if row.get("cancellation_requested_at") else None),
                )
                self.save(row)
                closed.append(row["research_run_id"])
        return closed
