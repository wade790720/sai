"""HOME-FEEDBACK-FIXES: Home's model switch saves without a test request.

`POST /v1/providers/{id}/settings` with `check: false` saves the model only:
no provider call, the route shows UNVERIFIED until a real turn answers on it.
Without `check` (the Settings page) the switch is still tested at once.
"""

from __future__ import annotations

import json
import threading
import urllib.request
from http.server import ThreadingHTTPServer

from sai.models.provider_keys import control_view

from tests.test_runtime_settings_002 import Qwen, _post, _router


def _serve(monkeypatch, qwen: Qwen):
    from sai.runtime import server as server_module
    from sai.runtime.core import SaiCore

    router = _router(monkeypatch, qwen=qwen, qwen_model="qwen-plus-latest")
    core = SaiCore(router=router, prefer_mock=False, development_mode=True, growth_enabled=False)
    monkeypatch.setattr(server_module, "_CORE", core)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server_module.SaiRuntimeHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, f"http://127.0.0.1:{httpd.server_address[1]}", core


def test_check_false_saves_without_any_provider_request(monkeypatch):
    qwen = Qwen(exhausted=())
    httpd, base, core = _serve(monkeypatch, qwen)
    try:
        status, body = _post(f"{base}/v1/providers/qwen/settings", {"model": "qwen-plus", "check": False})
        assert status == 200
        assert body["verified"] is False and body["check"] is None
        assert qwen.calls == []  # no chat request: nothing was spent
        assert core.router.providers["qwen"].model == "qwen-plus"
    finally:
        httpd.shutdown()


def test_settings_switch_without_check_field_still_tests_the_route(monkeypatch):
    qwen = Qwen(exhausted=())
    httpd, base, _ = _serve(monkeypatch, qwen)
    try:
        status, body = _post(f"{base}/v1/providers/qwen/settings", {"model": "qwen-plus"})
        assert status == 200
        assert "verified" not in body
        assert body["check"]["ok"] is True
        assert qwen.calls == ["qwen-plus"]
        card = next(c for c in body["providers"] if c["id"] == "qwen")
        assert card["health"] == "AVAILABLE"
    finally:
        httpd.shutdown()


def test_unverified_route_is_visible_and_clears_after_a_real_turn(monkeypatch):
    qwen = Qwen(exhausted=())
    httpd, base, core = _serve(monkeypatch, qwen)
    try:
        _post(f"{base}/v1/providers/qwen/settings", {"model": "qwen-plus", "check": False})
        with urllib.request.urlopen(f"{base}/v1/providers", timeout=10) as resp:
            view = json.loads(resp.read())
        card = next(c for c in view["providers"] if c["id"] == "qwen")
        assert (card["model"], card["health"]) == ("qwen-plus", "UNVERIFIED")
        assert card["route"]["unverified_since"] is not None

        assert core.router.generate("hi").model == "qwen-plus"  # the real turn the badge waits for
        card = next(c for c in control_view(core.router)["providers"] if c["id"] == "qwen")
        assert card["health"] == "AVAILABLE"
    finally:
        httpd.shutdown()
