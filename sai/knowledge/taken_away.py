"""What the person took away: turned off, deleted, withdrew or called Personal. Every path that puts a source into use,
or sends its text to a model, asks here (ADR-138 point 7). A choice is about the original's bytes, so it holds for each
copy, and `Library.whole_document` names the versions and copies that leave together."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from functools import cached_property
from typing import Any

from sai.knowledge.auto_growth_guard import PromptChanged, _Guard
from sai.knowledge.ingestion.normalize import running_key
from sai.knowledge.ingestion.stored import KNOWLEDGE, PERSONAL, Choices, instant
from sai.knowledge.job_requests import _Counted

DELETED, OFF = "deleted", "off"
#: The Library reason of a source that left because the person called it Personal.
RECLASSIFIED = "reclassified_personal"
#: The one of a source that came back, when the person called it Knowledge again.
KNOWLEDGE_CHOSEN = "knowledge_chosen"
#: The Library reason of a Google Drive file that the person turned off in Settings when that hid it.
_OFF_IN_SETTINGS = "drive_deactivated"
#: The Library reason of the mark that Sai sets on a source that comes in off, and the one of 停用. Older rows have the
#: second one for both (`_arrivals`).
ARRIVED_OFF, TURNED_OFF = "arrived_off", "turned_off"
#: The Library reason of the mark on an older version, when a newer one took its place.
REPLACED = "replaced"
#: The Library reason of a row that gives an older PDF from Drive its SHA-256: the person ticked the file, or picked the
#: PDF again and it had not changed since the import.
_SAME_FILE = "same_file"
_PREFIX = "source.ingest."
_PDF = "application/pdf"
#: Text with fewer letters and digits than this tells no file: a scan holds nothing or a few words. A Chinese, Japanese
#: or Korean character counts as two, so it is 20 of those.
THIN_BELOW = 40


class TakenAway(RuntimeError):
    """No request leaves: the person took away one of its sources."""


def drive_file(source: Any) -> str:
    """The Google Drive id of the file this source was imported from, or "" for another kind of source."""
    envelope = (getattr(source, "metadata", None) or {}).get("source_envelope") or {}
    return str(envelope.get("external_id") or "") if envelope.get("provider") == "GOOGLE_DRIVE" else ""


def _file_name(source: Any) -> str:
    """What the versions of one file share: the id of a Google Drive file, else the first version of a file from the
    computer."""
    if name := drive_file(source):
        return name
    return str((getattr(source, "metadata", None) or {}).get("lineage") or source.id) if source is not None else ""


def _document_name(source: Any, find: Callable[[str], Any]) -> str:
    """`_file_name`, and for a copy that of the file from the computer whose bytes it has: one choice took both."""
    first = find(str(source.metadata["same_bytes_as"])) if _is_copy(source) else None
    return _file_name(source if first is None or drive_file(first) else first)


def _by_path(library: Any, files: dict[str, dict[str, Any]]) -> list[tuple[dict[str, Any], set[str]]]:
    """Files from the computer that came in under one path are one file, with these paths. A link does not always say
    so: a same-bytes copy is linked to the file with its bytes, and a version that came in while the others were
    Personal is linked to none. A file that came back with a choice of Knowledge is the one at the path of that import,
    unless it has versions, also withdrawn ones that were in the Library."""
    places, find = library.paths(library.workspace_id), library._find_source
    stored = {str(row["source_id"]) for row in library._stored_rows() if not row.get("withdrawn")}
    stored |= {sid for versions in files.values() for sid in versions}
    known = Counter(_file_name(find(sid)) for sid in stored)
    at: dict[str, dict[str, Any]] = {}
    out: dict[int, dict[str, Any]] = {}
    for name, versions in files.items():
        found = [places[run] for sid in versions if (run := sid.removeprefix(_PREFIX)) in places]
        paths = {now if len(versions) == 1 and known[name] < 2 else first for first, now, _at in found}
        joined = dict(versions)
        for one in {id(at[path]): at[path] for path in paths if path in at}.values():
            joined.update(out.pop(id(one)))
            at.update({path: joined for path, other in at.items() if other is one})
        at.update(dict.fromkeys(paths, joined))
        out[id(joined)] = joined
    return [(joined, {path for path, one in at.items() if one is joined}) for joined in out.values()]


def _is_copy(source: Any) -> bool:
    return bool((getattr(source, "metadata", None) or {}).get("same_bytes_as"))


def _versions_before(source: Any, find: Callable[[str], Any]) -> list[str]:
    """The versions that this version of a file names as the ones before it, newest first."""
    found: list[str] = []
    while (
        source is not None
        and (sid := source.metadata.get("gdrive_revision_of") or source.metadata.get("revision_of"))
        and sid not in found
    ):
        found.append(str(sid))
        source = find(sid)
    return found


def _rowless(library: Any) -> set[str]:
    """The sources in the Library whose import wrote no shelf row. Their first row, if any, came with a later action, or
    with the start that let in a file from the computer whose bytes had been Personal."""
    rows = library._stored_rows()
    marks = _arrivals(library, rows)
    first: dict[str, bool] = {}
    for n, row in enumerate(rows):
        promoted = row.get("reason") == "promote" and drive_file(library._find_source(str(row["source_id"])))
        came_in = row.get("reason") == "intake" or bool(promoted) or n in marks or bool(row.get("inherited"))
        first.setdefault(str(row["source_id"]), came_in)
    active: set[str] = library._active_ids()
    return {sid for sid, came_in in first.items() if not came_in} | (active - first.keys())


def _by_arrival(versions: list[Any], rowless: set[str]) -> list[Any]:
    """The versions of one file in the order they came in, which is that of their import rows. The time of import places
    one of the `rowless` among the others."""
    out = [source for source in versions if source.id not in rowless]
    late = [source for source in versions if source.id in rowless]
    for source in sorted(late, key=lambda one: instant(one.retrieved_at)):
        at = instant(source.retrieved_at)
        out.insert(next((n for n, one in enumerate(out) if instant(one.retrieved_at) > at), len(out)), source)
    return out


def file_versions(
    library: Any, sources: Iterable[Any], name_of: Callable[[Any], str] = _file_name, by_path: bool = False
) -> list[list[str]]:
    """The versions of each file among these sources, oldest first. A version names the one before it. One from before
    that was kept, or whose import record was lost, stands where it came in (`_by_arrival`). `by_path`: with all that
    came in under its path (`_by_path`). A copy that repeats the newest version is no version of its own."""
    files: dict[str, dict[str, Any]] = {}
    came: dict[str, int] = {}
    for source in sources:
        if name := name_of(source):
            files.setdefault(name, {})[source.id] = source
            came.setdefault(source.id, len(came))
    groups = _by_path(library, files) if by_path else [(versions, set[str]()) for versions in files.values()]
    rowless = _rowless(library) if any(len(versions) > 1 for versions, _paths in groups) else set()
    find = library._find_source
    out = []
    for versions, _paths in groups:
        ordered: dict[str, None] = {}
        for source in _by_arrival(sorted(versions.values(), key=lambda one: came[one.id]), rowless):
            sid = source.id
            ordered.update(dict.fromkeys(one for one in reversed(_versions_before(source, find)) if one in versions))
            ordered[sid] = None
        out.append(list(ordered))
    if by_path:
        _place_returned(library, out, [paths for _versions, paths in groups])
        _drop_repeats(library, out)
    return out


def _place_returned(library: Any, files: list[list[str]], paths: list[set[str]]) -> None:
    """A version that came back after Personal with an import under a path of its file is the newest one from then on:
    the file has these bytes again."""
    places = library.paths(library.workspace_id)
    back = {f"{_PREFIX}{run}": at for run, (_first, _now, at) in places.items() if at}
    moved = {sid for ids in files if len(ids) > 1 and not back.keys().isdisjoint(ids) for sid in ids}
    if not moved:
        return
    came: dict[str, float] = {}
    rows = library._stored_rows()
    for row in rows:
        came.setdefault(str(row["source_id"]), _place(row))
    # The first row of these is from later, so the time of the import places them.
    late = _rowless(library) & moved
    times = [(instant(row.get("at")), _place(row)) for row in rows] if late else []
    for sid in late:
        at = instant(library._find_source(sid).retrieved_at)
        came[sid] = max((place for time, place in times if time <= at), default=0)
    for ids, own in zip(files, paths, strict=True):
        for sid in sorted(back.keys() & set(ids), key=lambda one: back[one]):
            if len(ids) == 1 or places[sid.removeprefix(_PREFIX)][1] not in own:
                continue
            ids.remove(sid)
            before = [n for n, one in enumerate(ids, 1) if came.get(one, 0) < back[sid]]
            ids.insert(max(before, default=0), sid)


def _drop_repeats(library: Any, files: list[list[str]]) -> None:
    """Takes the last version out of each file while it is a copy of the one before it: the same file came in twice."""
    held: dict[str, str] = library.held(library.workspace_id)
    for ids in files:
        while len(ids) > 1 and _is_copy(library._find_source(ids[-1])):
            last, before = (held.get(sid.removeprefix(_PREFIX)) for sid in (ids[-1], ids[-2]))
            if last is None or last != before:
                break
            ids.pop()


def _counts_pages(number: str, first: str, turn: int) -> bool:
    """Whether a number in a line that came back `turn` times is the same as at first, or counts the pages."""
    return number == first or (max(len(number), len(first)) < 5 and int(number) == int(first) + turn)


def is_thin(text: str) -> bool:
    """Whether a PDF has too little text to tell it from another one, as a scan does. A line that comes back counts
    once, also when its numbers count the pages. Other numbers are content, so rows of amounts all count."""
    first: dict[tuple[str, int], list[str]] = {}
    times: dict[tuple[str, int], int] = {}
    size = 0
    for line in text.splitlines():
        numbers = re.findall(r"\d+", line)
        key = running_key(line), len(numbers)  # the key writes a number as "#", and a line can hold a real "#"
        turn = times[key] = times.get(key, -1) + 1
        start = first.setdefault(key, numbers)
        if turn and all(_counts_pages(one, was, turn) for one, was in zip(numbers, start, strict=True)):
            continue
        size += sum(2 if ord(char) >= 0x2E80 else 1 for char in line if char.isalnum())
    return size < THIN_BELOW


class _Originals:
    """The SHA-256 of each original. A Drive import from before it was kept has every one that a match gives: the ones
    stored when the person picked the file again, and those of the files from the computer with the same text, or that
    Drive's reader reads the same (`Library.drive_original`). The text of a scan says too little (`is_thin`), so a scan
    matches only a file of its size that reads the same, and only the stored ones once a row says that they are its own
    (`_SAME_FILE`). `personal` is this for a choice of Personal, where no dialog asks about a scan: equal text ties it
    until its own bytes are known (ADR-175)."""

    def __init__(self, library: Any, *, scans_too: bool = False) -> None:
        self._library, self._scans_too = library, scans_too
        self._held: dict[str, str] = library.held(library.workspace_id)
        self._picked: dict[str, set[str]] | None = None
        self._told: set[str] = set()
        self._same_text: dict[str, set[str]] | None = None
        self._files: dict[str, set[str]] | None = None
        self._scans: dict[str, bool] = {}
        self._documents: dict[str, set[str]] | None = None

    @cached_property
    def personal(self) -> _Originals:
        return _Originals(self._library, scans_too=True)

    def scan(self, source: Any) -> bool:
        """Whether this is a PDF from Drive whose text is too thin to tell the file by. A text that cannot be read is
        not called thin, so its hash still ties the file."""
        if source.metadata.get("gdrive_mime_type") != _PDF:
            return False
        if source.id not in self._scans:
            path = self._library._staged.file(source.id, "normalized.txt")
            try:
                self._scans[source.id] = path is not None and is_thin(path.read_text(encoding="utf-8"))
            except OSError:
                self._scans[source.id] = False
        return self._scans[source.id]

    def shas(self, source_id: str, exact: bool = False) -> set[str]:
        """`exact` leaves out the files that only match: equal text is not equal content, as with two scans."""
        run = source_id.removeprefix(_PREFIX)
        if run in self._held:
            return {self._held[run]}
        source = self._library._find_source(source_id)
        if not drive_file(source):
            return set()
        if kept := source.metadata.get("original_sha256"):
            return {str(kept)}
        if self._picked is None:
            self._picked = {}
            for row in self._library._stored_rows():
                if row.get("original_sha256"):
                    self._picked.setdefault(str(row["source_id"]), set()).add(str(row["original_sha256"]))
                    if row.get("reason") == _SAME_FILE:
                        self._told.add(str(row["source_id"]))
        picked = self._picked.get(source_id, set()).union(self._library.picked.get(source_id, ()))
        if exact or (source_id in self._told and self.scan(source)):
            return picked
        same_text = self.same_text(source) if self._scans_too or not self.scan(source) else set()
        return picked | same_text | self._read_from(source)

    def _read_from(self, source: Any) -> set[str]:
        """The SHA-256 of each file from the computer with the size of this Drive import that reads the same."""
        found: set[str] | None = self._library.drive_original(source, self._held.values())
        return found or set()

    def same_text(self, source: Any) -> set[str]:
        """The SHA-256 of each file from the computer with the text of this source."""
        if self._same_text is None:
            self._same_text = {}
            for held, sha in self._held.items():
                meta = getattr(self._library._find_source(f"{_PREFIX}{held}"), "metadata", None) or {}
                self._same_text.setdefault(str(meta.get("content_hash")), set()).add(sha)
        return self._same_text.get(str(source.metadata.get("content_hash") or ""), set())

    def sure(self, source_id: str) -> set[str]:
        """Those of `shas` that the file certainly has. An older scan from Drive has a file from the computer for
        certain only when that is the one file with its size and its text."""
        found, known = self.shas(source_id), self.shas(source_id, exact=True)
        source = self._library._find_source(source_id)
        if found == known or not self.scan(source) or len(self._read_from(source)) == 1:
            return found
        return known

    def of_file(self, source_id: str) -> set[str]:
        """The SHA-256 of every version of the Drive file that this source is a version of."""
        name = drive_file(self._library._find_source(source_id))
        if name and self._files is None:
            self._files = {}
            for ids in _file_versions(self._library, name_of=drive_file):
                shas = {sha for sid in ids for sha in self.shas(sid)}
                self._files[drive_file(self._library._find_source(ids[0]))] = shas
        return self.shas(source_id) | (self._files or {}).get(name, set())

    def of_document(self, source_id: str) -> set[str]:
        """The SHA-256 of every version of the document from the computer that this source is a version or a copy of,
        and of each other document with these bytes: a choice about that one took this source along (`_linked_ids`)."""
        find = self._library._find_source
        if self._documents is None:
            self._documents = {}
            for sid in self._library._current_map(self._library._stored_rows()):
                self._documents.setdefault(_document_name(find(sid), find), set()).update(self.shas(sid))
        name, mine = _document_name(find(source_id), find), self.shas(source_id)
        return mine.union(*(shas for one, shas in self._documents.items() if one and (one == name or shas & mine)))


def keep_original(library: Any, source_id: str, *shas: str, same: bool = False) -> None:
    """The person picked an older Drive file again and it is unchanged: keep each SHA-256 its import did not. `same`:
    the import read these bytes, not only this text. A shelf row would list a file that was never in use, so without one
    only memory has it, and the Drive ledger gives it back at the next start."""
    with library._lock:
        source = library._find_source(source_id)
        if source is None or not any(shas) or source.metadata.get("original_sha256"):
            return
        library.picked[source_id] = library.picked.get(source_id, frozenset()).union(shas)
        rows = [row for row in library._stored_rows() if row["source_id"] == source_id]
        reason = _SAME_FILE if same else "picked_again"
        kept = {row.get("original_sha256") for row in rows if row.get("reason") in (reason, _SAME_FILE)}
        for sha in sorted({*shas} - kept) if rows else ():
            library._append(source_id, by="sai", reason=reason, original_sha256=sha)


def version_before(library: Any, source_id: str) -> str | None:
    """The newest other version of this Drive file that Sai used or that the person made a choice about. It is found by
    the id of the file, so a lost import record or a pick that stopped before a choice was kept hides none."""
    source = library._find_source(source_id)
    if not drive_file(source):
        return None
    before = _versions_before(source, library._find_source)
    known = {*library._current_map(library._stored_rows()), *library._active_ids()}
    return _last_before(library, source_id, known | left_out(library, before).keys())


def _last_before(library: Any, source_id: str, known: set[str]) -> str | None:
    before = _versions_before(library._find_source(source_id), library._find_source)
    files = _file_versions(library, [*before, source_id], by_path=True)
    ids = next((ids for ids in files if source_id in ids), [source_id])
    return next((sid for sid in reversed(ids[: ids.index(source_id)]) if sid in known), None)


def _spoken_for(library: Any, source_id: str) -> str | None:
    """The version before this one that tells what the person said about their file. One that is out only because
    another file has its bytes tells nothing, so it is passed over: it got its mark on arrival, or it is Personal and
    has no shelf row. A mark taken over from an earlier version is passed over too, and that version says the same."""
    rows = library._stored_rows()
    known = {*library._current_map(rows), *library._active_ids()}
    return _last_before(library, source_id, known - _marked_on_arrival(library, rows).keys())


def _marked_on_arrival(library: Any, rows: list[dict[str, Any]]) -> dict[str, int]:
    """The sources that Sai marked as off when they came in, and that no one said anything about since, each with the
    number of that row."""
    marks, out = _arrivals(library, rows), dict[str, int]()
    for n, row in enumerate(rows):
        if n in marks:
            out[str(row["source_id"])] = n
        elif "off" in row or row.get("withdrawn"):
            out.pop(str(row["source_id"]), None)
    return out


def last_marks(rows: list[dict[str, Any]]) -> dict[str, str]:
    """The reason of the last row that turned each source off or on."""
    return {str(row["source_id"]): str(row.get("reason")) for row in rows if "off" in row}


def _arrivals(library: Any, rows: list[dict[str, Any]]) -> set[int]:
    """Which of these rows are marks that Sai set when a source came in. The reason says it. A row from before that
    reason is one when it is the first of its source and something explains it (`_came_in_off`)."""
    known: set[str] = set()
    out: set[int] = set()
    originals: _Originals | None = None
    for n, row in enumerate(rows):
        sid, reason = str(row["source_id"]), row.get("reason")
        if reason == ARRIVED_OFF:
            out.add(n)
        elif reason == TURNED_OFF and sid not in known and not row.get("copies"):
            originals = originals or _Originals(library)
            if _came_in_off(library, originals, rows, n):
                out.add(n)
        known.add(sid)
    return out


def _came_in_off(library: Any, originals: _Originals, rows: list[dict[str, Any]], n: int) -> bool:
    """Whether another version of the file, or another source with the same bytes, was off before this row. Without one
    the import row is lost and the person pressed 停用. One press wrote a row for each copy within a moment, so the rows
    just before this one explain nothing: when the clock cannot tell, the mark counts as the person's."""
    sid, start = str(rows[n]["source_id"]), n
    while start and rows[start - 1].get("reason") == TURNED_OFF and _at_once(rows[start - 1], rows[start]):
        start -= 1
    name, mine = drive_file(library._find_source(sid)), originals.shas(sid)
    return any(
        (name and drive_file(library._find_source(one)) == name) or originals.shas(one) & mine
        for one in library.off_ids(rows[:start]) - {sid}
    )


