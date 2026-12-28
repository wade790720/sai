"""What the stored collection files say: their status and route words, and the routes a person chose in them."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import secrets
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
    """Another program holds a collection file, or several, so the same request can succeed later."""

    def __init__(self, *files: str) -> None:
        super().__init__(503, "collection_busy", f"another program is using Sai's file {', '.join(files)}; try again")
        self.files = files

    def payload(self) -> dict[str, Any]:
        return {**super().payload(), "file": self.files[0], "files": list(self.files)}


class CollectionBroken(CollectionError):
    """The content of a collection file cannot be read. A request about it is answered like one for a missing file."""

    def __init__(self, file: str) -> None:
        super().__init__(404, "collection_not_found", "no such collection")
        self.files = (file,)


class CollectionGone(CollectionBroken):
    """The collection file is not there, so waiting does not bring it back."""


def record_of(source_id: str) -> str:
    """The name of the collection file that a stored source came with."""
    return f"{source_id.removeprefix('source.ingest.').partition('-')[0]}.json"


def _workspace_part(workspace_id: str) -> str:
    return "w" + hashlib.sha256(workspace_id.encode("utf-8")).hexdigest()[:7]


def new_collection_id(workspace_id: str) -> str:
    """The id is the file name, so it tells the Workspace of a file that nobody can read. An id from before this is
    20 hex digits, so it never has the w."""
    return f"col_{_workspace_part(workspace_id)}{secrets.token_hex(6)}"


def new_collection(
    workspace_id: str, name: str, *, created_at: str, loose_is_new: bool, consent: str | None = None
) -> dict[str, Any]:
    """`consent`: the standing consent in force now, when the import begins."""
    return {
        "id": new_collection_id(workspace_id),
        "workspace_id": workspace_id,
        "name": str(name or "")[:120],
        "created_at": created_at,
        "status": OPEN,
        "files": {},
        "items": [],
        "summary": None,
        **({"loose_is_new": True} if loose_is_new else {}),
        **({"consent": consent} if consent else {}),
    }


def instant(stamp: Any) -> datetime:
    """A stored stamp as a point in time: stamps carry the local UTC offset of the machine that
    wrote them, so their text does not sort by time. No stamp, or one that does not parse, sorts first."""
    try:
        return datetime.fromisoformat(str(stamp or "")).astimezone(timezone.utc)
    except ValueError:
        return datetime.min.replace(tzinfo=timezone.utc)


def read_state(path: Path) -> dict[str, Any]:
    """One collection file. Content that parses but is not a collection is a ValueError too."""
    match json.loads(path.read_text(encoding="utf-8")):
        case {"workspace_id": str(), "files": dict() as files, "items": list()} as state:
            if all(isinstance(entry, dict) for entry in files.values()):
                return dict(state)
    raise ValueError("not a collection")


def stored_collections(root: Path, workspace_id: str) -> Iterator[dict[str, Any]]:
    """Every collection of this Workspace that can be read."""
    for path in sorted((root / "state").glob("*.json")):
        try:
            state = read_state(path)
        except (OSError, ValueError):
            continue
        if state["workspace_id"] == workspace_id:
            yield state


def staged_sha(manifest: Path) -> str | None:
    """The SHA-256 of the original that a staged run was read from, without its collection file."""
    try:
        return Path(json.loads(manifest.read_text(encoding="utf-8"))["source"]["original_path"]).name
    except (OSError, ValueError, KeyError, TypeError):
        return None


def sha_of(item: dict[str, Any], files: dict[str, Any]) -> str | None:
    return (files.get(str(item.get("original_path") or item.get("path") or "")) or {}).get("sha")


class Choices(NamedTuple):
    """A choice belongs to the bytes: `routes` is the latest route the person chose for a SHA-256, in any collection
    of the Workspace, `held` is the SHA-256 of each stored run, and `at` is when each route was chosen."""

    routes: dict[str, str]
    held: dict[str, str]
    at: dict[str, datetime]

    def route(self, run_id: str) -> str | None:
        return self.routes.get(self.held.get(run_id, ""))


class Kept(NamedTuple):
    """What one collection file says about the person's choices and the files that are still to leave."""

    workspace_id: str
    chosen: list[tuple[datetime, bool, str]]
    held: dict[str, str]
    leaving: list[tuple[str, list[str]]]
    told: set[str]


