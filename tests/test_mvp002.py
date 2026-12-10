"""MVP-002: Persistent Personal Context."""

from __future__ import annotations

import json
from pathlib import Path

from sai.core.event_bus import EventBus
from sai.runtime.context import ContextAssembler
from sai.runtime.core import SaiCore
from sai.runtime.events import RuntimeEventType
from sai.runtime.memory import MemoryStore
from sai.runtime.personal_context import (
    DEFAULT_CHAR_BUDGET,
    DEFAULT_WORKSPACE_ID,
    PersonalContextItem,
    PersonalContextStore,
    select_relevant_context,
)
from sai.runtime.schema import SaiRequest
from sai.runtime.session import ConversationSession
from sai.vocabulary import CONFIRMED_STATUS
from sai.runtime.stream import RuntimeEventPublisher, RuntimeEventStore


def test_create_declared_item(tmp_path: Path):
    store = PersonalContextStore(persist=True, persist_dir=tmp_path)
    item = store.create(category="PREFERENCE", title="Incremental changes", content="Prefer small steps.")
    assert item.origin == "DECLARED"
    assert item.status == "active"
    assert store.get(item.id) is not None


def test_persistence_across_restart(tmp_path: Path):
    store = PersonalContextStore(persist=True, persist_dir=tmp_path)
    item = store.create(category="LANGUAGE", title="Language", content="Prefer Traditional Chinese.")

    reloaded = PersonalContextStore(persist=True, persist_dir=tmp_path)
    assert reloaded.get(item.id) is not None
    assert reloaded.get(item.id).content == "Prefer Traditional Chinese."


def test_list_active(tmp_path: Path):
    store = PersonalContextStore(persist=True, persist_dir=tmp_path)
    store.create(category="GOAL", title="Goal 1", content="Ship MVP.")
    store.create(category="GOAL", title="Goal 2", content="Keep tests green.")
    active = store.list_active(workspace_id=DEFAULT_WORKSPACE_ID)
    assert len(active) == 2


def test_filter_by_category(tmp_path: Path):
    store = PersonalContextStore(persist=True, persist_dir=tmp_path)
    store.create(category="GOAL", title="g", content="x")
    store.create(category="CONSTRAINT", title="c", content="y")
    assert len(store.list_by_category("GOAL")) == 1
    assert len(store.list_by_category("CONSTRAINT")) == 1
    assert len(store.list_by_category("VALUE")) == 0


def test_supersede_preserves_history(tmp_path: Path):
    store = PersonalContextStore(persist=True, persist_dir=tmp_path)
    original = store.create(category="PREFERENCE", title="old", content="old content")
    updated = store.update_supersede(original.id, content="new content")

    assert updated.id != original.id
    assert updated.supersedes == original.id
    assert store.get(original.id).status == "archived"
    assert store.get(updated.id).status == "active"

    raw = store._file().read_text(encoding="utf-8")
    assert raw.count(original.id) >= 2
    assert "old content" in raw


def test_deactivate_removes_from_active(tmp_path: Path):
    store = PersonalContextStore(persist=True, persist_dir=tmp_path)
    item = store.create(category="PROJECT", title="p", content="x")
    assert len(store.list_active(workspace_id=DEFAULT_WORKSPACE_ID)) == 1
    store.deactivate(item.id)
    assert len(store.list_active(workspace_id=DEFAULT_WORKSPACE_ID)) == 0
    assert store.get(item.id).status == "archived"


def test_inferred_origin_accepted_but_never_auto_created(tmp_path: Path):
    store = PersonalContextStore(persist=True, persist_dir=tmp_path)
    item = store.create(
        category="PREFERENCE",
        title="proposed",
        content="x",
        origin="INFERRED",
        provenance="future_inference_proposal",
    )
    assert item.origin == "INFERRED"

    core = SaiCore(prefer_mock=True, development_mode=True, personal_context=store)
    core.handle(SaiRequest(input="hello"))
    assert [i.id for i in core.personal_context.list_active(workspace_id=core.workspace_id)] == [item.id]


def test_malformed_line_skipped_safely(tmp_path: Path):
    store = PersonalContextStore(persist=True, persist_dir=tmp_path)
    store.create(category="GOAL", title="good", content="x")
    with store._file().open("a", encoding="utf-8") as f:
        f.write("{not valid json\n")
        f.write(json.dumps({"id": "ctx_missing_fields"}) + "\n")

    reloaded = PersonalContextStore(persist=True, persist_dir=tmp_path)
    assert len(reloaded.list_active(workspace_id=DEFAULT_WORKSPACE_ID)) == 1
    assert reloaded.stats()["skipped_lines"] >= 2


