from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import threading
import urllib.request
import uuid
from datetime import date, datetime, timedelta, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from sai.runtime.core import SaiCore

_SPEC = importlib.util.spec_from_file_location("ui_fixtures", Path(__file__).resolve().parent.parent / "scripts" / "ui_fixtures.py")
assert _SPEC is not None and _SPEC.loader is not None
fx = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(fx)

SMALL_10Y = {
    "days": 3650,
    "domains": 40,
    "sources": 40,
    "concepts": 10,
    "threads": 10,
    "context": 20,
    "unknowns": 3,
    "claims": 12,
}
#: The first region gets 12 sources, so the marks of claims 15 and 51 are on one source: with the same characters in
#: another order they are one claim to the store, and the script stops there.
SMALL_3Y = {
    **fx.SCENARIOS["3y"],
    "domains": 7,
    "sources": 40,
    "concepts": 10,
    "threads": 10,
    "context": 20,
    "claims": 60,
}
AS_OF = datetime(2026, 6, 15, 12, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _restore_env(monkeypatch):
    monkeypatch.setenv("SAI_ROOT", os.environ["SAI_ROOT"])
    monkeypatch.setenv("SAI_REQUIRE_ISOLATED_ROOT", "1")


def _get(base: str, path: str) -> dict:
    req = urllib.request.Request(f"{base}{path}", headers={"Origin": "http://127.0.0.1:5173"})
    with urllib.request.urlopen(req, timeout=30) as resp:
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
        full = _get(base, "/v1/world/graph")["graph"]
        graph, kinds = full["metadata"], [n.get("kind") for n in full["knowledge_nodes"]]
        return {
            "domains": len(tree["groups"]) - 1,
            "sources": sources["count"],
            "threads": threads["count"],
            "context": len(core.personal_context.list_active(workspace_id=core.workspace_id, limit=500)),
            "candidates": sum(
                i.lifecycle == "CANDIDATE"
                for i in core.personal_context.list_active(workspace_id=core.workspace_id, limit=500)
            ),
            "world_domains": graph["domain_count"],
            "placements": graph["placement_count"],
            "concepts": kinds.count("CONCEPT"),
            "relations": kinds.count("RELATION"),
            "refined": sum(1 for s in sources["sources"] if s.get("refined")),
            "links": len(_get(base, "/v1/world/links")["links"]),
            "unknowns": len(_get(base, "/v1/world/unknowns")["unknowns"]),
            "claims": _get(base, "/v1/claims?scope=library&status=all")["count"],
            "disputed": _get(base, "/v1/claims?scope=library&review=disputed")["count"],
            "unplaced": tree["groups"][-1]["count"],
        }
    finally:
        httpd.shutdown()
        httpd.server_close()


@pytest.mark.parametrize("scenario", ["empty", "1m", "3y", "10y"])
def test_runtime_reports_the_scenario(scenario, tmp_path, monkeypatch):
    small = {"3y": SMALL_3Y, "10y": SMALL_10Y}
    if scenario in small:
        monkeypatch.setitem(fx.SCENARIOS, scenario, small[scenario])
    spec = fx.SCENARIOS[scenario]
    root = tmp_path / scenario
    monkeypatch.setenv("SAI_ROOT", str(root))
    monkeypatch.setenv("SAI_REQUIRE_ISOLATED_ROOT", "1")
    made = fx.generate(scenario, root)
    world = made["world"]
    got = _counts(root, monkeypatch)
    candidates = got.pop("candidates")
    disputed, unplaced = got.pop("disputed"), got.pop("unplaced")
    assert (disputed > 0) == (scenario != "empty"), "every non-empty volume holds a disputed claim for the review marks"
    assert unplaced == 0, "every fixture source has a placement, so its region is derived and none is 未歸屬"
    assert made["versions"] == (0 if scenario == "empty" else 2 if scenario == "1m" else 4)
    assert got == {**{k: spec[k] for k in ("domains", "sources", "threads", "context", "unknowns", "claims")},
                   "world_domains": spec["domains"], "concepts": spec["concepts"], "placements": world["placements"], "links": world["links"],
                   "relations": world["relations"], "refined": made["refined"]}
    assert (world["cross_region_relations"] > 0) == (scenario != "empty")
    assert (made["refined_stale"] > 0) == (scenario != "empty")
    assert (candidates > 0) == (scenario != "empty"), "every non-empty volume holds CANDIDATE items for the review list"
    if scenario == "10y":
        assert got["links"] > 0 and got["placements"] > got["concepts"]


def test_every_knowledge_bundle_loads(tmp_path, monkeypatch, caplog):
    from sai.knowledge.workspace_store import WorkspaceKnowledgeStore

    root = tmp_path / "1m"
    monkeypatch.setenv("SAI_ROOT", str(root))
    fx.generate("1m", root)
    store = WorkspaceKnowledgeStore(persist=True)
    skipped = [r.getMessage() for r in caplog.records if "knowledge bundle" in r.getMessage()]
    assert store.stats()["skipped_files"] == 0, skipped
    assert sum(len(b.concepts) for b in store.list_bundles(scope_id=fx.WS)) == fx.SCENARIOS["1m"]["concepts"]


def test_a_start_changes_no_data_and_search_finds_the_concepts(tmp_path, monkeypatch):
    from sai.runtime.server import _knowledge_retriever
    from sai.runtime.staged_activation import activate_staged

    root = tmp_path / "1m"
    monkeypatch.setenv("SAI_ROOT", str(root))
    fx.generate("1m", root)
    core = SaiCore(prefer_mock=True, development_mode=True, persist_knowledge=True, persist_attachments=True)
    before = _tree(root)
    assert activate_staged(core) is True
    assert {k: v for k, v in _tree(root).items() if k in before or not k.endswith(".lock")} == before
    ranked = _knowledge_retriever(core).rank(request_text="設計", workspace_id=core.workspace_id)
    found = {r.candidate.title for r in ranked if r.candidate.type == "CONCEPT" and r.score > 0}
    assert found == {"設計taste 3", "設計habit 13"}


SPREAD_STORES = [
    "conversations/threads.jsonl", "context/items.jsonl", "changes/changes.jsonl", "letter/letters.jsonl",
    "knowledge/staging/*/source.json", "knowledge/workspace/*/library/claim_ops.jsonl",
    "knowledge/workspace/*/library/world_snapshots.jsonl",
]


def _dates(root: Path, pattern: str) -> list[date]:
    found = [m for f in (root / "data").glob(pattern) for m in re.findall(r"(20\d\d-\d\d-\d\d)T\d\d:", f.read_text(encoding="utf-8"))]
    return sorted(date.fromisoformat(d) for d in found)


@pytest.mark.parametrize("pattern", SPREAD_STORES)
def test_dates_spread_across_the_span_and_end_today(pattern, tmp_path, monkeypatch):
    monkeypatch.setenv("SAI_REQUIRE_ISOLATED_ROOT", "1")
    monkeypatch.setitem(
        fx.SCENARIOS,
        "1m",
        {
            "days": 300,
            "domains": 3,
            "sources": 12,
            "concepts": 6,
            "threads": 8,
            "context": 6,
            "unknowns": 1,
            "claims": 8,
        },
    )
    root = tmp_path / "volume"
    fx.generate("1m", root, as_of=AS_OF)
    dates = _dates(root, pattern)
    assert dates, pattern
    today = AS_OF.date()
    assert today - timedelta(days=301) <= dates[0] <= today - timedelta(days=200), f"{pattern} starts near the span's start"
    assert dates[-1] >= today - timedelta(days=30), f"{pattern} reaches recent days"
    assert dates[-1] <= today + timedelta(days=1), f"{pattern} has no future date"
    assert len({(d.year, d.month) for d in dates}) >= 5, f"{pattern} covers many months, not one"


def test_generating_leaves_the_real_clock_in_place(tmp_path, monkeypatch):
    import sai.changes

    monkeypatch.setenv("SAI_REQUIRE_ISOLATED_ROOT", "1")
    fx.generate("empty", tmp_path / "a", as_of=AS_OF)
    assert sai.changes.datetime is datetime
    assert abs(sai.changes.datetime.now(timezone.utc) - datetime.now(timezone.utc)) < timedelta(minutes=1)


def _tree(root: Path) -> dict[str, str]:
    forms = [str(root).replace("\\", "\\\\"), str(root), root.as_posix()]

    def clean(raw: bytes) -> bytes:
        for form in forms:
            raw = raw.replace(form.encode(), b"ROOT")
        return raw

    return {f.relative_to(root).as_posix(): hashlib.sha256(clean(f.read_bytes())).hexdigest()
            for f in (root / "data").rglob("*") if f.is_file()}


def test_same_arguments_give_the_same_content(tmp_path, monkeypatch):
    import sai.changes

    monkeypatch.setenv("SAI_REQUIRE_ISOLATED_ROOT", "1")
    first = fx.generate("1m", tmp_path / "a", as_of=AS_OF)
    done = threading.Event()

    def other_thread():
        while not done.wait(0.01):
            sai.changes.datetime.now(timezone.utc), uuid.uuid4()

    noise = threading.Thread(target=other_thread)
    noise.start()
    try:
        second = fx.generate("1m", tmp_path / "b", as_of=AS_OF)
    finally:
        done.set()
        noise.join()
    assert first["text_sha256"] == second["text_sha256"]
    a, b = _tree(tmp_path / "a"), _tree(tmp_path / "b")
    assert {k: (v, b.get(k)) for k, v in a.items() if b.get(k) != v} == {}, "same files, same bytes, including dates and ids"
    assert fx.generate("1m", tmp_path / "a")["skipped"] is True


def test_the_dev_switch_lists_exactly_these_volumes():
    config = (fx.ROOT / "ui" / "vite.config.ts").read_text(encoding="utf-8")
    listed = re.search(r"const DATA_VOLUMES = \[(.*)\]", config).group(1)
    assert re.findall(r"\['([^']+)',", listed) == list(fx.SCENARIOS)


def test_refuses_a_folder_that_holds_other_data(tmp_path, monkeypatch):
    monkeypatch.setenv("SAI_REQUIRE_ISOLATED_ROOT", "1")
    (tmp_path / "data").mkdir()
    with pytest.raises(SystemExit, match="not a fixture root"):
        fx.generate("empty", tmp_path)
    with pytest.raises(SystemExit, match="real Sai data"):
        fx.generate("empty", fx.ROOT)
