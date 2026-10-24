"""FOUNDATION-CORR-001 — regression tests for Work's independently reproduced
foundation contract failures across MVP-001/002/003.

Each test is named after the exact counterexample in the task spec.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from sai.core.event_bus import EventBus
from sai.errors import AmbiguousReferenceError, PersistenceError
from sai.knowledge.ingestion import IngestionRequest, run_ingestion
from sai.knowledge.models import KnowledgeScope, KnowledgeScopeKind
from sai.knowledge.workspace_store import WorkspaceKnowledgeStore, promote_bundle
from sai.runtime.context import ContextAssembler
from sai.runtime.core import SaiCore
from sai.runtime.history import load_runtime_history
from sai.runtime.knowledge_retriever import DEFAULT_CHAR_BUDGET, KnowledgeRetriever
from sai.runtime.memory import MemoryRecord, MemoryStore
from sai.runtime.personal_context import (
    DEFAULT_CHAR_BUDGET as PC_DEFAULT_CHAR_BUDGET,
    DEFAULT_WORKSPACE_ID,
    PersonalContextStore,
    select_relevant_context,
)
from sai.runtime.schema import SaiRequest
from sai.runtime.session import ConversationSession
from sai.runtime.stream import RuntimeEventPublisher, RuntimeEventStore
from sai.paths import get_sai_root

FIXTURE_TXT = get_sai_root() / "data" / "knowledge" / "fixtures" / "k003a_plain.txt"


def _block_directory(path: Path) -> None:
    """Sabotage a persist directory so future durable writes to it fail:
    remove it (if present) and put a plain file where a directory must be."""
    if path.exists():
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()
    path.write_text("not a directory", encoding="utf-8")


# =====================================================================
# PERSONAL CONTEXT
# =====================================================================


# 1. foreign workspace item not selected.
def test_foreign_workspace_item_not_selected(tmp_path: Path):
    store = PersonalContextStore(persist=True, persist_dir=tmp_path)
    store.create(category="GOAL", title="default goal", content="Complete Sai MVP.", workspace_id=DEFAULT_WORKSPACE_ID)
    store.create(category="GOAL", title="foreign goal", content="Complete Sai MVP.", workspace_id="workspace.foreign")

    default_active = store.list_active(workspace_id=DEFAULT_WORKSPACE_ID)
    assert len(default_active) == 1
    assert default_active[0].title == "default goal"

    # end-to-end: ContextAssembler must never see the foreign item either
    assembler = ContextAssembler(personal_context=store, workspace_id=DEFAULT_WORKSPACE_ID)
    assembled = assembler.assemble(SaiRequest(input="Complete Sai MVP goal"), ConversationSession())
    assert "foreign goal" not in assembled.prompt


# 2. INFERRED not injected as declared.
def test_inferred_not_injected_as_declared():
    declared = PersonalContextStore(persist=False).create(
        category="PREFERENCE", title="declared pref", content="incremental changes preferred"
    )
    inferred = PersonalContextStore(persist=False).create(
        category="PREFERENCE",
        title="inferred pref",
        content="incremental changes preferred",
        origin="INFERRED",
        provenance="future_inference_proposal",
    )
    assert inferred.origin == "INFERRED"  # schema still accepts it

    selected = select_relevant_context(
        [declared, inferred], request_text="I want incremental changes preferred"
    )
    titles = {i.title for i in selected}
    assert "declared pref" in titles
    assert "inferred pref" not in titles  # excluded by default

    # explicit opt-in still works (schema/proposal seam, never automatic)
    selected_with_inferred = select_relevant_context(
        [declared, inferred], request_text="I want incremental changes preferred", include_inferred=True
    )
    assert "inferred pref" in {i.title for i in selected_with_inferred}


# 3. 10,000-char item cannot exceed 1200 budget.
def test_huge_personal_context_item_cannot_exceed_budget():
    huge = PersonalContextStore(persist=False).create(
        category="LANGUAGE", title="Language", content="x" * 10_000
    )
    selected = select_relevant_context([huge], request_text="irrelevant query", char_budget=1200)
    assert selected
    total = sum(len(i.title) + len(i.content) for i in selected)
    assert total <= 1200
    assert "[truncated]" in selected[0].content


# 4. LANGUAGE survives many constraints.
def test_language_survives_many_constraints():
    store = PersonalContextStore(persist=False)
    store.create(category="LANGUAGE", title="Language", content="Prefer Traditional Chinese.")
    for i in range(8):
        store.create(category="CONSTRAINT", title=f"Constraint {i}", content=f"unrelated rule number {i}")

    selected = select_relevant_context(
        store.list_active(), request_text="a query sharing nothing with any constraint's wording"
    )
    assert any(i.category == "LANGUAGE" for i in selected)


# 5. unrelated constraint not selected automatically.
def test_unrelated_constraint_not_selected_automatically():
    store = PersonalContextStore(persist=False)
    store.create(category="CONSTRAINT", title="Unrelated", content="totally unrelated topic never mentioned")
    selected = select_relevant_context(
        store.list_active(), request_text="a query about something completely different"
    )
    assert selected == []

    # but an explicitly global-priority constraint IS included regardless
    store.create(
        category="CONSTRAINT",
        title="Global rule",
        content="totally unrelated topic never mentioned either",
        metadata={"global_priority": True},
    )
    selected2 = select_relevant_context(
        store.list_active(), request_text="a query about something completely different"
    )
    assert any(i.title == "Global rule" for i in selected2)
    assert all(i.title != "Unrelated" for i in selected2)


# =====================================================================
# KNOWLEDGE
# =====================================================================


def _promote_same_run_id_to_two_scopes(tmp_path: Path, run_id: str = "collide-run"):
    scope_a = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id="workspace.a")
    scope_b = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id="workspace.b")
    workspace_root = tmp_path / "workspace"

    run_ingestion(
        IngestionRequest(source_path=str(FIXTURE_TXT), requested_destination_scope=scope_a, run_id=run_id),
        staging_root=tmp_path / "staging_a",
    )
    promote_bundle(run_id, destination_scope=scope_a, staging_root=tmp_path / "staging_a", workspace_root=workspace_root)

    run_ingestion(
        IngestionRequest(source_path=str(FIXTURE_TXT), requested_destination_scope=scope_b, run_id=run_id),
        staging_root=tmp_path / "staging_b",
    )
    promote_bundle(run_id, destination_scope=scope_b, staging_root=tmp_path / "staging_b", workspace_root=workspace_root)

    return workspace_root, scope_a, scope_b


# 6. same source_id across two scopes does not cross-contaminate.
def test_same_source_id_across_scopes_does_not_contaminate(tmp_path: Path):
    workspace_root, scope_a, scope_b = _promote_same_run_id_to_two_scopes(tmp_path)
    store = WorkspaceKnowledgeStore(persist_dir=workspace_root)

    sources_a = store.list_sources(scope_id=scope_a.id)
    sources_b = store.list_sources(scope_id=scope_b.id)
    assert sources_a[0].id == sources_b[0].id  # same bare source_id, confirmed colliding

    segs_a = store.get_segments(sources_a[0].id, scope_id=scope_a.id)
    segs_b = store.get_segments(sources_b[0].id, scope_id=scope_b.id)
    assert segs_a and segs_b
    ids_a = {s.id for s in segs_a}
    # Retrieval for scope A must only ever see scope A's own segment objects —
    # a same-id lookup in scope B must not silently merge in scope A's rows.
    assert store.get_segments(sources_a[0].id, scope_id="workspace.nonexistent") == []
    assert ids_a == {s.id for s in segs_a}  # sanity: still internally consistent

    retriever = KnowledgeRetriever(store)
    text = FIXTURE_TXT.read_text(encoding="utf-8")
    word = text.split()[5]
    items_a = retriever.retrieve(request_text=word, workspace_id=scope_a.id)
    items_b = retriever.retrieve(request_text=word, workspace_id=scope_b.id)
    assert all(i.scope_id == scope_a.id for i in items_a)
    assert all(i.scope_id == scope_b.id for i in items_b)


# 7. same segment.0001 across bundles is unambiguous (explicit bare id rejected).
def test_same_object_id_across_bundles_is_unambiguous(tmp_path: Path):
    dest = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=DEFAULT_WORKSPACE_ID)
    staging = tmp_path / "staging"
    workspace = tmp_path / "workspace"
    for run_id in ("run-a", "run-b"):
        run_ingestion(
            IngestionRequest(source_path=str(FIXTURE_TXT), requested_destination_scope=dest, run_id=run_id),
            staging_root=staging,
        )
        promote_bundle(run_id, destination_scope=dest, staging_root=staging, workspace_root=workspace)

    store = WorkspaceKnowledgeStore(persist_dir=workspace)
    bundles = store.list_bundles(scope_id=DEFAULT_WORKSPACE_ID)
    assert len(bundles) == 2
    # both bundles restart segment numbering — segment.0001 exists in both
    ids_per_bundle = [
        {s.id for s in store.get_segments(b.sources[0].id, scope_id=DEFAULT_WORKSPACE_ID)} for b in bundles
    ]
    assert "segment.0001" in ids_per_bundle[0]
    assert "segment.0001" in ids_per_bundle[1]

    retriever = KnowledgeRetriever(store)
    # 8. bare ambiguous explicit ID fails / is rejected.
    with pytest.raises(AmbiguousReferenceError):
        retriever.retrieve(request_text="anything", explicit_ids=["segment.0001"])

    # scoped ref resolves unambiguously to exactly the requested bundle.
    target_bundle_id = bundles[0].id
    items = retriever.retrieve(
        request_text="completely unrelated banana spaceship",
        explicit_refs=[{"bundle_id": target_bundle_id, "object_id": "segment.0001"}],
    )
    assert any(i.object_id == "segment.0001" and i.bundle_id == target_bundle_id for i in items)
    assert all(i.bundle_id == target_bundle_id or i.object_id != "segment.0001" for i in items)


# 9. explicit selections still obey 1500 budget.
def test_explicit_selections_still_obey_budget(tmp_path: Path):
    dest = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=DEFAULT_WORKSPACE_ID)
    staging = tmp_path / "staging"
    workspace = tmp_path / "workspace"
    run_ingestion(
        IngestionRequest(source_path=str(FIXTURE_TXT), requested_destination_scope=dest, run_id="budget-run"),
        staging_root=staging,
    )
    promote_bundle("budget-run", destination_scope=dest, staging_root=staging, workspace_root=workspace)
    store = WorkspaceKnowledgeStore(persist_dir=workspace)
    bundle = store.list_bundles(scope_id=DEFAULT_WORKSPACE_ID)[0]
    segs = store.get_segments(bundle.sources[0].id, scope_id=DEFAULT_WORKSPACE_ID)

    retriever = KnowledgeRetriever(store)
    explicit_refs = [{"bundle_id": bundle.id, "object_id": s.id} for s in segs] * 3  # force many "huge" duplicates
    items = retriever.retrieve(
        request_text="irrelevant", explicit_refs=explicit_refs[:8], char_budget=1500
    )
    total = sum(len(i.title) + len(i.excerpt) for i in items)
    assert total <= 1500


# 10. runtime provenance contains scope-safe identity.
def test_runtime_provenance_is_scope_safe(tmp_path: Path):
    dest = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=DEFAULT_WORKSPACE_ID)
    staging = tmp_path / "staging"
    workspace = tmp_path / "workspace"
    run_ingestion(
        IngestionRequest(source_path=str(FIXTURE_TXT), requested_destination_scope=dest, run_id="prov-run"),
        staging_root=staging,
    )
    promote_bundle("prov-run", destination_scope=dest, staging_root=staging, workspace_root=workspace)
    core = SaiCore(prefer_mock=True, development_mode=True, knowledge=WorkspaceKnowledgeStore(persist_dir=workspace))
    text = FIXTURE_TXT.read_text(encoding="utf-8")
    word = text.split()[5]
    resp = core.handle(SaiRequest(input=f"what do my notes say about {word}"))  # RUNTIME-ANSWER-THEN-RELATE-001: 'my' makes it PERSONAL, so Knowledge is in context
    assert resp.run.knowledge_used
    ref = resp.run.knowledge_used[0]
    assert set(ref.keys()) == {"scope_id", "bundle_id", "object_id", "source_id"}
    assert ref["scope_id"] == DEFAULT_WORKSPACE_ID


# =====================================================================
# PERSISTENCE TRUTH
# =====================================================================


# 11. PersonalContext durable write failure surfaces failure.
def test_personal_context_write_failure_surfaces(tmp_path: Path):
    d = tmp_path / "ctx"
    store = PersonalContextStore(persist=True, persist_dir=d)  # succeeds — dir created
    _block_directory(d)
    with pytest.raises(PersistenceError):
        store.create(category="GOAL", title="x", content="y")


# 12. MemoryRecord durable write failure surfaces failure.
def test_memory_record_write_failure_surfaces(tmp_path: Path):
    d = tmp_path / "mem"
    store = MemoryStore(persist=True, persist_dir=d)
    _block_directory(d)
    with pytest.raises(PersistenceError):
        store.append(MemoryRecord(kind="CASE", title="x", content="y"))


# 13. runtime event persistence failure becomes observable (does not crash the run).
def test_runtime_event_persistence_failure_is_observable(tmp_path: Path):
    d = tmp_path / "events"
    store = RuntimeEventStore(persist=True, persist_dir=d)  # succeeds — dir created
    _block_directory(d)
    pub = RuntimeEventPublisher(bus=EventBus(), store=store, persist=True)
    core = SaiCore(prefer_mock=True, development_mode=True, events=pub, persist_events=True)

    resp = core.handle(SaiRequest(input="hello"))  # must not raise / must not crash the run
    assert resp.status in {"ok", "degraded"}

    stats = store.stats()
    assert stats["write_errors"] > 0
    assert stats["history_persistence_degraded"] is True
    # and it must not silently claim "persistent": true implies it actually worked —
    # persistent only ever meant "durability was requested"
    assert stats["persistent"] is True


# 14. duplicate event lines dedupe on reload.
def test_duplicate_event_lines_dedupe_on_reload(tmp_path: Path):
    store = RuntimeEventStore(persist=True, persist_dir=tmp_path)
    pub = RuntimeEventPublisher(bus=EventBus(), store=store, persist=True)
    core = SaiCore(prefer_mock=True, development_mode=True, events=pub, persist_events=True)
    resp = core.handle(SaiRequest(input="hello"))

    jsonl_file = next(tmp_path.glob("*.jsonl"))
    lines = jsonl_file.read_text(encoding="utf-8").splitlines()
    first_line = lines[0]
    with jsonl_file.open("a", encoding="utf-8") as f:
        f.write(first_line + "\n")  # duplicate an exact existing line

    events, stats = load_runtime_history(tmp_path)
    matching = [e for e in events if json.loads(first_line)["event_id"] == e.event_id]
    assert len(matching) == 1  # one logical event after reload
    assert stats["duplicate_events"] >= 1


# =====================================================================
# CROSS-LANGUAGE BRIDGE
# =====================================================================


# 15. Chinese GOAL/CONSTRAINT/PROJECT request selects relevant saved items.
def test_chinese_category_hints_select_relevant_items():
    store = PersonalContextStore(persist=False)
    store.create(category="GOAL", title="Goal", content="Complete Sai MVP.")
    store.create(category="CONSTRAINT", title="Constraint", content="Do not redesign UI unless explicitly requested.")
    store.create(category="PROJECT", title="Project", content="Sai is the active project.")
    store.create(category="VALUE", title="Unrelated value", content="Something never referenced.")

    selected = select_relevant_context(
        store.list_active(), request_text="根據我目前的目標、限制與專案，我現在最應該先做什麼？"
    )
    titles = {i.title for i in selected}
    assert "Goal" in titles
    assert "Constraint" in titles
    assert "Project" in titles
    assert "Unrelated value" not in titles


# 16. Chinese project-knowledge query retrieves active relevant knowledge.
def test_chinese_knowledge_seeking_query_retrieves_active_knowledge(tmp_path: Path):
    dest = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=DEFAULT_WORKSPACE_ID)
    staging = tmp_path / "staging"
    workspace = tmp_path / "workspace"
    run_ingestion(
        IngestionRequest(source_path=str(FIXTURE_TXT), requested_destination_scope=dest, run_id="zh-run"),
        staging_root=staging,
    )
    promote_bundle("zh-run", destination_scope=dest, staging_root=staging, workspace_root=workspace)
    store = WorkspaceKnowledgeStore(persist_dir=workspace)
    retriever = KnowledgeRetriever(store)

    # No lexical overlap at all between this Chinese query and the English
    # fixture text — only the generic "knowledge-seeking" bridge can surface
    # anything here.
    items = retriever.retrieve(request_text="根據我目前的專案知識，我現在最應該先做什麼？")
    assert items


# =====================================================================
# RUNTIME
# =====================================================================


# 17. Personal Context + Knowledge coexist after fixes.
def test_personal_context_and_knowledge_coexist_after_fixes(tmp_path: Path):
    dest = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=DEFAULT_WORKSPACE_ID)
    staging = tmp_path / "staging"
    workspace = tmp_path / "workspace"
    run_ingestion(
        IngestionRequest(source_path=str(FIXTURE_TXT), requested_destination_scope=dest, run_id="combo-run"),
        staging_root=staging,
    )
    promote_bundle("combo-run", destination_scope=dest, staging_root=staging, workspace_root=workspace)

    pc = PersonalContextStore(persist=True, persist_dir=tmp_path / "context")
    pc.create(category="LANGUAGE", title="Language", content="Prefer Traditional Chinese.")

    core = SaiCore(
        prefer_mock=True,
        development_mode=True,
        personal_context=pc,
        knowledge=WorkspaceKnowledgeStore(persist_dir=workspace),
    )
    text = FIXTURE_TXT.read_text(encoding="utf-8")
    word = text.split()[5]
    resp = core.handle(SaiRequest(input=f"regarding {word}, what should I do?"))
    assert resp.run.personal_context_used
    assert resp.run.knowledge_used


# 18. run summary survives restart with scoped refs.
def test_run_summary_survives_restart_with_scoped_refs(tmp_path: Path):
    dest = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=DEFAULT_WORKSPACE_ID)
    staging = tmp_path / "staging"
    workspace = tmp_path / "workspace"
    run_ingestion(
        IngestionRequest(source_path=str(FIXTURE_TXT), requested_destination_scope=dest, run_id="restart-run"),
        staging_root=staging,
    )
    promote_bundle("restart-run", destination_scope=dest, staging_root=staging, workspace_root=workspace)

    events_dir = tmp_path / "events"
    store = RuntimeEventStore(persist=True, persist_dir=events_dir)
    pub = RuntimeEventPublisher(bus=EventBus(), store=store, persist=True)
    core = SaiCore(
        prefer_mock=True,
        development_mode=True,
        events=pub,
        persist_events=True,
        knowledge=WorkspaceKnowledgeStore(persist_dir=workspace),
    )
    text = FIXTURE_TXT.read_text(encoding="utf-8")
    word = text.split()[5]
    resp = core.handle(SaiRequest(input=f"what do my notes say about {word}"))  # RUNTIME-ANSWER-THEN-RELATE-001: 'my' makes it PERSONAL, so Knowledge is in context

    # --- simulate restart: fresh object graph, same disk dirs ---
    reloaded_pub = RuntimeEventPublisher(
        bus=EventBus(), store=RuntimeEventStore(persist=True, persist_dir=events_dir), persist=True
    )
    summary = reloaded_pub.run_summary(resp.run_id)
    assert summary["knowledge_used"]
    ref = summary["knowledge_used"][0]
    assert set(ref.keys()) == {"scope_id", "bundle_id", "object_id", "source_id"}
    assert ref["scope_id"] == DEFAULT_WORKSPACE_ID
    assert summary["final_status"] in {"ok", "degraded"}


# 19. existing MVP-001/002/003 tests still pass — verified by the full-suite
# run in the completion report; not re-imported here to avoid coupling.
