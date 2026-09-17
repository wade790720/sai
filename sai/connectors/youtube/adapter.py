"""YouTubeAdapter — a video's transcript becomes a Source, then staged Knowledge.

    video id + transcript ──► YouTubeAdapter ──► SourceEnvelope ──► IngestionRequest
                                                                          │
                                                            existing K-003A pipeline
                                                                          │
                                                                STAGING (not active)

Same shape as the Notion adapter, and the same boundaries: everything
platform-shaped stops here, `SourceEnvelope` gained no YouTube field,
activation stays manual, and importing a video proposes no Concept at all.

WHAT A YOUTUBE SOURCE CONTAINS
------------------------------
What was said, not what it meant. No summarization at connector time — a
summary is an interpretation, and once it is stored as the Source there is
nothing left to check it against. Sai may quote this text exactly because the
text is exactly what the transcript said.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from sai.cognition.source import SourceEnvelope, SourceProvider
from sai.cognition.universe import UniverseRef
from sai.connectors.cache import ConnectorCache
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


@dataclass
class YouTubeImportResult:
    """One video, imported. `run` is None when nothing changed."""

    envelope: SourceEnvelope
    metadata: VideoMetadata
    transcript: TranscriptResult
    content_path: Path
    run: Optional[IngestionRun] = None
    reimport_of: Optional[str] = None
    unchanged: bool = False
    content_hash: Optional[str] = None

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
            "transcript_language": self.transcript.language,
            "cues": len(self.transcript.cues),
            "duplicates_collapsed": self.transcript.duplicate_lines_collapsed,
            "run_id": run.run_id if run else self.reimport_of,
            "status": run.status.value if run else "UNCHANGED",
            "staging_scope": run.staging_scope.id if run else None,
            "segments": run.segment_count if run else None,
            "content_hash": self.content_hash,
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
        client: Optional[YouTubeClient] = None,
        *,
        owner: Optional[UniverseRef] = None,
        cache_dir: Optional[Path] = None,
        staging_root: Optional[Path] = None,
    ) -> None:
        self.client = client if client is not None else YouTubeClient()
        self.owner = owner or UniverseRef.default()
        self.cache = ConnectorCache("youtube", cache_dir=cache_dir)
        self.staging_root = Path(staging_root) if staging_root else None

    # -- envelope -----------------------------------------------------------

    def to_envelope(
        self,
        metadata: VideoMetadata,
        transcript: TranscriptResult,
        *,
        collection_id: Optional[str] = None,
    ) -> SourceEnvelope:
        """Metadata provenance and transcript provenance are kept apart.

        `youtube_metadata_source` says who told us the title;
        `transcript_method` says how the words were obtained; and
        `transcript_authority` says who vouches for them. All three are
        separate because collapsing any two lets one borrow the credibility of
        another — an officially-titled video does not make its transcript
        verified, and supplying a file does not either.
        """
        return SourceEnvelope(
            envelope_id=f"env_youtube_{metadata.video_id}",
            provider=SourceProvider.YOUTUBE,
            owner=self.owner,
            external_id=metadata.video_id,
            external_scope=metadata.channel_id or metadata.channel_name,
            title=metadata.display_title(),
            source_kind=SourceKind.TRANSCRIPT,
            # An H1 gives the segmenter its first cut and makes the cached
            # file identify itself — the Notion path has always done this.
            content=f"# {metadata.display_title()}\n\n{transcript.text}",
            uri=canonical_url(metadata.video_id),
            authors=[metadata.channel_name] if metadata.channel_name else [],
            published_at=metadata.published_at,
            retrieved_at=None,
            metadata={
                **metadata.to_metadata(),
                **transcript.provenance(),
                "collection_id": collection_id,
            },
        )

    # -- import -------------------------------------------------------------

    def import_video(
        self,
        url_or_id: str,
        *,
        transcript: Optional[Path] = None,
        provider: Optional[TranscriptProvider] = None,
        collection_id: Optional[str] = None,
        claimed_origin: Optional[str] = None,
    ) -> YouTubeImportResult:
        """One video, end to end. Stops at STAGING — never activates.

        A transcript source is required. There is no official way to download
        captions for an arbitrary public video, so silently importing a video
        with no words would produce a Source that says nothing while looking
        like one that does.
        """
        video_id = parse_video_ref(url_or_id)

        if provider is None:
            if transcript is None:
                raise TranscriptRequired(video_id)
            provider = FileTranscriptProvider(
                Path(transcript), claimed_origin=claimed_origin
            )

        result = provider.fetch(video_id)
        metadata = self.client.metadata(video_id)

        # Completeness can only be measured against a known duration.
        result.coverage_ratio = coverage(result.cues, metadata.duration_seconds)
        if result.complete is False:
            result.warnings.append(
                f"transcript covers about {result.coverage_ratio:.0%} of the video's "
                f"{metadata.duration_seconds:.0f}s — it is INCOMPLETE"
            )

        envelope = self.to_envelope(metadata, result, collection_id=collection_id)
        previous = self.cache.previous(video_id)

        # The envelope's own content is what gets written and what gets
        # hashed. Writing the raw transcript instead — which this did — meant
        # the file on disk and the envelope described different text, so the
        # title was recorded as present and was not in the file anyone opened.
        body = envelope.content or ""
        content_hash = content_sha256(normalize_text(body))
        path = self.cache.write(video_id, body)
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
            )

        run = run_ingestion(
            staged.to_ingestion_request(source_type=IngestionSourceType.MARKDOWN),
            staging_root=self.staging_root,
        )
        self.cache.record(
            video_id,
            {
                "run_id": run.run_id,
                "content_hash": run.content_hash,
                "staged_at": run.created_at,
                "transcript_method": result.method.value,
            },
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
        )


class TranscriptRequired(RuntimeError):
    """No transcript was supplied and none can be fetched officially.

    Stated as its own type so the CLI can explain the platform limitation
    rather than report a generic failure — this is the single thing a person
    will hit most often, and it is not their mistake.
    """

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
]
