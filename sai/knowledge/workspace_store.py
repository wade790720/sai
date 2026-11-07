"""Workspace Knowledge persistence + explicit activation (MVP-003).

K-003A stages a Source-only KnowledgeBundle under STAGING scope and never
writes into the requested destination. This module adds the smallest
explicit seam to actually get it there:

    promote_bundle(run_id, destination_scope=workspace.local-default)

Deterministic, provenance-preserving (the original Source id, content_hash,
and ingestion_run_id are carried forward unchanged — only `scope` and the
bundle `id` change), and never automatic — nothing calls this except an
explicit operator/API call.

Reuses the existing YAML KnowledgeBundle format (sai.knowledge.loader) and
the existing SourceSegment JSONL shape from K-003A — no new serialization
format, no database.
"""

from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional, Union

import yaml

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
from sai.changes import CONCEPTS_MERGED, SOURCE_ACTIVATED, record_change
from sai.paths import get_sai_root
from sai.jsonl_store import append_jsonl_line, read_jsonl_safe

PathLike = Union[str, Path]


class WorkspaceKnowledgeError(ValueError):
    """Raised when a promotion or workspace knowledge operation cannot complete."""


def default_workspace_root() -> Path:
    return get_sai_root() / "data" / "knowledge" / "workspace"


def _segments_path_for(bundle_path: Path) -> Path:
    return bundle_path.parent / f"{bundle_path.stem}.segments.jsonl"


def safe_scope_dir(root: Path, scope_id: str) -> Path:
    """Resolve a scope directory that is provably inside `root`.

    AUDIT-CORR-001 F07: scope ids reached the filesystem by bare join, so an
    id like `../escape` wrote outside the workspace root entirely. Validated
    by resolved-path containment rather than by stripping "..", which string
    filtering never gets right (separators, absolute paths, encodings).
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


def promote_bundle(
    run_id_or_dir: PathLike,
    *,
    destination_scope: KnowledgeScope,
    staging_root: Optional[PathLike] = None,
    workspace_root: Optional[PathLike] = None,
) -> KnowledgeBundle:
    """Explicitly activate a K-003A staged bundle into Workspace/Pack scope.

    No silent promotion: this is only ever called deliberately (API/CLI).
    Rejects STAGING as a destination (must be workspace or knowledge_pack,
    matching IngestionRequest's own validation).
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

    bundle_out = scope_dir / f"{promoted.id}.yaml"
    segments_out = _segments_path_for(bundle_out)
    segments_in = stage_dir / "segments.jsonl"

    # AUDIT-CORR-001 F15: activation is all-or-nothing from the user's point
    # of view. Writing the bundle YAML first and the segments second meant a
    # failed segment write left a Source that loaded as active with zero
    # segments and no visible error. Stage both beside the destination, then
    # publish by rename — a failure leaves nothing activated.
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

    # Stage the complete new generation. Nothing here is visible to a reader:
    # the store only discovers bundles by globbing *.yaml.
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

    # AUDIT-CORR-001-D F15: publish as one semantic commit.
    #
    # Two live files cannot be renamed in a single syscall, and the previous
    # version of this code simply issued two independent replace() calls. On a
    # REPEAT activation — the same staging run id, so the same destination
    # filenames — a failure between them left `old bundle metadata + NEW
    # segments` live: a combination that was never activated and whose
    # provenance is a lie. The previous generation is now moved aside first
    # and put back on any failure, so the live pair is either entirely the new
    # generation or entirely the old one.
    #
    # ponytail: this is a rollback, not a journal. A hard crash *between* the
    # restore renames still needs the .bak files to be recovered by hand; a
    # single-pointer generation directory would close that, at the cost of
    # changing the on-disk layout every reader already understands.
    had_bundle = bundle_out.exists()
    had_segments = segments_out.exists()
    try:
        if had_bundle:
            bundle_out.replace(backup_bundle)
        # The live segments are moved aside even when the new generation has
        # none: the pair must describe ONE generation, so "new bundle + the
        # previous generation's segments" is as wrong as the reverse.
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
                    # Nothing was live here before, so anything the failed
                    # publish left behind is orphan state, not a version.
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
        SOURCE_ACTIVATED, subject_kind="bundle", subject_id=promoted.id,
        summary=f"Activated {len(promoted.sources)} source(s)",
        refs=[f"run:{stage_dir.name}", *(s.id for s in promoted.sources)], tenant_id=destination_scope.id,
    )
    return promoted


