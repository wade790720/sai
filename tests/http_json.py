"""JSON request helper for tests against a local runtime."""

from __future__ import annotations

import json
import urllib.error
import urllib.request

ORIGIN = "http://localhost:5173"


def _call(method: str, url: str, body: dict | None = None, origin: str | None = ORIGIN) -> tuple[int, dict]:
    headers = {"Content-Type": "application/json"}
    if origin:
        headers["Origin"] = origin
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"{}")
