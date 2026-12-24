"""Load and classify local text/markdown/HTML/PDF/image sources for ingestion."""

from __future__ import annotations

import hashlib
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sai.knowledge.ingestion.models import IngestionSourceType


class IngestionIntakeError(ValueError):
    def __init__(self, message: str, code: str | None = None) -> None:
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
#: Opens the manifest warning of a PDF with more text than the reader takes; the source page looks for it.
PDF_CUT = "PDF text was cut"
#: Opens the warning that lists the pages without text, 50 at most; the source page names them.
PDF_EMPTY_PAGES = "PDF pages without text: "
RENDER_FAILURES = {"PDF_TIMEOUT": "pdf_render_timeout", "WORKER_FAILED": "pdf_render_failed"}
#: An image is read only through a vision route the person approved for this import.
VISION_CONSENT_REQUIRED = "vision_consent_required"
IMAGE_NO_TEXT = "image_no_text"
#: A scanned page is rendered at the long side vision.max_side_px allows by default; more is scaled down before sending.
PAGE_LONG_SIDE_PX = 1600

#: One image file to its vision snapshot (sai.attachments.extract.Snapshot), over approved routes only.
OcrReader = Callable[[Path], Any]
#: An HTML file is incomplete when its scripts still hold this many characters of text and this share of it all.
UNREAD_CHARS = 500
UNREAD_SHARE = 0.2


