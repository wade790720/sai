"""RUNTIME-SHUTDOWN-DEV-ONLY-001 — shutdown only with SAI_SHUTDOWN_TOKEN."""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from sai.runtime.core import SaiCore


def _post(url: str, headers: dict[str, str] | None = None) -> tuple[int, dict]:
    req = urllib.request.Request(
        url,
        data=b"{}",
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Origin": "http://localhost:5173",
            **(headers or {}),
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8")
        try:
            parsed = json.loads(body)
        except json.JSONDecodeError:
            parsed = {"raw": body}
        return exc.code, parsed


def _serve(monkeypatch, *, token: str | None) -> tuple[ThreadingHTTPServer, str]:
    from sai.runtime import server as srv

    monkeypatch.setattr(srv, "_CORE", SaiCore(prefer_mock=True, development_mode=False))
    if token is None:
        monkeypatch.delenv("SAI_SHUTDOWN_TOKEN", raising=False)
    else:
        monkeypatch.setenv("SAI_SHUTDOWN_TOKEN", token)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.SaiRuntimeHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, f"http://127.0.0.1:{httpd.server_address[1]}"


@pytest.mark.quick
def test_shutdown_without_env_token_is_404(monkeypatch) -> None:
    httpd, base = _serve(monkeypatch, token=None)
    try:
        code, body = _post(f"{base}/v1/runtime/shutdown")
        assert code == 404
        assert body.get("error") == "not_found"
        with urllib.request.urlopen(f"{base}/v1/status", timeout=5) as resp:
            assert resp.status == 200
    finally:
        httpd.shutdown()


@pytest.mark.quick
def test_shutdown_with_wrong_header_is_404(monkeypatch) -> None:
    httpd, base = _serve(monkeypatch, token="correct-token-value-32chars!!")
    try:
        code, body = _post(
            f"{base}/v1/runtime/shutdown",
            {"X-Sai-Shutdown-Token": "wrong-token-value-32chars!!!!"},
        )
        assert code == 404
        assert body.get("error") == "not_found"
        with urllib.request.urlopen(f"{base}/v1/status", timeout=5) as resp:
            assert resp.status == 200
    finally:
        httpd.shutdown()


@pytest.mark.quick
def test_shutdown_with_matching_token_stops_the_server(monkeypatch) -> None:
    token = "matching-shutdown-token-32ch!!"
    httpd, base = _serve(monkeypatch, token=token)
    try:
        code, body = _post(
            f"{base}/v1/runtime/shutdown",
            {"X-Sai-Shutdown-Token": token},
        )
        assert code == 200
        assert body.get("shutting_down") is True
        deadline = time.time() + 5
        while time.time() < deadline:
            try:
                urllib.request.urlopen(f"{base}/v1/status", timeout=1)
            except OSError:
                break
            time.sleep(0.1)
        else:
            pytest.fail("server still answering after an authorized shutdown")
    finally:
        try:
            httpd.shutdown()
        except Exception:
            pass
