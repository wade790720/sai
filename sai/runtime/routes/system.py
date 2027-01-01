"""Status, data erase and the dev shutdown routes: /v1/status, /v1/data, /v1/runtime."""

from __future__ import annotations

import os
import secrets
import threading

from sai import erase
from sai.paths import get_data_dir
from sai.runtime.core import SaiCore
from sai.runtime.routes._handler import Body, Handler, Qs


def handle(h: Handler, core: SaiCore, method: str, path: str, qs: Qs, data: Body) -> None:
    if method == "GET":
        if path == "/v1/status":
            status = core.safe_status()
            status["runtime_identity"] = {
                **status.get("runtime_identity", {}),
                "port": h.srv._BOUND_PORT,
                "data": erase.identity(get_data_dir()),
            }
            h._json(200, {"ok": True, **status})
            return

        if path == "/v1/data/erase":
            h._json(200, {"ok": True, "pending": erase.is_pending(get_data_dir()), "problem": h.srv._ERASE_PROBLEM})
            return

    if method == "POST":
        if path == "/v1/runtime/shutdown":
            # Only the desktop launcher that spawned this process holds the token (desktop/src-tauri/src/runtime.rs).
            # A missing or wrong token reads as an unknown route, and the token is never logged or returned.
            expected = (os.environ.get("SAI_SHUTDOWN_TOKEN") or "").strip()
            got = (h.headers.get("X-Sai-Shutdown-Token") or "").strip()
            if not expected or not got or len(expected) != len(got) or not secrets.compare_digest(expected, got):
                h._json(404, {"ok": False, "error": "not_found"})
                return
            h._json(200, {"ok": True, "shutting_down": True})
            threading.Thread(target=h.server.shutdown, daemon=True).start()
            return

        if path == "/v1/data/erase":
            if data.get("confirm") != erase.CONFIRM_VALUE:
                h._json(400, {"ok": False, "error": "confirm_required"})
                return
            erase.request(get_data_dir())
            h._json(200, {"ok": True, "pending": True})
            return

    h._json(404, {"ok": False, "error": "not_found"})
