"""Accepting a new-region group: one accept at a time, and one region index for the whole group."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

from sai.knowledge.library_reorg import ReorgError
from tests.knowledge.test_library_reorg import FILES, _groups, _html, _placing, _suggest


def test_two_accepts_of_one_group_do_not_overlap(tmp_path: Path, monkeypatch: Any) -> None:
    core, ids = _placing(FILES)
    a, b = ids["note.html"], ids["n2.html"]
    _suggest(core, {"source_id": a, "new_region": "醫學"}, {"source_id": b, "new_region": "醫學"})
    reorg, move = core.library_reorg, core.library.move_to_region
    second: list[Any] = []

    def accept_again() -> None:
        try:
            second.append(reorg.accept_group("醫學"))
        except ReorgError as exc:
            second.append(exc.code)

    other = threading.Thread(target=accept_again)

    def slow_move(source_id: str, region_id: str) -> Any:
        if other.ident is None:
            other.start()
            other.join(0.5)
        return move(source_id, region_id)

    monkeypatch.setattr(core.library, "move_to_region", slow_move)
    first = reorg.accept_group("醫學")
    other.join(10)

    assert first["placed"] == [a, b] and first["stale"] == []
    assert second == ["no_group"], "the second accept waited, then found nothing left to accept"


def test_a_group_accept_builds_the_region_index_a_fixed_number_of_times(tmp_path: Path, monkeypatch: Any) -> None:
    files = {f"drop/g{n}.html": _html(f"g{n}", "x") for n in range(5)}
    core, ids = _placing(files)
    _suggest(core, *({"source_id": sid, "new_region": "醫學"} for sid in ids.values()))
    library, build, move = core.library, core.library.region_index, core.library.move_to_region
    built: list[int] = []
    moving: list[int] = []

    def counted(*args: Any) -> Any:
        if not moving:
            built.append(1)
        return build(*args)

    def moved(source_id: str, region_id: str) -> Any:
        moving.append(1)
        try:
            return move(source_id, region_id)
        finally:
            moving.pop()

    monkeypatch.setattr(library, "region_index", counted)
    monkeypatch.setattr(library, "move_to_region", moved)
    out = core.library_reorg.accept_group("醫學")

    assert len(built) <= 2, "one before the region exists and one after it is formed"
    assert sorted(out["placed"]) == sorted(ids.values()) and _groups(core)["醫學"] == set(ids.values())
