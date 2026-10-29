"""LIB-IDEAL-004: one document is one independent source.

The one helper that says which independence group a Source belongs to. Domain
formation, growth, evidence counts and chat citations all read it.

A document's key is its document root (LIB-IDEAL-002): the first version's
source id. Every version, restore and same-bytes copy of a document shares it.
A connector source (a YouTube video) keeps `provider:external_id`.
"""

from __future__ import annotations

from typing import Any, Optional

#: INTAKE-COLLECTION-001 stored `collection:<id>:<folder>`. That merged every
#: document in one folder; LIB-IDEAL-004 reads such a key as the document root.
_FOLDER_KEY_PREFIX = "collection:"


def is_folder_key(key: Any) -> bool:
    return str(key or "").startswith(_FOLDER_KEY_PREFIX)


def document_root(metadata: Optional[dict[str, Any]], source_id: Optional[str]) -> Optional[str]:
    """The first version of the document, from the Source's own metadata.

    shortcut: a same-bytes copy of a later version resolves to that version, not to
    version 1; KnowledgeLibrary.document_root() follows the chain when a caller has it.
    """
    meta = metadata or {}
    root = str(meta.get("lineage") or meta.get("same_bytes_as") or source_id or "").strip()
    return root or None


def source_independence_key(
    metadata: Optional[dict[str, Any]], source_id: Optional[str], *, root: Optional[str] = None
) -> Optional[str]:
    """The stored key, else the connector's external_ref, else the document root.

    A stored folder key is read as the document root, never as a group.
    """
    meta = metadata or {}
    stored = str(meta.get("independence_key") or "").strip()
    if stored and not is_folder_key(stored):
        return stored
    envelope = meta.get("source_envelope")
    ref = str(envelope.get("external_ref") or "").strip() if isinstance(envelope, dict) else ""
    return ref or root or document_root(meta, source_id)


__all__ = ["document_root", "is_folder_key", "source_independence_key"]
