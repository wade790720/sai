"""Load and classify local text/markdown/HTML/PDF sources for ingestion."""

from __future__ import annotations

import hashlib
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from sai.knowledge.ingestion.models import IngestionSourceType


class IngestionIntakeError(ValueError):
    """Raised when a source cannot be accepted for intake."""

    def __init__(self, message: str, code: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code


SUPPORTED_EXTENSIONS = {
    ".txt": IngestionSourceType.TEXT,
    ".md": IngestionSourceType.MARKDOWN,
    ".markdown": IngestionSourceType.MARKDOWN,
    ".html": IngestionSourceType.HTML,
    ".htm": IngestionSourceType.HTML,
    ".pdf": IngestionSourceType.PDF,
}

PDF_NO_TEXT_LAYER = "pdf_no_text_layer"
#: An HTML file is incomplete when its scripts still hold this many characters of text and this share of it all.
UNREAD_CHARS = 500
UNREAD_SHARE = 0.2


@dataclass
class LoadedSource:
    text: str
    images: list[dict[str, str]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    #: PDF only: [start, end) of each page in `text`, page n at index n-1.
    pages: Optional[list[list[int]]] = None
    #: HTML only: characters of text left in the page's scripts, 0 when that is a small part.
    unread_chars: int = 0


def resolve_source_type(
    path: Path,
    explicit: IngestionSourceType | None = None,
) -> IngestionSourceType:
    if explicit is not None:
        return explicit
    ext = path.suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise IngestionIntakeError(
            f"unsupported source extension '{ext}' — K-003A supports only .txt / .md / .html / .pdf",
            code="unsupported_type",
        )
    return SUPPORTED_EXTENSIONS[ext]


def _check_file(path: Path) -> None:
    if not path.exists():
        raise IngestionIntakeError(f"source not found: {path}")
    if not path.is_file():
        raise IngestionIntakeError(f"source is not a file: {path}")


def load_source_text(path: Path) -> str:
    _check_file(path)
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise IngestionIntakeError(f"source is not UTF-8 text: {path}", code="encoding_unsupported") from exc
    if not text.strip():
        raise IngestionIntakeError(f"source is empty: {path}", code="source_empty")
    return text


def load_source(path: Path, source_type: IngestionSourceType) -> LoadedSource:
    if source_type == IngestionSourceType.HTML:
        from sai.connectors.web.extract import extract_page

        page = extract_page(load_source_text(path), document=True, max_chars=sys.maxsize)
        if not page.text.strip():
            raise IngestionIntakeError(f"source is empty: {path}", code="source_empty")
        unread = page.unread_chars
        if unread < max(UNREAD_CHARS, UNREAD_SHARE * (len(page.text) + unread)):
            return LoadedSource(page.text, images=page.images)
        return LoadedSource(page.text, images=page.images, unread_chars=unread,
                            warnings=[f"about {unread} characters of text stay in the page's scripts"])
    if source_type == IngestionSourceType.PDF:
        return _load_pdf(path)
    return LoadedSource(load_source_text(path))


def _load_pdf(path: Path) -> LoadedSource:
    from sai.attachments.extract import READY, REASONS, extract_pdf

    _check_file(path)
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    snap = extract_pdf(path, sha)
    if snap.failure_code == "SCANNED_NO_TEXT":
        raise IngestionIntakeError("掃描檔，需要 OCR", code=PDF_NO_TEXT_LAYER)
    if snap.status != READY:
        code = str(snap.failure_code or "WORKER_FAILED")
        raise IngestionIntakeError(
            f"{REASONS.get(code, 'the PDF could not be read')}: {path}",
            code=code.lower() if code.startswith("PDF_") else f"pdf_{code.lower()}",
        )
    warnings = []
    if snap.truncated:
        warnings.append(f"PDF text was cut at the reader limit ({len(snap.text)} chars)")
    if snap.empty_pages:
        warnings.append(f"PDF pages without text: {snap.empty_pages[:50]}")
    text, pages = _join_pages(snap.text, snap.pages)
    return LoadedSource(text, warnings=warnings, pages=pages)


def _join_pages(text: str, bounds: Optional[list[list[int]]]) -> tuple[str, Optional[list[list[int]]]]:
    """The reader's pages joined again without the blank ones (LIB-IDEAL-002).

    A blank, figure-only or scanned page in the middle left four newlines that
    normalization collapses, which moved every later offset. Skipping it keeps each
    other page's [start, end) exact; a skipped page gets an empty range and holds no
    segment.
    """
    if not bounds:
        return text, bounds
    parts: list[str] = []
    out: list[list[int]] = []
    offset = 0
    for start, end in bounds:
        page = text[start:end].replace("\u0000", "")
        if not page:
            out.append([offset, offset])
            continue
        if parts:
            offset += 2
        out.append([offset, offset + len(page)])
        parts.append(page)
        offset += len(page)
    return "\n\n".join(parts), out
