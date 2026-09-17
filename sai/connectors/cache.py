"""Where fetched external material lands, and how a re-import is recognised.

Both the Notion and YouTube adapters need the same three things: a stable
on-disk copy of what was actually fetched, a way to tell a re-import from a
first import, and a way to say "nothing changed" without staging a second
copy. This is that, once.

WHY A FILE AT ALL
-----------------
The K-003A pipeline reads from a path, and LIVING-001 refused to have
`SourceEnvelope.to_ingestion_request()` write a temp file behind the caller's
back. So the connector writes it — deterministically, by external id, where a
person can open it and see exactly what Sai read.

WHY A SIDECAR RATHER THAN THE PIPELINE'S MANIFESTS
--------------------------------------------------
Re-import detection could scan K-003's staging artifacts for the envelope
metadata. It would also couple this to a file shape K-003 is free to change,
and the failure mode of that coupling is silent: every import quietly starts
looking like a first import again. Losing a sidecar is harmless by
comparison — it costs the "unchanged" answer, and lineage still lives in the
envelope's external_id.

ONE SOURCE, SEVERAL TRANSCRIPTS (LIVING-002C-LIVE-004)
------------------------------------------------------
A Notion page has one text. A YouTube video does not: the same interview can
have a transcript the person typed, one from YouTube's panel, and one a model
wrote down, and all three are legitimate artifacts of the same source. Keying
the cache on the external id alone meant the newest import silently destroyed
the previous one — a model-derived transcript overwriting a human-supplied
file, with no way to see what had been there.

So an item may have VARIANTS. The external id still identifies the source and
the lineage; the variant identifies which transcript, and the content hash in
the filename identifies which version of it:

    youtube/<video_id>/<variant>.<hash>.md     the artifact — immutable
    youtube/<video_id>/<variant>.import.json   the latest import of that variant

Callers with only one text per item (Notion, NotebookLM) pass no variant and
keep the original flat layout, so nothing about them changed.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Optional

from sai.paths import get_sai_root

#: How much of the content hash goes in an artifact filename. Twelve hex
#: characters is far beyond collision risk for one video's transcripts and
#: short enough that the filename is still readable.
HASH_PREFIX_CHARS = 12


def connector_cache_dir(provider: str) -> Path:
    return get_sai_root() / "data" / "connectors" / str(provider).lower()


def variant_key(*parts: Optional[str]) -> str:
    """Build a variant name from the things that make a transcript distinct.

    Typically (method, model). The hash is NOT part of this: the variant is a
    lineage — "the Gemini 3.8 transcript of this video" — and its successive
    versions are separate artifacts within it.
    """
    pieces = [_safe(p) for p in parts if p and str(p).strip()]
    return ".".join(pieces) or "default"


class ConnectorCache:
    """Materialized source text plus a per-item, per-variant import ledger."""

    def __init__(self, provider: str, *, cache_dir: Optional[Path] = None) -> None:
        self.provider = str(provider).upper()
        self.dir = Path(cache_dir) if cache_dir else connector_cache_dir(provider)

    # -- paths --------------------------------------------------------------

    def item_dir(self, external_id: str, *, variant: Optional[str] = None) -> Path:
        """Flat for single-text items, a folder for ones with variants."""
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
        """Every variant recorded for this item. Used to show a person what
        they already have rather than to choose between them."""
        folder = self.dir / _safe(external_id)
        if not folder.is_dir():
            return []
        return sorted(p.name[: -len(".import.json")] for p in folder.glob("*.import.json"))

    # -- content ------------------------------------------------------------

    def write(
        self,
        external_id: str,
        text: str,
        *,
        variant: Optional[str] = None,
        content_hash: Optional[str] = None,
    ) -> Path:
        """UTF-8, no BOM, LF.

        Newlines are pinned rather than left to the platform so the same
        source produces the same bytes everywhere. A file whose bytes depend
        on which machine wrote it cannot be compared or hashed later — and
        the mojibake reported against the Notion connector turned out to be a
        console reading UTF-8 as ANSI, which is exactly why this contract is
        stated instead of assumed.

        An artifact whose content is already on disk is left untouched, so a
        re-import of identical text does not even restamp the file.
        """
        path = self.content_path(external_id, variant=variant, content_hash=content_hash)
        body = text or ""
        if path.is_file():
            try:
                if path.read_text(encoding="utf-8") == body:
                    return path
            except OSError:  # noqa: BLE001 — unreadable means rewrite it
                pass
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8", newline="\n")
        return path

    # -- ledger -------------------------------------------------------------

    def previous(
        self, external_id: Optional[str], *, variant: Optional[str] = None
    ) -> Optional[dict[str, Any]]:
        """The last import of THIS variant, not of this item.

        A model-derived transcript must not be compared against a
        human-supplied one: they are different artifacts, and calling the
        second "unchanged" or "changed" relative to the first is a category
        error either way.
        """
        if not external_id:
            return None
        record = _read_json(self.ledger_path(external_id, variant=variant))
        if record is not None or not variant:
            return record
        # Compatibility: items cached before variants existed live in the flat
        # layout. Read that only when it describes this same variant, so an
        # older transcript is recognised instead of re-staged as new.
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
    except Exception:  # noqa: BLE001 — a corrupt sidecar is not an import failure
        return None
    return data if isinstance(data, dict) else None


def _safe(value: Optional[str]) -> str:
    """A provider-controlled string becomes a filename, so it may not carry a
    path. This is the one place such a string reaches the filesystem, and that
    is worth closing rather than trusting."""
    raw = str(value or "").strip()
    if not raw:
        raise ValueError("cache key must not be empty")
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", raw)
    return cleaned.strip("._") or "unnamed"
