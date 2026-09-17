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
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from sai.paths import get_sai_root


def connector_cache_dir(provider: str) -> Path:
    return get_sai_root() / "data" / "connectors" / str(provider).lower()


class ConnectorCache:
    """Materialized source text plus a small per-item import ledger."""

    def __init__(self, provider: str, *, cache_dir: Optional[Path] = None) -> None:
        self.provider = str(provider).upper()
        self.dir = Path(cache_dir) if cache_dir else connector_cache_dir(provider)

    # -- paths --------------------------------------------------------------

    def content_path(self, external_id: str) -> Path:
        return self.dir / f"{_safe(external_id)}.md"

    def ledger_path(self, external_id: str) -> Path:
        return self.dir / f"{_safe(external_id)}.import.json"

    # -- content ------------------------------------------------------------

    def write(self, external_id: str, text: str) -> Path:
        """UTF-8, no BOM, LF.

        Newlines are pinned rather than left to the platform so the same
        source produces the same bytes everywhere. A file whose bytes depend
        on which machine wrote it cannot be compared or hashed later — and
        the mojibake reported against the Notion connector turned out to be a
        console reading UTF-8 as ANSI, which is exactly why this contract is
        stated instead of assumed.
        """
        self.dir.mkdir(parents=True, exist_ok=True)
        path = self.content_path(external_id)
        path.write_text(text or "", encoding="utf-8", newline="\n")
        return path

    # -- ledger -------------------------------------------------------------

    def previous(self, external_id: Optional[str]) -> Optional[dict[str, Any]]:
        if not external_id:
            return None
        path = self.ledger_path(external_id)
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001 — a corrupt sidecar is not an import failure
            return None
        return data if isinstance(data, dict) else None

    def record(self, external_id: str, entry: dict[str, Any]) -> Path:
        self.dir.mkdir(parents=True, exist_ok=True)
        path = self.ledger_path(external_id)
        path.write_text(
            json.dumps(
                {"provider": self.provider, "external_id": external_id, **entry},
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
            newline="\n",
        )
        return path


def _safe(external_id: str) -> str:
    """An external id becomes a filename, so it may not carry a path.

    A provider id is normally a uuid or an 11-character video id, but this is
    the one place a provider-controlled string reaches the filesystem, and
    that is worth closing rather than trusting.
    """
    raw = str(external_id or "").strip()
    if not raw:
        raise ValueError("external_id must not be empty")
    cleaned = "".join(c if (c.isalnum() or c in "._-") else "_" for c in raw)
    return cleaned.strip("._") or "unnamed"
