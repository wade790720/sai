"""Bounded HTTP request input (SEC-RUNTIME-INPUT-001).

The runtime is loopback-only, but any process on the machine and any page a
browser loads can still reach it. A client-declared Content-Length is a claim,
not a budget: this module is the one place a request body is read, and it
never reads more than a server-side limit. Attachment uploads
(RUNTIME-CHAT-003A) reuse `read_body` with their own limit.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

KIB = 1024


@dataclass(frozen=True)
class RuntimeInputLimits:
    """Server-side input budget. Byte limits bound resources; the character
    limit is the product contract (a CJK character is 3 UTF-8 bytes, an
    emoji 4)."""

    json_body_bytes: int = 256 * KIB
    #: One chat message, in characters. A longer message is refused, never truncated.
    chat_input_chars: int = 20_000
    #: Total time to deliver the whole body, not a per-recv socket timeout.
    body_read_timeout_s: float = 10.0


LIMITS = RuntimeInputLimits()


class BodyError(Exception):
    """A request body that will not be processed, with its HTTP status and a
    stable code. The message never contains request content."""

    def __init__(self, status: int, code: str, message: str, *, limit: int | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.limit = limit

    def payload(self) -> dict[str, Any]:
        body: dict[str, Any] = {"ok": False, "error": self.code, "message": self.message}
        if self.limit is not None:
            body["limit"] = self.limit
        return body


def read_body(
    rfile: Any,
    headers: Mapping[str, str],
    sock: Any,
    *,
    max_bytes: int,
    deadline_s: float,
    required: bool = False,
) -> bytes:
    """Read exactly the declared body into memory, or raise BodyError."""
    chunks: list[bytes] = []
    stream_body(rfile, headers, sock, max_bytes=max_bytes, deadline_s=deadline_s, required=required,
                sink=chunks.append)
    return b"".join(chunks)


def _ascii_digits(value: str) -> bool:
    """RFC 9110 Content-Length is 1*DIGIT, ASCII only. str.isdigit() also
    accepts superscript and other non-ASCII digits."""
    return value.isascii() and value.isdigit()


def declared_length(headers: Mapping[str, str]) -> int | None:
    raw = headers.get("Content-Length")
    return int(raw.strip()) if raw is not None and _ascii_digits(raw.strip()) else None


def stream_body(
    rfile: Any,
    headers: Mapping[str, str],
    sock: Any,
    *,
    max_bytes: int,
    deadline_s: float,
    required: bool = False,
    sink: Callable[[bytes], None],
) -> int:
    """Deliver exactly the declared body to `sink` chunk by chunk (≤64 KiB
    each), or raise BodyError. Returns the byte count. Errors raised by the
    sink (an upload refusing its type mid-stream) propagate unchanged.

    `sock` is the connection whose timeout is narrowed for the body read and
    restored afterwards, so nothing after the read (a model call can take a
    minute) inherits it.
    """
    if headers.get("Transfer-Encoding"):
        # The stdlib handler does not decode chunked bodies; reading one would
        # mean trusting a length we cannot see in advance.
        raise BodyError(400, "unsupported_transfer_encoding", "chunked request bodies are not accepted")
    if hasattr(headers, "get_all"):
        all_cl = headers.get_all("Content-Length") or []
        if len(all_cl) > 1:
            raise BodyError(400, "invalid_content_length", "Content-Length must be a non-negative integer")
    declared = headers.get("Content-Length")
    if declared is None:
        if required:
            raise BodyError(411, "length_required", "this endpoint needs a request body with Content-Length")
        return 0
    declared = declared.strip()
    if not _ascii_digits(declared):
        raise BodyError(400, "invalid_content_length", "Content-Length must be a non-negative integer")
    length = int(declared)
    if length > max_bytes:
        raise BodyError(413, "body_too_large", "the request body is larger than this endpoint accepts", limit=max_bytes)
    if length == 0:
        if required:
            raise BodyError(400, "body_required", "this endpoint needs a request body")
        return 0

    previous = sock.gettimeout()
    deadline = time.monotonic() + deadline_s
    received = 0
    try:
        while received < length:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise BodyError(408, "body_timeout", "the request body did not arrive in time")
            sock.settimeout(remaining)
            # read1 returns what one raw read gives instead of blocking for the
            # rest, so the deadline is checked between chunks.
            try:
                chunk = rfile.read1(min(length - received, 64 * KIB))
            except ConnectionError:  # the client left, for example by closing the page during an import
                chunk = b""
            if not chunk:
                raise BodyError(400, "incomplete_body", "the connection ended before the declared body arrived")
            received += len(chunk)
            sink(chunk)
    except TimeoutError as exc:  # socket.timeout is TimeoutError since 3.10
        raise BodyError(408, "body_timeout", "the request body did not arrive in time") from exc
    finally:
        try:
            sock.settimeout(previous)
        except OSError:
            pass
    return received


def parse_json_object(body: bytes) -> dict[str, Any]:
    """An empty body is {}; anything else must be a UTF-8 JSON object."""
    if not body:
        return {}
    try:
        data = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):  # ValueError covers JSONDecodeError
        raise BodyError(400, "invalid_json", "the request body is not valid UTF-8 JSON") from None
    if not isinstance(data, dict):
        raise BodyError(400, "body_must_be_object", "the request body must be a JSON object")
    return data


def check_chat_input(text: str, limits: RuntimeInputLimits = LIMITS) -> None:
    """The product contract for one message: counted in characters, refused
    (never truncated) when longer."""
    if len(text) > limits.chat_input_chars:
        raise BodyError(413, "input_too_long", f"a message can be at most {limits.chat_input_chars} characters",
                        limit=limits.chat_input_chars)


__all__ = [
    "LIMITS",
    "BodyError",
    "RuntimeInputLimits",
    "check_chat_input",
    "declared_length",
    "parse_json_object",
    "read_body",
    "stream_body",
]
