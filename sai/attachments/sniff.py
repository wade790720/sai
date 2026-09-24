"""What an upload really is — decided from its bytes (RUNTIME-CHAT-003A).

The extension and the browser's MIME type are claims. The content decides
the type; the extension may only (a) choose between txt and md for text,
and (b) cause a rejection when it names a different type than the bytes are
("report.pdf" that is really a PNG) or a type Sai never accepts.

Allowed v0.1: txt, md, pdf, png, jpeg, webp. Everything else — SVG, HTML,
archives, executables, Office formats, other images — is refused. Nothing
here executes, renders or decodes more than it has to.
"""

from __future__ import annotations

import os
import unicodedata
from pathlib import Path
from typing import Optional

from sai.attachments.models import AttachmentError

HEAD_BYTES = 64

_BINARY_SIGNATURES = (
    (b"%PDF-", "pdf"),
    (b"\x89PNG\r\n\x1a\n", "png"),
    (b"\xff\xd8\xff", "jpeg"),
)

#: Recognised, and refused by name (a clearer error than "unsupported").
_REFUSED_SIGNATURES = (
    (b"PK\x03\x04", "archive or Office document"),
    (b"PK\x05\x06", "archive"),
    (b"\x1f\x8b", "gzip archive"),
    (b"7z\xbc\xaf\x27\x1c", "7z archive"),
    (b"Rar!\x1a\x07", "rar archive"),
    (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", "legacy Office document"),
    (b"MZ", "Windows executable"),
    (b"\x7fELF", "executable"),
    (b"\xfe\xed\xfa", "executable"),
    (b"\xcf\xfa\xed\xfe", "executable"),
    (b"GIF8", "GIF image"),
    (b"BM", "BMP image"),
    (b"II*\x00", "TIFF image"),
    (b"MM\x00*", "TIFF image"),
)

_EXTENSION_KIND = {
    ".pdf": "pdf", ".png": "png", ".jpg": "jpeg", ".jpeg": "jpeg", ".webp": "webp",
    ".txt": "txt", ".text": "txt", ".log": "txt", ".md": "md", ".markdown": "md",
}
_FAMILY = {"pdf": "pdf", "png": "image", "jpeg": "image", "webp": "image", "txt": "text", "md": "text"}

_ACTIVE_TEXT_STARTS = ("<svg", "<!doctype html", "<html", "<?xml", "<script", "<head", "<body", "<iframe")


def detect_binary(head: bytes) -> Optional[str]:
    """pdf / png / jpeg / webp from the first bytes, None if none of them.
    Raises for a recognised refused format."""
    for sig, kind in _BINARY_SIGNATURES:
        if head.startswith(sig):
            return kind
    if len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    for sig, what in _REFUSED_SIGNATURES:
        if head.startswith(sig):
            raise AttachmentError(415, "attachment_type_unsupported", f"{what} files are not accepted")
    return None


def extension(display_name: str) -> str:
    return os.path.splitext(display_name)[1].lower()


def check_claim(detected: str, display_name: str) -> str:
    """Reconcile the bytes with the filename. Returns the final kind."""
    ext = extension(display_name)
    if not ext:
        return detected
    claimed = _EXTENSION_KIND.get(ext)
    if claimed is None:
        raise AttachmentError(415, "attachment_type_unsupported", f"{ext} files are not accepted")
    if _FAMILY[claimed] != _FAMILY[detected]:
        raise AttachmentError(415, "attachment_type_mismatch",
                              f"the file is named {ext} but its content is {_FAMILY[detected]}")
    if _FAMILY[detected] == "image" and claimed != detected:
        raise AttachmentError(415, "attachment_type_mismatch",
                              f"the file is named {ext} but its content is {detected}")
    return claimed if _FAMILY[detected] == "text" else detected


def validate_text(path: Path) -> None:
    """Plain text: strict UTF-8, no NUL, almost no control characters, and
    not markup that a browser would treat as active content."""
    raw = path.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    if b"\x00" in raw:
        raise AttachmentError(415, "attachment_type_unsupported", "binary files are not accepted")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise AttachmentError(415, "attachment_type_unsupported",
                              "text files must be UTF-8") from None
    controls = sum(1 for ch in text if unicodedata.category(ch) == "Cc" and ch not in "\t\n\r\f")
    if controls > max(8, len(text) // 100):
        raise AttachmentError(415, "attachment_type_unsupported", "the file does not look like text")
    start = text.lstrip().lower()[:200]
    if start.startswith(_ACTIVE_TEXT_STARTS) or ("<svg" in start and start.startswith("<")):
        raise AttachmentError(415, "attachment_type_unsupported", "HTML, SVG and XML files are not accepted")


def validate_pdf(path: Path, size: int) -> None:
    """Structural sanity only — page parsing is RUNTIME-CHAT-003B's."""
    with path.open("rb") as fh:
        fh.seek(max(0, size - 2048))
        tail = fh.read()
    if b"%%EOF" not in tail:
        raise AttachmentError(400, "attachment_invalid", "the PDF is incomplete or damaged")


def validate_image(path: Path, kind: str, max_pixels: int) -> tuple[int, int]:
    """Dimensions from the header (no full decode), pixel budget, then a
    structural verify. Returns (width, height)."""
    from PIL import Image, UnidentifiedImageError

    fmt = {"png": "PNG", "jpeg": "JPEG", "webp": "WEBP"}[kind]
    try:
        with Image.open(path, formats=[fmt]) as img:
            width, height = img.size
            if width * height > max_pixels:
                raise AttachmentError(413, "attachment_too_large",
                                      f"the image is larger than {max_pixels:,} pixels")
            img.verify()
    except AttachmentError:
        raise
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        raise AttachmentError(400, "attachment_invalid", "the image is damaged or not what it claims") from None
    return width, height


__all__ = ["HEAD_BYTES", "check_claim", "detect_binary", "extension", "validate_image", "validate_pdf",
           "validate_text"]