def kept_of(state: dict[str, Any]) -> Kept:
    """`leaving` pairs the SHA-256 of each marked file with the runs that leave with it. `told` holds the bytes that
    were Personal already when this collection was read."""
    chosen: list[tuple[datetime, bool, str]] = []
    held: dict[str, str] = {}
    leaving: list[tuple[str, list[str]]] = []
    told: set[str] = set()
    marks = state.get("leaving") or {}
    for item in state.get("items") or []:
        if not isinstance(item, dict) or not (sha := sha_of(item, state.get("files") or {})):
            continue
        held.update(dict.fromkeys(_runs(item), sha))
        if item.get("kept_personal"):
            told.add(sha)
        if state.get("status") == CONFIRMED and _person_chose(item):
            chosen.append((instant(state.get("confirmed_at")), item.get("route") == PERSONAL, sha))
        if item.get("path") in marks:
            leaving.append((sha, marks[item["path"]]))
    return Kept(str(state.get("workspace_id") or ""), chosen, held, leaving, told)


def choices_in(kept: Iterable[Kept]) -> Choices:
    """Stamps hold whole seconds, and Personal wins a tie."""
    chosen: list[tuple[datetime, bool, str]] = []
    held: dict[str, str] = {}
    for one in kept:
        chosen.extend(one.chosen)
        held.update(one.held)
    chosen.sort()
    routes = {sha: PERSONAL if personal else KNOWLEDGE for _at, personal, sha in chosen}
    return Choices(routes, held, {sha: at for at, _personal, sha in chosen})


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


class Unread(NamedTuple):
    """The collection files of a Workspace that no read has got through since the start, whose documents are hidden."""

    ids: list[str]
    leaving: set[str]

    def holds(self, run: str) -> bool:
        return run.partition("-")[0] in self.ids

    def hides(self, source_id: str) -> bool:
        """Whether an unread file is all that hides this source: no file that was read says that it leaves."""
        run = source_id.removeprefix("source.ingest.")
        return self.holds(run) and run not in self.leaving


