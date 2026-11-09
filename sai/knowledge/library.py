"""Workspace library shelves (KNOWLEDGE-LIBRARY-001).

One current shelf per source, always domain → topic → source. The shelf file
is append-only. The latest row wins, except a `by: owner` row stays current
no matter what `by: sai` writes afterwards. Originals are not modified.
"""

from __future__ import annotations

import json
import logging
import posixpath
import threading
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from sai.changes import LIBRARY_RESTRUCTURED, record_change
from sai.jsonl_store import append_jsonl_line, read_jsonl_safe
from sai.knowledge.independence import KeyResolver, source_independence_key
from sai.knowledge.models import Source, SourceKind
from sai.text_fold import fold_script
from sai.knowledge.workspace_store import safe_scope_dir
from sai.vocabulary import DEFAULT_WORKSPACE_ID, REJECTED_STATUS

UNCLASSIFIED = "未分類"
_BY = frozenset({"sai", "owner"})
_SOURCE_PREFIX = "source.ingest."


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _one_label(value: Any) -> str:
    """One shelf level. Slashes stay inside the label; they are not extra levels."""
    return " ".join(str(value or "").split())


def _refs(source_id: str, source: Any) -> list[str]:
    """The source id and its independence key. A stored folder key is never a lookup key (LIB-IDEAL-004)."""
    meta = (getattr(source, "metadata", None) or {}) if source is not None else {}
    return [k for k in dict.fromkeys([source_id, source_independence_key(meta, source_id)]) if k]



def _run_id(source_id: str) -> Optional[str]:
    if not isinstance(source_id, str) or not source_id.startswith(_SOURCE_PREFIX):
        return None
    run_id = source_id[len(_SOURCE_PREFIX):]
    if not run_id or "/" in run_id or "\\" in run_id or ".." in run_id:
        return None
    return run_id


def _declared_workspace(source: Any) -> Optional[str]:
    """Workspace named on a Source handed to shelve(). Disk reads use the manifest."""
    notes = str(getattr(source, "notes", None) or "")
    marker = "requested_destination="
    for part in notes.split(";"):
        part = part.strip()
        if not part.startswith(marker):
            continue
        kind, sep, workspace_id = part[len(marker):].partition(":")
        if sep and kind == "workspace" and workspace_id:
            return workspace_id
    return None


def _relative_figure_path(value: Any) -> Optional[str]:
    """A collection-relative path. Absolute paths and parent segments are dropped."""
    if not isinstance(value, str):
        return None
    text = value.replace("\\", "/").strip()
    parts = [part for part in text.split("/") if part not in ("", ".")]
    if not parts or text.startswith("/") or ":" in parts[0] or ".." in parts:
        return None
    return "/".join(parts)


def _public_figures(figures: Any) -> list[dict[str, Any]]:
    """Figure src leaves only as an http(s) link. The path stays collection-relative."""
    from sai.runtime.safe_source import safe_url

    published = []
    for figure in figures or []:
        if not isinstance(figure, dict):
            continue
        published.append({
            **{key: value for key, value in figure.items() if key not in ("src", "path")},
            "src": safe_url(figure.get("src")),
            "path": _relative_figure_path(figure.get("path")),
        })
    return published


def kind_topic(source: Any) -> str:
    """Topic for a source that did not arrive inside a collection folder."""
    kind = getattr(source, "source_kind", None)
    value = kind.value if isinstance(kind, SourceKind) else str(kind or "")
    meta = getattr(source, "metadata", None) or {}
    provider = str(meta.get("provider") or meta.get("source_provider") or "").upper()
    uri = str(getattr(source, "uri", None) or "")
    if value in ("VIDEO", "TRANSCRIPT") or provider == "YOUTUBE":
        return "影片"
    if value == "WEBSITE" or provider in ("WEB", "NOTION") or uri.lower().startswith(("http://", "https://")):
        return "網址"
    return "檔案"


def topic_for(source: Any) -> str:
    """Collection path `a/b/c/file` is the single topic `a/b/c`, never nested shelves."""
    meta = getattr(source, "metadata", None) or {}
    path = str(meta.get("collection_path") or "").replace("\\", "/")
    if path:
        parent = posixpath.dirname(path).strip("/")
        if parent and parent != ".":
            label = _one_label(parent)
            if label:
                return label
    folder = _one_label(meta.get("collection_folder") or "")
    if folder:
        return folder
    # A dropped folder whose files sit at its top: the folder itself is the topic (LIBRARY-REORG-001 item 7).
    root = _one_label(meta.get("collection_root") or "")
    if root:
        return root
    return kind_topic(source)


def _mentioned(obj: Any, found: set[str]) -> None:
    """Add every source id this citation structure names, at any depth."""
    if isinstance(obj, dict):
        found.update(v for v in (obj.get("source_id"), obj.get("source_ref")) if isinstance(v, str))
        for v in obj.values():
            _mentioned(v, found)
    elif isinstance(obj, list):
        for v in obj:
            _mentioned(v, found)


