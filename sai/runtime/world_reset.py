"""Safe Personal World Reset & Recovery (WORLD-001E.1).

Gives the real user one safe, governed way to restart Personal World
formation (Self items/Domain Signals/Domain Candidates/Placements) if early
real-use data becomes polluted — without touching Knowledge, GrowthEvents,
activated Sources, chat history, provider settings or config.

RESET OWNERSHIP BOUNDARY (see the WORLD-001E.1 report for the audit that
established this)
--------------------------------------------------------------------------
DomainSignalStore/DomainCandidateStore/DomainPlacementStore are entirely
WORLD-001-owned — no pre-WORLD version of these stores ever existed, so a
full reset of those three files is unambiguous.

PersonalContextStore is different: it predates WORLD-001A (MVP-002) and a
real workspace can hold a mix of legacy and WORLD-001-created rows in the
SAME file. WORLD-001A added `lifecycle` to PersonalContextItem — a field
that did not exist on the dataclass before that change, so a row written by
pre-WORLD-001A code has no `lifecycle` key in its raw JSONL line at all
(PersonalContextStore._row_to_item's own comment; read_jsonl_safe/raw_rows()
preserves this, the parsed dataclass does not, since parsing always defaults
a missing lifecycle). The ONLY other code path that writes PersonalContext
rows with an explicit lifecycle is PersonalWorldRouter's own
create_or_reinforce() call (world_router.py) — POST /v1/context (a separate,
pre-WORLD-001A manual-entry endpoint) also goes through the same dataclass
and would ALSO stamp an explicit lifecycle if it were ever used, but a real
audit of the live dataset (2026-09-23) found zero rows with
provenance=="manual", the only value that endpoint ever defaults to and the
one no other caller produces — confirming it has never actually been used
in this workspace. This is recorded here, not assumed silently: if that
endpoint is ever wired into a real UI in the future, its rows would become
indistinguishable from router-created ones by this same rule, and that
would need a more explicit marker at write time (e.g. a dedicated
metadata flag) before this boundary could still be trusted.

So: a PersonalContext id is WORLD-001-owned (reset-eligible) if and only if
the EARLIEST row ever persisted for that id contains an explicit
`lifecycle` key. Otherwise it is legacy and is always preserved. An id
whose earliest row's workspace_id does not match the workspace being reset
is untouched either way — cross-workspace rows are never inspected for
reset eligibility, only filtered past.

SNAPSHOT / RESTORE MODEL
--------------------------------------------------------------------------
A snapshot is a byte-for-byte copy of the CURRENT on-disk state of exactly
the files reset touches (data/context/items.jsonl,
data/world/domain_signals.jsonl, data/world/domain_candidates.jsonl,
data/world/domain_placements.jsonl), taken immediately before any mutation,
plus a manifest.json audit record. Restore is the inverse: copy the
snapshot's captured files back over the live files. Because both directions
are a full file REPLACE (staged write + atomic rename), not a merge or an
append, restore is trivially idempotent — restoring the same snapshot twice
produces the same bytes both times, so it can never create a duplicate
logical row. The tradeoff, documented rather than hidden: restoring
replaces the ENTIRE current Personal World state with the snapshot's state,
so anything created between reset and restore is discarded, not merged.
"""

from __future__ import annotations

import contextlib
import json
import os
import threading
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from uuid import uuid4

from sai.cognition.universe import UniverseRef, universe_id_for_workspace
from sai.errors import PersistenceError
from sai.jsonl_store import append_jsonl_line, read_jsonl_safe
from sai.models.secrets import scrub_secrets
from sai.paths import get_sai_root
from sai.runtime.about_you import AboutYouRepository
from sai.runtime.self_portrait import PortraitStore
from sai.vocabulary import DEFAULT_WORKSPACE_ID

RESET_CONFIRM_VALUE = "RESET"

