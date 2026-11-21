"""Change log: one append-only row each time the knowledge layer changes.

Not RuntimeEvent (sai/runtime/events.py): that records what a run did. This
records what changed in what the person knows, so a letter, a weekly review or
a timeline can say "what changed since X".

Fields match the planned Postgres table. Call `record_change(...)` from the
write point of a change; it never raises, so a failed log row cannot block the
write it describes.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Optional
from uuid import uuid4

from sai.jsonl_store import append_jsonl_line, read_jsonl_safe
from sai.models.secrets import scrub_secrets
from sai.paths import get_data_dir
from sai.vocabulary import DEFAULT_WORKSPACE_ID

_log = logging.getLogger(__name__)

SCHEMA_VERSION = 1

SOURCE_IMPORTED = "source_imported"
SOURCE_ACTIVATED = "source_activated"
CONCEPT_CREATED = "concept_created"
CONCEPTS_MERGED = "concepts_merged"
LIBRARY_RESTRUCTURED = "library_restructured"
SUMMARY_REVISED = "summary_revised"
DOMAIN_CREATED = "domain_created"
PERSONAL_CONTEXT_CHANGED = "personal_context_changed"
CLAIM_CHANGED = "claim_changed"
CONCEPT_ACCEPTED = "concept_accepted"
CONCEPT_REJECTED = "concept_rejected"
DOMAIN_ACCEPTED = "domain_accepted"
DOMAIN_REJECTED = "domain_rejected"

KINDS = (
    SOURCE_IMPORTED, SOURCE_ACTIVATED, CONCEPT_CREATED, CONCEPTS_MERGED,
    LIBRARY_RESTRUCTURED, SUMMARY_REVISED, DOMAIN_CREATED, PERSONAL_CONTEXT_CHANGED, CLAIM_CHANGED,
    CONCEPT_ACCEPTED, CONCEPT_REJECTED, DOMAIN_ACCEPTED, DOMAIN_REJECTED,
)

_MAX_SUMMARY = 300


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _moment(text: str, *, end_of_day: bool = False, offset_minutes: int = 0) -> datetime:
    """ISO date or datetime to an aware UTC moment. A bare date is a local day (UTC plus
    `offset_minutes`, as in sai/runtime/daily.py) and as `until` covers that whole day."""
    raw = text.strip()
    if not raw:
        raise ValueError("empty time")
    when = datetime.fromisoformat(raw[:-1] + "+00:00" if raw.endswith("Z") else raw)
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    when = when.astimezone(timezone.utc)  # raises OverflowError past the last UTC moment
    if len(raw) == 10:
        when -= timedelta(minutes=offset_minutes)
        if end_of_day:
            when += timedelta(days=1)
    return when


class ChangeLogStore:
    def __init__(self, path: Optional[Path] = None) -> None:
        self._path = path

    @property
    def path(self) -> Path:
        return self._path if self._path is not None else get_data_dir() / "changes" / "changes.jsonl"

    def append(self, row: dict[str, Any]) -> dict[str, Any]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        append_jsonl_line(self.path, json.dumps(row, ensure_ascii=False))
        return row

    def query(self, *, tenant_id: str, since: str = "", until: str = "", kind: str = "",
              offset_minutes: int = 0) -> dict[str, Any]:
        """One Workspace's rows by time, oldest first, with a count per kind. `kind` may list several, comma separated.

        `tenant_id` is the Workspace id. It has no default and an empty one raises ValueError,
        because an unscoped read would return every Workspace's rows. Raises ValueError for a
        time that is not ISO and OverflowError for one past year 9999. A row without `at` or
        `kind`, or with a time that is not ISO or past year 9999, is skipped and counted.
        """
        if not isinstance(tenant_id, str) or not tenant_id.strip():
            raise ValueError("tenant_id is required")
        lo = _moment(since, offset_minutes=offset_minutes) if since else None
        hi = _moment(until, end_of_day=True, offset_minutes=offset_minutes) if until else None
        kinds = {k.strip() for k in kind.split(",") if k.strip()}
        rows, stats = read_jsonl_safe(self.path)
        found: list[tuple[datetime, dict[str, Any]]] = []
        skipped = stats["skipped_lines"]
        for row in rows:
            try:
                at = _moment(str(row["at"]))
                if not isinstance(row["kind"], str):
                    raise ValueError("kind")
            except (KeyError, ValueError, OverflowError):
                skipped += 1
                continue
            if (row.get("tenant_id") or DEFAULT_WORKSPACE_ID) != tenant_id:  # an unstamped row is the default Workspace's
                continue
            if (lo and at < lo) or (hi and at >= hi) or (kinds and row["kind"] not in kinds):
                continue
            found.append((at, row))
        found.sort(key=lambda pair: pair[0])  # stable: same second keeps file order
        changes = [row for _, row in found]
        counts: dict[str, int] = {}
        for row in changes:
            counts[row["kind"]] = counts.get(row["kind"], 0) + 1
        return {"changes": changes, "counts": counts, "skipped_lines": skipped}


def record_change(
    kind: str,
    *,
    subject_kind: str,
    subject_id: str,
    summary: str,
    refs: Iterable[str] = (),
    tenant_id: str = DEFAULT_WORKSPACE_ID,
) -> Optional[dict[str, Any]]:
    """Append one change row. Returns the row, or None when it could not be written (logged)."""
    try:
        if kind not in KINDS:
            raise ValueError(f"unknown change kind: {kind}")
        row = {
            "id": f"chg_{uuid4().hex[:12]}",
            "tenant_id": tenant_id,
            "version": SCHEMA_VERSION,
            "at": _now(),
            "kind": kind,
            "subject_kind": subject_kind,
            "subject_id": subject_id,
            "summary": " ".join(str(summary).split())[:_MAX_SUMMARY],
            "refs": [str(r) for r in refs],
        }
        return ChangeLogStore().append(scrub_secrets(row))  # same scrub as the other stores
    except Exception:  # noqa: BLE001 — the change log must never block the write it describes
        _log.exception("change log write failed: %s %s", kind, subject_id)
        return None
