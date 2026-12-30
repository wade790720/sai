"""What the person turned off stays off, whatever came in or left as Personal meanwhile, until they say otherwise about that
content or that file (ADR-149, ADR-155). An import says of each file whether Sai uses it."""

from __future__ import annotations

from typing import Any

import pytest

from sai.knowledge import taken_away
from sai.runtime.routes import collections
from tests.knowledge.test_intake_collection import http, post
from tests.knowledge.test_sai725_sai_uses_it import add, server, sid_of
from tests.knowledge.test_sai725_taken_away import drive, reachable
from tests.knowledge.test_sai744_choice_sequences import DELETED, OFF, World, world
from tests.knowledge.test_sai790_choices_under_paths import Paths
from tests.knowledge.test_sai790_computer_versions import press

__all__ = ["drive", "server", "world"]

#: `P`, `Q` are paths, and the letters contents.
ORDERS = {
    "a copy elsewhere, and Personal and Knowledge at the same path": (
        "put P C, put Q C, off P C, personal P B, knowledge P B",
        "B",
    ),
    "Personal and Knowledge on the next version": ("put P C, off P C, personal P B, knowledge Q B", "B"),
    "停用 on the content at another path, and this file gets it back": (
        "put P A, put Q A, put Q B, off P A, put Q A",
        "B",
    ),
    "the content comes in elsewhere under the Personal": ("put P C, off P C, personal P B, put Q C", ""),
    "the content comes in again at its own path": (
        "put P C, off P C, personal P B, knowledge P B, put P C",
        "B",
    ),
    "the content itself is called Knowledge": (
        "put P C, put Q C, off P C, personal P C, knowledge P C",
        "C",
    ),
    "the content called Knowledge comes back when the newer version of its file stays off": (
        "put P A, put P B, personal R A, put P B, deleted P B, put R B, put P B, off R B, knowledge R A",
        "A",
    ),
    "重新啟用 on a later version, and the file gets the content back": (
        "put P A, off P A, put P B, on P B, put P A",
        "A",
    ),
    "刪除 on one file keeps the later version of the other": ("put Q B, put Q A, put P B, deleted P B", "A"),
    "刪除 on a version whose content another file has takes its own file along": (
        "put P B, put Q A, put Q B, deleted Q B",
        "",
    ),
    "刪除 takes a copy of an older version that no link ties to the pressed one": (
        "put P B, put Q A, put Q B, put R A, deleted Q B",
        "",
    ),
    "刪除 on a copy that repeats the newest version takes the whole file": (
        "put P B, put P C, put P B, put P B, deleted P B",
        "",
    ),
    "after a delete the path holds a new file, which keeps each version": (
        "put P A, deleted P A, put P B, put P C",
        "BC",
    ),
}


@pytest.mark.parametrize(("steps", "used"), ORDERS.values(), ids=ORDERS.keys())
def test_what_is_in_use_after(world: World, steps: str, used: str) -> None:
    paths = Paths(world)
    done = [*steps.split(", "), "restart"]
    for n, step in enumerate(done, 1):
        paths.do(step)
        paths.check(done[:n])
        if n >= len(done) - 1:
            assert {paths.letter[sid] for sid in paths.live()} == set(used), step


def test_a_delete_through_a_drive_file_keeps_the_other_versions_of_a_file_from_the_computer(world: World) -> None:
    paths = Paths(world)
    paths.do("put Q A")
    world.do("pick F")
    paths.do("put Q B")
    (drive_file,) = world.versions["F"]
    press(world, drive_file, DELETED)
    for _start in range(2):
        assert {paths.letter[sid] for sid in paths.live()} == {"B"}
        world.start()


def test_a_delete_keeps_a_version_that_a_drive_file_has_too(world: World) -> None:
    paths = Paths(world)
    paths.do("put Q B")
    paths.do("put Q A")
    world.do("pick F")
    (drive_file,) = world.versions["F"]
    paths.do("put P B")
    press(world, paths.last("P", "B"), DELETED)
    for _start in range(2):
        assert {paths.letter[sid] for sid in paths.live()} == {"A"}
        assert drive_file in reachable(world.core)
        world.start()


def test_a_drive_file_that_is_off_does_not_come_back_with_another_file(world: World) -> None:
    paths = Paths(world)
    paths.put("P", "A")
    world.do("pick F")
    (drive_file,) = world.versions["F"]
    press(world, paths.last("P", "A"), OFF)
    paths.do("personal P B")
    paths.do("knowledge P B")
    for _start in range(2):
        assert reachable(world.core) == {paths.last("P", "B")}, drive_file
        world.start()


