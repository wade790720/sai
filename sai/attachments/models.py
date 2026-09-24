"""Attachment records, limits and errors (RUNTIME-CHAT-003A).

    raw blob (bytes, content-addressed)  !=  attachment (a user's handle to it)
    != source snapshot (003B/003C)       !=  derived representation  != Knowledge

An attachment is a scoped, unguessable handle to an immutable blob. Two
uploads of the same bytes are two attachments over one blob.
"""

from __future__ import annotations

import re
import secrets
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

MB = 1024 * 1024


@dataclass(frozen=True)
class AttachmentLimits:
    max_per_message: int = 4
    image_bytes: int = 10 * MB
    pdf_bytes: int = 20 * MB
    text_bytes: int = 2 * MB
    message_total_bytes: int = 40 * MB
    image_pixels: int = 40_000_000
    #: The largest single upload of any type — the declared-length gate
    #: before a single byte is read.
    upload_bytes: int = 20 * MB
    upload_deadline_s: float = 60.0
    concurrent_uploads: int = 4
    #: Lifecycle baseline (see lifecycle.py): unreferenced / referenced age,
    #: and the budget for unique blob bytes.
    unreferenced_ttl_s: int = 24 * 3600
    referenced_ttl_s: int = 30 * 24 * 3600
    blob_budget_bytes: int = 500 * MB
    temp_ttl_s: int = 3600
    #: RUNTIME-CHAT-003B extraction. The snapshot cap (what is kept of a
    #: document) is not the prompt budget (what one turn may show a model).
    pdf_max_pages: int = 200
    extract_max_chars: int = 200_000
    pdf_timeout_s: float = 30.0
    pdf_worker_memory_bytes: int = 768 * MB
    pdf_workers: int = 2
    #: A snapshot outlives its blob this long, so a cognition job queued or
    #: retried after the blob expired still sees exactly what was read.
    #: ponytail: bounded grace, not reference counting — 003E pins what Knowledge cites.
    snapshot_grace_s: int = 7 * 24 * 3600


LIMITS = AttachmentLimits()

#: kind -> (MIME, family). Family groups what may stand for what: a .md
#: file and a .txt file are both text; a .pdf is only ever a PDF.
KINDS: dict[str, tuple[str, str]] = {
    "txt": ("text/plain", "text"),
    "md": ("text/markdown", "text"),
    "pdf": ("application/pdf", "pdf"),
    "png": ("image/png", "image"),
    "jpeg": ("image/jpeg", "image"),
    "webp": ("image/webp", "image"),
}


def byte_limit(kind: str, limits: AttachmentLimits = LIMITS) -> int:
    family = KINDS[kind][1]
    return {"text": limits.text_bytes, "pdf": limits.pdf_bytes, "image": limits.image_bytes}[family]


# states
UPLOADED = "UPLOADED"  # stored, not yet used by any message
REFERENCED = "REFERENCED"  # attached to at least one message
REMOVED = "REMOVED"  # the person removed it
EXPIRED = "EXPIRED"  # lifecycle reclaimed it
LIVE = frozenset({UPLOADED, REFERENCED})

_ID = re.compile(r"^att_[A-Za-z0-9_-]{24}$")


def new_attachment_id() -> str:
    """Unguessable, and deliberately NOT derived from the content hash: two
    people (or two scopes) uploading the same file must not be able to name
    each other's attachment."""
    return "att_" + secrets.token_urlsafe(18)


def valid_attachment_id(value: Any) -> bool:
    return isinstance(value, str) and bool(_ID.match(value))


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def parse_iso(value: Optional[str]) -> float:
    return datetime.fromisoformat(value).timestamp() if value else 0.0


@dataclass
class AttachmentRecord:
    attachment_id: str
    workspace_id: str
    sha256: str
    size: int
    kind: str
    mime: str
    original_filename: str
    display_name: str
    uploaded_at: str
    state: str = UPLOADED
    referenced_at: Optional[str] = None
    thread_ids: list[str] = field(default_factory=list)
    #: Durable reasons this attachment must outlive its TTL (003E: a Knowledge
    #: item traced to it). Lifecycle never reclaims a pinned attachment.
    pins: list[str] = field(default_factory=list)
    width: Optional[int] = None
    height: Optional[int] = None
    ended_at: Optional[str] = None

    def to_row(self) -> dict[str, Any]:
        return asdict(self)

    @staticmethod
    def from_row(row: dict[str, Any]) -> "AttachmentRecord":
        known = {k: row[k] for k in AttachmentRecord.__dataclass_fields__ if k in row}
        return AttachmentRecord(**known)

    def summary(self) -> dict[str, Any]:
        """What leaves the process: no hash-derived path, no disk location."""
        out = {
            "attachment_id": self.attachment_id,
            "display_name": self.display_name,
            "kind": self.kind,
            "mime": self.mime,
            "size": self.size,
            "state": self.state,
            "uploaded_at": self.uploaded_at,
        }
        if self.width and self.height:
            out["width"], out["height"] = self.width, self.height
        return out


class AttachmentError(Exception):
    """An attachment operation that will not happen. `code` is stable; the
    message never contains file content or a disk path."""

    def __init__(self, status: int, code: str, message: str, **extra: Any) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.extra = extra

    def payload(self) -> dict[str, Any]:
        return {"ok": False, "error": self.code, "message": self.message, **self.extra}


__all__ = [
    "AttachmentError",
    "AttachmentLimits",
    "AttachmentRecord",
    "EXPIRED",
    "KINDS",
    "LIMITS",
    "LIVE",
    "REFERENCED",
    "REMOVED",
    "UPLOADED",
    "byte_limit",
    "new_attachment_id",
    "now_iso",
    "parse_iso",
    "valid_attachment_id",
]
