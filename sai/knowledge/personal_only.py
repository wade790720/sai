"""What is not shown because a file the person called Personal gave it (ADR-156). Every surface that names a concept,
shows a change or shows a text that Sai wrote from sources asks `personal_only`. Nothing stored changes, so a file
called Knowledge again brings it all back. What the person made stays."""

from __future__ import annotations

import math
from collections.abc import Callable, Collection, Container, Iterable
from functools import cached_property
from typing import Any

from sai.changes import CONCEPT_ACCEPTED, CONCEPT_CREATED, CONCEPT_REJECTED, PERSONAL_CONTEXT_CHANGED, SOURCE_IMPORTED
from sai.cognition.candidates import PROPOSED_BY_PERSON, CandidateKind, KnowledgeCandidate
from sai.cognition.projection import display_title, recent_changes_summary
from sai.cognition.universe import UniverseRef
from sai.knowledge.independence import KeyResolver
from sai.knowledge.ingestion.stored import PERSONAL
from sai.knowledge.library_fields import refs
from sai.knowledge.taken_away import (
    ARRIVED_OFF,
    RECLASSIFIED,
    REPLACED,
    _document_name,
    _Originals,
    drive_file,
    last_marks,
    left_out,
    path_files,
)
from sai.knowledge.workspace_store import safe_scope_dir
from sai.vocabulary import CONFIRMED_STATUS

#: The name of a Personal file in a change row. The screen shows its own words for a row with `personal`.
PERSONAL_FILE = "a personal file"
#: Why a summary or a handbook has no text here: a file it was written from is Personal now.
SOURCE_PERSONAL = "source_personal"
_TARGETS = ("source_ref", "target_ref")
_NAMES_CONCEPT = (CONCEPT_CREATED, CONCEPT_ACCEPTED, CONCEPT_REJECTED)
_PREFIX = "source.ingest."


def _born_without_source(candidate: KnowledgeCandidate) -> bool:
    """The person said it, or a conversation did. A file that gave it later is one more source, not the only one."""
    born = candidate.provenance or {}
    return "source_refs" in born and not born["source_refs"] and not born.get("source_ref")


def _named_by_person(candidate: KnowledgeCandidate) -> str | None:
    """What the person calls this concept: they proposed it, said it or rewrote it. None when only files gave it."""
    said, born = candidate.metadata or {}, candidate.provenance or {}
    if said.get("user_edited") or born.get("origin") == PROPOSED_BY_PERSON or _born_without_source(candidate):
        return candidate.title
    return (said.get("user_proposed") or {}).get("name")


#: What a stored row says of the place where a source gave it.
_SAID_WHERE = ("support", "note", "locator", "segment_id", "source_snapshot")
_SAID_WHAT = ("revisions", "quotes")


def _worded_by_person(row: KnowledgeCandidate) -> set[str]:
    """The fields of a concept that the person rewrote."""
    return {key for edit in (row.metadata or {}).get("revisions") or [] for key in edit.get("after") or {}}


def _in_own_words(row: KnowledgeCandidate, name: str) -> KnowledgeCandidate:
    """The person's concept without what the files put on it: its text, its other names, its quotes and the wording the
    person replaced."""
    worded = _worded_by_person(row)
    payload = {**(row.payload or {}), "id": f"concept.{name}", "canonical_name": name}
    payload.update({key: empty for key, empty in (("description", None), ("aliases", [])) if key not in worded})
    kept = ("origin", "actor", "at", "run_id", "source_refs")
    fields = {
        "title": name,
        "payload": payload,
        "provenance": {key: value for key, value in (row.provenance or {}).items() if key in kept},
        "metadata": {key: value for key, value in (row.metadata or {}).items() if key not in _SAID_WHAT},
    }
    return row.model_copy(update=fields)