def _at_once(one: dict[str, Any], other: dict[str, Any]) -> bool:
    return abs((instant(other.get("at")) - instant(one.get("at"))).total_seconds()) < 1


def file_is_off(library: Any, source_id: str, upto: int | None = None) -> bool:
    """Whether the person turned off the file that this source is a new version of, by the shelf rows before `upto`."""
    before = _spoken_for(library, source_id)
    said = [
        row
        for row in library._stored_rows()[:upto]
        if row["source_id"] == before and row.get("by") == "owner" and ("off" in row or row.get("withdrawn"))
    ]
    return bool(said and said[-1].get("off"))


def keep_choice(library: Any, source_id: str) -> None:
    """What the person said about a Drive file goes for the version that comes in (ADR-149). When they deleted it or
    called it Personal, the version is withdrawn as well, until a later choice of Knowledge ends that. One that is
    turned off gets its own mark (`stays_off`). Bytes that are Personal because of another file keep this version out
    (`left_out`) and say nothing about the Drive file, so they write no row."""
    if not drive_file(library._find_source(source_id)) or source_id in library._active_ids():
        return
    if library._current(source_id, library._stored_rows()) is not None:
        if source_id not in left_out(library, [source_id]):
            library.restore(source_id, withdrawn_for=RECLASSIFIED, reason=KNOWLEDGE_CHOSEN)
        return
    before = _spoken_for(library, source_id)
    left = left_out(library, [source_id, before]) if before else {}
    if left.get(before or "") not in (PERSONAL, DELETED):
        return
    why = left.get(source_id) or left[before or ""]
    reason = RECLASSIFIED if why == PERSONAL else DELETED
    said = {**library._current_map(library._stored_rows()).get(before, {}), "reason": reason}
    if source_id in left or not _choice_ended(
        library.choices(library.workspace_id), _Originals(library), source_id, said
    ):
        library._append(source_id, by="owner", reason=reason, withdrawn=True, inherited=True)


