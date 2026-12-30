"""Gemini as a transcript provider: official transport, model-derived text.

Timestamps from direct YouTube-URL processing drift, a thirty-minute video's
timestamps running out around seventeen minutes, so this provider does not
ask for timestamps and discards any the model volunteers.

The YouTube URL feature is in preview and accepts public videos only, not
private or unlisted ones.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import httpx

from sai.connectors.youtube.client import canonical_url
from sai.connectors.youtube.transcript import (
    TranscriptAuthority,
    TranscriptCue,
    TranscriptError,
    TranscriptMethod,
    TranscriptResult,
    collapse_ideographic_spacing,
    collapse_rolling_duplicates,
    cues_to_text,
    parse_plain,
)
from sai.models.base import http_client
from sai.models.schema import is_truncated_finish
from sai.models.secrets import get_api_key, redact

GEMINI_API_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
GEMINI_API_KEY_ENV = "GEMINI_API_KEY"
DEFAULT_MODEL = "gemini-3.8-flash"

TRANSCRIPT_MAX_OUTPUT_TOKENS = 65536

TRANSCRIPT_TEMPERATURE = 0.0

DEFAULT_TIMEOUT = 900.0

TRANSCRIPTION_PROMPT = """Transcribe this video. Write down what is actually said, nothing else.

