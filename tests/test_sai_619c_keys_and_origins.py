"""SAI-619 M5 and M8: saving keys keeps the running core; GETs that spend or write refuse other sites."""

from __future__ import annotations

import json
import threading
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from sai.knowledge import library_search
from sai.models import secrets
from sai.models.model_catalog import ModelCatalog
from sai.models.providers.openai_compatible import OpenAICompatibleProvider
from sai.models.routing import ModelRouter
from sai.models.schema import ModelResponse
from sai.runtime import server as srv
from sai.runtime.cognition_job import JOB_RUNNING
from sai.runtime.core import SaiCore
from sai.runtime.routes import settings as settings_routes
from tests.isolation import drop_server_core

UI = "http://127.0.0.1:5173"
NEW_KEY = "sk-new-619c-0123456789"


def _serve() -> tuple[ThreadingHTTPServer, HTTPConnection]:
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.SaiRuntimeHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    host, port = httpd.server_address[:2]
    return httpd, HTTPConnection(str(host), int(port), timeout=15)


def _ask(conn: HTTPConnection, method: str, path: str, headers: dict[str, str], body: dict | None = None) -> int:
    data = json.dumps(body).encode() if body is not None else None
    conn.request(method, path, body=data, headers={"Content-Type": "application/json", **headers})
    response = conn.getresponse()
    response.read()
    return response.status


def test_saving_keys_keeps_the_core_and_the_next_call_uses_the_new_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(secrets, "_project_root", lambda: tmp_path)
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
    monkeypatch.setattr(ModelRouter, "_probe", lambda *_: False)
    secrets.reset_dotenv_cache_for_tests()
    drop_server_core()
    core = srv.get_core()
    job = core.cognition_jobs.enqueue(
        run_id="run-619c",
        thread_id="t-619c",
        workspace_id=core.workspace_id,
        universe_id="u",
        user_text="q",
        assistant_text="a",
    )
    core.cognition_jobs.mark_running(job.id)
    in_flight = core.router.providers["qwen"]

    httpd, conn = _serve()
    try:
        assert _ask(conn, "POST", "/v1/providers/keys", {"Origin": UI}, {"qwen": NEW_KEY}) == 200
        after = srv.get_core()
        assert after is core, "saving a key rebuilt the core"
        kept = after.cognition_jobs.get(job.id)
        assert kept is not None and kept.status == JOB_RUNNING
        assert after.cognition_jobs.list_pending(workspace_id=core.workspace_id) == [], (
            "the running job was queued again"
        )

        used: list[str] = []

        def record(self, prompt, api_key, **kwargs):
            used.append(api_key)
            return ModelResponse(text="ok", provider=self.name, model=self.model)

        monkeypatch.setattr(OpenAICompatibleProvider, "_generate_once", record)
        after.router.providers["qwen"].generate("hi")
        in_flight.generate("hi")
        assert used == [NEW_KEY, ""], (
            "the next call must use the new key; a call already holding the old provider keeps it"
        )
    finally:
        conn.close()
        httpd.shutdown()
        httpd.server_close()
        drop_server_core()
        secrets.reset_dotenv_cache_for_tests()


GUARDED = (
    "/v1/library/sources?q=note",
    "/v1/library/jobs",
    "/v1/providers/qwen/models?refresh=1",
    "/v1/providers/qwen/models",
    "/v1/world/graph",
)


@pytest.fixture()
def runtime(monkeypatch: pytest.MonkeyPatch):
    core = SaiCore(prefer_mock=True, development_mode=True, persist_knowledge=True)
    monkeypatch.setattr(srv, "_CORE", core)
    monkeypatch.setattr(settings_routes, "_MODEL_CATALOG", ModelCatalog())
    searches: list[str] = []
    real = library_search.search_sources

    def counted(*args, **kwargs):
        searches.append(kwargs.get("q", ""))
        return real(*args, **kwargs)

    monkeypatch.setattr(library_search, "search_sources", counted)
    httpd, conn = _serve()
    try:
        yield conn, searches
    finally:
        conn.close()
        httpd.shutdown()
        httpd.server_close()


@pytest.mark.parametrize("path", GUARDED)
@pytest.mark.parametrize(
    "headers",
    [{"Sec-Fetch-Site": "cross-site"}, {}, {"Origin": "https://evil.example"}],
    ids=["cross-site", "bare", "evil"],
)
def test_another_site_cannot_get_a_route_that_spends_or_writes(runtime, path, headers):
    conn, searches = runtime
    assert _ask(conn, "GET", path, headers) == 403
    assert searches == [], "a refused search still reached QueryRewriter"


@pytest.mark.parametrize("path", GUARDED)
@pytest.mark.parametrize(
    "headers", [{"Origin": UI}, {"Sec-Fetch-Site": "same-origin"}], ids=["ui-origin", "same-origin"]
)
def test_the_ui_still_gets_them(runtime, path, headers):
    conn, _ = runtime
    assert _ask(conn, "GET", path, headers) == 200


@pytest.mark.parametrize("path", ["/v1/library/sources", "/v1/library/sources?q="])
def test_reads_without_side_effects_stay_open(runtime, path):
    conn, _ = runtime
    assert _ask(conn, "GET", path, {"Sec-Fetch-Site": "cross-site"}) == 200
