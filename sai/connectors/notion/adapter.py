"""NotionAdapter — a Notion page becomes a SourceEnvelope, then staged Knowledge.

    Notion page + blocks ──► NotionAdapter ──► SourceEnvelope ──► IngestionRequest
                                                                        │
                                                          existing K-003A pipeline
                                                                        │
                                                              STAGING (not active)

Everything Notion-shaped stops at this module. Nothing downstream learns what
a block is, and `SourceEnvelope` gained no Notion field — provider detail
lives in `metadata`, which is where LIVING-001 put the boundary.

WHAT THIS DELIBERATELY DOES NOT DO
----------------------------------
No write-back, no webhooks, no sync, no workspace crawl, and no Knowledge
growth: importing a page does not propose a single Concept. Extraction is
LIVING-003. This ticket builds the food pipe, not the digestion.

Activation stays manual. A staged bundle is material Sai has read, not
material Sai believes.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlparse

from sai.cognition.source import SourceEnvelope, SourceProvider
from sai.cognition.universe import UniverseRef
from sai.connectors.notion.client import (
    NOTION_VERSION,
    NotionClient,
    NotionError,
    NotionForbidden,
    NotionNotFound,
)
from sai.connectors.notion.normalize import (
    collect_unsupported,
    page_title,
    page_to_markdown,
)
from sai.knowledge.ingestion.models import IngestionRun, IngestionSourceType
from sai.knowledge.ingestion.normalize import content_sha256, normalize_text
from sai.knowledge.ingestion.pipeline import IngestionError, run_ingestion
from sai.paths import get_sai_root

# How deep into nested blocks a single page import will walk. Notion nests
# toggles inside toggles inside columns; without a cap one page can cost
# hundreds of requests.
DEFAULT_MAX_DEPTH = 6

# A guard, not a feature: a page that legitimately exceeds this is rare, and
# hitting it silently truncating would be worse than saying so.
DEFAULT_MAX_BLOCKS = 5000

# Child-page traversal, used ONLY when the caller explicitly opted in.
# Both caps are deliberately small: an import that quietly walks a whole
# section of someone's Notion is the outcome this connector exists to
# avoid, and a cap that is hit is reported rather than absorbed.
DEFAULT_MAX_CHILD_DEPTH = 2
DEFAULT_MAX_PAGES = 25

# Exact hosts only. `app.notion.com` is where Notion actually puts internal
# pages now (`/p/<workspace>/<slug>-<id>`); the older `notion.so` forms still
# work and still appear in copied links.
#
# Matched by equality, never by suffix: `host.endswith("notion.com")` would
# accept `attacker-app.notion.com` and `notion.com.evil.example` alike. The one
# suffix rule below is `.notion.site`, because a published Notion site really
# is `<workspace>.notion.site` — and it is a suffix with a leading dot, so
# `notion.site.attacker.net` does not match it.
_NOTION_HOSTS = frozenset(
    {
        "app.notion.com",
        "notion.so",
        "www.notion.so",
        "notion.site",
    }
)
_NOTION_HOST_SUFFIX = ".notion.site"
_UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{12}$")
_DASHED_TAIL_RE = re.compile(
    r"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})$"
)
_BARE_TAIL_RE = re.compile(r"([0-9a-fA-F]{32})$")


class NotionInputError(ValueError):
    """Raised when a page reference cannot be accepted."""


def parse_page_ref(value: str) -> str:
    """Accept a Notion page URL or id; return a canonical dashed UUID.

    A URL is checked for a Notion host before anything is extracted from it.
    Forwarding an arbitrary URL's tail to the API would let a pasted link from
    somewhere else decide what gets requested.
    """
    raw = str(value or "").strip()
    if not raw:
        raise NotionInputError("no Notion page URL or id given")

    if "://" in raw or raw.lower().startswith("www."):
        candidate = raw if "://" in raw else f"https://{raw}"
        parsed = urlparse(candidate)
        host = (parsed.hostname or "").lower()
        if not (host in _NOTION_HOSTS or host.endswith(_NOTION_HOST_SUFFIX)):
            raise NotionInputError(
                f"not a Notion URL: {host or raw!r} — accepted hosts are "
                f"{', '.join(sorted(_NOTION_HOSTS))} and *{_NOTION_HOST_SUFFIX}"
            )
        # The id is the LAST 32 hex characters of the path, anchored at the
        # end. Stripping the dashes first and then searching does not work:
        # a slug like "Some-Page-<id>" ends in "…Page", whose 'a' and 'e' are
        # themselves hex, so the match slides one character left and yields a
        # different page id that still looks perfectly valid.
        tail = parsed.path.rstrip("/").rsplit("/", 1)[-1]
        for candidate in (tail, parsed.path):
            dashed = _DASHED_TAIL_RE.search(candidate)
            if dashed:
                return _dash(dashed.group(1).replace("-", ""))
            bare = _BARE_TAIL_RE.search(candidate)
            if bare:
                return _dash(bare.group(1))
        raise NotionInputError(f"no page id found in Notion URL: {raw}")

    compact = raw.replace("-", "")
    if not _UUID_RE.match(raw) and not re.fullmatch(r"[0-9a-fA-F]{32}", compact):
        raise NotionInputError(
            f"not a Notion page id: {raw!r} — expected 32 hex characters or a UUID"
        )
    return _dash(compact)


def _dash(compact: str) -> str:
    c = compact.lower()
    return f"{c[0:8]}-{c[8:12]}-{c[12:16]}-{c[16:20]}-{c[20:32]}"


@dataclass
class FetchedPage:
    """One page, fetched and normalized, before it becomes an envelope."""

    page_id: str
    page: dict[str, Any]
    blocks: list[dict[str, Any]]
    markdown: str
    title: str
    block_count: int = 0
    truncated: bool = False
    unsupported_types: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    # Child pages found in this page's blocks. Collected on every fetch, but
    # only followed when the caller explicitly asked for a tree — a Notion
    # child_page block's id IS the page id, so discovery costs no extra call.
    child_page_ids: list[str] = field(default_factory=list)
    child_page_titles: dict[str, str] = field(default_factory=dict)


@dataclass
class ImportResult:
    """What an import did, in terms a person can check.

    `run` is None when nothing was staged because nothing had changed. That is
    a real outcome, not a failure, and it deserves to be distinguishable from
    "staged a new version" rather than collapsed into it.
    """

    envelope: SourceEnvelope
    fetched: FetchedPage
    content_path: Path
    run: Optional[IngestionRun] = None
    reimport_of: Optional[str] = None
    unchanged: bool = False
    content_hash: Optional[str] = None
    staging_scope: Optional[str] = None

    def summary(self) -> dict[str, Any]:
        run = self.run
        return {
            "title": self.fetched.title,
            "notion_page_id": self.fetched.page_id,
            "external_ref": self.envelope.external_ref(),
            "run_id": run.run_id if run else self.reimport_of,
            "status": run.status.value if run else "UNCHANGED",
            "staging_scope": run.staging_scope.id if run else self.staging_scope,
            "segments": run.segment_count if run else None,
            "blocks": self.fetched.block_count,
            "content_hash": self.content_hash,
            "staged_bundle_path": run.staged_bundle_path if run else None,
            "unchanged_since_last_import": self.unchanged,
            "previous_run_id": self.reimport_of,
            "unsupported_blocks": self.fetched.unsupported_types,
            "warnings": list(self.fetched.warnings) + list(run.warnings if run else []),
        }


@dataclass
class ImportReport:
    """The outcome of importing a page and, optionally, its descendants.

    Counts are kept separate on purpose. "Imported 12 pages" while three
    failed on permissions is not a success, and a report that cannot say so
    is worse than no report — the person would activate a bundle believing it
    holds material it does not.
    """

    root_page_id: str
    results: list[ImportResult] = field(default_factory=list)
    failures: list[dict[str, Any]] = field(default_factory=list)
    skipped: list[dict[str, Any]] = field(default_factory=list)
    limit_reached: list[str] = field(default_factory=list)

    @property
    def imported(self) -> list[ImportResult]:
        return [r for r in self.results if not r.unchanged]

    @property
    def unchanged(self) -> list[ImportResult]:
        return [r for r in self.results if r.unchanged]

    @property
    def ok(self) -> bool:
        """False if anything failed or was cut short.

        A caller that only checks "did it return" would otherwise treat a
        partial traversal as a complete one.
        """
        return not self.failures and not self.limit_reached

    def summary(self) -> dict[str, Any]:
        return {
            "root_page_id": self.root_page_id,
            "ok": self.ok,
            "imported": len(self.imported),
            "unchanged": len(self.unchanged),
            "failed": len(self.failures),
            "skipped": len(self.skipped),
            "limit_reached": list(self.limit_reached),
            "pages": [r.summary() for r in self.results],
            "failures": list(self.failures),
            "skipped_detail": list(self.skipped),
        }


def default_cache_dir() -> Path:
    """Where fetched Notion text is materialized.

    The K-003A pipeline reads from a path, and LIVING-001 refused to have
    `to_ingestion_request()` write a temp file behind the caller's back. So
    the adapter writes it, deterministically by page id, where a person can
    open it and see exactly what Sai read.
    """
    return get_sai_root() / "data" / "connectors" / "notion"


class NotionAdapter:
    """Fetch → normalize → SourceEnvelope → staging."""

    def __init__(
        self,
        client: Optional[NotionClient] = None,
        *,
        owner: Optional[UniverseRef] = None,
        cache_dir: Optional[Path] = None,
        staging_root: Optional[Path] = None,
        max_depth: int = DEFAULT_MAX_DEPTH,
        max_blocks: int = DEFAULT_MAX_BLOCKS,
        max_child_depth: int = DEFAULT_MAX_CHILD_DEPTH,
        max_pages: int = DEFAULT_MAX_PAGES,
    ) -> None:
        self.client = client if client is not None else NotionClient()
        self.owner = owner or UniverseRef.default()
        self.cache_dir = Path(cache_dir) if cache_dir else default_cache_dir()
        self.staging_root = Path(staging_root) if staging_root else None
        self.max_depth = max(1, int(max_depth))
        self.max_blocks = max(1, int(max_blocks))
        self.max_child_depth = max(0, int(max_child_depth))
        self.max_pages = max(1, int(max_pages))
        self._workspace_scope: Optional[str] = None
        self._scope_resolved = False

    # -- fetch --------------------------------------------------------------

    def fetch_page(self, url_or_id: str) -> FetchedPage:
        page_id = parse_page_ref(url_or_id)
        page = self.client.retrieve_page(page_id)

        visited: set[str] = set()
        counter = {"blocks": 0, "truncated": False}
        warnings: list[str] = []
        blocks = self._children(page_id, depth=0, visited=visited, counter=counter, warnings=warnings)

        markdown = page_to_markdown(page, blocks)
        child_ids, child_titles = _child_pages(blocks)
        return FetchedPage(
            page_id=page_id,
            page=page,
            blocks=blocks,
            markdown=markdown,
            title=page_title(page),
            block_count=counter["blocks"],
            truncated=bool(counter["truncated"]),
            unsupported_types=collect_unsupported(blocks),
            warnings=warnings,
            child_page_ids=child_ids,
            child_page_titles=child_titles,
        )

    def _children(
        self,
        block_id: str,
        *,
        depth: int,
        visited: set[str],
        counter: dict[str, Any],
        warnings: list[str],
    ) -> list[dict[str, Any]]:
        """Recursive block fetch with a depth cap, a total cap, and cycle
        protection. Notion's synced blocks can genuinely point at an ancestor,
        so `visited` is not theoretical."""
        if depth >= self.max_depth:
            warnings.append(f"stopped at depth {self.max_depth}; deeper blocks were not read")
            return []
        if block_id in visited:
            return []
        visited.add(block_id)

        out: list[dict[str, Any]] = []
        for block in self.client.block_children(block_id):
            if counter["blocks"] >= self.max_blocks:
                counter["truncated"] = True
                warnings.append(
                    f"stopped after {self.max_blocks} blocks — this page is larger than one import"
                )
                break
            counter["blocks"] += 1
            child_id = str(block.get("id") or "")

            # A child_page is a REFERENCE. Descending into it is the surprise
            # recursive workspace import the ticket forbids.
            if block.get("has_children") and block.get("type") != "child_page" and child_id:
                block["_children"] = self._children(
                    child_id, depth=depth + 1, visited=visited, counter=counter, warnings=warnings
                )
            out.append(block)
        return out

    # -- envelope -----------------------------------------------------------

    def workspace_scope(self) -> Optional[str]:
        """The integration's own scope, used as `external_scope`.

        Best effort and cached: a failure here must not stop an import, since
        it is provenance detail rather than content.
        """
        if self._scope_resolved:
            return self._workspace_scope
        self._scope_resolved = True
        try:
            me = self.client.whoami()
        except NotionError:
            return None
        bot = me.get("bot") if isinstance(me.get("bot"), dict) else {}
        workspace = bot.get("workspace_id") or bot.get("workspace_name")
        self._workspace_scope = str(workspace) if workspace else None
        return self._workspace_scope

    def to_envelope(
        self,
        fetched: FetchedPage,
        *,
        parent_external_id: Optional[str] = None,
        root_external_id: Optional[str] = None,
        depth: int = 0,
    ) -> SourceEnvelope:
        page = fetched.page
        parent = page.get("parent") if isinstance(page.get("parent"), dict) else {}
        return SourceEnvelope(
            # Deterministic: the same page always produces the same envelope
            # id, so re-import is recognisable rather than a new lineage.
            envelope_id=f"env_notion_{fetched.page_id}",
            provider=SourceProvider.NOTION,
            owner=self.owner,
            external_id=fetched.page_id,
            external_scope=self.workspace_scope(),
            title=fetched.title,
            content=fetched.markdown,
            uri=str(page.get("url") or "") or None,
            created_at=_iso(page.get("created_time")),
            published_at=_iso(page.get("created_time")),
            retrieved_at=None,
            metadata={
                "notion_api_version": NOTION_VERSION,
                "notion_object": str(page.get("object") or "page"),
                "notion_parent": _parent_ref(parent),
                "notion_last_edited_time": _iso(page.get("last_edited_time")),
                "notion_archived": bool(page.get("archived") or page.get("in_trash")),
                "notion_public_url": str(page.get("public_url") or "") or None,
                "notion_block_count": fetched.block_count,
                "notion_unsupported_blocks": fetched.unsupported_types,
                "notion_truncated": fetched.truncated,
                # Lineage of an explicit tree import. Provider-specific,
                # so it lives here rather than on SourceEnvelope.
                "notion_parent_page_id": parent_external_id,
                "notion_root_page_id": root_external_id or fetched.page_id,
                "notion_depth": depth,
                "notion_child_page_ids": list(fetched.child_page_ids),
            },
        )

    def materialize(self, envelope: SourceEnvelope) -> tuple[SourceEnvelope, Path]:
        """Write the fetched text to a stable path and hand back a
        `content_ref` envelope the pipeline can read."""
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        path = self.cache_dir / f"{envelope.external_id}.md"
        # UTF-8, no BOM, LF. Explicit rather than platform default so the same
        # page produces the same bytes everywhere — a file whose bytes depend
        # on which machine wrote it cannot be compared or hashed later.
        path.write_text(envelope.content or "", encoding="utf-8", newline="\n")
        return (
            envelope.model_copy(update={"content": None, "content_ref": str(path)}),
            path,
        )

    # -- import -------------------------------------------------------------

    def import_page(
        self,
        url_or_id: str,
        *,
        parent_external_id: Optional[str] = None,
        root_external_id: Optional[str] = None,
        depth: int = 0,
    ) -> ImportResult:
        """One page, end to end. Stops at STAGING — never activates."""
        fetched = self.fetch_page(url_or_id)
        envelope = self.to_envelope(
            fetched,
            parent_external_id=parent_external_id,
            root_external_id=root_external_id,
            depth=depth,
        )
        previous = self._previous_import(envelope.external_id)

        # Hash before staging, using the pipeline's own primitives. Re-running
        # ingestion for identical content is not merely wasteful: the run id
        # is derived from the timestamp and the content hash, so importing an
        # unchanged page twice inside one second collides on the artifact
        # directory and fails with a message about run ids, which tells the
        # person nothing about what actually happened.
        content_hash = content_sha256(normalize_text(fetched.markdown))
        staged_envelope, path = self.materialize(envelope)

        if previous and previous.get("content_hash") == content_hash:
            return ImportResult(
                envelope=staged_envelope,
                fetched=fetched,
                content_path=path,
                run=None,
                reimport_of=previous.get("run_id"),
                unchanged=True,
                content_hash=content_hash,
                staging_scope=previous.get("staging_scope"),
            )

        request = staged_envelope.to_ingestion_request(
            source_type=IngestionSourceType.MARKDOWN
        )
        run = run_ingestion(request, staging_root=self.staging_root)
        if staged_envelope.external_id:
            self._record_import(staged_envelope.external_id, run)

        return ImportResult(
            envelope=staged_envelope,
            fetched=fetched,
            content_path=path,
            run=run,
            reimport_of=previous.get("run_id") if previous else None,
            unchanged=False,
            content_hash=run.content_hash,
            staging_scope=run.staging_scope.id,
        )

    def import_tree(
        self,
        url_or_id: str,
        *,
        include_child_pages: bool = False,
    ) -> ImportReport:
        """Import a page, and — only on explicit opt-in — its descendants.

        Each page becomes its OWN SourceEnvelope and its own ingestion run.
        Flattening a tree into one giant source would make every retrieved
        excerpt cite the parent, which is the wrong page for most of the text.

        Traversal is breadth-first from the selected root and enqueues only
        ids discovered as `child_page` blocks of pages already visited. There
        is no search, no workspace listing, and therefore no path out of the
        selected subtree — containment is structural, not a filter.
        """
        root_id = parse_page_ref(url_or_id)
        report = ImportReport(root_page_id=root_id)

        queue: list[tuple[str, int, Optional[str]]] = [(root_id, 0, None)]
        visited: set[str] = set()

        while queue:
            page_id, depth, parent_id = queue.pop(0)

            if page_id in visited:
                report.skipped.append(
                    {"page_id": page_id, "reason": "already imported in this run"}
                )
                continue
            if len(report.results) >= self.max_pages:
                report.skipped.append({"page_id": page_id, "reason": "page limit reached"})
                _note(report.limit_reached, f"page limit {self.max_pages} reached")
                continue
            visited.add(page_id)

            try:
                result = self.import_page(
                    page_id,
                    parent_external_id=parent_id,
                    root_external_id=root_id if depth else None,
                    depth=depth,
                )
            except (NotionError, NotionInputError, IngestionError) as exc:
                # One unreadable child must not discard the siblings already
                # fetched, and must not be reported as a success.
                report.failures.append(
                    {
                        "page_id": page_id,
                        "parent_page_id": parent_id,
                        "depth": depth,
                        "code": getattr(exc, "code", type(exc).__name__),
                        "error": str(exc),
                        "hint": getattr(exc, "hint", ""),
                    }
                )
                continue

            report.results.append(result)
            if result.fetched.truncated:
                _note(report.limit_reached, f"{page_id}: block limit reached")

            if not include_child_pages:
                continue
            children = result.fetched.child_page_ids
            if not children:
                continue
            if depth >= self.max_child_depth:
                _note(
                    report.limit_reached,
                    f"child depth {self.max_child_depth} reached — deeper pages were not imported",
                )
                continue
            for child_id in children:
                queue.append((child_id, depth + 1, page_id))

        return report

    def _previous_import(self, external_id: Optional[str]) -> Optional[dict[str, Any]]:
        """What we recorded the last time this exact page was imported.

        A sidecar beside the cached text, not a scan of K-003's staging
        artifacts. Identity is provider + external_id either way, but reading
        the pipeline's manifests would couple re-import detection to a file
        shape K-003 is free to change — and the failure mode of that coupling
        is silent: every import starts looking like a first import again.

        Losing the sidecar is harmless. It only costs the "unchanged" answer;
        lineage still lives in the envelope's external_id.
        """
        if not external_id:
            return None
        path = self._ledger_path(external_id)
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001 — a corrupt sidecar is not an import failure
            return None
        return data if isinstance(data, dict) else None

    def _ledger_path(self, external_id: str) -> Path:
        return self.cache_dir / f"{external_id}.import.json"

    def _record_import(self, external_id: str, run: IngestionRun) -> None:
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._ledger_path(external_id).write_text(
            json.dumps(
                {
                    "provider": SourceProvider.NOTION.value,
                    "external_id": external_id,
                    "run_id": run.run_id,
                    "content_hash": run.content_hash,
                    "staging_scope": run.staging_scope.id,
                    "staged_at": run.created_at,
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )


def _note(bucket: list[str], message: str) -> None:
    """Record a limit once. The same cap hit twenty times is one fact."""
    if message not in bucket:
        bucket.append(message)


def _child_pages(blocks: list[dict[str, Any]]) -> tuple[list[str], dict[str, str]]:
    """Child pages anywhere in this page's block tree.

    A `child_page` block's own id IS the page id it points at, so discovery
    costs nothing extra — and finding them here rather than by searching is
    what keeps a tree import confined to the selected page's descendants.
    """
    ids: list[str] = []
    titles: dict[str, str] = {}

    def walk(items: list[dict[str, Any]]) -> None:
        for item in items:
            if not isinstance(item, dict):
                continue
            if item.get("type") == "child_page":
                page_id = str(item.get("id") or "")
                if page_id and page_id not in titles:
                    ids.append(page_id)
                    body = item.get("child_page")
                    titles[page_id] = str(
                        (body or {}).get("title") if isinstance(body, dict) else ""
                    ) or "Untitled"
            children = item.get("_children")
            if isinstance(children, list):
                walk(children)

    walk(blocks)
    return ids, titles


def _parent_ref(parent: dict[str, Any]) -> Optional[str]:
    """Parent identity as a single readable reference.

    In this API generation a page's parent can be a data source rather than a
    database — `data_source_id` is checked first for exactly that reason.
    """
    for key in ("data_source_id", "database_id", "page_id", "block_id"):
        value = parent.get(key)
        if value:
            return f"{key.removesuffix('_id')}:{value}"
    if parent.get("type") == "workspace" or parent.get("workspace"):
        return "workspace"
    return None


def _iso(value: Any) -> Optional[str]:
    text = str(value or "").strip()
    return text or None


__all__ = [
    "DEFAULT_MAX_BLOCKS",
    "DEFAULT_MAX_CHILD_DEPTH",
    "DEFAULT_MAX_DEPTH",
    "DEFAULT_MAX_PAGES",
    "FetchedPage",
    "ImportReport",
    "ImportResult",
    "NotionAdapter",
    "NotionInputError",
    "default_cache_dir",
    "parse_page_ref",
]
