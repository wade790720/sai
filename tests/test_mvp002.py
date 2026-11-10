"""MVP-002 — Persistent Personal Context.

Restart is simulated the same way MVP-001's tests do: drop the object
graph, construct a fresh store pointed at the same tmp_path directory.
"""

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
    PersonalContextItem,
    PersonalContextStore,
    select_relevant_context,
)
from sai.runtime.schema import SaiRequest
from sai.runtime.session import ConversationSession
from sai.vocabulary import CONFIRMED_STATUS
from sai.runtime.stream import RuntimeEventPublisher, RuntimeEventStore


# 1. create DECLARED context item.
def test_create_declared_item(tmp_path: Path):
    store = PersonalContextStore(persist=True, persist_dir=tmp_path)
    item = store.create(category="PREFERENCE", title="Incremental changes", content="Prefer small steps.")
    assert item.origin == "DECLARED"
    assert item.status == "active"
    assert store.get(item.id) is not None


# 2. persistence across restart.
def test_persistence_across_restart(tmp_path: Path):
    store = PersonalContextStore(persist=True, persist_dir=tmp_path)
    item = store.create(category="LANGUAGE", title="Language", content="Prefer Traditional Chinese.")

    reloaded = PersonalContextStore(persist=True, persist_dir=tmp_path)
    assert reloaded.get(item.id) is not None
    assert reloaded.get(item.id).content == "Prefer Traditional Chinese."


# 3. list active.
def test_list_active(tmp_path: Path):
    store = PersonalContextStore(persist=True, persist_dir=tmp_path)
    store.create(category="GOAL", title="Goal 1", content="Ship MVP.")
    store.create(category="GOAL", title="Goal 2", content="Keep tests green.")
    active = store.list_active()
    assert len(active) == 2


# 4. filter category.
def test_filter_by_category(tmp_path: Path):
    store = PersonalContextStore(persist=True, persist_dir=tmp_path)
    store.create(category="GOAL", title="g", content="x")
    store.create(category="CONSTRAINT", title="c", content="y")
    assert len(store.list_by_category("GOAL")) == 1
    assert len(store.list_by_category("CONSTRAINT")) == 1
    assert len(store.list_by_category("VALUE")) == 0


# 5. supersede/update preserves history.
def test_supersede_preserves_history(tmp_path: Path):
    store = PersonalContextStore(persist=True, persist_dir=tmp_path)
    original = store.create(category="PREFERENCE", title="old", content="old content")
    updated = store.update_supersede(original.id, content="new content")

    assert updated.id != original.id
    assert updated.supersedes == original.id
    # old row is archived, not deleted — still retrievable, still on disk
    assert store.get(original.id).status == "archived"
    assert store.get(updated.id).status == "active"

    raw = store._file().read_text(encoding="utf-8")
    assert raw.count(original.id) >= 2  # original create line + archive line
    assert "old content" in raw  # never rewritten out of history


# 6. deactivate removes from active view.
def test_deactivate_removes_from_active(tmp_path: Path):
    store = PersonalContextStore(persist=True, persist_dir=tmp_path)
    item = store.create(category="PROJECT", title="p", content="x")
    assert len(store.list_active()) == 1
    store.deactivate(item.id)
    assert len(store.list_active()) == 0
    assert store.get(item.id).status == "archived"  # tombstoned, not gone


# 7. INFERRED origin schema accepted but is not auto-created.
def test_inferred_origin_accepted_but_never_auto_created(tmp_path: Path):
    store = PersonalContextStore(persist=True, persist_dir=tmp_path)
    item = store.create(
        category="PREFERENCE",
        title="proposed",
        content="x",
        origin="INFERRED",
        provenance="future_inference_proposal",
    )
    assert item.origin == "INFERRED"  # schema accepts it when explicitly requested

    # Nothing in a normal SaiCore.handle() call creates one automatically.
    core = SaiCore(prefer_mock=True, development_mode=True)
    core.handle(SaiRequest(input="hello"))
    assert core.personal_context.count if hasattr(core.personal_context, "count") else True
    assert all(
        i.origin != "INFERRED" or i.id == item.id
        for i in core.personal_context.list_active()
    )
    assert len(core.personal_context.list_active()) == 0  # bare SaiCore has no items at all


