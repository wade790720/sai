"""Transcripts — where they come from, and how honest Sai is about it.

THE PLATFORM REALITY THIS MODULE EXISTS TO EXPOSE
--------------------------------------------------
YouTube's official Data API can list a video's caption tracks, but
`captions.download` only works for a video the authorized account owns or has
been granted access to. There is no official, keyed, general way to download
the captions of an arbitrary public video.

So transcript acquisition is NOT the same capability as metadata
acquisition, and this module keeps them apart rather than papering over the
gap — because a later answer that quotes an interview is only as trustworthy
as the text it quotes.

ACQUISITION METHOD IS NOT SOURCE AUTHORITY
------------------------------------------
These are two different questions and an earlier version of this module
answered them with one boolean, which made "the person handed me a file" come
out as `official: true`. It is not. A user-supplied transcript may have come
from YouTube's transcript panel, from a paid transcription service, from
someone typing it out, or from a file of unknown origin that was edited
afterwards. Sai cannot tell, and must not imply that it can.

    METHOD           what path produced the file
    AUTHORITY        who, if anyone, vouches for its fidelity

    method                default authority   meaning
    USER_PROVIDED         USER_SUPPLIED       the person gave Sai this text
    LOCAL_SUBTITLE        USER_SUPPLIED       a file already on their disk
    GEMINI_YOUTUBE        MODEL_DERIVED       a model wrote down what it heard
    UNOFFICIAL_AUTO       UNOFFICIAL          yt-dlp; unsupported by the platform

An official API carrying the request does not make the text official:
GEMINI_YOUTUBE travels over a documented, keyed Google endpoint and still
produces MODEL_DERIVED, because what came back is a model's account of the
audio rather than anybody's caption track. See sai/connectors/youtube/gemini.py.

PLATFORM_VERIFIED is reserved for a transcript obtained through a verifiable
official platform path — today, nothing. It cannot be inferred from a
filename, an extension, or the person saying where they got it, and
`TranscriptResult` refuses to be constructed as PLATFORM_VERIFIED without
naming what did the verifying.

The unofficial path is optional in the strongest sense: yt-dlp is not a
declared dependency of Sai, the import is guarded, and its absence degrades
to a clear instruction rather than an error. Sai Knowledge must not depend on
unofficial platform behaviour, so it structurally does not.

No browser automation. No logged-in session scraping.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Optional, Protocol

# Group spoken text into blocks of about this many seconds before emitting a
# timestamp heading. Small enough that a later citation points at a findable
# region of a two-hour interview; large enough that the text is not drowned in
# clock noise.
SEGMENT_SECONDS = 120

SUPPORTED_SUFFIXES = {".txt", ".md", ".markdown", ".vtt", ".srt"}

# A transcript with no timing has no natural breaks, so paragraphs are built
# by length. ~400 characters is roughly a minute of speech: small enough that
# a later citation points somewhere findable, large enough that a sentence is
# not stranded on its own as a "segment".
PARAGRAPH_TARGET_CHARS = 400

# Below this, a run of text is left alone — splitting a short line would
# fragment a transcript that already has usable structure.
LONG_LINE_CHARS = 600

# What fraction of ideograph-to-ideograph boundaries must be spaced before the
# spacing is treated as an artifact rather than as content. Real prose never
# comes close; the observed transcript was at 98%.
IDEOGRAPHIC_SPACING_THRESHOLD = 0.3


class TranscriptMethod(str, Enum):
    USER_PROVIDED = "USER_PROVIDED"
    LOCAL_SUBTITLE = "LOCAL_SUBTITLE"
    UNOFFICIAL_AUTO = "UNOFFICIAL_AUTO"
    #: A model listened to the media and wrote down what it heard.
    GEMINI_YOUTUBE = "GEMINI_YOUTUBE"


class TranscriptAuthority(str, Enum):
    """Who vouches for this text — NOT how it was obtained.

    PLATFORM_VERIFIED  came through a verifiable official platform path
    USER_SUPPLIED      the person provided it; its origin is their claim
    MODEL_DERIVED      a model wrote it down from the media; no human checked it
    UNOFFICIAL         obtained through behaviour the platform does not support
    UNKNOWN            nothing can be said about where it came from

    MODEL_DERIVED is not a weaker PLATFORM_VERIFIED, it is a different claim.
    An official, documented, keyed API carried the request — and what came
    back is still a model's account of what it heard, which can smooth
    disfluencies, drop a passage, or produce a fluent sentence nobody said:

        OFFICIAL API TRANSPORT != OFFICIAL TRANSCRIPT AUTHORITY

    The name follows the others in this enum (VERIFIED, SUPPLIED, DERIVED):
    what happened to the text, not who owns it.
    """

    PLATFORM_VERIFIED = "PLATFORM_VERIFIED"
    USER_SUPPLIED = "USER_SUPPLIED"
    MODEL_DERIVED = "MODEL_DERIVED"
    UNOFFICIAL = "UNOFFICIAL"
    UNKNOWN = "UNKNOWN"


#: What a method implies on its own. A provider may narrow this to UNKNOWN;
#: nothing may widen it to PLATFORM_VERIFIED, which is granted, not inferred.
METHOD_DEFAULT_AUTHORITY: dict["TranscriptMethod", TranscriptAuthority] = {
    TranscriptMethod.USER_PROVIDED: TranscriptAuthority.USER_SUPPLIED,
    TranscriptMethod.LOCAL_SUBTITLE: TranscriptAuthority.USER_SUPPLIED,
    TranscriptMethod.UNOFFICIAL_AUTO: TranscriptAuthority.UNOFFICIAL,
    TranscriptMethod.GEMINI_YOUTUBE: TranscriptAuthority.MODEL_DERIVED,
}

#: How much a transcript is worth trusting, strongest first. Published so a
#: future chooser has one place to read rather than each caller inventing an
#: order — nothing in Sai selects between transcripts today, and this does not
#: make it do so.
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
    """A transcript plus everything needed to judge it.

    `complete` is deliberately a tri-state via `coverage_ratio`: a transcript
    can be known-complete, known-partial, or of unknown completeness when the
    video duration was never established. Reporting "complete" for the third
    case would be a guess presented as a fact.
    """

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

    #: Which model wrote this down, for MODEL_DERIVED transcripts. Recorded
    #: because "a model transcribed it" is not one fact — models differ, and a
    #: transcript that turns out to be wrong has to be attributable.
    generated_by: Optional[str] = None
    generated_at: Optional[str] = None
    #: Why generation stopped, when the provider reports it.
    finish_reason: Optional[str] = None
    #: Known-incomplete, independently of coverage. A provider that hit an
    #: output limit KNOWS the end is missing even when duration is unknown.
    truncated: bool = False
    #: SOURCE  — timings came from the file and are as good as it is
    #: NONE    — no timings; nothing here is citable as a position
    timestamp_policy: str = "SOURCE"

    def __post_init__(self) -> None:
        if self.authority is None:
            self.authority = METHOD_DEFAULT_AUTHORITY.get(
                self.method, TranscriptAuthority.UNKNOWN
            )
        if self.authority is TranscriptAuthority.PLATFORM_VERIFIED and not (
            self.verified_by or ""
        ).strip():
            # Structural, not advisory: a verification nobody performed cannot
            # be recorded, so the strongest claim in the model cannot be made
            # by accident or by a provider that simply set a flag.
            raise ValueError(
                "PLATFORM_VERIFIED requires verified_by naming the official path "
                "that verified this transcript"
            )

    @property
    def platform_verified(self) -> bool:
        """The ONLY meaning of 'official' here. Derived, never stored twice."""
        return self.authority is TranscriptAuthority.PLATFORM_VERIFIED

    @property
    def complete(self) -> Optional[bool]:
        """COMPLETE / INCOMPLETE / UNKNOWN.

        None is a real answer, not a missing one: without a duration to
        measure against or a provider saying it stopped early, completeness
        cannot be established, and claiming it would be a guess wearing the
        costume of a fact.
        """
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
        """What travels into the envelope, the staged Source, and any later
        Evidence. `transcript_official` is deliberately absent: it meant two
        things at once, and a downstream reader must be able to tell "the user
        supplied this" from "the platform verified this"."""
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
    """The seam. A future provider — an official captions grant, a local
    speech-to-text engine — implements this and nothing else changes.

    `authority` is what the provider can honestly claim for everything it
    produces. Only a provider that genuinely went through an official
    platform path may declare PLATFORM_VERIFIED, and it must also set
    `verified_by` on each result.
    """

    name: str
    authority: TranscriptAuthority

    def fetch(self, video_id: str) -> TranscriptResult:
        ...


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------

