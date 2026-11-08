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
SMALL_HEAVY = dict(domains=40, sources=40, concepts=10, threads=10, context=20, world_domains=40, unknowns=3, claims=12)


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
                   persist_conversations=True, persist_personal_context=True, persist_world=True)
    monkeypatch.setattr(srv, "_CORE", core)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.SaiRuntimeHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        tree = _get(base, "/v1/library")
        sources = _get(base, "/v1/library/sources")
        threads = _get(base, "/v1/conversations?limit=500")
        graph = _get(base, "/v1/world/graph")["graph"]["metadata"]
        return {"domains": len(tree["domains"]), "sources": sources["count"], "threads": threads["count"],
                "context": len(core.personal_context.list_active(limit=500)),
                "candidates": sum(i.lifecycle == "CANDIDATE" for i in core.personal_context.list_active(limit=500)),
                "world_domains": graph["domain_count"], "placements": graph["placement_count"],
                "concepts": graph["knowledge_node_count"],
                "links": len(_get(base, "/v1/world/links")["links"]),
                "unknowns": len(_get(base, "/v1/world/unknowns")["unknowns"]),
                "claims": _get(base, "/v1/claims?scope=library&status=all")["count"],
                "disputed": _get(base, "/v1/claims?scope=library&review=disputed")["count"],
                "topic_ids": sum(1 for d in tree["domains"] for t in d["topics"] if t.get("topic_id"))}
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
    made = fx.generate(scenario, root)
    world = made["world"]
    got = _counts(root, monkeypatch)
    candidates = got.pop("candidates")
    disputed, topic_ids = got.pop("disputed"), got.pop("topic_ids")
    assert (disputed > 0) == (scenario == "heavy"), "heavy holds a disputed claim for the review marks"
    assert (topic_ids > 0) == bool(spec["claims"]), "a topic with claims carries its topic_id in the library tree"
    assert made["versions"] == (0 if scenario == "empty" else 2 if scenario == "sparse" else 4)
    assert got == {**{k: spec[k] for k in ("domains", "sources", "threads", "context", "world_domains", "unknowns", "claims")},
                   "concepts": spec["concepts"], "placements": world["placements"], "links": world["links"]}
    assert (candidates > 0) == (scenario != "empty"), "sparse and heavy hold CANDIDATE items for the review list"
    if scenario == "sparse":
        assert (got["placements"], got["links"]) == (3, 1)
    if scenario == "heavy":
        assert got["links"] > 0 and got["placements"] > got["concepts"]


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