def older_versions(library: Any, coming: Iterable[str]) -> set[str]:
    """Those of the withdrawn sources that come back now whose file has a newer version: they come back to the Library,
    and not to use (ADR-155)."""
    back = set(coming)
    files = newest_only(library, _file_versions(library, back, by_path=True, back=back))
    return back & {sid for ids in files for sid in ids[:-1]}


def replace_older(library: Any) -> None:
    """Of a file that the person once turned off, deleted or called Personal, only the newest version may be in use
    (ADR-149, ADR-155): each older one gets the mark of 停用."""
    with library._lock:
        rows = library._stored_rows()
        gone = {sid for sid, row in library._current_map(rows).items() if row.get("withdrawn")} | library.off_ids(rows)
        for ids in _taken_files(library):
            for sid in ids[:-1]:
                if sid not in gone:
                    library._append(sid, by="sai", reason=REPLACED, off=True)


def once_taken_away(library: Any) -> frozenset[str]:
    """The sources the person has turned off, deleted or called Personal at some time, also those in use again. A mark
    that Sai set when a source came in is none: it is there because of an earlier version, which is here itself, or
    because another file with the same bytes is off."""
    rows = library._stored_rows()
    marks = _arrivals(library, rows)
    return frozenset(
        str(row["source_id"])
        for n, row in enumerate(rows)
        if row.get("withdrawn") or (row.get("off") and n not in marks)
    )


