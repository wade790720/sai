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

import hashlib
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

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


def _run_id(content_hash: str, variant: str) -> str:
    """A staging run id that identifies THIS import.

    K-003 derives its own id from a timestamp plus the content hash, which is
    right until two variants of one video hold identical text — two models
    agreeing, or a person's file matching what a model produced. Those are
    different artifacts and must stage separately, so the variant is folded
    in. The timestamp stays, so re-staging after a lost ledger does not
    collide with the run already on disk.
    """
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    digest = hashlib.sha256(variant.encode("utf-8")).hexdigest()[:6]
    return f"ingest-{stamp}-{content_hash[:8]}-{digest}"


def transcript_variant(result: TranscriptResult) -> str:
    """Which transcript of this video this is.

    A video can legitimately have several: one the person typed, one from
    YouTube's panel, one a model wrote down. They are different artifacts of
    the same source, so they are named apart — by how the text was acquired
    and, when a model produced it, by which model. The content hash is not
    part of this: the variant is the lineage, and its successive versions are
    artifacts within it.
    """
    return variant_key(result.method.value, result.generated_by)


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
    #: Which transcript of this video, and which version of it.
    variant: Optional[str] = None
    artifact: Optional[str] = None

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
        artifact: Optional[str] = None,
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
                # Which transcript produced this run, exactly. Two
                # variants of one video stage separately, and a staged
                # bundle must be able to say which text it read.
                "transcript_variant": transcript_variant(transcript),
                "transcript_artifact": artifact,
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

        # Completeness can only be measured against a known duration — and a
        # provider that already knows it stopped early keeps that answer.
        result.coverage_ratio = coverage(result.cues, metadata.duration_seconds)
        # Only the COVERAGE finding is reported here. A provider that already
        # knows it was cut off has said so in its own words, and `complete` is
        # False for that reason too — describing it as a coverage shortfall
        # would quote a percentage nothing measured.
        if result.coverage_ratio is not None and result.complete is False:
            result.warnings.append(
                f"transcript covers about {result.coverage_ratio:.0%} of the video's "
                f"{metadata.duration_seconds:.0f}s — it is INCOMPLETE"
            )

        # The variant is decided before anything is written, so a
        # model-derived transcript can never land on top of a file the person
        # supplied. They are separate artifacts of one source.
        variant = transcript_variant(result)
        previous = self.cache.previous(video_id, variant=variant)

        # The envelope's own content is what gets written and what gets
        # hashed. Writing the raw transcript instead — which this did — meant
        # the file on disk and the envelope described different text, so the
        # title was recorded as present and was not in the file anyone opened.
        envelope = self.to_envelope(metadata, result, collection_id=collection_id)
        body = envelope.content or ""
        content_hash = content_sha256(normalize_text(body))

        # The artifact name needs the hash, and the hash comes from the
        # content — so the name is stamped into metadata afterwards. It cannot
        # change the hash: metadata is not part of what gets written.
        artifact = f"{variant}.{content_hash[:HASH_PREFIX_CHARS]}"
        envelope = envelope.model_copy(
            update={"metadata": {**envelope.metadata, "transcript_artifact": artifact}}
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
    "transcript_variant",
    "YouTubeAdapter",
    "YouTubeImportResult",
]
