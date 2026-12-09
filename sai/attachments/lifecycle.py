"""Attachment lifecycle (RUNTIME-CHAT-003A).

RUNTIME-CHAT-003E: a snapshot outlives its blob while a snapshot protector
names it. Protectors name the snapshots behind a durable Candidate's
provenance, in every status (a REJECTED Candidate is an audit record), and
behind an unfinished cognition job.
"""

from __future__ import annotations

import logging
import time
from typing import Callable, Iterable

from sai.attachments.models import EXPIRED, LIVE, REFERENCED, UPLOADED, AttachmentLimits, AttachmentRecord, now_iso, parse_iso
from sai.attachments.store import AttachmentStore

_log = logging.getLogger(__name__)
Protector = Callable[[AttachmentRecord], bool]
#: Returns the (blob sha256, snapshot version) pairs something durable still needs.
SnapshotProtector = Callable[[], Iterable[tuple[str, str]]]


class Lifecycle:
    def __init__(self, store: AttachmentStore, limits: AttachmentLimits) -> None:
        self.store = store
        self.limits = limits
        self.protectors: list[Protector] = []
        self.snapshot_protectors: list[SnapshotProtector] = []

    def protected(self, rec: AttachmentRecord) -> bool:
        return bool(rec.pins) or any(p(rec) for p in self.protectors)

    def live_blob_bytes(self) -> int:
        live = {r.sha256: r.size for r in self.store.records.values() if r.state in LIVE}
        return sum(live.values())

    def _expire(self, rec: AttachmentRecord) -> None:
        rec.state = EXPIRED
        rec.ended_at = now_iso()
        self.store.save(rec)

    def run(self, now: float | None = None, *, reserve: int = 0) -> dict[str, int]:
        """`reserve`: bytes an incoming upload needs; quota eviction makes room for them."""
        now = time.time() if now is None else now
        expired = 0
        with self.store._lock:
            for rec in list(self.store.records.values()):
                if rec.state not in LIVE or self.protected(rec):
                    continue
                if rec.state == UPLOADED and now - parse_iso(rec.uploaded_at) > self.limits.unreferenced_ttl_s:
                    self._expire(rec)
                    expired += 1
                elif rec.state == REFERENCED and now - parse_iso(rec.referenced_at) > self.limits.referenced_ttl_s:
                    self._expire(rec)
                    expired += 1
            if self.live_blob_bytes() + reserve > self.limits.blob_budget_bytes:
                candidates = sorted(
                    (r for r in self.store.records.values() if r.state in LIVE and not self.protected(r)),
                    key=lambda r: parse_iso(r.referenced_at or r.uploaded_at),
                )
                for rec in candidates:
                    if self.live_blob_bytes() + reserve <= self.limits.blob_budget_bytes:
                        break
                    self._expire(rec)
                    expired += 1
            deleted = self.collect_blobs()
            snapshots = self.collect_snapshots(now)
            self.store.compact()
        swept = self.store.sweep_temp(self.limits.temp_ttl_s)
        return {"expired": expired, "blobs_deleted": deleted, "snapshots_deleted": snapshots, "temp_swept": swept}

    def protected_snapshots(self) -> set[tuple[str, str]]:
        """(sha256, version tag) of every snapshot a protector still needs.
        A failing protector returns {("*", "*")}, which keeps every snapshot
        this pass."""
        from sai.attachments.extract import version_tag

        keys: set[tuple[str, str]] = set()
        for protector in self.snapshot_protectors:
            try:
                keys |= {(sha, version_tag(version)) for sha, version in protector() if sha and version}
            except Exception as exc:
                _log.warning("snapshot protector failed, keeping every snapshot (%s)", type(exc).__name__)
                return {("*", "*")}
        return keys

    def collect_snapshots(self, now: float) -> int:
        """Delete a snapshot only when no live attachment points at its blob
        and no snapshot protector names it (RUNTIME-CHAT-003E)."""
        folder = self.store.root / "snapshots"
        if not folder.is_dir() or not self.snapshot_protectors:
            return 0
        live = {r.sha256 for r in self.store.records.values() if r.state in LIVE}
        protected = self.protected_snapshots()
        if ("*", "*") in protected:
            return 0
        n = 0
        for path in folder.glob("*/*.json"):
            sha, _, rest = path.name.partition(".")
            if sha in live or (sha, rest.split(".", 1)[0]) in protected:
                continue
            try:
                path.unlink()
                n += 1
            except OSError:
                pass
        return n

    def collect_blobs(self, candidates: Iterable[str] | None = None) -> int:
        """Delete blobs no live attachment points at."""
        n = 0
        with self.store._lock:
            live = {r.sha256 for r in self.store.records.values() if r.state in LIVE}
            for sha in list(candidates if candidates is not None else self.store.blob_hashes()):
                if sha not in live:
                    self.store.delete_blob(sha)
                    n += 1
        return n


__all__ = ["Lifecycle", "Protector", "SnapshotProtector"]
