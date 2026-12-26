"""What of a source's location may leave the runtime (SEC-SOURCE-PATH-001).

Inside Sai a local Knowledge source keeps its exact path (Source.uri, stored
messages). That is provenance. Outside, over HTTP, a location is either a
real web link a browser may open, or nothing: `url` is http(s) with a host,
else None. An allowlist, not a denylist, so every local form, Windows,
POSIX, UNC, file:, percent-encoded, relative, ~, and every other scheme
(javascript:, data:, smb:…) falls out the same way.

`outward()` is applied once, at the HTTP serialization boundary, so records
written before this existed (a citation stored with a path) are safe too.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import unquote, urlsplit

#: Keys whose value is a location a client may open. Only these are touched:
#: text a person wrote (a message, a snippet, a quote) is never rewritten.
URL_KEYS = frozenset({"url", "uri", "final_url", "source_url", "href", "link"})

_HOST = re.compile(r"^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.?)+$|^\[[0-9a-f:.]+\]$", re.IGNORECASE)
_PATH_LIKE = re.compile(r"^(?:[a-z]:[\\/]|\\\\|//|/|~[\\/]|file:)", re.IGNORECASE)


def safe_url(value: Any) -> str | None:
    """The value if it is an http(s) URL with a real host, else None."""
    if not isinstance(value, str):
        return None
    v = value.strip()
    if not v or "\\" in v or any(ch.isspace() for ch in v):
        return None
    try:
        parts = urlsplit(v)
        host = parts.hostname or ""
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https") or not host or not _HOST.match(host):
        return None
    return v


def safe_title(value: Any) -> str:
    """A display name. A path-like title (a file name that arrived with its
    folders) keeps only its last segment; ordinary titles are unchanged."""
    text = str(value or "").strip()
    if not _PATH_LIKE.match(text):
        return text
    if text.lower().startswith("file:"):
        text = unquote(urlsplit(text).path)
    return re.split(r"[\\/]", text.rstrip("\\/"))[-1] or text


def outward(payload: Any) -> Any:
    """A copy of `payload` with every non-web value under a URL key set to None."""
    if isinstance(payload, dict):
        return {k: (safe_url(v) if k in URL_KEYS and isinstance(v, str) else outward(v)) for k, v in payload.items()}
    if isinstance(payload, list):
        return [outward(v) for v in payload]
    return payload


__all__ = ["URL_KEYS", "outward", "safe_title", "safe_url"]
