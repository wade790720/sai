"""LIB-IDEAL-004: one document is one independent source.

The one helper that says which independence group a Source belongs to. Domain
formation, growth, evidence counts and chat citations all read it.

A document's key is its document root (LIB-IDEAL-002): the first version's
source id. Every version, restore and same-bytes copy of a document shares it.
A connector source (a YouTube video) keeps `provider:external_id`.
"""

from __future__ import annotations

from typing import Any, Callable, Iterable, Optional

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


_SOURCE_PREFIX = "source.ingest."


class KeyResolver:
    """Reads stored keys (domain signals and groups, candidate source_refs) as document keys.

    A known source id resolves to its document key, so two versions count once. A folder
    key resolves through the source the row names (a candidate's run_id), else to the one
    document root every known source with that folder key shares. Otherwise a key stays
    itself: one source of its own, never merged with another key.
    """

    def __init__(self, sources: Iterable[Any] = (), *, find: Optional[Callable[[str], Any]] = None) -> None:
        self._find = find
        self._keys: dict[str, Optional[str]] = {}
        roots: dict[str, set[str]] = {}
        for source in sources:
            sid = str(getattr(source, "id", "") or "")
            meta = getattr(source, "metadata", None) or {}
            if not sid or not isinstance(meta, dict):
                continue
            self._keys[sid] = source_independence_key(meta, sid)
            if is_folder_key(meta.get("independence_key")):
                roots.setdefault(str(meta["independence_key"]), set()).add(str(self._keys[sid]))
        self._folder = {key: next(iter(found)) for key, found in roots.items() if len(found) == 1}

    def source_key(self, source_id: Optional[str]) -> Optional[str]:
        if not source_id:
            return None
        if source_id not in self._keys and self._find is not None:
            source = self._find(source_id)
            meta = getattr(source, "metadata", None) if source is not None else None
            self._keys[source_id] = source_independence_key(meta, source_id) if isinstance(meta, dict) else None
        return self._keys.get(source_id)

    def key(self, key: Any, *, source_id: Optional[str] = None) -> str:
        key = str(key or "").strip()
        if not is_folder_key(key):
            # A known source id (a chat citation of v2) is that source's document key.
            return (self.source_key(key) if key.startswith(_SOURCE_PREFIX) else None) or key
        return self.source_key(source_id) or self._folder.get(key) or key

    def keys(self, keys: Iterable[Any], *, source_id: Optional[str] = None) -> list[str]:
        """Distinct resolved keys, in first-seen order."""
        return [k for k in dict.fromkeys(self.key(k, source_id=source_id) for k in keys or []) if k]

    def candidate_refs(self, candidate: Any) -> list[str]:
        """A candidate's source refs and provenance refs; a folder ref resolves through its own run."""
        refs = list(getattr(candidate, "source_refs", None) or [])
        provenance = getattr(candidate, "provenance", None) or {}
        refs += list(provenance.get("source_refs") or [])
        if provenance.get("source_ref"):
            refs.append(provenance["source_ref"])
        run_id = getattr(candidate, "run_id", None) or provenance.get("run_id")
        sid = f"{_SOURCE_PREFIX}{run_id}" if run_id else None
        return self.keys(refs, source_id=sid)


__all__ = ["KeyResolver", "document_root", "is_folder_key", "source_independence_key"]
