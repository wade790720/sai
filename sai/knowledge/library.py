"""Workspace library: the imported originals of one Workspace.

`shelves.jsonl` is append-only. It records that a source is in the library, the Owner's display
name and `withdrawn`. It stores no classification: a source's region (主區域) is derived at read
time from the regions and placements (`sai.knowledge.primary_region`). Owner rows stay current
no matter what `by: sai` writes afterwards. Originals are not modified.
"""

from __future__ import annotations

import json
import logging
import posixpath
import threading
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from sai.changes import LIBRARY_RESTRUCTURED, record_change
from sai.jsonl_store import append_jsonl_line, read_jsonl_safe
from sai.knowledge.independence import KeyResolver, source_independence_key
from sai.knowledge.models import Source, SourceKind
from sai.knowledge.primary_region import UNPLACED, RegionIndex, build_region_index
from sai.text_fold import fold_script
from sai.knowledge.workspace_store import safe_scope_dir
from sai.vocabulary import DEFAULT_WORKSPACE_ID, REJECTED_STATUS

#: Version of a shelves.jsonl row. Rows without `v` are version 1 and still load; their
#: `domain` and `topic` are no longer read by the library.
SHELF_VERSION = 2
#: The source page lists this many citing answers; citation_count keeps the full total.
CITED_BY_LIMIT = 20
_SOURCE_PREFIX = "source.ingest."


_WITHDRAWN_ROOT = "withdrawn:"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _one_label(value: Any) -> str:
    """One shelf level. Slashes stay inside the label; they are not extra levels."""
    return " ".join(str(value or "").split())


def _refs(source_id: str, source: Any) -> list[str]:
    """The source id and its independence key. A stored folder key is never a lookup key (LIB-IDEAL-004)."""
    meta = (getattr(source, "metadata", None) or {}) if source is not None else {}
    return [k for k in dict.fromkeys([source_id, source_independence_key(meta, source_id)]) if k]



def _run_id(source_id: str) -> Optional[str]:
    if not isinstance(source_id, str) or not source_id.startswith(_SOURCE_PREFIX):
        return None
    run_id = source_id[len(_SOURCE_PREFIX):]
    if not run_id or "/" in run_id or "\\" in run_id or ".." in run_id:
        return None
    return run_id


def _declared_workspace(source: Any) -> Optional[str]:
    """Workspace named on a Source handed to add(). Disk reads use the manifest."""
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


def _relative_figure_path(value: Any) -> Optional[str]:
    """A collection-relative path. Absolute paths and parent segments are dropped."""
    if not isinstance(value, str):
        return None
    text = value.replace("\\", "/").strip()
    parts = [part for part in text.split("/") if part not in ("", ".")]
    if not parts or text.startswith("/") or ":" in parts[0] or ".." in parts:
        return None
    return "/".join(parts)


def _public_figures(figures: Any) -> list[dict[str, Any]]:
    """Figure src leaves only as an http(s) link. The path stays collection-relative."""
    from sai.runtime.safe_source import safe_url

    published = []
    for figure in figures or []:
        if not isinstance(figure, dict):
            continue
        published.append({
            **{key: value for key, value in figure.items() if key not in ("src", "path")},
            "src": safe_url(figure.get("src")),
            "path": _relative_figure_path(figure.get("path")),
        })
    return published


def source_folder(source: Any) -> str:
    """The folder the original was imported from (來源資料夾). A fact about the original, not a class."""
    meta = getattr(source, "metadata", None) or {}
    path = str(meta.get("collection_path") or "").replace("\\", "/")
    parent = posixpath.dirname(path).strip("/") if path else ""
    if parent and parent != ".":
        return _one_label(parent)
    return _one_label(meta.get("collection_folder") or "") or _one_label(meta.get("collection_root") or "")


def _mentioned(obj: Any, found: set[str]) -> None:
    """Add every source id this citation structure names, at any depth."""
    if isinstance(obj, dict):
        found.update(v for v in (obj.get("source_id"), obj.get("source_ref")) if isinstance(v, str))
        for v in obj.values():
            _mentioned(v, found)
    elif isinstance(obj, list):
        for v in obj:
            _mentioned(v, found)


