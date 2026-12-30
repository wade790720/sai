"""Workspace library: the imported originals of one Workspace.

`shelves.jsonl` is append-only. It records that a source is in the library, the Owner's display
name, `withdrawn` and `off`. It stores no classification: a source's region (主區域) is derived at read
time from the regions and placements (`sai.knowledge.primary_region`). Owner rows stay current
no matter what `by: sai` writes afterwards. Originals are not modified.
"""

from __future__ import annotations

import json
import posixpath
import threading
from collections import Counter
from collections.abc import Callable, Iterable
from datetime import datetime, timezone
from functools import partial
from pathlib import Path
from typing import Any

from sai.changes import LIBRARY_RESTRUCTURED, record_change
from sai.cognition.projection import display_title
from sai.jsonl_store import append_jsonl_line, read_jsonl_safe
from sai.knowledge.independence import KeyResolver, source_independence_key
from sai.knowledge.ingestion.stored import Choices, CollectionBusy, ShelfLogBusy, Unread, record_of
from sai.knowledge.library_fields import kind_of, quality_of, refs, regions_of
from sai.knowledge.library_lineage import WITHDRAWN_ROOT, build_lineage_index, imported_at, root_key
from sai.knowledge.library_staging import StagedSources, read_bundle_source
from sai.knowledge.models import Source
from sai.knowledge.personal_only import personal_only
from sai.knowledge.primary_region import UNPLACED, RegionIndex, build_region_index
from sai.knowledge.shelf_marks import SHELF_VERSION, ShelfMarks
from sai.knowledge.taken_away import (
    ARRIVED_OFF,
    TURNED_OFF,
    left_out,
    listed_apart,
    newer_version,
    older_elsewhere,
    the_same_file,
    with_drive_copies,
)
from sai.knowledge.workspace_store import safe_scope_dir
from sai.runtime.source_passage import Headed, headed
from sai.text_fold import fold_script
from sai.vocabulary import REJECTED_STATUS

CITED_BY_LIMIT = 20


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _one_label(value: Any) -> str:
    return " ".join(str(value or "").split())


def _declared_workspace(source: Any) -> str | None:
    notes = str(getattr(source, "notes", None) or "")
    marker = "requested_destination="
    for part in notes.split(";"):
        part = part.strip()
        if not part.startswith(marker):
            continue
        kind, sep, workspace_id = part[len(marker):].partition(":")
        if sep and kind == "workspace" and workspace_id:
            return workspace_id
    return None


def source_folder(source: Any) -> str:
    """The folder the original was imported from (來源資料夾). A fact about the original, not a class."""
    meta = getattr(source, "metadata", None) or {}
    path = str(meta.get("collection_path") or "").replace("\\", "/")
    parent = posixpath.dirname(path).strip("/") if path else ""
    if parent and parent != ".":
        return _one_label(parent)
    return _one_label(meta.get("collection_folder") or "") or _one_label(meta.get("collection_root") or "")


def _mentioned(obj: Any, found: set[str]) -> None:
    if isinstance(obj, dict):
        found.update(v for v in (obj.get("source_id"), obj.get("source_ref")) if isinstance(v, str))
        for v in obj.values():
            _mentioned(v, found)
    elif isinstance(obj, list):
        for v in obj:
            _mentioned(v, found)


