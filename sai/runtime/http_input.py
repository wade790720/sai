"""Bounded HTTP request input (SEC-RUNTIME-INPUT-001).

The local runtime is loopback-only, but "local" still includes any process on
the machine and any page a browser loads. A client-declared Content-Length is
a claim, not a budget: this module is the one place a request body is read,
and it never reads more than a limit fixed on the server side.

    Origin / content-type guard (server.py, runs first)
      -> declared size check      (nothing read yet)
      -> bounded read with ONE total deadline for the whole body
      -> strict JSON object parse (no silent "treat it as {}")

HTTP only — nothing here knows about chat, knowledge or models. Raw attachment
uploads (RUNTIME-CHAT-003A) are a different resource class with their own
limit; `read_body` is written to be reused there, not the JSON limits.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Any, Callable, Mapping, Optional

KIB = 1024


@dataclass(frozen=True)
class RuntimeInputLimits:
    """Server-side input budget. Bytes for resources, characters for the
    product contract — they are different quantities (a CJK character is 3
    UTF-8 bytes, an emoji 4)."""

    #: Any JSON endpoint. Largest legitimate body today is a chat turn
    #: (input + selected_context + metadata), well under this.
    json_body_bytes: int = 256 * KIB
    #: /v1/knowledge/import carries a path and a little metadata, nothing more.
    import_body_bytes: int = 16 * KIB
    #: Product contract for one chat message, in characters (never truncated:
    #: a longer message is refused). 20,000 CJK chars ≈ 60 KB of UTF-8.
    chat_input_chars: int = 20_000
    #: Total time a client gets to deliver a body it announced. Not a socket
    #: timeout per recv: a client trickling one byte at a time still ends here.
    body_read_timeout_s: float = 10.0


LIMITS = RuntimeInputLimits()


class BodyError(Exception):
    """A request body that will not be processed, with its HTTP status and a
    stable code. The message never contains request content."""

    def __init__(self, status: int, code: str, message: str, *, limit: Optional[int] = None) -> None:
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
    """RFC 9110 1*DIGIT. str.isdigit() also accepts '²' or Arabic-Indic digits,
    which int() then rejects or reads as a different number."""
    return value.isascii() and value.isdigit()


def declared_length(headers: Mapping[str, str]) -> Optional[int]:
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
            # read1: return what is available instead of blocking for the rest,
            # so the deadline is checked between chunks.
            chunk = rfile.read1(min(length - received, 64 * KIB))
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


__all__ = ["BodyError", "LIMITS", "RuntimeInputLimits", "check_chat_input", "declared_length", "parse_json_object",
           "read_body", "stream_body"]
