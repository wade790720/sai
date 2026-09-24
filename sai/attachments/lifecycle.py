"""Attachment lifecycle (RUNTIME-CHAT-003A).

Baseline policy, applied in one deterministic pass:

  * UPLOADED and never used for 24 h      -> EXPIRED (abandoned upload)
  * REFERENCED, last used over 30 days ago -> EXPIRED
  * unique blob bytes over the 500 MB budget -> expire the least recently
    used unprotected attachments until under budget
  * a blob is deleted only when NO live attachment still points at it
    (dedup-aware), and stray temp files older than an hour are swept

"Expired" is decided by policy, never by age alone: an attachment with a pin,
or one any registered protector vouches for, is never reclaimed — not by age,
not by quota.

RUNTIME-CHAT-003E — raw bytes and the normalized snapshot live by different
rules. The blob may expire as above; a snapshot (a document's extracted text,
an image's OCR/description) is kept while a live attachment points at its blob
OR any snapshot protector names it: a durable Candidate whose provenance rests
on it (every status, REJECTED included — it is an audit record), or a cognition
job not yet finished. When nothing names it any more, it goes on the next pass.
"""

from __future__ import annotations

import time
from typing import Callable, Iterable

from sai.attachments.models import EXPIRED, LIVE, REFERENCED, UPLOADED, AttachmentLimits, AttachmentRecord, now_iso, parse_iso
from sai.attachments.store import AttachmentStore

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
            # quota: least recently used first, protected never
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
        A protector that fails protects everything this pass — cleanup must
        never break a reference it could not check."""
        from sai.attachments.extract import version_tag

        keys: set[tuple[str, str]] = set()
        for protector in self.snapshot_protectors:
            try:
                keys |= {(sha, version_tag(version)) for sha, version in protector() if sha and version}
            except Exception:  # noqa: BLE001
                return {("*", "*")}
        return keys

    def collect_snapshots(self, now: float) -> int:
        """Delete a snapshot only when no live attachment points at its blob
        and no snapshot protector names it (RUNTIME-CHAT-003E; replaces 003B's
        provisional 7-day grace)."""
        folder = self.store.root / "snapshots"
        if not folder.is_dir() or not self.snapshot_protectors:
            # Nobody has said what is referenced yet (e.g. the restart sweep
            # runs inside AttachmentService() before the core registers its
            # protector): unknown is not "unreferenced" — keep everything.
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
        live = {r.sha256 for r in self.store.records.values() if r.state in LIVE}
        n = 0
        for sha in list(candidates if candidates is not None else self.store.blob_hashes()):
            if sha not in live:
                self.store.delete_blob(sha)
                n += 1
        return n


__all__ = ["Lifecycle", "Protector", "SnapshotProtector"]
