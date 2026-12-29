"""What the person took away: turned off, deleted, withdrew or called Personal. Every path that puts a source into use,
or sends its text to a model, asks here (ADR-138 point 7). A choice is about the original's bytes, so it holds for each
copy, and `Library.whole_document` names the versions and copies that leave together."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import replace
from typing import Any

from sai.knowledge.auto_growth_guard import PromptChanged, _Guard
from sai.knowledge.ingestion.stored import KNOWLEDGE, PERSONAL, Choices
from sai.knowledge.job_requests import _Counted

DELETED, OFF = "deleted", "off"
#: The Library reason of a source that left because the person called it Personal.
RECLASSIFIED = "reclassified_personal"
#: The Library reason of a Google Drive file that the person turned off in Settings when that hid it.
_OFF_IN_SETTINGS = "drive_deactivated"
_PREFIX = "source.ingest."


class TakenAway(RuntimeError):
    """No request leaves: the person took away one of its sources."""


def drive_file(source: Any) -> str:
    """The Google Drive id of the file this source was imported from, or "" for another kind of source."""
    envelope = (getattr(source, "metadata", None) or {}).get("source_envelope") or {}
    return str(envelope.get("external_id") or "") if envelope.get("provider") == "GOOGLE_DRIVE" else ""


class _Originals:
    """The SHA-256 of each original. A Drive import from before it was kept has every one that a match gives: the ones
    stored when the person picked the file again, and those of the files from the computer with the same text, or that
    Drive's reader reads the same (`Library.drive_original`)."""

    def __init__(self, library: Any) -> None:
        self._library = library
        self._held: dict[str, str] = library.held(library.workspace_id)
        self._picked: dict[str, set[str]] | None = None
        self._same_text: dict[str, set[str]] | None = None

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
        picked = self._picked.get(source_id, set()).union(self._library.picked.get(source_id, ()))
        if exact:
            return picked
        if self._same_text is None:
            self._same_text = {}
            for held, sha in self._held.items():
                meta = getattr(self._library._find_source(f"{_PREFIX}{held}"), "metadata", None) or {}
                self._same_text.setdefault(str(meta.get("content_hash")), set()).add(sha)
        return picked.union(
            self._same_text.get(str(source.metadata.get("content_hash") or ""), ()),
            self._library.drive_original(source, self._held.values()) or (),
        )


def keep_original(library: Any, source_id: str, *shas: str) -> None:
    """The person picked an older Drive file again and it is unchanged: keep each SHA-256 its import did not. A shelf
    row would list a file that was never in use, so without one only memory has it, and the Drive ledger gives it back
    at the next start."""
    with library._lock:
        source = library._find_source(source_id)
        if source is None or not any(shas) or source.metadata.get("original_sha256"):
            return
        library.picked[source_id] = library.picked.get(source_id, frozenset()).union(shas)
        rows = [row for row in library._stored_rows() if row["source_id"] == source_id]
        for sha in sorted({*shas} - {row.get("original_sha256") for row in rows}) if rows else ():
            library._append(source_id, by="sai", reason="picked_again", original_sha256=sha)


def personal_shas(library: Any, source_ids: Iterable[str], routes: dict[str, str]) -> dict[str, str]:
    """For each of these runs whose original the person called Personal, the SHA-256 of that original."""
    originals = _Originals(library)
    return {
        sid.removeprefix(_PREFIX): sha
        for sid in source_ids
        for sha in originals.shas(sid)
        if routes.get(sha) == PERSONAL
    }