def newest_only(library: Any, files: list[list[str]]) -> list[list[str]]:
    """Those of these files that the person once took away: only the last version of each may be in use. The newest ones
    that are off only because another file has their bytes are left out, so the version before them stays in use."""
    taken = once_taken_away(library)
    return _without_foreign_marks(library, [ids for ids in files if not taken.isdisjoint(ids)])


def _without_foreign_marks(library: Any, files: list[list[str]]) -> list[list[str]]:
    out = [list(ids) for ids in files]
    arrived = _marked_on_arrival(library, library._stored_rows()) if any(len(ids) > 1 for ids in out) else {}
    for ids in out:
        # A press on the file after that came in is about the version that was in use.
        while len(ids) > 1 and ids[-1] in arrived and not file_is_off(library, ids[-1], arrived[ids[-1]]):
            ids.pop()
    _drop_repeats(library, out)
    return out


def _file_versions(
    library: Any,
    more: Iterable[str] = (),
    name_of: Callable[[Any], str] = _file_name,
    by_path: bool = False,
    back: Iterable[str] = (),
) -> list[list[str]]:
    """`file_versions` of every version Sai knows, also one without a shelf row, and of a Drive file the withdrawn ones.
    A choice of Personal can leave an older version of a file from the computer in use, so a withdrawn one there
    replaces nothing, but for those that come `back` now."""
    rows, find = library._current_map(library._stored_rows()), library._find_source
    known = dict.fromkeys([*rows, *sorted(library._active_ids()), *more])
    gone = {sid for sid, row in rows.items() if row.get("withdrawn")} | library.withdrawn_ids(library.workspace_id)
    gone -= library.hidden_rows().keys() | set(back)
    sources = [source for sid in known if (source := find(sid)) is not None]
    return file_versions(library, [one for one in sources if one.id not in gone or drive_file(one)], name_of, by_path)


