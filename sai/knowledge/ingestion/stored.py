"""What the stored collection files say: their status and route words, and the routes a person chose in them."""

from __future__ import annotations

import contextlib
import errno
import hashlib
import json
import logging
import math
import os
import secrets
import threading
import time
from collections.abc import Callable, Iterable, Iterator, Mapping
from datetime import datetime, timezone
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, NamedTuple

from sai.knowledge.independence import is_folder_key

if TYPE_CHECKING:
    from sai.knowledge.shelf_marks import ShelfMarks

_log = logging.getLogger(__name__)

OPEN, INVENTORIED, CONFIRMED = "OPEN", "INVENTORIED", "CONFIRMED"
STAGED, UNREADABLE, FIGURE, IMAGE, UNSUPPORTED = "STAGED", "UNREADABLE", "FIGURE", "IMAGE", "UNSUPPORTED"
#: Ends the mark of a Personal choice that was written again, so the Knowledge choices beside it stay lost.
AGAIN = ":personal"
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


class ShelfLogBusy(CollectionBusy, PermissionError):
    """Another program holds the shelf log, so no row was read or added."""

    def __init__(self, file: str) -> None:
        super().__init__(file)
        self.errno, self.strerror, self.filename = errno.EACCES, self.message, file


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


def read_beside_saves(path: Path, saving: threading.Lock) -> dict[str, Any]:
    """`read_state`. On Windows a read is refused in the moment in which a save, which holds `saving`, replaces the
    file. A file that another program holds is refused at once."""
    try:
        return read_state(path)
    except PermissionError:
        with saving:
            return read_state(path)


@contextlib.contextmanager
def opened(
    lock: threading.RLock, load: Callable[[str, str], dict[str, Any]], collection_id: str, workspace_id: str
) -> Iterator[dict[str, Any]]:
    """The collection to change, under the service lock. While another program holds its file for a moment, the change
    waits without the lock, so it is not lost and nothing else waits for it."""
    for wait in (0.02, 0.05, 0.1, None):
        with lock:
            try:
                state = load(collection_id, workspace_id)
            except CollectionBusy:
                if wait is None:
                    raise
            else:
                yield state
                return
        time.sleep(wait or 0)


def stored_collections(root: Path, workspace_id: str) -> Iterator[dict[str, Any]]:
    """Every collection of this Workspace that can be read."""
    for path in sorted((root / "state").glob("*.json")):
        try:
            state = read_state(path)
        except (OSError, ValueError):
            continue
        if state["workspace_id"] == workspace_id:
            yield state


def activates(item: dict[str, Any]) -> bool:
    """A staged document not yet active. A file Sai triaged as Personal is active too (ADR-134 point 10); one the
    Owner routed to Personal stays out, and an Instagram export stays Personal Context only.

    A confirmed item without `route_by` was confirmed on the card that ADR-134 removed. The card sent only the
    routes the person changed, so a proposal left as Personal was their choice too: it stays out."""
    if item["status"] != STAGED or item.get("activated"):
        return False
    if item.get("route") == KNOWLEDGE:
        return True
    return (
        item.get("route") == PERSONAL
        and item.get("route_proposed") == PERSONAL
        and (not item.get("personal_context_id") or item.get("route_by") == "sai")
        and "instagram_export" not in item.get("signals", [])
    )


def staged_metadata(art: Path) -> dict[str, Any] | None:
    import yaml

    try:
        data = yaml.safe_load((art / "staged_bundle.yaml").read_text(encoding="utf-8"))
        meta = data["sources"][0].get("metadata")
    except (OSError, ValueError, yaml.YAMLError, AttributeError, KeyError, IndexError, TypeError):
        return None
    return meta if isinstance(meta, dict) else None


def independence(meta: dict[str, Any] | None) -> tuple[Any, ...] | None:
    """AUDIT-004: the fields a reused staged folder must still agree on with this inventory."""
    if meta is None:
        return None
    figures = got if isinstance(got := meta.get("figures"), list) else []
    keys = ("independence_key", "same_bytes_as", "revision_of", "lineage", "restored_from")
    return *(meta.get(k) for k in keys), tuple(f.get("present") if isinstance(f, dict) else None for f in figures)


def inherited_key(entry: dict[str, Any]) -> str:
    """A folder key from before LIB-IDEAL-004 becomes that document's root."""
    key = str(entry.get("independence_key") or "")
    return str(entry.get("lineage") or key) if is_folder_key(key) else key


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
    of the Workspace, `held` is the SHA-256 of each stored run, `place` is where each choice stands in the shelf log
    (`Kept.place`), and `at` is its time, for one from before it had a place. `brought` is the place of the Knowledge
    choice in the collection that staged a run, for a file that came in with one."""

    routes: dict[str, str]
    held: dict[str, str]
    place: dict[str, float]
    at: dict[str, datetime]
    brought: Mapping[str, float] = MappingProxyType({})

    def route(self, run_id: str) -> str | None:
        return self.routes.get(self.held.get(run_id, ""))


class Kept(NamedTuple):
    """What one collection file says about the person's choices and the files that are still to leave."""

    workspace_id: str
    chosen: list[tuple[datetime, bool, str]]
    held: dict[str, str]
    leaving: list[tuple[str, list[str]]]
    told: set[str]
    paths: dict[str, tuple[bool, str]]
    mark: str
    places: dict[str, int]

    def place(self, personal: bool) -> float:
        """Where these choices stand in the shelf log. One from before it had a mark comes first. When the log has no
        row for the mark, nobody knows what came later: Personal then counts as the last, and Knowledge as the
        first."""
        if not self.mark:
            return 0
        if personal:
            return self.places.get(self.mark, self.places.get(self.mark + AGAIN, math.inf))
        return self.places.get(self.mark, -1)


