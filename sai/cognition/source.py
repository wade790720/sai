"""SourceEnvelope: the one contract every external source becomes (LIVING-001 §3).

Connectors produce a SourceEnvelope instead of widening IngestionRequest, so
the pipeline never grows a field and a branch per provider. What only one
provider can say goes in `metadata`.
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from sai.cognition.universe import UniverseRef
from sai.knowledge.ingestion.models import IngestionRequest, IngestionSourceType
from sai.knowledge.models import KnowledgeScope, KnowledgeScopeKind, SourceKind


class SourceProvider(str, Enum):
    """Where material came from.

    Future providers are listed now so a connector ticket adds an adapter,
    not an enum member and the branches that learn about it.
    """

    LOCAL_FILE = "LOCAL_FILE"
    NOTION = "NOTION"
    GOOGLE_DRIVE = "GOOGLE_DRIVE"
    NOTEBOOKLM = "NOTEBOOKLM"
    YOUTUBE = "YOUTUBE"
    WEB = "WEB"
    CONVERSATION = "CONVERSATION"
    OTHER = "OTHER"


_LOCAL_PROVIDERS = frozenset({SourceProvider.LOCAL_FILE, SourceProvider.CONVERSATION})


class SourceEnvelopeError(ValueError):
    """Raised when an envelope cannot be accepted or bridged."""


class SourceEnvelope(BaseModel):
    """A source, normalized, before it becomes Knowledge.

    Exactly one of `content` and `content_ref` is set, so provenance has one
    answer to what was ingested.
    """

    model_config = ConfigDict(extra="forbid")

    envelope_id: str
    provider: SourceProvider
    owner: UniverseRef

    title: str
    source_kind: SourceKind = SourceKind.OTHER

    content: Optional[str] = None
    content_ref: Optional[str] = None

    external_id: Optional[str] = None
    external_scope: Optional[str] = None

    uri: Optional[str] = None
    authors: list[str] = Field(default_factory=list)
    published_at: Optional[str] = None
    retrieved_at: Optional[str] = None
    created_at: Optional[str] = None

    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("envelope_id", "title")
    @classmethod
    def _nonempty(cls, v: str) -> str:
        text = str(v or "").strip()
        if not text:
            raise ValueError("envelope_id and title must be non-empty")
        return text

    @model_validator(mode="after")
    def _exactly_one_content(self) -> "SourceEnvelope":
        has_inline = bool(self.content and self.content.strip())
        has_ref = bool(self.content_ref and str(self.content_ref).strip())
        if has_inline == has_ref:
            raise ValueError(
                "exactly one of content / content_ref is required "
                f"(got content={has_inline}, content_ref={has_ref})"
            )
        return self

    @model_validator(mode="after")
    def _external_identity_is_complete(self) -> "SourceEnvelope":
        if self.provider not in _LOCAL_PROVIDERS and not (self.external_id or "").strip():
            raise ValueError(f"{self.provider.value} sources require external_id")
        return self

    def external_ref(self) -> Optional[str]:
        """Stable provider-side key: `notion:page-abc123`. None for local material."""
        if not self.external_id:
            return None
        return f"{self.provider.value.lower()}:{self.external_id}"

    def provenance(self) -> dict[str, Any]:
        """What has to survive into the Knowledge object."""
        return {
            "envelope_id": self.envelope_id,
            "provider": self.provider.value,
            "external_id": self.external_id,
            "external_scope": self.external_scope,
            "external_ref": self.external_ref(),
            "uri": self.uri,
            "owner_id": self.owner.owner_id,
            "workspace_id": self.owner.workspace_id,
            "universe_id": self.owner.universe_id,
            "retrieved_at": self.retrieved_at,
        }

    def to_ingestion_request(
        self,
        *,
        source_type: Optional[IngestionSourceType] = None,
        run_id: Optional[str] = None,
    ) -> IngestionRequest:
        """Bridge into the existing ingestion pipeline.

        Only `content_ref` envelopes cross, because the K-003A pipeline reads
        from a path. The adapter writes inline content to a file first.
        """
        if not self.content_ref:
            raise SourceEnvelopeError(
                "only content_ref envelopes can become an IngestionRequest — "
                "inline content must be written to a file by the adapter first"
            )
        return IngestionRequest(
            source_path=str(self.content_ref),
            requested_destination_scope=KnowledgeScope(
                kind=KnowledgeScopeKind.WORKSPACE, id=self.owner.workspace_id
            ),
            run_id=run_id,
            source_type=source_type,
            title=self.title,
            authors=list(self.authors),
            published_at=self.published_at,
            uri=self.uri,
            metadata={**dict(self.metadata), "source_envelope": self.provenance()},
        )

