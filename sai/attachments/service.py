"""Attachment intake (RUNTIME-CHAT-003A): the use case between HTTP and disk.

    bounded network stream -> server-named temp file (+ SHA-256 while it
    streams) -> type from the bytes -> per-type byte / pixel limits ->
    atomic, content-addressed finalize -> scoped attachment record

Uploaded != read. Nothing here opens a document for its meaning, calls a
model, or touches Knowledge.
"""

from __future__ import annotations

import hashlib
import logging
import threading
import time
import unicodedata
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterator, Optional

from sai.attachments import extract, sniff
from sai.attachments.lifecycle import Lifecycle
from sai.attachments.models import (
    EXPIRED,
    KINDS,
    LIMITS,
    LIVE,
    REFERENCED,
    REMOVED,
    AttachmentError,
    AttachmentLimits,
    AttachmentRecord,
    byte_limit,
    new_attachment_id,
    now_iso,
    valid_attachment_id,
)
from sai.attachments.store import AttachmentStore

_log = logging.getLogger(__name__)

#: stream_fn(sink) reads the request body into sink(chunk) and returns the
#: byte count. The HTTP layer supplies it (bounded reader); tests pass bytes.
StreamFn = Callable[[Callable[[bytes], None]], int]

_LIFECYCLE_EVERY_S = 60.0


def display_name(raw: str) -> str:
    """A filename for people. Never a path: only the last segment survives,
    control characters (NUL included) are dropped, length is bounded."""
    name = (raw or "").replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(ch for ch in name if unicodedata.category(ch)[0] != "C").strip().strip(".")
    return name[:120] or "attachment"


