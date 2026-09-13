"""Load and classify local text/markdown sources for ingestion."""

from __future__ import annotations

from pathlib import Path

from sai.knowledge.ingestion.models import IngestionSourceType


class IngestionIntakeError(ValueError):
    """Raised when a source cannot be accepted for intake."""


SUPPORTED_EXTENSIONS = {
    ".txt": IngestionSourceType.TEXT,
    ".md": IngestionSourceType.MARKDOWN,
    ".markdown": IngestionSourceType.MARKDOWN,
}


def resolve_source_type(
    path: Path,
    explicit: IngestionSourceType | None = None,
) -> IngestionSourceType:
    if explicit is not None:
        return explicit
    ext = path.suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise IngestionIntakeError(
            f"unsupported source extension '{ext}' — K-003A supports only .txt / .md"
        )
    return SUPPORTED_EXTENSIONS[ext]


def load_source_text(path: Path) -> str:
    if not path.exists():
        raise IngestionIntakeError(f"source not found: {path}")
    if not path.is_file():
        raise IngestionIntakeError(f"source is not a file: {path}")
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise IngestionIntakeError(f"source is not UTF-8 text: {path}") from exc
    if not text.strip():
        raise IngestionIntakeError(f"source is empty: {path}")
    return text
