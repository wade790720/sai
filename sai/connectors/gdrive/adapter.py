"""DriveAdapter: a picked Drive file becomes a SourceEnvelope, then staged Knowledge.

    Drive file ──► DriveAdapter ──► SourceEnvelope ──► IngestionRequest ──► K-003A ──► STAGING

As in the Notion connector (LIVING-002A), everything Drive-shaped stops here,
provider detail lives in `metadata`, and the adapter grows no Knowledge. The
import route activates the staged run (ADR-138).

Reads Google Docs (exported as Markdown), PDF (text via the PDF reader of the
attachments, in its own process with a memory and a time limit, no OCR), plain text
and Markdown. Any other type fails with an error that names it.
"""

from __future__ import annotations

import hashlib
import sys
import time
from collections.abc import Callable, Iterable
from contextlib import suppress
from dataclasses import dataclass, field, replace
from itertools import accumulate
from pathlib import Path
from typing import Any

from sai.attachments import extract
from sai.attachments.models import LIMITS
from sai.cognition.source import SourceEnvelope, SourceProvider
from sai.cognition.universe import UniverseRef
from sai.connectors.cache import ConnectorCache
from sai.connectors.gdrive.client import FILE_ID_RE, DriveClient
from sai.connectors.gdrive.oauth import DriveError
from sai.knowledge.ingestion.models import IngestionSourceType
from sai.knowledge.ingestion.normalize import content_sha256, normalize_text
from sai.knowledge.ingestion.pipeline import default_staging_root, run_ingestion
from sai.knowledge.library_staging import StagedSources
from sai.knowledge.standing_grant import IMPORT_CONSENT

GOOGLE_DOC = "application/vnd.google-apps.document"
PDF = "application/pdf"
TEXT_TYPES = frozenset({"text/plain", "text/markdown", "text/x-markdown"})
SUPPORTED_TYPES = frozenset({GOOGLE_DOC, PDF, *TEXT_TYPES})
#: The memory limit of every PDF. Pages are not counted and text is never cut: `HeldOriginals` compares the whole text.
#: So a whole book gets the time that the pages of a scan get: 1,000 pages of Chinese take about a minute. More text
#: than this does not go into the memory of Sai, and the file is refused.
PDF_LIMITS = replace(
    LIMITS, pdf_max_pages=sys.maxsize, pdf_timeout_s=LIMITS.pdf_render_timeout_s, extract_max_chars=10_000_000
)
#: The reader did not run to its end for a reason outside the file. Another try can end well.
WORKER_FAILED = "pdf_worker_failed"


@dataclass
class FetchedFile:
    file_id: str
    meta: dict[str, Any]
    text: str
    warnings: list[str] = field(default_factory=list)
    sha256: str = ""

    @property
    def title(self) -> str:
        return str(self.meta.get("name") or "").strip() or "Untitled"

    @property
    def mime_type(self) -> str:
        return str(self.meta.get("mimeType") or "")


def parse_file_id(value: str) -> str:
    raw = str(value or "").strip()
    if not FILE_ID_RE.match(raw):
        raise DriveError("bad_file_id", "not a Google Drive file id", hint="pick the file in Google Picker")
    return raw


def _pdf_error(code: str) -> DriveError:
    name = {
        "PDF_INVALID": "pdf_unreadable",
        "PDF_ENCRYPTED": "pdf_encrypted",
        "PDF_TIMEOUT": "pdf_timeout",
        "PDF_TOO_COMPLEX": "pdf_too_complex",
    }.get(code, WORKER_FAILED)
    return DriveError(name, extract.REASONS.get(code, "the PDF could not be read"))


def pdf_text(data: bytes) -> str:
    result, _ = extract.run_pdf_worker(data, PDF_LIMITS)
    if not result.get("ok"):
        raise _pdf_error(str(result.get("code")))
    if result["out_of_memory"] or result["truncated"]:
        raise _pdf_error("PDF_TOO_COMPLEX")
    if result["failed_pages"]:
        raise _pdf_error("PDF_INVALID")
    text = "\n\n".join(p for page in result["pages"] if (p := page.strip()))
    if not text.strip():
        raise DriveError("pdf_no_text", "this PDF has no text layer (a scan?)", hint="Sai does not run OCR")
    return text


def read_text(mime: str, raw: bytes) -> str:
    """The text of a file as an import reads it. A Google Doc arrives as Markdown."""
    if mime == PDF:
        return pdf_text(raw)
    return raw.decode("utf-8" if mime == GOOGLE_DOC else "utf-8-sig", errors="replace")


def _line_ends(text: str) -> set[int]:
    """How many words stand before each line break."""
    return set(accumulate(len(line.split()) for line in text.splitlines()))


