"""DriveAdapter — a picked Drive file becomes a SourceEnvelope, then staged Knowledge.

    Drive file ──► DriveAdapter ──► SourceEnvelope ──► IngestionRequest ──► K-003A ──► STAGING

The same shape as the Notion connector (LIVING-002A): everything Drive-shaped
stops here, provider detail lives in `metadata`, and an import grows no
Knowledge. Only the person's own Activate (`POST /v1/knowledge/<run>/activate`)
turns a staged run into Workspace Knowledge.

Read: Google Docs (exported as Markdown), PDF (text via pypdf, no OCR) and
plain text / Markdown. Anything else is refused by name, never skipped silently.
"""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from sai.cognition.source import SourceEnvelope, SourceProvider
from sai.cognition.universe import UniverseRef
from sai.connectors.cache import ConnectorCache, connector_cache_dir
from sai.connectors.gdrive.client import FILE_ID_RE, DriveClient
from sai.connectors.gdrive.oauth import DriveError
from sai.knowledge.ingestion.models import IngestionSourceType
from sai.knowledge.ingestion.normalize import content_sha256, normalize_text
from sai.knowledge.ingestion.pipeline import run_ingestion

GOOGLE_DOC = "application/vnd.google-apps.document"
PDF = "application/pdf"
TEXT_TYPES = frozenset({"text/plain", "text/markdown", "text/x-markdown"})
SUPPORTED_TYPES = frozenset({GOOGLE_DOC, PDF, *TEXT_TYPES})


@dataclass
class FetchedFile:
    file_id: str
    meta: dict[str, Any]
    text: str
    warnings: list[str] = field(default_factory=list)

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


def pdf_text(data: bytes) -> str:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise DriveError("pdf_encrypted", "this PDF is password-protected", hint="remove the password, then import again")
        pages = [(page.extract_text() or "").strip() for page in reader.pages]
    except (PdfReadError, ValueError) as exc:
        raise DriveError("pdf_unreadable", f"this PDF could not be read: {exc}") from exc
    text = "\n\n".join(p for p in pages if p)
    if not text.strip():
        raise DriveError("pdf_no_text", "this PDF has no text layer (a scan?)", hint="Sai does not run OCR")
    return text


class DriveAdapter:
    """Fetch → text → SourceEnvelope → staging. Never activates."""

    def __init__(
        self,
        client: DriveClient,
        *,
        owner: Optional[UniverseRef] = None,
        cache_dir: Optional[Path] = None,
        staging_root: Optional[Path] = None,
    ) -> None:
        self.client = client
        self.owner = owner or UniverseRef.default()
        self._cache = ConnectorCache("gdrive", cache_dir=Path(cache_dir) if cache_dir else connector_cache_dir("gdrive"))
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
        if mime == GOOGLE_DOC:
            text = self.client.export(file_id, "text/markdown").decode("utf-8", errors="replace")
        elif mime == PDF:
            text = pdf_text(self.client.download(file_id))
        else:
            raw = self.client.download(file_id)
            text = raw.decode("utf-8-sig", errors="replace")
            if "�" in text:
                warnings.append("some bytes were not UTF-8 and were replaced")
        if not text.strip():
            raise DriveError("empty", "this file has no text")
        return FetchedFile(file_id=file_id, meta=meta, text=text, warnings=warnings)

    def to_envelope(self, fetched: FetchedFile) -> SourceEnvelope:
        meta = fetched.meta
        parents = meta.get("parents") if isinstance(meta.get("parents"), list) else []
        owners = meta.get("owners") if isinstance(meta.get("owners"), list) else []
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
            },
        )

    def import_file(self, file_id: str) -> dict[str, Any]:
        """One file, end to end. Unchanged content stages nothing."""
        fetched = self.fetch(file_id)
        envelope = self.to_envelope(fetched)
        previous = self._cache.previous(fetched.file_id)
        content_hash = content_sha256(normalize_text(fetched.text))
        path = self._cache.write(fetched.file_id, fetched.text)
        staged = envelope.model_copy(update={"content": None, "content_ref": str(path)})
        summary = {
            "file_id": fetched.file_id,
            "title": fetched.title,
            "mime_type": fetched.mime_type,
            "external_ref": staged.external_ref(),
            "warnings": fetched.warnings,
        }
        if previous and previous.get("content_hash") == content_hash:
            return {**summary, "status": "UNCHANGED", "run_id": previous.get("run_id"),
                    "staging_scope": previous.get("staging_scope")}

        source_type = IngestionSourceType.MARKDOWN if fetched.mime_type != PDF else IngestionSourceType.TEXT
        run = run_ingestion(staged.to_ingestion_request(source_type=source_type), staging_root=self.staging_root)
        self._cache.record(
            fetched.file_id,
            {
                "run_id": run.run_id,
                "content_hash": run.content_hash,
                "staging_scope": run.staging_scope.id,
                "staged_at": run.created_at,
                "title": fetched.title,
                "mime_type": fetched.mime_type,
                "workspace_id": self.owner.workspace_id,
            },
        )
        return {**summary, "status": run.status.value, "run_id": run.run_id,
                "staging_scope": run.staging_scope.id, "segments": run.segment_count,
                "warnings": fetched.warnings + list(run.warnings)}

    def imports(self) -> list[dict[str, Any]]:
        """The latest import of each file, this Workspace's only (ADR-062), newest first."""
        out = []
        for ledger in self._cache.dir.glob("*.import.json"):
            record = self._cache.previous(ledger.name[: -len(".import.json")])
            if record and record.get("workspace_id", "workspace.local-default") == self.owner.workspace_id:
                out.append({k: record.get(k) for k in ("external_id", "title", "mime_type", "run_id", "staged_at")})
        return sorted(out, key=lambda r: str(r.get("staged_at") or ""), reverse=True)
