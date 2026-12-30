"""YouTube video identity and metadata: official surfaces only.

  oEmbed     https://www.youtube.com/oembed, no key. Gives title and channel
             name.
  Data API   videos.list with YOUTUBE_API_KEY. Adds channel id, publish
             date, duration and language.

Without either answer a video still imports with its id and canonical URL,
and the missing fields stay None.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx

from sai.models.base import CertificateFileError, http_client
from sai.models.secrets import get_api_key, redact

OEMBED_URL = "https://www.youtube.com/oembed"
DATA_API_URL = "https://www.googleapis.com/youtube/v3/videos"
YOUTUBE_API_KEY_ENV = "YOUTUBE_API_KEY"
DEFAULT_TIMEOUT = 15.0

_HOSTS = frozenset(
    {
        "youtube.com",
        "www.youtube.com",
        "m.youtube.com",
        "music.youtube.com",
        "youtu.be",
        "www.youtu.be",
        "youtube-nocookie.com",
        "www.youtube-nocookie.com",
    }
)

# A YouTube video id is exactly 11 characters of an unpadded base64url set.
_VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
_PATH_PREFIXES = ("shorts", "live", "embed", "v")

_ISO8601_DURATION = re.compile(
    r"^P(?:(?P<days>\d+)D)?T?(?:(?P<hours>\d+)H)?(?:(?P<minutes>\d+)M)?(?:(?P<seconds>\d+)S)?$"
)


class YouTubeInputError(ValueError):
    """Raised when a video reference cannot be accepted."""


class YouTubeMetadataError(RuntimeError):
    """Raised when metadata lookup fails in a way worth reporting."""

    def __init__(self, message: str, *, hint: str = "") -> None:
        super().__init__(redact(message))
        self.hint = hint


def parse_video_ref(value: str) -> str:
    """Accept a YouTube URL or a bare video id; return the canonical id.

    Every accepted form of the same video resolves to the same id.
    """
    raw = str(value or "").strip()
    if not raw:
        raise YouTubeInputError("no YouTube URL or video id given")

    if "://" not in raw and not raw.lower().startswith(("www.", "youtu.be/", "youtube.com/")):
        if _VIDEO_ID.match(raw):
            return raw
        raise YouTubeInputError(
            f"not a YouTube video id: {raw!r} — expected 11 characters of [A-Za-z0-9_-]"
        )

    candidate = raw if "://" in raw else f"https://{raw}"
    parsed = urlparse(candidate)
    host = (parsed.hostname or "").lower()
    if host not in _HOSTS:
        raise YouTubeInputError(
            f"not a YouTube URL: {host or raw!r} — accepted hosts are {', '.join(sorted(_HOSTS))}"
        )

    segments = [s for s in parsed.path.split("/") if s]
    if host.endswith("youtu.be"):
        if segments and _VIDEO_ID.match(segments[0]):
            return segments[0]
        raise YouTubeInputError(f"no video id in {raw}")

    query = parse_qs(parsed.query or "")
    for key in ("v", "video_id"):
        values = query.get(key) or []
        if values and _VIDEO_ID.match(values[0]):
            return values[0]

    if len(segments) >= 2 and segments[0].lower() in _PATH_PREFIXES:
        if _VIDEO_ID.match(segments[1]):
            return segments[1]
        raise YouTubeInputError(
            f"no stable video id in {raw} — a /{segments[0]}/ link must carry one"
        )

    raise YouTubeInputError(f"no video id found in YouTube URL: {raw}")


def canonical_url(video_id: str) -> str:
    return f"https://www.youtube.com/watch?v={video_id}"


@dataclass
class VideoMetadata:
    """What is known about a video. Unknown stays None. `source` records
    which official surface answered."""

    video_id: str
    title: str | None = None
    channel_name: str | None = None
    channel_id: str | None = None
    published_at: str | None = None
    duration_seconds: float | None = None
    language: str | None = None
    source: str = "none"
    #: The certificate file could not be read, so YouTube was not asked.
    certificate_file_unreadable: bool = False
    warnings: list[str] = field(default_factory=list)

    @property
    def url(self) -> str:
        return canonical_url(self.video_id)

    def display_title(self) -> str:
        return self.title or f"YouTube video {self.video_id}"

    def to_metadata(self) -> dict[str, Any]:
        return {
            "youtube_video_id": self.video_id,
            "youtube_url": self.url,
            "youtube_channel_name": self.channel_name,
            "youtube_channel_id": self.channel_id,
            "youtube_published_at": self.published_at,
            "youtube_duration_seconds": self.duration_seconds,
            "youtube_language": self.language,
            "youtube_metadata_source": self.source,
            "youtube_title_known": self.title is not None,
        }


class YouTubeClient:
    """Official metadata lookups."""

    def __init__(
        self,
        *,
        api_key_env: str = YOUTUBE_API_KEY_ENV,
        api_key: str | None = None,
        timeout: float = DEFAULT_TIMEOUT,
        transport: httpx.BaseTransport | None = None,
        offline: bool = False,
    ) -> None:
        self.api_key_env = api_key_env
        self._api_key_override = api_key
        self.timeout = timeout
        self._transport = transport
        self.offline = offline

    def _key(self) -> str | None:
        if self._api_key_override is not None:
            return self._api_key_override.strip() or None
        return get_api_key(self.api_key_env)

    def metadata(self, video_id: str) -> VideoMetadata:
        """A lookup failure becomes a warning on the result, never an exception."""
        if self.offline:
            return VideoMetadata(video_id=video_id, source="offline")

        if self._key():
            try:
                return self._from_data_api(video_id)
            except Exception as exc:
                fallback = self._safe_oembed(video_id)
                fallback.warnings.insert(
                    0, f"YouTube Data API lookup failed: {redact(str(exc))}"
                )
                return fallback
        return self._safe_oembed(video_id)

    def _safe_oembed(self, video_id: str) -> VideoMetadata:
        try:
            return self._from_oembed(video_id)
        except Exception as exc:
            return VideoMetadata(
                video_id=video_id,
                source="unavailable",
                certificate_file_unreadable=isinstance(exc, CertificateFileError),
                warnings=[
                    f"could not read video metadata: {redact(str(exc))} — "
                    "the transcript still imported, but the title is unknown"
                ],
            )

    def _from_oembed(self, video_id: str) -> VideoMetadata:
        with http_client(OEMBED_URL, timeout=self.timeout, transport=self._transport) as client:
            response = client.get(
                OEMBED_URL, params={"url": canonical_url(video_id), "format": "json"}
            )
        if response.status_code != 200:
            raise YouTubeMetadataError(
                f"oEmbed returned {response.status_code}",
                hint="the video may be private, removed, or embedding-disabled",
            )
        payload = response.json()
        if not isinstance(payload, dict):
            raise YouTubeMetadataError("oEmbed returned an unexpected body")
        return VideoMetadata(
            video_id=video_id,
            title=_clean(payload.get("title")),
            channel_name=_clean(payload.get("author_name")),
            source="oembed",
        )

    def _from_data_api(self, video_id: str) -> VideoMetadata:
        with http_client(DATA_API_URL, timeout=self.timeout, transport=self._transport) as client:
            response = client.get(
                DATA_API_URL,
                params={
                    "part": "snippet,contentDetails",
                    "id": video_id,
                    "key": self._key(),
                },
            )
        if response.status_code != 200:
            raise YouTubeMetadataError(f"YouTube Data API returned {response.status_code}")
        payload = response.json()
        items = payload.get("items") if isinstance(payload, dict) else None
        if not items:
            raise YouTubeMetadataError(
                f"YouTube Data API has no video {video_id}",
                hint="the id may be wrong, or the video may be private or removed",
            )
        item = items[0]
        snippet = item.get("snippet") or {}
        details = item.get("contentDetails") or {}
        return VideoMetadata(
            video_id=video_id,
            title=_clean(snippet.get("title")),
            channel_name=_clean(snippet.get("channelTitle")),
            channel_id=_clean(snippet.get("channelId")),
            published_at=_clean(snippet.get("publishedAt")),
            duration_seconds=parse_iso8601_duration(details.get("duration")),
            language=_clean(snippet.get("defaultAudioLanguage") or snippet.get("defaultLanguage")),
            source="data_api",
        )


def parse_iso8601_duration(value: Any) -> float | None:
    """Seconds in an ISO 8601 duration such as PT1H23M45S. None when absent,
    unparsable or zero."""
    text = str(value or "").strip()
    if not text:
        return None
    match = _ISO8601_DURATION.match(text)
    if not match:
        return None
    parts = {k: int(v) if v else 0 for k, v in match.groupdict().items()}
    total = (
        parts["days"] * 86400
        + parts["hours"] * 3600
        + parts["minutes"] * 60
        + parts["seconds"]
    )
    return float(total) or None


def _clean(value: Any) -> str | None:
    text = str(value or "").strip()
    return text or None
