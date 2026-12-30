"""A concept that only an older version of a file gave does not come back when the person turns the file on again."""

from __future__ import annotations

import json
from typing import Any

import pytest

from sai.knowledge.requests_in_use import changes_in_use
from tests.knowledge.test_auto_growth import drain, import_files, turn_on
from tests.knowledge.test_growth_parts import concepts, reader, text_of
from tests.knowledge.test_intake_collection import http, post
from tests.knowledge.test_sai725_sai_uses_it import add, server, sid_of
from tests.knowledge.test_sai725_taken_away import FILE, NAME, drive, pick
from tests.test_gdrive_connector import FakeDrive
from tests.test_living_003 import concept, proposal

__all__ = ["drive", "server"]

CONCEPT = "藍鯨定價法"
OLD, NEW = "藍鯨定價法先問客人願意付多少錢。\n先列成本，再列客人。\n", "這一版只寫排班。\n每個人每週都排兩天休息。\n"


def bring(server: Any, drive: FakeDrive, where: str, text: str) -> str:
    core, base = server
    if where == "drive":
        drive.add(FILE, "text/plain", text.encode(), name=NAME)
        sid = f"source.ingest.{pick(base)['run_id']}"
    else:
        sid = sid_of(add(base, {"夾/一.txt": text})[1]["一.txt"])
    drain(core)
    return sid


def named(core: Any) -> tuple[bool, bool, bool]:
    """Whether the concept is in: the chat, a growth request, the changes that a model may read."""
    [grown] = core.growth.candidates.list(owner=core.growth.ref, limit=9)
    changes = [{"subject_kind": "concept", "subject_id": grown.id, "refs": grown.source_refs}]
    return (
        any(one.title == CONCEPT for one in core.growth.recall(OLD)),
        any(CONCEPT in row["label"] for row in core.growth.existing_context(OLD)),
        bool(changes_in_use(core.library, changes)),
    )


def off_and_on(base: str, sid: str) -> None:
    assert post(base, f"/v1/library/sources/{sid}/deactivate", {})[0] == 200
    assert post(base, f"/v1/knowledge/{sid.removeprefix('source.ingest.')}/activate", {})[0] == 200


@pytest.mark.parametrize("where", ["computer", "drive"])
@pytest.mark.parametrize("again", ["no", "same name", "use_existing"])
def test_a_concept_of_the_old_version_only(server: Any, drive: FakeDrive, where: str, again: str) -> None:
    core, base = server
    turn_on(base)
    qwen = core.router.providers["qwen"]
    qwen.grown = json.dumps(proposal(concepts=[concept(CONCEPT)]))
    bring(server, drive, where, OLD)
    [grown] = core.growth.candidates.list(owner=core.growth.ref, limit=9)
    reuse = {"use_existing": grown.id} if again == "use_existing" else {}
    qwen.grown = json.dumps(proposal(concepts=[] if again == "no" else [concept(CONCEPT, **reuse)]))
    new = bring(server, drive, where, NEW)
    assert named(core) == (True, True, True), "a file that was never taken away"
    off_and_on(base, new)
    assert named(core) == ((False, False, False) if again == "no" else (True, True, True))


def test_a_concept_that_the_newest_version_of_a_long_document_gives_again_stays(server: Any) -> None:
    core, base = server
    reader(core)
    turn_on(base)
    for said in ({"p1": "概念開頭：第一段。", "last": "概念舊的：只有舊版本有。"}, {"p1": "概念開頭：第一段。"}):
        [sid] = import_files(base, {"a.html": "甲"}, body=text_of(**said))
        drain(core)
    off_and_on(base, sid)
    away = {name for name, row in concepts(core).items() if row.id in core.growth.concepts_taken_away()}
    assert set(concepts(core)) == {"概念開頭", "概念舊的"} and away == {"概念舊的"}


@pytest.mark.parametrize("whose", ["the file's", "the person's"])
def test_after_personal_the_screens_show_it_and_no_model_is_told(server: Any, drive: FakeDrive, whose: str) -> None:
    """A concept of the person stays in the chat and in the reading of a new file, whatever became of its sources."""
    core, base = server
    turn_on(base)
    qwen = core.router.providers["qwen"]
    qwen.grown = json.dumps(proposal(concepts=[concept(CONCEPT)]))
    old = bring(server, drive, "computer", OLD)
    qwen.grown = json.dumps(proposal(concepts=[]))
    new = bring(server, drive, "computer", NEW)
    if whose == "the person's":
        status, body = post(base, "/v1/growth/candidates", {"canonical_name": CONCEPT})
        assert status in (200, 201), body

    def shown() -> bool:
        return CONCEPT in {row["title"] for row in http("GET", f"{base}/v1/universe")[1]["candidates"]}

    assert shown()
    for route in ("personal", "knowledge"):
        cid, _items = add(base, {"夾/一.txt": NEW})
        assert post(base, f"/v1/collections/{cid}/confirm", {"routes": {"一.txt": route}})[0] == 200
        assert shown() == (route == "knowledge" or whose == "the person's")
        assert named(core)[:2] == ((False, False) if whose == "the file's" else (True, True)), route
        if route == "knowledge":
            assert post(base, f"/v1/collections/{cid}/activate", {})[0] == 200
    assert core.library._visible(old) and old not in core.library._active_ids() and new in core.library._active_ids()
    assert shown() and named(core) == ((False, False, False) if whose == "the file's" else (True, True, True))
    assert post(base, f"/v1/library/sources/{new}/deactivate", {})[0] == 200
    assert named(core)[:2] == ((False, False) if whose == "the file's" else (True, True))
