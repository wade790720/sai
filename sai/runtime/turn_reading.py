"""What a turn reads besides retrieval: Read-Now links, attachments, images.

SaiCore forwards to this service (SAI-274). It reads core state through `self.core` at call
time, so a test that swaps a core attribute or `core.handle` still takes effect.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from sai.attachments import AttachmentError
from sai.attachments import reading as file_reading
from sai.runtime.cognition_job import JOB_PENDING, JOB_RUNNING
from sai.runtime.events import EntityRef, RuntimeEventType
from sai.runtime.read_now import link_kind
from sai.runtime.schema import SaiRequest, SaiRun

if TYPE_CHECKING:
    from sai.runtime.core import SaiCore


class TurnReading:
    def __init__(self, core: SaiCore) -> None:
        self.core = core

    def _read_now(self, run: SaiRun, request: SaiRequest) -> list[Any]:
        """RUNTIME-CHAT-002: events fire only around a real fetch, so a link merely
        mentioned emits nothing. They carry safe metadata, never the page text."""
        if self.core.read_now is None:
            return []
        intent = self.core.read_now.detect(request.input or "")
        if not intent.should_read:
            return []
        sources = []
        for url in intent.urls:
            kind = link_kind(url)
            ref = EntityRef(type="source", id=f"read.{kind}")
            self.core._emit_event(
                run,
                RuntimeEventType.SOURCE_READ_STARTED,
                status="ok",
                entity_ref=ref,
                kind=kind,
                intent=intent.reason,
            )
            source = self.core.read_now.read(url, run_id=run.run_id, workspace_id=self.core.workspace_id)
            failed = source.status == "FAILED"
            self.core._emit_event(
                run,
                RuntimeEventType.SOURCE_READ_FAILED if failed else RuntimeEventType.SOURCE_READ_COMPLETED,
                status="error" if failed else "ok",
                entity_ref=ref,
                kind=source.kind,
                host=source.host,
                read_status=source.status,
                failure_code=source.failure_code,
                chars=len(source.text),
                truncated=source.truncated,
                transcript=bool(source.transcript),
                authority=source.authority,
                elapsed_ms=source.elapsed_ms,
            )
            sources.append(source)
        return sources

    def _read_attachments(self, run: SaiRun, request: SaiRequest) -> list[Any]:
        """RUNTIME-CHAT-003B: each id is resolved again here, whoever called. source.extract.*
        events fire only for an extraction this turn ran, and never carry a file name or its text."""
        reads = []
        for summary in (request.metadata or {}).get("attachments") or []:
            try:
                rec = self.core.attachments.resolve(summary.get("attachment_id"), self.core.workspace_id)
            except AttachmentError as exc:
                reads.append(file_reading.unavailable(summary, exc.code))
                continue
            if not self.core.attachments.readable(rec):
                reads.append(file_reading.file_read(rec, None, reused=False, image=True))
                continue
            snap = self.core.attachments.cached_snapshot(rec)
            reused = snap is not None
            if snap is None and self.core.attachments.is_image(rec):
                reads.append(self._read_image(run, rec, request))
                continue
            if snap is None:
                ref = EntityRef(type="source", id=f"extract.{rec.kind}")
                self.core._emit_event(
                    run,
                    RuntimeEventType.SOURCE_EXTRACT_STARTED,
                    status="ok",
                    entity_ref=ref,
                    kind=rec.kind,
                    size=rec.size,
                )
                snap = self.core.attachments.extract(rec)
                ok = snap.status == "READY"
                self.core._emit_event(
                    run,
                    RuntimeEventType.SOURCE_EXTRACT_COMPLETED if ok else RuntimeEventType.SOURCE_EXTRACT_FAILED,
                    status="ok" if ok else "error",
                    entity_ref=ref,
                    kind=rec.kind,
                    extract_status=snap.status,
                    failure_code=snap.failure_code,
                    method=snap.method,
                    chars=len(snap.text),
                    page_count=snap.page_count,
                    truncated=snap.truncated,
                    elapsed_ms=snap.elapsed_ms,
                )
            reads.append(file_reading.file_read(rec, snap, reused=reused))
        return reads

    def _read_image(self, run: SaiRun, rec: Any, request: SaiRequest) -> Any:
        """RUNTIME-CHAT-003C: with no eligible route the image stays unread and no event fires.
        Events name the provider, model and egress host that got the image, never its bytes, EXIF or a path."""
        egress = self.core.attachments.vision.disclosure()
        if egress is None:
            return file_reading.file_read(rec, None, reused=False, failure="VISION_PROVIDER_UNAVAILABLE")
        # RUNTIME-CHAT-003D: the image leaves this machine only for a route the person approved for
        # this message. Without that approval, or if the route changed since, nothing is sent.
        consent = (request.metadata or {}).get("vision_consent")
        approved = self.core.attachments.vision.approved_routes(self.core.attachments.vision.eligible(), consent)
        if not approved:
            code = "VISION_ROUTE_CHANGED" if consent else "VISION_CONSENT_REQUIRED"
            return file_reading.file_read(rec, None, reused=False, failure=code)
        egress = approved[0]
        ref = EntityRef(type="source", id=f"vision.{rec.kind}")
        self.core._emit_event(
            run,
            RuntimeEventType.IMAGE_EXTRACT_STARTED,
            status="ok",
            entity_ref=ref,
            kind=rec.kind,
            size=rec.size,
            **egress,
        )
        snap = self.core.attachments.extract(rec, approved=approved)
        ok = snap.status == "READY"
        v = snap.vision or {}
        self.core._emit_event(
            run,
            RuntimeEventType.IMAGE_EXTRACT_COMPLETED if ok else RuntimeEventType.IMAGE_EXTRACT_FAILED,
            status="ok" if ok else "error",
            entity_ref=ref,
            kind=rec.kind,
            provider=v.get("provider") or egress["provider"],
            model=v.get("model") or egress["model"],
            egress_hosts=sorted({a["egress_host"] for a in v.get("attempts") or [] if a.get("sent")}),
            failure_code=snap.failure_code,
            image_kind=v.get("image_kind"),
            ocr_state=v.get("ocr_state"),
            ocr_chars=len(snap.text),
            description_chars=len(snap.description),
            sanitized_bytes=(v.get("sanitized") or {}).get("bytes"),
            elapsed_ms=snap.elapsed_ms,
        )
        return file_reading.file_read(rec, snap, reused=False)

    def _referenced_snapshots(self) -> set[tuple[str, str]]:
        records = self.core.attachments.store.records
        if self.core.attachments.store.persist and not (
            getattr(self.core.growth.candidates, "_persist", True)
            and getattr(self.core.cognition_jobs, "_persist", True)
        ):
            raise RuntimeError("snapshot references cannot be judged from in-memory stores")
        refs: list[tuple[Any, Any]] = []
        # Jobs first: a job writes its Candidate before it finishes, so one that
        # finishes between the two reads is still seen as a Candidate.
        for job in self.core.cognition_jobs.list_recent(limit=1_000_000):
            if job.status in (JOB_PENDING, JOB_RUNNING):
                refs += [
                    (b.get("attachment_id"), b.get("snapshot_version"))
                    for b in job.knowledge_basis
                    if b.get("attachment")
                ]
        for c in self.core.growth.candidates.list(limit=1_000_000):
            for snap in [
                (c.provenance or {}).get("source_snapshot"),
                *((c.metadata or {}).get("source_snapshots") or []),
            ]:
                if snap:
                    refs.append((snap.get("attachment_id"), snap.get("snapshot_version")))
        out: set[tuple[str, str]] = set()
        for attachment_id, version in refs:
            rec = records.get(str(attachment_id or ""))
            if rec is not None and version:
                out.add((rec.sha256, str(version)))
        return out