class PersonalOnly:
    def __init__(self, library: Any) -> None:
        self._library = library
        self._resolver = KeyResolver(find=library._find_source)
        #: A withdrawal that has not finished, and a document whose collection file cannot be read, count as Personal.
        self._leaving: frozenset[str] = library.leaving(library.workspace_id)
        self._judged: set[str] = {*library._current_map(), *library._active_ids()}
        self.sources: set[str] = self._personal(self._judged) | self._leaving

    def _personal(self, source_ids: Iterable[str]) -> set[str]:
        asked = set(source_ids)
        return {sid for sid, choice in left_out(self._library, asked).items() if choice == PERSONAL} if asked else set()

    def among(self, source_ids: Iterable[Any]) -> set[str]:
        """Those of these sources that are Personal. A text that Sai wrote from one of them is not shown."""
        asked = {str(sid) for sid in source_ids}
        return (asked & self.sources) | self._personal(asked - self.sources - self._judged)

    def back(self, source_ids: Iterable[str]) -> set[str]:
        """Those that left as Personal and whose file is Knowledge again. One that came back before SAI-721
        has a new id."""
        rows = self._library._current_map()
        left = {str(sid) for sid in source_ids if (rows.get(sid) or {}).get("reason") == RECLASSIFIED}
        return left - set(left_out(self._library, left))

    @cached_property
    def _refs(self) -> set[str]:
        """The keys of Personal files that no file in use carries."""
        if not self.sources:
            return set()
        find = self._library._find_source
        keys = {key for sid in self.sources for key in refs(sid, find(sid))}
        gone: set[str] = self._library.withdrawn_refs(self._library.workspace_id)
        return (keys & gone) | self._leaving

    def gave(self, keys: set[str]) -> bool:
        return not keys.isdisjoint(self._refs)

    def _only(self, keys: Iterable[str]) -> bool:
        found = set(keys)
        return bool(found) and found <= self._refs

    @cached_property
    def _concepts(self) -> tuple[set[str], set[str]]:
        """The ids of the hidden concepts and of the others: the row's own and the `concept.<slug>` that a link or a
        change names."""
        library = self._library
        hidden: set[str] = set()
        shown: set[str] = set()
        if not self._refs:
            return hidden, shown
        owner = UniverseRef.for_workspace(library.workspace_id)
        rows = library.candidates.list(owner=owner, limit=100_000) if library.candidates is not None else []
        for row in rows:
            if row.kind is CandidateKind.CONCEPT:
                only = row.id not in self.own and self._only(self._resolver.candidate_refs(row))
                (hidden if only else shown).update({row.id, str((row.payload or {}).get("id") or row.id)})
        for bundle in library.knowledge.list_bundles(scope_id=library.workspace_id) if library.knowledge else []:
            for concept in bundle.concepts:
                (hidden if self._only(self._resolver.keys(concept.source_refs)) else shown).add(concept.id)
        return hidden - shown, shown

    @cached_property
    def own(self) -> dict[str, str]:
        """The concepts the person made, as row id to the person's name for it. A concept that theirs was merged into,
        in one step or more, is theirs too and has their name, unless they named it themselves."""
        store = self._library.candidates
        owner = UniverseRef.for_workspace(self._library.workspace_id)
        rows = store.list(owner=owner, kind=CandidateKind.CONCEPT, limit=100_000) if store is not None else []
        named = {row.id: name for row in rows if (name := _named_by_person(row))}
        own = dict(named)
        for one, name in named.items():
            seen: set[str] = set()
            while one not in seen and (row := store.get(one)):
                seen.add(one)
                own.setdefault(one, name)
                one = str((row.metadata or {}).get("merged_into") or "")
        return own

    @cached_property
    def _reworded(self) -> dict[str, str]:
        """Of `own`, those with nothing but Personal files behind them: they are shown in the person's words alone."""
        find = self._library.candidates.get if self.own else None
        return {
            one: name for one, name in self.own.items() if find and self._only(self._resolver.candidate_refs(find(one)))
        }

    def _worded(self, row: KnowledgeCandidate, words: dict[str, str], ids: dict[Any, str]) -> KnowledgeCandidate:
        """The row as it is shown. The concepts in `words` stand in the person's words alone. The id of a concept is
        made of its first name, so where a file gave that name the person's stands in the id too, and in the links that
        name it (`ids`, of `_ids_of`)."""
        if row.id in words:
            row = _in_own_words(row, words[row.id])
        elif not self._refs.isdisjoint(self._resolver.candidate_refs(row)):
            row = self._without_personal(row)
        ends = {key: ids[ref] for key in _TARGETS if (ref := row.payload.get(key)) in ids}
        if not ends:
            return row
        row = row.model_copy(update={"payload": {**row.payload, **ends, "id": row.id}})
        return row.model_copy(update={"title": display_title(row)})

    def _without_personal(self, row: KnowledgeCandidate) -> KnowledgeCandidate:
        """A row that a Personal file and another one gave. The file that gave it first gave its description and its
        quote. No row says which file gave another name, so none is shown."""
        born = row.provenance or {}
        first = f"{_PREFIX}{born.get('run_id')}" in self.sources or self._only(
            self._resolver.keys(born.get("source_refs") or [])
        )
        payload, worded = dict(row.payload or {}), _worded_by_person(row)
        if payload.get("aliases") and "aliases" not in worded:
            payload["aliases"] = []
        if first and payload.get("description") and "description" not in worded:
            payload["description"] = None
        return row.model_copy(
            update={
                "payload": payload,
                "provenance": {key: value for key, value in born.items() if not first or key not in _SAID_WHERE},
                "metadata": {key: value for key, value in (row.metadata or {}).items() if key not in _SAID_WHAT},
            }
        )

    @cached_property
    def _as_shown(self) -> tuple[dict[str, str], dict[Any, str]]:
        return self._reworded, self._ids_of(self._reworded)

    def _ids_of(self, words: dict[str, str]) -> dict[Any, str]:
        store = self._library.candidates
        return {store.get(one).payload.get("id"): f"concept.{name}" for one, name in words.items()}

    @property
    def _hidden(self) -> set[str]:
        return self._concepts[0]

    def _hides(self, candidate: KnowledgeCandidate) -> bool:
        if candidate.kind is CandidateKind.CONCEPT:
            return candidate.id in self._hidden
        ends = {str((candidate.payload or {}).get(key) or "") for key in _TARGETS}
        if ends & self._hidden:
            return True
        return not _born_without_source(candidate) and self._only(self._resolver.candidate_refs(candidate))

    def candidates(self, rows: Iterable[KnowledgeCandidate]) -> list[KnowledgeCandidate]:
        if not self._refs:
            return list(rows)
        return [self._worded(row, *self._as_shown) for row in rows if not self._hides(row)]

    def for_models(self, rows: list[KnowledgeCandidate], only_gone: Callable[[Any], bool]) -> list[KnowledgeCandidate]:
        """The rows whose words may go to a model (ADR-138 point 7): as they are shown, and none that only sources the
        person took away gave (`only_gone`). A concept of the person stays, in their words alone."""
        gone = {row.id for row in rows if only_gone(row)}
        if not gone:
            return self.candidates(rows)
        words = {one: name for one, name in self.own.items() if one in gone or one in self._reworded}
        ids = self._ids_of(words)
        return [
            self._worded(row, words, ids) for row in rows if row.id in words or not (row.id in gone or self._hides(row))
        ]

    def says(self, concept_id: str, name: str) -> bool:
        """Whether a page may name this concept so. One left open since before the choice still has the old name."""
        if not self._refs:
            return True
        return concept_id not in self._hidden and self._reworded.get(concept_id, name) == name

    def nodes(self, nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The star map's nodes that are shown, each without the history that a Personal file wrote on it."""
        if not self._refs:
            return nodes

        def hidden(stored_id: Any) -> bool:
            row = self._library.candidates.get(str(stored_id or ""))
            return row is not None and self._hides(row)

        shown = [node for node in nodes if not hidden(node.get("id"))]
        for node in shown:
            row = self._library.candidates.get(str(node.get("id") or ""))
            if row is not None and (worded := self._worded(row, *self._as_shown)) is not row:
                node.update(worded.model_dump(mode="json", include={"title", "payload", "provenance", "metadata"}))
                node.update(display_title=worded.title)
            history = [one for one in node.get("growth_history") or [] if not hidden(one.get("record_id"))]
            if len(history) != len(node.get("growth_history") or []):
                node.update(growth_history=history, recent_changes=recent_changes_summary(history) or "")
        return shown

    def _hides_change(self, row: dict[str, Any]) -> bool:
        """A concept that is no longer stored is judged by the sources its row names. A row that names a concept of the
        person by the words a Personal file gave it is not shown either."""
        subject = str(row.get("subject_id"))
        if subject in self._hidden:
            return True
        if row.get("subject_kind") != "concept":
            return False
        if subject in self._reworded and row.get("kind") in _NAMES_CONCEPT:
            told = str(row.get("summary") or "").partition(": ")[2]
            stored = self._library.candidates.get(subject)
            by_file = not _born_without_source(stored) and (stored.provenance or {}).get("origin") != PROPOSED_BY_PERSON
            return by_file and not self._reworded[subject].startswith(told)
        return subject not in self._concepts[1] and self._only(row.get("refs") or [])

    @cached_property
    def _file_notes(self) -> list[tuple[Any, Any]]:
        """The notes in 關於你 that Personal files became, each with its first version. They are found by the file's own
        run and never by a title. A file without a run (a picture, or one with no text) is never Knowledge, so its note
        counts as long as it is there."""
        notes = {item.id: item for item in self._library.notes(self._library.workspace_id)}
        found: list[tuple[Any, Any]] = []
        for item in notes.values():
            root, seen = item, {item.id}
            while root.supersedes in notes and root.supersedes not in seen:
                root = notes[root.supersedes]
                seen.add(root.id)
            if root.metadata.get("source") == "collection_intake":
                found.append((item, root))
        runs = {root.id: root.metadata.get("run_id") for _item, root in found}
        personal = self.among(f"{_PREFIX}{run}" for run in runs.values() if run)
        return [one for one in found if not (run := runs[one[1].id]) or f"{_PREFIX}{run}" in personal]

    @cached_property
    def _notes(self) -> set[str]:
        """Those that carry the name of the file. A title the person gave a note is their words."""
        return {item.id for item, root in self._file_notes if item.title == root.title}

    @cached_property
    def kept_notes(self) -> set[str]:
        """Those that carry its name or its text and that the person did not confirm: they stay in 關於你, and no model
        reads them."""
        return {
            item.id
            for item, root in self._file_notes
            if item.lifecycle != CONFIRMED_STATUS and (item.title == root.title or item.content == root.content)
        }

    def changes(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Change-log rows as they are shown: none about a hidden concept, and a Personal file by no name."""
        personal = self.among(row.get("subject_id") for row in rows if row.get("subject_kind") == "source")
        out = []
        for row in rows:
            kind, subject = row.get("kind"), str(row.get("subject_id"))
            if self._hides_change(row):
                continue
            if kind == SOURCE_IMPORTED and subject in personal:
                row = {**row, "summary": f"Imported: {PERSONAL_FILE}", "personal": True}
            elif kind == PERSONAL_CONTEXT_CHANGED and subject in self._notes:
                row = {**row, "summary": f"{str(row.get('summary') or '').partition(': ')[0]}: {PERSONAL_FILE}"}
            out.append(row)
        return out

    def summary(self, found: dict[str, Any]) -> dict[str, Any]:
        """A saved summary. One written from a Personal file says so and has no text. A Personal file it did not get to
        is not named."""
        used, unread = found.get("used") or [], found.get("unread") or []
        personal = self.among([*used, *(one.get("id") for one in unread)])
        if not personal:
            return found
        if personal.isdisjoint(used):
            return {**found, "unread": [one for one in unread if one.get("id") not in personal]}
        kept = {key: found.get(key) for key in ("ok", "error", "at", "language")}
        empty = {"question": "", "summary": "", "logic": [], "stances": [], "used": [], "unread": []}
        return {**kept, **empty, "stale": True, "stale_reason": SOURCE_PERSONAL}

    def versions(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The versions of a summary, without those written from a Personal file."""
        personal = self.among(sid for row in rows for sid in row.get("source_ids") or [])
        return [row for row in rows if personal.isdisjoint(row.get("source_ids") or [])]


def _left(library: Any, files: Container[str] = (), *, unused: bool = False) -> list[str]:
    """The files from the computer that left as Personal after they had been in use, in the order of the shelf log. Not
    one that a later file with its bytes took the place of: until SAI-721 a file came back under a new id. What the
    person did with that one since, 停用 and 刪除 too, does not bring the old one back. One that Sai keeps off, as an older
    version or for its bytes, took no place. Nor one whose collection file cannot be read: nothing could show it.
    `files`: these too when their bytes came in again since in another file. `unused`: also one that came in
    off, so it was never in use, and a file whose bytes came in since under other paths only: those are other files."""
    folder = safe_scope_dir(library.knowledge.root, library.workspace_id)
    rows, held, unread = (
        library._stored_rows(),
        library.held(library.workspace_id),
        library.unread(library.workspace_id),
    )
    came: dict[str, int] = {}
    went: dict[str, int] = {}
    for at, row in enumerate(rows):
        if not row.get("withdrawn"):
            came.setdefault(row["source_id"], at)
        if row.get("reason") == RECLASSIFIED:
            went[row["source_id"]] = at
    marks, now = last_marks(rows), library._current_map(rows)
    left = [
        sid
        for sid, row in now.items()
        if row.get("withdrawn")
        and row.get("reason") == RECLASSIFIED
        and not unread.holds(sid.removeprefix(_PREFIX))
        and (
            (folder / f"bundle.workspace.{sid.removeprefix(_PREFIX)}.yaml.archived").is_file()
            or (unused and marks.get(sid) == ARRIVED_OFF)
        )
        and not drive_file(library._find_source(sid))
    ]
    sha = {sid: held.get(sid.removeprefix(_PREFIX)) for sid in came}
    waits = {sid for sid in library.off_ids(rows) if marks.get(sid) in (ARRIVED_OFF, REPLACED)}
    last = {sha[sid]: at for sid, at in came.items() if sha[sid] and sid not in waits}  # in the order of the log
    other = _OtherFiles(library, rows) if unused else None
    of_bytes: dict[Any, list[str]] = {}
    for sid in came:
        if sid not in waits:
            of_bytes.setdefault(sha[sid], []).append(sid)

    def replaced(sid: str) -> bool:
        if went[sid] > last.get(sha.get(sid), -1):
            return False
        since = [one for one in of_bytes[sha[sid]] if came[one] > went[sid]]
        return other is None or not other.all(sid, since)

    return [sid for sid in left if sid in files or not replaced(sid)]


def place_taken(library: Any, source_ids: Collection[str]) -> set[str]:
    """Those of these sources that left as Personal and that a later file with their bytes took the place of (`_left`).
    A choice of Knowledge brings none of them back, so a start does not either."""
    return {*_left(library, source_ids, unused=True)}.difference(_left(library, unused=True))


class _OtherFiles:
    """Which sources with the bytes of one that left as Personal are files of their own. The others took its place: until
    SAI-721 a choice of Knowledge brought the file back as such a new source."""

    def __init__(self, library: Any, rows: list[dict[str, Any]]) -> None:
        self._now, self._paths = library._current_map(rows), library.paths(library.workspace_id)
        self._choices = library.choices(library.workspace_id)
        self._came: dict[str, float] = {}
        for row in rows:
            self._came.setdefault(row["source_id"], row["place"])

    def all(self, source_id: str, others: Iterable[str]) -> bool:
        """Whether nobody deleted any of these `others`, none came in at the path of this source, and none came in by a

        choice of Knowledge. What Sai does not know counts as no."""

        run, paths = source_id.removeprefix(_PREFIX), self._paths

        def own_file(one: str) -> bool:

            row, its = self._now.get(one, {}), one.removeprefix(_PREFIX)

            deleted = row.get("withdrawn") and row.get("reason") != RECLASSIFIED

            chosen = self._choices.brought.get(its, math.inf) < self._came.get(one, math.inf)

            return not deleted and not chosen and its in paths and paths[its][0] != paths[run][0]

        return run in paths and all(map(own_file, others))


def known_as(library: Any, sha: str, run_id: str) -> Any:
    """The source that this file was before the person called it Personal. Everything Sai and the person made of it
    names that source, so the file comes back as the same one. One that came in under the path of this run is first. A
    copy comes after the one it copies, and an older reading or version after the later one."""
    held, places = library.held(library.workspace_id), library.paths(library.workspace_id)
    path = places.get(run_id, ("",))[0]
    found = [library._find_source(sid) for sid in _left(library) if held.get(sid.removeprefix(_PREFIX)) == sha]
    return min(
        filter(None, found),
        key=lambda one: (
            places.get(one.id.removeprefix(_PREFIX), ("",))[0] != path,
            bool(one.metadata.get("same_bytes_as")),
            -int(one.metadata.get("revision") or 1),
        ),
        default=None,
    )


def comes_with(library: Any, source_ids: Iterable[str]) -> list[str]:
    """What else comes back from the computer when these sources come into use: whatever left as Personal and whose
    Personal has ended, also one that came in off. Not one whose bytes another source in use has, which came back under a
    new id before SAI-721: that one is at its path, or Sai does not know the path of one of them."""
    ids, find = set(source_ids), library._find_source
    names = {_document_name(source, find) for sid in ids if (source := find(sid)) is not None}
    rows = library._stored_rows()
    same = {sid for sid in library._current_map(rows) if _document_name(find(sid), find) in names}
    same = same.union(*(one for one in path_files(library) if not one.isdisjoint(ids)))
    left = [sid for sid in _left(library, same, unused=True) if sid not in ids]
    if not left:
        return []
    originals, out = _Originals(library), left_out(library, left)
    other = _OtherFiles(library, rows)
    in_use: dict[str, list[str]] = {}
    for sid in library._active_ids() - library.withdrawn_ids(library.workspace_id):
        for sha in originals.shas(sid):
            in_use.setdefault(sha, []).append(sid)

    def has_no_stand_in(sid: str) -> bool:
        others = [one for sha in originals.shas(sid) for one in in_use.get(sha, ())]
        return not others or sid in same or other.all(sid, others)

    return [sid for sid in left if sid not in out and has_no_stand_in(sid)]


def drive_files_back(library: Any) -> set[str]:
    """The Google Drive files that left as Personal, or came in so, and whose Personal has ended."""
    rows = library._current_map(library._stored_rows())
    left = {
        sid: drive_file(library._find_source(sid)) for sid, row in rows.items() if row.get("reason") == RECLASSIFIED
    }
    left = {sid: name for sid, name in left.items() if name and rows[sid].get("withdrawn")}
    out = left_out(library, left) if left else {}
    return {name for sid, name in left.items() if sid not in out}


def personal_only(library: Any) -> PersonalOnly:
    """For one request: it reads the choices once."""
    return PersonalOnly(library)
