"""Google Drive connect, pick, import and disconnect under /v1/connectors/gdrive."""

from __future__ import annotations

from typing import Any, cast

from sai.knowledge.ingestion.stored import PERSONAL, CollectionError
from sai.knowledge.models import KnowledgeScope, KnowledgeScopeKind
from sai.knowledge.taken_away import DELETED, drive_file, left_out, same_original
from sai.knowledge.workspace_store import WorkspaceKnowledgeError, archive_promoted_bundle, safe_scope_dir
from sai.runtime.routes._handler import Handler
from sai.runtime.routes.collections import (
    _PROMOTE_LOCK,
    _promote,
    _shelve_activated,
    add_again,
    archive_off,
    still_wanted,
)

#: The Library reason of a source the person turned off on the Drive card; only these come back on a re-pick.
OFF = "drive_deactivated"


def _live(core: Any, sid: str) -> bool:
    run_id = sid.removeprefix("source.ingest.")
    return (safe_scope_dir(core.knowledge.root, core.workspace_id) / f"bundle.workspace.{run_id}.yaml").is_file()


def _state(core: Any, run_id: str, added: str | None = None) -> str:
    """active, off (the person turned it off, or called its bytes Personal), deleted (the Owner deleted it in the
    Library) or staged (an import that stopped before it was activated; the next start finishes it). `added` as in
    `left_out`."""
    sid = f"source.ingest.{run_id}"
    library = getattr(core, "library", None)
    row = library._current(sid) if library is not None else None
    if row is not None and row.get("withdrawn"):
        return "off" if row.get("reason") == OFF else "deleted"
    if library is not None and sid in library.off_ids():
        return "off"
    if _live(core, sid):
        return "active"
    left = left_out(library, [sid], added=added).get(sid) if library is not None else None
    return "staged" if left is None else "deleted" if left == DELETED else "off"


def _drive_ids(core: Any, external_id: str) -> list[str]:
    """Every source the Drive import of this file brought in, any version. A local copy of the same text is not one."""
    library = core.library
    ids = set(library._current_map()) | {s.id for s in core.knowledge.list_sources(scope_id=core.workspace_id)}
    return [sid for sid in sorted(ids) if external_id and drive_file(library._find_source(sid)) == external_id]


def _activate(core: Any, run_id: str, external_id: str, added: str | None = None) -> bool:
    """ADR-134 point 10: a Drive import is active on arrival, through the same promote path as a local import.
    A re-pick brings back exactly what 停用 took out. A source the Owner deleted stays deleted, and bytes called
    Personal stay out. A start that finishes the import passes `added` (`left_out`) and brings nothing back.
    True when this call turned something on."""
    if not run_id or not core.staging_run_visible(run_id):
        return False
    scope = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=core.workspace_id)
    left = core.collections.kept_out(core.workspace_id, [run_id], added).get(run_id)
    if left == PERSONAL or (left and added is not None):
        return False
    runs = []
    was_off = _state(core, run_id) == "off"
    if added is None:
        add_again(core, f"source.ingest.{run_id}")
        others = [sid.removeprefix("source.ingest.") for sid in _drive_ids(core, external_id)]
        out = core.collections.kept_out(core.workspace_id, others)
        for run in others:
            sid = f"source.ingest.{run}"
            if out.get(run) == PERSONAL:
                continue
            if core.library.restore(sid, withdrawn_for=OFF, reason="drive_reactivated") and not _live(core, sid):
                runs.append(run)
    if _state(core, run_id) == "staged":
        runs.append(run_id)
    if not runs:
        return was_off and _state(core, run_id) == "active"
    bundles = [(run, _promote(core, run, scope)) for run in runs]
    with _PROMOTE_LOCK:
        bundles = still_wanted(core, bundles, added)
    _shelve_activated(core, *(bundle for _run, bundle in bundles))
    return bool(bundles)


def _deactivate(core: Any, external_id: str) -> None:
    """The person turns a Drive file off: each of its active versions leaves the Library, retrieval and the refine
    queue. A version the Owner deleted keeps its delete, and the bytes stay on disk. The same file from the computer
    goes off with it and stays in the Library, marked 已停用."""
    scope = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=core.workspace_id)
    for sid in same_original(core.library, _drive_ids(core, external_id)):
        core.library.set_off([i for i in core.library.whole_document(sid) if not _is_drive(core, i)], True)
    with _PROMOTE_LOCK:
        for sid in _drive_ids(core, external_id):
            if _live(core, sid) and core.library._visible(sid):
                core.library.withdraw(sid, reason=OFF)
                archive_promoted_bundle(
                    sid.removeprefix("source.ingest."), destination_scope=scope, workspace_root=core.knowledge.root
                )
        core.knowledge.reload()
    archive_off(core)