class Library:
    """The library of one Workspace. A foreign source id is simply absent."""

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
        staging_root: Optional[Path] = None,
    ) -> None:
        from sai.knowledge.ingestion.pipeline import default_staging_root

        self.workspace_id = workspace_id
        self.root = Path(root)
        self.file = safe_scope_dir(self.root, workspace_id) / "library" / "shelves.jsonl"
        self.knowledge = knowledge
        self.placements = placements
        self.domains = domains
        self.candidates = candidates
        self.conversations = conversations
        self.staging_root = Path(staging_root) if staging_root is not None else default_staging_root()
        self._lock = threading.RLock()
        self._cache: dict[str, Source] = {}
        # A run's destination is written once with its manifest and never changes, so it is read once per run.
        self._owners: dict[str, Optional[str]] = {}
        #: The alias store, set by SaiCore and only read here: search finds a source by an old name too.
        self.aliases: Any = None
        #: Optional one-way folder copy. None in tests that do not export. Set by SaiCore.
        self.archive_export: Any = None
        self._archive_local = threading.local()

    def _publish_archive(self) -> None:
        """Copy originals out. A disk error stays on the export and does not fail the shelf write."""
        export = self.archive_export
        if export is None:
            return
        try:
            export.sync()
        except Exception:
            logging.getLogger(__name__).exception("archive export")

    def on_staged(self, run: Any, *, workspace_id: str) -> Optional[dict[str, Any]]:
        """Record a collection item that just staged. Called before activation."""
        if workspace_id != self.workspace_id:
            return None
        art = Path(str(getattr(run, "artifact_dir", "") or ""))
        source = self._read_bundle_file(art / "staged_bundle.yaml")
        if source is None:
            return None
        return self.add(source, reason="intake")

    def on_promoted(self, bundle: Any) -> list[dict[str, Any]]:
        """Record each promoted source that the library does not know yet."""
        scope = getattr(bundle, "scope", None)
        if getattr(scope, "id", None) != self.workspace_id:
            return []
        kind = getattr(scope, "kind", None)
        kind_value = kind.value if hasattr(kind, "value") else str(kind or "")
        if kind_value != "workspace":
            return []
        added = []
        for source in getattr(bundle, "sources", None) or []:
            row = self.add(source, reason="promote")
            if row is not None:
                added.append(row)
        return added

    def add(self, source: Any, *, reason: str = "") -> Optional[dict[str, Any]]:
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
        if not getattr(self._archive_local, "defer", False):
            self._publish_archive()
        return row

    def withdraw(self, source_id: str, *, reason: str) -> Optional[dict[str, Any]]:
        """The Owner took a source off the library. Append-only: a later row hides it."""
        with self._lock:
            current = self._current(source_id)
            if current is None or current.get("withdrawn"):
                return current
            row = self._append(source_id, by="owner", reason=reason, withdrawn=True)
        self._publish_archive()
        return row

    def document_ids(self, source_id: str) -> list[str]:
        """Every visible id of the document this id belongs to: its revisions and same-bytes copies."""
        index = self._lineage_index()
        rows = self._current_map()
        # An activated source may have no shelf row (an older bundle, or a failed shelve at promote).
        # The index does not know it, so its root comes from the same rule the index uses.
        unshelved = [s for s in self.knowledge.list_sources(scope_id=self.workspace_id)
                     if s.id not in rows and self._belongs(s)] if self.knowledge is not None else []

        def root_of(sid: str, source: Any) -> str:
            if sid in index["roots"]:
                return index["roots"][sid]
            return self._root(sid, getattr(source, "metadata", None) or {}, rows)

        given = next((s for s in unshelved if s.id == source_id), None)
        root = root_of(source_id, given if given is not None else self._find_source(source_id))
        ids = [sid for sid, row in rows.items() if not row.get("withdrawn") and index["roots"].get(sid, sid) == root]
        ids += [s.id for s in unshelved if s.id not in ids and root_of(s.id, s) == root]
        return ids if source_id in ids else [source_id, *ids]

    def delete_impact(self, source_id: str) -> Optional[dict[str, Any]]:
        """What deleting this source's document would affect. Reads only.

        None when the id is unknown here. `already_deleted` when the Owner deleted it before.
        Counts: refined documents of the document, claims whose evidence cites it, concepts grown from it.
        """
        with self._lock:
            current = self._current(source_id)
            if current is not None and current.get("withdrawn"):
                return {"source_id": source_id, "already_deleted": True}
            if not self._visible(source_id):
                return None
            ids = self.document_ids(source_id)
        from sai.knowledge.claims import ClaimStore
        from sai.runtime import refine as refine_mod

        evidence_of = ClaimStore.for_library(self)._load().evidence_of
        concepts = {c["id"] for sid in ids for c in self._grown(sid, self._find_source(sid))[0]}
        return {
            "source_id": source_id,
            "already_deleted": False,
            "title": self.display_title(source_id),
            "ids": ids,
            "refined": sum(1 for sid in ids if refine_mod.saved(self, sid) is not None),
            "claims": sum(1 for evs in evidence_of.values() if any(e.ref.source_id in ids for e in evs)),
            "concepts": len(concepts),
        }

    def delete(self, source_id: str) -> Optional[dict[str, Any]]:
        """The Owner deletes a source: its whole document (every revision and same-bytes copy) is withdrawn.

        One withdrawn row per id, appended. The original's bytes, segments, claims and concepts stay on
        disk. A restore would append an Owner row without `withdrawn` for the same ids.
        """
        # One lock across check and append, so two concurrent deletes append once.
        with self._lock:
            impact = self.delete_impact(source_id)
            if impact is None or impact["already_deleted"]:
                return impact
            for sid in impact["ids"]:
                self._append(sid, by="owner", reason="deleted", withdrawn=True)
        self._publish_archive()
        return {**impact, "deleted": impact["ids"]}

    def withdrawn_ids(self, workspace_id: str) -> set[str]:
        """Ids the Owner withdrew in this Workspace."""
        if workspace_id != self.workspace_id:
            return set()
        return {sid for sid, row in self._current_map().items() if row.get("withdrawn")}

    def withdrawn_refs(self, workspace_id: str) -> set[str]:
        """Withdrawn ids plus every key (independence key, stored folder key) that only withdrawn sources carry.

        Chat retrieval leaves out a source with one of these ids, and a Knowledge object whose
        source_refs are all in this set. A key a visible source still carries is not in it.
        """
        if workspace_id != self.workspace_id:
            return set()
        rows = self._current_map()
        # Runs every chat turn: with nothing withdrawn, do not read any source.
        if not any(row.get("withdrawn") for row in rows.values()):
            return set()
        gone: set[str] = set()
        kept: set[str] = set()

        def keys(sid: str, source: Any) -> set[str]:
            meta = (getattr(source, "metadata", None) or {}) if source is not None else {}
            return {k for k in (sid, source_independence_key(meta, sid), str(meta.get("independence_key") or "")) if k}

        for sid, row in rows.items():
            (gone if row.get("withdrawn") else kept).update(keys(sid, self._find_source(sid)))
        if self.knowledge is not None:
            for source in self.knowledge.list_sources(scope_id=self.workspace_id):
                if source.id not in rows:
                    kept.update(keys(source.id, source))
        return gone - kept

    def move_to_region(self, source_id: str, region_id: str) -> Optional[dict[str, Any]]:
        """The Owner moves a source: one Owner placement on the region.

        When the old primary region was also an Owner placement, that placement is detached,
        so one source never holds two Owner placements. None when the source is unknown here.
        The placement is on the document: a move on an older revision id writes it on the latest
        revision, and a later revision keeps it. `source_id` in the result is the id written.
        """
        if self.placements is None or self.domains is None:
            raise ValueError("regions_unavailable")
        region = self.domains.get(str(region_id or ""))
        if region is None or region.workspace_id != self.workspace_id or region.lifecycle == REJECTED_STATUS:
            raise ValueError("region_not_found")
        with self._lock:
            if not self._visible(source_id):
                return None
            source_id = self._latest_version(source_id)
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

    def _latest_version(self, source_id: str) -> str:
        """The latest visible revision of the source's document; the id itself when it has none."""
        meta = getattr(self._find_source(source_id), "metadata", None) or {}
        chain = self._lineage_index()["chains"].get(str(meta.get("lineage") or source_id), [])
        for row in reversed(chain):
            if self._visible(row["id"]):
                return row["id"]
        return source_id

    def rename(self, source_id: str, title: str) -> Optional[dict[str, Any]]:
        """Owner rename of the display name. The original title is untouched.

        Returns {"shelf": row, "old_title": name before} or None when the source is unknown here.
        """
        from sai.knowledge.library_reorg import MAX_TITLE

        label = _one_label(title)
        if not label:
            raise ValueError("title_required")
        if len(label) > MAX_TITLE:
            raise ValueError("title_too_long")
        self._archive_local.defer = True
        try:
            with self._lock:
                if not self._visible(source_id):
                    return None
                old = self.display_title(source_id)
                row = self._current(source_id) or self.add(source_id, reason="rename")
                if row is None:
                    return None
                if label == old:
                    result: Optional[dict[str, Any]] = {"shelf": row, "old_title": None}
                else:
                    new = self._append(source_id, by="owner", reason="rename", title=label)
                    result = {"shelf": new, "old_title": old}
        finally:
            self._archive_local.defer = False
        self._publish_archive()
        return result

    def display_title(self, source_id: str, source: Any = None, titles: Optional[dict[str, Any]] = None) -> str:
        """The last Owner-approved display name, else the source title. Later moves keep it."""
        titles = self._owner_titles() if titles is None else titles
        if source_id in titles:
            return str(titles[source_id])
        if source is None:
            source = self._find_source(source_id)
        return source.title if source is not None else source_id

    def _owner_titles(self, rows: Optional[list[dict[str, Any]]] = None) -> dict[str, Any]:
        """source id -> its last Owner-approved display name."""
        return {row["source_id"]: row["title"] for row in (self._rows() if rows is None else rows)
                if isinstance(row["source_id"], str) and row.get("by") == "owner" and row.get("title")}

    def _alias_map(self) -> dict[str, list[str]]:
        """Active aliases of this Workspace by source id. Lookup only; an alias is never evidence."""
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

    def region_index(self, shelves: Optional[dict[str, dict[str, Any]]] = None) -> RegionIndex:
        """The primary region of every source in the library, built once from the one classification."""
        shelves = self._current_map() if shelves is None else shelves
        keyed = [(sid, _refs(sid, self._find_source(sid))) for sid, row in shelves.items() if not row.get("withdrawn")]
        resolver = KeyResolver(find=self._find_source)
        versions = {row["id"]: [r["id"] for r in chain]
                    for chain in self._lineage_index()["chains"].values() if len(chain) > 1 for row in chain}
        return build_region_index(self.workspace_id, keyed, domains=self.domains, placements=self.placements,
                                  candidates=self.candidates, candidate_refs=resolver.candidate_refs,
                                  versions=versions)

    def _catalog(self, rows: list[dict[str, Any]]) -> tuple[list[str], dict[str, dict[str, Any]], dict[str, Any], RegionIndex]:
        """Visible ids in arrival order, the current rows, the document index and the region index."""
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
        members: dict[Optional[str], list[str]] = {}
        for sid in ids:
            if sid not in index["hidden"]:
                members.setdefault(regions.primary.get(sid), []).append(sid)

        def group(region_id: Optional[str], name: str) -> dict[str, Any]:
            sids = members.get(region_id, [])
            return {"region_id": region_id, "name": name,
                    "count": len({index["roots"].get(sid, sid) for sid in sids}),
                    "sources": [{"id": sid, "title": self.display_title(sid, titles=titles)} for sid in sids]}

        rank = {dom_id: i for i, dom_id in enumerate(regions.names)}
        groups = sorted((group(dom_id, name) for dom_id, name in regions.names.items()),
                        key=lambda g: (-g["count"], rank[g["region_id"]]))
        return {"groups": [*groups, group(None, UNPLACED)]}

    def earliest_shelved_at(self) -> Optional[str]:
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

    def content_hash(self, source_id: str) -> Optional[str]:
        """The content hash of a visible source, without building its page."""
        if not self._visible(source_id):
            return None
        source = self._find_source(source_id)
        return ((getattr(source, "metadata", None) or {}) if source is not None else {}).get("content_hash")

    def page(self, source_id: str) -> Optional[dict[str, Any]]:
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
            "refs": _refs(source_id, source),
            "content_hash": meta.get("content_hash"),
            # A deleted first copy is never linked.
            "same_bytes_as": meta.get("same_bytes_as") if meta.get("same_bytes_as") and self._visible(str(meta["same_bytes_as"])) else None,
            # LIB-IDEAL-002: every version of this source, oldest first; [] when there is one.
            "revisions": self.revisions(source_id, meta),
            # Restored: this version has the bytes of that older version again.
            "restored_from": meta.get("restored_from"),
            # Same-bytes copies of this source (it is their first copy), each openable.
            "same_content": [
                {"id": sid, "title": self.display_title(sid),
                 "path": str((getattr(self._find_source(sid), "metadata", None) or {}).get("collection_path") or "")}
                for sid in self._lineage_index()["copies_of"].get(source_id, [])
            ],
            "source_kind": _kind_value(source),
            "summary": text[:400],
            "original": {
                "uri": url,
                # Where the original came from, read from the source itself, never from the shelf row.
                "location": "CONVERSATION" if from_chat else ("WEB" if url else "LOCAL_FILE") if raw_uri else None,
            },
            "concepts": concepts,
            "candidates": candidates,
            "citation_count": len(citing),
            "cited_by": self._cited_rows(citing[:CITED_BY_LIMIT]),
            "figures": _public_figures((getattr(source, "metadata", None) or {}).get("figures") if source is not None else None),
            **_regions(regions, source_id),
            "source_folder": source_folder(source),
            "active": source_id in self._active_ids(),
            "imported_at": _imported_at(source, row),
            "text_quality": _text_quality(source),
        }

    def revisions(self, source_id: str, meta: Optional[dict[str, Any]] = None) -> list[dict[str, Any]]:
        """The revision chain this source is in (LIB-IDEAL-002), oldest first.

        A chain is the first version's id (its lineage) plus every source that names it
        as lineage. Each version keeps its own id, text and segments. Nothing is replaced.
        """
        if meta is None:
            source = self._find_source(source_id)
            meta = (getattr(source, "metadata", None) or {}) if source is not None else {}
        lineage = str(meta.get("lineage") or source_id)
        chain = [dict(row, current=row["id"] == source_id) for row in self._lineage_index()["chains"].get(lineage, [])]
        return chain if len(chain) > 1 else []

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
        # The prefix only separates documents inside the index; callers store this as an independence key.
        return self._lineage_index()["roots"].get(source_id, source_id).removeprefix(_WITHDRAWN_ROOT)

    def _lineage_index(self) -> dict[str, Any]:
        """The document index of this shelf state.

        chains: lineage -> versions, oldest first. superseded: every version but the latest.
        hidden: superseded plus every same-bytes copy but one (the catalog leaves
        them out; search still finds a hidden copy). roots: id -> document root, which is the
        lineage of the id, or of the first copy it has the same bytes as. rank: id -> the
        revision it is, or copies. copies_of: first copy -> its copies. Counts use roots.
        Cached on the shelves file (a new import or move appends a row) and on the source
        cache (cleared on reset).
        """
        try:
            stat = self.file.stat()
            key: Any = (stat.st_mtime_ns, stat.st_size)
        except OSError:
            key = None
        cached = getattr(self, "_lineage_cache", None)
        if cached is not None and key is not None and cached[0] == (key, len(self._cache)):
            return cached[1]
        chains: dict[str, list[dict[str, Any]]] = {}
        # first copy -> [(is not the first copy, order first recorded, id)]
        copies: dict[str, list[tuple[bool, int, str]]] = {}
        firsts: dict[str, str] = {}
        lineage_of: dict[str, str] = {}
        revision_of: dict[str, int] = {}
        # Keyed in the order each source was first recorded. A deleted document takes no slot, so a
        # later import of the same bytes is shown, not hidden behind it.
        current = self._current_map()
        shelves = {sid: row for sid, row in current.items() if not row.get("withdrawn")}
        metas: dict[str, dict[str, Any]] = {}
        for order, sid in enumerate(shelves):
            source = self._find_source(sid)
            if source is None:
                continue
            meta = metas[sid] = getattr(source, "metadata", None) or {}
            first = str(meta.get("same_bytes_as") or sid)
            firsts[sid] = first
            lineage_of[sid] = str(meta.get("lineage") or sid)
            revision_of[sid] = int(meta.get("revision") or 1)
            copies.setdefault(first, []).append((first != sid, order, sid))
            chains.setdefault(lineage_of[sid], []).append({
                "id": sid, "revision": revision_of[sid], "content_hash": meta.get("content_hash"),
                "imported_at": _imported_at(source, None),
                **({"restored_from": str(meta["restored_from"])} if meta.get("restored_from") else {})})
        superseded: set[str] = set()
        for rows in chains.values():
            rows.sort(key=lambda row: (row["revision"], row["id"]))
            superseded.update(row["id"] for row in rows[:-1])
        hidden = set(superseded)
        # Same bytes are one entry: the first copy, else the earliest copy.
        for members in copies.values():
            hidden.update(sid for _copy, _at, sid in sorted(members)[1:])
        roots: dict[str, str] = {}
        rank: dict[str, int] = {}
        copies_of: dict[str, list[str]] = {}
        for sid, first in firsts.items():
            roots[sid] = self._root(sid, metas[sid], current, lineage_of)
            rank[sid] = revision_of.get(first, 1)
            if first != sid:
                copies_of.setdefault(first, []).append(sid)
        index = {"chains": chains, "hidden": hidden, "superseded": superseded, "roots": roots, "rank": rank,
                 "copies_of": copies_of}
        self._lineage_cache = ((key, len(self._cache)), index)
        return index

    def _root(self, sid: str, meta: dict[str, Any], rows: dict[str, dict[str, Any]],
              lineage_of: Optional[dict[str, str]] = None) -> str:
        """The document root of `sid`: the lineage of the first copy it has the same bytes as.

        A copy of a withdrawn first copy roots apart from the chain that first copy started: its bare
        id is that chain's lineage name, so the root gets a prefix no lineage carries.
        The one rule for shelved ids (the index) and activated ids without a shelf row.
        """
        first = str(meta.get("same_bytes_as") or sid)
        if (rows.get(first) or {}).get("withdrawn"):
            return _WITHDRAWN_ROOT + first
        if lineage_of and first in lineage_of:
            return lineage_of[first]
        first_meta = meta if first == sid else (getattr(self._find_source(first), "metadata", None) or {})
        return str(first_meta.get("lineage") or first)

    def segments(self, source_id: str) -> list[Any]:
        """The source's segments: active ones, else the staged segments.jsonl (same checks as _text)."""
        if self.knowledge is not None:
            active = list(self.knowledge.get_segments(source_id, scope_id=self.workspace_id))
            if active:
                return active
        run_id = _run_id(source_id)
        if run_id is None or not self._staging_visible(run_id):
            return []
        path = self._inside(self.staging_root, run_id, "segments.jsonl")
        source = self._find_source(source_id)
        if path is None or not path.is_file() or source is None or not self._belongs(source):
            return []
        rows, _stats = read_jsonl_safe(path)
        return [row for row in rows if isinstance(row, dict)]

    def locate(self, source_id: str, quote: Any) -> Optional[dict[str, Any]]:
        """{segment_id, page} of the first segment holding this quote, else None. page is None outside a PDF."""
        from sai.cognition.grounding import segment_id_for_quote

        segments = self.segments(source_id)
        found = segment_id_for_quote(segments, quote)
        if found is None:
            return None
        for seg in segments:
            sid = seg.get("id") if isinstance(seg, dict) else getattr(seg, "id", None)
            if sid == found:
                page = seg.get("page") if isinstance(seg, dict) else getattr(seg, "page", None)
                return {"segment_id": found, "page": page if isinstance(page, int) else None}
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
        """The answers citation_count counts, newest first."""
        hits = [m for m, cited in self._citing_messages() if source_id in cited]
        hits.reverse()  # within one second, the later arrival stays first
        hits.sort(key=lambda m: m.created_at, reverse=True)
        return hits

    def _cited_rows(self, messages: list[Any]) -> list[dict[str, Any]]:
        """Thread, message, title and time only, never the text. A deleted thread's answer still counts: no title, deleted=True."""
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
        """Each assistant message of this Workspace with the source ids it cites (one count per message)."""
        if self.conversations is None:
            return []
        out = []
        for message in self.conversations.all_messages(self.workspace_id):
            if str(message.role).upper() != "ASSISTANT":
                continue
            meta = message.metadata or {}
            cited: set[str] = set()
            _mentioned(meta.get("citations"), cited)
            _mentioned(meta.get("post_turn_basis"), cited)
            if cited:
                out.append((message, cited))
        return out

    def _linked_candidates(self, keys: set[str]) -> list[Any]:
        if self.candidates is None or not keys:
            return []
        from sai.cognition.universe import UniverseRef

        owner = UniverseRef.for_workspace(self.workspace_id)
        # An old candidate's folder ref resolves through its own run, never to the whole folder.
        resolver = KeyResolver(find=self._find_source)
        linked = []
        for candidate in self.candidates.list(owner=owner, limit=2000):
            if candidate.status == REJECTED_STATUS:
                continue
            if set(resolver.candidate_refs(candidate)) & keys:
                linked.append(candidate)
        return linked

    def _grown(self, source_id: str, source: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        keys = set(_refs(source_id, source))
        concepts: list[dict[str, Any]] = []
        candidates: list[dict[str, Any]] = []
        for candidate in self._linked_candidates(keys):
            item = {
                "id": candidate.id,
                "title": candidate.title,
                "kind": candidate.kind.value,
                "status": candidate.status,
            }
            if candidate.kind.value == "RELATION":
                # Owner 2026-10-28: a relation shows as two names and a type, never "concept.x RELATED_TO concept.y".
                pay = candidate.payload or {}
                item["relation"] = {"from": self._ref_name(pay.get("source_ref")), "to": self._ref_name(pay.get("target_ref")),
                                    "type": str(pay.get("relation_type") or "RELATED_TO")}
            if candidate.kind.value == "CONCEPT":
                concepts.append(item)
            else:
                candidates.append(item)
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

    def _ref_name(self, ref: Any) -> str:
        """A readable name for a relation end: concept.漏斗 -> 漏斗, a candidate id -> its title."""
        text = str(ref or "")
        if text.startswith("concept."):
            return text[len("concept."):]
        found = self.candidates.get(text) if self.candidates is not None and text else None
        return found.title if found is not None else text

    def _visible(self, source_id: str) -> bool:
        current = self._current(source_id)
        if current is not None and current.get("withdrawn"):
            return False
        if current is not None:
            return True
        return self._find_source(source_id) is not None

    def _belongs(self, source: Any) -> bool:
        declared = _declared_workspace(source)
        return declared is None or declared == self.workspace_id

    def _find_source(self, source_id: str) -> Optional[Source]:
        cached = self._cache.get(source_id)
        if cached is not None and self._belongs(cached):
            return cached
        if self.knowledge is not None:
            for source in self.knowledge.list_sources(scope_id=self.workspace_id):
                if source.id == source_id and self._belongs(source):
                    self._cache[source_id] = source
                    return source
        staged = self._read_staged(source_id)
        if staged is not None and self._belongs(staged):
            self._cache[source_id] = staged
            return staged
        return None

    def _staging_owner(self, run_id: str) -> Optional[str]:
        """Manifest workspace destination. A pack destination or a missing manifest is unstamped."""
        if run_id in self._owners:
            return self._owners[run_id]
        path = self._inside(self.staging_root, run_id, "manifest.json")
        if path is None or not path.is_file():
            return None  # not cached: the manifest may still be written
        try:
            manifest = json.loads(path.read_text(encoding="utf-8"))
            scope = manifest.get("requested_destination_scope") or {}
        except (OSError, ValueError, AttributeError):
            return None
        owner = str(scope["id"]) if isinstance(scope, dict) and scope.get("kind") == "workspace" and scope.get("id")             else None
        self._owners[run_id] = owner
        return owner

    def _staging_visible(self, run_id: str) -> bool:
        """Same rule as SaiCore.staging_run_visible: unstamped staging belongs to the default Workspace only."""
        return (self._staging_owner(run_id) or DEFAULT_WORKSPACE_ID) == self.workspace_id

    def _read_staged(self, source_id: str) -> Optional[Source]:
        run_id = _run_id(source_id)
        if run_id is None or not self._staging_visible(run_id):
            return None
        path = self._inside(self.staging_root, run_id, "staged_bundle.yaml")
        if path is None:
            return None
        return self._read_bundle_file(path)

    def _read_bundle_file(self, path: Path) -> Optional[Source]:
        if not path.is_file():
            return None
        import yaml

        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError):
            return None
        sources = data.get("sources") if isinstance(data, dict) else None
        if not sources:
            return None
        try:
            return Source.model_validate(sources[0])
        except (TypeError, ValueError):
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
        run_id = _run_id(source_id)
        if run_id is None or not self._staging_visible(run_id):
            return ""
        path = self._inside(self.staging_root, run_id, "normalized.txt")
        if path is None or not path.is_file():
            return ""
        source = self._find_source(source_id)
        if source is None or not self._belongs(source):
            return ""
        try:
            return path.read_text(encoding="utf-8")
        except OSError:
            return ""

    def _inside(self, root: Path, *parts: str) -> Optional[Path]:
        try:
            base = root.resolve()
            path = base.joinpath(*parts).resolve()
        except OSError:
            return None
        if path != base and base not in path.parents:
            return None
        return path

    def _active_ids(self) -> set[str]:
        if self.knowledge is None:
            return set()
        return {source.id for source in self.knowledge.list_sources(scope_id=self.workspace_id)}

    def _rows(self) -> list[dict[str, Any]]:
        rows, _stats = read_jsonl_safe(self.file)
        return [row for row in rows if isinstance(row, dict) and row.get("source_id")]

    def skipped_lines(self) -> int:
        """shelves.jsonl rows `_rows()` leaves out: not JSON, or without a source_id."""
        rows, stats = read_jsonl_safe(self.file)
        return stats["skipped_lines"] + sum(not row.get("source_id") for row in rows)

    def _current(self, source_id: str) -> Optional[dict[str, Any]]:
        rows = [row for row in self._rows() if row.get("source_id") == source_id]
        owners = [row for row in rows if row.get("by") == "owner"]
        if owners:
            return owners[-1]
        return rows[-1] if rows else None

    def _current_map(self, rows: Optional[list[dict[str, Any]]] = None) -> dict[str, dict[str, Any]]:
        latest: dict[str, dict[str, Any]] = {}
        owners: dict[str, dict[str, Any]] = {}
        for row in self._rows() if rows is None else rows:
            source_id = str(row["source_id"])
            latest[source_id] = row
            if row.get("by") == "owner":
                owners[source_id] = row
        latest.update(owners)
        return latest

    def _append(self, source_id: str, *, by: str, reason: str, title: Optional[str] = None,
                withdrawn: bool = False) -> dict[str, Any]:
        row = {
            "v": SHELF_VERSION,
            "source_id": source_id,
            "by": by,
            "at": _now(),
            "reason": " ".join(str(reason or "").split()),
            **({"title": title} if title else {}),
            **({"withdrawn": True} if withdrawn else {}),
        }
        line = json.dumps(row, ensure_ascii=False)
        with self._lock:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            append_jsonl_line(self.file, line)
        return row

    def _list_context(self, rows: list[dict[str, Any]]) -> dict[str, Any]:
        """What every list item needs, read once per list: display names and citation counts."""
        return {"titles": self._owner_titles(rows), "citations": self._citation_counts()}

    def _list_item(self, source_id: str, row: dict[str, Any], source: Optional[Source], active: set[str],
                   shared: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": source_id,
            "title": self.display_title(source_id, source, shared["titles"]),
            "original_title": source.title if source is not None else source_id,
            # The keys a Knowledge object cites this source by (its id and, for an upload, its folder key).
            "refs": _refs(source_id, source),
            "source_kind": _kind_value(source),
            "imported_at": _imported_at(source, row),
            "active": source_id in active,
            "citation_count": shared["citations"][source_id],
            **_regions(shared["regions"], source_id),
            "source_folder": source_folder(source),
            "text_quality": _text_quality(source),
        }


def _regions(index: RegionIndex, source_id: str) -> dict[str, Any]:
    primary = index.primary.get(source_id)
    return {"primary_region": {"id": primary, "name": index.names[primary]} if primary else None,
            "also_in": [{"id": d, "name": index.names[d]} for d in index.others.get(source_id, ())]}


def _text_quality(source: Any) -> Optional[dict[str, Any]]:
    """INGEST-CLEAN-001: {low_quality, flags} from intake; None for a source staged before the check."""
    value = ((getattr(source, "metadata", None) or {}) if source is not None else {}).get("text_quality")
    return value if isinstance(value, dict) else None


def _kind_value(source: Any) -> Optional[str]:
    if source is None:
        return None
    kind = getattr(source, "source_kind", None)
    return kind.value if isinstance(kind, SourceKind) else (str(kind) if kind else None)


def _imported_at(source: Any, row: Optional[dict[str, Any]]) -> Optional[str]:
    retrieved = getattr(source, "retrieved_at", None) if source is not None else None
    if retrieved:
        return str(retrieved)
    return None if row is None else row.get("at")


__all__ = ["Library", "SHELF_VERSION", "source_folder"]
