"""Takes into use, at each start, what an import left waiting (ADR-138): a source from before imports were active on
arrival, and one whose import stopped part way. It asks no model. Every step can run twice or stop half way."""

from __future__ import annotations

import logging
import threading
from typing import Any

from sai.cognition.universe import UniverseRef
from sai.connectors.gdrive import DriveAdapter, DriveClient
from sai.knowledge.ingestion.stored import OPEN
from sai.knowledge.personal_only import drive_files_back, place_taken
from sai.knowledge.standing_grant import held, list_in_use, older_sources
from sai.knowledge.taken_away import OFF, keep_choice, keep_original
from sai.knowledge.workspace_store import safe_scope_dir
from sai.runtime.routes import collections, gdrive

RETRY_S = 15.0
#: shortcut: a file held longer than this waits for the next start; raise it if that is seen.
TRIES = 20

_log = logging.getLogger(__name__)


def _before_switch(core: Any, run_id: str) -> bool:
    """Whether the source was already in use when the standing grant was given. The person chose then whether older
    sources are sent, so it only gets its mark here and joins no queue. The grant itself names those sources: a file
    time or a clock can put the two in the wrong order."""
    grant = core.auto_growth.grant()
    path = safe_scope_dir(core.knowledge.root, core.workspace_id) / f"bundle.workspace.{run_id}.yaml"
    if grant is None or grant.get("revoked_at") or not path.is_file():
        return False
    return f"source.ingest.{run_id}" in older_sources(core.auto_growth, grant)


def _activate(core: Any, collection_id: str) -> bool:
    workspace, imports = core.workspace_id, core.collections
    collection = imports.get(collection_id, workspace)
    if collection["status"] == OPEN:
        imports.inventory(collection_id, workspace)
    added = imports.added_mark(collection_id, workspace)
    with imports.release_lock(collection_id):
        targets = imports.knowledge_targets(collection_id, workspace, added=added)
        older = [i["run_id"] for i in targets if _before_switch(core, i["run_id"])]
        if older:
            imports.mark_activated(collection_id, workspace, older)
        taken = place_taken(core.library, [f"source.ingest.{i['run_id']}" for i in targets])
        targets = [i for i in targets if i["run_id"] not in older and f"source.ingest.{i['run_id']}" not in taken]
        return not targets or not collections._activate_collection(core, collection_id, targets, added)["failed"]


def _drive_imports(core: Any) -> list[dict[str, Any]]:
    owner = UniverseRef.for_workspace(core.workspace_id)
    return list(DriveAdapter(DriveClient(lambda: ""), owner=owner).imports())


def bring_drive_back(core: Any) -> None:
    """The Drive files whose Personal a choice of Knowledge just ended are in use again now, not at the next start."""
    names = drive_files_back(core.library)
    for record in _drive_imports(core) if names else []:
        if record.get("external_id") in names:
            _activate_drive(core, record)


def _activate_drive(core: Any, record: dict[str, Any]) -> None:
    run_id, added = str(record.get("run_id") or ""), str(record.get("added_mark") or "")
    sid, shas = f"source.ingest.{run_id}", record.get("picked_sha256") or []
    keep_original(core.library, sid, *shas)
    if run_id:
        keep_choice(core.library, sid)
    state = gdrive._state(core, run_id, added) if run_id else ""
    if state in ("staged", OFF):
        gdrive._activate(core, run_id, added)
    elif state == "active":
        # The import may have stopped before the Library row or before the queue.
        older, known, grant = _before_switch(core, run_id), core.auto_growth.queue().items, core.auto_growth.grant()
        queued = older or {f"growth:{sid}", f"refine:{sid}"} <= known.keys()
        queued = queued or grant is not None and bool(held(core.auto_growth, grant, [sid]))  # it never gets rows
        if core.library._current(sid) is None or not queued:
            bundles = [b for b in core.knowledge.list_bundles() if _brings(b, run_id)]
            if older:
                for bundle in bundles:
                    core.library.on_promoted(bundle)
            else:
                collections._shelve_activated(core, *bundles)
    keep_original(core.library, sid, *shas)  # a file in use from now on has its row


def _brings(bundle: Any, run_id: str) -> bool:
    return any(source.id == f"source.ingest.{run_id}" for source in bundle.sources)


def activate_staged(core: Any, stopped: threading.Event | None = None) -> bool:
    """False when something could not be taken into use now."""
    list_in_use(core.auto_growth)
    steps: list[Any] = [lambda: collections.archive_off(core)]
    steps += [lambda cid=cid: _activate(core, cid) for cid in core.collections.unfinished(core.workspace_id)]
    steps += [lambda record=record: _activate_drive(core, record) for record in _drive_imports(core)]
    done = not core.collections.unread(core.workspace_id).ids
    for step in steps:
        if stopped is not None and stopped.is_set():
            return False
        try:
            done = step() is not False and done
        except Exception:
            _log.exception("a waiting import was not taken into use")
            done = False
    return done


class StagedActivation:
    """One short thread per start, so a long list does not hold up the first page."""

    def __init__(self, core: Any) -> None:
        self.core = core
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        self._stop.clear()
        if not self.is_running:
            self._thread = threading.Thread(target=self._run, name="staged-activation", daemon=True)
            self._thread.start()

    def stop(self, *, timeout: float | None = 5.0) -> bool:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=timeout)
        return not self.is_running

    def _run(self) -> None:
        for _ in range(TRIES):
            try:
                if activate_staged(self.core, self._stop):
                    return
            except Exception:
                _log.exception("waiting imports were not read")
            if self._stop.wait(RETRY_S):
                return
