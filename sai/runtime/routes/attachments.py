"""Chat attachments: upload, preview, metadata and removal under /v1/attachments."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any, cast
from urllib.parse import unquote

from sai.attachments import AttachmentError
from sai.runtime import http_input
from sai.runtime.core import SaiCore
from sai.runtime.routes._handler import Body, Handler, Qs
from sai.runtime.routes.collections import _upload_collection_file


def _attachment_preview(h: Handler, core: Any, attachment_id: str) -> None:
    """RUNTIME-CHAT-003D: a thumbnail of an IMAGE attachment, re-encoded by the 003C sanitizer (no
    EXIF, GPS or ICC), never the uploaded bytes. Only the allowed UI origin gets it, because an <img>
    on another page sends no Origin."""
    if not h._ui_request_allowed():
        h._json(403, {"ok": False, "error": "forbidden_origin"})
        return
    try:
        rec = core.attachments.resolve(attachment_id, core.workspace_id)
    except AttachmentError as exc:
        h._json(exc.status, exc.payload())
        return
    if not core.attachments.is_image(rec):
        h._json(415, {"ok": False, "error": "preview_not_available", "message": "only images have a preview"})
        return
    from sai.attachments.vision import sanitize

    try:
        image, _ = sanitize(
            core.attachments.store.blob_path(rec.sha256),
            rec.kind,
            {"max_side_px": 480, "max_pixels": 480 * 480, "max_payload_bytes": 400_000},
        )
    except ValueError:
        h._json(422, {"ok": False, "error": "image_unreadable"})
        return
    h.send_response(200)
    h.send_header("Content-Type", image.mime)
    h.send_header("X-Content-Type-Options", "nosniff")
    h.send_header("Cache-Control", "private, no-store")
    h.send_header("Content-Security-Policy", "default-src 'none'")
    h._cors()
    h.send_header("Content-Length", str(len(image.data)))
    h._send_connection_header()
    h.end_headers()
    h.wfile.write(image.data)
    h._finish_response_lifecycle()


def _upload_attachment(h: Handler) -> None:
    """POST /v1/attachments: raw bytes as application/octet-stream, the display name in X-Sai-Filename
    (percent-encoded UTF-8). The response carries an attachment_id, never a path."""
    ctype = (h.headers.get("Content-Type") or "").split(";")[0].strip().lower()
    if ctype != "application/octet-stream":
        h._json(
            415,
            {
                "ok": False,
                "error": "upload_content_type_required",
                "message": "upload the raw file as application/octet-stream",
            },
        )
        return
    core = h.srv.get_core()
    if h.headers.get("X-Sai-Collection"):
        _upload_collection_file(h, core)
        return
    limits = core.attachments.limits
    try:
        filename = unquote(h.headers.get("X-Sai-Filename") or "", errors="strict")
    except UnicodeDecodeError:
        filename = ""

    def stream(sink: Callable[[bytes], None]) -> int:
        n = http_input.stream_body(
            h.rfile,
            cast("Mapping[str, str]", h.headers),
            h.connection,
            max_bytes=limits.upload_bytes,
            deadline_s=limits.upload_deadline_s,
            required=True,
            sink=sink,
        )
        h._mark_body_consumed()
        return n

    try:
        declared = http_input.declared_length(cast("Mapping[str, str]", h.headers))
        if declared is None or h.headers.get("Transfer-Encoding"):
            stream(lambda _chunk: None)
        rec = core.attachments.upload(
            stream, declared_length=declared or 0, filename=filename, workspace_id=core.workspace_id
        )
    except http_input.BodyError as exc:
        if exc.code == "body_too_large":
            h._json(
                413,
                AttachmentError(
                    413,
                    "attachment_too_large",
                    "the file is larger than any accepted type",
                    limit=limits.upload_bytes,
                ).payload(),
            )
            return
        h._reject_body(exc)
        return
    except AttachmentError as exc:
        h._json(exc.status, exc.payload())
        return
    h._json(201, {"ok": True, "attachment": core.attachments.receipt(rec)})


def handle(h: Handler, core: SaiCore, method: str, path: str, qs: Qs, data: Body) -> None:
    if method == "GET":
        if path.startswith("/v1/attachments/") and path.endswith("/preview"):
            _attachment_preview(h, core, path[len("/v1/attachments/") : -len("/preview")])
            return

        if path.startswith("/v1/attachments/"):
            # RUNTIME-CHAT-003A: metadata only; the bytes are never served back.
            try:
                rec = core.attachments.resolve(path[len("/v1/attachments/") :], core.workspace_id)
            except AttachmentError as exc:
                h._json(exc.status, exc.payload())
                return
            h._json(200, {"ok": True, "attachment": core.attachments.receipt(rec)})
            return

    if method == "DELETE" and path.startswith("/v1/attachments/"):
        try:
            rec = core.attachments.remove(path[len("/v1/attachments/") :], core.workspace_id)
        except AttachmentError as exc:
            h._json(exc.status, exc.payload())
            return
        h._json(200, {"ok": True, "attachment": rec.summary()})
        return

    h._json(404, {"ok": False, "error": "not_found"})