@dataclass
class LoadedSource:
    text: str
    images: list[dict[str, str]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    #: PDF only: [start, end) of each page in `text`, page n at index n-1.
    pages: list[list[int]] | None = None
    #: HTML only, 0 when it is a small part of the page's text.
    unread_chars: int = 0
    #: Text a vision model transcribed (image_ocr, MODEL_DERIVED): provider, model, host, usage.
    ocr: dict[str, Any] | None = None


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


def load_source(path: Path, source_type: IngestionSourceType, ocr: OcrReader | None = None) -> LoadedSource:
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
        return _load_pdf(path, ocr)
    if source_type == IngestionSourceType.IMAGE:
        return _load_image(path, ocr)
    return LoadedSource(load_source_text(path))


def _load_image(path: Path, ocr: OcrReader | None) -> LoadedSource:
    """The image's transcribed text is the source (ADR-048); the model's description is kept apart and never cited."""
    from sai.attachments.extract import READY

    _check_file(path)
    if ocr is None:
        raise IngestionIntakeError("圖片要經你同意的圖片服務辨識文字", code=VISION_CONSENT_REQUIRED)
    snap = ocr(path)
    if snap.status != READY:
        code = str(snap.failure_code or "VISION_PROVIDER_ERROR")
        raise IngestionIntakeError(f"圖片沒有讀到（{code}）", code=code.lower())
    if not snap.text.strip():
        raise IngestionIntakeError("圖片裡沒有可辨識的文字", code=IMAGE_NO_TEXT)
    return LoadedSource(snap.text, ocr=ocr_record(snap))


def ocr_record(snap: Any) -> dict[str, Any]:
    v = snap.vision or {}
    attempts = v.get("attempts") or []
    return {
        "representation": "image_ocr",
        "authority": "MODEL_DERIVED",
        "provider": v.get("provider"),
        "model": v.get("model"),
        "egress_host": v.get("egress_host"),
        "prompt_version": v.get("prompt_version"),
        "usage": v.get("usage"),
        "uncertain": v.get("uncertain") or "",
        "description": snap.description[:1000],
        "latency_ms": sum(int(a.get("latency_ms") or 0) for a in attempts if a.get("sent")),
        "egress_hosts": sorted({str(a["egress_host"]) for a in attempts if a.get("sent")}),
    }


def _load_pdf(path: Path, ocr: OcrReader | None = None) -> LoadedSource:
    from sai.attachments.extract import READY, REASONS, extract_pdf

    _check_file(path)
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    snap = extract_pdf(path, sha)
    if snap.failure_code == "SCANNED_NO_TEXT":
        if ocr is None:
            raise IngestionIntakeError("掃描檔，需要 OCR", code=PDF_NO_TEXT_LAYER)
        return _ocr_pdf(path, ocr)
    if snap.status != READY:
        code = str(snap.failure_code or "WORKER_FAILED")
        raise IngestionIntakeError(
            f"{REASONS.get(code, 'the PDF could not be read')}: {path}",
            code=code.lower() if code.startswith("PDF_") else f"pdf_{code.lower()}",
        )
    warnings = []
    if snap.truncated:
        warnings.append(f"{PDF_CUT} at the reader limit ({len(snap.text)} chars)")
    if snap.empty_pages:
        warnings.append(f"{PDF_EMPTY_PAGES}{snap.empty_pages[:50]}")
    text, pages = _join_pages(snap.text, snap.pages)
    return LoadedSource(text, warnings=warnings, pages=pages)


def _ocr_pdf(path: Path, ocr: OcrReader) -> LoadedSource:
    """Each page of a scanned PDF rendered to an image and read by the same OCR as an image source.

    A page with no text keeps its number with an empty range and is named in a warning. A page the route
    could not read, or whose reading the output cap cut, fails the whole document with that code, so the
    next read-images reads it all again; failed and empty pages are never merged.
    """
    from sai.attachments.extract import READY, REASONS, run_pdf_worker

    with tempfile.TemporaryDirectory(prefix="sai-pdf-pages-") as tmp:
        result, _ = run_pdf_worker(path, render=(Path(tmp), PAGE_LONG_SIDE_PX))
        if not result.get("ok"):
            code = str(result.get("code") or "WORKER_FAILED")
            # Own codes, so read-images retries a failed render and never a text PDF whose text read failed.
            reason = RENDER_FAILURES.get(code) or (code.lower() if code.startswith("PDF_") else f"pdf_{code.lower()}")
            raise IngestionIntakeError(
                f"{REASONS.get(code, 'the PDF pages could not be rendered')}: {path}", code=reason
            )
        records: list[dict[str, Any]] = []
        pages: list[dict[str, Any]] = []
        for n, name in enumerate(result["pages"], 1):
            snap = ocr(Path(tmp) / name)
            if snap.status != READY:
                code = str(snap.failure_code or "VISION_PROVIDER_ERROR").lower()
                raise IngestionIntakeError(f"掃描檔第 {n} 頁沒有讀完（{code}）", code=code)
            records.append(ocr_record(snap))
            pages.append(
                {
                    "page": n,
                    "text": snap.text.strip(),
                    **{k: records[-1][k] for k in ("provider", "model", "latency_ms", "usage", "uncertain")},
                }
            )
    texts = [p["text"] for p in pages]
    if not any(texts):
        raise IngestionIntakeError("掃描檔的每一頁都沒有讀到文字", code=IMAGE_NO_TEXT)
    bounds, offset = [], 0
    for t in texts:
        bounds.append([offset, offset + len(t)])
        offset += len(t) + 2
    text, joined = _join_pages("\n\n".join(texts), bounds)
    first = next(r for r, t in zip(records, texts) if t)
    empty = [p["page"] for p in pages if not p["text"]]
    record = {
        **first,
        "pages": pages,
        "description": "",
        "uncertain": "",
        "usage": {"total_tokens": sum(int((r["usage"] or {}).get("total_tokens") or 0) for r in records)},
        "latency_ms": sum(int(r["latency_ms"]) for r in records),
        "egress_hosts": sorted({h for r in records for h in r["egress_hosts"]}),
    }
    return LoadedSource(
        text, pages=joined, ocr=record, warnings=[f"scanned PDF pages without text: {empty[:50]}"] if empty else []
    )


def _join_pages(text: str, bounds: list[list[int]] | None) -> tuple[str, list[list[int]] | None]:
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
