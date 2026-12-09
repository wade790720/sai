"""Safe Personal World Reset & Recovery (WORLD-001E.1).

Restarts Personal World formation (Self items, Domain Signals, Domain
Candidates, Placements) without touching Knowledge, GrowthEvents, activated
Sources, chat history, provider settings or config.

Ownership boundary
------------------
The three domain stores are WORLD-001-owned, so a reset empties this
workspace's rows in them.

PersonalContextStore predates WORLD-001A (MVP-002), and one file can hold
legacy and WORLD-001 rows. WORLD-001A added `lifecycle`, so a row written
before it has no `lifecycle` key in its raw JSONL line; the parsed dataclass
fills in a default, so only raw_rows() shows the difference. An id is
WORLD-001-owned (reset-eligible) exactly when the earliest row persisted for
it has a `lifecycle` key. Otherwise it is legacy and preserved. Rows of
another workspace are left as they are.

Snapshot and restore
--------------------
A snapshot is a byte-for-byte copy of the files reset touches, taken before
any change, plus a manifest.json audit record. Restore copies them back. Both
directions replace whole files (staged write and atomic rename), so restoring
the same snapshot twice gives the same bytes and never duplicates a row.
Restore discards anything created between the reset and the restore.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import shutil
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

_log = logging.getLogger(__name__)

RESET_CONFIRM_VALUE = "RESET"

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
    """Raised for a refused or failed reset/restore: bad confirmation, unknown
    snapshot, cross-workspace attempt, a snapshot that failed to write, or a
    file replace that failed part-way."""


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
    action: str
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
    (ADR-022 / AUDIT-CORR-001-D F15), os.replace is atomic within one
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
    """Owns nothing new for storage: orchestrates existing stores'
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
        self._growth_candidates = growth_candidates
        self._growth_events = growth_events
        self._knowledge = knowledge
        self._lock = threading.Lock()
        self.extra_files = dict(extra_files or {})
        # ADR-119: there is no other full delete, so a reset also removes this Workspace's note.
        self.about_you = about_you if about_you is not None and about_you.is_persistent else None
        # ADR-120: 「Sai 認識的你」 is in the same delete scope. Its files are this Workspace's alone, so a reset
        # removes them whole.
        self.portrait = portrait if portrait is not None and portrait.is_persistent else None
        self._snapshot_root = snapshot_dir or (get_sai_root() / "data" / "world_snapshots")

    def _require_persistent_stores(self) -> None:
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
        return self.portrait.owned_files(self.workspace_id) if self.portrait is not None else {}

    def _owns_note(self, row: dict[str, Any]) -> bool:
        # A row with no stamp belongs to the legacy Workspace (ADR-062), as the repository reads it.
        return (row.get("tenant_id") or DEFAULT_WORKSPACE_ID) == self.workspace_id

    def _stores(self) -> tuple[Any, ...]:
        return (self.personal_context, self.domain_signals, self.domain_candidates, self.domain_placements,
                *((self.about_you,) if self.about_you is not None else ()),
                *((self.portrait,) if self.portrait is not None else ()))

    def identify_world_owned_context_ids(self) -> tuple[set[str], set[str]]:
        """Returns (world_owned_ids, legacy_ids) among this workspace's rows,
        judged by each id's earliest row (see the module docstring)."""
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
                continue
            if "lifecycle" in row:
                world_owned.add(rid)
            else:
                legacy.add(rid)
        return world_owned, legacy

    def preview(self) -> ResetPreview:
        self._require_persistent_stores()
        try:
            world_owned_ids, legacy_ids = self.identify_world_owned_context_ids()
            signal_ids = self._distinct_ids_for_workspace(self.domain_signals.raw_rows())
            candidate_ids = self._distinct_ids_for_workspace(self.domain_candidates.raw_rows())
            placement_ids = self._distinct_ids_for_workspace(self.domain_placements.raw_rows())
            note_counts = self._note_counts()
        except OSError as exc:
            raise WorldResetError(f"could not read the world stores ({type(exc).__name__})") from exc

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
                **note_counts,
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
            except Exception as exc:
                _log.warning("world reset preview: knowledge_candidates not counted (%s)", type(exc).__name__)
        if self._growth_events is not None:
            try:
                stats = self._growth_events.stats()
                counts["growth_events"] = int(stats.get("events") or stats.get("total") or 0)
            except Exception as exc:
                _log.warning("world reset preview: growth_events not counted (%s)", type(exc).__name__)
        if self._knowledge is not None:
            try:
                counts["activated_sources"] = len(self._knowledge.list_sources())
            except Exception as exc:
                _log.warning("world reset preview: activated_sources not counted (%s)", type(exc).__name__)
        return counts

    def _capture_files(self) -> dict[str, str]:
        captured: dict[str, str] = {}
        for key, store in (
            (_CONTEXT_FILE_KEY, self.personal_context),
            (_SIGNAL_FILE_KEY, self.domain_signals),
            (_CANDIDATE_FILE_KEY, self.domain_candidates),
            (_PLACEMENT_FILE_KEY, self.domain_placements),
        ):
            path = store.file_path()
            if path.exists():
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
        """Writes a new timestamped snapshot dir. Raises WorldResetError if it
        cannot write."""
        self._require_persistent_stores()
        snapshot_id = new_snapshot_id()
        snap_dir = self._snapshot_root / snapshot_id
        created = False
        try:
            world_owned_ids, legacy_ids = self.identify_world_owned_context_ids()
            signal_ids = self._distinct_ids_for_workspace(self.domain_signals.raw_rows())
            candidate_ids = self._distinct_ids_for_workspace(self.domain_candidates.raw_rows())
            placement_ids = self._distinct_ids_for_workspace(self.domain_placements.raw_rows())
            note_counts = self._note_counts()
            captured = self._capture_files()
            snap_dir.mkdir(parents=True, exist_ok=False)
            created = True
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
                    **note_counts,
                },
                files_captured=sorted(captured.keys()),
            )
            manifest_path = snap_dir / "manifest.json"
            manifest_path.write_text(
                json.dumps(scrub_secrets(manifest.to_dict()), ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception as exc:
            if created:
                try:
                    shutil.rmtree(snap_dir)
                except OSError as cleanup_exc:
                    _log.warning(
                        "world reset: unfinished snapshot %s not removed (%s)", snapshot_id, type(cleanup_exc).__name__
                    )
            raise WorldResetError(f"snapshot failed, reset aborted: {exc}") from exc

        self._append_audit(manifest)
        return manifest

    def _snapshot_dir(self, snapshot_id: str) -> Path:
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

    def reset(self, *, actor: str, confirm: str) -> ResetResult:
        """Takes a snapshot before changing any file. A crash between two file
        replaces leaves an inconsistent state; restoring the pre-reset snapshot
        returns to the pre-reset world."""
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

                    def _kept_other_workspace(store: Any) -> str:
                        rows = store.raw_rows()
                        kept = [r for r in rows if r.get("workspace_id") != self.workspace_id]
                        return "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in kept)

                    try:
                        world_owned_ids, _legacy_ids = self.identify_world_owned_context_ids()
                        context_rows = self.personal_context.raw_rows()
                        kept_context_rows = [r for r in context_rows if r.get("id") not in world_owned_ids]
                        context_text = "".join(
                            json.dumps(row, ensure_ascii=False) + "\n" for row in kept_context_rows
                        )
                        note_text = None if self.about_you is None else "".join(
                            json.dumps(row, ensure_ascii=False) + "\n"
                            for row in self.about_you.raw_rows() if not self._owns_note(row))
                        signals_text = _kept_other_workspace(self.domain_signals)
                        candidates_text = _kept_other_workspace(self.domain_candidates)
                        placements_text = _kept_other_workspace(self.domain_placements)
                    except OSError as exc:
                        raise WorldResetError(
                            f"could not read the world stores after snapshot {manifest.snapshot_id} "
                            f"({type(exc).__name__}); no store was changed"
                        ) from exc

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
                        self._reload_all(manifest.snapshot_id)
            finally:
                if paused:
                    self.worker.start()

        result = ResetResult(snapshot_id=manifest.snapshot_id, counts=manifest.object_counts)
        return result

    def _reload_all(self, snapshot_id: str) -> None:
        failed: list[str] = []
        first: Exception | None = None
        for store in self._stores():
            try:
                store.reload_from_disk()
            except Exception as exc:
                _log.warning("world reset: %s not reloaded (%s)", type(store).__name__, type(exc).__name__)
                failed.append(type(store).__name__)
                first = first or exc
        if failed:
            raise WorldResetError(
                f"{', '.join(failed)} did not reload from disk and show no rows or part of their rows "
                f"until Sai restarts (snapshot_id={snapshot_id})"
            ) from first

    def _hold_store_writes(self) -> contextlib.ExitStack:
        stack = contextlib.ExitStack()
        for store in self._stores():
            lock = getattr(store, "_write", None)
            if lock is not None:
                stack.enter_context(lock)
        return stack

    def _pause_worker(self) -> bool:
        """TRACK-A A10: stop a RUNNING worker before the files are swapped and
        WAIT until its thread has exited. A job mid-phase must never write a
        store during the replace. Returns whether it was running (and so must
        be started again). If the worker is still alive after
        WORKER_STOP_TIMEOUT_S the reset is ABORTED (nothing replaced) and the
        worker's pending stop is cancelled by start()."""
        worker = self.worker
        if worker is None or not getattr(worker, "is_running", False):
            return False
        if not worker.stop(timeout=WORKER_STOP_TIMEOUT_S):
            worker.start()
            raise WorldResetError(
                f"cognition worker did not stop within {WORKER_STOP_TIMEOUT_S:.0f}s "
                f"(a job is still running); reset aborted, nothing was replaced"
            )
        return True

    def restore(self, *, snapshot_id: str, actor: str) -> RestoreResult:
        """Replaces whole files from the snapshot, so running it twice gives
        the same result. Discards anything created after the snapshot."""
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
                                continue
                            text = ""
                            if captured_path.exists():
                                with captured_path.open(encoding="utf-8", newline="") as f:
                                    text = f.read()
                            _atomic_replace(live_path, text)
                    except OSError as exc:  # RC1 N2: a typed error; retrying restore is safe (full replace)
                        raise WorldResetError(
                            f"restore of snapshot {snapshot_id} failed part-way; run restore again: {exc}"
                        ) from exc
                    finally:
                        self._reload_all(snapshot_id)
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
