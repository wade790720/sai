"""A Google Drive file turned off with the older Settings button is in the Library as turned off, and adding a turned-off
file again leaves it off (ADR-138 point 6)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from sai.knowledge import library
from sai.runtime.routes.collections import finish_withdrawals
from sai.runtime.staged_activation import activate_staged
from tests.knowledge.test_auto_growth import drain, turn_on
from tests.knowledge.test_intake_collection import post
from tests.knowledge.test_sai725_sai_uses_it import add, in_use, server, sid_of, source
from tests.knowledge.test_sai725_taken_away import (
    FILE,
    MARK,
    NAME,
    ORGANISERS,
    PLAIN,
    TEXT,
    Sent,
    _asked,
    _upload,
    drive,
    pick,
    pick_and_stop,
    sent,
)
from tests.test_gdrive_connector import FakeDrive

__all__ = ["drive", "sent", "server"]

SECOND = "1SecondFileAbcdefghijkl"
#: Writes the first mark, then ends its own process the way a kill does.
KILLED = """
import os, signal, sys
from pathlib import Path
from sai.knowledge import library, taken_away
real = library.append_jsonl_line
def one_row(*args, **kw):
    real(*args, **kw)
    os.kill(os.getpid(), getattr(signal, "SIGKILL", signal.SIGTERM))
