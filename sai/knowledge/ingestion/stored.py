"""What the stored collection files say: their status and route words, and the routes a person chose in them."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, NamedTuple

OPEN, INVENTORIED, CONFIRMED = "OPEN", "INVENTORIED", "CONFIRMED"
STAGED, UNREADABLE, FIGURE, IMAGE, UNSUPPORTED = "STAGED", "UNREADABLE", "FIGURE", "IMAGE", "UNSUPPORTED"
KNOWLEDGE, PERSONAL = "knowledge", "personal"


def instant(stamp: Any) -> datetime:
    """A stored stamp as a point in time: stamps carry the local UTC offset of the machine that
    wrote them, so their text does not sort by time. No stamp, or one that does not parse, sorts first."""
    try:
        return datetime.fromisoformat(str(stamp or "")).astimezone(timezone.utc)
    except ValueError:
        return datetime.min.replace(tzinfo=timezone.utc)


def stored_collections(root: Path, workspace_id: str) -> Iterator[dict[str, Any]]:
    """Every collection of this Workspace that can be read."""
    for path in sorted((root / "state").glob("*.json")):
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(state, dict) and state.get("workspace_id") == workspace_id:
            yield state


def sha_of(item: dict[str, Any], files: dict[str, Any]) -> str | None:
    return (files.get(str(item.get("original_path") or item.get("path") or "")) or {}).get("sha")


class Choices(NamedTuple):
    """A choice belongs to the bytes: `routes` is the latest route the person chose for a SHA-256, in any collection
    of the Workspace, and `held` is the SHA-256 of each stored run."""

    routes: dict[str, str]
    held: dict[str, str]

    def route(self, run_id: str) -> str | None:
        return self.routes.get(self.held.get(run_id, ""))


def read_choices(root: Path, workspace_id: str) -> Choices:
    """Stamps hold whole seconds, and Personal wins a tie."""
    chosen: list[tuple[datetime, bool, str]] = []
    held: dict[str, str] = {}
    for state in stored_collections(root, workspace_id):
        for item in state.get("items") or []:
            if not isinstance(item, dict) or not (sha := sha_of(item, state.get("files") or {})):
                continue
            held.update(dict.fromkeys(_runs(item), sha))
            if state.get("status") == CONFIRMED and _person_chose(item):
                chosen.append((instant(state.get("confirmed_at")), item.get("route") == PERSONAL, sha))
    return Choices({sha: PERSONAL if personal else KNOWLEDGE for _at, personal, sha in sorted(chosen)}, held)


def _runs(item: dict[str, Any]) -> list[str]:
    """An item names its latest run only. A reread leaves the run before it, which holds the same bytes."""
    run = str(item.get("run_id") or "")
    first = run.partition("-r")[0]
    return [run, first, *(f"{first}-r{n}" for n in range(2, int(item.get("revision") or 1)))] if run else []


def _person_chose(item: dict[str, Any]) -> bool:
    """The card that ADR-134 removed stored no route_by: Personal there was the person's choice, and so was a
    proposal they changed."""
    if item.get("route_by"):
        return bool(item["route_by"] == "owner")
    return bool(item.get("personal_context_id")) or item.get("route") != item.get("route_proposed")


def summarize(items: list[dict[str, Any]]) -> dict[str, Any]:
    def count(rows: list[dict[str, Any]], key: str) -> dict[str, int]:
        out: dict[str, int] = {}
        for r in rows:
            out[r[key]] = out.get(r[key], 0) + 1
        return dict(sorted(out.items()))

    folders = []
    for name in sorted({i["folder"] for i in items}):
        rows = [i for i in items if i["folder"] == name]
        staged = [i for i in rows if i["status"] == STAGED]
        topics = list(
            dict.fromkeys(
                ([name] if name else [])
                + [str(i.get("title") or "").split("｜")[0].strip() for i in staged][:6]
                + [i["headings"][0] for i in staged if i.get("headings")][:6]
            )
        )
        topics = [t for t in topics if t][:10]
        folders.append(
            {
                "name": name,
                "files": len(rows),
                "readable": len(staged),
                "knowledge": sum(1 for i in staged if i.get("route") == KNOWLEDGE),
                "activated": sum(1 for i in staged if i.get("activated")),
                "unreadable": sum(1 for i in rows if i["status"] == UNREADABLE),
                "figures": sum(1 for i in rows if i["status"] == FIGURE),
                "topics": topics,
            }
        )
    problems = [i for i in items if i["status"] in (UNREADABLE, UNSUPPORTED)]
    return {
        "files": len(items),
        "readable": sum(1 for i in items if i["status"] == STAGED),
        "unreadable": count([i for i in items if i["status"] == UNREADABLE], "reason"),
        "unsupported": count([i for i in items if i["status"] == UNSUPPORTED], "reason"),
        "figures": sum(1 for i in items if i["status"] == FIGURE),
        "personal": [i["path"] for i in items if i.get("route") == PERSONAL],
        "problems": [{"path": i["path"], "reason": i["reason"]} for i in problems],
        "activated": sum(1 for i in items if i.get("activated")),
        "folders": folders,
    }