def is_own_run(run_id: str, collection_id: str) -> bool:
    """Whether this collection staged the run. An id that names no collection is its own: only `known_as` brings in one
    of another collection, and that one names it."""
    first = run_id.partition("-")[0]
    return first == collection_id or not first.startswith("col_")


def kept_of(state: dict[str, Any]) -> Kept:
    """`leaving` pairs the SHA-256 of each marked file with the runs that leave with it. `told` holds the bytes that
    were Personal already when this collection was read. `paths` names the path of each run, and whether the run is of
    this collection: one of another collection came back with a choice of Knowledge (`known_as`)."""
    from sai.knowledge.ingestion.collection_paths import _identity_path, identity_key

    chosen: list[tuple[datetime, bool, str]] = []
    held: dict[str, str] = {}
    leaving: list[tuple[str, list[str]]] = []
    told: set[str] = set()
    paths: dict[str, tuple[bool, str]] = {}
    cid, files = str(state.get("id") or ""), state.get("files") or {}
    marks = state.get("leaving") or {}
    for item in state.get("items") or []:
        if not isinstance(item, dict) or not (sha := sha_of(item, files)):
            continue
        held.update(dict.fromkeys(_runs(item), sha))
        uploaded = str(item.get("original_path") or item.get("path") or "")
        path = identity_key(_identity_path(cid, uploaded, files.get(uploaded)))
        paths.update({run: (is_own_run(run, cid), path) for run in _runs(item)})
        if item.get("kept_personal"):
            told.add(sha)
        if state.get("status") == CONFIRMED and _person_chose(item):
            chosen.append((instant(state.get("confirmed_at")), item.get("route") == PERSONAL, sha))
        if item.get("path") in marks:
            leaving.append((sha, marks[item["path"]]))
    mark = str(state.get("confirmed_mark") or "")
    return Kept(str(state.get("workspace_id") or ""), chosen, held, leaving, told, paths, mark, {})


