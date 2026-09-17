"""YouTube Source Connector (LIVING-002C) — transcripts into STAGING.

Metadata and transcripts are separate capabilities with separate trust
stories: metadata has official keyless answers, transcripts do not. Every
transcript carries the method that produced it and whether that method is
official.
"""

from __future__ import annotations

from sai.connectors.youtube.adapter import (
    TranscriptRequired,
    YouTubeAdapter,
    YouTubeImportResult,
)
from sai.connectors.youtube.client import (
    YOUTUBE_API_KEY_ENV,
    VideoMetadata,
    YouTubeClient,
    YouTubeInputError,
    YouTubeMetadataError,
    canonical_url,
    parse_video_ref,
)
from sai.connectors.youtube.transcript import (
    METHOD_DEFAULT_AUTHORITY,
    collapse_ideographic_spacing,
    ideographic_spacing_ratio,
    split_long_run,
    FileTranscriptProvider,
    TranscriptAuthority,
    TranscriptCue,
    TranscriptError,
    TranscriptMethod,
    TranscriptProvider,
    TranscriptResult,
    YtDlpTranscriptProvider,
)

__all__ = [
    "METHOD_DEFAULT_AUTHORITY",
    "collapse_ideographic_spacing",
    "ideographic_spacing_ratio",
    "split_long_run",
    "FileTranscriptProvider",
    "TranscriptAuthority",
    "TranscriptCue",
    "TranscriptError",
    "TranscriptMethod",
    "TranscriptProvider",
    "TranscriptRequired",
    "TranscriptResult",
    "VideoMetadata",
    "YOUTUBE_API_KEY_ENV",
    "YouTubeAdapter",
    "YouTubeClient",
    "YouTubeImportResult",
    "YouTubeInputError",
    "YouTubeMetadataError",
    "YtDlpTranscriptProvider",
    "canonical_url",
    "parse_video_ref",
]