_SRT_TIME = re.compile(
    r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})"
)
_VTT_TIME = re.compile(
    r"(?:(\d{1,2}):)?(\d{1,2}):(\d{2})[.,](\d{1,3})\s*-->\s*(?:(\d{1,2}):)?(\d{1,2}):(\d{2})[.,](\d{1,3})"
)
_VTT_TAGS = re.compile(r"</?[cvibu][^>]*>|<\d{2}:\d{2}:\d{2}[.,]\d{1,3}>")
_SPEAKER = re.compile(r"^\s*([A-Z][\w .'-]{0,40}|[一-鿿]{1,10})\s*[:：]\s+(.*)$")



# ---------------------------------------------------------------------------
# Fidelity repairs
# ---------------------------------------------------------------------------

_IDEOGRAPH = r"\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff"
_SPACED_PAIR = re.compile(f"(?<=[{_IDEOGRAPH}]) (?=[{_IDEOGRAPH}])")
_ADJACENT_PAIR = re.compile(f"(?<=[{_IDEOGRAPH}]) ?(?=[{_IDEOGRAPH}])")
_SENTENCE_END = re.compile(r"(?<=[。！？!?…；;])\s*")


def ideographic_spacing_ratio(text: str) -> float:
    """How much of this text has a space wedged between two ideographs.

    Some transcript exports put every character in its own element, and
    copying that out yields "一 個 人" instead of "一個人". It reads fine to a
    human and is quietly catastrophic for retrieval: Sai's CJK tokenizer
    builds overlapping bigrams from adjacent characters, so single-character
    "words" collapse it to single-character matching — which matches almost
    everything, i.e. nothing useful.
    """
    adjacent = len(_ADJACENT_PAIR.findall(text))
    if not adjacent:
        return 0.0
    return len(_SPACED_PAIR.findall(text)) / adjacent


