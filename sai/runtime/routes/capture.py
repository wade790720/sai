"""Every /v1/capture/* request of the browser extension and its Settings pairing."""

from __future__ import annotations

from typing import cast
from urllib.parse import parse_qs, urlparse

from sai.errors import PersistenceError
from sai.runtime.capture import EXTENSION_ORIGIN, CaptureError
from sai.runtime.routes._handler import Handler
from sai.runtime.routes.excerpts import _excerpt_write


def _capture_route(h: Handler, method: str, path: str) -> None:
    """SAI-V4-PRODUCTION-M5 (ADR-067): every /v1/capture/* request.
    Extension routes need X-Sai-Capture-Token plus the paired Origin;
    Settings routes need an allowed UI origin. The token opens nothing else."""
    core = h.srv.get_core()
    store, ws = core.capture, core.workspace_id
    origin, token = h.headers.get("Origin"), h.headers.get("X-Sai-Capture-Token")
    content_type = (h.headers.get("Content-Type") or "").split(";")[0].strip().lower()
    if method != "GET" and content_type in h._SIMPLE_CONTENT_TYPES:
        h._json(403, {"ok": False, "error": "unsupported_content_type"})
        return

    if path == "/v1/capture/hello" and method == "GET":
        # CAPTURE-HELLO-ORIGIN-001: Chrome background GETs often omit Origin, so an absent Origin passes
        # on the Workspace's pairing; a present but non-matching Origin is refused.
        challenge = (cast("list[str | None] | None", parse_qs(urlparse(h.path).query).get("challenge")) or [None])[0]
        if origin is not None and not EXTENSION_ORIGIN.fullmatch(origin):
            h._json(403, {"ok": False, "error": "forbidden_origin"})
            return
        try:
            proof = store.hello_proof(ws, origin, challenge)
        except CaptureError as err:
            h._json(err.status, {"ok": False, "error": err.code})
            return
        if proof is None:
            h._json(401, {"ok": False, "error": "not_paired"})
            return
        h._capture_cors = True
        h._json(200, {"ok": True, "proof": proof})
        return

    if path == "/v1/capture/pair/complete" and method == "POST":
        if not (origin and EXTENSION_ORIGIN.fullmatch(origin)):
            h._json(403, {"ok": False, "error": "forbidden_origin"})
            return
        data = h._read_json(path)
        if data is None:
            return
        h._capture_cors = True
        if data.get("extension_origin") != origin:
            h._json(403, {"ok": False, "error": "origin_mismatch"})
            return
        try:
            new_token = store.complete(ws, data.get("code"), origin)
        except CaptureError as err:
            h._json(err.status, {"ok": False, "error": err.code})
            return
        except PersistenceError as err:
            h._json(500, {"ok": False, "error": str(err), "durable": False})
            return
        h._json(201, {"ok": True, "token": new_token, "workspace_label": ws}, scrub=False)
        return

    if path == "/v1/capture/highlight" or (path == "/v1/capture/status" and token is not None):
        refused = store.check(ws, token, origin)
        if refused is not None:
            h._json(refused[0], {"ok": False, "error": refused[1]})
            return
        if path == "/v1/capture/status" and method == "GET":
            h._capture_cors = True
            h._json(200, {"ok": True, "paired": True, "workspace_label": ws})
            return
        if method != "POST" or path == "/v1/capture/status":
            h._json(404, {"ok": False, "error": "not_found"})
            return
        data = h._read_json(path)
        if data is None:
            return
        h._capture_cors = True
        _excerpt_write(h, 201, lambda: core.create_excerpt(data, via_capture=True))
        return

    if not h._ui_request_allowed():
        h._json(403, {"ok": False, "error": "forbidden_origin"})
        return
    if path == "/v1/capture/pair" and method == "POST":
        if h._read_json(path) is None:
            return
        h._json(201, {"ok": True, **store.new_code(ws)})
        return
    if path == "/v1/capture/pair" and method == "DELETE":
        try:
            revoked = store.revoke(ws)
        except PersistenceError as err:
            h._json(500, {"ok": False, "error": str(err), "durable": False})
            return
        h._json(200, {"ok": True, "revoked": revoked})
        return
    if path == "/v1/capture/status" and method == "GET":
        pair = store.pairing(ws)
        extra = {"extension_origin": pair["extension_origin"], "paired_at": pair["created_at"]} if pair else {}
        h._json(200, {"ok": True, "paired": pair is not None, **extra})
        return
    h._json(404, {"ok": False, "error": "not_found"})
