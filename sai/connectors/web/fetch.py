"""The one way Sai fetches an arbitrary URL (RUNTIME-CHAT-002).

A URL in a chat message is the most attacker-shaped input Sai accepts: it
can point at localhost, a router admin page, a cloud metadata endpoint, or a
public name that resolves to any of those. So:

  * http/https only, ports 80/443 only, no credentials in the URL
  * every address a host resolves to must be public (ipaddress.is_global)
  * the check happens INSIDE the connect call and the socket connects to the
    very address that was checked — a second DNS answer (rebinding) never
    gets a chance. TLS still verifies the certificate against the hostname,
    because httpcore passes the original host as SNI / server_hostname.
  * every redirect hop is re-checked the same way, at most MAX_REDIRECTS
  * one overall deadline, a byte cap on the wire AND after decompression
  * text/html, xhtml, text/plain, markdown only — anything else is refused
    rather than fed to a model as bytes

httpcore is used directly (it ships with httpx, a declared dependency)
because it exposes the network backend; it also ignores proxy environment
variables, so nothing can route around the address check.

Nothing here knows about chat, prompts or models.
"""

from __future__ import annotations

import codecs
import ipaddress
import re
import socket
import ssl
import time
import zlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional
from urllib.parse import quote, urljoin, urlsplit, urlunsplit

import httpcore

ALLOWED_SCHEMES = frozenset({"http", "https"})
ALLOWED_PORTS = frozenset({80, 443})
MAX_REDIRECTS = 5
MAX_BYTES = 2_000_000  # on the wire
MAX_DECODED_BYTES = 6_000_000  # after gzip/deflate
DEFAULT_DEADLINE_S = 15.0
CONNECT_TIMEOUT_S = 6.0

TEXT_TYPES = frozenset({"text/html", "application/xhtml+xml", "text/plain", "text/markdown", "text/x-markdown"})

# Names that are private by convention even before DNS says so.
_PRIVATE_SUFFIXES = (".localhost", ".local", ".internal", ".lan", ".home.arpa")

USER_AGENT = (
    "Mozilla/5.0 (compatible; SaiReadNow/0.1; reads one page its user shared, no crawling)"
)

_META_CHARSET = re.compile(rb"""<meta[^>]+charset\s*=\s*["']?\s*([A-Za-z0-9._:-]+)""", re.I)


class FetchError(Exception):
    """A read that did not happen, with a stable code the UI and the model
    can both be told. Deliberately not an OSError, so no network layer
    re-wraps it into something vaguer."""

    def __init__(self, code: str, message: str, *, status: Optional[int] = None) -> None:
        super().__init__(message)
        self.code = code
        self.status = status


@dataclass
class FetchResult:
    requested_url: str
    final_url: str
    status: int
    content_type: str
    charset: str
    text: str
    bytes_received: int
    redirects: list[str] = field(default_factory=list)
    fetched_at: str = ""
    elapsed_ms: int = 0


# -- address policy -------------------------------------------------------------