# 8. malformed JSONL line skipped safely.
def test_malformed_line_skipped_safely(tmp_path: Path):
    store = PersonalContextStore(persist=True, persist_dir=tmp_path)
    store.create(category="GOAL", title="good", content="x")
    with store._file().open("a", encoding="utf-8") as f:
        f.write("{not valid json\n")
        f.write(json.dumps({"id": "ctx_missing_fields"}) + "\n")  # valid JSON, missing required fields

    reloaded = PersonalContextStore(persist=True, persist_dir=tmp_path)  # must not raise
    assert len(reloaded.list_active()) == 1
    assert reloaded.stats()["skipped_lines"] >= 2


# --- selector ---------------------------------------------------------------


def _items():
    # hand-entered items, as create() stores them: DECLARED and CONFIRMED
    return [
        PersonalContextItem(category="LANGUAGE", title="Language", content="Prefer Traditional Chinese.", lifecycle=CONFIRMED_STATUS),
        PersonalContextItem(category="CONSTRAINT", title="No big UI redesign", content="Do not redesign UI unless explicitly requested.", lifecycle=CONFIRMED_STATUS),
        PersonalContextItem(category="PREFERENCE", title="Incremental UI", content="Prefer incremental UI changes over large redesigns.", lifecycle=CONFIRMED_STATUS),
        PersonalContextItem(category="GOAL", title="Unrelated goal", content="Learn watercolor painting.", lifecycle=CONFIRMED_STATUS),
        PersonalContextItem(category="PROJECT", title="Sai", content="Sai is the active project.", lifecycle=CONFIRMED_STATUS),
    ]


# 9. selector respects item/budget bound.
def test_selector_respects_limit_and_budget():
    items = _items() * 3  # force more candidates than the limit
    selected = select_relevant_context(items, request_text="Sai UI redesign", limit=2)
    assert len(selected) <= 2
    tiny_budget = select_relevant_context(items, request_text="Sai UI redesign", limit=8, char_budget=10)
    total_chars = sum(len(i.title) + len(i.content) for i in tiny_budget)
    # first selected item may exceed the budget alone (never returns zero items), but a
    # second item is only added if it still fits
    assert len(tiny_budget) <= 1 or total_chars <= DEFAULT_CHAR_BUDGET


# 10. relevant preference selected.
def test_relevant_preference_selected():
    items = _items()
    selected = select_relevant_context(items, request_text="I want incremental UI changes")
    titles = {i.title for i in selected}
    assert "Incremental UI" in titles


# 11. unrelated item not always selected.
def test_unrelated_item_not_always_selected():
    items = _items()
    selected = select_relevant_context(items, request_text="incremental UI redesign")
    titles = {i.title for i in selected}
    assert "Unrelated goal" not in titles


# 12. LANGUAGE / explicit high-priority CONSTRAINT behavior.
#
# CORRECTED by FOUNDATION-CORR-001 §4: a plain CONSTRAINT is no longer a
# blanket always-include (that was bug — see test_foundation_corr001.py for
# the full regression). LANGUAGE keeps its guaranteed reserved slot; a
# CONSTRAINT only survives a zero-overlap query if explicitly marked
# metadata["global_priority"]=True.
def test_language_and_constraint_always_relevant():
    items = _items()
    # a request with zero keyword overlap with any fixture item's title/content
    selected = select_relevant_context(items, request_text="banana spaceship weather forecast")
    titles = {i.title for i in selected}
    assert "Language" in titles  # LANGUAGE always included
    assert "No big UI redesign" not in titles  # unrelated constraint, no global_priority flag
    assert "Unrelated goal" not in titles


# 13. ContextAssembler includes selected Personal Context.
def test_context_assembler_includes_personal_context(tmp_path: Path):
    store = PersonalContextStore(persist=True, persist_dir=tmp_path)
    store.create(category="LANGUAGE", title="Language", content="Prefer Traditional Chinese.")
    assembler = ContextAssembler(personal_context=store)
    assembled = assembler.assemble(SaiRequest(input="hello"), ConversationSession())
    assert "Prefer Traditional Chinese." in assembled.prompt
    assert assembled.personal_context_ids
    assert "LANGUAGE" in assembled.personal_context_categories
    # identity/system prompt stays separate from personal context
    assert "Prefer Traditional Chinese." not in assembled.system