def archive_promoted_bundle(
    run_id: str,
    *,
    destination_scope: KnowledgeScope,
    workspace_root: Optional[PathLike] = None,
) -> bool:
    """Park one promoted bundle outside the live ``*.yaml`` set.

    The store loads only ``*.yaml`` (see ``_load_existing``). Promote already
    parks a previous generation beside the live name before publishing; this
    uses that same step, with a durable ``.archived`` suffix, so a reload
    cannot retrieve the text. The bytes stay on disk. A second call, once the
    live file is gone, changes nothing.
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
    raised — same discipline as RuntimeEventStore/PersonalContextStore.
    """

    def __init__(self, *, persist: bool = True, persist_dir: Optional[PathLike] = None) -> None:
        self._persist = persist
        self._root = Path(persist_dir) if persist_dir else default_workspace_root()
        self._lock = threading.Lock()
        # Bundle identity (bundle.id) is only unique within its own scope
        # (K-002.3) — keying bundles by bare id would let a second scope's
        # bundle silently overwrite/merge with a same-id bundle from another
        # scope. Canonical key is (scope_id, bundle_id) everywhere internally.
        self._bundles: dict[tuple[str, str], KnowledgeBundle] = {}
        self._paths: dict[tuple[str, str], Path] = {}
        self._redirect: dict[tuple[str, str], str] = {}
        self._merge_rows: list[dict[str, Any]] = []
        # Segment/source identity (source_id, segment object_id) also repeats
        # across scopes AND across bundles within one scope (K-003A restarts
        # segment numbering per ingestion run) — keyed by (scope_id, source_id)
        # so a same-named source in a different scope can never contaminate
        # this scope's retrieval (FOUNDATION-CORR-001 §5/§6).
        # AUDIT-CORR-001 F08: (scope_id, source_id) was not a unique key —
        # K-003A restarts segment numbering per ingestion run, so two bundles
        # in ONE scope can legitimately carry the same source_id. Keying
        # without the bundle let the second activation overwrite the first
        # and made retrieval report the wrong bundle as provenance.
        self._segments_by_key: dict[tuple[str, str, str], list[SourceSegment]] = {}
        self._load_stats = {"files_scanned": 0, "bundles_loaded": 0, "skipped_files": 0}
        if self._persist:
            self._load_existing()

    def _load_existing(self) -> None:
        """Fill local maps, then publish them in one assignment of the live dicts.

        Clearing the live dicts first let a chat iterating list_sources() see
        an empty store, or a dict that changed size, while an activation
        reload was still reading disk.
        """
        bundles: dict[tuple[str, str], KnowledgeBundle] = {}
        paths: dict[tuple[str, str], Path] = {}
        segments: dict[tuple[str, str, str], list[SourceSegment]] = {}
        scanned = 0
        loaded = 0
        skipped = 0
        if self._root.exists():
            for scope_dir in sorted(p for p in self._root.iterdir() if p.is_dir()):
                scope_id = scope_dir.name
                for bundle_path in sorted(scope_dir.glob("*.yaml")):
                    scanned += 1
                    try:
                        bundle = load_knowledge_bundle(bundle_path, validate=True)
                    except Exception:  # noqa: BLE001 — one bad bundle must not break startup
                        skipped += 1
                        continue
                    if bundle.scope.id != scope_id:
                        # Directory placement must agree with the bundle's own declared
                        # scope — a mismatch here would be exactly the kind of silent
                        # cross-scope contamination this task exists to close.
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
                        except Exception:  # noqa: BLE001
                            continue
                        segments.setdefault(
                            (scope_id, bundle.id, seg.source_ref), []
                        ).append(seg)

        for segs in segments.values():
            segs.sort(key=lambda s: s.ordinal)

        merge_rows, redirect = self._read_merges()
        with self._lock:
            self._paths = paths
            self._segments_by_key = segments
            self._redirect = redirect
            self._merge_rows = merge_rows
            self._load_stats = {"files_scanned": scanned, "bundles_loaded": loaded, "skipped_files": skipped}
            # Last: list_sources() flips from the previous complete generation
            # to the next one, and never observes the maps half-filled.
            self._bundles = bundles

    def _read_merges(self) -> tuple[list[dict[str, Any]], dict[tuple[str, str], str]]:
        rows: list[dict[str, Any]] = []
        redirect: dict[tuple[str, str], str] = {}
        if not self._root.exists():
            return rows, redirect
        for scope_dir in sorted(p for p in self._root.iterdir() if p.is_dir()):
            file_rows, _stats = read_jsonl_safe(scope_dir / "merges.jsonl")
            for row in file_rows:
                if not isinstance(row, dict):
                    continue
                rows.append(row)
                keep = str(row.get("keep") or "")
                for drop_id in row.get("drop") or []:
                    if keep and drop_id:
                        redirect[(scope_dir.name, str(drop_id))] = keep
        return rows, redirect

    @property
    def root(self) -> Path:
        return self._root

    def list_bundles(self, *, scope_id: Optional[str] = None) -> list[KnowledgeBundle]:
        if scope_id:
            return [b for (sid, _bid), b in self._bundles.items() if sid == scope_id]
        return list(self._bundles.values())

    def list_sources(self, *, scope_id: Optional[str] = None) -> list[Source]:
        out: list[Source] = []
        for bundle in self.list_bundles(scope_id=scope_id):
            out.extend(bundle.sources)
        return out

    def get_segments(
        self, source_id: str, *, scope_id: str, bundle_id: Optional[str] = None
    ) -> list[SourceSegment]:
        """scope_id is required — a bare source_id is not a safe global key
        (the same source_id can legitimately exist in two different scopes
        with entirely different content; see FOUNDATION-CORR-001 §5/§6).

        `bundle_id` narrows further (AUDIT-CORR-001 F08): the same source_id
        also repeats across bundles inside one scope. Callers that know which
        bundle they are describing must pass it, or provenance will name a
        bundle the text did not come from. Omitting it returns every matching
        source's segments across the scope, which is only correct for callers
        that genuinely have no bundle context.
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
        """Re-scan disk — used right after an explicit promote_bundle() call
        so the same running process can retrieve newly activated knowledge
        without a restart. The previous maps stay visible until the new ones
        are assigned."""
        if not self._persist:
            return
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
        """Concepts that already share a key. A suggestion only — nothing is merged."""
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
        with self._lock:
            keep_id = self.resolve_id(scope_id, keep)
            located = self._locate(scope_id, keep_id)
            if located is None:
                raise WorkspaceKnowledgeError(f"concept not found: {keep}")
            keep_bundle, keep_index, keep_concept = located
            if (keep_concept.metadata or {}).get("merged_into"):
                raise WorkspaceKnowledgeError(f"concept not found: {keep}")

            aliases = list(keep_concept.aliases)
            refs = list(keep_concept.source_refs)
            claims = list(keep_concept.claim_refs)
            domains = list(keep_concept.domains)
            citations = _concept_citations(keep_concept)
            copied: list[str] = []
            # Keep's bundle is first, so it is written before any drop's bundle.
            touched: dict[str, KnowledgeBundle] = {keep_bundle.id: keep_bundle}

            # All or nothing: check every drop before the first change.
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
                located_drops.append((drop_id, found))

            for drop_id, (bundle, index, concept) in located_drops:
                citations += _concept_citations(concept)
                refs = list(dict.fromkeys([*refs, *concept.source_refs]))
                claims = list(dict.fromkeys([*claims, *concept.claim_refs]))
                domains = list(dict.fromkeys([*domains, *concept.domains]))
                for name in [*concept.aliases, concept.canonical_name]:
                    if name and name != keep_concept.canonical_name and name not in aliases:
                        aliases.append(name)
                meta = dict(concept.metadata or {})
                meta["merged_into"] = keep_id
                bundle.concepts[index] = concept.model_copy(update={"metadata": meta, "status": "MERGED"})
                touched[bundle.id] = bundle
                self._redirect[(scope_id, drop_id)] = keep_id
                if placements is not None:
                    copied.extend(_copy_concept_placements(placements, scope_id, keep_id, drop_id))

            keep_meta = dict(keep_concept.metadata or {})
            keep_meta["citation_count"] = citations
            keep_bundle.concepts[keep_index] = keep_concept.model_copy(update={
                "aliases": aliases,
                "source_refs": refs,
                "claim_refs": claims,
                "domains": domains,
                "metadata": keep_meta,
            })
            for bundle in touched.values():
                self._write_bundle(scope_id, bundle)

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
            self._merge_rows.append(row)
            if self._persist:
                path = self._root / scope_id / "merges.jsonl"
                path.parent.mkdir(parents=True, exist_ok=True)
                append_jsonl_line(path, json.dumps(row, ensure_ascii=False))
                record_change(
                    CONCEPTS_MERGED, subject_kind="concept", subject_id=keep_id,
                    summary=f"Merged {len(drop)} concept(s) into {keep_id}", refs=list(drop), tenant_id=scope_id,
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
        # Same publish as promote_bundle: a crash while writing the temp file
        # leaves the live YAML untouched. A half file would be skipped on the
        # next load and the whole bundle would disappear.
        tmp = path.with_suffix(path.suffix + ".tmp")
        try:
            tmp.write_text(
                yaml.safe_dump(bundle.model_dump(mode="json"), allow_unicode=True, sort_keys=False),
                encoding="utf-8",
            )
            os.replace(tmp, path)
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass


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
