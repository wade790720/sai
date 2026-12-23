"""What the stored collection files say: their status and route words, and the routes a person chose in them."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Iterable, Iterator
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, NamedTuple

_log = logging.getLogger(__name__)

OPEN, INVENTORIED, CONFIRMED = "OPEN", "INVENTORIED", "CONFIRMED"
STAGED, UNREADABLE, FIGURE, IMAGE, UNSUPPORTED = "STAGED", "UNREADABLE", "FIGURE", "IMAGE", "UNSUPPORTED"
KNOWLEDGE, PERSONAL = "knowledge", "personal"


class CollectionError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message

    def payload(self) -> dict[str, Any]:
        return {"ok": False, "error": self.code, "message": self.message}


class CollectionBusy(CollectionError):
    """Another program holds a collection file, so the same request can succeed later."""

    def __init__(self, file: str) -> None:
        super().__init__(503, "collection_busy", f"another program is using Sai's file {file}; try again")
        self.file = file

    def payload(self) -> dict[str, Any]:
        return {**super().payload(), "file": self.file}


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


class Kept(NamedTuple):
    """What one collection file says about the person's choices and the files that are still to leave."""

    workspace_id: str
    chosen: list[tuple[datetime, bool, str]]
    held: dict[str, str]
    leaving: list[tuple[str, list[str]]]


def kept_of(state: dict[str, Any]) -> Kept:
    """`leaving` pairs the SHA-256 of each marked file with the runs that leave with it."""
    chosen: list[tuple[datetime, bool, str]] = []
    held: dict[str, str] = {}
    leaving: list[tuple[str, list[str]]] = []
    marks = state.get("leaving") or {}
    for item in state.get("items") or []:
        if not isinstance(item, dict) or not (sha := sha_of(item, state.get("files") or {})):
            continue
        held.update(dict.fromkeys(_runs(item), sha))
        if state.get("status") == CONFIRMED and _person_chose(item):
            chosen.append((instant(state.get("confirmed_at")), item.get("route") == PERSONAL, sha))
        if item.get("path") in marks:
            leaving.append((sha, marks[item["path"]]))
    return Kept(str(state.get("workspace_id") or ""), chosen, held, leaving)


def choices_in(kept: Iterable[Kept]) -> Choices:
    """Stamps hold whole seconds, and Personal wins a tie."""
    chosen: list[tuple[datetime, bool, str]] = []
    held: dict[str, str] = {}
    for one in kept:
        chosen.extend(one.chosen)
        held.update(one.held)
    return Choices({sha: PERSONAL if personal else KNOWLEDGE for _at, personal, sha in sorted(chosen)}, held)


def read_leaving(root: Path, workspace_id: str) -> dict[str, dict[str, list[str]]]:
    """Per collection, the files called Personal that are not withdrawn yet, and the runs that leave with each."""
    return {s["id"]: s["leaving"] for s in stored_collections(root, workspace_id) if s.get("leaving")}


def leaving_runs(kept: list[Kept]) -> set[str]:
    """Every run that is still to leave. A file the person called Knowledge later stays with all its versions, and so
    does a version whose own bytes they called Knowledge."""
    marks = [mark for one in kept for mark in one.leaving]
    if not marks:
        return set()
    choices = choices_in(kept)
    return {
        run
        for sha, runs in marks
        if choices.routes.get(sha) == PERSONAL
        for run in runs
        if choices.route(run) != KNOWLEDGE
    }