class Library:
    """The shelves of one Workspace. A foreign source id is simply absent."""

    def __init__(
        self,
        workspace_id: str,
        *,
        root: Path,
        knowledge: Any = None,
        placements: Any = None,
        domains: Any = None,
        candidates: Any = None,
        conversations: Any = None,
        staging_root: Optional[Path] = None,
    ) -> None:
        from sai.knowledge.ingestion.pipeline import default_staging_root

        self.workspace_id = workspace_id
        self.root = Path(root)
        self.file = safe_scope_dir(self.root, workspace_id) / "library" / "shelves.jsonl"
        # Owner order. A missing file means first-shelved order, with 未分類 last.
        self.order_file = self.file.parent / "order.jsonl"
        self.knowledge = knowledge
        self.placements = placements
        self.domains = domains
        self.candidates = candidates
        self.conversations = conversations
        self.staging_root = Path(staging_root) if staging_root is not None else default_staging_root()
        self._lock = threading.RLock()
        self._cache: dict[str, Source] = {}
        #: The alias store, set by SaiCore and only read here: search finds a source by an old name too.
        self.aliases: Any = None
        #: Optional one-way folder copy. None in tests that do not export. Set by SaiCore.
        self.archive_export: Any = None
        self._archive_local = threading.local()

    def _publish_archive(self) -> None:
        """Copy originals out. A disk error stays on the export and does not fail the shelf write."""
        export = self.archive_export
        if export is None:
            return
        try:
            export.sync()
        except Exception:
            logging.getLogger(__name__).exception("archive export")

    def on_staged(self, run: Any, *, workspace_id: str) -> Optional[dict[str, Any]]:
        """Shelve a collection item that just staged. Called before activation."""
        if workspace_id != self.workspace_id:
            return None
        art = Path(str(getattr(run, "artifact_dir", "") or ""))
        source = self._read_bundle_file(art / "staged_bundle.yaml")
        if source is None:
            return None
        return self.shelve(source, by="sai", reason="intake")

    def on_promoted(self, bundle: Any) -> list[dict[str, Any]]:
        """Shelve again after promote, so a placement written by growth can move the shelf."""
        scope = getattr(bundle, "scope", None)
        if getattr(scope, "id", None) != self.workspace_id:
            return []
        kind = getattr(scope, "kind", None)
        kind_value = kind.value if hasattr(kind, "value") else str(kind or "")
        if kind_value != "workspace":
            return []
        placed = []
        for source in getattr(bundle, "sources", None) or []:
            row = self.shelve(source, by="sai", reason="promote")
            if row is not None:
                placed.append(row)
        return placed

    def shelve(
        self,
        source: Any,
        *,
        by: str = "sai",
        reason: str = "",
        domain: Optional[str] = None,
        topic: Optional[str] = None,
    ) -> Optional[dict[str, Any]]:
        """Sai's write. An existing owner row is left untouched and nothing is appended."""
        if by not in _BY:
            raise ValueError("by must be sai or owner")
        with self._lock:
            row = self._shelve_locked(source, by=by, reason=reason, domain=domain, topic=topic)
        # A caller that already holds the shelf lock (rename) publishes once, after it releases it.
        if row is not None and not getattr(self._archive_local, "defer", False):
            self._publish_archive()
        return row

    def _shelve_locked(
        self,
        source: Any,
        *,
        by: str,
        reason: str,
        domain: Optional[str],
        topic: Optional[str],
    ) -> Optional[dict[str, Any]]:
        record = source if not isinstance(source, str) else self._find_source(source)
        if record is None or not self._belongs(record):
            return None
        self._cache[record.id] = record
        if by == "owner":
            label_domain = _one_label(domain)
            label_topic = _one_label(topic)
            if not label_domain or not label_topic:
                raise ValueError("domain_and_topic_required")
            return self._append(record.id, domain=label_domain, topic=label_topic, by="owner", reason=reason)
        current = self._current(record.id)
        if current is not None and current.get("by") == "owner":
            return current
        label_domain = _one_label(domain) if domain is not None else self.domain_name(record.id, record)
        label_topic = _one_label(topic) if topic is not None else topic_for(record)
        if not label_domain:
            label_domain = UNCLASSIFIED
        if not label_topic:
            label_topic = kind_topic(record)
        if (
            current is not None
            and current.get("domain") == label_domain
            and current.get("topic") == label_topic
        ):
            return current
        return self._append(record.id, domain=label_domain, topic=label_topic, by="sai", reason=reason)

    def withdraw(self, source_id: str, *, reason: str) -> Optional[dict[str, Any]]:
        """The Owner took a shelved source off the library. Append-only: a later row hides it."""
        with self._lock:
            current = self._current(source_id)
            if current is None or current.get("withdrawn"):
                return current
            row = self._append(source_id, domain=str(current.get("domain") or UNCLASSIFIED),
                               topic=str(current.get("topic") or ""), by="owner", reason=reason, withdrawn=True)
        self._publish_archive()
        return row

    def reshelve(self, source_id: str, *, domain: str, topic: str = "") -> Optional[dict[str, Any]]:
        """Owner move. Unknown here, including another Workspace's id, is None.

        An empty topic puts the source directly under the domain (Owner 2026-10-28).
        """
        from sai.knowledge.library_reorg import MAX_LABEL, shelf_full

        label_domain = _one_label(domain)
        label_topic = _one_label(topic)
        if not label_domain:
            raise ValueError("domain_required")
        if len(label_domain) > MAX_LABEL or len(label_topic) > MAX_LABEL:
            raise ValueError("name_too_long")
        with self._lock:
            if not self._visible(source_id):
                return None
            full = shelf_full(self, label_domain, label_topic)
            if full:
                raise ValueError(full)
            before = self._current(source_id)
            row = self._append(source_id, domain=label_domain, topic=label_topic, by="owner", reason="owner")
            if not before or (before.get("domain"), before.get("topic")) != (label_domain, label_topic):
                self._record_move(row)
        self._publish_archive()
        return row

    def set_order(self, *, kind: str, domain: str, topic: str = "", ids: Any) -> dict[str, Any]:
        """Remember the Owner's order. The same order writes nothing again.

        `kind` is `topics` (names inside one domain; `topic` stays empty) or `sources`
        (ids on one shelf, including an empty topic for sources directly under the domain).
        """
        from sai.knowledge.library_order import ORDER_VERSION, clean_ids

        if kind not in ("topics", "sources"):
            raise ValueError("kind")
        label_domain = _one_label(domain)
        label_topic = "" if kind == "topics" else _one_label(topic)
        if not label_domain:
            raise ValueError("domain_required")
        wanted = clean_ids(kind, ids)
        with self._lock:
            if kind == "topics":
                allowed = set(self._topic_names(label_domain))
            else:
                allowed = set(self._shelf_ids(label_domain, label_topic))
            ordered = [item for item in wanted if item in allowed]
            if not ordered:
                raise ValueError("order_empty")
            same = self._orders().get((kind, label_domain, label_topic)) == ordered
            row = {
                "v": ORDER_VERSION, "kind": kind, "domain": label_domain,
                "topic": label_topic, "ids": ordered, "by": "owner",
            }
            if not same:
                row["at"] = _now()
                self.order_file.parent.mkdir(parents=True, exist_ok=True)
                append_jsonl_line(self.order_file, json.dumps(row, ensure_ascii=False))
        if not same:
            self._publish_archive()
        return row

    def _orders(self) -> dict[tuple[str, str, str], list[str]]:
        from sai.knowledge.library_order import read_orders

        rows, _stats = read_jsonl_safe(self.order_file)
        return read_orders(rows)

    def _topic_names(self, domain: str) -> list[str]:
        index = self._lineage_index()
        hidden = index["hidden"] | index["superseded"]
        found: list[str] = []
        for source_id, row in self._current_map().items():
            if row.get("withdrawn") or source_id in hidden or str(row.get("domain") or "") != domain:
                continue
            topic = str(row.get("topic") or "")
            if topic and topic not in found:
                found.append(topic)
        return found

    def _shelf_ids(self, domain: str, topic: str) -> list[str]:
        index = self._lineage_index()
        hidden = index["hidden"] | index["superseded"]
        found: list[str] = []
        for source_id, row in self._current_map().items():
            if row.get("withdrawn") or source_id in hidden:
                continue
            if str(row.get("domain") or "") == domain and str(row.get("topic") or "") == topic:
                found.append(source_id)
        return found

    def rename(self, source_id: str, title: str) -> Optional[dict[str, Any]]:
        """Owner rename of the display name. The shelf stays; the original title is untouched.

        Returns {"shelf": row, "old_title": name before} or None when the source is unknown here.
        """
        from sai.knowledge.library_reorg import MAX_TITLE

        label = _one_label(title)
        if not label:
            raise ValueError("title_required")
        if len(label) > MAX_TITLE:
            raise ValueError("title_too_long")
        self._archive_local.defer = True
        try:
            with self._lock:
                if not self._visible(source_id):
                    return None
                old = self.display_title(source_id)
                row = self._current(source_id) or self.shelve(source_id, by="sai", reason="rename")
                if row is None:
                    return None
                if label == old:
                    result: Optional[dict[str, Any]] = {"shelf": row, "old_title": None}
                else:
                    new = self._append(source_id, domain=str(row["domain"]), topic=str(row["topic"]),
                                       by="owner", reason="rename", title=label)
                    result = {"shelf": new, "old_title": old}
        finally:
            self._archive_local.defer = False
        self._publish_archive()
        return result

    def place(self, source_id: str, *, domain: str, topic: str, title: str, reason: str) -> Optional[dict[str, Any]]:
        """An Owner-approved proposal: shelf and display name in one owner row. The original is untouched."""
        label_domain, label_topic, label_title = _one_label(domain), _one_label(topic), _one_label(title)
        if not label_domain or not label_topic:
            raise ValueError("domain_and_topic_required")
        with self._lock:
            if not self._visible(source_id):
                return None
            row = self._append(source_id, domain=label_domain, topic=label_topic, by="owner",
                               reason=reason, title=label_title or None)
            self._record_move(row)
        self._publish_archive()
        return row

    def _record_move(self, row: dict[str, Any]) -> None:
        record_change(
            LIBRARY_RESTRUCTURED, subject_kind="source", subject_id=str(row["source_id"]),
            summary=f"Moved to {row['domain']} / {row['topic']}".rstrip(" /"), tenant_id=self.workspace_id,
        )

    def display_title(self, source_id: str, source: Any = None, titles: Optional[dict[str, Any]] = None) -> str:
        """The last Owner-approved display name, else the source title. Later moves keep it."""
        titles = self._owner_titles() if titles is None else titles
        if source_id in titles:
            return str(titles[source_id])
        if source is None:
            source = self._find_source(source_id)
        return source.title if source is not None else source_id

    def _owner_titles(self, rows: Optional[list[dict[str, Any]]] = None) -> dict[str, Any]:
        """source id -> its last Owner-approved display name."""
        return {row["source_id"]: row["title"] for row in (self._rows() if rows is None else rows)
                if isinstance(row["source_id"], str) and row.get("by") == "owner" and row.get("title")}

    def _alias_map(self) -> dict[str, list[str]]:
        """Active aliases of this Workspace by source id. Lookup only; an alias is never evidence."""
        if self.aliases is None:
            return {}
        latest: dict[str, Any] = {}
        for alias in self.aliases.history(workspace_id=self.workspace_id):
            latest[alias.alias_id] = alias
        found: dict[str, list[str]] = {}
        for alias in latest.values():
            if alias.active:
                found.setdefault(alias.source_id, []).append(alias.alias)
        return found

    def tree(self) -> dict[str, Any]:
        from sai.knowledge.library_order import place
        from sai.knowledge.topics import TopicRegistry

        orders = self._orders()
        registry = TopicRegistry.for_library(self)
        topic_rows = registry.rows()
        titles = self._owner_titles()
        # LIB-IDEAL-002: counts are document roots, so one document counts once on a topic and
        # once in a domain, even when the Owner keeps a copy on another shelf of it.
        groups: dict[tuple[str, str], set[str]] = {}
        loose: dict[str, list[dict[str, Any]]] = {}
        rows = self._rows()
        shelves = self._current_map(rows)
        index = self._lineage_index()
        domain_order, topic_order, source_order = self._shelved_order(rows, shelves, index["hidden"])
        for source_id, row in shelves.items():
            if row.get("withdrawn"):
                continue
            if source_id in index["hidden"]:
                continue  # an older version or a same-bytes copy on the same shelf is not another entry
            key = (str(row["domain"]), str(row["topic"]))
            if not key[1]:  # Owner 2026-10-28: a source directly under a domain shows in the tree like a file
                loose.setdefault(key[0], []).append({"id": source_id, "title": self.display_title(source_id, titles=titles)})
            groups.setdefault(key, set()).add(index["roots"].get(source_id, source_id))
        by_domain: dict[str, list[dict[str, Any]]] = {}
        direct: dict[str, int] = {}
        roots_in: dict[str, set[str]] = {}
        for (domain, topic), roots in groups.items():
            by_domain.setdefault(domain, [])
            roots_in.setdefault(domain, set()).update(roots)
            if not topic:  # directly under the domain, not a topic of its own
                direct[domain] = len(roots)
                continue
            # A read-only lookup: a topic with no registry row yet shows null and gets no id here.
            by_domain[domain].append({"topic": topic, "count": len(roots),
                                      "topic_id": registry.lookup(topic_rows, domain, topic)})
        domains = []
        for domain in domain_order:
            if domain not in by_domain:
                continue
            rank = {name: i for i, name in enumerate(topic_order.get(domain, []))}
            topics = sorted(by_domain[domain], key=lambda item: (rank.get(item["topic"], 10**9), item["topic"]))
            saved_topics = orders.get(("topics", domain, ""))
            if saved_topics:
                topics = place(topics, saved_topics, lambda item: item["topic"])
            arrived = {sid: i for i, sid in enumerate(source_order.get((domain, ""), []))}
            direct_sources = sorted(loose.get(domain, []), key=lambda item: (arrived.get(item["id"], 10**9), item["title"]))
            saved_sources = orders.get(("sources", domain, ""))
            if saved_sources:
                direct_sources = place(direct_sources, saved_sources, lambda item: item["id"])
            domains.append({"domain": domain, "direct": direct.get(domain, 0),
                            "direct_sources": direct_sources, "count": len(roots_in[domain]), "topics": topics})
        return {"domains": domains}

    def _shelved_order(
        self,
        rows: list[dict[str, Any]],
        shelves: dict[str, dict[str, Any]],
        hidden: set[str],
    ) -> tuple[list[str], dict[str, list[str]], dict[tuple[str, str], list[str]]]:
        """Domains, topics, and source ids in the order each arrived on its current shelf.

        未分類 is last. A hidden or withdrawn source does not open a shelf.
        """
        seen: set[str] = set()
        domains: list[str] = []
        topics: dict[str, list[str]] = {}
        sources: dict[tuple[str, str], list[str]] = {}
        for row in rows:
            sid = str(row["source_id"])
            now = shelves.get(sid)
            if now is None or now.get("withdrawn") or sid in seen:
                continue
            if (str(row.get("domain") or ""), str(row.get("topic") or "")) != (
                str(now.get("domain") or ""), str(now.get("topic") or ""),
            ):
                continue
            seen.add(sid)
            if sid in hidden:
                continue
            domain = str(now.get("domain") or "")
            topic = str(now.get("topic") or "")
            if domain not in domains:
                domains.append(domain)
            if topic and topic not in topics.setdefault(domain, []):
                topics[domain].append(topic)
            sources.setdefault((domain, topic), []).append(sid)
        if UNCLASSIFIED in domains:
            domains = [name for name in domains if name != UNCLASSIFIED] + [UNCLASSIFIED]
        return domains, topics, sources

    def earliest_shelved_at(self) -> Optional[str]:
        rows = self._rows()
        gone = {source_id for source_id, row in self._current_map(rows).items() if row.get("withdrawn")}
        stamps = [str(row["at"]) for row in rows if row.get("at") and str(row["source_id"]) not in gone]
        return min(stamps) if stamps else None

    def list_sources(self, *, domain: str = "", topic: str = "", q: str = "") -> list[dict[str, Any]]:
        """Search matches the display name, the original title, an alias (an old name), or the text."""
        want_domain = _one_label(domain)
        want_topic = _one_label(topic)
        # INGEST-CLEAN-001: Traditional and Simplified match each other; what is shown stays as written.
        query = fold_script(q).casefold().strip()
        active = self._active_ids()
        aliases = self._alias_map() if query else {}
        found = []
        # LIB-IDEAL-002: the latest version of each document only; older versions open from its page.
        # Search also finds a hidden same-bytes copy, by its own name or path only (its text is the
        # first copy's, which search already finds).
        rows = self._rows()
        shelves = self._current_map(rows)
        index = self._lineage_index()
        shared = self._list_context(rows)
        _domains, _topics, source_order = self._shelved_order(rows, shelves, index["hidden"])
        rank = {sid: i for i, sid in enumerate(sid for ids in source_order.values() for sid in ids)}
        for source_id, row in shelves.items():
            if row.get("withdrawn"):
                continue
            if source_id in index["superseded"] or (source_id in index["hidden"] and not query):
                continue
            if want_domain and row["domain"] != want_domain:
                continue
            if want_topic and row["topic"] != want_topic:
                continue
            source = self._find_source(source_id)
            item = self._list_item(source_id, row, source, active, shared)
            if query:
                names = [item["title"], item["original_title"], *aliases.get(source_id, [])]
                if source_id in index["hidden"]:
                    names.append(str(((getattr(source, "metadata", None) or {}) if source is not None else {})
                                     .get("collection_path") or ""))
                by_name = any(query in fold_script(name).casefold() for name in names)
                if source_id in index["hidden"] and not by_name:
                    continue
                if not by_name and query not in fold_script(self._text(source_id)).casefold():
                    continue
            found.append(item)
        found.sort(key=lambda item: (rank.get(item["id"], 10**9), item["title"].casefold(), item["id"]))
        from sai.knowledge.library_order import apply_source_order

        return apply_source_order(found, self._orders())

    def page(self, source_id: str) -> Optional[dict[str, Any]]:
        if not self._visible(source_id):
            return None
        source = self._find_source(source_id)
        row = self._current(source_id)
        text = self._text(source_id).strip()
        concepts, candidates = self._grown(source_id, source)
        from sai.runtime.safe_source import safe_url

        raw_uri = getattr(source, "uri", None) if source is not None else None
        url = safe_url(raw_uri)
        meta = (getattr(source, "metadata", None) or {}) if source is not None else {}
        return {
            "id": source_id,
            "title": self.display_title(source_id, source),
            "original_title": source.title if source is not None else source_id,
            "content_hash": meta.get("content_hash"),
            "same_bytes_as": meta.get("same_bytes_as"),
            # LIB-IDEAL-002: every version of this source, oldest first; [] when there is one.
            "revisions": self.revisions(source_id, meta),
            # Restored: this version has the bytes of that older version again.
            "restored_from": meta.get("restored_from"),
            # Same-bytes copies of this source (it is their first copy), each openable.
            "same_content": [
                {"id": sid, "title": self.display_title(sid),
                 "path": str((getattr(self._find_source(sid), "metadata", None) or {}).get("collection_path") or "")}
                for sid in self._lineage_index()["copies_of"].get(source_id, [])
            ],
            "source_kind": _kind_value(source),
            "summary": text[:400],
            "original": {
                "uri": url,
                "location": ("WEB" if url else "LOCAL_FILE") if raw_uri else None,
            },
            "concepts": concepts,
            "candidates": candidates,
            "citation_count": self.citation_count(source_id),
            "figures": _public_figures((getattr(source, "metadata", None) or {}).get("figures") if source is not None else None),
            "domain": None if row is None else row["domain"],
            "topic": None if row is None else row["topic"],
            "by": None if row is None else row["by"],
            "active": source_id in self._active_ids(),
            "imported_at": _imported_at(source, row),
            "text_quality": _text_quality(source),
        }

    def revisions(self, source_id: str, meta: Optional[dict[str, Any]] = None) -> list[dict[str, Any]]:
        """The revision chain this source is in (LIB-IDEAL-002), oldest first.

        A chain is the first version's id (its lineage) plus every source that names it
        as lineage. Each version keeps its own id, text and segments. Nothing is replaced.
        """
        if meta is None:
            source = self._find_source(source_id)
            meta = (getattr(source, "metadata", None) or {}) if source is not None else {}
        lineage = str(meta.get("lineage") or source_id)
        chain = [dict(row, current=row["id"] == source_id) for row in self._lineage_index()["chains"].get(lineage, [])]
        return chain if len(chain) > 1 else []

    def one_per_document(self, source_ids: list[str]) -> list[str]:
        """Requested ids with one id per document root: the latest requested version (a copy
        ranks as the version it copies); on a tie, the first requested. Order is kept."""
        index = self._lineage_index()
        best: dict[str, tuple[int, int, str]] = {}
        for position, sid in enumerate(source_ids):
            root = index["roots"].get(sid, sid)
            rank = index["rank"].get(sid, 1)
            if root not in best or (rank, -position) > best[root][:2]:
                best[root] = (rank, -position, sid)
        keep = {sid for _r, _p, sid in best.values()}
        out: list[str] = []
        for sid in source_ids:
            if sid in keep and sid not in out:
                out.append(sid)
        return out

    def document_root(self, source_id: str) -> str:
        """The first version of the document this id is a version or a same-bytes copy of."""
        return self._lineage_index()["roots"].get(source_id, source_id)

    def _lineage_index(self) -> dict[str, Any]:
        """The document index of this shelf state.

        chains: lineage -> versions, oldest first. superseded: every version but the latest.
        hidden: superseded plus every same-bytes copy but one per shelf (the catalog leaves
        them out; search still finds a hidden copy). roots: id -> document root, which is the
        lineage of the id, or of the first copy it has the same bytes as. rank: id -> the
        revision it is, or copies. copies_of: first copy -> its copies. Counts use roots.
        Cached on the shelves file (a new import or move appends a row) and on the source
        cache (cleared on reset).
        """
        try:
            stat = self.file.stat()
            key: Any = (stat.st_mtime_ns, stat.st_size)
        except OSError:
            key = None
        cached = getattr(self, "_lineage_cache", None)
        if cached is not None and key is not None and cached[0] == (key, len(self._cache)):
            return cached[1]
        chains: dict[str, list[dict[str, Any]]] = {}
        # (first copy, shelf) -> [(is not the first copy, order first shelved, id)]
        copies: dict[tuple[str, str, str], list[tuple[bool, int, str]]] = {}
        firsts: dict[str, str] = {}
        lineage_of: dict[str, str] = {}
        revision_of: dict[str, int] = {}
        shelves = self._current_map()  # keyed in the order each source was first shelved
        for order, sid in enumerate(shelves):
            source = self._find_source(sid)
            if source is None:
                continue
            meta = getattr(source, "metadata", None) or {}
            first = str(meta.get("same_bytes_as") or sid)
            firsts[sid] = first
            lineage_of[sid] = str(meta.get("lineage") or sid)
            revision_of[sid] = int(meta.get("revision") or 1)
            shelf = (first, str(shelves[sid]["domain"]), str(shelves[sid]["topic"]))
            copies.setdefault(shelf, []).append((first != sid, order, sid))
            chains.setdefault(lineage_of[sid], []).append({
                "id": sid, "revision": revision_of[sid], "content_hash": meta.get("content_hash"),
                "imported_at": _imported_at(source, None),
                **({"restored_from": str(meta["restored_from"])} if meta.get("restored_from") else {})})
        superseded: set[str] = set()
        for rows in chains.values():
            rows.sort(key=lambda row: (row["revision"], row["id"]))
            superseded.update(row["id"] for row in rows[:-1])
        hidden = set(superseded)
        # Same bytes on one shelf are one entry: the first copy, else the earliest copy there.
        # A copy the Owner keeps on another shelf still shows on that shelf.
        for members in copies.values():
            hidden.update(sid for _copy, _at, sid in sorted(members)[1:])
        roots: dict[str, str] = {}
        rank: dict[str, int] = {}
        copies_of: dict[str, list[str]] = {}
        for sid, first in firsts.items():
            roots[sid] = lineage_of.get(first, first)
            rank[sid] = revision_of.get(first, 1)
            if first != sid:
                copies_of.setdefault(first, []).append(sid)
        index = {"chains": chains, "hidden": hidden, "superseded": superseded, "roots": roots, "rank": rank,
                 "copies_of": copies_of}
        self._lineage_cache = ((key, len(self._cache)), index)
        return index

    def segments(self, source_id: str) -> list[Any]:
        """The source's segments: active ones, else the staged segments.jsonl (same checks as _text)."""
        if self.knowledge is not None:
            active = list(self.knowledge.get_segments(source_id, scope_id=self.workspace_id))
            if active:
                return active
        run_id = _run_id(source_id)
        if run_id is None or not self._staging_visible(run_id):
            return []
        path = self._inside(self.staging_root, run_id, "segments.jsonl")
        source = self._find_source(source_id)
        if path is None or not path.is_file() or source is None or not self._belongs(source):
            return []
        rows, _stats = read_jsonl_safe(path)
        return [row for row in rows if isinstance(row, dict)]

    def locate(self, source_id: str, quote: Any) -> Optional[dict[str, Any]]:
        """{segment_id, page} of the first segment holding this quote, else None. page is None outside a PDF."""
        from sai.cognition.grounding import segment_id_for_quote

        segments = self.segments(source_id)
        found = segment_id_for_quote(segments, quote)
        if found is None:
            return None
        for seg in segments:
            sid = seg.get("id") if isinstance(seg, dict) else getattr(seg, "id", None)
            if sid == found:
                page = seg.get("page") if isinstance(seg, dict) else getattr(seg, "page", None)
                return {"segment_id": found, "page": page if isinstance(page, int) else None}
        return None

    def citation_count(self, source_id: str) -> int:
        """Assistant messages in this Workspace that cite the source, one per message."""
        return self._citation_counts()[source_id]

    def _citation_counts(self) -> Counter[str]:
        counts: Counter[str] = Counter()
        if self.conversations is None:
            return counts
        for message in self.conversations.all_messages(self.workspace_id):
            if str(message.role).upper() != "ASSISTANT":
                continue
            meta = message.metadata or {}
            cited: set[str] = set()
            _mentioned(meta.get("citations"), cited)
            _mentioned(meta.get("post_turn_basis"), cited)
            counts.update(cited)
        return counts

    def domain_name(self, source_id: str, source: Any = None) -> str:
        """Placement for this source, else a linked concept's placement, else 未分類.

        A raw domain id is never returned as the label.
        """
        if source is None:
            source = self._find_source(source_id)
        keys = set(_refs(source_id, source))
        linked = self._linked_candidates(keys)
        domain_ref = self._placement_domain(keys | {c.id for c in linked})
        if not domain_ref or self.domains is None:
            return UNCLASSIFIED
        dom = self.domains.get(domain_ref)
        if (
            dom is None
            or dom.lifecycle == REJECTED_STATUS
            or getattr(dom, "workspace_id", None) != self.workspace_id
        ):
            return UNCLASSIFIED
        label = _one_label(dom.display_name or dom.label or "")
        return label or UNCLASSIFIED

    def _placement_domain(self, refs: set[str]) -> Optional[str]:
        if self.placements is None:
            return None
        found = []
        seen: set[str] = set()
        for ref in refs:
            for placement in self.placements.for_knowledge(workspace_id=self.workspace_id, knowledge_ref=ref):
                if placement.lifecycle == REJECTED_STATUS or placement.id in seen:
                    continue
                seen.add(placement.id)
                found.append(placement)
        if not found:
            return None
        found.sort(key=lambda placement: (placement.last_observed_at or "", placement.id))
        return found[-1].domain_ref

    def _linked_candidates(self, keys: set[str]) -> list[Any]:
        if self.candidates is None or not keys:
            return []
        from sai.cognition.universe import UniverseRef

        owner = UniverseRef.for_workspace(self.workspace_id)
        # An old candidate's folder ref resolves through its own run, never to the whole folder.
        resolver = KeyResolver(find=self._find_source)
        linked = []
        for candidate in self.candidates.list(owner=owner, limit=2000):
            if candidate.status == REJECTED_STATUS:
                continue
            if set(resolver.candidate_refs(candidate)) & keys:
                linked.append(candidate)
        return linked

    def _grown(self, source_id: str, source: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        keys = set(_refs(source_id, source))
        concepts: list[dict[str, Any]] = []
        candidates: list[dict[str, Any]] = []
        for candidate in self._linked_candidates(keys):
            item = {
                "id": candidate.id,
                "title": candidate.title,
                "kind": candidate.kind.value,
                "status": candidate.status,
            }
            if candidate.kind.value == "RELATION":
                # Owner 2026-10-28: a relation shows as two names and a type, never "concept.x RELATED_TO concept.y".
                pay = candidate.payload or {}
                item["relation"] = {"from": self._ref_name(pay.get("source_ref")), "to": self._ref_name(pay.get("target_ref")),
                                    "type": str(pay.get("relation_type") or "RELATED_TO")}
            if candidate.kind.value == "CONCEPT":
                concepts.append(item)
            else:
                candidates.append(item)
        if self.knowledge is not None:
            known = {item["id"] for item in concepts}
            for bundle in self.knowledge.list_bundles(scope_id=self.workspace_id):
                for concept in bundle.concepts:
                    if concept.id in known or source_id not in (concept.source_refs or []):
                        continue
                    concepts.append({
                        "id": concept.id,
                        "title": concept.canonical_name,
                        "kind": "CONCEPT",
                        "status": concept.status,
                    })
        return concepts, candidates

    def _ref_name(self, ref: Any) -> str:
        """A readable name for a relation end: concept.漏斗 -> 漏斗, a candidate id -> its title."""
        text = str(ref or "")
        if text.startswith("concept."):
            return text[len("concept."):]
        found = self.candidates.get(text) if self.candidates is not None and text else None
        return found.title if found is not None else text

    def _visible(self, source_id: str) -> bool:
        current = self._current(source_id)
        if current is not None and current.get("withdrawn"):
            return False
        if current is not None:
            return True
        return self._find_source(source_id) is not None

    def _belongs(self, source: Any) -> bool:
        declared = _declared_workspace(source)
        return declared is None or declared == self.workspace_id

    def _find_source(self, source_id: str) -> Optional[Source]:
        cached = self._cache.get(source_id)
        if cached is not None and self._belongs(cached):
            return cached
        if self.knowledge is not None:
            for source in self.knowledge.list_sources(scope_id=self.workspace_id):
                if source.id == source_id and self._belongs(source):
                    self._cache[source_id] = source
                    return source
        staged = self._read_staged(source_id)
        if staged is not None and self._belongs(staged):
            self._cache[source_id] = staged
            return staged
        return None

    def _staging_owner(self, run_id: str) -> Optional[str]:
        """Manifest workspace destination. A pack destination or a missing manifest is unstamped."""
        path = self._inside(self.staging_root, run_id, "manifest.json")
        if path is None or not path.is_file():
            return None
        try:
            manifest = json.loads(path.read_text(encoding="utf-8"))
            scope = manifest.get("requested_destination_scope") or {}
            if scope.get("kind") == "workspace" and scope.get("id"):
                return str(scope["id"])
        except (OSError, ValueError, AttributeError):
            return None
        return None

    def _staging_visible(self, run_id: str) -> bool:
        """Same rule as SaiCore.staging_run_visible: unstamped staging belongs to the default Workspace only."""
        return (self._staging_owner(run_id) or DEFAULT_WORKSPACE_ID) == self.workspace_id

    def _read_staged(self, source_id: str) -> Optional[Source]:
        run_id = _run_id(source_id)
        if run_id is None or not self._staging_visible(run_id):
            return None
        path = self._inside(self.staging_root, run_id, "staged_bundle.yaml")
        if path is None:
            return None
        return self._read_bundle_file(path)

    def _read_bundle_file(self, path: Path) -> Optional[Source]:
        if not path.is_file():
            return None
        import yaml

        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError):
            return None
        sources = data.get("sources") if isinstance(data, dict) else None
        if not sources:
            return None
        try:
            return Source.model_validate(sources[0])
        except (TypeError, ValueError):
            return None

    def _text(self, source_id: str) -> str:
        if self.knowledge is not None:
            parts = [
                seg.text
                for seg in self.knowledge.get_segments(source_id, scope_id=self.workspace_id)
                if getattr(seg, "text", "")
            ]
            if any(part.strip() for part in parts):
                return "\n".join(parts)
        run_id = _run_id(source_id)
        if run_id is None or not self._staging_visible(run_id):
            return ""
        path = self._inside(self.staging_root, run_id, "normalized.txt")
        if path is None or not path.is_file():
            return ""
        source = self._find_source(source_id)
        if source is None or not self._belongs(source):
            return ""
        try:
            return path.read_text(encoding="utf-8")
        except OSError:
            return ""

    def _inside(self, root: Path, *parts: str) -> Optional[Path]:
        try:
            base = root.resolve()
            path = base.joinpath(*parts).resolve()
        except OSError:
            return None
        if path != base and base not in path.parents:
            return None
        return path

    def _active_ids(self) -> set[str]:
        if self.knowledge is None:
            return set()
        return {source.id for source in self.knowledge.list_sources(scope_id=self.workspace_id)}

    def _rows(self) -> list[dict[str, Any]]:
        rows, _stats = read_jsonl_safe(self.file)
        return [row for row in rows if isinstance(row, dict) and row.get("source_id")]

    def _current(self, source_id: str) -> Optional[dict[str, Any]]:
        rows = [row for row in self._rows() if row.get("source_id") == source_id]
        owners = [row for row in rows if row.get("by") == "owner"]
        if owners:
            return owners[-1]
        return rows[-1] if rows else None

    def _current_map(self, rows: Optional[list[dict[str, Any]]] = None) -> dict[str, dict[str, Any]]:
        latest: dict[str, dict[str, Any]] = {}
        owners: dict[str, dict[str, Any]] = {}
        for row in self._rows() if rows is None else rows:
            source_id = str(row["source_id"])
            latest[source_id] = row
            if row.get("by") == "owner":
                owners[source_id] = row
        latest.update(owners)
        return latest

    def _append(self, source_id: str, *, domain: str, topic: str, by: str, reason: str,
                title: Optional[str] = None, withdrawn: bool = False) -> dict[str, Any]:
        row = {
            "source_id": source_id,
            "domain": domain,
            "topic": topic,
            "by": by,
            "at": _now(),
            "reason": " ".join(str(reason or "").split()),
            **({"title": title} if title else {}),
            **({"withdrawn": True} if withdrawn else {}),
        }
        line = json.dumps(row, ensure_ascii=False)
        with self._lock:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            append_jsonl_line(self.file, line)
        return row

    def _list_context(self, rows: list[dict[str, Any]]) -> dict[str, Any]:
        """What every list item needs, read once per list: shelf titles and citation counts."""
        return {"titles": self._owner_titles(rows), "citations": self._citation_counts()}

    def _list_item(self, source_id: str, row: dict[str, Any], source: Optional[Source], active: set[str],
                   shared: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": source_id,
            "title": self.display_title(source_id, source, shared["titles"]),
            "original_title": source.title if source is not None else source_id,
            # The keys a Knowledge object cites this source by (its id and, for an upload, its folder key).
            "refs": _refs(source_id, source),
            "source_kind": _kind_value(source),
            "imported_at": _imported_at(source, row),
            "active": source_id in active,
            "citation_count": shared["citations"][source_id],
            "domain": row["domain"],
            "topic": row["topic"],
            "text_quality": _text_quality(source),
        }


def _text_quality(source: Any) -> Optional[dict[str, Any]]:
    """INGEST-CLEAN-001: {low_quality, flags} from intake; None for a source staged before the check."""
    value = ((getattr(source, "metadata", None) or {}) if source is not None else {}).get("text_quality")
    return value if isinstance(value, dict) else None


def _kind_value(source: Any) -> Optional[str]:
    if source is None:
        return None
    kind = getattr(source, "source_kind", None)
    return kind.value if isinstance(kind, SourceKind) else (str(kind) if kind else None)


def _imported_at(source: Any, row: Optional[dict[str, Any]]) -> Optional[str]:
    retrieved = getattr(source, "retrieved_at", None) if source is not None else None
    if retrieved:
        return str(retrieved)
    return None if row is None else row.get("at")


__all__ = ["Library", "UNCLASSIFIED", "kind_topic", "topic_for"]
