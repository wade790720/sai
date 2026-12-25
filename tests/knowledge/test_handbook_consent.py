"""What a handbook's consent holds a run to: the host the text goes to, and the plan as it stands under the lock."""

from __future__ import annotations

import pytest

from tests.knowledge import test_auto_growth as ag
from tests.knowledge.test_handbook import HANDBOOK, IN_SOURCE, Writer, agreed, grown, overview, press, wait
from tests.knowledge.test_intake_collection import post

server = ag.server  # the runtime fixture of test_auto_growth


@pytest.mark.parametrize("moved_to", ["https://models.example.com/v1", "http://192.168.1.20:11434/v1"])
def test_a_service_that_moved_to_another_host_gets_nothing(server, moved_to: str) -> None:
    """The service keeps its name and models, so only the host tells that the text would go somewhere else."""
    _core, base, router = server
    writer = router.providers["qwen"] = Writer()
    writer.base_url = "http://127.0.0.1:11434/v1"
    sids = ag.import_files(base, {"a.html": "甲", "b.html": "乙"}, body=IN_SOURCE)
    writer.errors = {"review": "INVALID_REQUEST"}
    stopped = wait(base, press(base, sids))
    writer.errors, writer.seen = {}, []
    shown = overview(base, sids)["preview"]
    assert (shown["egress_host"], shown["local"]) == ("127.0.0.1", True)
    writer.base_url = moved_to

    refused = post(base, HANDBOOK, {"source_ids": sids, "consent": agreed(shown)})
    unnamed = {k: v for k, v in agreed(shown).items() if k != "egress_host"}
    unseen = post(base, HANDBOOK, {"source_ids": sids, "consent": unnamed})

    assert refused == (409, {"ok": False, "error": "consent_mismatch", "reason": "egress_host_changed"})
    assert unseen == (400, {"ok": False, "error": "consent_required"})
    assert writer.seen == []
    again = wait(base, press(base, sids))
    assert again["id"] == stopped["id"] and writer.steps == ["review"], "a new consent goes on where the run stopped"


def test_a_change_that_lands_as_the_run_takes_the_lock_is_refused(server, monkeypatch) -> None:
    """The plan a press is compared with is made under the lock that starts the run, not before it."""
    from sai.runtime import handbook

    _core, base, router = server
    writer = router.providers["qwen"] = Writer()
    writer.window = 400_000
    sids = grown(base)
    shown, lock = overview(base, sids)["preview"], handbook._LOCK

    class ChangesAsItIsTaken:
        def __enter__(self) -> None:
            lock.acquire()
            writer.window = None

        def __exit__(self, *_exc: object) -> None:
            lock.release()

    monkeypatch.setattr(handbook, "_LOCK", ChangesAsItIsTaken())
    refused = post(base, HANDBOOK, {"source_ids": sids, "consent": agreed(shown)})

    assert refused == (409, {"ok": False, "error": "consent_mismatch", "reason": "scope_changed"})
    assert writer.seen == []