class KeptFiles:
    """What every collection file says, in memory. Each file is read once, and after that `saved` keeps it current, so
    a file another program holds loses nothing. It takes no lock: the Library asks while it holds its own."""

    def __init__(self, root: Path, staging_root: Callable[[], Path]) -> None:
        self._folder, self._staging_root = root / "state", staging_root
        self._ids: set[str] | None = None
        self._kept: dict[str, Kept] = {}
        self._saves = 0
        self._leaving: dict[str, tuple[int, frozenset[str]]] = {}
        self._warned: set[str] = set()

    def saved(self, state: dict[str, Any]) -> None:
        self._kept[state["id"]] = kept_of(state)
        self._saves += 1

    def of(self, workspace_id: str) -> tuple[list[Kept], set[str]]:
        """What the collections of this Workspace say, and the ids of the files that no read has got through yet."""
        if self._ids is None:
            try:
                self._ids = {path.stem for path in self._folder.iterdir() if path.suffix == ".json"}
            except FileNotFoundError:
                self._ids = set()
        unread = set()
        for cid in self._ids.difference(self._kept):
            try:
                state = json.loads((self._folder / f"{cid}.json").read_text(encoding="utf-8"))
            except FileNotFoundError:
                state = {}
            except (OSError, ValueError) as exc:
                unread.add(cid)
                if cid not in self._warned:
                    self._warned.add(cid)
                    _log.warning(
                        "collection file %s.json: its documents are hidden until it can be read (%s)", cid, exc
                    )
                continue
            self._kept.setdefault(cid, kept_of(state if isinstance(state, dict) else {}))
        return [one for one in list(self._kept.values()) if one.workspace_id == workspace_id], unread

    def choices(self, workspace_id: str) -> Choices:
        """The choices on disk now. A file that cannot be read counts with what memory has of it. One that another
        program holds before any read got through is CollectionBusy, because a choice in it would be missed, unless
        it is known to belong to another Workspace."""
        found = []
        for path in sorted(self._folder.glob("*.json")):
            try:
                state = json.loads(path.read_text(encoding="utf-8"))
                one = kept_of(state if isinstance(state, dict) else {})
                self._kept.setdefault(path.stem, one)
            except FileNotFoundError:
                continue
            except (OSError, ValueError) as exc:
                if path.stem not in self._kept:
                    if isinstance(exc, OSError) and not self.elsewhere(path.stem, workspace_id):
                        raise CollectionBusy(path.name) from exc
                    continue
                one = self._kept[path.stem]
            found.append(one)
        return choices_in(one for one in found if one.workspace_id == workspace_id)

    def elsewhere(self, collection_id: str, workspace_id: str) -> bool:
        """Whether this collection is known to belong to another Workspace: from its file, else from a document it
        staged. One that was never read and staged nothing could be anyone's."""
        if collection_id in self._kept:
            return self._kept[collection_id].workspace_id != workspace_id
        for path in self._staging_root().glob(f"{collection_id}-*/manifest.json"):
            try:
                scope = json.loads(path.read_text(encoding="utf-8"))["requested_destination_scope"]
                if scope["kind"] == "workspace" and scope["id"]:
                    return bool(scope["id"] != workspace_id)
            except (OSError, ValueError, KeyError, TypeError):
                continue
        return False

    def leaving_ids(self, workspace_id: str) -> frozenset[str]:
        """Each read asks, so the answer is kept until a collection is saved. While a collection file cannot be read,
        its own runs count as leaving, and the next read tries the file again."""
        saves, known = self._saves, self._leaving.get(workspace_id, (-1, frozenset()))
        if known[0] != saves:
            kept, unread = self.of(workspace_id)
            runs = leaving_runs(kept).union(art.name for cid in unread for art in self._staging_root().glob(f"{cid}-*"))
            known = (saves, frozenset(f"source.ingest.{run}" for run in runs))
            if not unread:
                self._leaving[workspace_id] = known
        return known[1]


def personal_among(
    root: Path, workspace_id: str, choices: Choices, source_ids: set[str]
) -> Iterator[tuple[dict[str, Any], list[str]]]:
    """Each collection with files the person called Personal whose bytes one of these sources holds, and their paths."""
    shas = {choices.held.get(sid.removeprefix("source.ingest."), "") for sid in source_ids}
    shas = {sha for sha in shas if choices.routes.get(sha) == PERSONAL}
    for state in stored_collections(root, workspace_id):
        paths = [i["path"] for i in state["items"] if i.get("route") == PERSONAL and sha_of(i, state["files"]) in shas]
        if paths:
            yield state, paths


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
