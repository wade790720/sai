"""On-disk copies of fetched external material, and a ledger that recognizes re-imports.

The K-003A pipeline reads from a path, and LIVING-001 keeps
`SourceEnvelope.to_ingestion_request()` from writing a temp file, so the
connector writes the text by external id where a person can open it.

Re-import detection reads a sidecar ledger, not K-003's staging artifacts.
K-003 may change that file shape, and the failure would be silent: every
import would look like a first import. A lost sidecar only costs the
"unchanged" answer.

An item may have variants (LIVING-002C-LIVE-004). One YouTube video can have
a transcript the person typed, one from YouTube's panel and one a model
wrote, and keying on the external id alone let each import overwrite the
last. The variant names the transcript, and the content hash in the filename
names its version:

    youtube/<video_id>/<variant>.<hash>.md     the artifact, immutable
    youtube/<video_id>/<variant>.import.json   the latest import of that variant

Callers with one text per item pass no variant and keep the flat layout.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any, Optional

from sai.paths import get_sai_root

#: Hex characters of the content hash in an artifact filename.
HASH_PREFIX_CHARS = 12


def connector_cache_dir(provider: str) -> Path:
    return get_sai_root() / "data" / "connectors" / str(provider).lower()


def variant_key(*parts: Optional[str]) -> str:
    """Build a variant name from the parts that make a transcript distinct,
    typically (method, model).

    The content hash is not a part: a variant is a lineage, and each version
    of it is a separate artifact.
    """
    pieces = [_safe(p) for p in parts if p and str(p).strip()]
    return ".".join(pieces) or "default"


class ConnectorCache:
    """Materialized source text plus a per-item, per-variant import ledger."""

    def __init__(self, provider: str, *, cache_dir: Optional[Path] = None) -> None:
        self.provider = str(provider).upper()
        self.dir = Path(cache_dir) if cache_dir else connector_cache_dir(provider)

    def item_dir(self, external_id: str, *, variant: Optional[str] = None) -> Path:
        return self.dir / _safe(external_id) if variant else self.dir

    def content_path(
        self,
        external_id: str,
        *,
        variant: Optional[str] = None,
        content_hash: Optional[str] = None,
    ) -> Path:
        if not variant:
            return self.dir / f"{_safe(external_id)}.md"
        stem = _safe(variant)
        if content_hash:
            stem = f"{stem}.{_safe(content_hash)[:HASH_PREFIX_CHARS]}"
        return self.item_dir(external_id, variant=variant) / f"{stem}.md"

    def ledger_path(self, external_id: str, *, variant: Optional[str] = None) -> Path:
        if not variant:
            return self.dir / f"{_safe(external_id)}.import.json"
        return self.item_dir(external_id, variant=variant) / f"{_safe(variant)}.import.json"

    def list_variants(self, external_id: str) -> list[str]:
        folder = self.dir / _safe(external_id)
        if not folder.is_dir():
            return []
        return sorted(p.name[: -len(".import.json")] for p in folder.glob("*.import.json"))

    def write(
        self,
        external_id: str,
        text: str,
        *,
        variant: Optional[str] = None,
        content_hash: Optional[str] = None,
    ) -> Path:
        """Write UTF-8 with no BOM and LF newlines, so the same source gives
        the same bytes on every platform.

        A file that already holds this text is left untouched.
        """
        path = self.content_path(external_id, variant=variant, content_hash=content_hash)
        body = text or ""
        if path.is_file():
            try:
                if path.read_text(encoding="utf-8") == body:
                    return path
            except OSError:
                pass
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8", newline="\n")
        return path

    def previous(
        self, external_id: Optional[str], *, variant: Optional[str] = None
    ) -> Optional[dict[str, Any]]:
        """The last import of this variant, not of this item.

        Transcripts of different variants are different artifacts and are
        never compared.
        """
        if not external_id:
            return None
        record = _read_json(self.ledger_path(external_id, variant=variant))
        if record is not None or not variant:
            return record
        # Items cached before variants existed use the flat layout. Read that
        # ledger only when it names this variant, so an older transcript is
        # recognized instead of staged again.
        legacy = _read_json(self.ledger_path(external_id))
        if legacy and _safe(str(legacy.get("variant") or legacy.get("transcript_method") or "")) in variant:
            return legacy
        return None

    def record(
        self, external_id: str, entry: dict[str, Any], *, variant: Optional[str] = None
    ) -> Path:
        path = self.ledger_path(external_id, variant=variant)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"provider": self.provider, "external_id": external_id}
        if variant:
            payload["variant"] = variant
        payload.update(entry)
        path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        return path


def _read_json(path: Path) -> Optional[dict[str, Any]]:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as exc:  # a cache entry that cannot be read is a miss
        logging.getLogger(__name__).warning("cache entry %s not read (%s)", path, type(exc).__name__)
        return None
    return data if isinstance(data, dict) else None


def _safe(value: Optional[str]) -> str:
    """Turn a provider-controlled string into a filename that cannot carry a path."""
    raw = str(value or "").strip()
    if not raw:
        raise ValueError("cache key must not be empty")
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", raw)
    return cleaned.strip("._") or "unnamed"
