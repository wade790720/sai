"""Read-only Google Drive v3 client (LIVING-002B).

Three GETs and nothing else: file metadata, Google Docs export, and file
download. Any other method or path is refused before the network is touched
— asserted by test — so this client cannot write back to anyone's Drive.
"""

from __future__ import annotations

import json
import re
from typing import Any, Callable, Optional

import httpx

from sai.connectors.gdrive.oauth import DriveError

DRIVE_API = "https://www.googleapis.com/drive/v3"
# A file id is Google's own token; anything else is not forwarded.
FILE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{10,200}$")
_READ_PATHS = (re.compile(r"^/files/[A-Za-z0-9_-]+$"), re.compile(r"^/files/[A-Za-z0-9_-]+/export$"))

METADATA_FIELDS = "id,name,mimeType,size,parents,webViewLink,createdTime,modifiedTime,trashed,owners(displayName)"
# One import is one document. Google itself caps Docs export at 10 MB.
MAX_BYTES = 10 * 1024 * 1024


class DriveClient:
    """`token_source` returns a fresh access token (DriveOAuth.access_token)."""

    def __init__(
        self,
        token_source: Callable[[], str],
        *,
        transport: Optional[httpx.BaseTransport] = None,
        timeout: float = 30.0,
        max_bytes: int = MAX_BYTES,
    ) -> None:
        self._token = token_source
        self._transport = transport
        self._timeout = timeout
        self.max_bytes = max_bytes

    def metadata(self, file_id: str) -> dict[str, Any]:
        try:
            data = json.loads(self._get(f"/files/{file_id}", {"fields": METADATA_FIELDS}))
        except ValueError as exc:
            raise DriveError("bad_response", "Drive returned unreadable metadata", status=502) from exc
        if not isinstance(data, dict):
            raise DriveError("bad_response", "Drive returned unreadable metadata", status=502)
        return data

    def export(self, file_id: str, mime_type: str) -> bytes:
        return self._get(f"/files/{file_id}/export", {"mimeType": mime_type})

    def download(self, file_id: str) -> bytes:
        return self._get(f"/files/{file_id}", {"alt": "media"})

    def _get(self, path: str, params: dict[str, str]) -> bytes:
        if not any(p.match(path) for p in _READ_PATHS):
            raise DriveError("write_forbidden", f"GET {path} is not an allowed Drive read", status=400)
        headers = {"Authorization": f"Bearer {self._token()}"}
        try:
            with httpx.Client(timeout=self._timeout, transport=self._transport) as client:
                with client.stream("GET", DRIVE_API + path, params=params, headers=headers) as response:
                    if response.status_code != 200:
                        response.read()
                        raise _error_for(response.status_code)
                    body = bytearray()
                    for chunk in response.iter_bytes():
                        body.extend(chunk)
                        if len(body) > self.max_bytes:
                            raise DriveError(
                                "too_large",
                                f"this file is larger than {self.max_bytes // (1024 * 1024)} MB",
                                hint="split it, or import a smaller file",
                                status=413,
                            )
                    return bytes(body)
        except httpx.HTTPError as exc:
            raise DriveError("transport", f"Drive request failed: {exc}", hint="check the network", status=502) from exc


def _error_for(status: int) -> DriveError:
    # 403 and 404 stay distinct: "no permission" must never read as "not there".
    if status == 401:
        return DriveError("unauthorized", "Google refused the access token", hint="connect Google Drive again", status=409)
    if status == 403:
        return DriveError(
            "forbidden",
            "Sai has no access to this file",
            hint="drive.file only opens files you pick in Google Picker — pick it there",
            status=403,
        )
    if status == 404:
        return DriveError("not_found", "no such Drive file, or it was not picked for Sai", hint="pick it in Google Picker", status=404)
    if status == 429:
        return DriveError("rate_limited", "Google Drive rate limit reached", hint="wait a moment and try again", status=429)
    return DriveError("drive_error", f"Google Drive answered {status}", hint="try again later", status=502)