def _taken_files(library: Any) -> list[list[str]]:
    return newest_only(library, _file_versions(library, by_path=True))


def _listed_versions(library: Any) -> list[list[str]]:
    """`file_versions` of the Library, oldest first, of each file the person once took away. An unreadable collection
    file hides none of them."""
    rows, find = library._current_map(library._stored_rows()), library._find_source
    listed = [source for sid, row in rows.items() if not row.get("withdrawn") and (source := find(sid)) is not None]
    return newest_only(library, file_versions(library, listed, by_path=True))


def listed_apart(library: Any, sources: Iterable[Any]) -> list[list[str]]:
    """What the Library lists other than the links of these sources say: the versions of each Drive file that the person
    once took away, as one row, and each newest version of a file from the computer that is off only because another
    file has its bytes, as a row of its own beside the version in use. Of a file whose newest version has not the
    highest number, because one came back (`_place_returned`) or came in while others were Personal, the versions in
    their order."""
    drive: list[list[str]] = []
    computer: list[list[str]] = []
    known = list(sources)

    def number(sid: str) -> int:
        return int(library._find_source(sid).metadata.get("revision") or 1)

    for ids in file_versions(library, known):
        (drive if drive_file(library._find_source(ids[0])) else computer).append(ids)
    kept = _without_foreign_marks(library, computer)
    out = newest_only(library, drive)
    linked = {sid: ids for ids in computer for sid in ids}
    for ids in newest_only(library, file_versions(library, known, by_path=True)):
        line = linked.get(ids[-1], [])
        last = max(line, key=lambda sid: (number(sid), line.index(sid)), default=ids[-1])
        if last != ids[-1] and last in ids:
            out.append([sid for sid in ids if sid in line])
    told = {sid for ids in out for sid in ids}
    return out + [
        [sid] for all_, ids in zip(computer, kept, strict=True) for sid in all_[len(ids) :] if sid not in told
    ]


def older_elsewhere(library: Any) -> set[str]:
    """The versions in the Library that a newer one of their file replaced, where no link says so."""
    files = _listed_versions(library)
    name = {sid: _file_name(library._find_source(sid)) for ids in files for sid in ids}
    return {sid for *older, newest in files for sid in older if name[sid] != name[newest]}


def newer_version(library: Any, source_id: str) -> str | None:
    """The newest version of a file, when `source_id` is an older one that is turned off."""
    if source_id not in library.off_ids(library._stored_rows()):
        return None
    return next((ids[-1] for ids in _listed_versions(library) if source_id in ids[:-1]), None)


def called_personal(library: Any, workspace_id: str) -> dict[str, dict[str, Any]]:
    """The shelf row of each run that left this Library because the person called its file Personal."""
    if library is None or library.workspace_id != workspace_id:
        return {}
    return {
        sid.removeprefix(_PREFIX): row
        for sid, row in library._current_map(library._stored_rows()).items()
        if row.get("withdrawn") and row.get("reason") == RECLASSIFIED
    }


def personal_shas(library: Any, source_ids: Iterable[str], routes: dict[str, str]) -> dict[str, str]:
    """For each of these runs whose original the person called Personal, the SHA-256 of that original."""
    originals = _Originals(library, scans_too=True)
    return {
        sid.removeprefix(_PREFIX): sha
        for sid in source_ids
        for sha in originals.shas(sid)
        if routes.get(sha) == PERSONAL
    }


def _with_its_file(library: Any, source_id: str, ids: list[str]) -> list[str]:
    """`ids`, the document of this source, without what only a foreign version links to it: a copy of a version that
    came in off because another file has its bytes, and that was never in use, says nothing about the file of that
    version."""
    source = library._find_source(source_id)
    first = str(source.metadata["same_bytes_as"]) if _is_copy(source) else ""
    if first not in ids:
        return ids
    rows = library._stored_rows()
    marks = _arrivals(library, rows)
    told = [(n, row) for n, row in enumerate(rows) if row["source_id"] == first]
    came = next((n for n, _row in told if n in marks), None)
    used = any(n > (came or 0) and not (row.get("off") or row.get("withdrawn")) for n, row in told)
    if came is None or used or file_is_off(library, first, came):
        return ids
    originals = _Originals(library)
    return [sid for sid in ids if sid == source_id or originals.shas(sid) & originals.shas(source_id)]