class AttachmentService:
    def __init__(
        self,
        *,
        persist: bool = False,
        root: Optional[Path] = None,
        limits: AttachmentLimits = LIMITS,
    ) -> None:
        self.limits = limits
        self.store = AttachmentStore(persist=persist, root=root)
        self.lifecycle = Lifecycle(self.store, limits)
        self._slots = threading.BoundedSemaphore(limits.concurrent_uploads)
        #: Declared bytes of uploads that passed the budget check and are not finalized yet. Under store._lock.
        self._reserved = 0
        self.snapshots = extract.SnapshotStore(lambda: self.store.root)
        self._pdf_slots = threading.BoundedSemaphore(limits.pdf_workers)
        # RUNTIME-CHAT-003C: SaiCore sets this because it owns the ModelRouter.
        # None means images are not read.
        self.vision: Any = None
        self._last_lifecycle = 0.0
        if persist or root is not None:
            self._maybe_lifecycle(force=True)

    def upload(self, stream: StreamFn, *, declared_length: int, filename: str, workspace_id: str) -> AttachmentRecord:
        if declared_length <= 0:
            raise AttachmentError(400, "attachment_empty", "the file is empty")
        if not self._slots.acquire(blocking=False):
            raise AttachmentError(429, "attachment_limit_exceeded", "too many uploads in progress; try again")
        temp: Optional[Path] = None
        reserved = 0
        try:
            self._maybe_lifecycle()
            with self.store._lock:
                need = self._reserved + declared_length
                if self.lifecycle.live_blob_bytes() + need > self.limits.blob_budget_bytes:
                    self._last_lifecycle = time.monotonic()
                    self.lifecycle.run(reserve=need)
                    if self.lifecycle.live_blob_bytes() + need > self.limits.blob_budget_bytes:
                        raise AttachmentError(507, "attachment_storage_full", "attachment storage is full")
                self._reserved, reserved = need, declared_length
            name = display_name(filename)
            temp, fh = self.store.open_temp()
            hasher = hashlib.sha256()
            head = bytearray()
            state: dict[str, Any] = {"kind": None}

            def early_check() -> None:
                kind = sniff.detect_binary(bytes(head))
                if kind is None:
                    if declared_length > self.limits.text_bytes:
                        raise AttachmentError(413, "attachment_too_large", "text files can be at most "
                                              f"{self.limits.text_bytes // (1024 * 1024)} MB",
                                              limit=self.limits.text_bytes)
                    state["kind"] = "text?"
                    return
                if declared_length > byte_limit(kind, self.limits):
                    raise AttachmentError(413, "attachment_too_large", f"{kind} files can be at most "
                                          f"{byte_limit(kind, self.limits) // (1024 * 1024)} MB",
                                          limit=byte_limit(kind, self.limits))
                state["kind"] = kind

            def sink(chunk: bytes) -> None:
                fh.write(chunk)
                hasher.update(chunk)
                if state["kind"] is None:
                    head.extend(chunk[: sniff.HEAD_BYTES - len(head)])
                    if len(head) >= sniff.HEAD_BYTES:
                        early_check()

            try:
                received = stream(sink)
                if state["kind"] is None:
                    early_check()
            finally:
                fh.close()
            if received <= 0:
                raise AttachmentError(400, "attachment_empty", "the file is empty")

            detected = state["kind"]
            if detected == "text?":
                sniff.validate_text(temp)
                detected = "txt"
            kind = sniff.check_claim(detected, name)
            width = height = None
            if kind == "pdf":
                sniff.validate_pdf(temp, received)
            elif KINDS[kind][1] == "image":
                width, height = sniff.validate_image(temp, kind, self.limits.image_pixels)

            sha = hasher.hexdigest()
            rec = AttachmentRecord(
                attachment_id=new_attachment_id(), workspace_id=workspace_id, sha256=sha, size=received,
                kind=kind, mime=KINDS[kind][0], original_filename=(filename or "")[:255], display_name=name,
                uploaded_at=now_iso(), width=width, height=height,
            )
            # One lock hold: cleanup deletes bytes that no record names.
            with self.store._lock:
                self.store.finalize(temp, sha)
                temp = None
                self.store.save(rec)
                self._reserved, reserved = self._reserved - reserved, 0
            return rec
        finally:
            with self.store._lock:
                self._reserved -= reserved
            self.store.discard_temp(temp)
            self._slots.release()

    def resolve(self, attachment_id: Any, workspace_id: str) -> AttachmentRecord:
        if not valid_attachment_id(attachment_id):
            raise AttachmentError(400, "invalid_attachment_id", "not a valid attachment id")
        rec = self.store.records.get(attachment_id)
        if rec is not None and rec.workspace_id != workspace_id:
            # OQ-031: a foreign attachment answers exactly like a missing one; the scope
            # mismatch stays an internal-only audit line.
            _log.info("attachment resolve: scope mismatch for %s", attachment_id)
            rec = None
        if rec is None:
            raise AttachmentError(404, "attachment_not_found", "no such attachment", attachment_id=attachment_id)
        if rec.state in (EXPIRED, REMOVED):
            raise AttachmentError(410, "attachment_expired", f"the attachment was {rec.state.lower()}",
                                  attachment_id=attachment_id)
        if not self.store.blob_path(rec.sha256).is_file():
            raise AttachmentError(410, "attachment_expired", "the attachment's content is no longer stored",
                                  attachment_id=attachment_id)
        return rec

    def resolve_for_message(self, ids: Any, workspace_id: str) -> list[AttachmentRecord]:
        """Validate a chat message's attachment_ids, before any model work."""
        if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
            raise AttachmentError(400, "invalid_attachment_id", "attachment_ids must be a list of ids")
        if len(set(ids)) != len(ids):
            raise AttachmentError(400, "invalid_attachment_id", "an attachment is listed twice")
        if len(ids) > self.limits.max_per_message:
            raise AttachmentError(400, "attachment_limit_exceeded",
                                  f"a message can carry at most {self.limits.max_per_message} attachments",
                                  limit=self.limits.max_per_message)
        records = [self.resolve(i, workspace_id) for i in ids]
        if sum(r.size for r in records) > self.limits.message_total_bytes:
            raise AttachmentError(400, "attachment_limit_exceeded",
                                  "the attachments of one message can total at most "
                                  f"{self.limits.message_total_bytes // (1024 * 1024)} MB",
                                  limit=self.limits.message_total_bytes)
        return records

    def mark_referenced(self, records: list[AttachmentRecord], thread_id: str) -> None:
        for rec in records:
            with self.store._lock:
                if rec.state not in LIVE:  # ended since resolve_for_message: cleanup deleted its bytes
                    continue
                rec.state = REFERENCED
                rec.referenced_at = now_iso()
                if thread_id not in rec.thread_ids:
                    rec.thread_ids.append(thread_id)
                self.store.save(rec)

    def remove(self, attachment_id: Any, workspace_id: str) -> AttachmentRecord:
        rec = self.resolve(attachment_id, workspace_id)
        if self.lifecycle.protected(rec):
            raise AttachmentError(409, "attachment_protected", "the attachment is still needed")
        rec.state = REMOVED
        rec.ended_at = now_iso()
        self.store.save(rec)
        self.lifecycle.collect_blobs([rec.sha256])
        return rec

    def is_image(self, rec: AttachmentRecord) -> bool:
        return KINDS[rec.kind][1] == "image"

    def readable(self, rec: AttachmentRecord) -> bool:
        return KINDS[rec.kind][1] in ("text", "pdf") or (self.is_image(rec) and self.vision is not None)

    def cached_snapshot(self, rec: AttachmentRecord) -> Optional[extract.Snapshot]:
        """Callers resolve `rec` through resolve() first: scope is checked on
        the attachment, never on the (shared) snapshot. An image's snapshot is
        per vision route (a different model is a different derivation); any
        declared route's snapshot is reused."""
        if not self.readable(rec):
            return None
        if self.is_image(rec):
            for version in self.vision.versions():
                hit = self.snapshots.get(rec.sha256, version)
                if hit is not None:
                    return hit
            return None
        return self.snapshots.get(rec.sha256, extract.version_for(rec.kind))

    def extract(self, rec: AttachmentRecord, approved: Optional[list[dict[str, Any]]] = None) -> extract.Snapshot:
        """Extract now. Deterministic outcomes are cached. A timeout or a busy
        reader is not, so the next use tries again on the same bytes."""
        blob = self.store.blob_path(rec.sha256)
        if self.is_image(rec):
            snap = self.vision.extract(blob, rec.sha256, rec.kind, approved=approved)
        elif KINDS[rec.kind][1] == "pdf":
            snap = extract.extract_pdf(blob, rec.sha256, self.limits, self._pdf_slots)
        else:
            snap = extract.extract_text_file(blob, rec.sha256, rec.kind, self.limits)
        if snap.status == extract.READY or snap.failure_code in extract.DETERMINISTIC:
            try:
                self.snapshots.put(snap)
            except OSError:
                pass
        return snap

    def receipt(self, rec: AttachmentRecord) -> dict[str, Any]:
        """The upload/GET view: the handle plus where extraction stands."""
        if not self.readable(rec):
            state: dict[str, Any] = {"status": "NOT_APPLICABLE", "reason": "images are not read in this setup"}
        else:
            snap = self.cached_snapshot(rec)
            state = snap.summary() if snap else {"status": "PENDING"}
        out = {**rec.summary(), "extraction": state}
        if self.is_image(rec) and self.vision is not None:
            # RUNTIME-CHAT-003C: disclose which provider, model and host would
            # receive this image before anything is sent. None means none can.
            routes = self.vision.eligible()
            out["vision_egress"] = routes[0] if routes else None
            # RUNTIME-CHAT-003D: fallbacks also need the person's approval, and
            # the answer engine that receives the image's text may belong to
            # a different company.
            out["vision_fallbacks"] = routes[1:]
            out["answer_route"] = self.vision.router.predicted_answer_route()
        return out

    def material_for(self, basis: dict[str, Any], workspace_id: str) -> Optional[str]:
        """KNOWLEDGE-TRUST-002 resolver: exactly the excerpt a turn showed the
        model, re-read from the immutable snapshot, or None (then nothing
        can be grounded in it). Scope is checked on the attachment record.
        An expired attachment's snapshot resolves while lifecycle keeps it."""
        rec = self.store.records.get(str(basis.get("attachment_id") or ""))
        if rec is None or rec.workspace_id != workspace_id:
            return None
        snap = self.snapshots.get(rec.sha256, str(basis.get("snapshot_version") or ""))
        if snap is None or snap.status != extract.READY:
            return None
        # RUNTIME-CHAT-003C: an image has two representations; the basis row
        # says which one was shown, and its hash must still match.
        if basis.get("representation") == "vision_description":
            body, digest = snap.description, snap.description_hash
        else:
            body, digest = snap.text, snap.text_hash
        if digest != basis.get("text_hash"):
            return None
        parts = []
        for span in basis.get("spans") or []:
            try:
                start, end = int(span[0]), int(span[1])
            except (TypeError, ValueError, IndexError):
                return None
            if not 0 <= start <= end <= len(body):
                return None
            parts.append(body[start:end])
        return "\n…\n".join(parts) or None

    @contextmanager
    def hold_snapshots(self, basis: list[dict[str, Any]]) -> Iterator[None]:
        """Keep the snapshots `basis` names while growth reads them and writes the
        Candidates that cite them. Cleanup judges and deletes under the same lock, so
        a snapshot is either gone before the hold or kept until the hold ends."""
        with self.store._lock:
            held = {(rec.sha256, str(b["snapshot_version"])) for b in basis if b.get("snapshot_version")
                    and (rec := self.store.records.get(str(b.get("attachment_id") or "")))}

            def protector() -> set[tuple[str, str]]:
                return held

            self.lifecycle.snapshot_protectors.append(protector)
        try:
            yield
        finally:
            with self.store._lock:
                self.lifecycle.snapshot_protectors.remove(protector)

    def _maybe_lifecycle(self, *, force: bool = False) -> None:
        if force or time.monotonic() - self._last_lifecycle > _LIFECYCLE_EVERY_S:
            self._last_lifecycle = time.monotonic()
            self.lifecycle.run()


__all__ = ["AttachmentService", "StreamFn", "display_name"]
