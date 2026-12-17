"""The Tavily key is set and removed in Settings through the model-key path.

Real TavilySearchAdapter on an httpx.MockTransport: no network, no real key,
no real `.env.local` (secrets writes into tmp_path).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast

import httpx
import pytest

from sai.models import provider_keys, secrets
from sai.models.provider_keys import remove_keys, save_keys
from sai.models.secrets import scrub_secrets
from sai.runtime import search as S
from tests.isolation import drop_server_core
from tests.test_living_004c_search import _core, _go, _run

pytestmark = pytest.mark.usefixtures("conversation_growth_on")

CFG = S.config_for("tavily", enabled=True)
GRANT = {"granted": True, "provider": "tavily", "egress_host": "api.tavily.com", "max_searches": 5}
KEY = "tvly-test-0000-settings-key"


@pytest.fixture()
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(secrets, "_project_root", lambda: tmp_path)
    for name in ["TAVILY_API_KEY"] + [f"TAVILY_API_KEY_{i}" for i in range(2, 10)]:
        monkeypatch.delenv(name, raising=False)
    secrets.reset_dotenv_cache_for_tests()
    yield tmp_path
    secrets.reset_dotenv_cache_for_tests()


@pytest.fixture()
def tavily():
    calls: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={"results": [], "usage": {"credits": 1}})

    adapter = S.TavilySearchAdapter(transport=httpx.MockTransport(handle))
    return adapter, calls


def test_without_a_key_no_search_leaves_the_computer(env: Path, tavily) -> None:
    adapter, calls = tavily
    core = _core(env / "core", brave=adapter, config=CFG)
    assert core.search_status()["key_configured"] is False and core.search_status()["available"] is False
    _go(core, consent=GRANT)
    assert _run(core)["search"]["refused"] == "NOT_CONFIGURED"
    assert core.set_standing_consent(True)[0] == "NOT_CONFIGURED"
    assert adapter.search("anything").error_code == "NOT_CONFIGURED"
    assert calls == []


def test_saved_key_applies_at_once_and_removal_turns_search_off(env: Path, tavily) -> None:
    adapter, _ = tavily
    core = _core(env / "core", brave=adapter, config=CFG)

    result = save_keys({"tavily": KEY})
    assert result["written"] == ["tavily"]
    assert f"TAVILY_API_KEY={KEY}" in (env / ".env.local").read_text(encoding="utf-8")
    assert KEY not in json.dumps(scrub_secrets(result))
    assert core.search_status()["key_configured"] is True
    assert KEY not in json.dumps(core.search_status())

    assert remove_keys(["tavily"]) == ["tavily"]
    assert "TAVILY_API_KEY" not in (env / ".env.local").read_text(encoding="utf-8")
    assert core.search_status()["key_configured"] is False


def test_remove_rejects_a_slot_outside_the_allowlist(env: Path) -> None:
    with pytest.raises(ValueError):
        remove_keys(["PATH"])
    assert provider_keys.slot_for("TAVILY_API_KEY").id == "tavily"


def test_http_save_then_remove_never_returns_the_key(env: Path) -> None:
    # The server core is process-wide. A test earlier in this worker can leave its router there.
    drop_server_core()
    import threading
    from http.client import HTTPConnection
    from http.server import ThreadingHTTPServer

    from sai.runtime import server as srv

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.SaiRuntimeHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    headers = {"Origin": "http://127.0.0.1:5173", "Content-Type": "application/json"}

    def post(body: dict) -> tuple[int, str]:
        conn = HTTPConnection(*httpd.server_address, timeout=15)
        conn.request("POST", "/v1/providers/keys", body=json.dumps(body).encode(), headers=headers)
        r = conn.getresponse()
        out = (r.status, r.read().decode())
        conn.close()
        return out

    try:
        status, raw = post({"tavily": KEY})
        assert status == 200 and KEY not in raw and json.loads(raw)["written"] == ["tavily"]
        status, raw = post({"remove": ["tavily"]})
        assert status == 200 and json.loads(raw)["removed"] == ["tavily"]
        assert "TAVILY_API_KEY" not in (env / ".env.local").read_text(encoding="utf-8")
        assert post({"remove": "tavily"})[0] == 400
    finally:
        httpd.shutdown()
        httpd.server_close()
        drop_server_core()


def test_a_core_left_in_the_process_does_not_serve_the_key_request(env: Path) -> None:
    from sai.runtime import server as srv
    from tests.test_living_003 import FakeRouter

    class _Left:
        router = FakeRouter({})

        class workers:
            @staticmethod
            def stop() -> None:
                return None

    srv._CORE = cast(Any, _Left())
    try:
        test_http_save_then_remove_never_returns_the_key(env)
    finally:
        drop_server_core()
