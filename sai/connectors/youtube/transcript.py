"""Transcripts, recorded with how they were obtained and who vouches for them.

YouTube's Data API `captions.download` requires permission to edit the video
(https://developers.google.com/youtube/v3/docs/captions/download), so Sai has
no official way to download the captions of an arbitrary public video. A
transcript's `TranscriptMethod` and its `TranscriptAuthority` are therefore
separate fields.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Optional, Protocol

SEGMENT_SECONDS = 120

SUPPORTED_SUFFIXES = {".txt", ".md", ".markdown", ".vtt", ".srt"}

PARAGRAPH_TARGET_CHARS = 400

LONG_LINE_CHARS = 600

IDEOGRAPHIC_SPACING_THRESHOLD = 0.3


class TranscriptMethod(str, Enum):
    USER_PROVIDED = "USER_PROVIDED"
    LOCAL_SUBTITLE = "LOCAL_SUBTITLE"
    UNOFFICIAL_AUTO = "UNOFFICIAL_AUTO"
    #: A model listened to the media and wrote down what it heard.
    GEMINI_YOUTUBE = "GEMINI_YOUTUBE"


class TranscriptAuthority(str, Enum):
    """Who vouches for this text, not how it was obtained.

    PLATFORM_VERIFIED  came through a verifiable official platform path
    USER_SUPPLIED      the person provided it; its origin is their claim
    MODEL_DERIVED      a model wrote it down from the media; no human checked it
    UNOFFICIAL         obtained through behaviour the platform does not support
    UNKNOWN            nothing can be said about where it came from
    """

    PLATFORM_VERIFIED = "PLATFORM_VERIFIED"
    USER_SUPPLIED = "USER_SUPPLIED"
    MODEL_DERIVED = "MODEL_DERIVED"
    UNOFFICIAL = "UNOFFICIAL"
    UNKNOWN = "UNKNOWN"


#: What a method implies on its own. A provider may narrow this to UNKNOWN
#: but never widen it to PLATFORM_VERIFIED.
METHOD_DEFAULT_AUTHORITY: dict["TranscriptMethod", TranscriptAuthority] = {
    TranscriptMethod.USER_PROVIDED: TranscriptAuthority.USER_SUPPLIED,
    TranscriptMethod.LOCAL_SUBTITLE: TranscriptAuthority.USER_SUPPLIED,
    TranscriptMethod.UNOFFICIAL_AUTO: TranscriptAuthority.UNOFFICIAL,
    TranscriptMethod.GEMINI_YOUTUBE: TranscriptAuthority.MODEL_DERIVED,
}

#: How much a transcript is worth trusting, strongest first.
AUTHORITY_TRUST_ORDER: tuple[TranscriptAuthority, ...] = (
    TranscriptAuthority.PLATFORM_VERIFIED,
    TranscriptAuthority.USER_SUPPLIED,
    TranscriptAuthority.MODEL_DERIVED,
    TranscriptAuthority.UNOFFICIAL,
    TranscriptAuthority.UNKNOWN,
)


class TranscriptError(ValueError):
    """Raised when a transcript cannot be read or accepted."""

    def __init__(self, message: str, *, hint: str = "") -> None:
        super().__init__(message)
        self.hint = hint


@dataclass
class TranscriptCue:
    """One timed line, as it appeared in the source file."""

    start: Optional[float]
    end: Optional[float]
    text: str
    speaker: Optional[str] = None


@dataclass
class TranscriptResult:
    """A transcript plus everything needed to judge it."""

    text: str
    method: TranscriptMethod
    cues: list[TranscriptCue] = field(default_factory=list)
    language: Optional[str] = None
    source_path: Optional[str] = None
    video_id: Optional[str] = None
    warnings: list[str] = field(default_factory=list)
    coverage_ratio: Optional[float] = None
    duplicate_lines_collapsed: int = 0

    #: Who vouches for the text. Defaults from the method, never above it.
    authority: Optional[TranscriptAuthority] = None
    #: What performed an official verification. Required for PLATFORM_VERIFIED.
    verified_by: Optional[str] = None
    #: Where the person SAYS this came from, e.g. "youtube_transcript_panel".
    #: A claim, recorded as one. It never changes authority.
    claimed_origin: Optional[str] = None

    #: Which model wrote this down, for MODEL_DERIVED transcripts.
    generated_by: Optional[str] = None
    generated_at: Optional[str] = None
    #: Why generation stopped, when the provider reports it.
    finish_reason: Optional[str] = None
    #: Known-incomplete, independently of coverage. A provider that hit an
    #: output limit KNOWS the end is missing even when duration is unknown.
    truncated: bool = False
    timestamp_policy: str = "SOURCE"

    def __post_init__(self) -> None:
        if self.authority is None:
            self.authority = METHOD_DEFAULT_AUTHORITY.get(
                self.method, TranscriptAuthority.UNKNOWN
            )
        if self.authority is TranscriptAuthority.PLATFORM_VERIFIED and not (
            self.verified_by or ""
        ).strip():
            raise ValueError(
                "PLATFORM_VERIFIED requires verified_by naming the official path "
                "that verified this transcript"
            )

    @property
    def platform_verified(self) -> bool:
        return self.authority is TranscriptAuthority.PLATFORM_VERIFIED

    @property
    def complete(self) -> Optional[bool]:
        """None means unknown: no duration was measured and no truncation reported."""
        if self.truncated:
            return False
        if self.coverage_ratio is None:
            return None
        return self.coverage_ratio >= 0.9

    @property
    def completeness(self) -> str:
        return {True: "COMPLETE", False: "INCOMPLETE", None: "UNKNOWN"}[self.complete]

    @property
    def has_timing(self) -> bool:
        return any(c.start is not None for c in self.cues)

    def provenance(self) -> dict[str, Any]:
        """The transcript fields for the import envelope metadata."""
        return {
            "transcript_method": self.method.value,
            "transcript_authority": self.authority.value,
            "transcript_platform_verified": self.platform_verified,
            "transcript_verified_by": self.verified_by,
            "transcript_claimed_origin": self.claimed_origin,
            "transcript_generated_by": self.generated_by,
            "transcript_generated_at": self.generated_at,
            "transcript_finish_reason": self.finish_reason,
            "transcript_truncated": self.truncated,
            "transcript_timestamp_policy": self.timestamp_policy,
            "transcript_completeness": self.completeness,
            "transcript_language": self.language,
            "transcript_source_path": self.source_path,
            "transcript_cue_count": len(self.cues),
            "transcript_has_timing": self.has_timing,
            "transcript_coverage_ratio": self.coverage_ratio,
            "transcript_complete": self.complete,
            "transcript_duplicate_lines_collapsed": self.duplicate_lines_collapsed,
            "transcript_warnings": list(self.warnings),
        }


class TranscriptProvider(Protocol):
    """`authority` is what the provider can claim for everything it produces.

    Only a provider that went through an official platform path may declare
    PLATFORM_VERIFIED, and it must also set `verified_by` on each result.
    """

    name: str
    authority: TranscriptAuthority

    def fetch(self, video_id: str) -> TranscriptResult:
        ...


_SRT_TIME = re.compile(
    r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})"
)
_VTT_TIME = re.compile(
    r"(?:(\d{1,2}):)?(\d{1,2}):(\d{2})[.,](\d{1,3})\s*-->\s*(?:(\d{1,2}):)?(\d{1,2}):(\d{2})[.,](\d{1,3})"
)
_VTT_TAGS = re.compile(r"</?[cvibu][^>]*>|<\d{2}:\d{2}:\d{2}[.,]\d{1,3}>")
_SPEAKER = re.compile(r"^\s*([A-Z][\w .'-]{0,40}|[一-鿿]{1,10})\s*[:：]\s+(.*)$")

_IDEOGRAPH = r"\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff"
_SPACED_PAIR = re.compile(f"(?<=[{_IDEOGRAPH}]) (?=[{_IDEOGRAPH}])")
_ADJACENT_PAIR = re.compile(f"(?<=[{_IDEOGRAPH}]) ?(?=[{_IDEOGRAPH}])")
_SENTENCE_END = re.compile(r"(?<=[。！？!?…；;])\s*")


def ideographic_spacing_ratio(text: str) -> float:
    """The fraction of adjacent ideograph pairs that have a space between them."""
    adjacent = len(_ADJACENT_PAIR.findall(text))
    if not adjacent:
        return 0.0
    return len(_SPACED_PAIR.findall(text)) / adjacent


def collapse_ideographic_spacing(text: str) -> tuple[str, int]:
    """Remove spaces between ideographs when the spacing ratio reaches the threshold.

    A space next to a number or a Latin word stays. Returns the text and the
    number of characters removed.
    """
    if ideographic_spacing_ratio(text) < IDEOGRAPHIC_SPACING_THRESHOLD:
        return text, 0
    repaired = _SPACED_PAIR.sub("", text)
    return repaired, len(text) - len(repaired)


def split_long_run(text: str, *, target: int = PARAGRAPH_TARGET_CHARS) -> list[str]:
    """Break a run longer than LONG_LINE_CHARS into paragraphs at sentence ends."""
    if len(text) <= LONG_LINE_CHARS:
        return [text]

    sentences = [s for s in _SENTENCE_END.split(text) if s.strip()]
    if len(sentences) <= 1:
        return [text[i : i + target] for i in range(0, len(text), target)]

    paragraphs: list[str] = []
    current = ""
    for sentence in sentences:
        current += sentence
        if len(current) >= target:
            paragraphs.append(current.strip())
            current = ""
    if current.strip():
        paragraphs.append(current.strip())
    return paragraphs


def parse_transcript_file(path: Path) -> tuple[list[TranscriptCue], Optional[str]]:
    """Read a transcript file into cues. Returns (cues, detected_language)."""
    suffix = path.suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise TranscriptError(
            f"unsupported transcript format '{suffix}'",
            hint=f"supported: {', '.join(sorted(SUPPORTED_SUFFIXES))}",
        )
    try:
        raw = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise TranscriptError(
            f"transcript is not UTF-8: {path}",
            hint="re-save the file as UTF-8",
        ) from exc
    except OSError as exc:
        raise TranscriptError(f"cannot read transcript: {path}") from exc

    if not raw.strip():
        raise TranscriptError(f"transcript file is empty: {path}")

    raw, _removed = collapse_ideographic_spacing(raw)

    if suffix == ".vtt":
        return parse_vtt(raw), _language_hint(raw)
    if suffix == ".srt":
        return parse_srt(raw), _language_hint(raw)
    return parse_plain(raw), _language_hint(raw)


def parse_srt(raw: str) -> list[TranscriptCue]:
    cues: list[TranscriptCue] = []
    for chunk in re.split(r"\n\s*\n", raw.replace("\r\n", "\n").strip()):
        lines = [ln for ln in chunk.split("\n") if ln.strip()]
        if not lines:
            continue
        # An SRT block starts with an index line; a malformed export may not.
        if lines[0].strip().isdigit():
            lines = lines[1:]
        if not lines:
            continue
        match = _SRT_TIME.search(lines[0])
        if match:
            start = _hms(*match.groups()[:4])
            end = _hms(*match.groups()[4:])
            body = lines[1:]
        else:
            start = end = None
            body = lines
        speaker, text = _split_speaker(" ".join(b.strip() for b in body).strip())
        if text:
            cues.append(TranscriptCue(start=start, end=end, text=text, speaker=speaker))
    return cues


def parse_vtt(raw: str) -> list[TranscriptCue]:
    cues: list[TranscriptCue] = []
    body = re.sub(r"^WEBVTT.*?(\n\s*\n|\Z)", "", raw.replace("\r\n", "\n"), flags=re.S)
    for chunk in re.split(r"\n\s*\n", body.strip()):
        lines = [ln for ln in chunk.split("\n") if ln.strip()]
        if not lines:
            continue
        if lines[0].startswith(("NOTE", "STYLE", "REGION")):
            continue
        start = end = None
        text_lines = lines
        for index, line in enumerate(lines[:2]):
            match = _VTT_TIME.search(line)
            if match:
                g = match.groups()
                start = _hms(g[0] or "0", g[1], g[2], g[3])
                end = _hms(g[4] or "0", g[5], g[6], g[7])
                text_lines = lines[index + 1 :]
                break
        cleaned = _VTT_TAGS.sub("", " ".join(t.strip() for t in text_lines)).strip()
        speaker, text = _split_speaker(cleaned)
        if text:
            cues.append(TranscriptCue(start=start, end=end, text=text, speaker=speaker))
    return cues


def parse_plain(raw: str) -> list[TranscriptCue]:
    """Plain text or Markdown. A leading `[00:12:30]` or `0:12:30` becomes the
    cue's start time, and a long line is split at sentence ends.
    """
    cues: list[TranscriptCue] = []
    stamp = re.compile(r"^\s*[\[(]?((?:\d{1,2}:)?\d{1,2}:\d{2})[\])]?\s+(.*)$")
    for line in raw.replace("\r\n", "\n").split("\n"):
        if not line.strip():
            continue
        start: Optional[float] = None
        text = line.strip()
        match = stamp.match(text)
        if match:
            start = _clock(match.group(1))
            text = match.group(2).strip()
        speaker, text = _split_speaker(text)
        if not text:
            continue
        for part in split_long_run(text):
            if part.strip():
                cues.append(
                    TranscriptCue(start=start, end=None, text=part.strip(), speaker=speaker)
                )
                start = None
    return cues


def _split_speaker(text: str) -> tuple[Optional[str], str]:
    """Split off a speaker label only when the line starts with one."""
    match = _SPEAKER.match(text)
    if match and len(match.group(2).strip()) > 1:
        return match.group(1).strip(), match.group(2).strip()
    return None, text.strip()


def _hms(h: str, m: str, s: str, ms: str) -> float:
    return int(h or 0) * 3600 + int(m) * 60 + int(s) + int(str(ms).ljust(3, "0")) / 1000.0


def _clock(value: str) -> float:
    parts = [int(p) for p in value.split(":")]
    while len(parts) < 3:
        parts.insert(0, 0)
    return parts[0] * 3600 + parts[1] * 60 + parts[2]


def _language_hint(raw: str) -> Optional[str]:
    sample = raw[:4000]
    if any("一" <= c <= "鿿" for c in sample):
        return "zh"
    if any("぀" <= c <= "ヿ" for c in sample):
        return "ja"
    if any("가" <= c <= "힯" for c in sample):
        return "ko"
    if any(c.isascii() and c.isalpha() for c in sample):
        return "en"
    return None


def collapse_rolling_duplicates(cues: list[TranscriptCue]) -> tuple[list[TranscriptCue], int]:
    """YouTube's auto-captions scroll: each cue repeats the tail of the last.

    Only an exact repeat or a strict prefix-extension of the previous cue is
    removed.
    """
    out: list[TranscriptCue] = []
    collapsed = 0
    for cue in cues:
        if out:
            previous = out[-1]
            if cue.text == previous.text and cue.speaker == previous.speaker:
                previous.end = cue.end or previous.end
                collapsed += 1
                continue
            if (
                cue.speaker == previous.speaker
                and len(cue.text) > len(previous.text)
                and cue.text.startswith(previous.text)
            ):
                previous.text = cue.text
                previous.end = cue.end or previous.end
                collapsed += 1
                continue
        out.append(cue)
    return out, collapsed


def cues_to_text(cues: list[TranscriptCue], *, segment_seconds: int = SEGMENT_SECONDS) -> str:
    """Readable transcript with a timestamp heading every `segment_seconds`."""
    if not cues:
        return ""

    if not any(c.start is not None for c in cues):
        return _untimed_paragraphs(cues, target=PARAGRAPH_TARGET_CHARS)

    lines: list[str] = []
    block: list[str] = []
    block_start: Optional[float] = None
    last_speaker: Optional[str] = None

    def flush() -> None:
        nonlocal block, last_speaker
        if not block:
            return
        if block_start is not None:
            lines.append(f"## [{_stamp(block_start)}]")
            lines.append("")
        lines.extend(block)
        lines.append("")
        block = []
        last_speaker = None

    for cue in cues:
        if (
            block_start is not None
            and cue.start is not None
            and cue.start - block_start >= segment_seconds
        ):
            flush()
            block_start = cue.start
        elif block_start is None:
            block_start = cue.start

        if cue.speaker and cue.speaker != last_speaker:
            block.append(f"**{cue.speaker}:** {cue.text}")
            last_speaker = cue.speaker
        elif cue.speaker:
            block.append(cue.text)
        else:
            block.append(cue.text)

    flush()
    return "\n".join(lines).strip() + "\n"


def _untimed_paragraphs(cues: list[TranscriptCue], *, target: int) -> str:
    """Blank-line separated paragraphs, grouped by length."""
    paragraphs: list[str] = []
    current: list[str] = []
    length = 0
    last_speaker: Optional[str] = None

    for cue in cues:
        if cue.speaker and cue.speaker != last_speaker:
            piece = f"**{cue.speaker}:** {cue.text}"
            last_speaker = cue.speaker
        else:
            piece = cue.text
        current.append(piece)
        length += len(cue.text)
        if length >= target:
            paragraphs.append("\n".join(current))
            current = []
            length = 0
            last_speaker = None

    if current:
        paragraphs.append("\n".join(current))
    return "\n\n".join(paragraphs).strip() + "\n"


def _stamp(seconds: float) -> str:
    total = int(seconds)
    return f"{total // 3600:02d}:{(total % 3600) // 60:02d}:{total % 60:02d}"


def coverage(cues: list[TranscriptCue], duration_seconds: Optional[float]) -> Optional[float]:
    """How much of the video the transcript covers. None when the duration is unknown."""
    if not duration_seconds or duration_seconds <= 0:
        return None
    ends = [c.end or c.start for c in cues if (c.end or c.start) is not None]
    if not ends:
        return None
    return min(1.0, max(ends) / float(duration_seconds))


class FileTranscriptProvider:
    """A transcript the person handed over, or one already on their disk."""

    authority = TranscriptAuthority.USER_SUPPLIED

    def __init__(
        self,
        path: Path,
        *,
        method: Optional[TranscriptMethod] = None,
        claimed_origin: Optional[str] = None,
        authority: Optional[TranscriptAuthority] = None,
    ) -> None:
        self.path = Path(path)
        self.claimed_origin = claimed_origin
        if authority is TranscriptAuthority.PLATFORM_VERIFIED:
            raise TranscriptError(
                "a file on disk cannot be PLATFORM_VERIFIED — "
                "supplying a transcript is not the platform verifying it"
            )
        self.authority = authority or TranscriptAuthority.USER_SUPPLIED
        self.method = method or (
            TranscriptMethod.LOCAL_SUBTITLE
            if self.path.suffix.lower() in {".vtt", ".srt"}
            else TranscriptMethod.USER_PROVIDED
        )
        self.name = f"file:{self.path.suffix.lstrip('.') or 'txt'}"

    def fetch(self, video_id: str) -> TranscriptResult:
        if not self.path.is_file():
            raise TranscriptError(
                f"transcript file not found: {self.path}",
                hint="check the path passed to --transcript",
            )
        raw_ratio = ideographic_spacing_ratio(
            self.path.read_text(encoding="utf-8", errors="replace")
        )
        cues, language = parse_transcript_file(self.path)
        if not cues:
            raise TranscriptError(
                f"no usable lines found in {self.path}",
                hint="the file parsed but contained no text",
            )
        cues, collapsed = collapse_rolling_duplicates(cues)

        warnings: list[str] = []
        if raw_ratio >= IDEOGRAPHIC_SPACING_THRESHOLD:
            warnings.append(
                f"the source file had a space between {raw_ratio:.0%} of adjacent "
                "CJK characters; the spacing was removed so retrieval works"
            )
        if len(cues) == 1 and len(cues[0].text) > LONG_LINE_CHARS:
            warnings.append(
                "the transcript has no sentence punctuation and no timing, so it "
                "could not be split into citable regions"
            )
        elif cues and not any(c.start is not None for c in cues):
            mean = sum(len(c.text) for c in cues) / len(cues)
            if mean > PARAGRAPH_TARGET_CHARS * 2:
                warnings.append(
                    f"sparse sentence punctuation — regions average {mean:.0f} characters, "
                    "so a later citation will point at a large block"
                )

        return TranscriptResult(
            text=cues_to_text(cues),
            method=self.method,
            cues=cues,
            language=language,
            source_path=str(self.path),
            video_id=video_id,
            duplicate_lines_collapsed=collapsed,
            authority=self.authority,
            claimed_origin=self.claimed_origin,
            warnings=warnings,
        )


class YtDlpTranscriptProvider:
    """Optional, unofficial automatic subtitles via yt-dlp.

    YouTube's Terms of Service forbid automated access and downloading without
    its permission (https://www.youtube.com/t/terms), so every result is
    UNOFFICIAL_AUTO and yt-dlp is not a declared dependency of Sai.
    """

    authority = TranscriptAuthority.UNOFFICIAL
    name = "yt-dlp (unofficial)"

    def __init__(
        self,
        *,
        languages: Optional[list[str]] = None,
        workdir: Optional[Path] = None,
        runner: Optional[Any] = None,
    ) -> None:
        self.languages = languages or ["zh-TW", "zh-Hant", "zh", "en"]
        self.workdir = Path(workdir) if workdir else None
        self._runner = runner

    @staticmethod
    def available() -> bool:
        try:
            import yt_dlp
        except ImportError:
            return False
        return True

    def fetch(self, video_id: str) -> TranscriptResult:
        subtitle_path, language = self._download(video_id)
        cues, detected = parse_transcript_file(subtitle_path)
        if not cues:
            raise TranscriptError(
                f"yt-dlp returned a subtitle file with no usable lines for {video_id}"
            )
        cues, collapsed = collapse_rolling_duplicates(cues)
        return TranscriptResult(
            text=cues_to_text(cues),
            method=TranscriptMethod.UNOFFICIAL_AUTO,
            cues=cues,
            language=language or detected,
            source_path=str(subtitle_path),
            video_id=video_id,
            duplicate_lines_collapsed=collapsed,
            authority=TranscriptAuthority.UNOFFICIAL,
            warnings=[
                "transcript obtained through unofficial means (yt-dlp); YouTube "
                "does not support this for third parties and it may stop working"
            ],
        )

    def _download(self, video_id: str) -> tuple[Path, Optional[str]]:
        if self._runner is not None:
            return self._runner(video_id, self.languages)
        raise TranscriptError(
            "automatic transcript download is not configured",
            hint=(
                "pass --transcript with a .txt/.md/.vtt/.srt file, or install "
                "yt-dlp and wire a runner — Sai does not fetch subtitles by "
                "default because YouTube does not officially support it"
            ),
        )
