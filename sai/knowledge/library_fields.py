"""What the Library shows of a source and its region, read from the source itself."""

from __future__ import annotations

from typing import Any

from sai.knowledge.independence import source_independence_key
from sai.knowledge.ingestion import quality
from sai.knowledge.models import SourceKind
from sai.knowledge.primary_region import RegionIndex


def refs(source_id: str, source: Any) -> list[str]:
    """A stored folder key is never a lookup key (LIB-IDEAL-004)."""
    meta = (getattr(source, "metadata", None) or {}) if source is not None else {}
    return [k for k in dict.fromkeys([source_id, source_independence_key(meta, source_id)]) if k]


def regions_of(index: RegionIndex, source_id: str) -> dict[str, Any]:
    primary = index.primary.get(source_id)
    return {
        "primary_region": {"id": primary, "name": index.names[primary]} if primary else None,
        "also_in": [{"id": d, "name": index.names[d]} for d in index.others.get(source_id, ())],
    }


def quality_of(source: Any, text: str | None = None) -> dict[str, Any] | None:
    """INGEST-CLEAN-001: {low_quality, flags} from intake; None for a source staged before the check. With `text`,
    a flag is checked again, because an older check took lettered points for a broken text."""
    value = ((getattr(source, "metadata", None) or {}) if source is not None else {}).get("text_quality")
    if not isinstance(value, dict):
        return None
    if text and value.get("low_quality"):
        now = quality.text_quality(text)
        return {"low_quality": now["low_quality"], "flags": now["flags"]}
    return value


def kind_of(source: Any) -> str | None:
    if source is None:
        return None
    kind = getattr(source, "source_kind", None)
    return kind.value if isinstance(kind, SourceKind) else (str(kind) if kind else None)


def declared_workspace(source: Any) -> str | None:
    notes = str(getattr(source, "notes", None) or "")
    marker = "requested_destination="
    for part in notes.split(";"):
        part = part.strip()
        if not part.startswith(marker):
            continue
        kind, sep, workspace_id = part[len(marker) :].partition(":")
        if sep and kind == "workspace" and workspace_id:
            return workspace_id
    return None