def is_public_ip(value: str) -> bool:
    """Globally routable unicast only. IPv4-mapped IPv6 is judged as the IPv4
    it carries, so ::ffff:127.0.0.1 is loopback, not 'some IPv6 address'."""
    try:
        addr = ipaddress.ip_address(value.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    return bool(addr.is_global) and not addr.is_multicast


def check_url(url: str) -> str:
    """Structural checks, before any DNS. Returns the normalized URL
    (fragment dropped — it never reaches a server anyway)."""
    raw = (url or "").strip()
    try:
        parts = urlsplit(raw)
    except ValueError as exc:
        raise FetchError("INVALID_URL", f"not a valid URL: {exc}") from exc
    scheme = (parts.scheme or "").lower()
    if scheme not in ALLOWED_SCHEMES:
        raise FetchError("UNSUPPORTED_SCHEME", f"only http and https links can be read, not {scheme or 'none'}")
    if parts.username is not None or parts.password is not None:
        raise FetchError("CREDENTIALS_IN_URL", "links carrying a username or password are not read")
    host = (parts.hostname or "").rstrip(".").lower()
    if not host:
        raise FetchError("INVALID_URL", "the link has no host")
    if host == "localhost" or host.endswith(_PRIVATE_SUFFIXES):
        raise FetchError("BLOCKED_ADDRESS", f"{host} is a local / private name")
    try:
        ipaddress.ip_address(host)
        literal = True
    except ValueError:
        literal = False
    if literal and not is_public_ip(host):
        raise FetchError("BLOCKED_ADDRESS", f"{host} is not a public address")
    try:
        port = parts.port or (443 if scheme == "https" else 80)
    except ValueError as exc:
        raise FetchError("INVALID_URL", "the link has an invalid port") from exc
    if port not in ALLOWED_PORTS:
        raise FetchError("BLOCKED_PORT", f"port {port} is not read; only 80 and 443")
    if not literal:
        try:
            host = host.encode("idna").decode("ascii")
        except UnicodeError as exc:
            raise FetchError("INVALID_URL", "the link's host name is not valid") from exc
    shown = f"[{host}]" if ":" in host else host
    netloc = shown if parts.port is None else f"{shown}:{parts.port}"
    # Non-ASCII paths (a Chinese slug) are percent-encoded; existing escapes
    # are left alone.
    path = quote(parts.path or "/", safe="/%:@!$&'()*+,;=-._~")
    query = quote(parts.query, safe="/%:@!$&'()*+,;=-._~?")
    return urlunsplit((scheme, netloc, path, query, ""))


def resolve_public(host: str, port: int) -> str:
    """Resolve and insist that EVERY answer is public. One private answer
    among public ones is exactly what a rebinding / split-horizon trick
    looks like, so it fails the whole host rather than picking the 'good'
    one."""
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise FetchError("DNS_FAILED", f"could not resolve {host}") from exc
    addresses = []
    for info in infos:
        ip = str(info[4][0])
        if ip not in addresses:
            addresses.append(ip)
    if not addresses:
        raise FetchError("DNS_FAILED", f"{host} did not resolve")
    for ip in addresses:
        if not is_public_ip(ip):
            raise FetchError("BLOCKED_ADDRESS", f"{host} resolves to a non-public address")
    addresses.sort(key=lambda a: ":" in a)  # IPv4 first: fewer broken v6 routes
    return addresses[0]


class _GuardedBackend(httpcore.SyncBackend):
    """Connects only to an address `resolve_public` just approved."""

    def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):  # type: ignore[override]
        return super().connect_tcp(
            resolve_public(host, port),
            port,
            timeout=timeout,
            local_address=local_address,
            socket_options=socket_options,
        )


# -- fetching -----------------------------------------------------------------