def choices_in(kept: Iterable[Kept]) -> Choices:
    """The latest choice by its place in the shelf log. Only the times order those from before they had a mark.
    Personal wins a tie."""
    chosen: list[tuple[float, datetime, bool, str]] = []
    held: dict[str, str] = {}
    brought: dict[str, float] = {}
    for one in kept:
        chosen.extend((one.place(personal), at, personal, sha) for at, personal, sha in one.chosen)
        held.update(one.held)
        knowledge = {sha for _at, personal, sha in one.chosen if not personal}
        brought |= {run: one.place(False) for run, (own, _path) in one.paths.items() if own and held[run] in knowledge}
    chosen.sort()
    routes = {sha: PERSONAL if personal else KNOWLEDGE for _place, _at, personal, sha in chosen}
    places = {sha: place for place, _at, _personal, sha in chosen}
    return Choices(routes, held, places, {sha: at for _place, at, _personal, sha in chosen}, brought)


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
        #: Where each mark stands in the shelf log of a Workspace (`ShelfMarks.places`).
        self.places: Callable[[str], dict[str, int]] = lambda _workspace_id: {}
        #: The shelf row of each run that left the Library of a Workspace as Personal (`called_personal`).
        self.left_as_personal: Callable[[str], dict[str, dict[str, Any]]] = lambda _workspace_id: {}
        self._ids: set[str] | None = None
        self._kept: dict[str, Kept] = {}
        self._saves = 0
        self._leaving: dict[str, tuple[int, frozenset[str]]] = {}
        self._warned: set[str] = set()
        self._staged: dict[str, str] = {}

    def saved(self, state: dict[str, Any]) -> None:
        self._kept[state["id"]] = kept_of(state)
        self._sign(state["id"], state["workspace_id"])
        self._saves += 1

    def saves(self) -> int:
        """Changes with every save of a collection, so an answer made from `paths` or `held` is known to be old."""
        return self._saves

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

    def places_now(self, workspace_id: str) -> dict[str, int]:
        """`places`, where a log that cannot be read is one without rows."""
        try:
            return self.places(workspace_id)
        except OSError as exc:
            _log.warning("the order of the choices is not known: the shelf log cannot be read (%s)", exc)
            return {}

    def _placed(self, workspace_id: str, kept: Iterable[Kept]) -> list[Kept]:
        """Those of this Workspace, with the shelf log as it is now."""
        mine = [one for one in kept if one.workspace_id == workspace_id]
        places = self.places_now(workspace_id) if any(one.mark for one in mine) else {}
        return [one._replace(places=places) for one in mine]

    def note_choice(self, state: dict[str, Any], marks: ShelfMarks, *, personal: bool) -> None:
        """Gives the choices in this collection their place, before it is saved. The marks of Personal choices that the
        shelf log does not have are written again first, so that a Knowledge choice made now comes after them.

        A Personal choice is saved without its place too, and counts as the last. A Knowledge choice would then end
        nothing, so the person hears that Sai's file is in use and sends it again (`unplaced`, `note_again`)."""
        state["confirmed_mark"] = mark = secrets.token_hex(16)
        try:
            places = marks.places()
            kept = [one._replace(places=places) for one in self.of(state["workspace_id"])[0]]
            lost = [k.mark + AGAIN for k in kept if k.place(True) == math.inf and any(chose[1] for chose in k.chosen)]
            marks.write(*lost, mark)
        except OSError as exc:
            if not personal:
                raise CollectionBusy(marks.file.name) from exc
            _log.exception("the place of a Personal choice was not written; it counts as the last one")

    def note_again(self, state: dict[str, Any], marks: ShelfMarks, *, personal: bool) -> bool:
        """`note_choice` for the same split sent again, when its place was not written. True: save the collection."""
        if state.get("confirmed_mark") in (None, *self.places_now(state["workspace_id"])):
            return False
        self.note_choice(state, marks, personal=personal)
        return True

    def unplaced(self, collection_id: str, workspace_id: str) -> bool:
        """Whether this collection holds a Knowledge choice that ends nothing, because its place was not written."""
        one = self._kept.get(collection_id)
        return bool(
            one
            and one.mark
            and any(not personal for _at, personal, _sha in one.chosen)
            and one.mark not in self.places_now(workspace_id)
        )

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
        return self._placed(workspace_id, list(self._kept.values())), unread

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

    def paths(self, workspace_id: str) -> dict[str, tuple[str, str, float]]:
        """The path that each stored run came in under, the path of the last import that brought it back after Personal,
        and the place of that import in the shelf log, 0 without one."""
        found: dict[str, tuple[str, str, float]] = {}
        for one in sorted(self.of(workspace_id)[0], key=lambda one: one.place(False)):
            for run, (own, path) in one.paths.items():
                first, now, at = found.get(run, (path, path, 0))
                found[run] = (path, now if at else path, at) if own else (first, path, one.place(False))
        return found

    def _staged_runs(self, staged: Path) -> dict[str, str]:
        """The staged runs, each with its SHA-256 once `held` has read it, else "". The folder is listed each time: two
        runs can come within one tick of its modification time."""
        try:
            names = os.listdir(staged)
        except FileNotFoundError:
            return {}
        self._staged = {name: self._staged.get(name, "") for name in names if name.startswith("col_")}
        return self._staged

    def known(self, workspace_id: str) -> Choices:
        """The person's choices from memory. A copy that was told its bytes are Personal still says so while the file
        with that choice cannot be read."""
        kept = self.of(workspace_id)[0]
        choices = choices_in(kept)
        told = dict.fromkeys((sha for one in kept for sha in one.told), PERSONAL)
        return self._with_lost(workspace_id, choices._replace(routes=told | choices.routes))

    def _with_lost(self, workspace_id: str, choices: Choices) -> Choices:
        """A Personal whose collection file is broken or gone is still told by the shelf row that took the file out."""
        left = self.left_as_personal(workspace_id)
        lost = {run: row for run, row in left.items() if run.startswith("col_") and run not in choices.held}
        held = self.held(workspace_id) if lost else {}
        routes, places, times = dict(choices.routes), dict(choices.place), dict(choices.at)
        for run, row in lost.items():
            sha, place, at = held.get(run), float(row["place"]), instant(row.get("at"))
            if sha and (places.get(sha, 0) or place, times.get(sha, at)) <= (place, at):
                routes[sha], places[sha], times[sha] = PERSONAL, place, at
        return choices._replace(routes=routes, place=places, at=times)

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
        return self._placed(workspace_id, found), busy

    def choices(self, workspace_id: str) -> Choices:
        """The choices on disk now, or CollectionBusy with the name of every file that stops an import."""
        found, busy = self.on_disk(workspace_id)
        if busy:
            raise CollectionBusy(*busy) from next(iter(busy.values()))
        return self._with_lost(workspace_id, choices_in(found))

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
            if not unread and all(one.place(True) < math.inf for one in kept):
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

    def in_use(rows: list[dict[str, Any]]) -> int:
        """Two names with one content can be one source: a choice of Knowledge brought it back (`known_as`)."""
        return len({i.get("run_id") or i["path"] for i in rows if i.get("activated")})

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
                "activated": in_use(staged),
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
        "activated": in_use(items),
        "folders": folders,
    }
