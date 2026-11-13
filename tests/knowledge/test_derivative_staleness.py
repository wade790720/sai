"""What a refined document, a region essence, and claim evidence report after the source changes.

Reads do not append. A later revision does not rewrite the refined row bound to the older version.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from sai.knowledge.claims import ClaimStore, EvidenceRef
from sai.runtime import essence, refine
from tests.knowledge.test_refined_documents import Router as RefineRouter
from tests.knowledge.test_refined_documents import _consent
from tests.knowledge.test_source_revisions import WS, _drop, _region, _setup, _sid

QUOTE = "Alpha runs for 12 hours at 24 C."
SHORT = "\n\n".join([
    "# Note",
    QUOTE,
    "Beta follows Alpha when the kitchen is cool.",
    "Gamma is a leftover scrap that the editor may omit.",
])
REVISED = SHORT.replace("12 hours", "15 hours")


class EssenceRouter:
    def __init__(self, payload: dict) -> None:
        self.text = json.dumps(payload, ensure_ascii=False)

    def generate_request(self, request, **_kw):
        return SimpleNamespace(status="ok", text=self.text, provider="mock", model="mock-a")


class DownRouter:
    def generate_request(self, request, **_kw):
        raise TimeoutError("provider timed out")


def _bytes(path: Path) -> bytes:
    return path.read_bytes() if path.is_file() else b""


def _world(tmp_path: Path):
    library, service = _setup(tmp_path)
    item = _drop(service, {"notes/doc.md": SHORT.encode("utf-8")})["notes/doc.md"]
    sid = _sid(item)
    page = library.page(sid)
    assert page is not None
    topic = _region(library, "notes")  # the region id is the essence target
    library.move_to_region(sid, topic)
    bound_hash = page["content_hash"]
    refine_router = RefineRouter()
    made = refine.respond(
        library, refine_router, ("mock", "mock-a"), sid, _consent(library, refine_router, sid),
    )
    assert made["ok"] and made["stale"] is False
    reply = {
        "summary": "這份筆記在說班次長度。",
        "logic": [{
            "text": "班次長度寫在筆記裡。",
            "source_ids": [sid],
            "kind": "inferred",
            "support": [{"source_id": sid, "quote": QUOTE}],
        }],
        "stances": [],
    }
    core = SimpleNamespace(library=library, router=EssenceRouter(reply), workspace_id=WS, knowledge=None)
    extracted = essence.respond(core, {"region_id": topic, "language": "zh-TW"})
    assert extracted["ok"] and extracted["stale"] is False
    store = ClaimStore.for_library(library)
    claim = store.propose(
        "筆記寫班次是 12 小時。",
        [EvidenceRef(source_id=sid, quote=QUOTE, independence_key=sid,
                     source_rev=bound_hash, origin="essence")],
        [{"label": "SUPPORTED"}],
    )
    assert claim is not None
    essence_path = library.file.parent / "essence.jsonl"
    return SimpleNamespace(
        library=library, service=service, sid=sid, topic=topic, core=core, store=store,
        claim=claim, refined_id=made["id"], bound_hash=bound_hash,
        refined_path=refine.store_file(library), essence_path=essence_path,
        normalized=tmp_path / "s" / item["run_id"] / "normalized.txt",
    )


def _claim(world):
    return next(row for row in world.store.list(scope="library") if row.id == world.claim.id)


def test_a_fresh_derivative_set_is_current_and_reads_write_nothing(tmp_path: Path):
    world = _world(tmp_path)
    ops, refined_bytes, essence_bytes = _bytes(world.store.file), _bytes(world.refined_path), _bytes(world.essence_path)
    saved = refine.saved(world.library, world.sid)
    got = essence.saved(world.core, {"region_id": world.topic, "language": "zh-TW"})
    claim = _claim(world)
    assert saved["stale"] is False and saved["stale_reason"] is None
    assert got["stale"] is False and got["stale_reason"] is None
    assert claim.support[0].source_check.state == "current"
    assert claim.support[0].source_check.reason is None
    assert _bytes(world.store.file) == ops
    assert _bytes(world.refined_path) == refined_bytes
    assert _bytes(world.essence_path) == essence_bytes


def test_renaming_the_title_leaves_all_three_current(tmp_path: Path):
    world = _world(tmp_path)
    ops, refined_bytes, essence_bytes = _bytes(world.store.file), _bytes(world.refined_path), _bytes(world.essence_path)
    assert world.library.rename(world.sid, "季度筆記") is not None
    page = world.library.page(world.sid)
    assert page["title"] == "季度筆記" and page["content_hash"] == world.bound_hash
    assert refine.saved(world.library, world.sid)["stale"] is False
    assert essence.saved(world.core, {"region_id": world.topic, "language": "zh-TW"})["stale"] is False
    assert _claim(world).support[0].source_check.state == "current"
    assert _bytes(world.store.file) == ops
    assert _bytes(world.refined_path) == refined_bytes
    assert _bytes(world.essence_path) == essence_bytes


def test_a_region_move_stales_only_the_old_region_essence(tmp_path: Path):
    # SAI-383: the essence of the region the source left lost a member; the refined document and the claim do not.
    world = _world(tmp_path)
    ops, refined_bytes, essence_bytes = _bytes(world.store.file), _bytes(world.refined_path), _bytes(world.essence_path)
    assert world.library.move_to_region(world.sid, _region(world.library, "別處")) is not None
    page = world.library.page(world.sid)
    assert page["content_hash"] == world.bound_hash and page["primary_region"]["name"] == "別處"
    assert refine.saved(world.library, world.sid)["stale"] is False
    got = essence.saved(world.core, {"region_id": world.topic, "language": "zh-TW"})
    assert got["stale"] is True and got["stale_reason"] == "membership_changed"
    assert _claim(world).support[0].source_check.state == "current"
    assert _claim(world).region_ids == [world.library.page(world.sid)["primary_region"]["id"]]
    assert _bytes(world.store.file) == ops
    assert _bytes(world.refined_path) == refined_bytes
    assert _bytes(world.essence_path) == essence_bytes


def test_a_new_revision_keeps_the_old_refined_document_current(tmp_path: Path):
    world = _world(tmp_path)
    ops = _bytes(world.store.file)
    refined_bytes = _bytes(world.refined_path)
    item = _drop(world.service, {"notes/doc.md": REVISED.encode("utf-8")})["notes/doc.md"]
    latest = _sid(item)
    assert item["revision"] == 2 and item["lineage"] == world.sid
    old = refine.saved(world.library, world.sid)
    assert old["stale"] is False and old["id"] == world.refined_id
    assert old["content_hash"] == world.library.page(world.sid)["content_hash"] == world.bound_hash
    assert refine.saved(world.library, latest) is None
    got = essence.saved(world.core, {"region_id": world.topic, "language": "zh-TW"})
    assert got["stale"] is True and got["stale_reason"] == "membership_changed"
    evidence = _claim(world).support[0]
    assert evidence.source_check.state == "needs_review"
    assert evidence.source_check.reason == "not_latest"
    assert evidence.ref.quote == QUOTE and evidence.ref.source_rev == world.bound_hash
    old_page, new_page = world.library.page(world.sid), world.library.page(latest)
    assert QUOTE in old_page["summary"] and QUOTE not in new_page["summary"]
    assert "15 hours" in new_page["summary"]
    assert [(row["id"], row["revision"]) for row in old_page["revisions"]] == [(world.sid, 1), (latest, 2)]
    assert _bytes(world.store.file) == ops
    assert _bytes(world.refined_path) == refined_bytes


def test_withdraw_keeps_rows_and_mislabels_the_refined_document(tmp_path: Path):
    world = _world(tmp_path)
    ops, refined_bytes, essence_bytes = _bytes(world.store.file), _bytes(world.refined_path), _bytes(world.essence_path)
    norm = world.normalized.read_bytes()
    assert world.library.withdraw(world.sid, reason="測試撤回") is not None
    assert world.library.page(world.sid) is None
    saved = refine.saved(world.library, world.sid)
    assert saved["stale"] is True and saved["stale_reason"] == "source_changed"
    assert saved["id"] == world.refined_id
    got = essence.saved(world.core, {"region_id": world.topic, "language": "zh-TW"})
    assert got["stale"] is True and got["stale_reason"] == "membership_changed"
    check = _claim(world).support[0].source_check
    assert check.state == "needs_review" and check.reason == "source_missing"
    assert world.normalized.read_bytes() == norm
    assert _bytes(world.store.file) == ops
    assert _bytes(world.refined_path) == refined_bytes
    assert _bytes(world.essence_path) == essence_bytes


def _result_rows(path: Path) -> list[dict]:
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        if row.get("type") == "result" and isinstance(row.get("result"), dict):
            rows.append(row["result"])
    return rows


def test_rerefine_appends_and_a_failed_force_keeps_the_good_body(tmp_path: Path, monkeypatch):
    world = _world(tmp_path)
    ops = _bytes(world.store.file)
    essence_bytes = _bytes(world.essence_path)
    clock = {"at": "2026-11-12T08:00:00+00:00"}
    monkeypatch.setattr(refine, "_now", lambda: clock["at"])
    router = RefineRouter()
    second = refine.respond(
        world.library, router, ("mock", "mock-a"), world.sid,
        _consent(world.library, router, world.sid),
    )
    assert second["ok"] and second["id"] != world.refined_id
    assert refine.by_id(world.library, world.refined_id)["id"] == world.refined_id
    assert refine.saved(world.library, world.sid)["id"] == second["id"]
    clock["at"] = "2026-11-12T08:00:01+00:00"
    failing = RefineRouter(fail_part=0)
    failed = refine.respond(
        world.library, failing, ("mock", "mock-a"), world.sid,
        {**_consent(world.library, failing, world.sid), "force": True},
    )
    assert failed["ok"] is False
    kept = refine.saved(world.library, world.sid)
    assert kept["id"] == second["id"] and kept["newer_failed"]
    assert refine.by_id(world.library, second["id"])["id"] == second["id"]
    world.core.router = DownRouter()
    missed = essence.respond(world.core, {"region_id": world.topic, "language": "zh-TW"})
    assert missed["ok"] is False
    still = essence.saved(world.core, {"region_id": world.topic, "language": "zh-TW"})
    assert still["stale"] is False and still["summary"] == "這份筆記在說班次長度。"
    assert _bytes(world.store.file) == ops
    assert _bytes(world.essence_path) == essence_bytes


def _marked(marker: str) -> RefineRouter:
    router = RefineRouter()
    real = router.generate_request

    def wrapped(request, **kw):
        response = real(request, **kw)
        data = json.loads(response.text)
        block = data["sections"][0]["blocks"][0]
        block["text"] = marker + block["text"]
        response.text = json.dumps(data)
        return response

    router.generate_request = wrapped
    return router


def test_two_refines_in_the_same_second_share_one_id(tmp_path: Path, monkeypatch):
    world = _world(tmp_path)
    monkeypatch.setattr(refine, "_now", lambda: "2026-11-12T08:00:00+00:00")
    early = _marked("EARLY ")
    later = _marked("LATER ")
    first = refine.respond(
        world.library, early, ("mock", "mock-a"), world.sid,
        {**_consent(world.library, early, world.sid), "force": True},
    )
    second = refine.respond(
        world.library, later, ("mock", "mock-a"), world.sid,
        {**_consent(world.library, later, world.sid), "force": True},
    )
    assert first["ok"] and second["ok"] and first["id"] == second["id"]
    same = [row for row in _result_rows(world.refined_path) if row["id"] == first["id"]]
    assert len(same) == 2
    assert same[0]["body"]["sections"][0]["blocks"][0]["text"].startswith("EARLY ")
    assert same[1]["body"]["sections"][0]["blocks"][0]["text"].startswith("LATER ")
    assert refine.by_id(world.library, first["id"])["body"]["sections"][0]["blocks"][0]["text"].startswith("LATER ")
    assert refine.by_id(world.library, world.refined_id)["id"] == world.refined_id


def _refined(library, region_id):
    groups = library.tree()["groups"]
    refine.add_region_counts(library, groups)
    return next(g["refined"] for g in groups if g["region_id"] == region_id)


def test_refine_counts_are_per_region_and_follow_a_move(tmp_path: Path):
    world = _world(tmp_path)
    assert _refined(world.library, world.topic) == {"done": 1, "total": 1}
    other = _region(world.library, "別處")
    world.library.move_to_region(world.sid, other)
    assert _refined(world.library, world.topic) == {"done": 0, "total": 0}
    assert _refined(world.library, other) == {"done": 1, "total": 1}
    # A new revision is the one document counted; it has no refined document yet.
    _drop(world.service, {"notes/doc.md": REVISED.encode("utf-8")})
    assert _refined(world.library, other) == {"done": 0, "total": 1}
