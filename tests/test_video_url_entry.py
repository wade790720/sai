"""VIDEO-URL-ENTRY: a link dropped on Home is read into Sources without a
conversation (POST /v1/sources/read), with the same read events a chat read
emits. No network: the fetcher is a fake."""

from __future__ import annotations

from pathlib import Path

import pytest

from sai.runtime.core import SaiCore
from sai.runtime.personal_context import PersonalContextStore
from sai.runtime.read_now import ReadNowService
from tests.test_excerpts_m2 import _call
from tests.test_reset_context_workspace import _serve
from tests.test_runtime_chat_002 import PAGE, FakeFetcher

WS = "workspace.local-default"


@pytest.fixture
def served(monkeypatch, tmp_path: Path):
    core = SaiCore(prefer_mock=True, development_mode=True, workspace_id=WS,
                   personal_context=PersonalContextStore(persist=True, persist_dir=tmp_path / "context"),
                   read_now=ReadNowService(fetcher=FakeFetcher(PAGE), transcript_lookup=lambda v: None))
    httpd, base = _serve(monkeypatch, core)
    yield core, base
    httpd.shutdown()


def test_read_source_reads_the_page_and_notes_the_event(served):
    core, base = served
    status, body = _call("POST", f"{base}/v1/sources/read", {"url": "https://example.com/post"})
    assert status == 200, body
    assert body["ok"] is True and body["source"]["status"] == "READ" and body["source"]["host"] == "example.com"
    assert "text" not in body["source"]  # the page text never leaves the runtime through this route
    kinds = [e["event_type"] for e in core.recent_events(10)]
    assert "source.read.completed" in kinds and "core.run.completed" not in kinds  # no conversation was started

    assert _call("POST", f"{base}/v1/sources/read", {"url": "ftp://example.com/x"})[0] == 400
    assert _call("POST", f"{base}/v1/sources/read", {})[0] == 400