#: The exact set of files this action ever reads or mutates. Nothing outside
#: this list is touched, by construction — Knowledge/Growth/Sources/chat/
#: provider settings/config live in entirely separate stores this module
#: never imports or opens.
_CONTEXT_FILE_KEY = "context_items"
_SIGNAL_FILE_KEY = "domain_signals"
_CANDIDATE_FILE_KEY = "domain_candidates"
_PLACEMENT_FILE_KEY = "domain_placements"
#: ADR-119: the person's own note. Its rows carry tenant_id, the same value as workspace_id (ADR-118).
_ABOUT_YOU_FILE_KEY = "about_you"


#: TRACK-A A10: how long reset()/restore() wait for a running CognitionWorker's
#: current job to finish before aborting (live growth is ~40 s).
WORKER_STOP_TIMEOUT_S = 60.0


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_snapshot_id() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"reset_{stamp}_{uuid4().hex[:8]}"


class WorldResetError(Exception):
    """Raised for a refused reset/restore — bad confirmation, unknown
    snapshot, cross-workspace attempt, or a snapshot that failed to write.
    Never raised mid-mutation once files have started being replaced."""


@dataclass
class ResetPreview:
    workspace_id: str
    universe_id: str
    reset: dict[str, int]
    preserve: dict[str, int]
    preserve_note: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "workspace_id": self.workspace_id,
            "universe_id": self.universe_id,
            "reset": dict(self.reset),
            "preserve": dict(self.preserve),
            "preserve_note": self.preserve_note,
        }


@dataclass
class SnapshotManifest:
    snapshot_id: str
    actor: str
    created_at: str
    workspace_id: str
    universe_id: str
    action: str  # "pre_reset" | "restore"
    reset_scope: list[str]
    object_counts: dict[str, int]
    files_captured: list[str]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ResetResult:
    snapshot_id: str
    counts: dict[str, int]

    def to_dict(self) -> dict[str, Any]:
        return {"snapshot_id": self.snapshot_id, "counts": dict(self.counts)}


@dataclass
class RestoreResult:
    snapshot_id: str
    counts: dict[str, int]

    def to_dict(self) -> dict[str, Any]:
        return {"snapshot_id": self.snapshot_id, "counts": dict(self.counts)}


