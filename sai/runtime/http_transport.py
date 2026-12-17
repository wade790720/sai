"""The request handling every route shares: keep-alive and lingering close, header and Host checks, CORS,
JSON in and out. SaiRuntimeHandler in server.py adds the routes."""

from __future__ import annotations

import email.errors
import gzip
import json
import logging
import os
import re
import sys
import time
from collections.abc import Mapping
from http.server import BaseHTTPRequestHandler
from io import BufferedIOBase
from types import ModuleType
from typing import Any, cast
from urllib.parse import urlparse

from sai.models import provider_settings
from sai.models.secrets import scrub_secrets
from sai.runtime import http_input
from sai.runtime.capture import EXTENSION_ORIGIN
from sai.runtime.safe_source import outward
from sai.runtime.ui_static import UiFiles, UiResponse

_HEADER_BLOCK_DEFECTS = (
    email.errors.MissingHeaderBodySeparatorDefect,
    email.errors.FirstHeaderLineIsContinuationDefect,
)
_RAW_FIELD_NAME = re.compile(rb"[!#$%&'*+\-.^_`|~0-9A-Za-z]+")
_BARE_CR = re.compile(rb"\r(?!\n)")


class _LineTap:
    """Records the header lines the stdlib reads (http.client.parse_headers
    only calls readline), so the raw block can be checked after parsing."""

    def __init__(self, fp: Any) -> None:
        self.fp = fp
        self.lines: list[bytes] = []

    def readline(self, *args: Any) -> bytes:
        line: bytes = self.fp.readline(*args)
        self.lines.append(line)
        return line

    def __getattr__(self, name: str) -> Any:
        return getattr(self.fp, name)


def _raw_header_block_ok(request_line: bytes, lines: list[bytes]) -> bool:
    """No NUL, no bare CR; every field line is token ':' value (obs-fold
    continuation lines, which start with SP/HTAB, keep the stdlib handling)."""
    for raw in [request_line, *lines]:
        if b"\0" in raw or _BARE_CR.search(raw):
            return False
    for raw in lines:
        if raw in (b"\r\n", b"\n", b"") or raw[:1] in (b" ", b"\t"):
            continue
        name, sep, _ = raw.partition(b":")
        if not sep or not _RAW_FIELD_NAME.fullmatch(name):
            return False
    return True


_HEADER_TOKEN = re.compile(r"[!#$%&'*+\-.^_`|~0-9A-Za-z]+")  # RFC 9110 field-name token


# FOUNDATION-CORR-001 §18: the trust boundary is the loopback bind, not CORS. CORS only decides
# which browser page origins may read a response.
def _extra_origins(raw: str) -> frozenset[str]:
    """SAI_ALLOWED_ORIGINS: comma-separated page origins (scheme://host[:port]) added to the defaults.
    Anything that is not a bare http(s) origin is dropped."""
    out: set[str] = set()
    for item in raw.split(","):
        origin = item.strip().rstrip("/").lower()
        p = urlparse(origin)
        if p.scheme in ("http", "https") and p.netloc and "@" not in p.netloc and not (p.path or p.query or p.fragment):
            out.add(origin)
    return frozenset(out)


_ALLOWED_ORIGINS = frozenset({"http://localhost:5173", "http://127.0.0.1:5173"}) | _extra_origins(
    os.environ.get("SAI_ALLOWED_ORIGINS", "")
)
# SEC-HTTP-HOST-001: any other Host name is a DNS-rebinding name.
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "[::1]"})
# uri-host [":" port] (RFC 3986 §3.2.2, RFC 9112 §3.2). An empty port is refused.
_AUTHORITY = re.compile(
    r"(?:\[[0-9A-Za-z:._~!$&'()*+,;=-]+\]|(?:[A-Za-z0-9._~!$&'()*+,;=-]|%[0-9A-Fa-f]{2})*)(?::[0-9]+)?"
)


def _runtime_ui_origins(port: int) -> frozenset[str]:
    suffix = "" if port == 80 else f":{port}"
    return frozenset(f"http://{host}{suffix}" for host in _LOOPBACK_HOSTS)


