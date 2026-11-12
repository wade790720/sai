"""The sidebar's time together starts at the earliest real record, by the person's local date."""

from __future__ import annotations

from pathlib import Path

import pytest

from sai.runtime import personal_context as pc_mod
from sai.knowledge import library as library_mod
from sai.runtime.conversation import ConversationStore
from sai.runtime.core import SaiCore
from sai.runtime.domain_candidate import DomainObservation, SupportKind
from sai.runtime.personal_context import PersonalContextStore
from tests.test_cleanup_test_data import ctd
from tests.test_excerpts_m2 import _call
from tests.test_reset_context_workspace import _serve

WS = "workspace.local-default"


def _core(tmp_path: Path) -> SaiCore:
    return SaiCore(prefer_mock=True, development_mode=True, workspace_id=WS,
                   personal_context=PersonalContextStore(persist=True, persist_dir=tmp_path / "context"),
                   conversations=ConversationStore(persist=True, persist_dir=tmp_path / "conversations"))


def _thread(core: SaiCore, at: str) -> str:
    thread = core.conversations.create_thread(workspace_id=WS, title="t")
    thread.created_at = at  # the dataclass default is bound at import, so a clock patch cannot reach it
    core.conversations.append_message(thread_id=thread.id, role="user", content="hi", workspace_id=WS)
    return thread.id


def test_a_new_workspace_has_no_start_date(tmp_path):
    out = _core(tmp_path).together(0)
    assert out["since"] is None and out["conversations"] == 0


def test_starts_at_the_earliest_of_conversation_and_context(monkeypatch, tmp_path):
    core = _core(tmp_path)
    _thread(core, "2026-09-10T08:00:00+00:00")
    _thread(core, "2026-09-12T08:00:00+00:00")
    monkeypatch.setattr(pc_mod, "_utcnow", lambda: "2026-08-01T08:00:00+00:00")
    core.personal_context.create(category="GOAL", title="g", content="g", workspace_id=WS)
    out = core.together(0)
    assert out["since"] == "2026-08-01" and out["conversations"] == 2


def test_a_shelved_source_can_be_the_earliest(monkeypatch, tmp_path):
    core = _core(tmp_path)
    _thread(core, "2026-09-10T08:00:00+00:00")
    monkeypatch.setattr(library_mod, "_now", lambda: "2026-07-03T08:00:00+00:00")
    core.library._append("src_1", by="sai", reason="r")
    assert core.together(0)["since"] == "2026-07-03"


def test_a_deleted_conversation_does_not_count(monkeypatch, tmp_path):
    core = _core(tmp_path)
    thread_id = _thread(core, "2026-09-10T08:00:00+00:00")
    core.conversations.update_thread(thread_id, status="DELETED")
    out = core.together(0)
    assert out["since"] is None and out["conversations"] == 0


def test_an_empty_thread_is_not_a_conversation(tmp_path):
    core = _core(tmp_path)
    core.conversations.create_thread(workspace_id=WS, title="t").created_at = "2026-09-10T08:00:00+00:00"
    out = core.together(0)
    assert out["since"] is None and out["conversations"] == 0


def _item(core: SaiCore):
    return core.personal_context.create(category="GOAL", title="g", content="g", workspace_id=WS)


@pytest.mark.parametrize("edited", [False, True])
def test_a_reset_with_the_cleanup_tool_restarts_the_time(monkeypatch, tmp_path, edited):
    core = _core(tmp_path)
    monkeypatch.setattr(pc_mod, "_utcnow", lambda: "2026-01-15T08:00:00+00:00")
    item = _item(core)
    if edited:
        item = core.personal_context.update_supersede(item.id, content="g2")
    stores = {"personal_context": core.personal_context}
    assert ctd._archive("personal_context", stores, None, item.id, "g1 test") == "archived"
    assert core.together(0)["since"] is None
    monkeypatch.setattr(pc_mod, "_utcnow", lambda: "2026-10-02T08:00:00+00:00")
    _item(core)
    assert core.together(0)["since"] == "2026-10-02"


def test_editing_the_oldest_item_keeps_the_start(monkeypatch, tmp_path):
    core = _core(tmp_path)
    monkeypatch.setattr(pc_mod, "_utcnow", lambda: "2026-01-15T08:00:00+00:00")
    item = _item(core)
    monkeypatch.setattr(pc_mod, "_utcnow", lambda: "2026-10-02T08:00:00+00:00")
    edited = core.personal_context.update_supersede(item.id, content="g2")
    core.personal_context.update_supersede(edited.id, content="g3")
    assert core.together(0)["since"] == "2026-01-15"


def test_a_withdrawn_source_does_not_count(monkeypatch, tmp_path):
    core = _core(tmp_path)
    monkeypatch.setattr(library_mod, "_now", lambda: "2026-07-03T08:00:00+00:00")
    core.library._append("src_1", by="sai", reason="r")
    core.library.withdraw("src_1", reason="r")
    assert core.together(0)["since"] is None


def test_moving_a_source_keeps_the_start(monkeypatch, tmp_path):
    core = _core(tmp_path)
    monkeypatch.setattr(library_mod, "_now", lambda: "2026-07-03T08:00:00+00:00")
    core.library._append("src_1", by="sai", reason="r")
    monkeypatch.setattr(library_mod, "_now", lambda: "2026-10-02T08:00:00+00:00")
    region = core.domain_candidates.form_or_reinforce(workspace_id=core.workspace_id, label="E", observation=DomainObservation(
        support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="e", explicit_user_named=True))
    assert core.library.move_to_region("src_1", region.id) is not None
    assert core.together(0)["since"] == "2026-07-03"


@pytest.mark.parametrize("offset,day", [(0, "2026-09-10"), (480, "2026-09-11"), (-300, "2026-09-10")])
def test_the_start_day_is_local_not_utc(monkeypatch, tmp_path, offset, day):
    core = _core(tmp_path)
    _thread(core, "2026-09-10T20:30:00+00:00")
    assert core.together(offset)["since"] == day


def test_the_endpoint_checks_the_offset(monkeypatch, tmp_path):
    httpd, base = _serve(monkeypatch, _core(tmp_path))
    try:
        status, body = _call("GET", f"{base}/v1/workspace/together?tz_offset_minutes=480")
        assert status == 200 and body["since"] is None and body["conversations"] == 0
        assert _call("GET", f"{base}/v1/workspace/together?tz_offset_minutes=9999")[0] == 400
    finally:
        httpd.shutdown()
