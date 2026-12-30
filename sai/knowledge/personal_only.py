"""What is not shown because only files the person called Personal gave it (ADR-156). Every surface that names a concept
or shows a change asks `personal_only`. Nothing stored changes, so a file called Knowledge again brings it all back."""

from __future__ import annotations

from collections.abc import Iterable
from functools import cached_property
from typing import Any

from sai.changes import PERSONAL_CONTEXT_CHANGED, SOURCE_IMPORTED
from sai.cognition.candidates import CandidateKind, KnowledgeCandidate
from sai.cognition.projection import recent_changes_summary
from sai.cognition.universe import UniverseRef
from sai.knowledge.independence import KeyResolver
from sai.knowledge.ingestion.stored import PERSONAL
from sai.knowledge.library_fields import refs
from sai.knowledge.taken_away import left_out

#: The name of a Personal file in a change row. The screen shows its own words for a row with `personal`.
PERSONAL_FILE = "a personal file"
_TARGETS = ("source_ref", "target_ref")


def _born_without_source(candidate: KnowledgeCandidate) -> bool:
    """The person said it, or a conversation did. A file that gave it later is one more source, not the only one."""
    born = candidate.provenance or {}
    return "source_refs" in born and not born["source_refs"] and not born.get("source_ref")


class PersonalOnly:
    def __init__(self, library: Any) -> None:
        self._library = library
        self._resolver = KeyResolver(find=library._find_source)
        #: A withdrawal that has not finished, and a document whose collection file cannot be read, count as Personal.
        self._leaving: frozenset[str] = library.leaving(library.workspace_id)
        self.sources = self._personal({*library._current_map(), *library._active_ids()}) | self._leaving

    def _personal(self, source_ids: Iterable[str]) -> set[str]:
        return {str(sid) for sid, choice in left_out(self._library, source_ids).items() if choice == PERSONAL}

    @cached_property
    def _refs(self) -> set[str]:
        """The keys that only Personal files carry. One that a deleted or turned-off file carries too is not in it."""
        if not self.sources:
            return set()
        find = self._library._find_source
        keys = {key for sid in self.sources for key in refs(sid, find(sid))}
        gone: set[str] = self._library.withdrawn_refs(self._library.workspace_id)
        return (keys & gone) | self._leaving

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
        concepts = [row for row in rows if row.kind is CandidateKind.CONCEPT]
        own = {(row.metadata or {}).get("merged_into") or row.id for row in concepts if _born_without_source(row)}
        for row in concepts:
            only = row.id not in own and self._only(self._resolver.candidate_refs(row))
            (hidden if only else shown).update({row.id, str((row.payload or {}).get("id") or row.id)})
        for bundle in library.knowledge.list_bundles(scope_id=library.workspace_id) if library.knowledge else []:
            for concept in bundle.concepts:
                (hidden if self._only(self._resolver.keys(concept.source_refs)) else shown).add(concept.id)
        return hidden - shown, shown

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
        return [row for row in rows if not self._refs or not self._hides(row)]

    def nodes(self, nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The star map's nodes that are shown, each without the history that a Personal file wrote on it."""
        if not self._refs:
            return nodes

        def hidden(stored_id: Any) -> bool:
            row = self._library.candidates.get(str(stored_id or ""))
            return row is not None and self._hides(row)

        shown = [node for node in nodes if not hidden(node.get("id"))]
        for node in shown:
            history = [one for one in node.get("growth_history") or [] if not hidden(one.get("record_id"))]
            if len(history) != len(node.get("growth_history") or []):
                node.update(growth_history=history, recent_changes=recent_changes_summary(history) or "")
        return shown

    def _hides_change(self, row: dict[str, Any]) -> bool:
        """A concept that is no longer stored is judged by the sources its row names."""
        subject = str(row.get("subject_id"))
        if subject in self._hidden:
            return True
        return (
            row.get("subject_kind") == "concept"
            and subject not in self._concepts[1]
            and self._only(row.get("refs") or [])
        )

    def changes(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Change-log rows as they are shown: none about a hidden concept, and a Personal file by no name."""
        about = {str(row.get("subject_id")) for row in rows if row.get("subject_kind") == "source"}
        personal = self.sources | self._personal(about - self.sources)
        if not personal:
            return rows
        find = self._library._find_source
        titles = {str(source.title) for source in map(find, personal) if source is not None}
        out = []
        for row in rows:
            kind, subject = row.get("kind"), str(row.get("subject_id"))
            if self._hides_change(row):
                continue
            head, _, name = str(row.get("summary") or "").partition(": ")
            if kind == SOURCE_IMPORTED and subject in personal:
                row = {**row, "summary": f"Imported: {PERSONAL_FILE}", "personal": True}
            elif kind == PERSONAL_CONTEXT_CHANGED and name in titles:
                row = {**row, "summary": f"{head}: {PERSONAL_FILE}"}
            out.append(row)
        return out


def personal_only(library: Any) -> PersonalOnly:
    """For one request: it reads the choices once."""
    return PersonalOnly(library)