def collapse_ideographic_spacing(text: str) -> tuple[str, int]:
    """Remove the artifact spacing — but only when it IS the artifact.

    Measured first, never applied blindly: a space between an ideograph and a
    number or a Latin word is ordinary typography ("年營收 4 億") and is left
    alone. Only ideograph-to-ideograph spaces are removed, and only when they
    dominate, so a normal document that happens to contain one is untouched.
    """
    if ideographic_spacing_ratio(text) < IDEOGRAPHIC_SPACING_THRESHOLD:
        return text, 0
    repaired = _SPACED_PAIR.sub("", text)
    return repaired, len(text) - len(repaired)


def split_long_run(text: str, *, target: int = PARAGRAPH_TARGET_CHARS) -> list[str]:
    """Break an unbroken wall of speech into paragraphs at sentence ends.

    A transcript pasted as one line gives the ingestion segmenter nothing to
    cut on, so a 32-minute interview stages as ONE segment: unquotable, and
    large enough to swamp any context it is retrieved into. Splitting happens
    at real sentence boundaries so no sentence is ever cut in half.
    """
    if len(text) <= LONG_LINE_CHARS:
        return [text]

    sentences = [s for s in _SENTENCE_END.split(text) if s.strip()]
    if len(sentences) <= 1:
        # No sentence punctuation at all — fall back to hard slices rather
        # than leave one unusable block. Reported by the caller as a warning.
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

    # Repair before parsing: the spacing artifact would otherwise survive into
    # every cue, and the sentence splitter cannot find "。" reliably in text
    # where every character is separated.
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
    """Plain text or Markdown. A leading `[00:12:30]` or `0:12:30` is kept as
    timing rather than dropped into the sentence.

    A line long enough to be a wall of speech is split at sentence ends, so a
    transcript pasted as one unbroken paragraph still yields something the
    ingestion segmenter can cut.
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
                # Only the first part can carry the line's timestamp; the rest
                # are later in the same breath and their real times are
                # unknown, so they claim none.
                cues.append(
                    TranscriptCue(start=start, end=None, text=part.strip(), speaker=speaker)
                )
                start = None
    return cues


def _split_speaker(text: str) -> tuple[Optional[str], str]:
    """Preserve a speaker label only when one is actually there.

    Inferring speakers from turn-taking would be invention, and an invented
    attribution in an interview transcript is worse than none.
    """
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
    """Only what the characters actually show. No guessing between languages
    that share a script."""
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


# ---------------------------------------------------------------------------
# Normalization
# ---------------------------------------------------------------------------


def collapse_rolling_duplicates(cues: list[TranscriptCue]) -> tuple[list[TranscriptCue], int]:
    """YouTube's auto-captions scroll: each cue repeats the tail of the last.

    Left alone, a one-hour talk is imported with every sentence two or three
    times, which then gets retrieved and quoted back as if the speaker
    stammered. Only an exact repeat or a strict prefix-extension is removed —
    a speaker who genuinely says the same sentence twice, separated by other
    words, keeps both.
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
                # The rolling window grew; keep the longer line, not both.
                previous.text = cue.text
                previous.end = cue.end or previous.end
                collapsed += 1
                continue
        out.append(cue)
    return out, collapsed


