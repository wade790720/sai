"""Google Drive connect, pick, import and disconnect under /v1/connectors/gdrive."""

from __future__ import annotations

from typing import Any, cast

from sai.knowledge.ingestion.quality import is_low_quality
from sai.knowledge.models import KnowledgeScope, KnowledgeScopeKind
from sai.knowledge.workspace_store import WorkspaceKnowledgeError, archive_promoted_bundle, safe_scope_dir
from sai.runtime.routes._handler import Handler
from sai.runtime.routes.collections import _PROMOTE_LOCK, _promote, _shelve_activated

#: The Library reason of a source the person turned off on the Drive card; only these come back on a re-pick.
OFF = "drive_deactivated"


def _live(core: Any, sid: str) -> bool:
    run_id = sid.removeprefix("source.ingest.")
    return (safe_scope_dir(core.knowledge.root, core.workspace_id) / f"bundle.workspace.{run_id}.yaml").is_file()


def _state(core: Any, run_id: str) -> str:
    """active, off (the person turned it off), deleted (the Owner deleted it in the Library), held (garbled text,
    INGEST-CLEAN-001) or staged (never activated: imported before ADR-134)."""
    sid = f"source.ingest.{run_id}"
    library = getattr(core, "library", None)
    row = library._current(sid) if library is not None else None
    if row is not None and row.get("withdrawn"):
        return "off" if row.get("reason") == OFF else "deleted"
    if _live(core, sid):
        return "active"
    source = library._find_source(sid) if library is not None else None
    return "held" if is_low_quality((getattr(source, "metadata", None) or {}).get("text_quality")) else "staged"


def _drive_ids(core: Any, external_id: str) -> list[str]:
    """Every source the Drive import of this file brought in, any version. A local copy of the same text is not one."""
    library = core.library
    ids = set(library._current_map()) | {s.id for s in core.knowledge.list_sources(scope_id=core.workspace_id)}
    out = []
    for sid in sorted(ids):
        envelope = (getattr(library._find_source(sid), "metadata", None) or {}).get("source_envelope") or {}
        if envelope.get("provider") == "GOOGLE_DRIVE" and envelope.get("external_id") == external_id:
            out.append(sid)
    return out


def _activate(core: Any, run_id: str, external_id: str) -> bool:
    """ADR-134 point 10: a Drive import is active on arrival, through the same promote path as a local import.
    A re-pick brings back exactly what 停用 took out. Garbled text is held, and a source the Owner deleted stays
    deleted. True when this call turned something on."""
    if not run_id or not core.staging_run_visible(run_id):
        return False
    scope = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=core.workspace_id)
    bundles = []
    for sid in _drive_ids(core, external_id):
        if core.library.restore(sid, withdrawn_for=OFF, reason="drive_reactivated") is not None and not _live(
            core, sid
        ):
            bundles.append(_promote(core, sid.removeprefix("source.ingest."), scope))
    if _state(core, run_id) == "staged":
        bundles.append(_promote(core, run_id, scope))
    if not bundles:
        return False
    with _PROMOTE_LOCK:
        core.knowledge.reload()
    _shelve_activated(core, *bundles)
    return True


def _deactivate(core: Any, external_id: str) -> None:
    """The person turns a Drive file off: each of its active versions leaves the Library, retrieval and the refine
    queue. A version the Owner deleted keeps its delete, and the bytes stay on disk."""
    scope = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=core.workspace_id)
    with _PROMOTE_LOCK:
        for sid in _drive_ids(core, external_id):
            if _live(core, sid) and core.library._visible(sid):
                core.library.withdraw(sid, reason=OFF)
                archive_promoted_bundle(
                    sid.removeprefix("source.ingest."), destination_scope=scope, workspace_root=core.knowledge.root
                )
        core.knowledge.reload()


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
                {**r, "state": (state := _state(core, r["run_id"])), "active": state == "active"}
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
    try:
        h.send_response(200 if ok else 400)
        h.send_header("Content-Type", "text/html; charset=utf-8")
        h.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'")
        h.send_header("Cache-Control", "no-store")
        h.send_header("Content-Length", str(len(body)))
        h._send_connection_header()
        h.end_headers()
        h.wfile.write(body)
        h._finish_response_lifecycle()
    except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
        h._force_close = True
        h.close_connection = True
