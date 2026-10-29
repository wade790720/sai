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


@dataclass
class LoadedSource:
    text: str
    images: list[dict[str, str]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    #: PDF only: [start, end) of each page in `text`, page n at index n-1.
    pages: Optional[list[list[int]]] = None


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

        # A local file is the whole document: no web-page size cap.
        page = extract_page(load_source_text(path), document=True, max_chars=sys.maxsize)
        if not page.text.strip():
            raise IngestionIntakeError(f"source is empty: {path}", code="source_empty")
        return LoadedSource(page.text, images=page.images)
    if source_type == IngestionSourceType.PDF:
        return _load_pdf(path)
    return LoadedSource(load_source_text(path))


def _load_pdf(path: Path) -> LoadedSource:
    # The attachment reader: same isolated pypdf worker, same scan detection.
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
    return LoadedSource(snap.text, warnings=warnings, pages=snap.pages)
