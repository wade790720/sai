"""The paths of the files in a collection: labels kept with the bytes, never opened."""

from __future__ import annotations

import posixpath
import unicodedata
from typing import Any
from urllib.parse import unquote, urlsplit

from sai.knowledge.ingestion.stored import CollectionError

MAX_PATH_CHARS = 400
MAX_DEPTH = 16


def clean_path(raw: str) -> str:
    """A relative path inside a collection. Never touches the filesystem:
    it is a label kept with the bytes, so anything path-like that could
    escape (absolute, drive, '..') is refused rather than resolved."""
    text = unicodedata.normalize("NFC", (raw or "").replace("\\", "/")).strip()
    if any(unicodedata.category(ch)[0] == "C" for ch in text):
        raise CollectionError(400, "invalid_path", "the path contains control characters")
    # Strip before the checks: " .." would pass them and then come out as "..".
    parts = [p for p in (s.strip() for s in text.split("/")) if p not in ("", ".")]
    if (
        not parts
        or text.startswith("/")
        or ":" in parts[0]
        or ".." in parts
        or len(parts) > MAX_DEPTH
        or len(text) > MAX_PATH_CHARS
    ):
        raise CollectionError(400, "invalid_path", "not a relative path inside the collection")
    return "/".join(parts)


def _ext(path: str) -> str:
    return posixpath.splitext(path)[1].lower()


def _folder(path: str) -> str:
    return path.split("/", 1)[0] if "/" in path else ""


def identity_key(uploaded_path: str) -> str:
    """LIB-IDEAL-002: a source's identity across re-imports, as a prior-copies key.

    lower(), not casefold(): Windows (the Owner's system) folds case per character, so
    Report.pdf and report.pdf are one file, but Strasse.pdf and Straße.pdf are two;
    casefold() would merge them.
    """
    return f"path:{uploaded_path.lower()}"


def _identity_path(collection_id: str, uploaded: str, entry: dict[str, Any] | None) -> str:
    """A loose file (no folder, not from a zip) in a `loose_is_new` collection is its own
    original: its identity is scoped to its collection, so a later file with the same bare
    name is a new original, not a revision. A folder or zip path keeps LIB-IDEAL-002."""
    return f"{collection_id}/{uploaded}" if (entry or {}).get("loose") else uploaded


def _resolve(html_path: str, src: str) -> str | None:
    parts = urlsplit(src)
    if parts.scheme or parts.netloc or not parts.path:
        return None
    joined = posixpath.normpath(posixpath.join(posixpath.dirname(html_path), unquote(parts.path)))
    try:
        return clean_path(joined)
    except CollectionError:
        return None


def _layout(state: dict[str, Any]) -> tuple[dict[str, dict[str, Any]], str]:
    """The files under their shown paths, and the shared folder that was cut from them ("" when none was)."""
    files = _strip_common_root(state["files"])
    first: dict[str, Any] = next(iter(files.values()), {})
    return files, str(first.get("original_path") or "").split("/", 1)[0]


def _strip_common_root(files: dict[str, Any]) -> dict[str, Any]:
    heads = {p.split("/", 1)[0] for p in files}
    if len(heads) == 1 and all("/" in p for p in files):
        return {p.split("/", 1)[1]: e | {"original_path": p} for p, e in files.items()}
    return dict(files)
