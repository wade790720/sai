from __future__ import annotations

import http.client
from pathlib import Path

import pytest

from sai.runtime import server as srv
from sai.sandbox.launcher import SandboxLauncher
from tests.test_audit_corr_001 import _serve

pytestmark = pytest.mark.quick


@pytest.fixture()
def runtime(tmp_path, monkeypatch):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><title>MOCK Sai</title>", encoding="utf-8")
    (dist / "assets" / "app.js").write_text("export default 'MOCK';", encoding="utf-8")
    (dist / "assets" / "app.css").write_text("body{}", encoding="utf-8")
    monkeypatch.setattr(srv, "UI_DIST", dist, raising=False)
    httpd, core, base = _serve(tmp_path)
    yield httpd, core, base, dist
    httpd.shutdown()
    httpd.server_close()


def request(runtime, path, method="GET", headers=None, body=None):
    httpd, _, _, _ = runtime
    conn = http.client.HTTPConnection("127.0.0.1", httpd.server_port, timeout=5)
    try:
        conn.request(method, path, body=body, headers=headers or {})
        resp = conn.getresponse()
        return resp.status, dict(resp.getheaders()), resp.read()
    finally:
        conn.close()


@pytest.mark.parametrize("path", ["/", "/today", "/chats", "/map", "/next", "/library", "/nested/route"])
def test_extensionless_ui_routes_serve_spa(runtime, path):
    status, headers, body = request(runtime, path)
    assert status == 200
    assert headers["Content-Type"].startswith("text/html")
    assert b"MOCK Sai" in body
    assert int(headers["Content-Length"]) == len(body)
    assert headers["X-Content-Type-Options"] == "nosniff"


@pytest.mark.parametrize("name, mime", [("app.js", "text/javascript"), ("app.css", "text/css")])
def test_assets_and_head(runtime, name, mime):
    path = "/assets/" + name
    status, headers, body = request(runtime, path)
    assert status == 200 and headers["Content-Type"].startswith(mime)
    head_status, head_headers, head_body = request(runtime, path, "HEAD")
    assert head_status == 200 and head_body == b""
    assert head_headers["Content-Length"] == str(len(body))


def test_missing_build_is_actionable_and_does_not_build_core(runtime, monkeypatch):
    (runtime[3] / "index.html").unlink()
    monkeypatch.setattr(srv, "get_core", lambda: pytest.fail("UI must not open core stores"))
    status, _, body = request(runtime, "/")
    assert status == 503
    assert "介面尚未 build" in body.decode()


@pytest.mark.parametrize("path", ["/assets/missing.js", "/missing.css", "/v1", "/v1/no-such-api"])
def test_missing_assets_and_api_never_fall_back_to_html(runtime, path):
    status, headers, body = request(runtime, path)
    assert status == 404
    assert b"MOCK Sai" not in body
    assert "text/html" not in headers["Content-Type"]


@pytest.mark.parametrize("path", ["/../secret", "/%2e%2e/secret", "/%252e%252e/secret", "/assets/../index.html", "/assets%5capp.js", "/C:/secret", "/%00", "/%ff", "/%zz", "/%76%31/status", "/v1%2fstatus"])
def test_unsafe_paths_refused(runtime, path):
    status, _, body = request(runtime, path)
    assert status in (400, 403, 404)
    assert b"MOCK Sai" not in body


