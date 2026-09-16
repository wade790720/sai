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

from pathlib import Path
from typing import Optional, Union

import yaml

from sai.knowledge.ingestion.models import SourceSegment
from sai.knowledge.ingestion.pipeline import default_staging_root
from sai.knowledge.loader import (
    KnowledgeLoadError,
    dump_knowledge_bundle,
    load_knowledge_bundle,
    parse_knowledge_dict,
)
from sai.knowledge.models import KnowledgeBundle, KnowledgeScope, KnowledgeScopeKind, Source
from sai.paths import get_sai_root
from sai.jsonl_store import read_jsonl_safe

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
    return promoted


class WorkspaceKnowledgeStore:
    """Loads activated (promoted) Workspace/Pack KnowledgeBundles from disk.

    Startup restoration: replays every *.yaml under data/knowledge/workspace/
    (or persist_dir). A malformed bundle file is skipped and counted, never
    raised — same discipline as RuntimeEventStore/PersonalContextStore.
    """

    def __init__(self, *, persist: bool = True, persist_dir: Optional[PathLike] = None) -> None:
        self._persist = persist
        self._root = Path(persist_dir) if persist_dir else default_workspace_root()
        # Bundle identity (bundle.id) is only unique within its own scope
        # (K-002.3) — keying bundles by bare id would let a second scope's
        # bundle silently overwrite/merge with a same-id bundle from another
        # scope. Canonical key is (scope_id, bundle_id) everywhere internally.
        self._bundles: dict[tuple[str, str], KnowledgeBundle] = {}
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
        if not self._root.exists():
            return
        scanned = 0
        loaded = 0
        skipped = 0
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
                self._bundles[(scope_id, bundle.id)] = bundle
                loaded += 1

                seg_path = _segments_path_for(bundle_path)
                rows, _stats = read_jsonl_safe(seg_path)
                for row in rows:
                    try:
                        seg = SourceSegment.model_validate(row)
                    except Exception:  # noqa: BLE001
                        continue
                    self._segments_by_key.setdefault(
                        (scope_id, bundle.id, seg.source_ref), []
                    ).append(seg)

        for segs in self._segments_by_key.values():
            segs.sort(key=lambda s: s.ordinal)

        self._load_stats = {"files_scanned": scanned, "bundles_loaded": loaded, "skipped_files": skipped}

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
        without a restart."""
        if not self._persist:
            return
        self._bundles.clear()
        self._segments_by_key.clear()
        self._load_existing()

    def stats(self) -> dict[str, int]:
        return {
            "persistent": self._persist,
            "bundles": len(self._bundles),
            "sources": sum(len(b.sources) for b in self._bundles.values()),
            **self._load_stats,
        }
