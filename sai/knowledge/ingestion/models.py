"""Knowledge ingestion runtime models (K-003A).

Separate from epistemic KnowledgeBundle types. Ingestion is a pipeline,
not Kernel truth.
"""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from sai.knowledge.models import KnowledgeScope, KnowledgeScopeKind

NORMALIZATION_VERSION = "normalize.v2"  # v2: boilerplate step (INGEST-CLEAN-001)
SEGMENTATION_VERSION = "segment.v2"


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
    model_config = ConfigDict(extra="forbid")

    source_path: str
    requested_destination_scope: KnowledgeScope
    run_id: str | None = None
    source_type: IngestionSourceType | None = None
    title: str | None = None
    authors: list[str] = Field(default_factory=list)
    published_at: str | None = None
    uri: str | None = None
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
    model_config = ConfigDict(extra="forbid")

    id: str
    ordinal: int
    text: str
    heading: str | None = None
    char_start: int
    char_end: int
    source_ref: str
    content_hash: str | None = None
    #: PDF only (LIB-IDEAL-002): the physical page (1-based) the segment sits on.
    #: None for other types, and for segments staged before page maps existed.
    page: int | None = None


class ExtractorState(BaseModel):
    """Who turned the source into text when a model did: status "ocr" names the vision
    provider, model and prompt version. Text read without a model stays "not_run"."""

    model_config = ConfigDict(extra="forbid")

    status: str = "not_run"
    provider: str | None = None
    model: str | None = None
    prompt_schema_version: str | None = None


class IngestionSourceRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    knowledge_source_id: str
    source_type: IngestionSourceType
    title: str
    authors: list[str] = Field(default_factory=list)
    original_path: str
    uri: str | None = None
    published_at: str | None = None
    ingested_at: str
    content_hash: str
    byte_length: int
    char_length: int
    #: HTML only: images the page references, {src (as written), alt}.
    #: Figures of the source, not Knowledge.
    images: list[dict[str, str]] = Field(default_factory=list)


class IngestionRun(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str
    created_at: str
    status: IngestionRunStatus
    source: IngestionSourceRecord | None = None
    requested_destination_scope: KnowledgeScope
    staging_scope: KnowledgeScope
    content_hash: str | None = None
    normalization_version: str = NORMALIZATION_VERSION
    segmentation_version: str = SEGMENTATION_VERSION
    segment_count: int = 0
    #: INGEST-CLEAN-001: removed boilerplate (count, reasons, samples; the full list is boilerplate.json).
    boilerplate: dict[str, Any] | None = None
    #: INGEST-CLEAN-001: garbled-text check (sai.knowledge.ingestion.quality.text_quality).
    text_quality: dict[str, Any] | None = None
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    extractor: ExtractorState = Field(default_factory=ExtractorState)
    artifact_dir: str | None = None
    manifest_path: str | None = None
    staged_bundle_path: str | None = None