class HeldOriginals:
    """Finds the files from the computer that an older Drive import is a copy of. That import kept no SHA-256, but it
    kept the size of the file and the hash of its text: a held file of that size, read the way a Drive import reads
    it, gives the same hash. The text of a PDF may also have the same words with fewer line breaks than the
    normalized text the import kept: older pypdf versions put each cell of a table on its own line, and version 7 joins
    the cells of a row, so a real pair only loses line breaks. Where one version has a space and another has none, the
    two do not match and the Drive copy stays in use, because "陳美 玉珍" (two cells) and "陳美玉珍" (one) can be two
    documents. Accepted: another file of equal size with the same words and one more line can match. It asks Google
    nothing. `same_size` names the PDFs this leaves open, for the person to decide."""

    def __init__(self, blob_path: Callable[[str], Path], kept_file: Callable[[str, str], Path | None]) -> None:
        self._blob_path = blob_path
        self._kept_file = kept_file
        self._sizes: dict[str, str] = {}
        self._texts: dict[tuple[str, str], str] = {}
        #: When a file whose reading took too long is read again. Nothing waits for it twice in one request.
        self._again: dict[tuple[str, str], float] = {}

    def __call__(self, source: Any, shas: Iterable[str]) -> set[str]:
        metadata = source.metadata
        size, mime = str(metadata.get("gdrive_size") or ""), str(metadata.get("gdrive_mime_type") or "")
        found: set[str] = set()
        if not size or not metadata.get("content_hash"):
            return found
        for sha in dict.fromkeys(shas):
            try:
                if self._size(sha) != size:
                    continue
                text = self._text(sha, mime)
                if text and (content_sha256(text) == metadata["content_hash"] or self._reread(source.id, mime, text)):
                    found.add(sha)
            except (OSError, ValueError, MemoryError):  # a file that is locked now is tried again the next time
                continue
        return found

    def same_size(self, source: Any, shas: Iterable[str]) -> set[str]:
        """The PDFs from the computer with the size of this PDF from Drive."""
        size = str(source.metadata.get("gdrive_size") or "")
        if not size or source.metadata.get("gdrive_mime_type") != PDF:
            return set()
        found: set[str] = set()
        for sha in shas:
            with suppress(OSError):  # a file that is locked now is tried again the next time
                if self._size(sha) == size and self._is_pdf(sha):
                    found.add(sha)
        return found

    def _is_pdf(self, sha: str) -> bool:
        """A PDF names itself near its start; readers allow other bytes before that."""
        with self._blob_path(sha).open("rb") as file:
            return b"%PDF-" in file.read(1024)

    def _size(self, sha: str) -> str:
        if sha not in self._sizes:
            self._sizes[sha] = str(self._blob_path(sha).stat().st_size)
        return self._sizes[sha]

    def _reread(self, source_id: str, mime: str, text: str) -> bool:
        kept = self._kept_file(source_id, "normalized.txt") if mime == PDF else None
        if kept is None:
            return False
        old = kept.read_text(encoding="utf-8")
        return old.split() == text.split() and _line_ends(text) <= _line_ends(old)

    def _text(self, sha: str, mime: str) -> str:
        if (sha, mime) not in self._texts:
            if time.monotonic() < self._again.get((sha, mime), 0):
                return ""
            raw = self._blob_path(sha).read_bytes()
            try:
                self._texts[sha, mime] = normalize_text(read_text(mime, raw))
            except DriveError as exc:
                if exc.code == WORKER_FAILED:  # tried again the next time
                    return ""
                if exc.code == "pdf_timeout":  # a busy computer, maybe: this says nothing about the file
                    self._again[sha, mime] = time.monotonic() + PDF_LIMITS.pdf_timeout_s
                    return ""
                self._texts[sha, mime] = ""
        return self._texts[sha, mime]


