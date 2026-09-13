"""Deterministic text normalization for knowledge ingestion (no AI)."""

from __future__ import annotations

import hashlib
import re
import unicodedata

from sai.knowledge.ingestion.models import NORMALIZATION_VERSION

# Collapse 3+ blank lines to 2 (preserve paragraph separation).
_MULTI_BLANK = re.compile(r"\n{3,}")


def normalize_text(raw: str) -> str:
    """Normalize source text faithfully — no rewrite / summarize / translate."""
    text = unicodedata.normalize("NFC", raw)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\u0000", "")
    # Strip trailing spaces on each line; keep leading indentation.
    lines = [line.rstrip() for line in text.split("\n")]
    text = "\n".join(lines)
    text = _MULTI_BLANK.sub("\n\n", text)
    return text.strip() + ("\n" if text.strip() else "")


def content_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def normalization_meta() -> dict[str, str]:
    return {"normalization_version": NORMALIZATION_VERSION}