def with_drive_copies(
    library: Any, source_id: str, linked: Callable[[str], list[str]], personal: bool = False
) -> list[str]:
    """The document of this source and what a Google Drive import ties to it: each version of the same Drive file, and
    each document with
    the same original, whether it came from Drive or from the computer. `linked` names one document's other ids.

    A source in the document passes on the bytes it certainly holds (`_Originals.sure`). What the choice only reached
    passes on the bytes it is known to hold, and nothing when equal text alone reached it. A version of a file from the
    computer that is off only because another file has its bytes leaves alone: that says nothing about its own file.
    `personal`: the choice is Personal (`_Originals.personal`)."""
    ids = _with_its_file(library, source_id, linked(source_id))
    hidden, rows = library.hidden_rows(), library._current_map()
    left = {sid for sid, row in rows.items() if row.get("withdrawn")}.difference(hidden)
    known = [*ids, *sorted({*rows, *hidden, *library._active_ids()} - left - {*ids})]
    files = {sid: name for sid in known if (name := drive_file(library._find_source(sid)))}
    if not files:
        return ids
    originals = _Originals(library, scans_too=personal)
    arrived = _marked_on_arrival(library, library._stored_rows())
    shas = {sid: originals.shas(sid) for sid in known}
    passed_on = {sid: originals.sure(sid) for sid in ids}
    while True:
        names = {files[sid] for sid in passed_on if sid in files}
        mine = {sha for own in passed_on.values() for sha in own}
        from_drive = {sha for sid, own in passed_on.items() if sid in files for sha in own}
        more = [
            sid
            for sid, own in shas.items()
            if sid not in passed_on and (files.get(sid) in names or own & (mine if sid in files else from_drive))
        ]
        if not more:
            return list(passed_on)
        for sid in more:
            sure = files.get(sid) in names or originals.shas(sid, exact=True) & mine
            alone = sid not in files and sid in arrived and not file_is_off(library, sid, arrived[sid])
            for one in [sid] if alone else linked(sid):
                passed_on.setdefault(one, originals.shas(one, exact=True) if sure else set())


def possible_copies(library: Any, source_id: str) -> dict[str, tuple[str, set[str]]]:
    """The PDFs that may be a copy of this document, of which only the person can say whether they are, each with the
    Drive import that kept no SHA-256 and the SHA-256 it has if the person says yes.

    A PDF from Google Drive may be one when it matches no file and has the size of a file from the computer in the
    document, or is a scan with its text: one source for each Drive file. When this source is itself such an import, a
    file from the computer may be one in the same way, also when several have the size and the text of a scan."""
    held = library.held(library.workspace_id)
    ids = set(library.whole_document(source_id))
    mine = {held[run] for sid in ids if (run := sid.removeprefix(_PREFIX)) in held}
    rows, originals = library._current_map(), _Originals(library)
    others = [
        sid
        for sid in dict.fromkeys([*rows, *sorted(library._active_ids())])
        if sid not in ids and not rows.get(sid, {}).get("withdrawn")
    ]
    found: dict[str, tuple[str, tuple[str, set[str]]]] = {}
    for sid in others if mine else ():
        source = library._find_source(sid)
        if not (name := drive_file(source)) or originals.shas(sid):
            continue
        if shas := library.same_size(source, mine) | (originals.same_text(source) & mine):
            found[name] = sid, (sid, shas)
    name = drive_file(library._find_source(source_id))
    for one in sorted(ids) if name else ():
        source = library._find_source(one)
        if drive_file(source) != name or originals.sure(one):
            continue
        open_ = originals.same_text(source) | library.same_size(source, held.values())
        for sid in others:
            if (sha := held.get(sid.removeprefix(_PREFIX), "")) in open_:
                found.setdefault(sha, (sid, (one, {sha})))
    return dict(found.values())


class CopiesChanged(ValueError):
    """One of the PDFs the person ticked is no longer in question."""


@contextmanager
def the_same_file(library: Any, source_id: str, copies: Iterable[str]) -> Iterator[None]:
    """The person says that these PDFs are this document, together with a choice about it. The choice is stored inside
    this block and reaches them. The answer is kept only after it, as the SHA-256 of the Drive import, so a choice that
    fails leaves none behind."""
    with library._lock:
        ticked = set(copies)
        found = possible_copies(library, source_id) if ticked else {}
        if ticked and not ticked <= {*found, *library.whole_document(source_id)}:
            raise CopiesChanged
        shas: dict[str, set[str]] = {}
        for sid, own in (found[one] for one in sorted(ticked) if one in found):
            shas.setdefault(sid, set()).update(own)
        before = library.picked
        library.picked = before | {sid: before.get(sid, frozenset()) | own for sid, own in shas.items()}
        try:
            yield
        except BaseException:
            library.picked = before
            raise
        for sid, own in shas.items():
            for sha in sorted(own):
                # by "sai": the last row of the owner is the choice, and one without `withdrawn` would end the delete
                library._append(sid, by="sai", reason=_SAME_FILE, original_sha256=sha)