def with_drive_copies(library: Any, ids: list[str], linked: Callable[[str], list[str]]) -> list[str]:
    """`ids` and what a Google Drive import ties to them: each version of the same Drive file, and each document with
    the same original, whether it came from Drive or from the computer. `linked` names one document's other ids.

    What the choice only reached passes on the bytes it is known to hold, and nothing when equal text alone reached it:
    another scan can have that text."""
    hidden, rows = library.hidden_rows(), library._current_map()
    left = {sid for sid, row in rows.items() if row.get("withdrawn")}.difference(hidden)
    known = [*ids, *sorted({*rows, *hidden, *library._active_ids()} - left - {*ids})]
    files = {sid: name for sid in known if (name := drive_file(library._find_source(sid)))}
    if not files:
        return ids
    originals = _Originals(library)
    shas = {sid: originals.shas(sid) for sid in known}
    passed_on = {sid: shas[sid] for sid in ids}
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
            for one in linked(sid):
                passed_on.setdefault(one, originals.shas(one, exact=True) if sure else set())


def left_out(
    library: Any, source_ids: Iterable[str], choices: Choices | None = None, added: str | None = None
) -> dict[str, str]:
    """Each of these sources that the person took away, and the choice: `personal`, `deleted` or `off`.

    `choices` is `library.choices` when None. Bytes the person called Knowledge after a delete are not deleted.
    `added` is the mark made when the person added these files (`ShelfMarks.new`), for a start that finishes their
    import: a copy turned off, or deleted since then, keeps them out as well. With no such mark in the shelf log any
    delete keeps them out. A person who adds a deleted file now means it."""
    if choices is None:
        choices = library.choices(library.workspace_id)
    shelves, off = library._current_map(), library.off_ids(library._stored_rows())
    gone = {sid: row for sid, row in shelves.items() if row.get("withdrawn")}
    added_place = library.marks.places().get(added, 0) if added else 0
    originals = _Originals(library)
    out: dict[str, str] = {}
    for sid in source_ids:
        shas = originals.shas(sid) if choices.routes or added is not None else set()
        if any(choices.routes.get(sha) == PERSONAL for sha in shas):
            out[sid] = PERSONAL
        elif sid in gone and not _called_knowledge_since(choices, shas, gone[sid]):
            out[sid] = DELETED
        elif sid in off or (added is not None and document_is_off(library, sid)):
            out[sid] = OFF
        elif added is not None:
            name = drive_file(library._find_source(sid))
            if any(
                shas & originals.shas(one) or (name and drive_file(library._find_source(one)) == name)
                for one, row in gone.items()
                if _place(row) > added_place and not _called_knowledge_since(choices, shas, row)
            ):
                out[sid] = DELETED
    return out


def _place(row: dict[str, Any]) -> float:
    """Where the row stands in the shelf log. A withdrawal that has still to write its row comes after all of them."""
    return float(row.get("place", "inf"))


def _called_knowledge_since(choices: Choices, shas: set[str], row: dict[str, Any]) -> bool:
    """A Personal choice ends with any later choice of Knowledge. A delete ends only with one made after it, and
    a choice with no place in the shelf log ends none."""
    return any(
        row.get("reason") == RECLASSIFIED or choices.place[sha] > _place(row)
        for sha in shas
        if choices.routes.get(sha) == KNOWLEDGE
    )


def off_in_document(library: Any, source_id: str) -> set[str]:
    """The turned-off versions and copies of the document this source belongs to."""
    off: set[str] = library.off_ids(library._stored_rows())
    return off.intersection(library.whole_document(source_id)) if off else off


def document_is_off(library: Any, source_id: str) -> bool:
    """Whether a source added to this document stays off. Not when another version or copy from the same place is in
    use: the older button in Settings took out a Drive file alone and left the copy from the computer in use."""
    off = off_in_document(library, source_id)
    if not off or source_id in off:
        return bool(off)
    linked = library._linked_ids(source_id, same_bytes=False)
    return not library._active_ids().intersection(linked) - off - {source_id}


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
    out, gone = library.all_taken_away(), library.withdrawn_refs(library.workspace_id)
    return [
        row
        for row in changes
        if row.get("subject_id") not in out and not ((refs := set(row.get("refs") or [])) and refs <= gone)
    ]
