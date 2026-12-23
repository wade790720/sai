from __future__ import annotations

import json
from pathlib import Path

import pytest

from sai.models.provider_settings import ProviderSettingsStore
from tests.test_runtime_chat_003a import http

pytestmark = pytest.mark.quick

WS = "workspace.local-default"
JSON_HEADERS = {"Content-Type": "application/json"}


@pytest.fixture()
def server(tmp_path: Path):
    from tests.test_audit_corr_001 import _serve

    httpd, core, base = _serve(tmp_path)
    yield core, base
    httpd.shutdown()


def test_empty_workspace_needs_first_run_until_marked_done(server):
    core, base = server
    status, body = http("GET", f"{base}/v1/first-run")
    assert status == 200 and body["empty"] is True and body["done"] is False and body["needed"] is True
    assert body["tenant_id"] == core.workspace_id

    preview = http("GET", f"{base}/v1/library/auto-growth")[1]["preview"]
    consent = {"provider": preview["provider"], "egress_host": preview["egress_host"], "max_tokens": 50_000}
    payload = json.dumps({"auto_organize": True, **consent}).encode()
    status, body = http("POST", f"{base}/v1/first-run", payload, JSON_HEADERS)
    assert status == 200 and body["done"] is True and body["needed"] is False
    status, body = http("GET", f"{base}/v1/first-run")
    assert body["needed"] is False


def test_workspace_with_personal_context_is_not_sent_through_first_run(server):
    core, base = server
    core.personal_context.create(category="GOAL", title="跑半馬", content="今年跑完半馬", origin="DECLARED",
                                 provenance="manual", workspace_id=core.workspace_id)
    status, body = http("GET", f"{base}/v1/first-run")
    assert status == 200 and body["empty"] is False and body["done"] is False and body["needed"] is False


def test_foreign_origin_cannot_mark_first_run_done(server):
    _core, base = server
    status, _ = http("POST", f"{base}/v1/first-run", b"{}", {**JSON_HEADERS, "Origin": "http://evil.example"})
    assert status == 403
    assert http("GET", f"{base}/v1/first-run")[1]["done"] is False


def test_done_is_stored_with_tenant_id_and_reloads(tmp_path: Path):
    path = tmp_path / "provider_settings.json"
    store = ProviderSettingsStore(path)
    assert store.first_run_done(WS) is False
    store.mark_first_run_done(WS)
    first = json.loads(path.read_text(encoding="utf-8"))["first_run"][WS]
    assert first["tenant_id"] == WS and first["version"] == 1
    store.mark_first_run_done(WS)
    assert json.loads(path.read_text(encoding="utf-8"))["first_run"][WS] == first
    again = ProviderSettingsStore(path)
    assert again.first_run_done(WS) is True and again.first_run_done("workspace.other") is False


def test_a_settings_file_from_before_first_run_still_loads(tmp_path: Path):
    path = tmp_path / "provider_settings.json"
    path.write_text(json.dumps({"workspace_id": WS, "providers": {"anthropic": {"enabled": True}}}), encoding="utf-8")
    store = ProviderSettingsStore(path)
    assert store.get("anthropic") == {"enabled": True} and store.first_run_done(WS) is False
