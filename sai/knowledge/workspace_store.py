"""Workspace Knowledge persistence and explicit activation (MVP-003).

K-003A stages a Source-only KnowledgeBundle under STAGING scope and never
writes into the requested destination. `promote_bundle` moves it there. The
Source id, content_hash and ingestion_run_id carry forward unchanged; only
`scope` and the bundle `id` change.

Storage is the KnowledgeBundle YAML format (sai.knowledge.loader) and the
K-003A SourceSegment JSONL shape.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional, Union

import yaml
from pydantic import ValidationError

from sai.knowledge.ingestion.models import SourceSegment
from sai.knowledge.ingestion.pipeline import default_staging_root
from sai.knowledge.loader import (
    KnowledgeLoadError,
    dump_knowledge_bundle,
    load_knowledge_bundle,
    parse_knowledge_dict,
)
from sai.knowledge.concept_key import concept_key
from sai.knowledge.models import Concept, KnowledgeBundle, KnowledgeScope, KnowledgeScopeKind, Source
from sai.knowledge.validator import KnowledgeValidationError, validate_all
from sai.changes import CONCEPTS_MERGED, SOURCE_ACTIVATED, record_change
from sai.paths import get_sai_root
from sai.jsonl_store import append_jsonl_line, read_jsonl_safe

PathLike = Union[str, Path]

# A merge can give a concept sources from another bundle. On disk they sit here, so the
# bundle file only cites its own sources; in memory they rejoin source_refs.
_MERGED_SOURCE_REFS = "merged_source_refs"

# An activation, an archive, a reload and a merge each read bundle files and then replace
# them or the maps in memory. One running between another's read and its write puts a stale
# bundle back. Reentrant, because a merge reloads while it holds the lock.
_BUNDLE_LOCK = threading.RLock()


class WorkspaceKnowledgeError(ValueError):
    """Raised when a promotion or workspace knowledge operation cannot complete."""


def default_workspace_root() -> Path:
    return get_sai_root() / "data" / "knowledge" / "workspace"


def _segments_path_for(bundle_path: Path) -> Path:
    return bundle_path.parent / f"{bundle_path.stem}.segments.jsonl"


def safe_scope_dir(root: Path, scope_id: str) -> Path:
    """Resolve a scope directory inside `root`, or raise WorkspaceKnowledgeError.

    AUDIT-CORR-001 F07: a bare join let an id like `../escape` write outside
    the workspace root. The check compares resolved paths instead of stripping
    "..", because string filtering misses separators, absolute paths and encodings.
    """
    raw = str(scope_id or "").strip()
    if not raw:
        raise WorkspaceKnowledgeError("scope id must not be empty")
    if raw in {".", ".."} or "\\" in raw or "/" in raw or chr(0) in raw:
        raise WorkspaceKnowledgeError(f"unsafe scope id (path separators): {scope_id!r}")
    if Path(raw).is_absolute() or Path(raw).drive:
        raise WorkspaceKnowledgeError(f"unsafe scope id (absolute path): {scope_id!r}")

    root_resolved = root.resolve()
    candidate = (root_resolved / raw).resolve()
    if candidate != root_resolved and root_resolved not in candidate.parents:
        raise WorkspaceKnowledgeError(f"scope id escapes the workspace root: {scope_id!r}")
    return candidate


def _same_file(new: Path, live: Path) -> bool:
    return live.is_file() and live.read_bytes() == new.read_bytes()


def _keep_live_merges(promoted: KnowledgeBundle, live_path: Path) -> KnowledgeBundle:
    """A repeat activation carries over the live copy of every concept the merge log names,
    so the staged text cannot undo a merge. The live copy holds more than the log row does
    (the dropped concept's domains), which is why the log is not replayed here."""
    rows, _stats = read_jsonl_safe(live_path.parent / "merges.jsonl")
    named = {str(i) for row in rows if isinstance(row, dict) for i in [row.get("keep"), *(row.get("drop") or [])]}
    if not live_path.is_file() or not named & {concept.id for concept in promoted.concepts}:
        return promoted
    try:
        live = {concept.id: concept for concept in load_knowledge_bundle(live_path, validate=False).concepts}
    except (OSError, KnowledgeLoadError) as exc:
        raise WorkspaceKnowledgeError(
            f"{live_path.name} holds merged concepts and could not be read, so activating it again "
            f"would lose the merge: {exc}"
        ) from exc
    concepts = [live.get(c.id, c) if c.id in named else c for c in promoted.concepts]
    return promoted.model_copy(update={"concepts": concepts})


def promote_bundle(
    run_id_or_dir: PathLike,
    *,
    destination_scope: KnowledgeScope,
    staging_root: Optional[PathLike] = None,
    workspace_root: Optional[PathLike] = None,
) -> KnowledgeBundle:
    """Activate a K-003A staged bundle into a workspace or knowledge_pack scope.

    Rejects STAGING as a destination, matching IngestionRequest's own validation.
    """
    if destination_scope.kind == KnowledgeScopeKind.STAGING:
        raise WorkspaceKnowledgeError(
            "destination_scope cannot be staging — promotion must target workspace or knowledge_pack"
        )

    candidate = Path(run_id_or_dir)
    if candidate.is_dir():
        stage_dir = candidate
    else:
        root = Path(staging_root) if staging_root else default_staging_root()
        stage_dir = root / str(run_id_or_dir)
    if not stage_dir.is_dir():
        raise WorkspaceKnowledgeError(f"staging run not found: {run_id_or_dir}")

    bundle_path = stage_dir / "staged_bundle.yaml"
    if not bundle_path.is_file():
        raise WorkspaceKnowledgeError(f"staged_bundle.yaml not found in {stage_dir}")

    try:
        staged = load_knowledge_bundle(bundle_path, validate=True)
    except KnowledgeLoadError as exc:
        raise WorkspaceKnowledgeError(f"staged bundle failed to load: {exc}") from exc

    if staged.scope.kind != KnowledgeScopeKind.STAGING:
        raise WorkspaceKnowledgeError(
            f"bundle {bundle_path} is not in staging scope (scope.kind={staged.scope.kind.value}) "
            "— already promoted or not a K-003A staged bundle"
        )

    promoted_dict = dump_knowledge_bundle(staged)
    promoted_dict["scope"] = destination_scope.model_dump(mode="json")
    promoted_dict["id"] = f"bundle.{destination_scope.kind.value}.{stage_dir.name}"
    promoted_dict.setdefault("description", None)
    promoted_dict["description"] = (
        promoted_dict.get("description")
        or f"Activated Workspace Knowledge (K-003A staging run {stage_dir.name} → MVP-003 promotion)."
    )

    promoted = parse_knowledge_dict(
        promoted_dict, validate=True, source=f"promote:{stage_dir.name}"
    )

    ws_root = Path(workspace_root) if workspace_root else default_workspace_root()
    scope_dir = safe_scope_dir(ws_root, destination_scope.id)
    scope_dir.mkdir(parents=True, exist_ok=True)

    with _BUNDLE_LOCK:
        bundle_out = scope_dir / f"{promoted.id}.yaml"
        promoted = _keep_live_merges(promoted, bundle_out)
        segments_out = _segments_path_for(bundle_out)
        segments_in = stage_dir / "segments.jsonl"

        # AUDIT-CORR-001 F15: writing the YAML before the segments let a failed
        # segment write leave an active Source with zero segments. Both files are
        # staged beside the destination and published by rename.
        tmp_bundle = bundle_out.with_suffix(bundle_out.suffix + ".tmp")
        tmp_segments = segments_out.with_suffix(segments_out.suffix + ".tmp")
        backup_bundle = bundle_out.with_suffix(bundle_out.suffix + ".bak")
        backup_segments = segments_out.with_suffix(segments_out.suffix + ".bak")
        has_segments = segments_in.is_file()

        def _discard(*paths: Path) -> None:
            for path in paths:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass

        try:
            tmp_bundle.write_text(
                yaml.safe_dump(dump_knowledge_bundle(promoted), sort_keys=False, allow_unicode=True),
                encoding="utf-8",
            )
            if has_segments:
                tmp_segments.write_text(segments_in.read_text(encoding="utf-8"), encoding="utf-8")
        except Exception:
            _discard(tmp_bundle, tmp_segments)
            raise

        # Windows refuses to rename a file another thread reads, so a repeat that changes nothing must not swap the live pair.
        if _same_file(tmp_bundle, bundle_out) and (not has_segments or _same_file(tmp_segments, segments_out)):
            _discard(tmp_bundle, tmp_segments)
            return promoted

        # AUDIT-CORR-001-D F15: two files cannot be renamed in one syscall. On a
        # repeat activation, a failure between two replace() calls left the old
        # bundle with the new segments live. The previous generation moves aside
        # first and comes back on any failure, so the live pair is all new or all
        # old. A hard crash between the restore renames leaves the .bak files to
        # recover by hand.
        had_bundle = bundle_out.exists()
        had_segments = segments_out.exists()
        try:
            if had_bundle:
                bundle_out.replace(backup_bundle)
            if had_segments:
                segments_out.replace(backup_segments)
            if has_segments:
                tmp_segments.replace(segments_out)
            tmp_bundle.replace(bundle_out)
        except Exception:
            unrestored: list[str] = []

            def _restore(live: Path, backup: Path, existed: bool) -> None:
                try:
                    if existed:
                        backup.replace(live)
                    else:
                        live.unlink(missing_ok=True)
                except OSError:
                    unrestored.append(live.name)

            _restore(bundle_out, backup_bundle, had_bundle)
            _restore(segments_out, backup_segments, had_segments)
            _discard(tmp_bundle, tmp_segments)
            if unrestored:
                raise WorkspaceKnowledgeError(
                    "activation failed AND the previous version could not be restored: "
                    + ", ".join(sorted(unrestored))
                    + " — the .bak files beside them hold the previous generation"
                )
            raise

        _discard(backup_bundle, backup_segments)
        record_change(
            SOURCE_ACTIVATED,
            subject_kind="bundle",
            subject_id=promoted.id,
            summary=f"Activated {len(promoted.sources)} source(s)",
            refs=[f"run:{stage_dir.name}", *(s.id for s in promoted.sources)],
            tenant_id=destination_scope.id,
        )
        return promoted


def archive_promoted_bundle(
    run_id: str,
    *,
    destination_scope: KnowledgeScope,
    workspace_root: Optional[PathLike] = None,
) -> bool:
    """Rename one promoted bundle and its segments to a ``.archived`` suffix.

    The store loads only ``*.yaml``, so a reload cannot retrieve the text. The
    bytes stay on disk. Returns whether the bundle is archived; a second call
    changes nothing.
    """
    ws_root = Path(workspace_root) if workspace_root else default_workspace_root()
    scope_dir = safe_scope_dir(ws_root, destination_scope.id)
    bundle_out = scope_dir / f"bundle.{destination_scope.kind.value}.{run_id}.yaml"
    segments_out = _segments_path_for(bundle_out)

    def _park(live: Path) -> None:
        if not live.is_file():
            return
        parked = live.with_name(live.name + ".archived")
        if parked.exists():
            parked.unlink()
        live.replace(parked)

    with _BUNDLE_LOCK:
        if not bundle_out.is_file():
            return bundle_out.with_name(bundle_out.name + ".archived").is_file()
        try:
            _park(bundle_out)
            _park(segments_out)
        except OSError as exc:
            raise WorkspaceKnowledgeError(f"could not archive promoted bundle {run_id}: {exc}") from exc
        return True


class WorkspaceKnowledgeStore:
    """Loads activated (promoted) Workspace/Pack KnowledgeBundles from disk.

    Startup restoration: replays every *.yaml under data/knowledge/workspace/
    (or persist_dir). A malformed bundle file is skipped and counted, never
    raised.
    """

    def __init__(self, *, persist: bool = True, persist_dir: Optional[PathLike] = None) -> None:
        self._persist = persist
        self._root = Path(persist_dir) if persist_dir else default_workspace_root()
        self._lock = threading.Lock()
        # K-002.3: bundle.id is unique only within its scope, so bundles are
        # keyed by (scope_id, bundle_id).
        self._bundles: dict[tuple[str, str], KnowledgeBundle] = {}
        self._paths: dict[tuple[str, str], Path] = {}
        self._redirect: dict[tuple[str, str], str] = {}
        # Merges the last load set aside because no bundle holds their keep: (scope, bundle, dropped id) -> keep.
        self._undone: dict[tuple[str, str, str], str] = {}
        # FOUNDATION-CORR-001 §5/§6, AUDIT-CORR-001 F08: a source_id repeats
        # across scopes and across bundles in one scope (K-003A restarts
        # segment numbering per ingestion run). Keying without the bundle let
        # a second activation overwrite the first and report the wrong bundle
        # as provenance.
        self._segments_by_key: dict[tuple[str, str, str], list[SourceSegment]] = {}
        self._load_stats = {"files_scanned": 0, "bundles_loaded": 0, "skipped_files": 0}
        self._unreadable_files = 0
        if self._persist:
            with _BUNDLE_LOCK:
                self._load_existing()

    def _load_existing(self) -> None:
        bundles: dict[tuple[str, str], KnowledgeBundle] = {}
        paths: dict[tuple[str, str], Path] = {}
        segments: dict[tuple[str, str, str], list[SourceSegment]] = {}
        scanned = 0
        loaded = 0
        skipped = 0
        unreadable = 0
        read: list[tuple[str, Path, KnowledgeBundle]] = []
        if self._root.exists():
            for scope_dir in sorted(p for p in self._root.iterdir() if p.is_dir()):
                scope_id = scope_dir.name
                try:
                    # Not glob(): it yields nothing when the listing fails, which reads as a scope with no bundles.
                    bundle_paths = sorted(p for p in scope_dir.iterdir() if p.match("*.yaml"))
                except OSError as exc:
                    logging.getLogger(__name__).warning("knowledge scope folder %s could not be listed (%s)",
                                                        scope_dir, type(exc).__name__)
                    if not isinstance(exc, FileNotFoundError):
                        unreadable += 1
                    continue
                for bundle_path in bundle_paths:
                    scanned += 1
                    try:
                        read.append((scope_id, bundle_path, load_knowledge_bundle(bundle_path, validate=False)))
                    except OSError as exc:
                        # A missing file is gone; any other OSError means the bundle exists but was not read.
                        logging.getLogger(__name__).warning(
                            "knowledge bundle %s could not be read (%s)", bundle_path, type(exc).__name__
                        )
                        if not isinstance(exc, FileNotFoundError):
                            unreadable += 1
                        skipped += 1
                    except Exception as exc:
                        logging.getLogger(__name__).warning(
                            "knowledge bundle %s skipped, not loaded (%s)", bundle_path, type(exc).__name__
                        )
                        skipped += 1

        redirect, merged_refs = self._read_merges()
        for scope_id, bundle_path, raw in read:
            try:
                bundle = check_workspace_bundle(raw, scope_id, merged_refs)
            except Exception as exc:
                logging.getLogger(__name__).warning(
                    "knowledge bundle %s skipped, not loaded (%s)", bundle_path, type(exc).__name__
                )
                skipped += 1
                continue
            if bundle.scope.id != scope_id:
                skipped += 1
                continue
            bundles[(scope_id, bundle.id)] = bundle
            paths[(scope_id, bundle.id)] = bundle_path
            loaded += 1

            seg_path = _segments_path_for(bundle_path)
            rows, _stats = read_jsonl_safe(seg_path)
            for row in rows:
                try:
                    seg = SourceSegment.model_validate(row)
                except ValidationError:
                    continue
                segments.setdefault((scope_id, bundle.id, seg.source_ref), []).append(seg)

        for segs in segments.values():
            segs.sort(key=lambda s: s.ordinal)
        undone = _undo_merges_without_a_keep(bundles, redirect)

        with self._lock:
            self._paths = paths
            self._segments_by_key = segments
            self._redirect = redirect
            self._undone = undone
            self._load_stats = {"files_scanned": scanned, "bundles_loaded": loaded, "skipped_files": skipped}
            self._unreadable_files = unreadable
            self._bundles = bundles

    def _read_merges(
        self,
    ) -> tuple[dict[tuple[str, str], str], dict[tuple[str, str], set[str]]]:
        """The drop-to-keep redirects of the merge log, and the source refs each keep was given."""
        redirect: dict[tuple[str, str], str] = {}
        merged_refs: dict[tuple[str, str], set[str]] = {}
        if not self._root.exists():
            return redirect, merged_refs
        for scope_dir in sorted(p for p in self._root.iterdir() if p.is_dir()):
            file_rows, _stats = read_jsonl_safe(scope_dir / "merges.jsonl")
            for row in file_rows:
                if not isinstance(row, dict):
                    continue
                keep = str(row.get("keep") or "")
                for drop_id in row.get("drop") or []:
                    if keep and drop_id:
                        redirect[(scope_dir.name, str(drop_id))] = keep
                refs = row.get("source_refs")
                if keep and isinstance(refs, list):
                    merged_refs.setdefault((scope_dir.name, keep), set()).update(str(ref) for ref in refs)
        return redirect, merged_refs

    @property
    def root(self) -> Path:
        return self._root

    def list_bundles(self, *, scope_id: Optional[str] = None, strict: bool = False) -> list[KnowledgeBundle]:
        """strict=True raises when the last load could not read a bundle file,
        for a caller that must not act on a partial list."""
        with self._lock:
            if strict and self._unreadable_files:
                raise OSError(f"{self._unreadable_files} knowledge bundle file(s) or folder(s) could not be read")
            return [b for (sid, _bid), b in self._bundles.items() if not scope_id or sid == scope_id]

    def list_sources(self, *, scope_id: Optional[str] = None) -> list[Source]:
        out: list[Source] = []
        for bundle in self.list_bundles(scope_id=scope_id):
            out.extend(bundle.sources)
        return out

    def get_segments(
        self, source_id: str, *, scope_id: str, bundle_id: Optional[str] = None
    ) -> list[SourceSegment]:
        """Segments of one source in one scope (FOUNDATION-CORR-001 §5/§6: a
        source_id can exist in two scopes with different content).

        Pass `bundle_id` when it is known (AUDIT-CORR-001 F08): the same
        source_id also repeats across bundles in one scope, and without it
        provenance can name a bundle the text did not come from. Omitting it
        returns the matching segments of every bundle in the scope.
        """
        if bundle_id is not None:
            return list(self._segments_by_key.get((scope_id, bundle_id, source_id), []))
        merged: list[SourceSegment] = []
        for (sid, _bid, src), segs in self._segments_by_key.items():
            if sid == scope_id and src == source_id:
                merged.extend(segs)
        merged.sort(key=lambda s: s.ordinal)
        return merged

    def get_segments_for_bundle(self, bundle_id: str, *, scope_id: str) -> list[SourceSegment]:
        """Every segment belonging to one activated bundle."""
        out: list[SourceSegment] = []
        for (sid, bid, _src), segs in self._segments_by_key.items():
            if sid == scope_id and bid == bundle_id:
                out.extend(segs)
        out.sort(key=lambda s: s.ordinal)
        return out

    def reload(self) -> None:
        """Re-scan disk, so a running process sees bundles that promote_bundle()
        just activated. The previous maps stay visible until the new ones are
        assigned."""
        if not self._persist:
            return
        with _BUNDLE_LOCK:
            self._load_existing()

    def stats(self) -> dict[str, int]:
        return {
            "persistent": self._persist,
            "bundles": len(self._bundles),
            "sources": sum(len(b.sources) for b in self._bundles.values()),
            **self._load_stats,
        }

    def resolve_id(self, scope_id: str, object_id: str) -> str:
        """Follow the merge log. A dropped id answers as the concept it joined."""
        seen: set[str] = set()
        current = object_id
        while current not in seen:
            seen.add(current)
            nxt = self._redirect.get((scope_id, current))
            if not nxt:
                return current
            current = nxt
        return current

    def get_concept(self, concept_id: str, *, scope_id: str) -> Optional[Concept]:
        target = self.resolve_id(scope_id, concept_id)
        for (sid, _bid), bundle in self._bundles.items():
            if sid != scope_id:
                continue
            for concept in bundle.concepts:
                if concept.id == target and not (concept.metadata or {}).get("merged_into"):
                    return concept
        return None

    def suggest_merges(self, *, scope_id: str) -> list[dict[str, Any]]:
        """Concepts that already share a key. A suggestion only, nothing is merged."""
        groups: dict[str, list[str]] = {}
        for concept in self._live_concepts(scope_id):
            key = concept_key(concept.canonical_name)
            if key:
                groups.setdefault(key, []).append(concept.id)
        return [{"key": key, "ids": ids} for key, ids in groups.items() if len(ids) > 1]

    def merge_concepts(
        self,
        *,
        scope_id: str,
        keep: str,
        drop: list[str],
        placements: Any = None,
    ) -> dict[str, Any]:
        """Fold drop into keep. Placements, source refs, claim refs and aliases move
        onto keep. The merge log is append-only. Drop stays on disk, marked merged,
        and later lookups follow the log to keep."""
        if not keep or not drop:
            raise WorkspaceKnowledgeError("keep and drop are required")
        if keep in drop:
            raise WorkspaceKnowledgeError("a concept cannot merge into itself")
        with _BUNDLE_LOCK:
            # An activation or an archive is followed by its reload in a separate step, so memory
            # can be older than disk here. Merging from memory would write the old bundle back.
            self.reload()
            keep_id = self.resolve_id(scope_id, keep)
            located = self._locate(scope_id, keep_id)
            if located is None:
                raise WorkspaceKnowledgeError(f"concept not found: {keep}")
            keep_bundle, keep_index, keep_concept = located
            if (keep_concept.metadata or {}).get("merged_into"):
                raise WorkspaceKnowledgeError(f"concept not found: {keep}")

            if len(set(drop)) != len(drop):
                raise WorkspaceKnowledgeError("drop lists the same concept twice")
            located_drops = []
            for drop_id in drop:
                if self._redirect.get((scope_id, drop_id)):
                    raise WorkspaceKnowledgeError(f"already merged: {drop_id}")
                found = self._locate(scope_id, drop_id)
                if found is None:
                    raise WorkspaceKnowledgeError(f"concept not found: {drop_id}")
                if found[2].id == keep_id:
                    raise WorkspaceKnowledgeError("a concept cannot merge into itself")
                located_drops.append(found)

            aliases = list(keep_concept.aliases)
            refs = list(keep_concept.source_refs)
            domains = list(keep_concept.domains)
            citations = _concept_citations(keep_concept)
            # The merge is built on copies. Memory changes only after the files and the log row are written.
            before: dict[str, KnowledgeBundle] = {}
            after: dict[str, KnowledgeBundle] = {}

            def put(bundle: KnowledgeBundle, index: int, concept: Concept) -> None:
                before[bundle.id] = bundle
                copy = after.setdefault(bundle.id, bundle.model_copy(update={"concepts": list(bundle.concepts)}))
                copy.concepts[index] = concept

            for bundle, index, concept in located_drops:
                citations += _concept_citations(concept)
                refs = list(dict.fromkeys([*refs, *concept.source_refs]))
                domains = list(dict.fromkeys([*domains, *concept.domains]))
                for name in [*concept.aliases, concept.canonical_name]:
                    if name and name != keep_concept.canonical_name and name not in aliases:
                        aliases.append(name)
                meta = dict(concept.metadata or {})
                meta["merged_into"] = keep_id
                put(bundle, index, concept.model_copy(update={"metadata": meta, "status": "MERGED"}))

            keep_meta = dict(keep_concept.metadata or {})
            keep_meta["citation_count"] = citations
            merged = {"aliases": aliases, "source_refs": refs, "domains": domains, "metadata": keep_meta}
            put(keep_bundle, keep_index, keep_concept.model_copy(update=merged))

            copied: list[str] = []
            written: list[KnowledgeBundle] = []
            try:
                for bundle in after.values():
                    written.append(before[bundle.id])
                    self._write_bundle(scope_id, bundle)
                # attach() finds a placement by concept and domain, so a retry after a failure
                # below lands on the same placements and the row then names them.
                if placements is not None:
                    for drop_id in drop:
                        copied.extend(_copy_concept_placements(placements, scope_id, keep_id, drop_id))
                row = {
                    "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "scope_id": scope_id,
                    "keep": keep_id,
                    "drop": list(drop),
                    "aliases": aliases,
                    "source_refs": refs,
                    "citation_count": citations,
                    "placement_ids": copied,
                }
                if self._persist:
                    path = self._root / scope_id / "merges.jsonl"
                    path.parent.mkdir(parents=True, exist_ok=True)
                    append_jsonl_line(path, json.dumps(row, ensure_ascii=False))
            except Exception:
                for bundle in written:
                    try:
                        self._write_bundle(scope_id, bundle)
                    except Exception:
                        logging.getLogger(__name__).exception(
                            "merge failed and bundle %s could not be put back; it may show a merge the log lacks",
                            bundle.id,
                        )
                raise

            with self._lock:
                for bundle in after.values():
                    self._bundles[(scope_id, bundle.id)] = bundle
                for drop_id in drop:
                    self._redirect[(scope_id, drop_id)] = keep_id
            if self._persist:
                record_change(
                    CONCEPTS_MERGED,
                    subject_kind="concept",
                    subject_id=keep_id,
                    summary=f"Merged {len(drop)} concept(s) into {keep_id}",
                    refs=list(drop),
                    tenant_id=scope_id,
                )
            return {
                "keep": keep_id,
                "drop": list(drop),
                "citation_count": citations,
                "aliases": aliases,
                "source_refs": refs,
                "placement_ids": copied,
            }

    def _live_concepts(self, scope_id: str) -> list[Concept]:
        out: list[Concept] = []
        for (sid, _bid), bundle in self._bundles.items():
            if sid != scope_id:
                continue
            for concept in bundle.concepts:
                if (concept.metadata or {}).get("merged_into"):
                    continue
                if self._redirect.get((scope_id, concept.id)):
                    continue
                out.append(concept)
        return out

    def _locate(self, scope_id: str, concept_id: str) -> Optional[tuple[KnowledgeBundle, int, Concept]]:
        for (sid, _bid), bundle in self._bundles.items():
            if sid != scope_id:
                continue
            for index, concept in enumerate(bundle.concepts):
                if concept.id == concept_id:
                    return bundle, index, concept
        return None

    def _write_bundle(self, scope_id: str, bundle: KnowledgeBundle) -> None:
        path = self._paths.get((scope_id, bundle.id))
        if not self._persist or path is None:
            return
        # Memory shows a concept whose keep is gone as unmerged. The file keeps that merge, or it
        # could never hold again, unless a later merge already moved the concept somewhere else.
        concepts = [
            concept.model_copy(update={"metadata": {**concept.metadata, "merged_into": keep}, "status": "MERGED"})
            if (keep := self._undone.get((scope_id, bundle.id, concept.id))) and not concept.metadata.get("merged_into")
            else concept
            for concept in bundle.concepts
        ]
        bundle = bundle.model_copy(update={"concepts": concepts})
        tmp = path.with_suffix(path.suffix + ".tmp")
        try:
            tmp.write_text(
                yaml.safe_dump(_refs_to_metadata(bundle).model_dump(mode="json"), allow_unicode=True, sort_keys=False),
                encoding="utf-8",
            )
            os.replace(tmp, path)
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass


def _refs_to_metadata(bundle: KnowledgeBundle, allowed: dict[str, set[str]] | None = None) -> KnowledgeBundle:
    """Move concept source refs this bundle does not hold into metadata. With `allowed`,
    only the refs the merge log gave that concept move; any other stays and fails validation."""
    own = {source.id for source in bundle.sources}
    concepts = []
    for concept in bundle.concepts:
        foreign = [
            ref
            for ref in concept.source_refs
            if ref not in own and (allowed is None or ref in allowed.get(concept.id, set()))
        ]
        if foreign:
            meta = dict(concept.metadata or {})
            earlier = meta.get(_MERGED_SOURCE_REFS)
            meta[_MERGED_SOURCE_REFS] = list(dict.fromkeys([*(earlier if isinstance(earlier, list) else []), *foreign]))
            concept = concept.model_copy(
                update={
                    "source_refs": [ref for ref in concept.source_refs if ref not in foreign],
                    "metadata": meta,
                }
            )
        concepts.append(concept)
    return bundle.model_copy(update={"concepts": concepts})


def _refs_from_metadata(bundle: KnowledgeBundle, allowed: dict[str, set[str]]) -> KnowledgeBundle:
    """Fold metadata refs back into source_refs, but only those the merge log gave that concept.
    The others stay in metadata, so the next write keeps them on disk for a hand repair."""
    concepts = []
    for concept in bundle.concepts:
        meta = dict(concept.metadata or {})
        if _MERGED_SOURCE_REFS in meta:
            merged = meta[_MERGED_SOURCE_REFS]
            vouched = allowed.get(concept.id, set())
            extra = [str(ref) for ref in merged] if isinstance(merged, list) else []
            unknown = [ref for ref in extra if ref not in vouched]
            if unknown or not isinstance(merged, list):
                logging.getLogger(__name__).warning(
                    "concept %s in bundle %s: %s refs no merge gave it stay out of source_refs: %s",
                    concept.id,
                    bundle.id,
                    _MERGED_SOURCE_REFS,
                    unknown or merged,
                )
            if unknown:
                meta[_MERGED_SOURCE_REFS] = unknown
            elif isinstance(merged, list):
                del meta[_MERGED_SOURCE_REFS]
            concept = concept.model_copy(
                update={
                    "source_refs": list(dict.fromkeys([*concept.source_refs, *(r for r in extra if r in vouched)])),
                    "metadata": meta,
                }
            )
        concepts.append(concept)
    return bundle.model_copy(update={"concepts": concepts})


def check_workspace_bundle(
    bundle: KnowledgeBundle, scope_id: str, merged_refs: dict[tuple[str, str], set[str]]
) -> KnowledgeBundle:
    """The store's one check of a bundle file it read: validate it with its merged-in refs set aside.
    A file written before SAI-575 holds them in source_refs; the merge log vouches for them, so it loads too."""
    allowed = {concept_id: refs for (sid, concept_id), refs in merged_refs.items() if sid == scope_id}
    bundle = _refs_to_metadata(bundle, allowed)
    try:
        validate_all(bundle)
    except KnowledgeValidationError as exc:
        raise KnowledgeLoadError(str(exc)) from exc
    return _refs_from_metadata(bundle, allowed)


def _undo_merges_without_a_keep(
    bundles: dict[tuple[str, str], KnowledgeBundle], redirect: dict[tuple[str, str], str]
) -> dict[tuple[str, str, str], str]:
    """A dropped concept answers as itself again while no loaded bundle holds its keep.

    A source read again, or archived, can take the keep away while the dropped concept's own source
    stays active; following the merge would then hide knowledge that is still there. Nothing is
    written here: the files and the log still record the merge, so it holds again once the keep is back.
    Concept ids are name slugs, so another bundle can hold its own copy of a dropped id; only a copy
    whose own file marks it merged is revived. Returns the copies revived, so a later bundle write can
    keep their merge in the file.
    """
    held = {(scope_id, concept.id) for (scope_id, _bid), bundle in bundles.items() for concept in bundle.concepts}
    orphaned = {key: keep_id for key, keep_id in redirect.items() if (key[0], keep_id) not in held}
    for key in orphaned:
        del redirect[key]
    revived: dict[tuple[str, str, str], str] = {}
    for (scope_id, bundle_id), bundle in list(bundles.items()):
        marked = {
            concept.id: keep_id
            for concept in bundle.concepts
            if (keep_id := orphaned.get((scope_id, concept.id)))
            and (concept.metadata.get("merged_into") or concept.status == "MERGED")
        }
        if not marked:
            continue
        revived.update({(scope_id, bundle_id, concept_id): keep_id for concept_id, keep_id in marked.items()})
        logging.getLogger(__name__).warning(
            "bundle %s: a merged concept answers as itself, no bundle holds the concept it was merged into", bundle_id
        )
        concepts = [
            concept.model_copy(
                update={"metadata": {k: v for k, v in concept.metadata.items() if k != "merged_into"}, "status": None}
            )
            if concept.id in marked
            else concept
            for concept in bundle.concepts
        ]
        bundles[(scope_id, bundle_id)] = bundle.model_copy(update={"concepts": concepts})
    return revived


def _concept_citations(concept: Concept) -> int:
    raw = (concept.metadata or {}).get("citation_count")
    if isinstance(raw, int) and not isinstance(raw, bool):
        return raw
    return len(concept.source_refs)


def _copy_concept_placements(placements: Any, workspace_id: str, keep_id: str, drop_id: str) -> list[str]:
    copied: list[str] = []
    for row in placements.for_knowledge(workspace_id=workspace_id, knowledge_ref=drop_id):
        if getattr(row, "lifecycle", "") == "REJECTED":
            continue
        placed = placements.attach(
            workspace_id=workspace_id,
            knowledge_ref=keep_id,
            domain_ref=row.domain_ref,
            by="merge",
            reason=f"merged from {drop_id}",
        )
        copied.append(placed.id)
    return copied
