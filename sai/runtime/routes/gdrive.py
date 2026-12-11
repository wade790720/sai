"""Google Drive connect, pick, import and disconnect under /v1/connectors/gdrive."""

from __future__ import annotations

from typing import Any, cast

from sai.knowledge.workspace_store import safe_scope_dir
from sai.runtime.routes._handler import Handler


def _gdrive_route(h: Handler, method: str, path: str, qs: dict[str, list[str]], data: dict[str, Any]) -> None:
    """LIVING-002B (ADR-072): Google Drive connect / pick / import / disconnect.
    An import stages only; Knowledge waits for the person's Activate."""
    from sai.connectors.gdrive import DriveError
    from sai.knowledge.ingestion.pipeline import IngestionError

    oauth = h.srv._gdrive_oauth()
    core = h.srv.get_core()
    sub = path[len("/v1/connectors/gdrive/") :]
    try:
        if method == "GET" and sub == "status":
            adapter = h.srv._gdrive_adapter(core)
            active_dir = safe_scope_dir(core.knowledge.root, core.workspace_id)
            imports = [
                {**r, "active": (active_dir / f"bundle.workspace.{r['run_id']}.yaml").is_file()}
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
            h._json(200, {"ok": True, "import": summary})
        elif method == "DELETE" and sub == "connection":
            h._json(200, {"ok": True, **oauth.disconnect()})
        else:
            h._json(404, {"ok": False, "error": "not_found"})
    except DriveError as exc:
        h._json(exc.status, exc.to_dict())
    except IngestionError as exc:
        h._json(400, {"ok": False, "error": "ingestion_failed", "message": str(exc)})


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