class DriveAdapter:
    """Fetch a picked file and stage it as a SourceEnvelope. It never activates."""

    def __init__(
        self,
        client: DriveClient,
        *,
        owner: UniverseRef | None = None,
        cache_dir: Path | None = None,
        staging_root: Path | None = None,
    ) -> None:
        self.client = client
        self.owner = owner or UniverseRef.default()
        self._cache = ConnectorCache("gdrive", cache_dir=cache_dir, workspace_id=self.owner.workspace_id)
        self.staging_root = Path(staging_root) if staging_root else None

    def fetch(self, file_id: str) -> FetchedFile:
        file_id = parse_file_id(file_id)
        meta = self.client.metadata(file_id)
        mime = str(meta.get("mimeType") or "")
        if meta.get("trashed"):
            raise DriveError("trashed", "this file is in the Drive trash", hint="restore it first")
        if mime not in SUPPORTED_TYPES:
            raise DriveError(
                "unsupported_type",
                f"Sai reads Google Docs, PDF and plain text, not {mime or 'this file type'}",
                status=415,
            )
        warnings: list[str] = []
        raw = self.client.export(file_id, "text/markdown") if mime == GOOGLE_DOC else self.client.download(file_id)
        text = read_text(mime, raw)
        if mime in TEXT_TYPES and "�" in text:
            warnings.append("some bytes were not UTF-8 and were replaced")
        if not text.strip():
            raise DriveError("empty", "this file has no text")
        return FetchedFile(file_id, meta, text, warnings, hashlib.sha256(raw).hexdigest())

    def to_envelope(self, fetched: FetchedFile) -> SourceEnvelope:
        meta = fetched.meta
        parents = got if isinstance(got := meta.get("parents"), list) else []
        owners = got if isinstance(got := meta.get("owners"), list) else []
        return SourceEnvelope(
            envelope_id=f"env_gdrive_{fetched.file_id}",
            provider=SourceProvider.GOOGLE_DRIVE,
            owner=self.owner,
            external_id=fetched.file_id,
            external_scope=f"folder:{parents[0]}" if parents else None,
            title=fetched.title,
            content=fetched.text,
            uri=str(meta.get("webViewLink") or "") or None,
            authors=[str(o.get("displayName")) for o in owners if isinstance(o, dict) and o.get("displayName")],
            created_at=meta.get("createdTime"),
            published_at=meta.get("createdTime"),
            metadata={
                "gdrive_mime_type": fetched.mime_type,
                "gdrive_modified_time": meta.get("modifiedTime"),
                "gdrive_size": meta.get("size"),
                # The person's choice about a file is about its bytes, wherever a copy came from.
                "original_sha256": fetched.sha256,
            },
        )

    def import_file(self, file_id: str, *, consent: str | None = None, added_mark: str = "") -> dict[str, Any]:
        """One file, end to end. `consent`: the standing consent in force when the person picked the file. `added_mark`
        is the mark made then (`ShelfMarks.new`). Unchanged content stages nothing; its answer then has the
        `original_sha256`, for a run from before that was kept, and `same_bytes` when a PDF did not change since that
        run. A new version names the one before it in its metadata."""
        fetched = self.fetch(file_id)
        envelope = self.to_envelope(fetched)
        envelope.metadata[IMPORT_CONSENT] = consent
        previous = self._cache.previous(fetched.file_id)
        content_hash = content_sha256(normalize_text(fetched.text))
        path = self._cache.write(fetched.file_id, fetched.text)
        if previous and previous.get("run_id"):
            envelope.metadata["gdrive_revision_of"] = f"source.ingest.{previous['run_id']}"
        staged = envelope.model_copy(update={"content": None, "content_ref": str(path)})
        summary = {
            "file_id": fetched.file_id,
            "title": fetched.title,
            "mime_type": fetched.mime_type,
            "external_ref": staged.external_ref(),
            "warnings": fetched.warnings,
        }
        if previous and (previous.get("content_hash") == content_hash or self._same_file(previous, fetched)):
            picked = previous.get("picked_sha256") or []
            if fetched.sha256 not in picked:
                self._cache.record(fetched.file_id, {**previous, "picked_sha256": [*picked, fetched.sha256]})
            return {
                **summary,
                "status": "UNCHANGED",
                "run_id": previous.get("run_id"),
                "staging_scope": previous.get("staging_scope"),
                "original_sha256": fetched.sha256,
                "same_bytes": fetched.mime_type == PDF and self._unmoved(self._kept(previous), fetched),
            }

        source_type = IngestionSourceType.MARKDOWN if fetched.mime_type != PDF else IngestionSourceType.TEXT
        run = run_ingestion(staged.to_ingestion_request(source_type=source_type), staging_root=self.staging_root)
        self._cache.record(
            fetched.file_id,
            {
                "run_id": run.run_id,
                "content_hash": run.content_hash,
                "staging_scope": run.staging_scope.id,
                "staged_at": run.created_at,
                "added_mark": added_mark,
                "title": fetched.title,
                "mime_type": fetched.mime_type,
                "picked_sha256": [fetched.sha256],
            },
        )
        return {
            **summary,
            "status": run.status.value,
            "run_id": run.run_id,
            "staging_scope": run.staging_scope.id,
            "segments": run.segment_count,
            "warnings": fetched.warnings + list(run.warnings),
        }

    def _same_file(self, previous: dict[str, Any], fetched: FetchedFile) -> bool:
        """Whether the last import read this same file. Another pypdf puts other spaces in the text of one PDF, so the
        bytes decide; for an import that kept no SHA-256, the size and the time of the last change on Drive do."""
        kept = self._kept(previous)
        known = {*(previous.get("picked_sha256") or []), kept.get("original_sha256")} - {None}
        if known:
            return fetched.sha256 in known
        return self._unmoved(kept, fetched)

    def _kept(self, previous: dict[str, Any]) -> dict[str, Any]:
        """The metadata of the source that the last import staged."""
        root = self.staging_root or default_staging_root()
        source = StagedSources(self.owner.workspace_id, root).source(f"source.ingest.{previous.get('run_id')}")
        return source.metadata if source else {}

    @staticmethod
    def _unmoved(kept: dict[str, Any], fetched: FetchedFile) -> bool:
        """Whether the size and the time of the last change on Drive are the ones that the last import kept."""
        was = (kept.get("gdrive_size"), kept.get("gdrive_modified_time"))
        return all(was) and was == (fetched.meta.get("size"), fetched.meta.get("modifiedTime"))

    def imports(self) -> list[dict[str, Any]]:
        """The latest import of each file, this Workspace's only (ADR-062), newest first."""
        keys = ("external_id", "title", "mime_type", "run_id", "staged_at", "added_mark", "picked_sha256")
        out = [{k: record.get(k) for k in keys} for record in self._cache.latest()]
        return sorted(out, key=lambda r: str(r.get("staged_at") or ""), reverse=True)
