"""Attachment intake (RUNTIME-CHAT-003A): scoped handles to immutable,
content-addressed uploads. Parsing, OCR and vision live elsewhere (003B/003C)."""

from sai.attachments.models import LIMITS, AttachmentError, AttachmentLimits, AttachmentRecord
from sai.attachments.service import AttachmentService

__all__ = ["LIMITS", "AttachmentError", "AttachmentLimits", "AttachmentRecord", "AttachmentService"]
