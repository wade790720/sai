"""Import the SAI-313 synthetic Instagram export through the real HTTP routes, in the order the UI uses.

usage: python docs/reports/2026-11-08-sai-317/import_instagram.py http://127.0.0.1:8831
Only run it against an isolated runtime (SAI_AUTOSTART=isolated, scratch SAI_ROOT).
"""

from __future__ import annotations

import io
import json
import sys
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

FIXTURE = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "instagram_export"
base = sys.argv[1].rstrip("/")


def call(method: str, path: str, body: bytes = b"", headers: dict[str, str] | None = None) -> dict:
    req = urllib.request.Request(base + path, data=body or None, method=method, headers=headers or {})
    with urllib.request.urlopen(req, timeout=60) as resp:
        out = json.loads(resp.read())
    print(f"{method} {path} -> {resp.status}")
    return out


buf = io.BytesIO()
with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
    for f in sorted(FIXTURE.rglob("*")):
        if f.is_file():
            z.writestr(f.relative_to(FIXTURE).as_posix(), f.read_bytes())

js = {"Content-Type": "application/json"}
cid = call("POST", "/v1/collections", json.dumps({"name": "instagram"}).encode(), js)["collection"]["id"]
up = call("POST", "/v1/attachments", buf.getvalue(), {"Content-Type": "application/octet-stream", "X-Sai-Collection": cid,
          "X-Sai-Path": urllib.parse.quote("instagram.zip"), "X-Sai-Source": "instagram"})
print("  posts", up["collection_file"]["posts"], "files", up["collection_file"]["files"])
call("POST", f"/v1/collections/{cid}/inventory", b"{}", js)
call("POST", f"/v1/collections/{cid}/release", b"{}", js)
view = call("POST", f"/v1/collections/{cid}/confirm", json.dumps({"routes": {}}).encode(), js)["collection"]
print("  items", [(i["path"], i["status"], i["route"]) for i in view["items"]])
ctx = call("GET", "/v1/context?limit=50")["items"]
print("  context", [(c["title"], c["lifecycle"]) for c in ctx])