def test_file_symlink_escape_refused(runtime, tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("PRIVATE")
    link = runtime[3] / "leak.txt"
    try:
        link.symlink_to(secret)
    except OSError:
        pytest.skip("OS does not grant symlink creation")
    status, _, body = request(runtime, "/leak.txt")
    assert status in (403, 404) and b"PRIVATE" not in body


@pytest.mark.parametrize("path", ["/status", "/health", "/events", "/v1/status"])
def test_existing_api_aliases_keep_json(runtime, path):
    status, headers, _ = request(runtime, path)
    assert status == 200 and headers["Content-Type"].startswith("application/json")


def test_own_origin_mutation_and_cli_contract(runtime):
    for headers in ({"Origin": runtime[2]}, {}):
        status, _, _ = request(runtime, "/v1/session/clear", "POST", {"Content-Type": "application/json", **headers}, "{}")
        assert status == 200


@pytest.mark.parametrize("origin", ["http://evil.example", "http://127.0.0.1:1", "null", "http://localhost:5173/path"])
def test_foreign_origin_mutation_refused(runtime, origin):
    status, _, _ = request(runtime, "/v1/session/clear", "POST", {"Origin": origin, "Content-Type": "application/json"}, "{}")
    assert status == 403


@pytest.mark.parametrize("headers, allowed", [({}, False), ({"Sec-Fetch-Site": "cross-site"}, False), ({"Sec-Fetch-Site": "same-site"}, False), ({"Sec-Fetch-Site": "same-origin"}, True), ({"Origin": "http://evil.example", "Sec-Fetch-Site": "same-origin"}, False), ({"Origin": "http://localhost:5173"}, True)])
def test_sensitive_get_requires_browser_provenance(runtime, headers, allowed):
    status, _, _ = request(runtime, "/v1/capture/status", headers=headers)
    assert status == (200 if allowed else 403)


def test_own_origin_sensitive_get_and_cors(runtime):
    status, headers, _ = request(runtime, "/v1/capture/status", headers={"Origin": runtime[2]})
    assert status == 200 and headers["Access-Control-Allow-Origin"] == runtime[2]


def test_sandbox_parent_origin_propagated(tmp_path, monkeypatch):
    monkeypatch.setenv("SAI_ALLOWED_ORIGINS", "https://app.example.com")
    launcher = SandboxLauncher(tmp_path, parent_origins={"http://127.0.0.1:19283", "http://localhost:19283"})
    origins = set(launcher.env()["SAI_ALLOWED_ORIGINS"].split(","))
    assert origins == {"https://app.example.com", "http://127.0.0.1:19283", "http://localhost:19283"}


def test_static_head_and_get_share_keepalive_socket(runtime):
    conn = http.client.HTTPConnection("127.0.0.1", runtime[0].server_port, timeout=5)
    try:
        conn.request("HEAD", "/")
        response = conn.getresponse()
        assert response.status == 200 and response.read() == b""
        first_socket = conn.sock
        conn.request("GET", "/assets/app.js")
        response = conn.getresponse()
        assert response.status == 200 and b"MOCK" in response.read()
        assert conn.sock is first_socket
    finally:
        conn.close()


def test_dist_root_link_cannot_expose_another_directory(runtime, tmp_path):
    dist = runtime[3]
    moved = tmp_path / "outside"
    dist.rename(moved)
    try:
        dist.symlink_to(moved, target_is_directory=True)
    except OSError:
        moved.rename(dist)
        pytest.skip("OS does not grant symlink creation")
    try:
        status, _, body = request(runtime, "/")
        assert status == 403 and b"MOCK Sai" not in body
    finally:
        dist.unlink()
        moved.rename(dist)


@pytest.mark.parametrize("path", ["/v1/attachments/att_000000000000000000000000/preview", "/v1/library/sources/missing/original"])
def test_sensitive_file_gets_accept_only_same_origin_metadata(runtime, path):
    for headers, expected in [
        ({}, 403),
        ({"Sec-Fetch-Site": "cross-site"}, 403),
        ({"Origin": "http://evil.example", "Sec-Fetch-Site": "same-origin"}, 403),
        ({"Sec-Fetch-Site": "same-origin"}, 404),
        ({"Origin": runtime[2]}, 404),
    ]:
        assert request(runtime, path, headers=headers)[0] == expected


def test_sandbox_launcher_receives_configured_listener_origins(runtime, monkeypatch):
    captured = {}
    class FakeLauncher:
        def __init__(self, root, *, parent_origins):
            captured["origins"] = parent_origins
        def status(self):
            return {"running": False}
    monkeypatch.setattr("sai.sandbox.launcher.SandboxLauncher", FakeLauncher)
    monkeypatch.setattr(srv, "_SANDBOX_LAUNCHER", None)
    assert request(runtime, "/v1/sandbox/status")[0] == 200
    port = runtime[0].server_port
    assert captured["origins"] == {f"http://{host}:{port}" for host in ("127.0.0.1", "localhost", "[::1]")}


def test_canonical_api_namespace_keeps_existing_resource_decoding(runtime, monkeypatch):
    seen = []
    def library_route(handler, core, method, path, data=None):
        seen.append(path)
        handler._json(200, {"ok": True})
    monkeypatch.setattr(srv.SaiRuntimeHandler, "_library_route", library_route)
    path = "/v1/library/sources/source%3Aone%20two"
    assert request(runtime, path)[0] == 200
    assert seen == [path]


@pytest.mark.parametrize("host", ["localhost", "localhost:80", "127.0.0.1", "127.0.0.1:80", "[::1]", "[::1]:80"])
def test_default_http_port_uses_browser_canonical_origin(host):
    from types import SimpleNamespace

    handler = object.__new__(srv.SaiRuntimeHandler)
    handler.headers = {"Host": host}
    handler.server = SimpleNamespace(server_address=("127.0.0.1", 80))
    origin = "http://" + host.removesuffix(":80")
    assert handler._ui_origin_allowed(origin)
    assert not handler._ui_origin_allowed(origin + ":19327")
    assert origin in srv._runtime_ui_origins(80)
    assert not any(value.endswith(":80") for value in srv._runtime_ui_origins(80))