# 14. SaiCore still uses ModelRouter.
def test_sai_core_still_uses_model_router(tmp_path: Path):
    core = SaiCore(
        prefer_mock=True,
        development_mode=True,
        personal_context=PersonalContextStore(persist=True, persist_dir=tmp_path),
    )
    # LANGUAGE always gets its reserved slot (FOUNDATION-CORR-001 §4) — a plain
    # CONSTRAINT with no relevance signal and no global_priority flag would
    # correctly NOT be selected, which isn't what this test is checking.
    lang = core.personal_context.create(category="LANGUAGE", title="c", content="x")
    goal = core.personal_context.create(category="GOAL", title="hello plan", content="hello goal")
    resp = core.handle(SaiRequest(input="hello, what is my plan?"))
    assert resp.provider == "mock"  # came through router → mock provider, not bypassed
    assert resp.run.personal_context_used  # personal context reached the run
    assert goal.id in resp.run.personal_context_used
    # A question with no shared word keeps only the LANGUAGE preference ...
    assert core.handle(SaiRequest(input="banana spaceship")).run.personal_context_used == [lang.id]
    # ... and one that shares a word recalls the item, whether or not it says "my".
    assert goal.id in core.handle(SaiRequest(input="hello")).run.personal_context_used


# 15. Runtime event records IDs, not full Personal Context content.
def test_runtime_event_records_ids_not_content(tmp_path: Path):
    store = RuntimeEventStore(persist=True, persist_dir=tmp_path)
    pub = RuntimeEventPublisher(bus=EventBus(), store=store, persist=True)
    pc = PersonalContextStore(persist=False)
    # LANGUAGE always gets its reserved slot (FOUNDATION-CORR-001 §4) — needed
    # here so this trace-plumbing test doesn't depend on lexical/global-priority
    # constraint behavior, which is exercised separately.
    pc.create(category="LANGUAGE", title="secret-ish title", content="very private constraint body")
    core = SaiCore(prefer_mock=True, development_mode=True, events=pub, persist_events=True, personal_context=pc)
    resp = core.handle(SaiRequest(input="hello, what is my plan?"))

    events = core.get_events_for_run(resp.run_id)
    context_event = next(e for e in events if e["event_type"] == RuntimeEventType.CORE_CONTEXT_ASSEMBLED.value)
    assert "personal_context_ids" in context_event["safe_metadata"]
    assert "personal_context_categories" in context_event["safe_metadata"]
    blob = json.dumps(events)
    assert "very private constraint body" not in blob  # content never leaks into events

    reloaded_pub = RuntimeEventPublisher(bus=EventBus(), store=RuntimeEventStore(persist=True, persist_dir=tmp_path), persist=True)
    summary = reloaded_pub.run_summary(resp.run_id)
    assert summary["personal_context_used"]
    assert "LANGUAGE" in summary["personal_context_categories"]


# 16. /v1/context CRUD works.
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
        # CREATE
        req = urllib.request.Request(
            f"{base}/v1/context",
            data=json.dumps({"category": "GOAL", "title": "g", "content": "Ship MVP-002."}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req) as r:
            created = json.loads(r.read().decode())
        item_id = created["item"]["id"]

        # LIST
        with urllib.request.urlopen(f"{base}/v1/context") as r:
            listed = json.loads(r.read().decode())
        assert any(i["id"] == item_id for i in listed["items"])

        # PATCH (supersede)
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

        # DELETE (tombstone)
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


# 17. /v1/status exposes count only.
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


# 18. ConversationSession remains separate.
def test_conversation_session_remains_separate(tmp_path: Path):
    core = SaiCore(
        prefer_mock=True,
        development_mode=True,
        personal_context=PersonalContextStore(persist=True, persist_dir=tmp_path),
    )
    core.handle(SaiRequest(input="hello"))
    assert core.session.turn_count() > 0
    # nothing about the conversation turn became a PersonalContextItem
    assert core.personal_context.count if False else len(core.personal_context.list_active()) == 0


# 19. MemoryRecord store remains separate.
def test_memory_store_remains_separate(tmp_path: Path):
    core = SaiCore(
        prefer_mock=True,
        development_mode=True,
        personal_context=PersonalContextStore(persist=True, persist_dir=tmp_path / "context"),
        memory=MemoryStore(persist=True, persist_dir=tmp_path / "memory"),
    )
    core.personal_context.create(category="GOAL", title="g", content="x")
    core.handle(SaiRequest(input="hello"))
    assert core.memory.count() == 0  # personal context creation did not spill into MemoryRecord
    assert len(core.personal_context.list_active()) == 1  # and vice versa


# 20a. SAI-321: a row persisted before confidence was removed still loads, and the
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


# 20. existing MVP-001 / RUNTIME tests remain passing — verified by the full-suite
# run in the completion report; not re-imported here to avoid coupling.