def activated(world: World, cid: str) -> tuple[list[str], dict[str, Any]]:
    """What 知識 answers for the one file of this import."""
    view = world.core.collections.get(cid, world.core.workspace_id)
    status, body = post(
        world.base, f"/v1/collections/{cid}/confirm", {"routes": {item["path"]: "knowledge" for item in view["items"]}}
    )
    assert status == 200, body
    status, body = post(world.base, f"/v1/collections/{cid}/activate", {})
    assert status == 200, body
    (item,) = body["collection"]["items"]
    return body["activated"], item


@pytest.mark.parametrize(
    ("before", "newest", "after"),
    [
        ("put P C, put P B, off P B, on P B", "B", "BC"),
        ("put P A, personal P C, put P B", "B", "BC"),
        ("put P C, put P C, personal P A, knowledge Q A", "A", "AC"),  # a random order of the review
    ],
)
def test_an_older_version_under_a_path_of_its_own_says_so_and_its_press_works(
    world: World, before: str, newest: str, after: str
) -> None:
    paths = Paths(world)
    for step in before.split(", "):
        paths.do(step)
    in_use = paths.live()
    cid = paths.put("Q", "C")
    done, item = activated(world, cid)
    paths.personal.discard("C")
    old, new = sid_of(item), next(sid for sid in in_use if paths.letter[sid] == newest)
    assert (done, paths.live()) == ([], in_use)
    assert (item["off"], item["newest"], item.get("activated")) == (True, new, None)
    page = http("GET", f"{world.base}/v1/library/sources/{old}")[1]["source"]
    assert (page["newer"], page["beside"]) == (new, True)
    press(world, old, "on")
    for _start in range(2):
        assert {paths.letter[sid] for sid in paths.live()} == set(after) and new in paths.live()
        world.start()
    page = http("GET", f"{world.base}/v1/library/sources/{old}")[1]["source"]
    assert (page["active"], page["off"], page["newer"], page["beside"]) == (True, False, None, False)
    paths.put("Q", "D")  # the next version of that file, which keeps each version when nobody ever took it away
    assert (old in paths.live(), new in paths.live()) == ("personal P C" not in before, True)


def test_an_older_version_at_its_own_path_has_no_press_of_its_own(world: World) -> None:
    paths = Paths(world)
    for step in ["put P A", "put P B", "off P B", "on P B"]:
        paths.do(step)
    page = http("GET", f"{world.base}/v1/library/sources/{paths.last('P', 'A')}")[1]["source"]
    assert (page["newer"], page["beside"]) == (paths.last("P", "B"), False)


def test_a_file_turned_off_while_its_copy_comes_in_keeps_the_copy_out(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = Paths(world)
    paths.do("put P A")
    first, promote = paths.last("P", "A"), collections._promote

    def pressed_meanwhile(core: Any, run_id: str, scope: Any) -> Any:
        monkeypatch.setattr(collections, "_promote", promote)
        press(world, first, OFF)
        return promote(core, run_id, scope)

    monkeypatch.setattr(collections, "_promote", pressed_meanwhile)
    paths.put("Q", "A")
    for _start in range(2):
        assert paths.live() == set()
        assert paths.last("Q", "A") in world.core.library.off_ids()
        world.start()


def test_an_import_groups_the_versions_once_and_not_for_each_file(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = Paths(world)
    for step in ["put P A", "off P A", "personal P B", "put R C", "off R C"]:
        paths.do(step)
    real, calls = taken_away._file_versions, [0]

    def counted(*args: Any, **more: Any) -> Any:
        calls[0] += 1
        return real(*args, **more)

    monkeypatch.setattr(taken_away, "_file_versions", counted)
    seen = []
    for size in (2, 12):
        calls[0] = 0
        add(world.base, {f"一批{size}/{n}.txt": f"第 {size} 批的第 {n} 份筆記。\n" for n in range(size)})
        seen.append(calls[0])
    assert seen[0] == seen[1]


def test_a_copy_of_a_version_that_is_out_for_another_file_leaves_alone(world: World) -> None:
    """The version came in off because a Drive file with its content is off, so a Personal on a copy of it says nothing
    about the version before it."""
    paths = Paths(world)
    world.do("pick F")
    press(world, world.versions["F"][0], OFF)
    for step in ["put P B", "put P A", "put Q A", "personal Q A"]:
        paths.do(step)
    for _start in range(2):
        assert paths.live() == {paths.last("P", "B")}
        world.start()


def test_a_replaced_version_that_only_its_path_ties_to_the_newer_one_is_no_row_of_the_list(world: World) -> None:
    paths = Paths(world)
    for step in ["put Q A", "put P A", "put P C", "personal Q A", "knowledge P A"]:
        paths.do(step)
    assert {(paths.letter[row["id"]], row["off"]) for row in paths.rows()} == {("A", False)}