def left_out(
    library: Any, source_ids: Iterable[str], choices: Choices | None = None, added: str | None = None
) -> dict[str, str]:
    """Each of these sources that the person took away, and the choice: `personal`, `deleted` or `off`.

    `choices` is `library.choices` when None. Bytes the person called Knowledge after a delete are not deleted.
    `added` is the mark made when the person added these files (`ShelfMarks.new`), for a start that finishes their
    import: a copy turned off, or deleted since then, keeps them out as well. With no such mark in the shelf log any
    delete keeps them out. A row that only passed a choice on to a new version of a Drive file (`keep_choice`) is no
    such delete. A person who adds a deleted file now means it."""
    if choices is None:
        choices = library.choices(library.workspace_id)
    shelves, off = library._current_map(), library.off_ids(library._stored_rows())
    gone = {sid: row for sid, row in shelves.items() if row.get("withdrawn")}
    added_place = library.marks.places().get(added, 0) if added else 0
    originals = _Originals(library)
    out: dict[str, str] = {}
    for sid in source_ids:
        shas = originals.shas(sid) if choices.routes or added is not None else set()
        if choices.routes and any(choices.routes.get(sha) == PERSONAL for sha in originals.personal.shas(sid)):
            out[sid] = PERSONAL
        elif sid in gone and not _choice_ended(choices, originals, sid, gone[sid]):
            out[sid] = PERSONAL if gone[sid].get("reason") == RECLASSIFIED else DELETED
        elif sid in off or (added is not None and document_is_off(library, sid)):
            out[sid] = OFF
        elif added is not None:
            name = drive_file(library._find_source(sid))
            knowledge = any(choices.routes.get(sha) == KNOWLEDGE for sha in shas)
            for one, row in gone.items():
                if row.get("inherited") or _place(row) <= added_place:
                    continue
                # Bytes the person called Knowledge can leave with another Drive file for the Personal of its other version.
                along = knowledge and row.get("reason") == RECLASSIFIED
                same_file = name and drive_file(library._find_source(one)) == name
                if not same_file and (along or not shas & originals.shas(one)):
                    continue
                if not _choice_ended(choices, originals, sid, row):
                    out[sid] = DELETED
                    break
    return out


def _place(row: dict[str, Any]) -> float:
    """Where the row stands in the shelf log. A withdrawal that has still to write its row comes after all of them."""
    return float(row.get("place", "inf"))


def _called_knowledge_since(choices: Choices, shas: set[str], row: dict[str, Any]) -> bool:
    """Whether the person called one of these files Knowledge after this row. A choice from before choices had a place
    in the shelf log ends no delete, and of a Personal its time tells."""
    knowledge = [sha for sha in shas if choices.routes.get(sha) == KNOWLEDGE]
    if any(choices.place[sha] > _place(row) for sha in knowledge):
        return True
    return row.get("reason") == RECLASSIFIED and any(
        not choices.place[sha] and choices.at[sha] > instant(row.get("at")) for sha in knowledge
    )


def _choice_ended(choices: Choices, originals: _Originals, source_id: str, row: dict[str, Any]) -> bool:
    """Whether a later choice of Knowledge ended this delete or Personal. The versions of a Drive file share one choice,
    so Knowledge for the bytes of any version ends it, unless one of them is still Personal. A version of a document
    from the computer that left because another version was called Personal comes back with it in the same way."""
    if KNOWLEDGE not in choices.routes.values():
        return False
    if row.get("reason") == RECLASSIFIED:
        originals = originals.personal
    shas = originals.of_file(source_id)
    if any(choices.routes.get(sha) == PERSONAL for sha in shas):
        return False
    if _called_knowledge_since(choices, shas, row) or row.get("reason") != RECLASSIFIED:
        return _called_knowledge_since(choices, shas, row)
    shas = originals.of_document(source_id)
    return not any(choices.routes.get(sha) == PERSONAL for sha in shas) and _called_knowledge_since(choices, shas, row)


def off_in_document(library: Any, source_id: str) -> set[str]:
    """The turned-off versions and copies of the document this source belongs to, without the older versions of a file
    and their copies: the newest version took their place. A copy the person asks about itself is in, and so is another
    file that 停用 took along (`_taken_along`), when the file that it went off with comes back."""
    off: set[str] = library.off_ids(library._stored_rows())
    if not off:
        return off
    off &= set(library.whole_document(source_id))
    if not off:
        return off
    originals, whole = _Originals(library), frozenset(off)
    asked = originals.shas(source_id)
    mine = {sid for sid in library._linked_ids(source_id) if sid == source_id or originals.shas(sid) & asked}
    files = _listed_versions(library)
    along: dict[str, set[str]] = {}
    for *older, newest in files:
        if whole.isdisjoint(older):
            continue
        off.difference_update(older)
        old = {sha for sid in older for sha in originals.shas(sid)} - originals.shas(newest)
        copies = {sid for sid in off - mine - {newest} if originals.shas(sid) & old}
        along[newest] = copies & _taken_along(library, originals, [*older, newest], whole)
        off -= copies - along[newest]
    for newest in along.keys() & whole - off:
        off -= along[newest]
    return off


def _taken_along(library: Any, originals: _Originals, versions: list[str], off: frozenset[str]) -> set[str]:
    """Those of the sources in `off` that went off together with this file, after it was last in use. The order of the
    rows tells it. One that came in with the mark was off before. Not the one that the person pressed 停用 on, which the
    rows of the press name first. For a file from Drive only other Drive files count, and a copy from the computer waits
    in the Library as 已停用. For a file from the computer each copy counts, because the Library has no row for it, but
    none with the bytes that the person pressed 停用 on in another file."""
    since: dict[str, tuple[int, str]] = {}
    used: dict[str, int] = {}
    known: set[str] = set()
    for n, row in enumerate(library._stored_rows()):
        sid = str(row["source_id"])
        if row.get("off"):
            if row.get("reason") == ARRIVED_OFF and sid not in since:
                used.pop(sid, None)  # it has an import row, but it was never in use
            since.setdefault(sid, (n if sid in known else -1, str((row.get("copies") or [sid])[0])))
        elif "off" in row or row.get("withdrawn") or sid not in known:
            since.pop(sid, None)
            if sid in versions and not row.get("withdrawn"):
                used[sid] = n
        known.add(sid)
    last = max(used.values(), default=-1)
    went = {sid: pressed for sid, (n, pressed) in since.items() if n > last and sid in off and sid != pressed}
    if drive_file(library._find_source(versions[-1])):
        return {sid for sid in went if drive_file(library._find_source(sid))}
    return {
        sid for sid, pressed in went.items() if pressed in versions or not originals.shas(pressed) & originals.shas(sid)
    }


