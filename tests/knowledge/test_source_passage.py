from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

from sai.knowledge.library import Library
from tests.knowledge.test_library_delete import _serve
from tests.knowledge.test_source_revisions import PAGES, _drop, _setup, _sid
from tests.test_living_004r1 import WS
from tests.test_runtime_chat_003b import make_pdf

UI = "http://127.0.0.1:5173"


@pytest.fixture
def served(monkeypatch, tmp_path: Path):
    from sai.runtime.core import SaiCore

    core = SaiCore(prefer_mock=True, development_mode=True, workspace_id=WS, persist_knowledge=False)
    core.library, service = _setup(tmp_path)
    httpd, base = _serve(monkeypatch, core)
    yield core, service, base
    httpd.shutdown()


def _passage(base: str, source_id: str, segment_id: str, headers: dict[str, str] | None = None) -> tuple[int, dict]:
    url = f"{base}/v1/library/sources/{urllib.parse.quote(source_id, safe='')}/passage?segment_id={urllib.parse.quote(segment_id)}"
    request = urllib.request.Request(url, headers={"Origin": UI} if headers is None else headers)
    try:
        with urllib.request.urlopen(request, timeout=30) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


def _files(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_a_passage_comes_with_its_neighbours_for_markdown_html_and_pdf(served, tmp_path: Path):
    core, service, base = served
    items = _drop(
        service,
        {
            "d/a.md": "# 標題\n\n第一段。\n\n第二段。\n\n第三段。\n\n第四段。\n".encode(),
            "d/a.html": "<html><body><p>第一段。</p><p>第二段。<script>alert(1)</script></p><p>第三段。</p></body></html>".encode(),
            "d/a.pdf": make_pdf(PAGES),
        },
    )
    before = _files(tmp_path)
    for path, words in (("d/a.md", "第二段。"), ("d/a.html", "第二段。"), ("d/a.pdf", "staffing and hiring plans")):
        rows = core.library.segments(_sid(items[path]))
        at = next(i for i, row in enumerate(rows) if words in row["text"])
        status, body = _passage(base, _sid(items[path]), rows[at]["id"])
        assert status == 200
        assert [s["id"] for s in body["segments"]] == [row["id"] for row in rows[max(0, at - 2) : at + 3]]
        quoted = next(s for s in body["segments"] if s["id"] == rows[at]["id"])
        assert words in quoted["text"] and "<" not in quoted["text"]
        assert quoted["page"] == (2 if path.endswith(".pdf") else None)
    assert _files(tmp_path) == before


def test_a_long_source_sends_only_the_passage(served):
    core, service, base = served
    text = "\n\n".join(f"第 {n} 段的內容。" for n in range(3000)).encode()
    sid = _sid(_drop(service, {"d/long.txt": text})["d/long.txt"])
    rows = core.library.segments(sid)
    assert len(rows) >= 2000
    assert len(_passage(base, sid, rows[1500]["id"])[1]["segments"]) == 5
    assert [s["id"] for s in _passage(base, sid, rows[0]["id"])[1]["segments"]] == [row["id"] for row in rows[:3]]
    assert [s["id"] for s in _passage(base, sid, rows[-1]["id"])[1]["segments"]] == [row["id"] for row in rows[-3:]]


def test_an_old_version_answers_with_its_own_text_and_a_deleted_one_with_not_found(served):
    core, service, base = served
    old = _sid(_drop(service, {"d/r.pdf": make_pdf(PAGES)})["d/r.pdf"])
    new = _sid(_drop(service, {"d/r.pdf": make_pdf([*PAGES[:2], "The launch budget is 9100 dollars."])})["d/r.pdf"])
    assert "7300" in _passage(base, old, "segment.0003")[1]["segments"][-1]["text"]
    assert "9100" in _passage(base, new, "segment.0003")[1]["segments"][-1]["text"]
    core.library.delete(new)
    assert _passage(base, old, "segment.0003") == (404, {"ok": False, "error": "not_found"})


def test_unknown_ids_another_workspace_and_another_site_get_nothing(served, tmp_path: Path):
    core, service, base = served
    sid = _sid(_drop(service, {"d/a.txt": "一。\n\n二。\n".encode()})["d/a.txt"])
    assert _passage(base, "source.nope", "segment.0001") == (404, {"ok": False, "error": "not_found"})
    for segment_id in ("segment.9999", ""):
        assert _passage(base, sid, segment_id) == (404, {"ok": False, "error": "segment_not_found"})
    assert _passage(base, sid, "segment.0001", {})[0] == 403
    assert _passage(base, sid, "segment.0001", {"Origin": "http://evil.example"})[0] == 403
    core.library = Library("workspace.other", root=tmp_path / "other", staging_root=tmp_path / "s")
    assert _passage(base, sid, "segment.0001") == (404, {"ok": False, "error": "not_found"})
