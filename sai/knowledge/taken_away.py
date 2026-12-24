"""What the person took away: turned off, deleted, withdrew or called Personal. Every path that puts a source into use,
or sends its text to a model, asks here (ADR-138 point 7). A choice is about the original's bytes, so it holds for each
copy, and `Library.whole_document` names the versions and copies that leave together."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import replace
from datetime import datetime
from typing import Any

from sai.knowledge.ingestion.stored import KNOWLEDGE, PERSONAL, Choices, instant

DELETED, OFF = "deleted", "off"
#: The Library reason of a source that left because the person called it Personal.
RECLASSIFIED = "reclassified_personal"
_PREFIX = "source.ingest."


class TakenAway(RuntimeError):
    """No request leaves: the person took away one of its sources."""


def drive_file(source: Any) -> str:
    """The Google Drive id of the file this source was imported from, or "" for another kind of source."""
    envelope = (getattr(source, "metadata", None) or {}).get("source_envelope") or {}
    return str(envelope.get("external_id") or "") if envelope.get("provider") == "GOOGLE_DRIVE" else ""


class _Originals:
    """The SHA-256 of each original. A Drive import from before it was kept has the one of a file from the computer
    with the same text.

    shortcut: such a Drive file is not matched when the two imports read its text differently, as with most long PDFs.
    Picking an unchanged file again stores no SHA-256; store it then when such a file has to be matched."""

    def __init__(self, library: Any) -> None:
        self._library = library
        self._held: dict[str, str] = library.held(library.workspace_id)
        self._same_text: dict[str, str] | None = None

    def sha(self, source_id: str) -> str | None:
        run = source_id.removeprefix(_PREFIX)
        if run in self._held:
            return self._held[run]
        source = self._library._find_source(source_id)
        if not drive_file(source):
            return None
        if kept := source.metadata.get("original_sha256"):
            return str(kept)
        if self._same_text is None:
            self._same_text = {}
            for held, sha in self._held.items():
                meta = getattr(self._library._find_source(f"{_PREFIX}{held}"), "metadata", None) or {}
                self._same_text.setdefault(str(meta.get("content_hash")), sha)
        return self._same_text.get(str(source.metadata.get("content_hash") or ""))


def original_shas(library: Any, source_ids: Iterable[str]) -> dict[str, str]:
    """The SHA-256 of the original of each of these runs that has one."""
    originals = _Originals(library)
    return {sid.removeprefix(_PREFIX): sha for sid in source_ids if (sha := originals.sha(sid))}


def with_drive_copies(library: Any, ids: list[str], linked: Callable[[str], list[str]]) -> list[str]:
    """`ids` and what a Google Drive import ties to them: each version of the same Drive file, and each document with
    the same original, whether it came from Drive or from the computer. `linked` names one document's other ids."""
    hidden, rows = library.hidden_rows(), library._current_map()
    left = {sid for sid, row in rows.items() if row.get("withdrawn")}.difference(hidden)
    known = [*ids, *sorted({*rows, *hidden, *library._active_ids()} - left - {*ids})]
    files = {sid: name for sid in known if (name := drive_file(library._find_source(sid)))}
    if not files:
        return ids
    originals = _Originals(library)
    shas = {sid: originals.sha(sid) for sid in known}
    found = list(ids)
    while True:
        names = {files[sid] for sid in found if sid in files}
        mine = {shas.get(sid) for sid in found} - {None}
        picked = {shas.get(sid) for sid in found if sid in files} - {None}
        more = [
            sid
            for sid, sha in shas.items()
            if sid not in found and (files.get(sid) in names or sha in (mine if sid in files else picked))
        ]
        if not more:
            return found
        for sid in more:
            found += [one for one in linked(sid) if one not in found]


