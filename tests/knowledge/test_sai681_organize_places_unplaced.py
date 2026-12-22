"""ADR-134 point 8: Sai places 未歸屬 sources in existing regions; a new region waits for one accept per group.

Synthetic providers only. No network, no keys, no paid calls.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from sai.changes import SOURCE_PLACED, ChangeLogStore
from sai.knowledge.auto_growth import AutoGrowth
from sai.knowledge.library_reorg import LibraryReorg
from sai.models.schema import ModelRequest, ModelResponse
from sai.runtime.domain_candidate import SupportKind
from sai.runtime.domain_placement import PlacementObservation
from sai.runtime.weekly import weekly_view
from sai.vocabulary import REJECTED_STATUS
from tests.knowledge import test_auto_growth as ag
from tests.knowledge.test_archive_export import _files, _in, _settle
from tests.knowledge.test_archive_export import _open as _open_archive
from tests.knowledge.test_archive_export import _region as _archive_region
from tests.knowledge.test_library_reorg import FILES, WS, _groups, _html, _placing, _region

server = ag.server  # the runtime fixture of test_auto_growth
HEALTH_FILES = {**FILES, "drop/n3.html": _html("n3", "x")}


def _suggest(core: Any, *items: dict[str, Any]) -> dict[str, Any]:
    """Write suggestions the way an organise answer does, without a model."""
    reorg = core.library_reorg
    ids = [item["source_id"] for item in items]
    return reorg._write(list(items), reorg.catalogue(ids), model="m", provider="p")


def _placements_of(core: Any, source_id: str) -> list[Any]:
    return core.domain_placements.for_knowledge(workspace_id=WS, knowledge_ref=source_id)


def test_a_sai_placement_is_one_observation_of_its_own_kind_and_ranks_below_the_owner(tmp_path: Path) -> None:
    core, ids = _placing(HEALTH_FILES)
    a = ids["note.html"]
    health, other = _region(core, "健康"), _region(core, "其他事")
    _suggest(core, {"source_id": a, "region_id": health.id, "title": "不會套用的標題"})

    placed = core.library_reorg.place_unplaced()

    (placement,) = _placements_of(core, a)
    assert placed == [{"source_id": a, "region_id": health.id, "placement_id": placement.id}]
    assert placement.origin_mix == {SupportKind.SAI_ORGANIZED.value: 1} and placement.observation_count == 1
    assert placement.explicit is False and a not in core.library.region_index().owner_placement
    assert core.library.page(a)["primary_region"]["id"] == health.id
    assert core.library.page(a)["title"] == "note", "a suggested title is never applied"
    row = core.library_reorg._current()[next(iter(core.library_reorg._current()))]
    assert row["status"] == "ACCEPTED" and row["applied_by"] == "sai" and row["placement_id"] == placement.id
    core.library.move_to_region(a, other.id)
    assert core.library.page(a)["primary_region"]["id"] == other.id, "the person's placement wins"
    changes = ChangeLogStore().query(tenant_id=WS, kind=SOURCE_PLACED)["changes"]
    assert [(c["subject_id"], c["refs"]) for c in changes] == [(a, [placement.id, health.id])]


def test_a_detached_pair_is_never_placed_again_and_the_source_is_not_sent_again(tmp_path: Path) -> None:
    core, ids = _placing(HEALTH_FILES)
    b = ids["n2.html"]
    health = _region(core, "健康")
    _suggest(core, {"source_id": b, "region_id": health.id})
    core.library_reorg.place_unplaced()
    (placement,) = _placements_of(core, b)

    core.domain_placements.detach(placement.id, reason="moved out on the weekly review")
    assert b in _groups(core)["未歸屬"], "移出 is the undo"
    assert b not in {row["id"] for row in core.library_reorg.catalogue(unasked=True)}, "not sent again"

    (proposal,) = _suggest(core, {"source_id": b, "region_id": health.id})["proposals"]
    assert core.library_reorg.place_unplaced() == []
    assert core.library_reorg._current()[proposal["id"]]["note"] == "detached"
    assert [p.lifecycle for p in _placements_of(core, b)] == [REJECTED_STATUS], "never revived"
    assert b in _groups(core)["未歸屬"]


def test_a_source_with_a_primary_region_is_never_moved(tmp_path: Path) -> None:
    core, ids = _placing(HEALTH_FILES)
    a = ids["note.html"]
    health, mine = _region(core, "健康"), _region(core, "我的")
    reorg = core.library_reorg
    row = reorg.catalogue([a])
    core.library.move_to_region(a, mine.id)
    assert reorg.catalogue([a]) == [] and a not in {r["id"] for r in reorg.catalogue()}, "only 未歸屬 is sent"

    (proposal,) = reorg._write([{"source_id": a, "region_id": health.id}], row, model="m")["proposals"]
    assert reorg.place_unplaced() == []
    assert reorg._current()[proposal["id"]]["note"] == "source_placed"
    assert core.library.page(a)["primary_region"]["id"] == mine.id


def test_new_regions_wait_grouped_and_one_accept_places_the_group_without_titles(tmp_path: Path) -> None:
    core, ids = _placing(HEALTH_FILES)
    a, b, c = ids["note.html"], ids["n2.html"], ids["n3.html"]
    regions_before = len(core.domain_candidates.list_active(workspace_id=WS))
    _suggest(
        core,
        {"source_id": a, "new_region": "醫學", "title": "改名"},
        {"source_id": b, "new_region": "醫學"},
        {"source_id": c, "new_region": "法律"},
    )

    assert core.library_reorg.place_unplaced() == []
    assert len(core.domain_candidates.list_active(workspace_id=WS)) == regions_before, "organize never opens a region"
    groups = core.library_reorg.new_region_groups()
    assert [(g["name"], [s["id"] for s in g["sources"]]) for g in groups] == [("醫學", [a, b]), ("法律", [c])]

    out = core.library_reorg.accept_group("醫學")
    assert out["placed"] == [a, b] and out["stale"] == []
    assert _groups(core)["醫學"] == {a, b} and core.library.page(a)["title"] == "note"
    assert set(core.library.region_index().owner_placement) == {a, b}, "the person's accept is an Owner placement"
    assert [g["name"] for g in core.library_reorg.new_region_groups()] == ["法律"]


def test_the_archive_folder_moves_from_unplaced_to_the_region(tmp_path: Path) -> None:
    library, export, blobs = _open_archive(tmp_path)
    blobs["s-a"] = ("note.pdf", b"same-bytes")
    library.add(_in("s-a", "筆記"))
    health = _archive_region(library, "健康")
    root = tmp_path / "out"
    export.update(enabled=True, path=str(root))
    assert _files(root) == {"未歸屬/note.pdf": b"same-bytes"}
    reorg = LibraryReorg(library)
    reorg._write([{"source_id": "s-a", "region_id": health}], reorg.catalogue(["s-a"]), model="m")

    reorg.place_unplaced()
    _settle(export)

    assert _files(root) == {"健康/note.pdf": b"same-bytes"}


def _answer_organize(router: Any, reply: Any) -> list[str]:
    """Make the synthetic provider answer the organise request; return what it was asked about."""
    provider = router.providers["qwen"]
    grow = provider.generate_request
    asked: list[str] = []

    def generate_request(req: ModelRequest, model: str | None = None) -> ModelResponse:
        if '"proposals"' not in (req.system or ""):
            return grow(req, model)
        rows = [
            json.loads(line) for line in req.prompt.split("CATALOGUE:\n", 1)[1].splitlines() if line.startswith("{")
        ]
        asked.extend(row["id"] for row in rows)
        return ModelResponse(
            text=json.dumps({"proposals": reply(rows)}),
            provider="qwen",
            model=model or "qwen-a",
            status="ok",
            usage={"input_tokens": 500, "output_tokens": 50},
        )

    provider.generate_request = generate_request
    return asked


def test_when_the_queue_drains_organize_runs_once_under_the_standing_grant(server) -> None:
    core, base, router = server
    del core.auto_growth._queue_organize
    region = _region(core, "健康")
    grant = ag.turn_on(base)
    asked = _answer_organize(router, lambda rows: [{"source_id": r["id"], "region_id": region.id} for r in rows])
    [sid] = ag.import_files(base, {"a.html": "甲"})

    ag.drain(core)

    assert asked == [sid]
    assert core.library.page(sid)["primary_region"]["id"] == region.id
    (placement,) = _placements_of(core, sid)
    assert placement.origin_mix == {SupportKind.SAI_ORGANIZED.value: 1}
    items = [i for i in core.auto_growth.queue().items.values() if i["step"] == "organize"]
    assert [i["state"] for i in items] == ["done"]
    sends = [json.loads(line) for line in core.auto_growth.file.read_text(encoding="utf-8").splitlines()]
    assert {s["grant_id"] for s in sends if s["type"] == "send" and s["item"] == items[0]["id"]} == {grant["id"]}
    week = weekly_view(core, None)
    assert [(p["source_id"], p["region_id"]) for p in week["placed"]] == [(sid, region.id)]

    core.auto_growth._organize_due = True
    ag.drain(core)
    assert asked == [sid], "a source already asked about is not sent again"


def test_an_organize_answer_that_is_lost_is_not_sent_again(server) -> None:
    core, base, router = server
    del core.auto_growth._queue_organize
    _region(core, "健康")
    ag.turn_on(base)

    def lost(_rows: list[dict[str, Any]]) -> Any:
        raise TimeoutError("cut off")

    asked = _answer_organize(router, lost)
    [sid] = ag.import_files(base, {"a.html": "甲"})
    ag.drain(core)

    items = [i for i in core.auto_growth.queue().items.values() if i["step"] == "organize"]
    assert [i["state"] for i in items] == ["uncertain"] and asked == [sid]
    assert sid in _groups(core)["未歸屬"]
    core.auto_growth._organize_due = True
    core.auto_growth._hold = None
    ag.drain(core)
    assert asked == [sid]
    assert core.auto_growth.status()["uncertain"] == [], "an organise run is not a source to retry"


def _organize_cut_off(core: Any, base: str, router: Any) -> tuple[list[str], str]:
    """The process ends while the organise request is out; a new worker then opens the same folder."""
    del core.auto_growth._queue_organize
    _region(core, "健康")
    ag.turn_on(base)

    def die(_rows: list[dict[str, Any]]) -> Any:
        raise SystemExit

    asked = _answer_organize(router, die)
    [sid] = ag.import_files(base, {"a.html": "甲"})
    with pytest.raises(SystemExit):
        ag.drain(core)
    core.auto_growth.release()
    core.auto_growth = core.library_jobs.auto_growth = AutoGrowth(core)
    return asked, sid


def test_an_organize_request_cut_off_by_a_restart_is_not_sent_again(server) -> None:
    core, base, router = server
    asked, sid = _organize_cut_off(core, base, router)

    ag.drain(core)

    assert asked == [sid]
    items = [i for i in core.auto_growth.queue().items.values() if i["step"] == "organize"]
    assert [(i["state"], i["reason"]) for i in items] == [("uncertain", "interrupted")]
    assert sid in core.library_reorg.asked()


def test_a_cut_off_organize_send_row_without_its_sources_still_loads(server) -> None:
    core, base, router = server
    _organize_cut_off(core, base, router)
    file = core.auto_growth.file
    rows = [json.loads(line) for line in file.read_text(encoding="utf-8").splitlines()]
    assert any(row.pop("source_ids", None) for row in rows), "a new send row names its sources"
    file.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")

    assert core.auto_growth._take_queue()

    items = [i for i in core.auto_growth.queue().items.values() if i["step"] == "organize"]
    assert [i["state"] for i in items] == ["uncertain"]


def _stage_only(base: str, files: dict[str, str]) -> None:
    """Inventory a collection without releasing it: its sources wait for activation."""
    _status, made = ag.post(base, "/v1/collections", {"name": "staged"})
    cid = made["collection"]["id"]
    for path, title in files.items():
        assert ag.put(base, cid, path, ag.page(title, f"Alpha Idea {title} private"))[0] == 201
    ag.post(base, f"/v1/collections/{cid}/inventory", {})


def test_organize_sends_only_sources_the_grant_may_send(server) -> None:
    core, base, router = server
    del core.auto_growth._queue_organize
    region = _region(core, "健康")
    ag.turn_on(base)
    asked = _answer_organize(router, lambda rows: [{"source_id": r["id"], "region_id": region.id} for r in rows])
    _stage_only(base, {"secret.html": "秘密"})
    staged = [s["id"] for s in core.library.list_sources() if not s["active"]]
    [sid] = ag.import_files(base, {"a.html": "甲"})

    ag.drain(core)

    assert staged and asked == [sid], "a source waiting for activation never leaves under the standing grant"


def test_an_include_new_grant_organizes_only_sources_that_came_after_it(server) -> None:
    core, base, router = server
    del core.auto_growth._queue_organize
    region = _region(core, "健康")
    [old] = ag.import_files(base, {"old.html": "舊"})
    ag.turn_on(base)
    asked = _answer_organize(router, lambda rows: [{"source_id": r["id"], "region_id": region.id} for r in rows])
    [new] = ag.import_files(base, {"a.html": "甲"})

    ag.drain(core)

    assert asked == [new] and old in _groups(core)["未歸屬"]


def test_an_include_all_grant_may_organize_older_sources(server) -> None:
    core, base, router = server
    del core.auto_growth._queue_organize
    region = _region(core, "健康")
    [old] = ag.import_files(base, {"old.html": "舊"})
    ag.turn_on(base, include="all")
    asked = _answer_organize(router, lambda rows: [{"source_id": r["id"], "region_id": region.id} for r in rows])

    ag.drain(core)

    assert asked == [old]


def test_a_group_accept_moves_only_what_the_weekly_review_showed(tmp_path: Path) -> None:
    core, ids = _placing(HEALTH_FILES)
    a, b = ids["note.html"], ids["n2.html"]
    other = _region(core, "其他事")
    _suggest(core, {"source_id": a, "new_region": "醫學"}, {"source_id": b, "new_region": "醫學"})
    core.domain_placements.record_or_reinforce(
        workspace_id=WS,
        knowledge_ref=b,
        domain_ref=other.id,
        observation=PlacementObservation(
            support_kind=SupportKind.SOURCE_GROUNDED_SIGNAL, observation_ref="x", reason="r"
        ),
    )
    assert [s["id"] for g in core.library_reorg.new_region_groups() for s in g["sources"]] == [a]

    out = core.library_reorg.accept_group("醫學")

    assert out["placed"] == [a] and out["stale"] == [b]
    assert (
        core.library.page(b)["primary_region"]["id"] == other.id
        and b not in core.library.region_index().owner_placement
    )


def test_the_weekly_review_drops_a_placement_the_person_moved_elsewhere(tmp_path: Path) -> None:
    core, ids = _placing(HEALTH_FILES)
    a = ids["note.html"]
    health, mine = _region(core, "健康"), _region(core, "我的")
    _suggest(core, {"source_id": a, "region_id": health.id})
    core.library_reorg.place_unplaced()
    assert [p["source_id"] for p in weekly_view(core, None)["placed"]] == [a]

    core.library.move_to_region(a, mine.id)

    assert weekly_view(core, None)["placed"] == []


def test_an_include_waiting_grant_does_not_organize_an_old_source_that_never_waited(server) -> None:
    core, base, router = server
    del core.auto_growth._queue_organize
    region = _region(core, "健康")
    [old] = ag.import_files(base, {"old.html": "舊"})
    ag.turn_on(base, include="waiting")
    asked = _answer_organize(router, lambda rows: [{"source_id": r["id"], "region_id": region.id} for r in rows])
    [new] = ag.import_files(base, {"a.html": "甲"})

    ag.drain(core)

    assert old not in asked and asked == [new], "only include all takes the older backlog"


def test_an_include_new_grant_does_not_organize_what_an_earlier_grant_refined(server) -> None:
    core, base, router = server
    region = _region(core, "健康")
    first = ag.turn_on(base, include="all")
    [old] = ag.import_files(base, {"old.html": "舊"})
    ag.drain(core)  # refined under the first grant; organise stays off here
    ag.turn_off(base, first)
    ag.turn_on(base)
    del core.auto_growth._queue_organize
    asked = _answer_organize(router, lambda rows: [{"source_id": r["id"], "region_id": region.id} for r in rows])
    [new] = ag.import_files(base, {"a.html": "甲"})

    ag.drain(core)

    assert asked == [new] and old in _groups(core)["未歸屬"]