class Library:
    """The library of one Workspace. A foreign source id is absent."""

    def __init__(
        self,
        workspace_id: str,
        *,
        root: Path,
        knowledge: Any = None,
        placements: Any = None,
        domains: Any = None,
        candidates: Any = None,
        conversations: Any = None,
        staging_root: Path | None = None,
    ) -> None:
        from sai.knowledge.ingestion.pipeline import default_staging_root

        self.workspace_id = workspace_id
        self.root = Path(root)
        self.file = safe_scope_dir(self.root, workspace_id) / "library" / "shelves.jsonl"
        self.marks = ShelfMarks(self.file, workspace_id)
        self.knowledge = knowledge
        self.placements = placements
        self.domains = domains
        self.candidates = candidates
        self.conversations = conversations
        self.staging_root = Path(staging_root) if staging_root is not None else default_staging_root()
        self._staged = StagedSources(workspace_id, self.staging_root)
        self._lock = threading.RLock()
        self._cache: dict[str, Source] = {}
        self.aliases: Any = None
        #: The sources called Personal whose withdrawal has not finished. Every read takes them as withdrawn.
        self.leaving: Callable[[str], frozenset[str]] = lambda _workspace_id: frozenset()
        #: The collection files that cannot be read. Their documents are in `leaving` too.
        self.unread: Callable[[str], Unread] = lambda _workspace_id: Unread([], set())
        #: The SHA-256 of the original of each run a collection staged, one whose file cannot be read or is gone too.
        self.held: Callable[[str], dict[str, str]] = lambda _workspace_id: {}
        #: Where each run came in, and where it came back after Personal (`KeptFiles.paths`).
        self.paths: Callable[[str], dict[str, tuple[str, str, float]]] = lambda _workspace_id: {}
        #: The route the person chose for each SHA-256, knowledge or personal, and its place here (`marks`).
        self.choices: Callable[[str], Choices] = lambda _workspace_id: Choices({}, {}, {}, {})
        #: Those of these SHA-256 whose file a Drive import without one can be made from, or None (HeldOriginals).
        self.drive_original: Callable[[Any, Iterable[str]], set[str] | None] = lambda _source, _shas: None
        #: Those of these SHA-256 whose file has the size of this PDF from Drive (HeldOriginals.same_size).
        self.same_size: Callable[[Any, Iterable[str]], set[str]] = lambda _source, _shas: set()
        self.gone_concepts: Callable[[], set[str]] = set  # GrowthService.concepts_taken_away
        self.picked: dict[str, frozenset[str]] = {}  # what `keep_original` was told since the start
        #: Every note of 關於你, those that a file called Personal became among them.
        self.notes: Callable[[str], list[Any]] = lambda _workspace_id: []
        self.archive_export: Any = None

    def _publish_archive(self) -> None:
        """Ask for the folder copy soon, so an import of many files plans the folder once."""
        if self.archive_export is not None:
            self.archive_export.request_sync(library_changed=True)

    def _unpublish_archive(self) -> None:
        """Bring the folder in line before returning: the copy of a withdrawn source must not outlive the call."""
        if self.archive_export is not None:
            self.archive_export.sync()

    def on_staged(self, run: Any, *, workspace_id: str) -> dict[str, Any] | None:
        """Record a collection item that just staged. Called before activation."""
        if workspace_id != self.workspace_id:
            return None
        art = Path(str(getattr(run, "artifact_dir", "") or ""))
        source = read_bundle_source(art / "staged_bundle.yaml")
        if source is None:
            return None
        return self.add(source, reason="intake")

    def on_promoted(self, bundle: Any) -> list[dict[str, Any]]:
        """Record each promoted source that the library does not know yet."""
        scope = getattr(bundle, "scope", None)
        if getattr(scope, "id", None) != self.workspace_id:
            return []
        kind = getattr(scope, "kind", None)
        kind_value = kind.value if kind is not None and hasattr(kind, "value") else str(kind or "")
        if kind_value != "workspace":
            return []
        added = []
        for source in getattr(bundle, "sources", None) or []:
            row = self.add(source, reason="promote")
            if row is not None:
                added.append(row)
        return added

    def add(self, source: Any, *, reason: str = "") -> dict[str, Any] | None:
        """Put a source in the library. A source that already has a row is left as it is."""
        with self._lock:
            record = source if not isinstance(source, str) else self._find_source(source)
            if record is None or not self._belongs(record):
                return None
            self._cache[record.id] = record
            current = self._current(record.id)
            if current is not None:
                return current
            row = self._append(record.id, by="sai", reason=reason)
        self._publish_archive()
        return row

    def withdraw(self, source_id: str, *, reason: str) -> dict[str, Any] | None:
        """The Owner took a source off the library, also without an import row. Append-only: a later row hides it."""
        with self._lock:
            current = self._current(source_id, self._stored_rows())
            if (current or {}).get("withdrawn") or (current is None and self._find_source(source_id) is None):
                return current
            row = self._append(source_id, by="owner", reason=reason, withdrawn=True)
        self._unpublish_archive()
        return row

    def restore(self, source_id: str, *, withdrawn_for: str, reason: str) -> dict[str, Any] | None:
        """Put back a source withdrawn for `withdrawn_for`; one deleted by the Owner, or visible, is left (None)."""
        with self._lock:
            current = self._current(source_id)
            if current is None or not current.get("withdrawn") or current.get("reason") != withdrawn_for:
                return None
            row = self._append(source_id, by="owner", reason=reason)
        self._publish_archive()
        return row

    def off_ids(self, rows: list[dict[str, Any]] | None = None) -> set[str]:
        """The sources the person turned off (ADR-138): still in the Library, not in use."""
        rows = [r for r in (self._rows() if rows is None else rows) if "off" in r or r.get("withdrawn")]
        last = {str(row["source_id"]): bool(row.get("off")) for row in rows}
        return {sid for sid, off in last.items() if off}

    def set_off(self, source_ids: list[str], off: bool, arrived: bool = False) -> None:
        """`arrived`: the sources come in now, so the mark is Sai's. 停用 gives a source without a row one first."""
        with self._lock:
            known = self._current_map(self._stored_rows())
            for sid in source_ids:
                reason = "turned_on" if not off else TURNED_OFF if sid in known and not arrived else ARRIVED_OFF
                self._append(sid, by="owner", reason=reason, off=off, copies=source_ids if off else ())

    def _unshelved(self, rows: dict[str, dict[str, Any]]) -> list[Source]:
        """The sources in use that have no row here: writing it failed when they were imported."""
        found = self.knowledge.list_sources(scope_id=self.workspace_id) if self.knowledge is not None else []
        return [source for source in found if source.id not in rows and self._belongs(source)]

    def document_ids(self, source_id: str) -> list[str]:
        """Every visible id of the document this id belongs to: its revisions and same-bytes copies."""
        index = self._lineage_index()
        rows = self._current_map()
        unshelved = self._unshelved(rows)

        def root_of(sid: str, source: Any) -> str:
            if sid in index["roots"]:
                return index["roots"][sid]
            return root_key(sid, getattr(source, "metadata", None) or {}, rows, self._find_source)

        given = next((s for s in unshelved if s.id == source_id), None)
        root = root_of(source_id, given if given is not None else self._find_source(source_id))
        ids = [sid for sid, row in rows.items() if not row.get("withdrawn") and index["roots"].get(sid, sid) == root]
        ids += [s.id for s in unshelved if s.id not in ids and root_of(s.id, s) == root]
        return ids if source_id in ids else [source_id, *ids]

    def hidden_rows(self) -> dict[str, dict[str, Any]]:
        """The shelf rows of the sources that only an unreadable collection file hides."""
        unread = self.unread(self.workspace_id)
        rows = self._current_map(self._stored_rows()) if unread.ids else {}
        return {sid: row for sid, row in rows.items() if unread.hides(sid) and not row.get("withdrawn")}

    def taken_away(self, source_ids: Iterable[str]) -> set[str]:
        """Those of these sources that no model may read: the person turned them off, deleted them, withdrew them or
        called their bytes Personal. A withdrawn one stays out until its row is followed by another, also when a later
        choice of Knowledge lets its bytes in again: no list shows it."""
        ids = set(source_ids)
        return ids & (left_out(self, ids).keys() | self.withdrawn_ids(self.workspace_id))

    def all_taken_away(self) -> set[str]:
        """`taken_away` for every source of this Workspace."""
        return self.taken_away({*self._current_map(), *self._active_ids()})

    def whole_document(self, source_id: str, personal: bool = False) -> list[str]:
        """Every id that leaves when the person takes this document away: `_linked_ids`, and what Google Drive brought
        in of the same original or the same Drive file. `personal`: they call it Personal."""
        return with_drive_copies(self, source_id, self._linked_ids, personal)

    def _linked_ids(self, source_id: str) -> list[str]:
        """`document_ids` as it is with every collection file there and readable: also the versions and same-bytes
        copies in `hidden_rows`, a visible copy that only a hidden version links, and a visible copy that a later import
        of the same bytes could not know, because its collection file was gone. Of such a copy only itself: its other
        versions have other bytes. What the person takes away asks this, so nothing of it stays or comes back."""
        hidden = self.hidden_rows()  # first: a lock that ends after this only adds to document_ids
        document = self.document_ids(source_id)
        held = self.held(self.workspace_id)
        shas = {held.get(sid.removeprefix("source.ingest.")) for sid in document} - {None}
        ids = document + [
            sid
            for sid, row in self._current_map().items()
            if sid not in document and not row.get("withdrawn") and held.get(sid.removeprefix("source.ingest.")) in shas
        ]
        if not hidden:
            return ids
        rows = self._current_map() | hidden
        rows |= {source.id: {} for source in self._unshelved(rows)}
        roots = build_lineage_index(rows, self._find_source)["roots"]
        mine = {roots.get(sid) for sid in document} - {None}
        return ids + [
            sid
            for sid, root in roots.items()
            if sid not in ids
            and (root in mine or (sid in hidden and held.get(sid.removeprefix("source.ingest.")) in shas))
        ]

    def delete_impact(self, source_id: str) -> dict[str, Any] | None:
        """What deleting this source's document would affect. Reads only.

        None when the id is unknown here. `already_deleted` when the Owner deleted it before. CollectionBusy when
        only an unreadable collection file hides it: it is not deleted, and it comes back.
        Counts: refined documents of the document, claims whose evidence cites it, concepts grown from it.
        """
        with self._lock:
            if source_id in self.hidden_rows():
                raise CollectionBusy(record_of(source_id))
            current = self._current(source_id)
            if current is not None and current.get("withdrawn"):
                return {"source_id": source_id, "already_deleted": True}
            if not self._visible(source_id):
                return None
            ids = self.whole_document(source_id)
        from sai.knowledge.claims import ClaimStore
        from sai.runtime import refine as refine_mod

        evidence_of = ClaimStore.for_library(self)._load().evidence_of
        concepts = {c["id"] for sid in ids for c in self._grown(sid, self._find_source(sid))[0]}
        return {
            "source_id": source_id,
            "already_deleted": False,
            "title": self.display_title(source_id),
            "ids": ids,
            "refined": sum(1 for flag in refine_mod.source_flags(self, ids).values() if flag and not flag["as_is"]),
            "claims": sum(1 for evs in evidence_of.values() if any(e.ref.source_id in ids for e in evs)),
            "concepts": len(concepts),
        }

    def delete(self, source_id: str, same: Iterable[str] = ()) -> dict[str, Any] | None:
        """The Owner deletes a source: its whole document (every revision and same-bytes copy, also one that an
        unreadable collection file hides) is withdrawn.

        One withdrawn row per id, appended. The original's bytes, segments, claims and concepts stay on
        disk. A restore would append an Owner row without `withdrawn` for the same ids. Each row names all the ids, so
        the first one is the whole delete: an error before it changes nothing, and one after it leaves nothing in use.
        `same`: the PDFs from Google Drive that the person says are this document (`the_same_file`).
        """
        try:
            with self._lock:
                impact = self.delete_impact(source_id)
                if impact is None or impact["already_deleted"]:
                    return impact
                with the_same_file(self, source_id, same):
                    ids = self.whole_document(source_id)
                    for sid in ids:
                        self._append(sid, by="owner", reason="deleted", withdrawn=True, copies=ids)
        finally:
            self._unpublish_archive()
        return {**impact, "ids": ids, "deleted": ids}

    def withdrawn_ids(self, workspace_id: str) -> set[str]:
        if workspace_id != self.workspace_id:
            return set()
        return {sid for sid, row in self._current_map().items() if row.get("withdrawn")}

    def withdrawn_refs(self, workspace_id: str) -> set[str]:
        """The ids the person took away plus every key (independence key, stored folder key) only they carry.

        Chat retrieval leaves out a source with one of these ids, and a Knowledge object whose
        source_refs are all in this set. A key a visible source still carries is not in it, except the id of a
        source that is leaving: its text is still indexed, and a later version can carry that id as its key.
        """
        if workspace_id != self.workspace_id:
            return set()
        rows = self._current_map()
        out = self.all_taken_away() | {sid for sid, row in rows.items() if row.get("withdrawn")}
        if not out:
            return set()
        gone: set[str] = set()
        kept: set[str] = set()

        def keys(sid: str, source: Any) -> set[str]:
            meta = (getattr(source, "metadata", None) or {}) if source is not None else {}
            return {k for k in (sid, source_independence_key(meta, sid), str(meta.get("independence_key") or "")) if k}

        for sid in rows:
            (gone if sid in out else kept).update(keys(sid, self._find_source(sid)))
        if self.knowledge is not None:
            for source in self.knowledge.list_sources(scope_id=self.workspace_id):
                if source.id not in rows:
                    (gone if source.id in out else kept).update(keys(source.id, source))
        return (gone - kept) | self.leaving(workspace_id)

    def move_to_region(self, source_id: str, region_id: str) -> dict[str, Any] | None:
        """The Owner moves a source: one Owner placement on the region.

        When the old primary region was also an Owner placement, that placement is detached,
        so one source never holds two Owner placements. None when the source is unknown here.
        The placement is on the document: a move on an older revision id writes it on the latest
        revision, and a later revision keeps it. `source_id` in the result is the id written.
        """
        if self.placements is None or self.domains is None:
            raise ValueError("regions_unavailable")
        region = self.domains.get(str(region_id or ""), workspace_id=self.workspace_id)
        if region is None or region.lifecycle == REJECTED_STATUS:
            raise ValueError("region_not_found")
        with self._lock:
            if not self._visible(source_id):
                return None
            source_id = self.latest_version(source_id)
            if self._current(source_id) is None:
                self.add(source_id, reason="move")
            index = self.region_index()
            before = index.owner_placement.get(source_id)
            if before is not None and index.primary.get(source_id) == region.id:
                return {"source_id": source_id, "placement": self.placements.get(before).to_safe_dict(),
                        "detached": None}
            placement = self.placements.attach(workspace_id=self.workspace_id, knowledge_ref=source_id,
                                               domain_ref=region.id, by="owner", reason="moved in the library")
            detached = self.placements.detach(before, by="owner", reason="moved in the library") if before else None
            record_change(
                LIBRARY_RESTRUCTURED, subject_kind="source", subject_id=source_id,
                summary=f"Moved to {region.display_name or region.label}", tenant_id=self.workspace_id,
            )
        self._publish_archive()
        return {"source_id": source_id, "placement": placement.to_safe_dict(),
                "detached": detached.id if detached else None}

    def latest_version(self, source_id: str) -> str:
        for row in reversed(self._chain(source_id)):
            if self._visible(row["id"]):
                return row["id"]
        return source_id

    def replaced_ids(self, source_id: str) -> list[str]:
        """The other ids of this document whose text `source_id` replaces. A newer version is not one."""
        return [sid for sid in self.document_ids(source_id) if sid not in (source_id, self.latest_version(source_id))]

    def carry_names(self, old_id: str, new_id: str) -> None:
        """A re-read keeps the Owner's title and aliases. An alias is unique, so it moves."""
        with self._lock:
            titles = self._owner_titles()
            if old_id in titles and new_id not in titles:
                self._append(new_id, by="owner", reason="reread", title=titles[old_id])
        if self.aliases is None:
            return
        for row in self.aliases.list_for_source(workspace_id=self.workspace_id, source_id=old_id):
            self.aliases.move(workspace_id=self.workspace_id, alias_id=row.alias_id, source_id=new_id, actor="reread")

    def rename(self, source_id: str, title: str) -> dict[str, Any] | None:
        """Owner rename of the display name. The original title is untouched.

        Returns {"shelf": row, "old_title": name before} or None when the source is unknown here.
        """
        from sai.knowledge.library_reorg import MAX_TITLE

        label = _one_label(title)
        if not label:
            raise ValueError("title_required")
        if len(label) > MAX_TITLE:
            raise ValueError("title_too_long")
        with self._lock:
            if not self._visible(source_id):
                return None
            old = self.display_title(source_id)
            row = self._current(source_id) or self.add(source_id, reason="rename")
            if row is None:
                return None
            if label == old:
                return {"shelf": row, "old_title": None}
            new = self._append(source_id, by="owner", reason="rename", title=label)
        self._publish_archive()
        return {"shelf": new, "old_title": old}

    def display_title(self, source_id: str, source: Any = None, titles: dict[str, Any] | None = None) -> str:
        """The last Owner-approved display name, else the source title. Later moves keep it."""
        titles = self._owner_titles() if titles is None else titles
        if source_id in titles:
            return str(titles[source_id])
        if source is None:
            source = self._find_source(source_id)
        return source.title if source is not None else source_id

    def _owner_titles(self, rows: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        return {row["source_id"]: row["title"] for row in (self._rows() if rows is None else rows)
                if isinstance(row["source_id"], str) and row.get("by") == "owner" and row.get("title")}

    def _alias_map(self) -> dict[str, list[str]]:
        if self.aliases is None:
            return {}
        latest: dict[str, Any] = {}
        for alias in self.aliases.history(workspace_id=self.workspace_id):
            latest[alias.alias_id] = alias
        found: dict[str, list[str]] = {}
        for alias in latest.values():
            if alias.active:
                found.setdefault(alias.source_id, []).append(alias.alias)
        return found

    def region_index(self, shelves: dict[str, dict[str, Any]] | None = None) -> RegionIndex:
        shelves = self._current_map() if shelves is None else shelves
        keyed = [(sid, refs(sid, self._find_source(sid))) for sid, row in shelves.items() if not row.get("withdrawn")]
        resolver = KeyResolver(find=self._find_source)
        versions = {row["id"]: [r["id"] for r in chain]
                    for chain in self._lineage_index()["chains"].values() if len(chain) > 1 for row in chain}
        return build_region_index(self.workspace_id, keyed, domains=self.domains, placements=self.placements,
                                  candidates=self.candidates, candidate_refs=resolver.candidate_refs,
                                  versions=versions)

    def _catalog(self, rows: list[dict[str, Any]]) -> tuple[list[str], dict[str, dict[str, Any]], dict[str, Any], RegionIndex]:
        shelves = self._current_map(rows)
        index = self._lineage_index()
        ids = [sid for sid, row in shelves.items() if not row.get("withdrawn")]
        return ids, shelves, index, self.region_index(shelves)

    def tree(self) -> dict[str, Any]:
        """Region groups, then the 未歸屬 group last. Counts are document roots (LIB-IDEAL-002).

        Regions are ordered by how many documents they hold, then by creation. A region with no
        source still shows, so the Library and the star map list the same regions.
        """
        rows = self._rows()
        ids, _shelves, index, regions = self._catalog(rows)
        titles = self._owner_titles(rows)
        members: dict[str | None, list[str]] = {}
        for sid in ids:
            if sid not in index["hidden"]:
                members.setdefault(regions.primary.get(sid), []).append(sid)

        def group(region_id: str | None, name: str) -> dict[str, Any]:
            sids = members.get(region_id, [])
            return {"region_id": region_id, "name": name,
                    "count": len({index["roots"].get(sid, sid) for sid in sids}),
                    "sources": [{"id": sid, "title": self.display_title(sid, titles=titles)} for sid in sids]}

        rank = {dom_id: i for i, dom_id in enumerate(regions.names)}
        groups = sorted((group(dom_id, name) for dom_id, name in regions.names.items()),
                        key=lambda g: (-g["count"], rank[g["region_id"]]))
        return {"groups": [*groups, group(None, UNPLACED)]}

    def earliest_shelved_at(self) -> str | None:
        rows = self._rows()
        gone = {source_id for source_id, row in self._current_map(rows).items() if row.get("withdrawn")}
        stamps = [str(row["at"]) for row in rows if row.get("at") and str(row["source_id"]) not in gone]
        return min(stamps) if stamps else None

    def list_sources(self, *, region_id: str = "", q: str = "") -> list[dict[str, Any]]:
        """Arrival order. `region_id` keeps the sources whose primary region it is.

        Search matches the display name, the original title, an alias (an old name), or the text.
        """
        # INGEST-CLEAN-001: Traditional and Simplified match each other; what is shown stays as written.
        query = fold_script(q).casefold().strip()
        active = self._active_ids()
        aliases = self._alias_map() if query else {}
        found = []
        # LIB-IDEAL-002: the latest version of each document only; older versions open from its page.
        # Search also finds a hidden same-bytes copy, by its own name or path only (its text is the
        # first copy's, which search already finds).
        rows = self._rows()
        ids, shelves, index, regions = self._catalog(rows)
        shared = self._list_context(rows)
        shared["regions"] = regions
        for source_id in ids:
            if source_id in index["superseded"] or (source_id in index["hidden"] and not query):
                continue
            if region_id and regions.primary.get(source_id) != region_id:
                continue
            source = self._find_source(source_id)
            item = self._list_item(source_id, shelves[source_id], source, active, shared)
            if query:
                names = [item["title"], item["original_title"], *aliases.get(source_id, [])]
                if source_id in index["hidden"]:
                    names.append(str(((getattr(source, "metadata", None) or {}) if source is not None else {})
                                     .get("collection_path") or ""))
                by_name = any(query in fold_script(name).casefold() for name in names)
                if source_id in index["hidden"] and not by_name:
                    continue
                if not by_name and query not in fold_script(self._text(source_id)).casefold():
                    continue
            found.append(item)
        return found

    def content_hash(self, source_id: str) -> str | None:
        """The content hash of a visible source, without building its page."""
        if not self._visible(source_id):
            return None
        source = self._find_source(source_id)
        return ((getattr(source, "metadata", None) or {}) if source is not None else {}).get("content_hash")

    def head(self, source_id: str) -> dict[str, Any] | None:
        """The id, display name and content hash of a source `page` would show, without building its page."""
        if not self._visible(source_id):
            return None
        source = self._find_source(source_id)
        meta = (getattr(source, "metadata", None) or {}) if source is not None else {}
        return {
            "id": source_id,
            "title": self.display_title(source_id, source),
            "content_hash": meta.get("content_hash"),
        }

    def page(self, source_id: str) -> dict[str, Any] | None:
        if not self._visible(source_id):
            return None
        source = self._find_source(source_id)
        row = self._current(source_id)
        regions = self.region_index()
        text = self._text(source_id).strip()
        concepts, candidates = self._grown(source_id, source)
        from sai.runtime.safe_source import safe_url

        raw_uri = getattr(source, "uri", None) if source is not None else None
        url = safe_url(raw_uri)
        meta = (getattr(source, "metadata", None) or {}) if source is not None else {}
        envelope = meta.get("source_envelope")
        from_chat = isinstance(envelope, dict) and envelope.get("provider") == "CONVERSATION"
        citing = self._answers_citing(source_id)
        return {
            "id": source_id,
            "title": self.display_title(source_id, source),
            "original_title": source.title if source is not None else source_id,
            "refs": refs(source_id, source),
            "content_hash": meta.get("content_hash"),
            "same_bytes_as": meta.get("same_bytes_as")
            if meta.get("same_bytes_as") and self._visible(str(meta["same_bytes_as"]))
            else None,
            "revisions": self.revisions(source_id, meta),
            "restored_from": meta.get("restored_from"),
            "same_content": [
                {
                    "id": sid,
                    "title": self.display_title(sid),
                    "path": str((getattr(self._find_source(sid), "metadata", None) or {}).get("collection_path") or ""),
                }
                for sid in self._lineage_index()["copies_of"].get(source_id, [])
            ],
            "source_kind": kind_of(source),
            "summary": text[:400],
            "original": {
                "uri": url,
                "location": "CONVERSATION" if from_chat else ("WEB" if url else "LOCAL_FILE") if raw_uri else None,
            },
            "concepts": concepts,
            "candidates": candidates,
            "citation_count": len(citing),
            "cited_by": self._cited_rows(citing[:CITED_BY_LIMIT]),
            **regions_of(regions, source_id),
            "source_folder": source_folder(source),
            "active": source_id in self._active_ids(),
            "off": source_id in self.off_ids(),
            "newer": newer_version(self, source_id),
            "imported_at": imported_at(source, row),
            "text_quality": quality_of(source, text),
            "unread_chars": int(meta.get("unread_chars") or 0),
        }

    def revisions(self, source_id: str, meta: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        """The revision chain this source is in (LIB-IDEAL-002), oldest first.

        A chain is the first version's id (its lineage) plus every source that names it
        as lineage. Each version keeps its own id, text and segments. Nothing is replaced.
        """
        chain = [dict(row, current=row["id"] == source_id) for row in self._chain(source_id, meta)]
        return chain if len(chain) > 1 else []

    def _chain(self, source_id: str, meta: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        index = self._lineage_index()
        if meta is None:
            meta = getattr(self._find_source(source_id), "metadata", None) or {}
        lineage = index["lineage_of"].get(source_id) or str(meta.get("lineage") or source_id)
        found: list[dict[str, Any]] = index["chains"].get(lineage, [])
        return found

    def one_per_document(self, source_ids: list[str]) -> list[str]:
        """Requested ids with one id per document root: the latest requested version (a copy
        ranks as the version it copies); on a tie, the first requested. Order is kept."""
        index = self._lineage_index()
        best: dict[str, tuple[int, int, str]] = {}
        for position, sid in enumerate(source_ids):
            root = index["roots"].get(sid, sid)
            rank = index["rank"].get(sid, 1)
            if root not in best or (rank, -position) > best[root][:2]:
                best[root] = (rank, -position, sid)
        keep = {sid for _r, _p, sid in best.values()}
        out: list[str] = []
        for sid in source_ids:
            if sid in keep and sid not in out:
                out.append(sid)
        return out

    def document_root(self, source_id: str) -> str:
        """The first version of the document this id is a version or a same-bytes copy of."""
        return self._lineage_index()["roots"].get(source_id, source_id).removeprefix(WITHDRAWN_ROOT)

    def _lineage_index(self) -> dict[str, Any]:
        try:
            stat = self.file.stat()
            key: Any = (stat.st_mtime_ns, stat.st_size, self.leaving(self.workspace_id))
        except OSError:
            key = None
        cached = getattr(self, "_lineage_cache", None)
        if cached is not None and key is not None and cached[0] == (key, len(self._cache)):
            return cached[1]
        apart, off, older = partial(listed_apart, self), self.off_ids(), older_elsewhere(self)
        index = build_lineage_index(self._current_map(), self._find_source, apart, off, older)
        self._lineage_cache = ((key, len(self._cache)), index)
        return index

    def segments(self, source_id: str) -> list[Any]:
        """The source's segments: active ones, else the staged segments.jsonl (same checks as _text)."""
        if self.knowledge is not None:
            active = list(self.knowledge.get_segments(source_id, scope_id=self.workspace_id))
            if active:
                return active
        path = self._staged.file(source_id, "segments.jsonl")
        source = self._find_source(source_id)
        if path is None or source is None or not self._belongs(source):
            return []
        rows, _stats = read_jsonl_safe(path)
        return [row for row in rows if isinstance(row, dict)]

    def locate(self, source_id: str, quote: Any) -> dict[str, Any] | None:
        """{segment_id, page} of the first segment that says this quote itself, not as a rumour, question or
        condition. Else None. page is None outside a PDF."""
        from sai.cognition.grounding import SourceMaterial, check_support

        for seg in self.segments(source_id):
            row = seg if isinstance(seg, dict) else vars(seg)
            text = SourceMaterial(id="s", ref="s", title="", authority="", kind="", text=str(row.get("text") or ""))
            if check_support("", "s", quote, [text])[0]:
                page = row.get("page")
                return {"segment_id": row["id"], "page": page if isinstance(page, int) else None}
        return None

    def citation_count(self, source_id: str) -> int:
        """Assistant messages in this Workspace that cite the source, one per message."""
        return self._citation_counts()[source_id]

    def _citation_counts(self) -> Counter[str]:
        counts: Counter[str] = Counter()
        for _message, cited in self._citing_messages():
            counts.update(cited)
        return counts

    def _answers_citing(self, source_id: str) -> list[Any]:
        hits = [m for m, cited in self._citing_messages() if source_id in cited]
        hits.reverse()
        hits.sort(key=lambda m: m.created_at, reverse=True)
        return hits

    def _cited_rows(self, messages: list[Any]) -> list[dict[str, Any]]:
        from sai.runtime.conversation import ThreadStatus

        rows = []
        for message in messages:
            thread = self.conversations.get_thread(message.thread_id) if self.conversations is not None else None
            deleted = thread is None or thread.status == ThreadStatus.DELETED.value
            rows.append({
                "thread_id": message.thread_id,
                "message_id": message.id,
                "title": "" if deleted else thread.title,
                "created_at": message.created_at,
                "deleted": deleted,
            })
        return rows

    def _citing_messages(self) -> list[tuple[Any, set[str]]]:
        if self.conversations is None:
            return []
        out = []
        for message in self.conversations.all_messages(self.workspace_id):
            if str(message.role).upper() != "ASSISTANT":
                continue
            meta = message.metadata or {}
            cited: set[str] = set()
            _mentioned(meta.get("citations"), cited)
            if cited:
                out.append((message, cited))
        return out

    def _linked_candidates(self, keys: set[str]) -> list[Any]:
        if self.candidates is None or not keys:
            return []
        from sai.cognition.universe import UniverseRef

        owner = UniverseRef.for_workspace(self.workspace_id)
        resolver = KeyResolver(find=self._find_source)
        rows = self.candidates.list(owner=owner, limit=100_000)
        linked = [c for c in rows if c.status != REJECTED_STATUS and set(resolver.candidate_refs(c)) & keys]
        return personal_only(self).candidates(linked)

    def _grown(self, source_id: str, source: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        keys = set(refs(source_id, source))
        concepts: list[dict[str, Any]] = []
        candidates: list[dict[str, Any]] = []
        linked = self._linked_candidates(keys)
        names = self._concept_names() if any(c.kind.value == "RELATION" for c in linked) else {}
        for candidate in linked:
            item = {
                "id": candidate.id,
                "title": display_title(candidate),  # never the internal "reinforced: cand_…" label
                "kind": candidate.kind.value,
                "status": candidate.status,
                "revision": int((candidate.metadata or {}).get("revision") or 0),
            }
            if candidate.kind.value == "RELATION":
                # Owner 2026-10-28: a relation shows as two names and a type, never "concept.x RELATED_TO concept.y".
                pay = candidate.payload or {}
                item["relation"] = {
                    "from": self._ref_name(pay.get("source_ref"), names),
                    "to": self._ref_name(pay.get("target_ref"), names),
                    "type": str(pay.get("relation_type") or "RELATED_TO"),
                }
            (concepts if candidate.kind.value == "CONCEPT" else candidates).append(item)
        if self.knowledge is not None:
            known = {item["id"] for item in concepts}
            for bundle in self.knowledge.list_bundles(scope_id=self.workspace_id):
                for concept in bundle.concepts:
                    if concept.id in known or source_id not in (concept.source_refs or []):
                        continue
                    concepts.append({
                        "id": concept.id,
                        "title": concept.canonical_name,
                        "kind": "CONCEPT",
                        "status": concept.status,
                    })
        return concepts, candidates

    def _concept_names(self) -> dict[str, str]:
        """Each concept's name by its own id (`concept.<slug>`), which is what a stored link names."""
        from sai.cognition.candidates import CandidateKind
        from sai.cognition.universe import UniverseRef

        bundles = self.knowledge.list_bundles(scope_id=self.workspace_id) if self.knowledge is not None else []
        names = {concept.id: concept.canonical_name for bundle in bundles for concept in bundle.concepts}
        owner = UniverseRef.for_workspace(self.workspace_id)
        rows = self.candidates.list(owner=owner, kind=CandidateKind.CONCEPT, limit=100_000)
        return names | {str(row.payload["id"]): display_title(row) for row in rows if (row.payload or {}).get("id")}

    def _ref_name(self, ref: Any, names: dict[str, str]) -> str:
        text = str(ref or "")
        if text.startswith("concept."):
            return names.get(text) or text[len("concept.") :]
        found = self.candidates.get(text) if self.candidates is not None and text else None
        return found.title if found is not None else text

    def _visible(self, source_id: str, shelves: dict[str, dict[str, Any]] | None = None) -> bool:
        current = self._current(source_id) if shelves is None else shelves.get(source_id)
        if current is not None and current.get("withdrawn"):
            return False
        if current is not None:
            return True
        return self._find_source(source_id) is not None

    def _belongs(self, source: Any) -> bool:
        declared = _declared_workspace(source)
        return declared is None or declared == self.workspace_id

    def _find_source(self, source_id: str) -> Source | None:
        cached = self._cache.get(source_id)
        if cached is not None and self._belongs(cached):
            return cached
        if self.knowledge is not None:
            for source in self.knowledge.list_sources(scope_id=self.workspace_id):
                if source.id == source_id and self._belongs(source):
                    self._cache[source_id] = source
                    return source
        staged = self._staged.source(source_id)
        if staged is not None and self._belongs(staged):
            self._cache[source_id] = staged
            return staged
        return None

    def _text(self, source_id: str) -> str:
        if self.knowledge is not None:
            parts = [
                seg.text
                for seg in self.knowledge.get_segments(source_id, scope_id=self.workspace_id)
                if getattr(seg, "text", "")
            ]
            if any(part.strip() for part in parts):
                return "\n".join(parts)
        path = self._staged.file(source_id, "normalized.txt")
        if path is None:
            return ""
        source = self._find_source(source_id)
        if source is None or not self._belongs(source):
            return ""
        try:
            return path.read_text(encoding="utf-8")
        except OSError:
            return ""

    def headed(self, source_id: str) -> Headed:
        """The text of a source with its headings, which `_text` leaves out: the segments keep a heading apart."""
        segments = self.segments(source_id)
        named = any(seg.get("heading") if isinstance(seg, dict) else seg.heading for seg in segments)
        path = self._staged.file(source_id, "normalized.txt") if named else None
        try:
            markdown = path.read_text(encoding="utf-8") if path else ""
        except OSError:
            markdown = ""
        found = headed(segments, markdown)
        return found if found.text else Headed(self._text(source_id))

    def _active_ids(self) -> set[str]:
        if self.knowledge is None:
            return set()
        return {source.id for source in self.knowledge.list_sources(scope_id=self.workspace_id)}

    def _rows(self) -> list[dict[str, Any]]:
        """The stored rows, then the row that the withdrawal of each leaving source has still to write."""
        left = [{"source_id": sid, "by": "owner", "withdrawn": True} for sid in sorted(self.leaving(self.workspace_id))]
        return self._stored_rows() + left

    def _stored_rows(self) -> list[dict[str, Any]]:
        """`place` is where a row stands in the log now, from 1. Never store it: it changes when the log loses a row.
        A delete or a turn-off has a row for each copy, and each row counts for all of its `copies`: with one row lost,
        that copy would bring the document back."""
        rows, _stats = read_jsonl_safe(self.file)
        return [
            {**row, "source_id": sid, "place": n}
            for n, row in enumerate(rows, 1)
            if row.get("source_id")
            for sid in row.get("copies") or (row["source_id"],)
        ]

    def skipped_lines(self) -> int:
        """shelves.jsonl rows nothing reads: not JSON, or with neither a source_id nor a mark."""
        rows, stats = read_jsonl_safe(self.file)
        return stats["skipped_lines"] + sum(not (row.get("source_id") or row.get("mark")) for row in rows)

    def _current(self, source_id: str, rows: list[dict[str, Any]] | None = None) -> dict[str, Any] | None:
        rows = [row for row in (self._rows() if rows is None else rows) if row.get("source_id") == source_id]
        owners = [row for row in rows if row.get("by") == "owner"]
        if owners:
            return owners[-1]
        return rows[-1] if rows else None

    def _current_map(self, rows: list[dict[str, Any]] | None = None) -> dict[str, dict[str, Any]]:
        latest: dict[str, dict[str, Any]] = {}
        owners: dict[str, dict[str, Any]] = {}
        for row in self._rows() if rows is None else rows:
            source_id = str(row["source_id"])
            latest[source_id] = row
            if row.get("by") == "owner":
                owners[source_id] = row
        latest.update(owners)
        return latest

    def _append(
        self,
        source_id: str,
        *,
        by: str,
        reason: str,
        title: str | None = None,
        withdrawn: bool = False,
        off: bool | None = None,
        original_sha256: str | None = None,
        copies: Iterable[str] = (),
        inherited: bool = False,
    ) -> dict[str, Any]:
        """`inherited`: the row passes a choice on to a new version of a Drive file; the person made it earlier."""
        row = {
            "v": SHELF_VERSION,
            "source_id": source_id,
            "by": by,
            "at": _now(),
            "reason": " ".join(str(reason or "").split()),
            **({"title": title} if title else {}),
            **({"withdrawn": True} if withdrawn else {}),
            **({"off": off} if off is not None else {}),
            **({"original_sha256": original_sha256} if original_sha256 else {}),
            **({"copies": ids} if len(ids := list(copies)) > 1 else {}),
            **({"inherited": True} if inherited else {}),
        }
        line = json.dumps(row, ensure_ascii=False)
        with self._lock:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            try:
                append_jsonl_line(self.file, line)
            except PermissionError as exc:
                raise ShelfLogBusy(self.file.name) from exc
        return row

    def _list_context(self, rows: list[dict[str, Any]]) -> dict[str, Any]:
        return {"titles": self._owner_titles(rows), "citations": self._citation_counts(), "off": self.off_ids(rows)}

    def _list_item(
        self, source_id: str, row: dict[str, Any], source: Source | None, active: set[str], shared: dict[str, Any]
    ) -> dict[str, Any]:
        return {
            "id": source_id,
            "title": self.display_title(source_id, source, shared["titles"]),
            "original_title": source.title if source is not None else source_id,
            "refs": refs(source_id, source),
            "source_kind": kind_of(source),
            "imported_at": imported_at(source, row),
            "active": source_id in active,
            "off": source_id in shared["off"],
            "citation_count": shared["citations"][source_id],
            **regions_of(shared["regions"], source_id),
            "source_folder": source_folder(source),
            "text_quality": quality_of(source),
        }


__all__ = ["SHELF_VERSION", "Library", "source_folder"]