def _is_drive(core: Any, sid: str) -> bool:
    return bool(drive_file(core.library._find_source(sid)))


def _gdrive_route(h: Handler, method: str, path: str, qs: dict[str, list[str]], data: dict[str, Any]) -> None:
    """LIVING-002B (ADR-072): Google Drive connect / pick / import / disconnect.
    An import is active on arrival; the person can turn it off (ADR-134 point 10)."""
    from sai.connectors.gdrive import DriveError
    from sai.knowledge.ingestion.pipeline import IngestionError

    oauth = h.srv._gdrive_oauth()
    core = h.srv.get_core()
    sub = path[len("/v1/connectors/gdrive/") :]
    try:
        if method == "GET" and sub == "status":
            adapter = h.srv._gdrive_adapter(core)
            imports = [
                {
                    **r,
                    "state": (state := _state(core, r["run_id"], str(r.get("staged_at") or ""))),
                    "active": state == "active",
                }
                for r in adapter.imports()
                if r.get("run_id")
            ]
            h._json(200, {"ok": True, **oauth.status(), "imports": imports})
        elif method == "GET" and sub == "callback":
            _gdrive_callback(h, oauth, qs)
        elif method == "POST" and sub == "connect":
            port = cast("tuple[str, int]", h.server.server_address)[1]
            url = oauth.begin(f"http://127.0.0.1:{port}/v1/connectors/gdrive/callback")
            h._json(200, {"ok": True, "auth_url": url})
        elif method == "POST" and sub == "picker":
            if not h._ui_request_allowed():
                h._json(403, {"ok": False, "error": "forbidden_origin"})
                return
            h._json(200, {"ok": True, **oauth.picker_session()}, scrub=False)
        elif method == "POST" and sub == "import":
            summary = h.srv._gdrive_adapter(core).import_file(str(data.get("file_id") or ""))
            run_id = str(summary.get("run_id") or "")
            activated = _activate(core, run_id, str(summary.get("file_id") or ""))
            state = _state(core, run_id) if run_id else "staged"
            h._json(
                200,
                {
                    "ok": True,
                    "import": {**summary, "state": state, "active": state == "active", "activated": activated},
                },
            )
        elif method == "POST" and sub == "deactivate":
            run_id = str(data.get("run_id") or "")
            record = next((r for r in h.srv._gdrive_adapter(core).imports() if r.get("run_id") == run_id), None)
            if not run_id or record is None:
                h._json(404, {"ok": False, "error": "drive_import_not_found"})
                return
            _deactivate(core, str(record.get("external_id") or ""))
            state = _state(core, run_id)
            h._json(200, {"ok": True, "run_id": run_id, "state": state, "active": state == "active"})
        elif method == "DELETE" and sub == "connection":
            h._json(200, {"ok": True, **oauth.disconnect()})
        else:
            h._json(404, {"ok": False, "error": "not_found"})
    except DriveError as exc:
        h._json(exc.status, exc.to_dict())
    except IngestionError as exc:
        h._json(400, {"ok": False, "error": "ingestion_failed", "message": str(exc)})
    except CollectionError as exc:
        h._json(exc.status, exc.payload())
    except WorkspaceKnowledgeError as exc:
        h._json(400, {"ok": False, "error": str(exc)})


def _gdrive_callback(h: Handler, oauth: Any, qs: dict[str, list[str]]) -> None:
    """Google's redirect lands here in the person's browser: a plain page, never a token."""
    from sai.connectors.gdrive import DriveError

    state = (qs.get("state") or [""])[0]
    code = (qs.get("code") or [""])[0]
    if (qs.get("error") or [""])[0] or not code:
        ok, line = False, "Google Drive 沒有連線（已取消或被拒絕）。"
    else:
        try:
            oauth.complete(state, code)
            ok, line = True, "Google Drive 已連線。可以關閉此分頁，回到 Sai。"
        except DriveError as exc:
            ok, line = False, f"Google Drive 連線失敗：{exc.code}。請回 Sai 重新按「連線」。"
    body = (
        f"<!doctype html><meta charset=utf-8><title>Sai</title>"
        f"<p style='font:16px system-ui;margin:3em auto;max-width:32em'>{line}</p>"
    ).encode()
    # A page the browser navigated to, so no CORS headers.
    h._bytes(
        200 if ok else 400,
        "text/html; charset=utf-8",
        body,
        csp="default-src 'none'; style-src 'unsafe-inline'",
        cache="no-store",
        cors=False,
    )