def _items():
    return [
        PersonalContextItem(category="LANGUAGE", title="Language", content="Prefer Traditional Chinese.", lifecycle=CONFIRMED_STATUS),
        PersonalContextItem(category="CONSTRAINT", title="No big UI redesign", content="Do not redesign UI unless explicitly requested.", lifecycle=CONFIRMED_STATUS),
        PersonalContextItem(category="PREFERENCE", title="Incremental UI", content="Prefer incremental UI changes over large redesigns.", lifecycle=CONFIRMED_STATUS),
        PersonalContextItem(category="GOAL", title="Unrelated goal", content="Learn watercolor painting.", lifecycle=CONFIRMED_STATUS),
        PersonalContextItem(category="PROJECT", title="Sai", content="Sai is the active project.", lifecycle=CONFIRMED_STATUS),
    ]


def test_selector_respects_limit_and_budget():
    items = _items() * 3
    selected = select_relevant_context(items, request_text="Sai UI redesign", limit=2)
    assert len(selected) <= 2
    tiny_budget = select_relevant_context(items, request_text="Sai UI redesign", limit=8, char_budget=10)
    total_chars = sum(len(i.title) + len(i.content) for i in tiny_budget)
    assert len(tiny_budget) <= 1 or total_chars <= DEFAULT_CHAR_BUDGET


def test_relevant_preference_selected():
    items = _items()
    selected = select_relevant_context(items, request_text="I want incremental UI changes")
    titles = {i.title for i in selected}
    assert "Incremental UI" in titles


def test_unrelated_item_not_always_selected():
    items = _items()
    selected = select_relevant_context(items, request_text="incremental UI redesign")
    titles = {i.title for i in selected}
    assert "Unrelated goal" not in titles


# FOUNDATION-CORR-001 §4: LANGUAGE keeps its reserved slot; a CONSTRAINT survives a
# zero-overlap query only when metadata["global_priority"] is True.
def test_language_and_constraint_always_relevant():
    items = _items()
    selected = select_relevant_context(items, request_text="banana spaceship weather forecast")
    titles = {i.title for i in selected}
    assert "Language" in titles
    assert "No big UI redesign" not in titles
    assert "Unrelated goal" not in titles


def test_context_assembler_includes_personal_context(tmp_path: Path):
    store = PersonalContextStore(persist=True, persist_dir=tmp_path)
    store.create(category="LANGUAGE", title="Language", content="Prefer Traditional Chinese.")
    assembler = ContextAssembler(personal_context=store)
    assembled = assembler.assemble(SaiRequest(input="hello"), ConversationSession())
    assert "Prefer Traditional Chinese." in assembled.prompt
    assert assembled.personal_context_ids
    assert "LANGUAGE" in assembled.personal_context_categories
    assert "Prefer Traditional Chinese." not in assembled.system


def test_sai_core_still_uses_model_router(tmp_path: Path):
    core = SaiCore(
        prefer_mock=True,
        development_mode=True,
        personal_context=PersonalContextStore(persist=True, persist_dir=tmp_path),
    )
    # LANGUAGE, not CONSTRAINT: FOUNDATION-CORR-001 §4 reserves a slot for LANGUAGE only,
    # so a plain CONSTRAINT with no relevance signal would not be selected.
    lang = core.personal_context.create(category="LANGUAGE", title="c", content="x")
    goal = core.personal_context.create(category="GOAL", title="hello plan", content="hello goal")
    resp = core.handle(SaiRequest(input="hello, what is my plan?"))
    assert resp.provider == "mock"
    assert resp.run.personal_context_used
    assert goal.id in resp.run.personal_context_used
    assert core.handle(SaiRequest(input="banana spaceship")).run.personal_context_used == [lang.id]
    assert goal.id in core.handle(SaiRequest(input="hello")).run.personal_context_used


def test_runtime_event_records_ids_not_content(tmp_path: Path):
    store = RuntimeEventStore(persist=True, persist_dir=tmp_path)
    pub = RuntimeEventPublisher(bus=EventBus(), store=store, persist=True)
    pc = PersonalContextStore(persist=False)
    # LANGUAGE, not CONSTRAINT: FOUNDATION-CORR-001 §4 reserves a slot for LANGUAGE, so this
    # test does not depend on constraint selection.
    pc.create(category="LANGUAGE", title="secret-ish title", content="very private constraint body")
    core = SaiCore(prefer_mock=True, development_mode=True, events=pub, persist_events=True, personal_context=pc)
    resp = core.handle(SaiRequest(input="hello, what is my plan?"))

    events = core.get_events_for_run(resp.run_id)
    context_event = next(e for e in events if e["event_type"] == RuntimeEventType.CORE_CONTEXT_ASSEMBLED.value)
    assert "personal_context_ids" in context_event["safe_metadata"]
    assert "personal_context_categories" in context_event["safe_metadata"]
    blob = json.dumps(events)
    assert "very private constraint body" not in blob

    reloaded_pub = RuntimeEventPublisher(bus=EventBus(), store=RuntimeEventStore(persist=True, persist_dir=tmp_path), persist=True)
    summary = reloaded_pub.run_summary(resp.run_id)
    assert summary["personal_context_used"]
    assert "LANGUAGE" in summary["personal_context_categories"]


