"""YouTubeAdapter: a video's transcript becomes a Source, staged through the
K-003A pipeline and never activated."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sai.cognition.source import SourceEnvelope, SourceProvider
from sai.cognition.universe import UniverseRef
from sai.connectors.cache import HASH_PREFIX_CHARS, ConnectorCache, variant_key
from sai.connectors.youtube.client import (
    VideoMetadata,
    YouTubeClient,
    canonical_url,
    parse_video_ref,
)
from sai.connectors.youtube.transcript import (
    FileTranscriptProvider,
    TranscriptProvider,
    TranscriptResult,
    coverage,
)
from sai.knowledge.ingestion.models import IngestionRun, IngestionSourceType
from sai.knowledge.ingestion.normalize import content_sha256, normalize_text
from sai.knowledge.ingestion.pipeline import run_ingestion
from sai.knowledge.models import SourceKind
from sai.knowledge.standing_grant import IMPORT_CONSENT, consent_on_file


def _run_id(content_hash: str, variant: str) -> str:
    """K-003 builds run ids from a timestamp and the content hash. Two
    variants of one video can hold identical text and must stage separately,
    so the variant is hashed in. The timestamp stays so re-staging after a
    lost ledger does not collide with a run already on disk."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    digest = hashlib.sha256(variant.encode("utf-8")).hexdigest()[:6]
    return f"ingest-{stamp}-{content_hash[:8]}-{digest}"


def transcript_variant(result: TranscriptResult) -> str:
    """Which transcript of this video this is: the acquisition method, plus
    the model when a model produced it. The content hash is not part of it."""
    return variant_key(result.method.value, result.generated_by)


@dataclass
class YouTubeImportResult:
    """One video, imported. `run` is None when nothing changed."""

    envelope: SourceEnvelope
    metadata: VideoMetadata
    transcript: TranscriptResult
    content_path: Path
    run: IngestionRun | None = None
    reimport_of: str | None = None
    unchanged: bool = False
    content_hash: str | None = None
    #: Which transcript of this video, and which version of it.
    variant: str | None = None
    artifact: str | None = None

    def summary(self) -> dict[str, Any]:
        run = self.run
        warnings = list(self.metadata.warnings) + list(self.transcript.warnings)
        if run:
            warnings.extend(run.warnings)
        return {
            "title": self.envelope.title,
            "video_id": self.metadata.video_id,
            "url": self.metadata.url,
            "external_ref": self.envelope.external_ref(),
            "channel": self.metadata.channel_name,
            "metadata_source": self.metadata.source,
            "transcript_method": self.transcript.method.value,
            "transcript_authority": self.transcript.authority.value,
            "transcript_platform_verified": self.transcript.platform_verified,
            "transcript_claimed_origin": self.transcript.claimed_origin,
            "transcript_complete": self.transcript.complete,
            "transcript_completeness": self.transcript.completeness,
            "transcript_generated_by": self.transcript.generated_by,
            "transcript_timestamp_policy": self.transcript.timestamp_policy,
            "transcript_language": self.transcript.language,
            "cues": len(self.transcript.cues),
            "duplicates_collapsed": self.transcript.duplicate_lines_collapsed,
            "run_id": run.run_id if run else self.reimport_of,
            "status": run.status.value if run else "UNCHANGED",
            "staging_scope": run.staging_scope.id if run else None,
            "segments": run.segment_count if run else None,
            "content_hash": self.content_hash,
            "transcript_variant": self.variant,
            "transcript_artifact": self.artifact,
            "staged_bundle_path": run.staged_bundle_path if run else None,
            "unchanged_since_last_import": self.unchanged,
            "previous_run_id": self.reimport_of,
            "text": str(self.content_path),
            "warnings": warnings,
        }