def left_out(
    library: Any, source_ids: Iterable[str], choices: Choices | None = None, added: Any = None
) -> dict[str, str]:
    """Each of these sources that the person took away, and the choice: `personal`, `deleted` or `off`.

    `choices` is `library.choices` when None. Bytes the person called Knowledge after a delete are not deleted.
    `added` is when the person added these files, for a start that finishes their import: a copy turned off, or deleted
    since then, keeps them out as well. A person who adds a file now means it."""
    if choices is None:
        choices = library.choices(library.workspace_id)
    shelves, off = library._current_map(), library.off_ids(library._stored_rows())
    gone = {sid: row for sid, row in shelves.items() if row.get("withdrawn")}
    originals = _Originals(library)
    out: dict[str, str] = {}
    for sid in source_ids:
        sha = (originals.sha(sid) if choices.routes or added is not None else None) or ""
        if choices.routes.get(sha) == PERSONAL:
            out[sid] = PERSONAL
        elif sid in gone and not _called_knowledge_since(choices, sha, gone[sid]):
            out[sid] = DELETED
        elif sid in off or (added is not None and off and off.intersection(library.whole_document(sid))):
            out[sid] = OFF
        elif added is not None:
            name = drive_file(library._find_source(sid))
            if any(
                (sha and originals.sha(one) == sha) or (name and drive_file(library._find_source(one)) == name)
                for one, row in gone.items()
                if _second(row) >= instant(added) and not _called_knowledge_since(choices, sha, row)
            ):
                out[sid] = DELETED
    return out


def _second(row: dict[str, Any]) -> datetime:
    """Stamps of an import and of a choice hold whole seconds, so a row is compared by its second."""
    return instant(row.get("at")).replace(microsecond=0)


def _called_knowledge_since(choices: Choices, sha: str, row: dict[str, Any]) -> bool:
    """A Personal choice ends with any later choice of Knowledge. A delete ends only with one made in a later second."""
    if choices.routes.get(sha) != KNOWLEDGE:
        return False
    return row.get("reason") == RECLASSIFIED or choices.at[sha] > _second(row)


def off_copies(library: Any, source_id: str) -> set[str]:
    """The turned-off sources with the original of this one, which the person adds again."""
    off: set[str] = library.off_ids(library._stored_rows())
    if not off:
        return off
    originals = _Originals(library)
    sha = originals.sha(source_id)
    return {sid for sid in off if sid == source_id or (sha and originals.sha(sid) == sha)}


def same_original(library: Any, source_ids: Iterable[str]) -> set[str]:
    """The files from the computer with the original of one of these sources, also one that a lock hides now."""
    hidden = library.hidden_rows()  # first: a lock that ends after this only adds to the visible rows
    originals = _Originals(library)
    shas = {originals.sha(sid) for sid in source_ids} - {None}
    return {
        sid
        for sid, row in (library._current_map() | hidden).items()
        if not row.get("withdrawn") and not drive_file(library._find_source(sid)) and originals.sha(sid) in shas
    }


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


class RowsInUse:
    """A router for one request about many sources, each a row with its `id`. The prompt is built again each time it
    leaves, for a retry and for the next model too, without the sources the person took away meanwhile. `rows` are the
    ones the last request was about."""

    def __init__(self, router: Any, library: Any, rows: list[dict[str, Any]], build: Callable[[Any], Any]) -> None:
        self._router, self._library, self.rows, self._build = router, library, rows, build

    def __getattr__(self, name: str) -> Any:
        return getattr(self._router, name)

    def generate_request(self, request: Any, **kwargs: Any) -> Any:
        from sai.models.provider_chain import JSON_ONLY_HINT

        out = self._library.taken_away([row["id"] for row in self.rows])
        self.rows = [row for row in self.rows if row["id"] not in out]
        if not self.rows:
            raise TakenAway
        prompt = self._build(self.rows).prompt
        if request.prompt.endswith(JSON_ONLY_HINT):
            prompt = f"{prompt}\n{JSON_ONLY_HINT}"
        return self._router.generate_request(replace(request, prompt=prompt), **kwargs)
