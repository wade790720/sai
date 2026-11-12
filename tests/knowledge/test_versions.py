"""SAI-303: summary versions and daily world-graph snapshots."""

from types import SimpleNamespace

from sai.knowledge.primary_region import RegionIndex
from sai.runtime.versions import add_version, ensure_today_snapshot, history, list_versions


def _core(tmp_path, graph=None):
    return SimpleNamespace(
        workspace_id="ws1",
        library=SimpleNamespace(file=tmp_path / "library.jsonl"),
        world_graph=SimpleNamespace(build=lambda: graph or {"domains": [], "placements": []}),
    )


def test_two_rewrites_give_version_1_and_2_and_same_text_adds_none(tmp_path):
    core = _core(tmp_path)
    assert add_version(core, "topic:a", "one", "first", ["s1"])["n"] == 1
    assert add_version(core, "topic:a", "one", "regenerated", ["s1"]) is None
    row = add_version(core, "topic:a", "two", "source_changed", ["s1", "s2"])
    assert row["n"] == 2 and row["tenant_id"] == "ws1" and row["why"] == "source_changed"
    assert add_version(core, "topic:b", "x", "first", [])["n"] == 1
    assert [v["text"] for v in list_versions(core, "topic:a")] == ["one", "two"]


def test_one_snapshot_per_day_with_numbers_and_ids_only(tmp_path):
    graph = {
        "domains": [{"id": "d1", "name": "secret words"}, {"id": "d2"}],
        "placements": [
            {"domain_ref": "d1", "knowledge_ref": "k1", "support_refs": ["s1", "s2"]},
            {"domain_ref": "d2", "knowledge_ref": "k1", "support_refs": ["s2"]},
            {"domain_ref": "d1", "knowledge_ref": "k2", "support_refs": ["s3"]},
        ],
    }
    core = _core(tmp_path, graph)
    ensure_today_snapshot(core)
    ensure_today_snapshot(core)
    (snap,) = history(core)
    assert snap["domains"] == [
        {"id": "d1", "source_count": 3, "concept_count": 2},
        {"id": "d2", "source_count": 1, "concept_count": 1},
    ]
    assert snap["links"] == [{"a": "d1", "b": "d2", "count": 1}]
    assert "secret words" not in str(snap)
    assert history(core, since="9999-01-01") == []


def test_essence_respond_adds_a_version_only_when_the_summary_changes(tmp_path, monkeypatch):
    from sai.runtime import essence

    core = _core(tmp_path)
    core.library.list_sources = lambda region_id="": []
    core.library.region_index = RegionIndex
    core.library.page = lambda sid: None
    summaries = iter(["alpha", "alpha", "beta"])
    monkeypatch.setattr(essence, "synthesize", lambda *a, **k: {"ok": True, "summary": next(summaries), "used": ["s1"]})
    for _ in range(3):
        essence.respond(core, {"region_id": "t"})
    assert [v["text"] for v in list_versions(core, "region:t")] == ["alpha", "beta"]
    assert list_versions(core, "region:t")[0]["why"] == "first"


def test_versions_count_per_language_and_skip_question_answers(tmp_path, monkeypatch):
    from sai.runtime import essence

    core = _core(tmp_path)
    core.library.list_sources = lambda region_id="": []
    core.library.region_index = RegionIndex
    core.library.page = lambda sid: None
    summaries = iter(["A", "甲", "A", "answer"])
    monkeypatch.setattr(essence, "synthesize", lambda *a, **k: {"ok": True, "summary": next(summaries), "used": []})
    for body in ({"region_id": "t", "language": "en"}, {"region_id": "t", "language": "zh-TW"},
                 {"region_id": "t", "language": "en"}, {"region_id": "t", "language": "en", "question": "why?"}):
        essence.respond(core, body)
    assert [v["text"] for v in list_versions(core, "region:t", "en")] == ["A"]
    assert [(v["n"], v["why"]) for v in list_versions(core, "region:t", "zh-TW")] == [(1, "first")]


def test_a_broken_version_file_never_loses_the_answer(tmp_path, monkeypatch):
    from sai.runtime import essence, versions

    core = _core(tmp_path)
    core.library.list_sources = lambda region_id="": []
    core.library.region_index = RegionIndex
    core.library.page = lambda sid: None
    monkeypatch.setattr(essence, "synthesize", lambda *a, **k: {"ok": True, "summary": "x", "used": []})
    monkeypatch.setattr(versions, "_rows", lambda path: (_ for _ in ()).throw(ValueError("torn")))
    assert essence.respond(core, {"region_id": "t"})["ok"] is True


def test_history_route_answers_only_the_app_origin(monkeypatch):
    from sai.runtime.core import SaiCore
    from tests.test_excerpts_m2 import _call
    from tests.test_reset_context_workspace import _serve

    httpd, base = _serve(monkeypatch, SaiCore(prefer_mock=True, development_mode=True))
    try:
        status, body = _call("GET", f"{base}/v1/world/history")
        assert status == 200 and len(body["snapshots"]) == 1
        assert _call("GET", f"{base}/v1/world/history", origin="https://evil.example") == (
            403, {"ok": False, "error": "forbidden_origin"})
        assert _call("GET", f"{base}/v1/world/history", origin=None)[0] == 403
    finally:
        httpd.shutdown()


def test_history_is_gzipped_only_for_a_client_that_asks(monkeypatch):
    import gzip
    import json
    import urllib.request

    from sai.runtime.core import SaiCore
    from tests.test_excerpts_m2 import ORIGIN
    from tests.test_reset_context_workspace import _serve

    httpd, base = _serve(monkeypatch, SaiCore(prefer_mock=True, development_mode=True))

    def get(accept):
        headers = {"Origin": ORIGIN, **({"Accept-Encoding": accept} if accept else {})}
        with urllib.request.urlopen(urllib.request.Request(f"{base}/v1/world/history", headers=headers), timeout=10) as r:
            return r.headers.get("Content-Encoding"), r.read()

    try:
        plain_encoding, plain = get(None)
        zipped_encoding, zipped = get("gzip, deflate, br")
        refused_encoding, _ = get("gzip;q=0")
        assert plain_encoding is None and refused_encoding is None and zipped_encoding == "gzip"
        assert json.loads(gzip.decompress(zipped)) == json.loads(plain)
    finally:
        httpd.shutdown()