def cues_to_text(cues: list[TranscriptCue], *, segment_seconds: int = SEGMENT_SECONDS) -> str:
    """Readable transcript with periodic timestamp headings.

    A timestamp on every line is noise that dominates retrieval; no timestamps
    at all leaves a later citation pointing at "somewhere in two hours". A
    heading every couple of minutes gives the segmenter a cut point and gives
    a citation a findable region.
    """
    if not cues:
        return ""

    if not any(c.start is not None for c in cues):
        # No timing anywhere: paragraphs are the only structure available, and
        # without blank lines between them the ingestion segmenter sees the
        # whole transcript as a single uncitable block.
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
    """How much of the video the transcript actually covers.

    None when the duration is unknown — a completeness claim without a
    denominator is not a measurement.
    """
    if not duration_seconds or duration_seconds <= 0:
        return None
    ends = [c.end or c.start for c in cues if (c.end or c.start) is not None]
    if not ends:
        return None
    return min(1.0, max(ends) / float(duration_seconds))


# ---------------------------------------------------------------------------
# Providers
# ---------------------------------------------------------------------------


class FileTranscriptProvider:
    """A transcript the person handed over, or one already on their disk.

    Always available, which is why it is the primary path rather than the
    fallback — but availability is not authority. Sai knows only that this
    person gave it this file. Where the text originally came from is their
    claim, kept as `claimed_origin` and never promoted.
    """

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
        # A caller may narrow to UNKNOWN for a file of genuinely unknown
        # origin. It may not widen: nothing about reading a file off a disk
        # constitutes platform verification.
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
            # Repaired, and said out loud — a silent fix would hide that the
            # export is producing text nobody should paste anywhere else.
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
                # Sentences are only ever split where the source actually ends
                # one, so sparse punctuation produces coarse regions. Better to
                # say the regions are coarse than to invent boundaries inside
                # somebody's sentence.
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
    """Optional, UNOFFICIAL automatic subtitles via yt-dlp.

    yt-dlp is not a declared dependency of Sai and this import is guarded, so
    the absence of the library degrades to an instruction rather than a
    crash. It reads YouTube's own subtitle tracks through behaviour the
    platform does not officially support for third parties, which is exactly
    why the method is stamped UNOFFICIAL_AUTO on every transcript it produces
    and why nothing in Knowledge is allowed to require it.

    Not a browser. No cookies. No logged-in session.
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
        # Injected in tests so no network is ever touched.
        self._runner = runner

    @staticmethod
    def available() -> bool:
        try:
            import yt_dlp  # noqa: F401
        except Exception:  # noqa: BLE001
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
