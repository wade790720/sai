"""NotebookLM bridge — import the curation, not the conclusions.

WHAT NOTEBOOKLM ACTUALLY OFFERS
-------------------------------
Consumer NotebookLM has no public API. The programmatic surface that exists
belongs to the Enterprise / pre-GA product, which is a different thing from
the notebook in someone's browser. So this bridge reverse-engineers nothing,
scrapes nothing, automates no browser and reads no cookies. It works on
material the person exports or writes down themselves.

That is less of a compromise than it sounds, because the valuable part of a
notebook is usually not machine-readable anyway:

    "These ten interviews, three PDFs and my notes are about one subject."

That judgement is what a SourceCollection captures. NotebookLM's generated
answer is NOT the valuable part, and this module goes out of its way to keep
it from being mistaken for one.

    NotebookLM notebook
            │
      manifest / export folder        (the person provides this)
            │
      SourceCollection ───┬── YouTube members     → pending until a transcript exists
                          ├── local text members  → staged through K-003A
                          ├── URL members         → recorded, unresolved
                          └── notes               → SYNTHESIS, never ORIGINAL

ORIGINAL vs SYNTHESIS
---------------------
A NotebookLM summary of an interview is not the interview. Marking it is not
a nicety: Sai's grounding contract lets it quote a Source exactly, and a
summary quoted as if it were the transcript would put invented wording in a
real person's mouth. So synthesis has to be named explicitly by the person
(`--note`), never guessed from a filename — a heuristic that is right most of
the time is how the one that matters gets mislabelled.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from sai.cognition.collection import (
    CollectionMember,
    MemberOrigin,
    MemberState,
    SourceCollection,
    SourceCollectionStore,
)
from sai.cognition.source import SourceEnvelope, SourceProvider
from sai.cognition.universe import UniverseRef
from sai.connectors.cache import ConnectorCache
from sai.connectors.youtube.client import YouTubeInputError, canonical_url, parse_video_ref
from sai.knowledge.ingestion.models import IngestionSourceType
from sai.knowledge.ingestion.normalize import content_sha256, normalize_text
from sai.knowledge.ingestion.pipeline import IngestionError, run_ingestion
from sai.knowledge.models import SourceKind

TEXT_SUFFIXES = {".md", ".markdown", ".txt"}
_URL_RE = re.compile(r"https?://[^\s<>()\[\]\"']+")
_YOUTUBE_HINT = re.compile(r"(youtube\.com|youtu\.be)", re.I)


class NotebookLMError(ValueError):
    """Raised when a notebook input cannot be accepted."""

    def __init__(self, message: str, *, hint: str = "") -> None:
        super().__init__(message)
        self.hint = hint


@dataclass
class NotebookImportReport:
    """What the bridge did, per member.

    Nothing here collapses a partial import into a success. A notebook whose
    ten interviews arrived as ten pending references is a real outcome and
    must read as one.
    """

    collection: SourceCollection
    staged_runs: list[Any] = field(default_factory=list)
    failures: list[dict[str, Any]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.failures

    def summary(self) -> dict[str, Any]:
        counts = self.collection.counts()
        return {
            "collection_id": self.collection.id,
            "title": self.collection.title,
            "ok": self.ok,
            **counts,
            "failed": len(self.failures),
            "failures": list(self.failures),
            "members": [
                {
                    "title": m.title,
                    "ref": m.ref,
                    "provider": m.provider.value,
                    "state": m.state.value,
                    "origin": m.origin.value,
                    "note": m.note,
                }
                for m in self.collection.members
            ],
        }


class NotebookLMBridge:
    """Turn an exported notebook into a SourceCollection plus staged Sources."""

    def __init__(
        self,
        *,
        owner: Optional[UniverseRef] = None,
        collections: Optional[SourceCollectionStore] = None,
        cache_dir: Optional[Path] = None,
        staging_root: Optional[Path] = None,
    ) -> None:
        self.owner = owner or UniverseRef.default()
        self.collections = (
            collections if collections is not None else SourceCollectionStore()
        )
        self.cache = ConnectorCache("notebooklm", cache_dir=cache_dir)
        self.staging_root = Path(staging_root) if staging_root else None

    # -- entry point --------------------------------------------------------

    def import_notebook(
        self,
        path: Path,
        *,
        title: Optional[str] = None,
        notes: Optional[list[Path]] = None,
    ) -> NotebookImportReport:
        """`path` is a folder of exports, or one manifest file listing sources.

        Both are things a person can produce by hand today. Neither requires
        NotebookLM to grow an API.
        """
        target = Path(path)
        if not target.exists():
            raise NotebookLMError(
                f"no such notebook export: {target}",
                hint="export the notebook's sources to a folder, or write a manifest file listing them",
            )

        note_paths = {p.resolve() for p in (notes or [])}
        export_path = str(target.resolve())
        # One notebook is one collection. Re-importing must update it rather
        # than leave a second collection describing the same shelf of books.
        existing = self.collections.find_by_provenance("export_path", export_path)
        collection = SourceCollection(
            id=existing.id if existing else SourceCollection(
                title="_", owner=self.owner
            ).id,
            title=title or (existing.title if existing else _default_title(target)),
            provider=SourceProvider.NOTEBOOKLM,
            owner=self.owner,
            provenance={
                "origin": "NOTEBOOKLM_EXPORT",
                "export_path": export_path,
                "api_used": None,
                "api_note": (
                    "consumer NotebookLM has no public API; this collection was "
                    "assembled from material the person exported"
                ),
            },
        )
        report = NotebookImportReport(collection=collection)

        files = self._files_for(target)
        for file_path in files:
            is_note = file_path.resolve() in note_paths
            try:
                self._add_file(
                    collection, report, file_path, is_note=is_note, export_root=target
                )
            except (NotebookLMError, IngestionError, OSError) as exc:
                report.failures.append({"ref": str(file_path), "error": str(exc)})

        for file_path in files:
            self._add_referenced_urls(collection, file_path)

        self.collections.append(collection)
        return report

    # -- members ------------------------------------------------------------

    def _files_for(self, target: Path) -> list[Path]:
        if target.is_file():
            return [target]
        found = sorted(
            p for p in target.rglob("*") if p.is_file() and p.suffix.lower() in TEXT_SUFFIXES
        )
        if not found:
            raise NotebookLMError(
                f"no .md or .txt files in {target}",
                hint=(
                    "K-003A ingests text and Markdown. Export the notebook's "
                    "sources as Markdown, or convert PDFs to text first."
                ),
            )
        return found

    def _add_file(
        self,
        collection: SourceCollection,
        report: NotebookImportReport,
        path: Path,
        *,
        is_note: bool,
        export_root: Path,
    ) -> None:
        text = path.read_text(encoding="utf-8")
        if not text.strip():
            raise NotebookLMError(f"empty file: {path}")

        origin = MemberOrigin.SYNTHESIS if is_note else MemberOrigin.ORIGINAL
        external_id = _member_id(export_root, path)
        envelope = SourceEnvelope(
            envelope_id=f"env_notebooklm_{external_id}",
            provider=SourceProvider.NOTEBOOKLM,
            owner=self.owner,
            external_id=external_id,
            external_scope=collection.id,
            title=_title_of(text, path),
            source_kind=SourceKind.OTHER if is_note else SourceKind.ARTICLE,
            content=text,
            metadata={
                "collection_id": collection.id,
                "collection_title": collection.title,
                "notebooklm_origin": origin.value,
                "notebooklm_export_file": path.name,
                # The distinction Sai's grounding contract depends on. A
                # summary must never be quotable as the thing it summarizes.
                "is_generated_synthesis": is_note,
                "synthesis_note": (
                    "NotebookLM-generated synthesis — NOT the original source"
                    if is_note
                    else None
                ),
            },
        )

        cache_path = self.cache.write(external_id, text)
        staged = envelope.model_copy(update={"content": None, "content_ref": str(cache_path)})
        previous = self.cache.previous(external_id)
        content_hash = content_sha256(normalize_text(text))

        if previous and previous.get("content_hash") == content_hash:
            collection.members.append(
                CollectionMember(
                    ref=staged.external_ref() or external_id,
                    title=staged.title,
                    provider=SourceProvider.NOTEBOOKLM,
                    state=MemberState.UNCHANGED,
                    origin=origin,
                    external_id=external_id,
                    run_id=previous.get("run_id"),
                    note="content identical to the previous import",
                )
            )
            return

        run = run_ingestion(
            staged.to_ingestion_request(source_type=IngestionSourceType.MARKDOWN),
            staging_root=self.staging_root,
        )
        self.cache.record(
            external_id,
            {"run_id": run.run_id, "content_hash": run.content_hash, "staged_at": run.created_at},
        )
        report.staged_runs.append(run)
        collection.members.append(
            CollectionMember(
                ref=staged.external_ref() or external_id,
                title=staged.title,
                provider=SourceProvider.NOTEBOOKLM,
                state=MemberState.IMPORTED,
                origin=origin,
                external_id=external_id,
                run_id=run.run_id,
                metadata={"staging_scope": run.staging_scope.id},
            )
        )

    def _add_referenced_urls(self, collection: SourceCollection, path: Path) -> None:
        """URLs written in the export are members too.

        A YouTube link becomes a PENDING member with its real video id, so the
        collection knows what is missing and a later `sai youtube import` of
        that video joins the same collection rather than starting a stranger.
        Any other URL is UNRESOLVED — recorded, because a notebook that lists
        twelve sources should not silently become a collection of four.
        """
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            return
        seen = {m.ref for m in collection.members}
        for url in _URL_RE.findall(text):
            url = url.rstrip(".,);]")
            if _YOUTUBE_HINT.search(url):
                try:
                    video_id = parse_video_ref(url)
                except YouTubeInputError:
                    continue
                ref = f"youtube:{video_id}"
                if ref in seen:
                    continue
                seen.add(ref)
                collection.members.append(
                    CollectionMember(
                        ref=ref,
                        title=f"YouTube video {video_id}",
                        provider=SourceProvider.YOUTUBE,
                        state=MemberState.PENDING,
                        external_id=video_id,
                        uri=canonical_url(video_id),
                        note=(
                            "listed in the notebook; import its transcript with "
                            f"`sai youtube import {canonical_url(video_id)} --transcript <file>`"
                        ),
                    )
                )
            else:
                if url in seen:
                    continue
                seen.add(url)
                collection.members.append(
                    CollectionMember(
                        ref=url,
                        title=url,
                        provider=SourceProvider.WEB,
                        state=MemberState.UNRESOLVED,
                        uri=url,
                        note="referenced by the notebook; Sai cannot fetch web pages yet",
                    )
                )


def _member_id(export_root: Path, path: Path) -> str:
    """Stable identity for an exported file.

    NotebookLM gives no per-source id, so the most stable thing available is
    where the file sits in the export. Deriving it from the collection's uuid
    instead — which is what the first version did — meant every re-import of
    the same notebook opened an unrelated source lineage, and "is this the
    same document, updated?" became unanswerable.
    """
    root = export_root if export_root.is_dir() else export_root.parent
    try:
        relative = path.resolve().relative_to(root.resolve())
    except ValueError:
        relative = Path(path.name)
    scope = _slug(root.name) or "notebook"
    return f"nb.{scope}.{_slug(relative.as_posix())}"


def _default_title(target: Path) -> str:
    return target.stem.replace("_", " ").replace("-", " ").strip() or "NotebookLM collection"


def _title_of(text: str, path: Path) -> str:
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            candidate = stripped.lstrip("#").strip()
            if candidate:
                return candidate
        if stripped:
            break
    return path.stem.replace("_", " ").strip() or path.name


def _slug(text: str) -> str:
    out = "".join(c if (c.isalnum() or c in "._-") else "_" for c in str(text).strip().lower())
    return out.strip("_") or "member"


__all__ = ["NotebookImportReport", "NotebookLMBridge", "NotebookLMError"]
