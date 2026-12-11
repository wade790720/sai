"""Knowledge ingestion runtime models (K-003A).

Separate from epistemic KnowledgeBundle types. Ingestion is a pipeline,
not Kernel truth.
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from sai.knowledge.models import KnowledgeScope, KnowledgeScopeKind


NORMALIZATION_VERSION = "normalize.v2"  # v2: boilerplate step (INGEST-CLEAN-001)
SEGMENTATION_VERSION = "segment.v1"


class IngestionSourceType(str, Enum):
    TEXT = "TEXT"
    MARKDOWN = "MARKDOWN"
    HTML = "HTML"
    PDF = "PDF"
    #: A standalone image whose text a vision route transcribed (image_ocr, MODEL_DERIVED).
    IMAGE = "IMAGE"


class IngestionRunStatus(str, Enum):
    CREATED = "CREATED"
    NORMALIZED = "NORMALIZED"
    SEGMENTED = "SEGMENTED"
    STAGED = "STAGED"
    FAILED = "FAILED"


class IngestionRequest(BaseModel):
    """Request to stage a local text/markdown/HTML/PDF source."""

    model_config = ConfigDict(extra="forbid")

    source_path: str
    requested_destination_scope: KnowledgeScope
    run_id: Optional[str] = None
    source_type: Optional[IngestionSourceType] = None
    title: Optional[str] = None
    authors: list[str] = Field(default_factory=list)
    published_at: Optional[str] = None
    uri: Optional[str] = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("requested_destination_scope")
    @classmethod
    def destination_must_be_final(cls, v: KnowledgeScope) -> KnowledgeScope:
        if v.kind == KnowledgeScopeKind.STAGING:
            raise ValueError(
                "requested_destination_scope cannot be staging — "
                "runtime always stages first; destination must be workspace or knowledge_pack"
            )
        if v.kind not in {KnowledgeScopeKind.WORKSPACE, KnowledgeScopeKind.KNOWLEDGE_PACK}:
            raise ValueError(
                f"requested_destination_scope.kind must be workspace or knowledge_pack, got {v.kind}"
            )
        return v


class SourceSegment(BaseModel):
    """Deterministic source segment for future extraction provenance."""

    model_config = ConfigDict(extra="forbid")

    id: str
    ordinal: int
    text: str
    heading: Optional[str] = None
    char_start: int
    char_end: int
    source_ref: str
    content_hash: Optional[str] = None
    #: PDF only (LIB-IDEAL-002): the physical page (1-based) the segment sits on.
    #: None for other types, and for segments staged before page maps existed.
    page: Optional[int] = None


class ExtractorState(BaseModel):
    """Who turned the source into text when a model did: status "ocr" names the vision
    provider, model and prompt version. Text read without a model stays "not_run"."""

    model_config = ConfigDict(extra="forbid")

    status: str = "not_run"
    provider: Optional[str] = None
    model: Optional[str] = None
    prompt_schema_version: Optional[str] = None


class IngestionSourceRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    knowledge_source_id: str
    source_type: IngestionSourceType
    title: str
    authors: list[str] = Field(default_factory=list)
    original_path: str
    uri: Optional[str] = None
    published_at: Optional[str] = None
    ingested_at: str
    content_hash: str
    byte_length: int
    char_length: int
    #: HTML only: images the page references, {src (as written), alt}.
    #: Figures of the source, not Knowledge.
    images: list[dict[str, str]] = Field(default_factory=list)


class IngestionRun(BaseModel):
    """Machine-readable record of one staging ingestion run."""

    model_config = ConfigDict(extra="forbid")

    run_id: str
    created_at: str
    status: IngestionRunStatus
    source: Optional[IngestionSourceRecord] = None
    requested_destination_scope: KnowledgeScope
    staging_scope: KnowledgeScope
    content_hash: Optional[str] = None
    normalization_version: str = NORMALIZATION_VERSION
    segmentation_version: str = SEGMENTATION_VERSION
    segment_count: int = 0
    #: INGEST-CLEAN-001: removed boilerplate (count, reasons, samples; the full list is boilerplate.json).
    boilerplate: Optional[dict[str, Any]] = None
    #: INGEST-CLEAN-001: garbled-text check (sai.knowledge.ingestion.quality.text_quality).
    text_quality: Optional[dict[str, Any]] = None
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    extractor: ExtractorState = Field(default_factory=ExtractorState)
    artifact_dir: Optional[str] = None
    manifest_path: Optional[str] = None
    staged_bundle_path: Optional[str] = None
