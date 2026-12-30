"""Google Drive connect, pick, import and disconnect under /v1/connectors/gdrive."""

from __future__ import annotations

import logging
from typing import Any, cast

from sai.knowledge.ingestion.stored import PERSONAL, CollectionError
from sai.knowledge.models import KnowledgeScope, KnowledgeScopeKind
from sai.knowledge.standing_grant import consent_id
from sai.knowledge.taken_away import (
    DELETED,
    OFF,
    file_is_off,
    keep_choice,
    keep_original,
    left_out,
    stay_off,
    version_before,
)
from sai.knowledge.workspace_store import WorkspaceKnowledgeError, safe_scope_dir
from sai.runtime.routes._handler import Handler
from sai.runtime.routes.collections import (
    _PROMOTE_LOCK,
    _promote,
    _shelve_activated,
    archive_off,
    finish_withdrawals,
    still_wanted,
)

_log = logging.getLogger(__name__)


def _live(core: Any, sid: str) -> bool:
    run_id = sid.removeprefix("source.ingest.")
    return (safe_scope_dir(core.knowledge.root, core.workspace_id) / f"bundle.workspace.{run_id}.yaml").is_file()


def _state(core: Any, run_id: str, added: str | None = None) -> str:
    """active, off (the person turned the file off), personal (the person called its bytes Personal), deleted (the
    Owner deleted it in the Library) or staged (an import that stopped before it was activated; the next start finishes
    it). `added` as in `left_out`."""
    sid, library = f"source.ingest.{run_id}", core.library
    left = left_out(library, [sid]).get(sid)
    if left or (library._current(sid) or {}).get("withdrawn"):
        return left or DELETED
    return "active" if _live(core, sid) else left_out(library, [sid], added=added).get(sid, "staged")


def _activate(core: Any, run_id: str, added: str | None = None) -> bool:
    """ADR-134 point 10: a Drive import is active on arrival, through the same promote path as a local import. A file
    that is turned off stays off, its new version too. A start that finishes the import passes `added` (`left_out`).
    Older versions of a file the person once took away leave with the archive step, also when this one stays out.
    True when this call turned something on."""
    if not run_id or not core.staging_run_visible(run_id):
        return False
    left = core.collections.kept_out(core.workspace_id, [run_id], added).get(run_id)
    if (
        left in (PERSONAL, DELETED)
        or _state(core, run_id) != "staged"
        or stay_off(core.library, [f"source.ingest.{run_id}"])
    ):
        archive_off(core)
        return False
    scope = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=core.workspace_id)
    bundles = [(run_id, _promote(core, run_id, scope))]
    with _PROMOTE_LOCK:
        bundles = still_wanted(core, bundles, added)
    archive_off(core)
    _shelve_activated(core, *(bundle for _run, bundle in bundles))
    return bool(bundles)


def _gdrive_route(h: Handler, method: str, path: str, qs: dict[str, list[str]], data: dict[str, Any]) -> None:
    """LIVING-002B (ADR-072): Google Drive connect / pick / import / disconnect.
    An import is active on arrival (ADR-134 point 10)."""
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
                    **{key: value for key, value in r.items() if key not in ("picked_sha256", "added_mark")},
                    "state": (state := _state(core, r["run_id"], str(r.get("added_mark") or ""))),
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
            h._json(200, {"ok": True, "auth_url": url}, scrub=False)  # it holds random codes and no secret
        elif method == "POST" and sub == "picker":
            if not h._ui_request_allowed():
                h._json(403, {"ok": False, "error": "forbidden_origin"})
                return
            # The page sends `consent` back with each file: a later file of the pick waits for the ones before it.
            consent = consent_id(core.auto_growth)
            h._json(200, {"ok": True, **oauth.picker_session(), "consent": consent}, scrub=False)
        elif method == "POST" and sub == "import":
            consent = data["consent"] if "consent" in data else consent_id(core.auto_growth)
            summary = h.srv._gdrive_adapter(core).import_file(
                str(data.get("file_id") or ""), consent=consent, added_mark=core.library.marks.new()
            )
            run_id = str(summary.get("run_id") or "")
            summary["revision_of"] = version_before(core.library, f"source.ingest.{run_id}")
            sha, same = str(summary.pop("original_sha256", "")), bool(summary.pop("same_bytes", False))
            keep_original(core.library, f"source.ingest.{run_id}", sha, same=same)
            keep_choice(core.library, f"source.ingest.{run_id}")
            activated = _activate(core, run_id)
            keep_original(
                core.library, f"source.ingest.{run_id}", sha, same=same
            )  # a file in use from now on has its row
            state = _state(core, run_id) if run_id else "staged"
            # Another file with these bytes is off, and the person never turned this one off.
            summary["same_as_off"] = state == OFF and not file_is_off(core.library, f"source.ingest.{run_id}")
            if state == PERSONAL and _live(core, f"source.ingest.{run_id}"):  # its bytes are known only now
                finish_withdrawals(core)
            h._json(
                200,
                {
                    "ok": True,
                    "import": {**summary, "state": state, "active": state == "active", "activated": activated},
                },
            )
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