class RuntimeTransport(BaseHTTPRequestHandler):
    server_version = "SaiRuntime/0.1"
    # RUNTIME-NET-001, ADR-052: HTTP/1.1 keep-alive is the Windows loopback contract. It is safe only
    # after the request body is fully read; unread bytes would parse as the next request.
    protocol_version = "HTTP/1.1"
    timeout = 30
    _DRAIN_MAX_BYTES = 64 * 1024
    _DRAIN_DEADLINE_S = 0.2
    # SEC-HTTP-OVERSIZE-DELIVERY-001 (ADR-052 amendment 2026-10-19): after a closing response, discard
    # what the peer still sends, so Windows does not RST away the 413 or 501 reply. The drain runs
    # before our FIN because a loopback filter on this host aborts the flow on that FIN while the
    # client is still sending. Any SAI_HTTP_LINGERING_CLOSE value but "1" turns it off.
    LINGER_ON_REFUSAL = os.environ.get("SAI_HTTP_LINGERING_CLOSE", "1") == "1"
    _LINGER_MAX_BYTES = 1024 * 1024
    _LINGER_DEADLINE_S = 2.0
    _LINGER_IDLE_S = 0.5
    _capture_cors: bool  # set by the capture route, popped by _cors

    @property
    def srv(self) -> ModuleType:
        """The server module, looked up per request so a test's patch of its globals takes effect. It is the
        concrete handler's module: __main__ under python -m sai.runtime.server, where a second import would
        build a second core."""
        return sys.modules[type(self).__module__]

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _ui_origin_allowed(self, origin: str | None) -> bool:
        if origin is None:
            return False
        if origin in _ALLOWED_ORIGINS:
            return True
        authority = self.headers.get("Host", "").lower()
        port = cast("tuple[str, int]", self.server.server_address)[1]
        if port == 80 and authority.endswith(":80"):
            authority = authority[:-3]
        return origin == f"http://{authority}" and origin in _runtime_ui_origins(port)

    def _ui_request_allowed(self) -> bool:
        origin = self.headers.get("Origin")
        if origin is not None:
            return self._ui_origin_allowed(origin)
        return self.command == "GET" and self.headers.get("Sec-Fetch-Site") == "same-origin"

    def _write_ui(self, response: UiResponse, *, head_only: bool = False) -> None:
        self.send_response(response.status)
        self.send_header("Content-Type", response.content_type)
        self.send_header("Content-Length", str(len(response.body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self._send_connection_header()
        self.end_headers()
        if not head_only:
            self.wfile.write(response.body)
        self._finish_response_lifecycle()

    def _cors(self) -> None:
        origin = self.headers.get("Origin")
        capture_ok = self.__dict__.pop("_capture_cors", False)
        if self._ui_origin_allowed(origin) or (origin and self._capture_cors_ok(origin, capture_ok)):
            self.send_header("Access-Control-Allow-Origin", cast(str, origin))
            self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, PATCH, DELETE, OPTIONS")
        # RUNTIME-CHAT-003A: X-Sai-Filename, the upload's display name, is not CORS-safelisted, so it
        # forces a preflight.
        self.send_header(
            "Access-Control-Allow-Headers",
            "Content-Type, X-Sai-Filename, X-Sai-Capture-Token, X-Sai-Collection, X-Sai-Path, X-Sai-Source",
        )

    def _capture_cors_ok(self, origin: str, capture_ok: bool) -> bool:
        """A preflight has no token: it may pass for the paired origin (or, for
        pair/complete, any well-formed extension origin). A real response
        passes only when the capture route set the flag."""
        path = urlparse(self.path).path
        if not path.startswith("/v1/capture/"):
            return False
        if self.command != "OPTIONS":
            return capture_ok
        if path == "/v1/capture/pair/complete":
            return bool(EXTENSION_ORIGIN.fullmatch(origin))
        core = self.srv.get_core()
        pair = core.capture.pairing(core.workspace_id)
        return pair is not None and origin == pair["extension_origin"]

    def log_error(self, format: str, *args: Any) -> None:
        return

    def handle_one_request(self) -> None:
        """RUNTIME-NET-001: on Windows loopback, HTTP/1.0 close-per-request races into WinError 10054,
        so the socket stays open, but only after the request body was fully read. Unread bytes would
        become the next request and bypass the F11 Origin guard.

        An empty raw_requestline (EOF or idle timeout) closes the connection; keeping it open
        busy-loops the worker (003E).
        """
        # Clear so a prior keep-alive request line cannot mask EOF/timeout.
        self.raw_requestline = b""
        self._force_close = False
        self._body_fully_consumed = False
        self._response_started = False
        try:
            super().handle_one_request()
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            self.close_connection = True
            return
        except Exception:  # SAI-487: a route bug answers 500, never a dropped socket
            logging.getLogger("sai.runtime.server").exception(
                "unhandled error in %s %s", getattr(self, "command", "?"), urlparse(getattr(self, "path", "")).path
            )
            self._force_close = True
            self.close_connection = True
            # Headers still buffered never reached the socket (send_response before end_headers).
            if getattr(self, "_headers_buffer", None) or not self._response_started:
                try:
                    self._send_internal_error()
                except (OSError, ValueError, AttributeError):  # socket gone, file closed, or no headers parsed
                    pass
            return

        if not self.raw_requestline:
            self.close_connection = True
            return

        if not self._want_keepalive():
            self.close_connection = True
            return

        if self.protocol_version >= "HTTP/1.1":
            self.close_connection = False

    def _send_internal_error(self) -> None:
        """The SAI-487 500, built from request headers only: route state, _cors included, may be what raised."""
        self._headers_buffer: list[bytes] = []  # drop a buffered, unsent status line so exactly one goes out
        body = json.dumps({"ok": False, "error": "internal_error"}).encode("utf-8")
        self.send_response(500)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        origin = self.headers.get("Origin")
        if self._ui_origin_allowed(origin):
            self.send_header("Access-Control-Allow-Origin", cast(str, origin))
            self.send_header("Vary", "Origin")
        self.send_header("Content-Length", str(len(body)))
        self._send_connection_header()
        self.end_headers()
        self.wfile.write(body)
        self._finish_response_lifecycle()

    def handle_expect_100(self) -> bool:
        # RC2 review D2: the stdlib calls this inside parse_request, before the
        # header-block and Host checks. Send no 100 Continue for a request those
        # checks will refuse; parse_request then sends the final error.
        tap_lines = getattr(self.rfile, "lines", None)
        header_bad = (
            any(isinstance(d, _HEADER_BLOCK_DEFECTS) for d in self.headers.defects)
            or not all(_HEADER_TOKEN.fullmatch(k) for k in self.headers)
            or (tap_lines is not None and not _raw_header_block_ok(self.raw_requestline, tap_lines))
        )
        if header_bad or self._host_refusal() is not None:
            return True
        return super().handle_expect_100()

    def _host_refusal(self) -> tuple[int, str] | None:
        # The stdlib parser joins a continuation line into the value, keeping its CRLF.
        if any("\n" in value for value in self.headers.values()):
            return 400, "Obsolete line folding"
        hosts = self.headers.get_all("Host") or []
        if len(hosts) > 1 or (not hosts and self.request_version >= "HTTP/1.1"):
            return 400, "Missing or duplicate Host"
        authorities = [host.strip(" \t") for host in hosts]
        # RFC 9112 §3.2.2: an absolute-form target's authority wins over Host, so it must pass the
        # same allow-list.
        if not self.path.startswith("/") and self.path != "*":
            try:
                target = urlparse(self.path)
            except ValueError:
                return 400, "Invalid request target"
            if target.scheme not in ("http", "https") or not target.netloc or "@" in target.netloc:
                return 400, "Invalid request target"
            authorities.append(target.netloc)
        if not all(_AUTHORITY.fullmatch(authority) for authority in authorities):
            return 400, "Invalid Host"
        if not all(self._host_allowed(authority) for authority in authorities):
            return 421, "Misdirected Request"
        return None

    def _host_allowed(self, value: str) -> bool:
        host = value.strip().lower()
        if host in _LOOPBACK_HOSTS:
            return True
        port = getattr(self.server, "server_address", (None, None))[1]
        return port is not None and host in {f"{name}:{port}" for name in _LOOPBACK_HOSTS}

    def _client_wants_close(self) -> bool:
        try:
            return (self.headers.get("Connection") or "").lower() == "close"
        except AttributeError:  # no request line was parsed
            return False

    def _body_boundary_safe(self) -> bool:
        if getattr(self, "_body_fully_consumed", False):
            return True
        try:
            headers = self.headers
        except AttributeError:
            return False
        if headers.get("Transfer-Encoding"):
            return False
        values = headers.get_all("Content-Length") if hasattr(headers, "get_all") else None
        if values is not None and len(values) > 1:
            return False
        raw = headers.get("Content-Length")
        if raw is None:
            return True
        stripped = raw.strip()
        if stripped == "":
            return False
        if not http_input._ascii_digits(stripped):
            return False
        return int(stripped) == 0

    def _want_keepalive(self) -> bool:
        if getattr(self, "_force_close", False):
            return False
        if self._client_wants_close():
            return False
        return self._body_boundary_safe()

    def parse_request(self) -> bool:
        # Request-smuggling guard. The stdlib email parser stops at a malformed header line
        # ("X-Bad : y") and drops every later header, Content-Length included. It drops an empty
        # name (": y") and splits a line at a bare CR, so "X-A: a\rContent-Length: 9" injects a
        # header. So the raw header bytes are checked before dispatch.
        tap = _LineTap(self.rfile)
        self.rfile = cast(BufferedIOBase, tap)
        try:
            if not super().parse_request():
                return False
        finally:
            self.rfile = tap.fp
        # Only header-structure defects: a multipart Content-Type with no body
        # also records (harmless) multipart defects.
        broken = any(isinstance(d, _HEADER_BLOCK_DEFECTS) for d in self.headers.defects)
        if (
            broken
            or not _raw_header_block_ok(self.raw_requestline, tap.lines)
            or not all(_HEADER_TOKEN.fullmatch(k) for k in self.headers)
        ):
            self.send_error(400, "Bad header block")
            return False
        refusal = self._host_refusal()
        if refusal is not None:
            self.send_error(*refusal)
            return False
        return True

    def send_response_only(self, code: int, message: str | None = None) -> None:
        self._response_started = True
        super().send_response_only(code, message)

    def send_error(self, code: int, message: str | None = None, explain: str | None = None) -> None:
        # A request line the stdlib cannot parse leaves request_version at HTTP/0.9, and send_error
        # then writes no status line or framing.
        if self.request_version == "HTTP/0.9":
            self.request_version = "HTTP/1.1"
        super().send_error(code, message, explain)

    def send_header(self, keyword: str, value: str) -> None:
        # SEC-HTTP-CONNECTION-CLOSE-001: stdlib send_error sends Connection: close (400, 414, 431, 501,
        # 505). A "close" token latches _force_close, so handle_one_request cannot reopen the connection.
        super().send_header(keyword, value)
        if keyword.lower() == "connection" and any(
            token.strip(" \t").lower() == "close" for token in str(value).split(",")
        ):
            self._force_close = True

    def _send_connection_header(self) -> None:
        if self._want_keepalive():
            self.send_header("Connection", "keep-alive")
        else:
            self.send_header("Connection", "close")
            self.close_connection = True

    def _drain_unread_body(self) -> None:
        """Discard a bounded amount of leftover request bytes, never parsing them, to soften Windows RST
        races when the socket closes with unread data after an early refusal."""
        try:
            sock = self.connection
            previous = sock.gettimeout()
        except OSError as exc:
            logging.getLogger("sai.runtime.server").debug("drain skipped, socket unavailable (%s)", type(exc).__name__)
            return
        try:
            sock.settimeout(self._DRAIN_DEADLINE_S)
            deadline = time.monotonic() + self._DRAIN_DEADLINE_S
            total = 0
            while total < self._DRAIN_MAX_BYTES and time.monotonic() < deadline:
                chunk = self.rfile.read1(min(65536, self._DRAIN_MAX_BYTES - total))
                if not chunk:
                    break
                total += len(chunk)
        except (OSError, ValueError) as exc:  # ValueError: rfile already closed
            logging.getLogger("sai.runtime.server").debug("drain stopped (%s)", type(exc).__name__)
        finally:
            try:
                sock.settimeout(previous)
            except OSError as exc:
                logging.getLogger("sai.runtime.server").debug("restore socket timeout failed (%s)", type(exc).__name__)

    def finish(self) -> None:
        super().finish()  # response flushed; rfile/wfile closed, socket still open
        if (
            self.LINGER_ON_REFUSAL
            and self.raw_requestline
            and getattr(self, "_response_started", False)
            and not self._want_keepalive()
        ):
            self._linger_close()

    def _linger_close(self) -> int:
        """Reads the raw socket, because finish() already closed rfile, so these bytes never reach the
        request parser."""
        total = 0
        try:
            sock = self.connection
            deadline = time.monotonic() + self._LINGER_DEADLINE_S
            while total < self._LINGER_MAX_BYTES:
                left = deadline - time.monotonic()
                if left <= 0:
                    break
                sock.settimeout(min(left, self._LINGER_IDLE_S))
                chunk = sock.recv(min(65536, self._LINGER_MAX_BYTES - total))
                if not chunk:
                    break
                total += len(chunk)
        except OSError as exc:
            logging.getLogger("sai.runtime.server").debug("linger stopped (%s)", type(exc).__name__)
        return total

    def _finish_response_lifecycle(self) -> None:
        if self._want_keepalive():
            return
        self._drain_unread_body()
        self.close_connection = True

    def _mark_body_consumed(self) -> None:
        self._body_fully_consumed = True

    def _accepts_gzip(self) -> bool:
        for part in self.headers.get("Accept-Encoding", "").lower().split(","):
            name, _, params = part.partition(";")
            if name.strip() == "gzip":
                q = params.strip().removeprefix("q=")
                try:
                    return not q or float(q) > 0
                except ValueError:
                    return False
        return False

    def _settings_not_saved(self, exc: OSError) -> None:
        # SAI-485: a refused or failed providers.json write answers with a reason, never a dropped connection.
        reason = "unreadable_file_not_kept" if isinstance(exc, provider_settings.UnreadableNotKept) else "write_failed"
        self._json(500, {"ok": False, "error": "settings_not_saved", "reason": reason})

    def _json(self, code: int, payload: dict[str, Any], *, scrub: bool = True, gzip_ok: bool = False) -> None:
        # SEC-SOURCE-PATH-001: the one outward boundary. A url or uri that is not an http(s) link leaves
        # as null, in records stored before the catalog stopped carrying paths too. scrub=False is only
        # for the response that hands out a capture token (M5).
        body = json.dumps(
            outward(scrub_secrets(payload) if scrub else payload), ensure_ascii=False, default=str
        ).encode("utf-8")
        compressed = gzip_ok and self._accepts_gzip()
        if compressed:
            body = gzip.compress(body, compresslevel=6, mtime=0)
        try:
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            if gzip_ok:
                self.send_header("Vary", "Accept-Encoding")
            if compressed:
                self.send_header("Content-Encoding", "gzip")
            self._cors()
            self.send_header("Content-Length", str(len(body)))
            self._send_connection_header()
            self.end_headers()
            self.wfile.write(body)
            self._finish_response_lifecycle()
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            self._force_close = True
            self.close_connection = True

    # SEC-RUNTIME-INPUT-001: every request body goes through the bounded reader.
    _BODY_REQUIRED = frozenset(
        {
            "/v1/chat",
            "/v1/context",
            "/v1/providers/keys",
            "/v1/settings/read-now",
            "/v1/settings/reflex",
            "/v1/research/cancel",
            "/v1/providers/chain",
            "/v1/settings/research-search",
            "/v1/highlights",
            "/v1/highlights/suggest",
            "/v1/capture/pair/complete",
            "/v1/capture/highlight",
            "/v1/skills",
            "/v1/skills/import",
            "/v1/skills/draft",
            "/v1/about-you/note",
            "/v1/about-you/settings",
        }
    )
    #: ADR-068: a 2 MB skill package arrives base64-encoded inside JSON.
    _SKILL_IMPORT_BODY_BYTES = 3 * 1024 * 1024

    def _read_json(self, path: str) -> dict[str, Any] | None:
        limits = http_input.LIMITS
        try:
            body = http_input.read_body(
                self.rfile,
                cast("Mapping[str, str]", self.headers),
                self.connection,
                max_bytes=self._SKILL_IMPORT_BODY_BYTES if path == "/v1/skills/import" else limits.json_body_bytes,
                deadline_s=limits.body_read_timeout_s,
                required=path in self._BODY_REQUIRED,
            )
            self._mark_body_consumed()
            return http_input.parse_json_object(body)
        except http_input.BodyError as exc:
            self._reject_body(exc)
            return None

    @staticmethod
    def _bounded_int(qs: dict[str, list[str]], name: str, default: int, low: int, high: int) -> int | None:
        raw = (qs.get(name) or [str(default)])[0]
        sign, digits = (-1, raw[1:]) if raw.startswith("-") else (1, raw)
        # int() refuses more than 4300 digits with ValueError, and no bound here needs ten.
        if len(digits) > 9 or not (digits.isascii() and digits.isdecimal()) or not low <= sign * int(digits) <= high:
            return None
        return sign * int(digits)

    def _reject_body(self, exc: http_input.BodyError) -> None:
        self._json(exc.status, exc.payload())

    # AUDIT-CORR-001 F11: CORS only stops a foreign page from reading a reply. These content types make
    # a CORS simple request with no preflight, so a forged cross-site write reaches the handler.
    _SIMPLE_CONTENT_TYPES: tuple[str, ...] = ("text/plain", "application/x-www-form-urlencoded", "multipart/form-data")

    def _reject_untrusted_mutation(self) -> bool:
        origin = self.headers.get("Origin")
        if origin is not None and not self._ui_origin_allowed(origin):
            self._json(403, {"ok": False, "error": "forbidden_origin"})
            return True

        content_type = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if content_type in self._SIMPLE_CONTENT_TYPES:
            self._json(403, {"ok": False, "error": "unsupported_content_type"})
            return True
        return False

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self._cors()
        self._send_connection_header()
        self.end_headers()
        self._finish_response_lifecycle()

    def do_HEAD(self) -> None:
        response = UiFiles(self.srv.UI_DIST).respond(self.path)
        if response is None:
            self.send_error(501, "Unsupported method ('HEAD')")
            return
        self._write_ui(response, head_only=True)
