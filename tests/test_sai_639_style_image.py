"""SAI-639: GET /v1/context/{id}/image returns that item's imported image and nothing else."""

from __future__ import annotations

import io
import json
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest
from PIL import Image

from sai.models.providers.openai_compatible import OpenAICompatibleProvider
from tests.test_audit_corr_001 import _serve

ORIGIN = "http://localhost:5173"


def _png(mark: tuple[int, int, int]) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), mark).save(buf, format="PNG")
    return buf.getvalue()


def _feed(data: bytes):
    def stream(sink):
        sink(data)
        return len(data)

    return stream


def _raw(url: str, headers: dict[str, str]) -> tuple[int, bytes]:
    req = urllib.request.Request(url, method="GET", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def _get(
    base: str, item_id: str, *, query: str = "", origin: str | None = ORIGIN, fetch_site: str | None = None
) -> tuple[int, bytes]:
    headers: dict[str, str] = {}
    if origin is not None:
        headers["Origin"] = origin
    if fetch_site is not None:
        headers["Sec-Fetch-Site"] = fetch_site
    return _raw(f"{base}/v1/context/{item_id}/image{query}", headers)


@pytest.fixture()
def server(tmp_path: Path):
    httpd, core, base = _serve(tmp_path)
    yield core, base, tmp_path
    httpd.shutdown()
    httpd.server_close()


def test_the_endpoint_returns_only_that_items_image(server, monkeypatch) -> None:
    core, base, tmp_path = server
    called = []

    def refuse(self, prompt, **kwargs):
        called.append(kwargs.get("images"))
        raise AssertionError("a style-image read must not call a model")

    monkeypatch.setattr(OpenAICompatibleProvider, "generate", refuse)
    red, blue = _png((200, 40, 40)), _png((40, 40, 200))
    svc = core.collections
    cid = svc.create(core.workspace_id, "初始養分")["id"]
    svc.add_file(cid, core.workspace_id, "drop/喜歡的貼文風格/s1.png", _feed(red))
    svc.add_file(cid, core.workspace_id, "drop/另一組參考/s2.png", _feed(blue))
    svc.inventory(cid, core.workspace_id)
    svc.confirm(cid, core.workspace_id, {}, core.personal_context)
    by_path = {
        i.metadata["collection_path"]: i for i in core.personal_context.list_active(workspace_id=core.workspace_id)
    }
    first, second = by_path["喜歡的貼文風格/s1.png"], by_path["另一組參考/s2.png"]
    assert first.content == "風格參考圖（style reference image）：喜歡的貼文風格/s1.png"

    status, body = _get(base, first.id)
    assert status == 200 and body == red and blue not in body
    status, body = _get(base, second.id)
    assert status == 200 and body == blue and red not in body
    assert first.content == "風格參考圖（style reference image）：喜歡的貼文風格/s1.png"

    status, body = _get(base, first.id, origin=None, fetch_site="same-origin")
    assert status == 200 and body == red
    status, body = _get(base, first.id, origin=None)
    assert status == 403 and json.loads(body)["error"] == "forbidden_origin"
    status, body = _get(base, first.id, origin="https://evil.example")
    assert status == 403 and json.loads(body)["error"] == "forbidden_origin" and red not in body

    note = core.personal_context.create(
        category="PREFERENCE",
        title="茶",
        content="你喜歡茶",
        origin="DECLARED",
        provenance="manual",
        workspace_id=core.workspace_id,
    )
    status, body = _get(base, note.id)
    assert status == 404 and json.loads(body)["error"] == "not_found" and red not in body
    status, body = _get(base, "ctx_doesnotexist")
    assert status == 404 and json.loads(body)["error"] == "not_found"
    status, body = _get(base, first.id, query="?path=" + urllib.parse.quote(second.metadata["collection_path"]))
    assert status == 400 and json.loads(body)["error"] == "rejected" and blue not in body and red not in body
    sha = svc.original(core.workspace_id, f"collection:{cid}/另一組參考/s2.png")[0].name
    status, body = _get(base, first.id, query=f"?sha={sha}")
    assert status == 400 and json.loads(body)["error"] == "rejected" and blue not in body

    secret = tmp_path / "secret.png"
    secret.write_bytes(b"SECRET-OUTSIDE")
    escaped = core.personal_context.create(
        category="PREFERENCE",
        title="x",
        content="風格參考圖（style reference image）：../secret.png",
        origin="INFERRED",
        provenance="imported",
        workspace_id=core.workspace_id,
        metadata={"source": "collection_intake", "collection_id": cid, "collection_path": "../secret.png"},
    )
    status, body = _get(base, escaped.id)
    assert status == 404 and json.loads(body)["error"] == "not_found" and b"SECRET-OUTSIDE" not in body
    status, body = _get(base, "a/b")
    assert status == 404 and b"SECRET-OUTSIDE" not in body

    other = core.personal_context.create(
        category="PREFERENCE",
        title="s1.png",
        content="風格參考圖（style reference image）：喜歡的貼文風格/s1.png",
        origin="INFERRED",
        provenance="imported",
        workspace_id="workspace.other",
        metadata={"source": "collection_intake", "collection_id": cid, "collection_path": "喜歡的貼文風格/s1.png"},
    )
    status, body = _get(base, other.id)
    assert status == 404 and json.loads(body)["error"] == "not_found" and red not in body

    gone = svc.original(core.workspace_id, f"collection:{cid}/喜歡的貼文風格/s1.png")[0]
    gone.unlink()
    status, body = _get(base, first.id)
    assert status == 404 and json.loads(body)["error"] == "image_missing"
    assert called == []
