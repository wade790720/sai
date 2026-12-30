"""Knowledge ingestion pipeline from SOURCE to STAGING (K-003A, no AI)."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from itertools import count
from pathlib import Path
from typing import Any
from uuid import uuid4

import yaml

from sai.changes import SOURCE_IMPORTED, record_change
from sai.knowledge.ingestion.intake import (
    IngestionIntakeError,
    OcrReader,
    load_source,
    resolve_source_type,
)
from sai.knowledge.ingestion.models import (
    NORMALIZATION_VERSION,
    SEGMENTATION_VERSION,
    ExtractorState,
    IngestionRequest,
    IngestionRun,
    IngestionRunStatus,
    IngestionSourceRecord,
)
from sai.knowledge.ingestion.normalize import content_sha256, normalize_text, strip_boilerplate
from sai.knowledge.ingestion.quality import text_quality
from sai.knowledge.ingestion.segment import segment_text
from sai.knowledge.loader import dump_knowledge_bundle, parse_knowledge_dict
from sai.knowledge.models import (
    KnowledgeBundle,
    KnowledgeObjectType,
    KnowledgeScope,
    KnowledgeScopeKind,
    Source,
    SourceKind,
)
from sai.paths import get_sai_root

PathLike = str | Path


class IngestionError(ValueError):
    """Raised when an ingestion run cannot complete.

    `code` names why a source was unreadable (e.g. pdf_no_text_layer), when known.
    """

    def __init__(self, message: str, code: str | None = None) -> None:
        super().__init__(message)
        self.code = code


def default_staging_root() -> Path:
    return get_sai_root() / "data" / "knowledge" / "staging"


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _slug_run_id(content_hash: str, explicit: str | None = None) -> str:
    if explicit:
        rid = explicit.strip()
        if not rid:
            raise IngestionError("run_id must be non-empty when provided")
        if not re.fullmatch(r"[A-Za-z0-9._-]+", rid):
            raise IngestionError(
                "run_id may only contain letters, digits, '.', '_' or '-'"
            )
        return rid
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return f"ingest-{stamp}-{content_hash[:8]}"


def _new_run_folder(root: Path, content_hash: str, explicit: str | None) -> Path:
    """The folder of this run, made here and named by its id. Two files can have one text and come in within one second:
    the id of the later one ends with a number."""
    name = _slug_run_id(content_hash, explicit)
    for n in count(1):
        folder = root / (name if n == 1 else f"{name}-{n}")
        try:
            folder.mkdir()
            return folder
        except FileExistsError:
            if explicit:
                raise IngestionError(f"ingestion run_id already exists: {name} ({folder})") from None
    raise AssertionError  # count() has no end


def _source_kind_for_type(source_type) -> SourceKind:
    from sai.knowledge.ingestion.models import IngestionSourceType

    if source_type in (IngestionSourceType.MARKDOWN, IngestionSourceType.HTML):
        return SourceKind.ARTICLE
    return SourceKind.OTHER


def _write_json(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    lines = [json.dumps(row, ensure_ascii=False) for row in rows]
    path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")


def run_ingestion(
    request: IngestionRequest,
    *,
    staging_root: PathLike | None = None,
    ocr: OcrReader | None = None,
) -> IngestionRun:
    """Normalize and segment a source into a staging KnowledgeBundle.

    Never writes into the requested destination scope. Always stages first.
    No Concept extraction. A model reads only an image, through `ocr`, which
    the caller builds from the vision routes the person approved.
    """
    from sai.knowledge.standing_grant import IMPORT_CONSENT, consent_on_file  # it imports this module

    # An import that runs in Sai says which consent it began under. For the others it is read here, before any step.
    metadata = dict(request.metadata)
    if IMPORT_CONSENT not in metadata:
        metadata[IMPORT_CONSENT] = consent_on_file(request.requested_destination_scope.id)
    root = Path(staging_root) if staging_root else default_staging_root()
    root.mkdir(parents=True, exist_ok=True)

    created_at = _now_iso()
    source_path = Path(request.source_path)
    warnings: list[str] = []
    errors: list[str] = []

    staging_scope_placeholder = KnowledgeScope(
        kind=KnowledgeScopeKind.STAGING,
        id="staging.pending",
    )
    run = IngestionRun(
        run_id="pending",
        created_at=created_at,
        status=IngestionRunStatus.CREATED,
        requested_destination_scope=request.requested_destination_scope,
        staging_scope=staging_scope_placeholder,
        warnings=warnings,
        errors=errors,
        extractor=ExtractorState(),
    )

    try:
        source_type = resolve_source_type(source_path, request.source_type)
        loaded = load_source(source_path, source_type, ocr)
    except (IngestionIntakeError, ValueError) as exc:
        run.status = IngestionRunStatus.FAILED
        run.errors.append(str(exc))
        raise IngestionError(str(exc), code=getattr(exc, "code", None)) from exc
    warnings.extend(loaded.warnings)
    if loaded.ocr:
        run.extractor = ExtractorState(
            status="ocr",
            provider=loaded.ocr["provider"],
            model=loaded.ocr["model"],
            prompt_schema_version=loaded.ocr["prompt_version"],
        )
    raw, pages, boilerplate = strip_boilerplate(loaded.text, loaded.pages)
    if boilerplate["skipped"]:
        warnings.append(f"boilerplate not removed: {boilerplate['skipped']}")

    normalized = normalize_text(raw)
    if not normalized.strip():
        msg = f"normalized source is empty: {source_path}"
        run.status = IngestionRunStatus.FAILED
        run.errors.append(msg)
        raise IngestionError(msg, code="source_empty")

    content_hash = content_sha256(normalized)
    artifact_dir = _new_run_folder(root, content_hash, request.run_id)
    run_id = artifact_dir.name
    staging_scope = KnowledgeScope(
        kind=KnowledgeScopeKind.STAGING,
        id=f"staging.{run_id}",
    )
    run.run_id = run_id
    run.staging_scope = staging_scope
    run.content_hash = content_hash
    run.status = IngestionRunStatus.NORMALIZED
    run.boilerplate = {k: v for k, v in boilerplate.items() if k != "removed"}
    run.text_quality = text_quality(normalized)
    if run.text_quality["low_quality"]:
        warnings.append("text looks garbled: " + ", ".join(run.text_quality["flags"]))

    run.artifact_dir = str(artifact_dir)

    knowledge_source_id = f"source.ingest.{run_id}"
    title = request.title or source_path.stem.replace("_", " ").replace("-", " ").strip() or run_id
    authors = list(request.authors)
    ingested_at = created_at

    source_record = IngestionSourceRecord(
        knowledge_source_id=knowledge_source_id,
        source_type=source_type,
        title=title,
        authors=authors,
        original_path=str(source_path.resolve()),
        uri=request.uri,
        published_at=request.published_at,
        ingested_at=ingested_at,
        content_hash=content_hash,
        byte_length=len(normalized.encode("utf-8")),
        char_length=len(normalized),
        images=loaded.images,
    )
    run.source = source_record

    (artifact_dir / "normalized.txt").write_text(normalized, encoding="utf-8")
    _write_json(artifact_dir / "source.json", source_record.model_dump(mode="json"))
    _write_json(artifact_dir / "boilerplate.json", boilerplate)

    if pages and normalized[: len(raw)] != raw:
        warnings.append("PDF page numbers are not available for this source")
        pages = None
    segments = segment_text(normalized, source_ref=knowledge_source_id, pages=pages)
    run.segment_count = len(segments)
    run.status = IngestionRunStatus.SEGMENTED
    if not segments:
        warnings.append("segmentation produced zero segments")
    _write_jsonl(
        artifact_dir / "segments.jsonl",
        [s.model_dump(mode="json") for s in segments],
    )

    notes = (
        f"K-003A staged intake. run_id={run_id}; "
        f"original_path={source_record.original_path}; "
        f"content_hash={content_hash}; "
        f"requested_destination={request.requested_destination_scope.kind.value}:"
        f"{request.requested_destination_scope.id}; "
        f"segments={len(segments)}"
    )
    staged_source = Source(
        id=knowledge_source_id,
        type=KnowledgeObjectType.SOURCE,
        source_kind=_source_kind_for_type(source_type),
        title=title,
        authors=authors,
        published_at=request.published_at,
        retrieved_at=ingested_at,
        uri=request.uri or source_record.original_path,
        notes=notes,
        metadata={
            "ingestion_run_id": run_id,
            "content_hash": content_hash,
            "source_type": source_type.value,
            "fixture": bool(metadata.get("fixture")),
            **({"images": loaded.images} if loaded.images else {}),
            **({"unread_chars": loaded.unread_chars} if loaded.unread_chars else {}),
            # ADR-048: the citation profile and growth read transcript_authority, so a model's transcription says so.
            **({"ocr": loaded.ocr, "transcript_authority": "MODEL_DERIVED"} if loaded.ocr else {}),
            # INGEST-CLEAN-001: a garbled source is flagged for the Library, not activated in bulk.
            "text_quality": {"low_quality": run.text_quality["low_quality"], "flags": run.text_quality["flags"]},
            **{k: v for k, v in metadata.items() if k != "fixture"},
            # Names this reading, so activating it again is told from activating a new reading without any clock.
            "reading_id": uuid4().hex,
        },
    )

    bundle_dict = {
        "id": f"bundle.staging.{run_id}",
        "version": "0.1",
        "title": f"Staging intake {run_id}",
        "description": "K-003A staging KnowledgeBundle — Source only; no semantic extraction.",
        "created_at": created_at,
        "scope": staging_scope.model_dump(mode="json"),
        "sources": [staged_source.model_dump(mode="json")],
        "concepts": [],
        "cases": [],
        "contexts": [],
        "patterns": [],
        "hypotheses": [],
        "principles": [],
        "relations": [],
    }

    try:
        bundle = parse_knowledge_dict(bundle_dict, validate=True, source=f"staging:{run_id}")
    except Exception as exc:
        msg = f"staged KnowledgeBundle validation failed: {exc}"
        run.status = IngestionRunStatus.FAILED
        run.errors.append(msg)
        _write_failed_manifest(run, artifact_dir)
        raise IngestionError(msg) from exc

    _assert_source_only_bundle(bundle)

    staged_path = artifact_dir / "staged_bundle.yaml"
    staged_path.write_text(
        yaml.safe_dump(
            dump_knowledge_bundle(bundle),
            sort_keys=False,
            allow_unicode=True,
        ),
        encoding="utf-8",
    )
    run.staged_bundle_path = str(staged_path)

    # Reserve extraction/ for K-003B
    (artifact_dir / "extraction").mkdir(exist_ok=True)
    (artifact_dir / "extraction" / ".gitkeep").write_text("", encoding="utf-8")

    run.status = IngestionRunStatus.STAGED
    run.warnings = warnings
    manifest_path = artifact_dir / "manifest.json"
    manifest = _build_manifest(run)
    _write_json(manifest_path, manifest)
    run.manifest_path = str(manifest_path)
    record_change(
        SOURCE_IMPORTED, subject_kind="source", subject_id=knowledge_source_id, summary=f"Imported: {title}",
        refs=[f"run:{run_id}"], tenant_id=request.requested_destination_scope.id,
    )
    return run


def _assert_source_only_bundle(bundle: KnowledgeBundle) -> None:
    forbidden = []
    for field in (
        "concepts",
        "cases",
        "contexts",
        "patterns",
        "hypotheses",
        "principles",
        "relations",
    ):
        if getattr(bundle, field):
            forbidden.append(field)
    if forbidden:
        raise IngestionError(
            "K-003A staged bundle must not contain semantic objects: "
            + ", ".join(forbidden)
        )
    if not bundle.sources:
        raise IngestionError("K-003A staged bundle must include a Source")
    if bundle.scope.kind != KnowledgeScopeKind.STAGING:
        raise IngestionError("staged bundle scope.kind must be staging")


def _build_manifest(run: IngestionRun) -> dict[str, Any]:
    return {
        "run_id": run.run_id,
        "created_at": run.created_at,
        "status": run.status.value,
        "source": run.source.model_dump(mode="json") if run.source else None,
        "requested_destination_scope": run.requested_destination_scope.model_dump(mode="json"),
        "staging_scope": run.staging_scope.model_dump(mode="json"),
        "content_hash": run.content_hash,
        "normalization_version": NORMALIZATION_VERSION,
        "segmentation_version": SEGMENTATION_VERSION,
        "segment_count": run.segment_count,
        "boilerplate": run.boilerplate,
        "text_quality": run.text_quality,
        "warnings": run.warnings,
        "errors": run.errors,
        "extractor": run.extractor.model_dump(mode="json"),
        "artifact_dir": run.artifact_dir,
        "staged_bundle_path": run.staged_bundle_path,
        "pipeline": "K-003A",
        "semantic_extraction": "not_run",
    }


def _write_failed_manifest(run: IngestionRun, artifact_dir: Path) -> None:
    try:
        path = artifact_dir / "manifest.json"
        _write_json(path, _build_manifest(run))
        run.manifest_path = str(path)
    except OSError:
        pass
