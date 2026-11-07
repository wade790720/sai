"""The three UI data scenarios: what the runtime reports matches what each scenario defines."""

from __future__ import annotations

import importlib.util
import json
import os
import threading
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from sai.runtime.core import SaiCore

_SPEC = importlib.util.spec_from_file_location("ui_fixtures", Path(__file__).resolve().parent.parent / "scripts" / "ui_fixtures.py")
fx = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(fx)

# The full heavy scenario takes minutes; the test runs the same generator on a smaller heavy spec.
SMALL_HEAVY = dict(domains=40, sources=120, concepts=10, threads=30, context=20)


@pytest.fixture(autouse=True)
def _restore_env(monkeypatch):
    # generate() sets these two for its own process; the monkeypatch puts them back.
    monkeypatch.setenv("SAI_ROOT", os.environ["SAI_ROOT"])
    monkeypatch.setenv("SAI_REQUIRE_ISOLATED_ROOT", "1")


def _get(base: str, path: str) -> dict:
    with urllib.request.urlopen(f"{base}{path}", timeout=30) as resp:
        return json.loads(resp.read())


def _counts(root: Path, monkeypatch) -> dict:
    from sai.runtime import server as srv

    monkeypatch.setenv("SAI_ROOT", str(root))
    core = SaiCore(prefer_mock=True, development_mode=True, persist_knowledge=True,
                   persist_conversations=True, persist_personal_context=True)
    monkeypatch.setattr(srv, "_CORE", core)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.SaiRuntimeHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        tree = _get(base, "/v1/library")
        sources = _get(base, "/v1/library/sources")
        threads = _get(base, "/v1/conversations?limit=500")
        return {"domains": len(tree["domains"]), "sources": sources["count"], "threads": threads["count"],
                "context": len(core.personal_context.list_active(limit=500))}
    finally:
        httpd.shutdown()
        httpd.server_close()


@pytest.mark.parametrize("scenario", ["empty", "sparse", "heavy"])
def test_runtime_reports_the_scenario(scenario, tmp_path, monkeypatch):
    if scenario == "heavy":
        monkeypatch.setitem(fx.SCENARIOS, "heavy", SMALL_HEAVY)
    spec = fx.SCENARIOS[scenario]
    root = tmp_path / scenario
    monkeypatch.setenv("SAI_ROOT", str(root))
    monkeypatch.setenv("SAI_REQUIRE_ISOLATED_ROOT", "1")
    fx.generate(scenario, root)
    got = _counts(root, monkeypatch)
    assert got == {k: spec[k] for k in ("domains", "sources", "threads", "context")}


def test_same_arguments_give_the_same_content(tmp_path, monkeypatch):
    monkeypatch.setenv("SAI_REQUIRE_ISOLATED_ROOT", "1")
    first = fx.generate("sparse", tmp_path / "a")
    second = fx.generate("sparse", tmp_path / "b")
    assert first["text_sha256"] == second["text_sha256"]
    assert fx.generate("sparse", tmp_path / "a")["skipped"] is True


def test_refuses_a_folder_that_holds_other_data(tmp_path, monkeypatch):
    monkeypatch.setenv("SAI_REQUIRE_ISOLATED_ROOT", "1")
    (tmp_path / "data").mkdir()
    with pytest.raises(SystemExit, match="not a fixture root"):
        fx.generate("empty", tmp_path)
    with pytest.raises(SystemExit, match="real Sai data"):
        fx.generate("empty", fx.ROOT)