def _atomic_replace(path: Path, content: str) -> None:
    """Stage-then-rename, same pattern already used for Knowledge activation
    (ADR-022 / AUDIT-CORR-001-D F15) — os.replace is atomic within one
    directory on both POSIX and Windows. Not a journal across multiple
    files: a crash between two calls of this function can still leave some
    of the four files replaced and others not (see reset()'s own docstring
    for the documented recovery path)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + f".tmp{uuid4().hex[:8]}")
    try:
        tmp_path.write_text(content, encoding="utf-8", newline="")  # LF stays LF: restore is byte-identical
        os.replace(tmp_path, path)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


class PersonalWorldResetService:
    """Owns nothing new for storage — orchestrates existing stores'
    file_path()/raw_rows()/reload_from_disk() seams (WORLD-001E.1) plus its
    own snapshot directory. Scoped to exactly one workspace_id at
    construction; every method refuses to touch a different one."""

    def __init__(
        self,
        *,
        workspace_id: str,
        personal_context: Any,
        domain_signals: Any,
        domain_candidates: Any,
        domain_placements: Any,
        growth_candidates: Optional[Any] = None,
        growth_events: Optional[Any] = None,
        knowledge: Optional[Any] = None,
        snapshot_dir: Optional[Path] = None,
        audit_log_dir: Optional[Path] = None,
        worker: Optional[Any] = None,
        extra_files: Optional[dict[str, Path]] = None,
        about_you: Optional[AboutYouRepository] = None,
        portrait: Optional[PortraitStore] = None,
    ) -> None:
        self.workspace_id = workspace_id
        self.universe_id = universe_id_for_workspace(workspace_id)
        # TRACK-A A10: the CognitionWorker (if any) is stopped around the file
        # replace and started again after, so no phase writes a store mid-swap.
        self.worker = worker
        self.personal_context = personal_context
        self.domain_signals = domain_signals
        self.domain_candidates = domain_candidates
        self.domain_placements = domain_placements
        # Display-only, for preview()'s "preserve" counts — never mutated by
        # this service. A missing/unwireable store just shows as absent
        # rather than breaking preview().
        self._growth_candidates = growth_candidates
        self._growth_events = growth_events
        self._knowledge = knowledge
        self._lock = threading.Lock()
        # TEST-DATA-CLEANUP-001: more whole files to snapshot and restore with
        # the four above (key -> path), e.g. the Knowledge Candidate log.
        self.extra_files = dict(extra_files or {})
        # ADR-119: there is no other full delete, so a reset also removes this
        # Workspace's note. A non-persistent repository (the test default) has no file, so it is left out.
        self.about_you = about_you if about_you is not None and about_you.is_persistent else None
        # ADR-120: 「Sai 認識的你」 is in the same delete scope. Its files are this Workspace's alone, so a reset
        # removes them whole.
        self.portrait = portrait if portrait is not None and portrait.is_persistent else None
        # Lazily created — the FIRST real snapshot() creates this directory
        # (via its own mkdir(parents=True)), not construction. A SaiCore
        # built with persist_world=False/persist_personal_context=False
        # (every test's default) must not leave a stray directory behind in
        # the real project tree just because a PersonalWorldResetService
        # object was constructed.
        self._snapshot_root = snapshot_dir or (get_sai_root() / "data" / "world_snapshots")

    def _require_persistent_stores(self) -> None:
        """file_path() resolves to a real path even for a persist=False
        store (it just never writes there) — every mutating/reading-disk
        entry point must refuse before touching a store that isn't actually
        backed by these files, or a persist=False test (every test's
        default in this codebase) could read or corrupt a real file that
        in-memory store instance has nothing to do with."""
        non_persistent = [
            name
            for name, store in (
                ("personal_context", self.personal_context),
                ("domain_signals", self.domain_signals),
                ("domain_candidates", self.domain_candidates),
                ("domain_placements", self.domain_placements),
            )
            if not getattr(store, "is_persistent", False)
        ]
        if non_persistent:
            raise WorldResetError(
                "refusing to operate: the following stores are not persistent "
                f"(persist=False) and this action only ever touches real files "
                f"on disk: {non_persistent}"
            )

    def _note_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        if self.about_you is not None:
            rows = self.about_you.raw_rows()
            counts["about_you_versions"] = len({r.get("version_id") for r in rows if self._owns_note(r)})
        portrait = self._portrait_files().get("portrait")
        if portrait is not None:
            counts["portrait_versions"] = len(read_jsonl_safe(portrait)[0])
        return counts

    def _portrait_files(self) -> dict[str, Path]:
        return self.portrait.tenant_files(self.workspace_id) if self.portrait is not None else {}

    def _owns_note(self, row: dict[str, Any]) -> bool:
        # A row with no stamp belongs to the legacy Workspace (ADR-062), as the repository reads it.
        return (row.get("tenant_id") or DEFAULT_WORKSPACE_ID) == self.workspace_id

    def _stores(self) -> tuple[Any, ...]:
        return (self.personal_context, self.domain_signals, self.domain_candidates, self.domain_placements,
                *((self.about_you,) if self.about_you is not None else ()),
                *((self.portrait,) if self.portrait is not None else ()))

    # -- ownership boundary --------------------------------------------

    def identify_world_owned_context_ids(self) -> tuple[set[str], set[str]]:
        """Returns (world_owned_ids, legacy_ids) among rows belonging to
        this service's workspace_id, using each id's EARLIEST row only —
        see this module's own docstring for why the earliest row, not the
        latest, is the durable signal."""
        rows = self.personal_context.raw_rows()
        first_row: dict[str, dict[str, Any]] = {}
        for row in rows:
            rid = row.get("id")
            if not rid or rid in first_row:
                continue
            first_row[rid] = row

        world_owned: set[str] = set()
        legacy: set[str] = set()
        for rid, row in first_row.items():
            row_workspace = row.get("workspace_id") or ""
            if row_workspace != self.workspace_id:
                continue  # a different workspace's row — not ours to classify
            if "lifecycle" in row:
                world_owned.add(rid)
            else:
                legacy.add(rid)
        return world_owned, legacy

    # -- preview ----------------------------------------------------------

    def preview(self) -> ResetPreview:
        self._require_persistent_stores()
        world_owned_ids, legacy_ids = self.identify_world_owned_context_ids()
        signal_ids = self._distinct_ids_for_workspace(self.domain_signals.raw_rows())
        candidate_ids = self._distinct_ids_for_workspace(self.domain_candidates.raw_rows())
        placement_ids = self._distinct_ids_for_workspace(self.domain_placements.raw_rows())

        preserve: dict[str, int] = {"personal_context_legacy": len(legacy_ids)}
        preserve.update(self._preserved_counts())

        return ResetPreview(
            workspace_id=self.workspace_id,
            universe_id=self.universe_id,
            reset={
                "personal_context_self_items": len(world_owned_ids),
                "domain_signals": len(signal_ids),
                "domain_candidates": len(candidate_ids),
                "domain_placements": len(placement_ids),
                **self._note_counts(),
            },
            preserve=preserve,
            preserve_note=(
                "Knowledge Candidates, Confirmed Knowledge, GrowthEvents, activated "
                "Sources and their provenance, chat history, provider settings and "
                "config are never read or touched by this action."
            ),
        )

    def _distinct_ids_for_workspace(self, rows: list[dict[str, Any]]) -> set[str]:
        ids: set[str] = set()
        for row in rows:
            if row.get("workspace_id") == self.workspace_id and row.get("id"):
                ids.add(row["id"])
        return ids

    def _preserved_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        if self._growth_candidates is not None:
            try:
                owner = UniverseRef.for_workspace(self.workspace_id)
                counts["knowledge_candidates"] = len(
                    self._growth_candidates.list(owner=owner, limit=10_000)
                )
            except Exception:  # noqa: BLE001 — display-only, never load-bearing
                pass
        if self._growth_events is not None:
            try:
                stats = self._growth_events.stats()
                counts["growth_events"] = int(stats.get("events") or stats.get("total") or 0)
            except Exception:  # noqa: BLE001
                pass
        if self._knowledge is not None:
            try:
                counts["activated_sources"] = len(self._knowledge.list_sources())
            except Exception:  # noqa: BLE001
                pass
        return counts

    # -- snapshot -----------------------------------------------------------

    def _capture_files(self) -> dict[str, str]:
        """Full current bytes of each of the four files, keyed by file key.
        A file that does not exist yet is simply absent from the dict —
        restore() treats "not captured" as "should not exist" too."""
        captured: dict[str, str] = {}
        for key, store in (
            (_CONTEXT_FILE_KEY, self.personal_context),
            (_SIGNAL_FILE_KEY, self.domain_signals),
            (_CANDIDATE_FILE_KEY, self.domain_candidates),
            (_PLACEMENT_FILE_KEY, self.domain_placements),
        ):
            path = store.file_path()
            if path.exists():
                # Read directly: an OSError must reach snapshot()'s except and
                # abort. Swallowing it as "" would snapshot an empty file and
                # a later restore would wipe the live one. Missing files stay
                # absent (restore treats "not captured" as "should not exist").
                with path.open(encoding="utf-8", newline="") as f:
                    captured[key] = f.read()
        if self.about_you is not None and self.about_you.file_path().exists():
            with self.about_you.file_path().open(encoding="utf-8", newline="") as f:
                captured[_ABOUT_YOU_FILE_KEY] = f.read()
        for key, path in self._portrait_files().items():
            if path.exists():
                with path.open(encoding="utf-8", newline="") as f:
                    captured[key] = f.read()
        for key, path in self.extra_files.items():
            extra = Path(path)
            if extra.exists():
                with extra.open(encoding="utf-8", newline="") as f:
                    captured[key] = f.read()
        return captured

    def snapshot(self, *, actor: str, action: str = "pre_reset") -> SnapshotManifest:
        """Writes a new timestamped snapshot dir. Raises WorldResetError
        (never a bare exception) if it cannot write — reset() must treat
        that as an abort, not a partial success."""
        self._require_persistent_stores()
        world_owned_ids, legacy_ids = self.identify_world_owned_context_ids()
        signal_ids = self._distinct_ids_for_workspace(self.domain_signals.raw_rows())
        candidate_ids = self._distinct_ids_for_workspace(self.domain_candidates.raw_rows())
        placement_ids = self._distinct_ids_for_workspace(self.domain_placements.raw_rows())

        snapshot_id = new_snapshot_id()
        snap_dir = self._snapshot_root / snapshot_id
        try:
            captured = self._capture_files()
            snap_dir.mkdir(parents=True, exist_ok=False)
            for key, text in captured.items():
                (snap_dir / f"{key}.jsonl").write_text(text, encoding="utf-8", newline="")
            manifest = SnapshotManifest(
                snapshot_id=snapshot_id,
                actor=actor,
                created_at=_utcnow(),
                workspace_id=self.workspace_id,
                universe_id=self.universe_id,
                action=action,
                reset_scope=[
                    "personal_context_self_items (WORLD-001-owned rows only)",
                    "domain_signals",
                    "domain_candidates",
                    "domain_placements",
                    *((_ABOUT_YOU_FILE_KEY,) if self.about_you is not None else ()),
                    *self._portrait_files(),
                    *self.extra_files,
                ],
                object_counts={
                    "personal_context_world_owned": len(world_owned_ids),
                    "personal_context_legacy": len(legacy_ids),
                    "domain_signals": len(signal_ids),
                    "domain_candidates": len(candidate_ids),
                    "domain_placements": len(placement_ids),
                    **self._note_counts(),
                },
                files_captured=sorted(captured.keys()),
            )
            manifest_path = snap_dir / "manifest.json"
            manifest_path.write_text(
                json.dumps(scrub_secrets(manifest.to_dict()), ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception as exc:  # noqa: BLE001 — snapshot failure must abort, never partially succeed
            raise WorldResetError(f"snapshot failed, reset aborted: {exc}") from exc

        self._append_audit(manifest)
        return manifest

    def _snapshot_dir(self, snapshot_id: str) -> Path:
        # snapshot_id is generated only by new_snapshot_id() (timestamp +
        # hex suffix, no path separators) — still resolve-and-contain it
        # defensively before ever joining it into a filesystem path.
        candidate = (self._snapshot_root / snapshot_id).resolve()
        if candidate.parent != self._snapshot_root.resolve() or not candidate.name:
            raise WorldResetError(f"invalid snapshot id: {snapshot_id!r}")
        return candidate

    def read_manifest(self, snapshot_id: str) -> SnapshotManifest:
        snap_dir = self._snapshot_dir(snapshot_id)
        manifest_path = snap_dir / "manifest.json"
        if not manifest_path.exists():
            raise WorldResetError(f"unknown snapshot: {snapshot_id}")
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        return SnapshotManifest(**data)

    def list_snapshots(self, *, limit: int = 20) -> list[dict[str, Any]]:
        if not self._snapshot_root.exists():
            return []
        entries = []
        for child in self._snapshot_root.iterdir():
            manifest_path = child / "manifest.json"
            if not manifest_path.exists():
                continue
            try:
                data = json.loads(manifest_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if data.get("workspace_id") != self.workspace_id:
                continue
            entries.append(data)
        entries.sort(key=lambda d: d.get("created_at") or "", reverse=True)
        return entries[:limit]

    # -- reset --------------------------------------------------------------

    def reset(self, *, actor: str, confirm: str) -> ResetResult:
        """snapshot() MUST succeed before any file is mutated — see this
        function's own sequencing. If a crash happens between replacing one
        file and the next, the run is left in a torn-but-recoverable state:
        the pre-reset snapshot this call took still exists and restore()
        against it always returns to a consistent pre-reset world, so a
        torn reset is never a data-loss event, only an inconsistent
        intermediate one until someone calls restore()."""
        if confirm != RESET_CONFIRM_VALUE:
            raise WorldResetError(
                f"typed confirmation required: expected {RESET_CONFIRM_VALUE!r}"
            )

        with self._lock:
            # Track A R6: the worker stops first (it may need the store locks to finish),
            # then no confirm/reject/reinforce may land between reading rows and reload.
            paused = self._pause_worker()
            try:
                with self._hold_store_writes():
                    manifest = self.snapshot(actor=actor, action="pre_reset")

                    world_owned_ids, _legacy_ids = self.identify_world_owned_context_ids()

                    # PersonalContext: keep every row NOT owned by WORLD-001 for
                    # this workspace (legacy rows here, plus any other workspace's
                    # rows untouched) — a partial filter, not a truncate.
                    context_rows = self.personal_context.raw_rows()
                    kept_context_rows = [r for r in context_rows if r.get("id") not in world_owned_ids]
                    context_text = "".join(
                        json.dumps(row, ensure_ascii=False) + "\n" for row in kept_context_rows
                    )

                    # Domain stores: entirely WORLD-001-owned, but still filtered by
                    # workspace_id defensively rather than a blind truncate, so a
                    # different workspace's rows (if this file ever held any) are
                    # never silently destroyed by a reset scoped to workspace A.
                    def _kept_other_workspace(store: Any) -> str:
                        rows = store.raw_rows()
                        kept = [r for r in rows if r.get("workspace_id") != self.workspace_id]
                        return "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in kept)

                    note_text = None if self.about_you is None else "".join(
                        json.dumps(row, ensure_ascii=False) + "\n"
                        for row in self.about_you.raw_rows() if not self._owns_note(row))
                    signals_text = _kept_other_workspace(self.domain_signals)
                    candidates_text = _kept_other_workspace(self.domain_candidates)
                    placements_text = _kept_other_workspace(self.domain_placements)

                    try:
                        _atomic_replace(self.personal_context.file_path(), context_text)
                        _atomic_replace(self.domain_signals.file_path(), signals_text)
                        _atomic_replace(self.domain_candidates.file_path(), candidates_text)
                        _atomic_replace(self.domain_placements.file_path(), placements_text)
                        if self.about_you is not None:
                            _atomic_replace(self.about_you.file_path(), note_text)
                        for path in self._portrait_files().values():
                            path.unlink(missing_ok=True)
                    except OSError as exc:
                        raise WorldResetError(
                            f"reset mutation failed after a valid snapshot was taken "
                            f"(snapshot_id={manifest.snapshot_id}); restore that snapshot "
                            f"to return to a consistent pre-reset state: {exc}"
                        ) from exc
                    finally:
                        # RC1 N1: memory follows disk even after a partial replace, so a
                        # later write cannot re-append a row the disk no longer has.
                        self._reload_all()
            finally:
                if paused:
                    self.worker.start()

        result = ResetResult(snapshot_id=manifest.snapshot_id, counts=manifest.object_counts)
        return result

    def _reload_all(self) -> None:
        for store in self._stores():
            store.reload_from_disk()

    def _hold_store_writes(self) -> contextlib.ExitStack:
        """Hold every store's write lock (stores without one are skipped)."""
        stack = contextlib.ExitStack()
        for store in self._stores():
            lock = getattr(store, "_write", None)
            if lock is not None:
                stack.enter_context(lock)
        return stack

    def _pause_worker(self) -> bool:
        """TRACK-A A10: stop a RUNNING worker before the files are swapped and
        WAIT until its thread has exited — a job mid-phase must never write a
        store during the replace. Returns whether it was running (and so must
        be started again). If the worker is still alive after
        WORKER_STOP_TIMEOUT_S the reset is ABORTED (nothing replaced) and the
        worker's pending stop is cancelled by start()."""
        worker = self.worker
        if worker is None or not getattr(worker, "is_running", False):
            return False
        if not worker.stop(timeout=WORKER_STOP_TIMEOUT_S):
            worker.start()  # cancels the timed-out stop; never a second loop
            raise WorldResetError(
                f"cognition worker did not stop within {WORKER_STOP_TIMEOUT_S:.0f}s "
                f"(a job is still running); reset aborted, nothing was replaced"
            )
        return True

    # -- restore --------------------------------------------------------------

    def restore(self, *, snapshot_id: str, actor: str) -> RestoreResult:
        """Full file replace, not a merge — trivially idempotent (see this
        module's docstring). Anything created after the snapshot was taken
        and before restore() runs is discarded by this call, on purpose:
        a documented v0.1 limitation, not silently lost."""
        self._require_persistent_stores()
        manifest = self.read_manifest(snapshot_id)
        if manifest.workspace_id != self.workspace_id:
            raise WorldResetError(
                f"snapshot {snapshot_id} belongs to workspace {manifest.workspace_id!r}, "
                f"refusing to restore into {self.workspace_id!r}"
            )

        snap_dir = self._snapshot_dir(snapshot_id)
        stores = {
            _CONTEXT_FILE_KEY: self.personal_context,
            _SIGNAL_FILE_KEY: self.domain_signals,
            _CANDIDATE_FILE_KEY: self.domain_candidates,
            _PLACEMENT_FILE_KEY: self.domain_placements,
        }
        paths = {key: store.file_path() for key, store in stores.items()}
        # A file outside the snapshot's scope was never captured; restoring it would empty it.
        # So a snapshot taken before the note was in scope leaves the note as it is.
        paths.update({key: Path(path) for key, path in self.extra_files.items() if key in manifest.reset_scope})
        if self.about_you is not None and _ABOUT_YOU_FILE_KEY in manifest.reset_scope:
            paths[_ABOUT_YOU_FILE_KEY] = self.about_you.file_path()
        paths.update({key: path for key, path in self._portrait_files().items() if key in manifest.reset_scope})
        optional = {_ABOUT_YOU_FILE_KEY, *self._portrait_files()}
        unknown = sorted(set(manifest.files_captured) - set(paths))
        if unknown:  # TEST-DATA-CLEANUP-001: never half-restore a snapshot
            raise WorldResetError(
                f"snapshot {snapshot_id} also captured {unknown}; this service cannot restore those files"
            )

        with self._lock:
            paused = self._pause_worker()
            try:
                with self._hold_store_writes():
                    try:
                        for key, live_path in paths.items():
                            captured_path = snap_dir / f"{key}.jsonl"
                            if key in optional and not captured_path.exists() and not live_path.exists():
                                continue  # no file then or now: restore must not create an empty one
                            text = ""
                            if captured_path.exists():  # an unreadable snapshot raises, never restores as empty
                                with captured_path.open(encoding="utf-8", newline="") as f:
                                    text = f.read()
                            _atomic_replace(live_path, text)
                    except OSError as exc:  # RC1 N2: a typed error; retrying restore is safe (full replace)
                        raise WorldResetError(
                            f"restore of snapshot {snapshot_id} failed part-way; run restore again: {exc}"
                        ) from exc
                    finally:
                        self._reload_all()
            finally:
                if paused:
                    self.worker.start()

        world_owned_ids, legacy_ids = self.identify_world_owned_context_ids()
        signal_ids = self._distinct_ids_for_workspace(self.domain_signals.raw_rows())
        candidate_ids = self._distinct_ids_for_workspace(self.domain_candidates.raw_rows())
        placement_ids = self._distinct_ids_for_workspace(self.domain_placements.raw_rows())
        counts = {
            "personal_context_world_owned": len(world_owned_ids),
            "personal_context_legacy": len(legacy_ids),
            "domain_signals": len(signal_ids),
            "domain_candidates": len(candidate_ids),
            "domain_placements": len(placement_ids),
            **self._note_counts(),
        }

        restore_manifest = SnapshotManifest(
            snapshot_id=snapshot_id,
            actor=actor,
            created_at=_utcnow(),
            workspace_id=self.workspace_id,
            universe_id=self.universe_id,
            action="restore",
            reset_scope=manifest.reset_scope,
            object_counts=counts,
            files_captured=manifest.files_captured,
        )
        self._append_audit(restore_manifest)
        return RestoreResult(snapshot_id=snapshot_id, counts=counts)

    # -- audit --------------------------------------------------------------

    def _audit_log_path(self) -> Path:
        return self._snapshot_root / "audit.jsonl"

    def _append_audit(self, manifest: SnapshotManifest) -> None:
        line = json.dumps(scrub_secrets(manifest.to_dict()), ensure_ascii=False) + "\n"
        try:
            append_jsonl_line(self._audit_log_path(), line)
        except OSError as exc:
            raise PersistenceError(
                subsystem="world_reset_audit",
                operation="append",
                path_category="world_snapshots",
                cause=exc,
            ) from exc