Rules:
- Transcribe. Do NOT summarize, condense, or describe the video.
- Keep the original spoken language. Do not translate.
- Do not rewrite for style, grammar or clarity. Write what was said.
- Do not add any fact, explanation, heading or commentary of your own.
- Do not add timestamps.
- Do not label speakers unless a speaker is actually named out loud.
- Transcribe the entire video from beginning to end.
- Output only the transcript text."""


class GeminiTranscriptError(TranscriptError):
    """Raised when the Gemini transcription path cannot produce a transcript."""


class GeminiTranscriptProvider:
    """Model-derived transcription from a public YouTube URL."""

    name = "gemini (model-derived)"
    authority = TranscriptAuthority.MODEL_DERIVED

    def __init__(
        self,
        *,
        model: str = DEFAULT_MODEL,
        api_key: str | None = None,
        api_key_env: str = GEMINI_API_KEY_ENV,
        timeout: float = DEFAULT_TIMEOUT,
        transport: httpx.BaseTransport | None = None,
        max_output_tokens: int = TRANSCRIPT_MAX_OUTPUT_TOKENS,
    ) -> None:
        self.model = model
        self.api_key_env = api_key_env
        self._api_key_override = api_key
        self.timeout = timeout
        self._transport = transport
        self.max_output_tokens = max_output_tokens

    def _key(self) -> str | None:
        if self._api_key_override is not None:
            return self._api_key_override.strip() or None
        return get_api_key(self.api_key_env)

    def configured(self) -> bool:
        return self._key() is not None

    def fetch(self, video_id: str) -> TranscriptResult:
        key = self._key()
        if not key:
            raise GeminiTranscriptError(
                f"{self.api_key_env} is not set",
                hint=(
                    "get a key at https://aistudio.google.com/apikey and put it in "
                    ".env.local, or keep using --transcript with a file"
                ),
            )

        payload = {
            "model": self.model,
            "input": [
                {"type": "text", "text": TRANSCRIPTION_PROMPT},
                {"type": "video", "uri": canonical_url(video_id)},
            ],
            # The Interactions API takes snake_case generation_config fields.
            "generation_config": {
                "temperature": TRANSCRIPT_TEMPERATURE,
                "max_output_tokens": self.max_output_tokens,
            },
        }

        try:
            with http_client(GEMINI_API_URL, timeout=self.timeout, transport=self._transport) as client:
                response = client.post(
                    GEMINI_API_URL,
                    headers={
                        "x-goog-api-key": key,
                        "Content-Type": "application/json",
                    },
                    json=payload,
                )
        except httpx.TimeoutException as exc:
            raise GeminiTranscriptError(
                f"Gemini did not respond within {self.timeout:.0f}s",
                hint="a long video can take minutes; raise the timeout or use --transcript",
            ) from exc
        except httpx.HTTPError as exc:
            raise GeminiTranscriptError(
                f"Gemini request failed: {redact(str(exc))}"
            ) from exc

        if response.status_code != 200:
            raise GeminiTranscriptError(
                _error_message(response),
                hint=_error_hint(response.status_code),
            )

        try:
            body = response.json()
        except Exception as exc:
            raise GeminiTranscriptError("Gemini returned a non-JSON body") from exc
        if not isinstance(body, dict):
            raise GeminiTranscriptError("Gemini returned an unexpected body")

        text = _extract_text(body)
        if not text.strip():
            raise GeminiTranscriptError(
                f"Gemini returned no transcript for {video_id}",
                hint=(
                    "the video may be private or unlisted (only public videos are "
                    "supported), or it may have no speech"
                ),
            )

        finish = _finish_reason(body)
        truncated = is_truncated_finish(finish)

        return self._to_result(video_id, text, finish=finish, truncated=truncated)

    def _to_result(self, video_id: str, text: str, *, finish: str | None, truncated: bool) -> TranscriptResult:
        repaired, _removed = collapse_ideographic_spacing(text)
        cues = parse_plain(repaired)
        if not cues:
            raise GeminiTranscriptError(f"Gemini output had no usable lines for {video_id}")

        stripped = [
            TranscriptCue(start=None, end=None, text=c.text, speaker=c.speaker) for c in cues
        ]
        stripped, collapsed = collapse_rolling_duplicates(stripped)

        warnings = [
            "transcript was generated by a model from the video's audio — it is "
            "not YouTube's own caption track and has not been checked by a person",
            "timestamps were not collected: direct YouTube-URL processing is known "
            "to drift, so no position in this transcript is citable as a time",
        ]
        if truncated:
            warnings.append(
                f"Gemini stopped at the output limit ({self.max_output_tokens} tokens) — "
                "this transcript is INCOMPLETE and the end of the video is missing"
            )

        return TranscriptResult(
            text=cues_to_text(stripped),
            method=TranscriptMethod.GEMINI_YOUTUBE,
            cues=stripped,
            video_id=video_id,
            authority=TranscriptAuthority.MODEL_DERIVED,
            generated_by=self.model,
            generated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            timestamp_policy="NONE",
            truncated=truncated,
            finish_reason=finish,
            duplicate_lines_collapsed=collapsed,
            warnings=warnings,
        )


def _extract_text(body: dict[str, Any]) -> str:
    """Find the generated text.

    `output_text` is the documented convenience field. The older
    `candidates[].content.parts[].text` shape is also accepted. This is a
    preview API, and failing to read a transcript that did arrive would be a
    worse outcome than reading one from a second known location.
    """
    direct = body.get("output_text")
    if isinstance(direct, str) and direct.strip():
        return direct

    chunks: list[str] = []
    for step in body.get("steps") or []:
        if not isinstance(step, dict):
            continue
        for item in step.get("output") or step.get("content") or []:
            if isinstance(item, dict) and isinstance(item.get("text"), str):
                chunks.append(item["text"])
    if chunks:
        return "".join(chunks)

    for candidate in body.get("candidates") or []:
        if not isinstance(candidate, dict):
            continue
        content = candidate.get("content") or {}
        for part in content.get("parts") or []:
            if isinstance(part, dict) and isinstance(part.get("text"), str):
                chunks.append(part["text"])
    return "".join(chunks)


def _finish_reason(body: dict[str, Any]) -> str | None:
    """Why generation stopped, or None when the response does not say."""
    for key in ("finish_reason", "finishReason", "stop_reason", "stopReason"):
        value = body.get(key)
        if isinstance(value, str) and value:
            return value
    for candidate in body.get("candidates") or []:
        if isinstance(candidate, dict):
            for key in ("finishReason", "finish_reason"):
                value = candidate.get(key)
                if isinstance(value, str) and value:
                    return value
    for step in body.get("steps") or []:
        if isinstance(step, dict):
            for key in ("finish_reason", "finishReason"):
                value = step.get(key)
                if isinstance(value, str) and value:
                    return value
    return None


def _error_message(response: httpx.Response) -> str:
    detail = ""
    try:
        body = response.json()
        if isinstance(body, dict):
            error = body.get("error")
            if isinstance(error, dict):
                detail = str(error.get("message") or "")
    except Exception:
        detail = ""
    suffix = f": {redact(detail)}" if detail else ""
    return f"Gemini returned {response.status_code}{suffix}"


def _error_hint(status: int) -> str:
    if status in (401, 403):
        return "the API key is wrong, revoked, or lacks access to this model"
    if status == 400:
        return (
            "only PUBLIC YouTube videos are supported — private and unlisted ones "
            "are rejected; the model id may also be wrong"
        )
    if status == 429:
        return (
            "quota exhausted. The free tier allows a limited number of YouTube "
            "hours per day; wait, or use --transcript with a file"
        )
    if status >= 500:
        return "Gemini is having trouble; try again later"
    return "unexpected status"


__all__ = [
    "DEFAULT_MODEL",
    "GEMINI_API_KEY_ENV",
    "TRANSCRIPTION_PROMPT",
    "TRANSCRIPT_MAX_OUTPUT_TOKENS",
    "GeminiTranscriptError",
    "GeminiTranscriptProvider",
]
