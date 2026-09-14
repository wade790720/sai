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
    scope_dir = ws_root / destination_scope.id
    scope_dir.mkdir(parents=True, exist_ok=True)

    bundle_out = scope_dir / f"{promoted.id}.yaml"
    bundle_out.write_text(
        yaml.safe_dump(dump_knowledge_bundle(promoted), sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )

    segments_in = stage_dir / "segments.jsonl"
    if segments_in.is_file():
        segments_out = _segments_path_for(bundle_out)
        segments_out.write_text(segments_in.read_text(encoding="utf-8"), encoding="utf-8")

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
        self._bundles: dict[str, KnowledgeBundle] = {}
        self._segments_by_source: dict[str, list[SourceSegment]] = {}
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
            for bundle_path in sorted(scope_dir.glob("*.yaml")):
                scanned += 1
                try:
                    bundle = load_knowledge_bundle(bundle_path, validate=True)
                except Exception:  # noqa: BLE001 — one bad bundle must not break startup
                    skipped += 1
                    continue
                self._bundles[bundle.id] = bundle
                loaded += 1

                seg_path = _segments_path_for(bundle_path)
                rows, _stats = read_jsonl_safe(seg_path)
                for row in rows:
                    try:
                        seg = SourceSegment.model_validate(row)
                    except Exception:  # noqa: BLE001
                        continue
                    self._segments_by_source.setdefault(seg.source_ref, []).append(seg)

        for segs in self._segments_by_source.values():
            segs.sort(key=lambda s: s.ordinal)

        self._load_stats = {"files_scanned": scanned, "bundles_loaded": loaded, "skipped_files": skipped}

    @property
    def root(self) -> Path:
        return self._root

    def list_bundles(self, *, scope_id: Optional[str] = None) -> list[KnowledgeBundle]:
        bundles = list(self._bundles.values())
        if scope_id:
            bundles = [b for b in bundles if b.scope.id == scope_id]
        return bundles

    def list_sources(self, *, scope_id: Optional[str] = None) -> list[Source]:
        out: list[Source] = []
        for bundle in self.list_bundles(scope_id=scope_id):
            out.extend(bundle.sources)
        return out

    def get_segments(self, source_id: str) -> list[SourceSegment]:
        return list(self._segments_by_source.get(source_id, []))

    def reload(self) -> None:
        """Re-scan disk — used right after an explicit promote_bundle() call
        so the same running process can retrieve newly activated knowledge
        without a restart."""
        if not self._persist:
            return
        self._bundles.clear()
        self._segments_by_source.clear()
        self._load_existing()

    def stats(self) -> dict[str, int]:
        return {
            "persistent": self._persist,
            "bundles": len(self._bundles),
            "sources": sum(len(b.sources) for b in self._bundles.values()),
            **self._load_stats,
        }