class KeptFiles:
    """What every collection file says, in memory. Each file is read once, and after that `saved` keeps it current, so
    a file another program holds loses nothing. It takes no lock: the Library asks while it holds its own."""

    def __init__(
        self, root: Path, staging_root: Callable[[], Path], on_readable: Callable[[], object] = lambda: None
    ) -> None:
        """`on_readable` is called when a file that could not be read is read. Readers call it, so it must not wait."""
        self._folder, self._staging_root, self._on_readable = root / "state", staging_root, on_readable
        self._ids: set[str] | None = None
        self._kept: dict[str, Kept] = {}
        self._saves = 0
        self._leaving: dict[str, tuple[int, frozenset[str]]] = {}
        self._warned: set[str] = set()
        self._staged: tuple[tuple[Path, int] | None, dict[str, str]] = (None, {})

    def saved(self, state: dict[str, Any]) -> None:
        self._kept[state["id"]] = kept_of(state)
        self._sign(state["id"], state["workspace_id"])
        self._saves += 1

    def _learn(self, collection_id: str, state: dict[str, Any]) -> Kept:
        one = kept_of(state)
        self._sign(collection_id, one.workspace_id)
        if self._kept.setdefault(collection_id, one) is one and collection_id in self._warned:
            self._on_readable()
        return one

    def _sign(self, collection_id: str, workspace_id: str) -> None:
        """An older id does not tell the Workspace, and a lock hides what the file says. So the name of an empty file
        beside it does: `<id>.<workspace part>`."""
        mine = self._folder / f"{collection_id}.{_workspace_part(workspace_id)}"
        if collection_id.startswith("col_w") or not workspace_id or mine.exists():
            return
        try:
            for other in self._folder.glob(f"{collection_id}.w*"):
                other.unlink(missing_ok=True)
            mine.touch()
        except OSError as exc:
            _log.warning("the Workspace of %s.json was not noted; the next read tries again (%s)", collection_id, exc)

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
                state = read_state(self._folder / f"{cid}.json")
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
            self._learn(cid, state)
        return [one for one in list(self._kept.values()) if one.workspace_id == workspace_id], unread

    def unread(self, workspace_id: str) -> Unread:
        kept, unread = self.of(workspace_id)
        return Unread(
            sorted(cid for cid in unread if not self.elsewhere(cid, workspace_id)),
            leaving_runs(kept) if unread else set(),
        )

    def held(self, workspace_id: str) -> dict[str, str]:
        """The SHA-256 of each stored run. For one that no collection file tells, because the file cannot be read, is
        gone or lacks it, the staged copy names the original."""
        found = choices_in(self.of(workspace_id)[0]).held
        staged = self._staging_root()
        untold: dict[str, list[str]] = {}
        shas = self._staged_runs(staged)
        for run in shas:
            if run not in found:
                untold.setdefault(run.partition("-")[0], []).append(run)
        for cid, runs in untold.items():
            if not self.elsewhere(cid, workspace_id):
                for run in runs:
                    shas[run] = shas[run] or staged_sha(staged / run / "manifest.json") or ""
                found |= {run: shas[run] for run in runs if shas[run]}
        return found

    def _staged_runs(self, staged: Path) -> dict[str, str]:
        """The staged runs, each with its SHA-256 once `held` has read it, else "". Each reader asks, so the folder is
        listed again only when its time says that a run came or went."""
        try:
            now = (staged, staged.stat().st_mtime_ns)
        except FileNotFoundError:
            return {}
        seen, runs = self._staged
        if seen != now:
            runs = {name: "" for name in os.listdir(staged) if name.startswith("col_")}
            self._staged = (now, runs)
        return runs

    def known(self, workspace_id: str) -> Choices:
        """The person's choices from memory. A copy that was told its bytes are Personal still says so while the file
        with that choice cannot be read."""
        kept = self.of(workspace_id)[0]
        choices = choices_in(kept)
        told = dict.fromkeys((sha for one in kept for sha in one.told), PERSONAL)
        return choices._replace(routes=told | choices.routes)

    def on_disk(self, workspace_id: str) -> tuple[list[Kept], dict[str, OSError]]:
        """What the files say now, and the error of each file that stops an import, by file name. A file that cannot
        be read counts with what memory has of it. One that another program holds before any read got through stops
        the import, because a choice in it would be missed, unless it is known to belong to another Workspace."""
        found = []
        busy: dict[str, OSError] = {}
        for path in sorted(self._folder.glob("*.json")):
            try:
                state = read_state(path)
            except FileNotFoundError:
                continue
            except (OSError, ValueError) as exc:
                if path.stem not in self._kept:
                    if isinstance(exc, OSError) and not self.elsewhere(path.stem, workspace_id):
                        busy[path.name] = exc
                    continue
                one = self._kept[path.stem]
            else:
                one = self._learn(path.stem, state)
            found.append(one)
        return [one for one in found if one.workspace_id == workspace_id], busy

    def choices(self, workspace_id: str) -> Choices:
        """The choices on disk now, or CollectionBusy with the name of every file that stops an import."""
        found, busy = self.on_disk(workspace_id)
        if busy:
            raise CollectionBusy(*busy) from next(iter(busy.values()))
        return choices_in(found)

    def elsewhere(self, collection_id: str, workspace_id: str) -> bool:
        """Whether this collection is known to belong to another Workspace: from its file, else from its id, else
        from the name `_sign` left, else from a document it staged. One with an older id that no read ever got
        through and that staged nothing could be anyone's."""
        if collection_id in self._kept:
            return self._kept[collection_id].workspace_id != workspace_id
        if collection_id.startswith("col_w"):
            return not collection_id.startswith(f"col_{_workspace_part(workspace_id)}")
        if signed := {path.suffix[1:] for path in self._folder.glob(f"{collection_id}.w*")}:
            return _workspace_part(workspace_id) not in signed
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