class YouTubeAdapter:
    """Fetch metadata, take a transcript from a provider, stage the result."""

    def __init__(
        self,
        client: YouTubeClient | None = None,
        *,
        owner: UniverseRef | None = None,
        cache_dir: Path | None = None,
        staging_root: Path | None = None,
    ) -> None:
        self.client = client if client is not None else YouTubeClient()
        self.owner = owner or UniverseRef.default()
        self.cache = ConnectorCache("youtube", cache_dir=cache_dir, workspace_id=self.owner.workspace_id)
        self.staging_root = Path(staging_root) if staging_root else None

    def to_envelope(
        self,
        metadata: VideoMetadata,
        transcript: TranscriptResult,
        *,
        artifact: str | None = None,
    ) -> SourceEnvelope:
        """`youtube_metadata_source` says who supplied the title,
        `transcript_method` how the words were obtained, and
        `transcript_authority` who vouches for them."""
        return SourceEnvelope(
            envelope_id=f"env_youtube_{metadata.video_id}",
            provider=SourceProvider.YOUTUBE,
            owner=self.owner,
            external_id=metadata.video_id,
            external_scope=metadata.channel_id or metadata.channel_name,
            title=metadata.display_title(),
            source_kind=SourceKind.TRANSCRIPT,
            content=f"# {metadata.display_title()}\n\n{transcript.text}",
            uri=canonical_url(metadata.video_id),
            authors=[metadata.channel_name] if metadata.channel_name else [],
            published_at=metadata.published_at,
            retrieved_at=None,
            metadata={
                **metadata.to_metadata(),
                **transcript.provenance(),
                "transcript_variant": transcript_variant(transcript),
                "transcript_artifact": artifact,
            },
        )

    def import_video(
        self,
        url_or_id: str,
        *,
        transcript: Path | None = None,
        provider: TranscriptProvider | None = None,
        claimed_origin: str | None = None,
    ) -> YouTubeImportResult:
        """One video, end to end. Stops at STAGING, never activates.

        A transcript source is required: the YouTube Data API downloads
        captions only for callers with edit permission on the video.
        """
        video_id = parse_video_ref(url_or_id)
        consent = consent_on_file(self.owner.workspace_id)  # first: a model can take minutes to write the transcript

        if provider is None:
            if transcript is None:
                raise TranscriptRequired(video_id)
            provider = FileTranscriptProvider(
                Path(transcript), claimed_origin=claimed_origin
            )

        result = provider.fetch(video_id)
        metadata = self.client.metadata(video_id)

        result.coverage_ratio = coverage(result.cues, metadata.duration_seconds)
        if result.coverage_ratio is not None and result.complete is False:
            result.warnings.append(
                f"transcript covers about {result.coverage_ratio:.0%} of the video's "
                f"{metadata.duration_seconds:.0f}s — it is INCOMPLETE"
            )

        variant = transcript_variant(result)
        previous = self.cache.previous(video_id, variant=variant)

        envelope = self.to_envelope(metadata, result)
        body = envelope.content or ""
        content_hash = content_sha256(normalize_text(body))

        artifact = f"{variant}.{content_hash[:HASH_PREFIX_CHARS]}"
        envelope = envelope.model_copy(
            update={"metadata": {**envelope.metadata, "transcript_artifact": artifact, IMPORT_CONSENT: consent}}
        )
        path = self.cache.write(
            video_id, body, variant=variant, content_hash=content_hash
        )
        staged = envelope.model_copy(update={"content": None, "content_ref": str(path)})

        if previous and previous.get("content_hash") == content_hash:
            return YouTubeImportResult(
                envelope=staged,
                metadata=metadata,
                transcript=result,
                content_path=path,
                run=None,
                reimport_of=previous.get("run_id"),
                unchanged=True,
                content_hash=content_hash,
                variant=variant,
                artifact=artifact,
            )

        run = run_ingestion(
            staged.to_ingestion_request(
                source_type=IngestionSourceType.MARKDOWN,
                run_id=_run_id(content_hash, variant),
            ),
            staging_root=self.staging_root,
        )
        self.cache.record(
            video_id,
            {
                "run_id": run.run_id,
                "content_hash": run.content_hash,
                "staged_at": run.created_at,
                "transcript_method": result.method.value,
                "transcript_authority": result.authority.value,
                "transcript_generated_by": result.generated_by,
                "artifact": artifact,
                "artifact_path": str(path),
            },
            variant=variant,
        )
        return YouTubeImportResult(
            envelope=staged,
            metadata=metadata,
            transcript=result,
            content_path=path,
            run=run,
            reimport_of=previous.get("run_id") if previous else None,
            unchanged=False,
            content_hash=run.content_hash,
            variant=variant,
            artifact=artifact,
        )


class TranscriptRequired(RuntimeError):
    """No transcript was supplied and none can be fetched officially."""

    def __init__(self, video_id: str) -> None:
        self.video_id = video_id
        self.hint = (
            "YouTube's official API only allows caption download for videos the "
            "caller owns, so Sai cannot fetch this one for you. Pass a transcript: "
            f"sai youtube import {canonical_url(video_id)} --transcript transcript.txt "
            "(.txt, .md, .vtt or .srt all work)"
        )
        super().__init__(f"a transcript is required for {video_id}")


__all__ = [
    "TranscriptRequired",
    "YouTubeAdapter",
    "YouTubeImportResult",
    "transcript_variant",
]
