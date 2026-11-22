"""Append-only storage of 「Sai 認識的你」: per tenant, one file of versions and one of model runs."""

from __future__ import annotations

import contextlib
import json
import threading
from pathlib import Path
from typing import Any, Iterator, Optional

from sai.errors import PersistenceError
from sai.jsonl_store import append_jsonl_line, read_jsonl_safe
from sai.paths import get_sai_root
from sai.runtime.self_portrait.schema import TENANT_ID, PortraitRun, PortraitVersion

#: "+" is outside the tenant id alphabet, so no tenant's version file can share a name with another tenant's runs.
RUNS_SUFFIX = "+runs.jsonl"
#: The first run-log name. "a.runs" is a valid tenant id, so this name could be another tenant's version file.
LEGACY_RUNS_SUFFIX = ".runs.jsonl"


class PortraitStore:
    """Append-only, one file of versions and one of runs per tenant. Reads take the tenant and have no default."""

    def __init__(self, *, persist: bool = True, persist_dir: Optional[Path] = None) -> None:
        self._lock = threading.Lock()
        # Writes and the world reset's file swap take this, so neither sees the other half done.
        self._write = threading.RLock()
        self._persist = persist
        self._persist_dir = persist_dir
        self._latest: dict[str, Optional[PortraitVersion]] = {}
        self._runs: dict[str, list[PortraitRun]] = {}
        #: Rows of a tenant's two files that its last load could not use, for Settings (data_compat).
        self._skipped: dict[str, int] = {}
        #: Changes on every reload, so a run that started before a world reset does not write after it.
        self.generation = 0

    @property
    def is_persistent(self) -> bool:
        return self._persist

    @contextlib.contextmanager
    def transaction(self) -> Iterator[None]:
        """Hold the write lock: a read and the append that depends on it are one step."""
        with self._write:
            yield

    def directory(self) -> Path:
        return self._persist_dir if self._persist_dir is not None else get_sai_root() / "data" / "context" / "portrait"

    def tenant_files(self, tenant_id: str) -> dict[str, Path]:
        """{key: path} of this tenant's two files, checked to stay inside the portrait folder."""
        if not tenant_id or not TENANT_ID.match(tenant_id):
            raise ValueError("tenant_id is not a valid file name")
        root = self.directory().resolve()
        files = {"portrait": root / f"{tenant_id}.jsonl", "portrait_runs": root / f"{tenant_id}{RUNS_SUFFIX}"}
        for path in files.values():
            if path.resolve().parent != root:
                raise ValueError("tenant_id leaves the portrait folder")
        return files

    def _legacy_runs(self, tenant_id: str) -> Path:
        return self.directory().resolve() / f"{tenant_id}{LEGACY_RUNS_SUFFIX}"

    def owned_files(self, tenant_id: str) -> dict[str, Path]:
        """tenant_files, plus the first run-log name unless that file holds a row that is not this tenant's run
        (then it is the version file of tenant "<tenant_id>.runs", and a reset of this tenant must not touch it)."""
        files = self.tenant_files(tenant_id)
        legacy = self._legacy_runs(tenant_id)
        if not legacy.exists() or all(self._own_run_row(r, tenant_id) for r in read_jsonl_safe(legacy)[0]):
            files["portrait_runs_legacy"] = legacy
        return files

    @staticmethod
    def _own_run_row(row: Any, tenant_id: str) -> bool:
        return isinstance(row, dict) and row.get("tenant_id") == tenant_id and "outcome" in row and "sections" not in row

    def _load(self, tenant_id: str) -> None:
        files = self.tenant_files(tenant_id)
        latest: Optional[PortraitVersion] = None
        runs: list[PortraitRun] = []
        skipped = 0
        if self._persist:
            rows, stats = read_jsonl_safe(files["portrait"])
            skipped += stats["skipped_lines"]
            for row in rows:
                v = PortraitVersion.from_row(row)
                if v is None:
                    skipped += 1
                elif v.tenant_id == tenant_id:
                    latest = v
            current, stats = read_jsonl_safe(files["portrait_runs"])
            skipped += stats["skipped_lines"]
            rows = [r for r in read_jsonl_safe(self._legacy_runs(tenant_id))[0] if self._own_run_row(r, tenant_id)]
            parsed = [PortraitRun.from_row(x) for x in rows + current]
            skipped += sum(1 for r in parsed[len(rows):] if r is None)
            runs = [r for r in parsed if r is not None and r.tenant_id == tenant_id]
        self._latest[tenant_id] = latest
        self._runs[tenant_id] = runs
        self._skipped[tenant_id] = skipped

    def reload_from_disk(self) -> None:
        with self._lock:
            self._latest.clear()
            self._runs.clear()
            self._skipped.clear()
            self.generation += 1

    def latest(self, tenant_id: str) -> Optional[PortraitVersion]:
        with self._lock:
            if tenant_id not in self._latest:
                self._load(tenant_id)
            return self._latest[tenant_id]

    def skipped_lines(self, tenant_id: str) -> int:
        with self._lock:
            if tenant_id not in self._skipped:
                self._load(tenant_id)
            return self._skipped[tenant_id]

    def runs(self, tenant_id: str) -> list[PortraitRun]:
        with self._lock:
            if tenant_id not in self._runs:
                self._load(tenant_id)
            return list(self._runs[tenant_id])

    def _append(self, path: Path, row: dict[str, Any], what: str) -> None:
        if not self._persist:
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            append_jsonl_line(path, json.dumps(row, ensure_ascii=False))
        except Exception as exc:  # noqa: BLE001
            raise PersistenceError(subsystem="self_portrait", operation="append", path_category=what,
                                   cause=exc) from exc

    def append_version(self, version: PortraitVersion) -> PortraitVersion:
        with self._write:
            self.latest(version.tenant_id)  # loads the tenant before the append, so memory follows disk
            self._append(self.tenant_files(version.tenant_id)["portrait"], version.row(), "context_portrait")
            with self._lock:
                self._latest[version.tenant_id] = version
        return version

    def append_run(self, run: PortraitRun) -> PortraitRun:
        with self._write:
            self.runs(run.tenant_id)
            self._append(self.tenant_files(run.tenant_id)["portrait_runs"], run.row(), "context_portrait_runs")
            with self._lock:
                self._runs[run.tenant_id].append(run)
        return run