class SafeFetcher:
    """GET one public URL and return its text, or raise FetchError.

    `backend` is injectable so tests can serve pages without a network.
    """

    def __init__(
        self,
        *,
        deadline_s: float = DEFAULT_DEADLINE_S,
        max_bytes: int = MAX_BYTES,
        max_redirects: int = MAX_REDIRECTS,
        backend: Optional[httpcore.NetworkBackend] = None,
    ) -> None:
        self.deadline_s = deadline_s
        self.max_bytes = max_bytes
        self.max_redirects = max_redirects
        self._backend = backend

    def fetch(self, url: str) -> FetchResult:
        started = time.monotonic()
        deadline = started + self.deadline_s
        requested = check_url(url)
        current = requested
        redirects: list[str] = []
        pool = httpcore.ConnectionPool(
            ssl_context=ssl.create_default_context(),
            max_connections=2,
            retries=0,
            network_backend=self._backend or _GuardedBackend(),
        )
        try:
            for _hop in range(self.max_redirects + 1):
                result = self._one(pool, current, deadline)
                if isinstance(result, str):  # a redirect target
                    redirects.append(current)
                    current = check_url(urljoin(current, result))
                    continue
                status, content_type, charset, body, received = result
                return FetchResult(
                    requested_url=requested,
                    final_url=current,
                    status=status,
                    content_type=content_type,
                    charset=charset,
                    text=body,
                    bytes_received=received,
                    redirects=redirects,
                    fetched_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    elapsed_ms=int((time.monotonic() - started) * 1000),
                )
            raise FetchError("TOO_MANY_REDIRECTS", f"more than {self.max_redirects} redirects")
        finally:
            pool.close()

    def _one(self, pool: httpcore.ConnectionPool, url: str, deadline: float):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise FetchError("TIMEOUT", "the page took too long to answer")
        parts = urlsplit(url)
        host_header = parts.netloc
        timeouts = {
            "connect": min(CONNECT_TIMEOUT_S, remaining),
            "read": remaining,
            "write": min(CONNECT_TIMEOUT_S, remaining),
            "pool": min(CONNECT_TIMEOUT_S, remaining),
        }
        headers = [
            (b"Host", host_header.encode("ascii")),
            (b"User-Agent", USER_AGENT.encode()),
            (b"Accept", b"text/html,application/xhtml+xml,text/plain;q=0.9,text/markdown;q=0.9,*/*;q=0.1"),
            (b"Accept-Language", b"zh-TW,zh;q=0.9,en;q=0.8"),
            (b"Accept-Encoding", b"gzip, deflate"),
        ]
        try:
            with pool.stream("GET", url, headers=headers, extensions={"timeout": timeouts}) as resp:
                status = resp.status
                h = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in resp.headers}
                if status in (301, 302, 303, 307, 308):
                    location = h.get("location")
                    if not location:
                        raise FetchError("HTTP_ERROR", f"redirect {status} without a location", status=status)
                    return location
                if status >= 400:
                    raise FetchError("HTTP_ERROR", f"the site answered {status}", status=status)
                mime, _, params = h.get("content-type", "").partition(";")
                mime = mime.strip().lower() or "text/html"
                if mime not in TEXT_TYPES:
                    raise FetchError("UNSUPPORTED_CONTENT_TYPE", f"{mime} is not a readable page", status=status)
                declared = h.get("content-length", "")
                if declared.isdigit() and int(declared) > self.max_bytes:
                    raise FetchError("TOO_LARGE", "the page is larger than Sai reads at once", status=status)
                raw = bytearray()
                for chunk in resp.iter_stream():
                    raw += chunk
                    if len(raw) > self.max_bytes:
                        raise FetchError("TOO_LARGE", "the page is larger than Sai reads at once", status=status)
                    if time.monotonic() > deadline:
                        raise FetchError("TIMEOUT", "the page took too long to arrive", status=status)
        except FetchError:
            raise
        except httpcore.TimeoutException as exc:
            raise FetchError("TIMEOUT", "the page took too long to answer") from exc
        except httpcore.ConnectError as exc:
            if "certificate" in str(exc).lower() or "ssl" in str(exc).lower():
                raise FetchError("TLS_FAILED", "the site's secure connection could not be verified") from exc
            raise FetchError("CONNECT_FAILED", "could not connect to the site") from exc
        except (httpcore.ProtocolError, httpcore.NetworkError, ssl.SSLError) as exc:
            raise FetchError("CONNECT_FAILED", "the connection to the site failed") from exc

        body = _decode_content(bytes(raw), h.get("content-encoding", ""))
        charset = _charset(params, body)
        return status, mime, charset, body.decode(charset, errors="replace"), len(raw)


def _decode_content(raw: bytes, encoding: str) -> bytes:
    enc = encoding.strip().lower()
    if not enc or enc == "identity":
        return raw
    if enc not in ("gzip", "x-gzip", "deflate"):
        raise FetchError("UNSUPPORTED_ENCODING", f"the page used an unsupported encoding ({enc})")
    wbits = 16 + zlib.MAX_WBITS if "gzip" in enc else zlib.MAX_WBITS
    for bits in (wbits, -zlib.MAX_WBITS):  # some servers send raw deflate
        try:
            d = zlib.decompressobj(bits)
            out = d.decompress(raw, MAX_DECODED_BYTES)
            if d.unconsumed_tail:
                raise FetchError("TOO_LARGE", "the page expands beyond what Sai reads at once")
            return out
        except zlib.error:
            continue
    raise FetchError("CONNECT_FAILED", "the page's compressed body could not be read")


def _charset(params: str, body: bytes) -> str:
    candidates = []
    m = re.search(r"charset\s*=\s*\"?([A-Za-z0-9._:-]+)", params or "", re.I)
    if m:
        candidates.append(m.group(1))
    m = _META_CHARSET.search(body[:4096])
    if m:
        candidates.append(m.group(1).decode("ascii", errors="ignore"))
    for name in candidates:
        try:
            return codecs.lookup(name).name
        except LookupError:
            continue
    return "utf-8"


__all__ = [
    "ALLOWED_PORTS",
    "FetchError",
    "FetchResult",
    "SafeFetcher",
    "check_url",
    "is_public_ip",
    "resolve_public",
]