def test_http_context_crud(tmp_path: Path):
    from http.server import ThreadingHTTPServer
    from threading import Thread
    import time
    import urllib.request

    import sai.runtime.server as srv

    srv._CORE = SaiCore(
        prefer_mock=True,
        development_mode=True,
        personal_context=PersonalContextStore(persist=True, persist_dir=tmp_path),
        memory=MemoryStore(persist=True, persist_dir=tmp_path / "memory"),
    )
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.SaiRuntimeHandler)
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    Thread(target=httpd.serve_forever, daemon=True).start()
    time.sleep(0.15)
    try:
        req = urllib.request.Request(
            f"{base}/v1/context",
            data=json.dumps({"category": "GOAL", "title": "g", "content": "Ship MVP-002."}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req) as r:
            created = json.loads(r.read().decode())
        item_id = created["item"]["id"]

        with urllib.request.urlopen(f"{base}/v1/context") as r:
            listed = json.loads(r.read().decode())
        assert any(i["id"] == item_id for i in listed["items"])

        patch_req = urllib.request.Request(
            f"{base}/v1/context/{item_id}",
            data=json.dumps({"content": "Ship MVP-002 and MVP-003."}).encode(),
            headers={"Content-Type": "application/json"},
            method="PATCH",
        )
        with urllib.request.urlopen(patch_req) as r:
            patched = json.loads(r.read().decode())
        new_id = patched["item"]["id"]
        assert new_id != item_id
        assert patched["item"]["supersedes"] == item_id

        del_req = urllib.request.Request(
            f"{base}/v1/context/{new_id}", method="DELETE"
        )
        with urllib.request.urlopen(del_req) as r:
            deleted = json.loads(r.read().decode())
        assert deleted["item"]["status"] == "archived"

        with urllib.request.urlopen(f"{base}/v1/context") as r:
            after_delete = json.loads(r.read().decode())
        assert not any(i["id"] == new_id for i in after_delete["items"])
    finally:
        httpd.shutdown()


def test_status_exposes_count_only(tmp_path: Path):
    core = SaiCore(
        prefer_mock=True,
        development_mode=True,
        personal_context=PersonalContextStore(persist=True, persist_dir=tmp_path),
    )
    core.personal_context.create(category="CONSTRAINT", title="secret title", content="secret body")
    status = core.safe_status()
    # OQ-031: this Workspace's count and a health flag; the shared file's line counters are omitted.
    assert status["personal_context"] == {
        "persistent": True,
        "degraded": False,
        "active_items": 1,
    }
    blob = json.dumps(status)
    assert "secret title" not in blob
    assert "secret body" not in blob


def test_conversation_session_remains_separate(tmp_path: Path):
    core = SaiCore(
        prefer_mock=True,
        development_mode=True,
        personal_context=PersonalContextStore(persist=True, persist_dir=tmp_path),
    )
    core.handle(SaiRequest(input="hello"))
    assert core.session.turn_count() > 0
    assert core.personal_context.list_active(workspace_id=core.workspace_id) == []


def test_memory_store_remains_separate(tmp_path: Path):
    core = SaiCore(
        prefer_mock=True,
        development_mode=True,
        personal_context=PersonalContextStore(persist=True, persist_dir=tmp_path / "context"),
        memory=MemoryStore(persist=True, persist_dir=tmp_path / "memory"),
    )
    core.personal_context.create(category="GOAL", title="g", content="x")
    core.handle(SaiRequest(input="hello"))
    assert core.memory.count() == 0
    assert len(core.personal_context.list_active(workspace_id=core.workspace_id)) == 1


# SAI-321: a row persisted before confidence was removed still loads, and the
# retired field never reappears in to_safe_dict().
def test_legacy_row_with_confidence_field_still_loads(tmp_path: Path):
    legacy = {"id": "ctx_legacy_conf", "workspace_id": "default", "category": "PREFERENCE",
              "title": "old row", "content": "written while confidence existed", "origin": "DECLARED",
              "created_at": "2026-01-01T00:00:00Z", "updated_at": "2026-01-01T00:00:00Z",
              "status": "active", "provenance": "manual", "confidence": 0.9}
    path = tmp_path / "items.jsonl"
    path.write_text(json.dumps(legacy, ensure_ascii=False) + "\n", encoding="utf-8")

    store = PersonalContextStore(persist=True, persist_dir=tmp_path)
    item = store.get("ctx_legacy_conf")
    assert item is not None
    assert "confidence" not in item.to_safe_dict()