#: Why the connection failed, by the code of the DriveError.
_NOT_CONNECTED = {
    "certificate_file": (
        (
            "Google Drive 沒有連線，因為 Sai 讀不到這台電腦設定的憑證檔。請修好那個檔案，再回到 Sai 按「連線 Google Drive」；"
            "如果改了憑證檔的設定，請先重新啟動 Sai。"
        ),
        (
            "Google Drive is not connected, because Sai cannot read the certificate file set on this computer. Repair that "
            "file, then go back to Sai and press Connect Google Drive. If you changed the certificate setting, restart Sai "
            "first."
        ),
    ),
    "transport": (
        "Google Drive 沒有連線，因為 Sai 連不到 Google。請確認網路，再回到 Sai 按「連線 Google Drive」。",
        (
            "Google Drive is not connected, because Sai could not reach Google. Check the network, then go back to Sai and "
            "press Connect Google Drive."
        ),
    ),
    "bad_state": (
        "Google Drive 沒有連線，因為這次登入已經過期。請回到 Sai，再按一次「連線 Google Drive」。",
        (
            "Google Drive is not connected, because this sign-in has expired. Go back to Sai and press Connect Google Drive "
            "again."
        ),
    ),
    "scope_denied": (
        "Google Drive 沒有連線，因為 Google 沒有允許 Sai 讀你挑選的檔案。請回到 Sai，再按一次「連線 Google Drive」，並勾選允許。",
        (
            "Google Drive is not connected, because Google did not allow Sai to read the files you pick. Go back to Sai, "
            "press Connect Google Drive again and allow it."
        ),
    ),
}
_NOT_CONNECTED_OTHER = (
    "Google 沒有完成連線。請回到 Sai，再按一次「連線 Google Drive」。",
    "Google did not complete the connection. Go back to Sai and press Connect Google Drive again.",
)


def _gdrive_callback(h: Handler, oauth: Any, qs: dict[str, list[str]]) -> None:
    """Google's redirect lands here in the person's browser: a plain page, never a token."""
    from sai.connectors.gdrive import DriveError

    state = (qs.get("state") or [""])[0]
    code = (qs.get("code") or [""])[0]
    if (qs.get("error") or [""])[0] or not code:
        ok = False
        lines = ("Google Drive 沒有連線（已取消或被拒絕）。", "Google Drive is not connected (canceled or refused).")
    else:
        try:
            oauth.complete(state, code)
            ok = True
            lines = (
                "Google Drive 已連線。可以關閉此分頁，回到 Sai。",
                "Google Drive is connected. You can close this tab and go back to Sai.",
            )
        except DriveError as exc:
            _log.warning("Google Drive did not connect: %r", exc.code)
            ok, lines = False, _NOT_CONNECTED.get(exc.code, _NOT_CONNECTED_OTHER)
    body = (
        f"<!doctype html><meta charset=utf-8><title>Sai</title>"
        f"<div style='font:16px system-ui;margin:3em auto;max-width:32em'>"
        f"<p lang=zh-Hant>{lines[0]}</p><p lang=en>{lines[1]}</p></div>"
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
