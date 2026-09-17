"""SourceEnvelope — one contract every external source must become (LIVING-001 §3).

Today the only way material enters Knowledge is `IngestionRequest`, which
takes a `source_path` on the local disk. That is fine for a file and wrong
for everything coming next: a Notion page has a page id and a workspace, a
YouTube video has a channel and a video id, a Drive document has a file id
and a folder. Letting each connector widen IngestionRequest is how the
ingestion pipeline ends up with a provider-shaped field for every provider
and a branch for each one.

So connectors do not reach the pipeline. They produce a SourceEnvelope:

    NotionAdapter ─┐
    DriveAdapter  ─┼──► SourceEnvelope ──► IngestionRequest ──► existing pipeline
    YouTubeAdapter─┘

The envelope holds what every provider can say (identity, ownership, title,
kind, content, provenance) and keeps what only one provider can say in
`metadata`. Nothing provider-specific enters Knowledge Core.

This module defines the contract and the bridge into the existing pipeline.
It deliberately implements NO adapters — those are later tickets.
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

    Listing future providers now is deliberate: a connector ticket should add
    an adapter, not a new enum member plus every branch that has to learn
    about it. LOCAL_FILE covers today's only real path.
    """

    LOCAL_FILE = "LOCAL_FILE"
    NOTION = "NOTION"
    GOOGLE_DRIVE = "GOOGLE_DRIVE"
    NOTEBOOKLM = "NOTEBOOKLM"
    YOUTUBE = "YOUTUBE"
    WEB = "WEB"
    CONVERSATION = "CONVERSATION"
    OTHER = "OTHER"


# Material that originates here rather than at a provider: there is no
# external item to key on, so external_id is not required of them.
_LOCAL_PROVIDERS = frozenset({SourceProvider.LOCAL_FILE, SourceProvider.CONVERSATION})


class SourceEnvelopeError(ValueError):
    """Raised when an envelope cannot be accepted or bridged."""


class SourceEnvelope(BaseModel):
    """A source, normalized, before it becomes Knowledge.

    `content` and `content_ref` are mutually exclusive and one is required:
    an envelope that carries neither is a promise of material that does not
    exist, and one that carries both has two answers to "what did we ingest?"
    — the question provenance exists to settle.
    """

    model_config = ConfigDict(extra="forbid")

    envelope_id: str
    provider: SourceProvider
    owner: UniverseRef

    title: str
    source_kind: SourceKind = SourceKind.OTHER

    # Inline text, or a pointer to it (a local path today; a fetched artifact
    # path once connectors exist). Never a remote URL to be fetched at read
    # time — retrieval happens in the adapter, not in the pipeline.
    content: Optional[str] = None
    content_ref: Optional[str] = None

    # Provider-side identity. `external_scope` is the container the item came
    # from — a Notion workspace, a Drive folder, a YouTube channel — and is
    # what a future re-sync or revocation has to key on.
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
        """A remote provider must say which item it is talking about.

        Without external_id there is no way to tell a re-import of the same
        Notion page from a second page with the same title, so the store
        silently accumulates duplicates that all claim the same provenance.
        """
        if self.provider not in _LOCAL_PROVIDERS and not (self.external_id or "").strip():
            raise ValueError(f"{self.provider.value} sources require external_id")
        return self

    def external_ref(self) -> Optional[str]:
        """Stable provider-side key: `notion:page-abc123`. None for local material."""
        if not self.external_id:
            return None
        return f"{self.provider.value.lower()}:{self.external_id}"

    def provenance(self) -> dict[str, Any]:
        """What has to survive into the Knowledge object.

        Kept as one method so a caller cannot assemble a partial version of
        it and lose, say, the external scope.
        """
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
        """Bridge into the pipeline that already exists.

        Only `content_ref` envelopes can cross: the K-003A pipeline reads
        from a path. An inline-content envelope has to be materialized first
        (a connector ticket's job, with its own cache directory), and saying
        so here is better than writing a temp file behind the caller's back.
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

