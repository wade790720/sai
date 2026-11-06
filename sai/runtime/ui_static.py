"""Expose only the checkout's built UI, independently of workspace data."""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import re
from urllib.parse import unquote, urlsplit


_API_ROOTS = frozenset({
    "v1", "status", "health", "providers", "events", "outcomes", "conversations",
    "home", "reviews", "proposals", "runs", "context", "world", "cognition",
    "universe", "growth", "knowledge", "attachments", "chat", "memory", "session",
})
_MIME = {
    ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8", ".json": "application/json",
    ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp",
    ".avif": "image/avif", ".ico": "image/x-icon", ".woff": "font/woff",
    ".woff2": "font/woff2", ".ttf": "font/ttf", ".otf": "font/otf",
    ".txt": "text/plain; charset=utf-8", ".map": "application/json",
}
_BAD_ESCAPE = re.compile(r"%(?![0-9a-fA-F]{2})")


@dataclass(frozen=True)
class UiResponse:
    status: int
    content_type: str
    body: bytes


def _error(status: int, message: str) -> UiResponse:
    return UiResponse(status, "application/json; charset=utf-8",
                      json.dumps({"ok": False, "error": message}, ensure_ascii=False).encode("utf-8"))


class UiFiles:
    def __init__(self, root: Path) -> None:
        self._root = root.absolute()

    def respond(self, request_target: str) -> UiResponse | None:
        """None leaves a canonical API path to its existing dispatcher.

        Existing API resource decoding stays with the API dispatcher. Static
        paths decode once and refuse residual escapes before filesystem access.
        """
        try:
            raw = urlsplit(request_target).path
            if raw.startswith("/") and raw.split("/", 2)[1].lower() in _API_ROOTS:
                return None
            if _BAD_ESCAPE.search(raw):
                return _error(400, "invalid_path")
            path = unquote(raw, encoding="utf-8", errors="strict")
        except (ValueError, UnicodeError):
            return _error(400, "invalid_path")
        if (not path.startswith("/") or path.startswith("//")
                or any(ord(c) < 32 for c in path) or "\\" in path
                or any(part in (".", "..") for part in path.split("/"))):
            return _error(400, "invalid_path")
        if path.split("/", 2)[1].lower() in _API_ROOTS:
            return _error(404, "not_found")
        if "%" in path or ":" in path:
            return _error(400, "invalid_path")
        relative = path.lstrip("/")
        if not Path(relative).suffix:
            relative = "index.html"
        try:
            root = self._root.resolve()
            if root != self._root:
                return _error(403, "forbidden_path")
            candidate = (root / relative).resolve()
            if not candidate.is_relative_to(root):
                return _error(403, "forbidden_path")
            if not candidate.is_file():
                if relative == "index.html":
                    return _error(503, "介面尚未 build。請先在 ui 執行 npm run build。")
                return _error(404, "not_found")
            body = candidate.read_bytes()
        except (OSError, RuntimeError, ValueError):
            return _error(404, "not_found")
        return UiResponse(200, _MIME.get(candidate.suffix.lower(), "application/octet-stream"), body)