def document_is_off(library: Any, source_id: str) -> bool:
    """Whether a source that comes in stays off (ADR-149, ADR-155): it is marked, the file that it is a version of is
    off, or its bytes are off, whatever name they come under. Not when the same bytes are in use: the older button in
    Settings took out a Drive file alone."""
    off = library.off_ids(library._stored_rows())
    if source_id in off or not off:
        return source_id in off
    return file_is_off(library, source_id) or _bytes_are_off(library, source_id, off)


def _bytes_are_off(library: Any, source_id: str, off: set[str]) -> bool:
    """Not when a source in use has the same bytes, and not for a file the person once took away that has them again
    after a change: what they said about that file decides. The document that this source joins decides first, unless a
    version or copy in it is in use. For one that comes back after Personal, the replaced version of another file
    decides nothing: the person has just called these bytes Knowledge."""
    rows = library._stored_rows()
    left = library._current_map(rows).get(source_id, {}).get("reason") in (RECLASSIFIED, KNOWLEDGE_CHOSEN)
    marks = last_marks(rows) if left else {}
    if left and marks.get(source_id) != ARRIVED_OFF:  # else it was never in use
        off = {sid for sid in off if marks.get(sid) != REPLACED}
    originals = _Originals(library)
    mine = originals.shas(source_id)
    live = library._active_ids() - library.withdrawn_ids(library.workspace_id)
    same = {sid for sid in off | live if originals.shas(sid) & mine} - {source_id}
    files = [ids for ids in _file_versions(library, [source_id], by_path=True, back=[source_id]) if source_id in ids]
    own = same.intersection(*files) if files else set()
    if own and newest_only(library, files):
        return False
    document = set(library.document_ids(source_id)) - {source_id}
    same = same if document & live - off else same & document or same
    return bool(same - own) and same <= off


def replaced_by(library: Any, source_id: str) -> str | None:
    """The newest version of the file whose older version has the bytes of this source, when it is not off."""
    originals, off = _Originals(library), library.off_ids(library._stored_rows())
    mine = originals.shas(source_id)
    return next(
        (
            newest
            for *older, newest in _listed_versions(library)
            if newest not in off and any(originals.shas(sid) & mine for sid in older)
        ),
        None,
    )


def list_drive_withdrawals(library: Any) -> None:
    """Puts each Drive file turned off in Settings back in the Library as turned off (ADR-138 point 6). One row does
    it, so a start that stops here leaves the rest to the next one. Bytes the person called Personal, or deleted
    after that, stay out."""
    rows = library._current_map(library._stored_rows())
    hidden = [sid for sid, row in rows.items() if row.get("withdrawn") and row.get("reason") == _OFF_IN_SETTINGS]
    left = left_out(library, hidden) if hidden else {}
    originals = _Originals(library)
    deleted = [(originals.shas(sid), _place(row)) for sid, row in rows.items() if row.get("reason") == "deleted"]
    back = [
        sid
        for sid in hidden
        if left.get(sid) != PERSONAL
        and not any(shas & originals.shas(sid) and place > _place(rows[sid]) for shas, place in deleted)
    ]
    if back:
        for sid in back:  # one by one: a row names its copies, and these are different files
            library.set_off([sid], True)
        library._publish_archive()


class StillInUse:
    """A router for one run over these sources. It asks again before each request, because the person can take one of
    them away while the run is sending."""

    def __init__(self, router: Any, library: Any, source_ids: Iterable[str]) -> None:
        self._router, self._library, self._ids = router, library, list(source_ids)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._router, name)

    def generate_request(self, *args: Any, **kwargs: Any) -> Any:
        if self._library.taken_away(self._ids):
            raise TakenAway
        return self._router.generate_request(*args, **kwargs)


class PromptInUse:
    """A router for a request that names other sources than its own. The prompt is built each time it leaves, for a
    retry and for the next model too, and once more when a choice was made while it waited for a lock.
    `taken` says what is taken away now."""

    def __init__(self, router: Any, taken: Callable[[], set[str]], build: Callable[[], str]) -> None:
        self._router, self._taken, self._prompt = router, taken, build
        self._seen: set[str] = set()
        if isinstance(router, (_Guard, _Counted)):
            router.unchanged = lambda: self._taken() == self._seen

    def __getattr__(self, name: str) -> Any:
        return getattr(self._router, name)

    def generate_request(self, request: Any, **kwargs: Any) -> Any:
        from sai.models.provider_chain import JSON_ONLY_HINT

        while True:
            self._seen = self._taken()
            prompt = self._prompt()
            if request.prompt.endswith(JSON_ONLY_HINT):
                prompt = f"{prompt}\n{JSON_ONLY_HINT}"
            try:
                return self._router.generate_request(replace(request, prompt=prompt), **kwargs)
            except PromptChanged:
                continue


class RowsInUse(PromptInUse):
    """A router for one request about many sources, each a row with its `id`. `rows` are the ones the last request was
    about, without the sources the person took away meanwhile."""

    def __init__(self, router: Any, library: Any, rows: list[dict[str, Any]], build: Callable[[Any], Any]) -> None:
        super().__init__(router, library.all_taken_away, self._of_rows)
        self._library, self.rows, self._build = library, rows, build

    def _of_rows(self) -> str:
        out = self._library.taken_away([row["id"] for row in self.rows])
        self.rows = [row for row in self.rows if row["id"] not in out]
        if not self.rows:
            raise TakenAway
        return str(self._build(self.rows).prompt)


def changes_in_use(library: Any, changes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The change-log rows a model may read: none about a source the person took away, and none about a concept that
    only such sources gave, because its summary holds the title or the name."""
    out, gone = library.all_taken_away() | library.gone_concepts(), library.withdrawn_refs(library.workspace_id)
    return [
        row
        for row in changes
        if row.get("subject_id") not in out and not ((refs := set(row.get("refs") or [])) and refs <= gone)
    ]