library.append_jsonl_line = one_row
taken_away.list_drive_withdrawals(library.Library(sys.argv[1], root=Path(sys.argv[2])))
"""


def start(core: Any) -> None:
    finish_withdrawals(core)
    assert activate_staged(core) is True


def older_settings_button(core: Any, sid: str) -> None:
    core.library.withdraw(sid, reason="drive_deactivated")


def listed(core: Any) -> dict[str, tuple[bool, bool]]:
    return {row["id"]: (row["off"], row["active"]) for row in core.library.list_sources()}


def two_older(core: Any, base: str, drive: FakeDrive) -> list[str]:
    drive.add(SECOND, "text/plain", PLAIN.encode(), name="排班.txt")
    sids = [f"source.ingest.{pick(base, one)['run_id']}" for one in (FILE, SECOND)]
    for sid in sids:
        older_settings_button(core, sid)
    assert listed(core) == {}
    return sids


def test_a_drive_file_turned_off_in_settings_is_listed_as_off_after_a_start(server: Any, drive: FakeDrive) -> None:
    core, base = server
    sids = two_older(core, base, drive)
    before = core.library._stored_rows()
    start(core)
    assert listed(core) == {sid: (True, False) for sid in sids} and in_use(core) == set()
    assert source(base, sids[0])["off"] is True
    rows = core.library.file.read_bytes()
    assert core.library._stored_rows()[: len(before)] == before, "no row is lost"
    start(core)
    assert core.library.file.read_bytes() == rows

    for file_id, sid in zip((FILE, SECOND), sids, strict=True):
        again = pick(base, file_id)
        assert (again["state"], again["activated"], f"source.ingest.{again['run_id']}") == ("off", False, sid)
    assert listed(core) == {sid: (True, False) for sid in sids}
    assert post(base, f"/v1/knowledge/{sids[0].removeprefix('source.ingest.')}/activate", {})[0] == 200
    assert listed(core) == {sids[0]: (False, True), sids[1]: (True, False)}


def test_a_start_killed_after_the_first_file_ends_the_same_after_the_next_start(server: Any, drive: FakeDrive) -> None:
    core, base = server
    sids = two_older(core, base, drive)
    root = Path(__file__).resolve().parents[2]
    run = subprocess.run(
        [sys.executable, "-c", KILLED, core.workspace_id, str(core.library.root)],
        cwd=root,
        env={**os.environ, "PYTHONPATH": str(root)},
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        capture_output=True,
        check=False,
        timeout=60,
    )
    assert run.returncode != 0 and run.stderr == b"", run.stderr.decode(errors="replace")
    assert len(core.library.off_ids()) == 1
    start(core)
    assert listed(core) == {sid: (True, False) for sid in sids}


def test_an_older_withdrawal_whose_bytes_are_personal_stays_out(server: Any, drive: FakeDrive) -> None:
    core, base = server
    older = f"source.ingest.{pick(base)['run_id']}"
    older_settings_button(core, older)
    cid, _items = add(base, {NAME: TEXT})
    assert post(base, f"/v1/collections/{cid}/confirm", {"routes": {NAME: "personal"}})[0] == 200
    start(core)
    assert listed(core) == {}
    assert pick(base)["state"] == "personal"


@pytest.mark.parametrize("second", ["12:00:05", "12:00:00", "11:59:00"], ids=["later", "same second", "clock back"])
@pytest.mark.parametrize("deleted_after", [True, False])
def test_an_older_withdrawal_stays_out_when_the_person_deleted_the_document_later(
    server: Any, drive: FakeDrive, monkeypatch: pytest.MonkeyPatch, deleted_after: bool, second: str
) -> None:
    core, base = server
    older = f"source.ingest.{pick(base)['run_id']}"
    mine = sid_of(add(base, {NAME: TEXT})[1][NAME])
    for step, at in ((True, "12:00:00"), (False, second)):
        monkeypatch.setattr(library, "_now", lambda at=at: f"2026-12-27T{at}+00:00")
        if step is deleted_after:
            older_settings_button(core, older)
        else:
            core.library.withdraw(mine, reason="deleted")
    start(core)
    assert listed(core) == ({} if deleted_after else {older: (True, False)})
    assert pick(base)["state"] == ("deleted" if deleted_after else "off")


def test_a_changed_drive_file_that_is_off_stays_off_with_its_new_version(
    server: Any, drive: FakeDrive, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, base = server
    old = pick(base)["run_id"]
    assert post(base, f"/v1/library/sources/source.ingest.{old}/deactivate", {})[0] == 200
    drive.add(FILE, "text/plain", PLAIN.encode(), name=NAME)
    new = pick(base)
    assert (new["status"], new["state"], new["activated"]) == ("STAGED", "off", False)
    both = {f"source.ingest.{old}", f"source.ingest.{new['run_id']}"}
    assert listed(core) == dict.fromkeys(both, (True, False)) and in_use(core) == set()

    drive.add(FILE, "text/plain", b"A third version.\n", name=NAME)
    both.add(pick_and_stop(base, monkeypatch))
    start(core)
    assert listed(core) == dict.fromkeys(both, (True, False))
    rows = core.library.file.read_bytes()
    start(core)
    assert core.library.file.read_bytes() == rows

    assert post(base, f"/v1/knowledge/{old}/activate", {})[0] == 200
    assert in_use(core) == both


@pytest.mark.parametrize("first", ["hand", "drive"])
def test_importing_a_turned_off_file_by_hand_leaves_it_off_and_says_so(
    server: Any, drive: FakeDrive, first: str
) -> None:
    core, base = server
    sid = sid_of(add(base, {NAME: TEXT})[1][NAME]) if first == "hand" else f"source.ingest.{pick(base)['run_id']}"
    assert post(base, f"/v1/library/sources/{sid}/deactivate", {})[0] == 200
    _cid, items = add(base, {NAME: TEXT, "排班.txt": PLAIN})
    assert items[NAME]["off"] is True and "off" not in items["排班.txt"]
    assert in_use(core) == {sid_of(items["排班.txt"])}
    assert source(base, sid)["off"] is True
    start(core)
    assert in_use(core) == {sid_of(items["排班.txt"])}
    assert "off" not in json.dumps(core.collections._load(_cid, core.workspace_id)["items"]), "not stored"

    assert post(base, f"/v1/knowledge/{sid.removeprefix('source.ingest.')}/activate", {})[0] == 200
    assert sid in in_use(core) and not core.library.off_ids()


def only_the_drive_copy_off(core: Any, base: str, path: str) -> tuple[str, str]:
    """The same file came from the computer and from Drive, and the older button took out only the Drive one."""
    mine = sid_of(next(iter(add(base, {path: TEXT})[1].values())))
    from_drive = f"source.ingest.{pick(base)['run_id']}"
    older_settings_button(core, from_drive)
    start(core)
    assert listed(core) == {mine: (False, True), from_drive: (True, False)}
    return mine, from_drive


def test_the_same_bytes_again_are_not_called_off_while_the_computer_copy_is_in_use(
    server: Any, drive: FakeDrive
) -> None:
    core, base = server
    mine, from_drive = only_the_drive_copy_off(core, base, NAME)
    item = add(base, {NAME: TEXT})[1][NAME]
    assert "off" not in item and item["same_bytes_as"] == mine
    start(core)
    assert mine in in_use(core) and from_drive not in in_use(core)
    assert listed(core) == {mine: (False, True), from_drive: (True, False)}
    assert pick(base)["state"] == "off"


@pytest.mark.parametrize("stopped", [False, True])
def test_a_new_version_from_the_computer_is_used_while_only_the_drive_copy_is_off(
    server: Any, drive: FakeDrive, stopped: bool
) -> None:
    core, base = server
    path, changed = f"開店/{NAME}", TEXT + "新的一行。\n"
    mine, from_drive = only_the_drive_copy_off(core, base, path)
    if stopped:
        cid = _upload(base, {path: changed})
        core.collections.inventory(cid, core.workspace_id)  # stopped before activation
        start(core)
        item = core.collections.get(cid, core.workspace_id)["items"][0]
    else:
        item = next(iter(add(base, {path: changed})[1].values()))
    new = sid_of(item)
    assert item["revision_of"] == mine and "off" not in item and item["activated"] is True
    assert listed(core) == {new: (False, True), from_drive: (True, False)}
    assert core.library.off_ids() == {from_drive} and new in in_use(core) and from_drive not in in_use(core)

    assert post(base, f"/v1/library/sources/{new}/deactivate", {})[0] == 200
    again = next(iter(add(base, {path: changed + "再一行。\n"})[1].values()))
    assert again["off"] is True and in_use(core) == set()


@pytest.mark.parametrize("sender", ORGANISERS)
@pytest.mark.parametrize("again", [TEXT, TEXT + "新的一行。\n"], ids=["same bytes", "new version"])
def test_a_turned_off_file_added_again_during_an_organise_run_is_not_used_or_sent(
    server: Any, sent: Sent, sender: str, again: str
) -> None:
    core, base = server
    path = f"開店/{NAME}"
    off = sid_of(next(iter(add(base, {path: TEXT})[1].values())))
    assert post(base, f"/v1/library/sources/{off}/deactivate", {})[0] == 200
    turn_on(base)
    other = sid_of(add(base, {"排班.txt": PLAIN})[1]["排班.txt"])
    added: list[dict[str, Any]] = []
    _asked(core, lambda: added.extend(add(base, {path: again})[1].values()))

    ORGANISERS[sender](core, base, [])
    drain(core)

    assert added[0]["off"] is True and in_use(core) == {other}
    assert sent and not any(MARK in prompt for prompt in sent)


def test_the_older_settings_route_is_gone(server: Any, drive: FakeDrive) -> None:
    _core, base = server
    status, body = post(base, "/v1/connectors/gdrive/deactivate", {"run_id": pick(base)["run_id"]})
    assert (status, body["error"]) == (404, "not_found")
