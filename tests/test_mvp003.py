"""MVP-003 — Workspace Knowledge -> Runtime Retrieval with Provenance.

Restart is simulated the same way MVP-001/002 do: drop the object graph,
construct a fresh WorkspaceKnowledgeStore pointed at the same directory.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from sai.core.event_bus import EventBus
from sai.knowledge.ingestion import IngestionError, IngestionRequest, run_ingestion
from sai.knowledge.ingestion.intake import IngestionIntakeError
from sai.knowledge.models import KnowledgeScope, KnowledgeScopeKind
from sai.knowledge.workspace_store import (
    WorkspaceKnowledgeError,
    WorkspaceKnowledgeStore,
    promote_bundle,
)
from sai.runtime.context import ContextAssembler
from sai.runtime.core import SaiCore
from sai.runtime.events import RuntimeEventType
from sai.runtime.knowledge_retriever import KnowledgeRetriever
from sai.runtime.memory import MemoryStore
from sai.runtime.personal_context import DEFAULT_WORKSPACE_ID, PersonalContextStore
from sai.runtime.schema import SaiRequest
from sai.runtime.session import ConversationSession
from sai.runtime.stream import RuntimeEventPublisher, RuntimeEventStore
from sai.paths import get_sai_root

FIXTURE_TXT = get_sai_root() / "data" / "knowledge" / "fixtures" / "k003a_plain.txt"
FIXTURE_MD = get_sai_root() / "data" / "knowledge" / "fixtures" / "k003a_flash_sale_notes.md"
DEST = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=DEFAULT_WORKSPACE_ID)


def _ingest_and_promote(tmp_path: Path, source=FIXTURE_TXT, run_id="mvp003-run", **kwargs):
    staging = tmp_path / "staging"
    workspace = tmp_path / "workspace"
    req = IngestionRequest(source_path=str(source), requested_destination_scope=DEST, run_id=run_id, **kwargs)
    run = run_ingestion(req, staging_root=staging)
    bundle = promote_bundle(run_id, destination_scope=DEST, staging_root=staging, workspace_root=workspace)
    return run, bundle, staging, workspace


# 1/2. existing .txt/.md ingestion still works (also covered by
# tests/knowledge/test_knowledge_ingestion.py — re-asserted here as the MVP-003 baseline).
def test_txt_ingestion_still_works(tmp_path: Path):
    run = run_ingestion(
        IngestionRequest(source_path=str(FIXTURE_TXT), requested_destination_scope=DEST, run_id="chk-txt"),
        staging_root=tmp_path,
    )
    assert run.status.value == "STAGED"


def test_md_ingestion_still_works(tmp_path: Path):
    run = run_ingestion(
        IngestionRequest(source_path=str(FIXTURE_MD), requested_destination_scope=DEST, run_id="chk-md"),
        staging_root=tmp_path,
    )
    assert run.status.value == "STAGED"


# 3. invalid extension rejected.
def test_invalid_extension_rejected(tmp_path: Path):
    bad = tmp_path / "doc.docx"
    bad.write_text("not really a docx", encoding="utf-8")
    with pytest.raises(IngestionError):
        run_ingestion(
            IngestionRequest(source_path=str(bad), requested_destination_scope=DEST, run_id="chk-bad-ext"),
            staging_root=tmp_path,
        )


# 4. STAGING not automatically runtime-retrievable.
def test_staging_not_automatically_retrievable(tmp_path: Path):
    run_ingestion(
        IngestionRequest(source_path=str(FIXTURE_TXT), requested_destination_scope=DEST, run_id="staged-only"),
        staging_root=tmp_path / "staging",
    )
    # never promoted — workspace store must see nothing
    store = WorkspaceKnowledgeStore(persist_dir=tmp_path / "workspace")
    assert store.list_sources() == []
    retriever = KnowledgeRetriever(store)
    assert retriever.retrieve(request_text="anything") == []


# 5. explicit activation/promotion works.
def test_explicit_promotion_works(tmp_path: Path):
    run, bundle, _, _ = _ingest_and_promote(tmp_path)
    assert bundle.scope.kind == KnowledgeScopeKind.WORKSPACE
    assert bundle.sources[0].id == run.source.knowledge_source_id  # original Source identity retained
    assert bundle.sources[0].metadata.get("ingestion_run_id") == run.run_id  # provenance preserved


def test_promotion_rejects_staging_destination(tmp_path: Path):
    with pytest.raises(WorkspaceKnowledgeError):
        promote_bundle(
            "whatever",
            destination_scope=KnowledgeScope(kind=KnowledgeScopeKind.STAGING, id="staging.x"),
        )


# 6. activated workspace knowledge persists (in-process reload).
def test_activated_knowledge_persists_in_process(tmp_path: Path):
    _, bundle, _, workspace = _ingest_and_promote(tmp_path)
    reloaded = WorkspaceKnowledgeStore(persist_dir=workspace)
    assert reloaded.list_sources()
    assert reloaded.get_segments(bundle.sources[0].id, scope_id=DEFAULT_WORKSPACE_ID)


# 7. lexical retriever returns relevant item.
def test_retriever_returns_relevant_item(tmp_path: Path):
    _, _, _, workspace = _ingest_and_promote(tmp_path)
    store = WorkspaceKnowledgeStore(persist_dir=workspace)
    retriever = KnowledgeRetriever(store)
    text = FIXTURE_TXT.read_text(encoding="utf-8")
    a_real_word = text.split()[5]
    items = retriever.retrieve(request_text=a_real_word)
    assert items


# 8. irrelevant item excluded or ranked lower.
def test_irrelevant_query_returns_nothing_or_low_score(tmp_path: Path):
    _, _, _, workspace = _ingest_and_promote(tmp_path)
    store = WorkspaceKnowledgeStore(persist_dir=workspace)
    retriever = KnowledgeRetriever(store)
    items = retriever.retrieve(request_text="xylophone quokka marmalade zeppelin")
    assert items == []


# 9. retrieval obeys workspace scope.
def test_retrieval_obeys_workspace_scope(tmp_path: Path):
    other_scope = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id="workspace.other")
    staging = tmp_path / "staging"
    workspace = tmp_path / "workspace"
    req = IngestionRequest(source_path=str(FIXTURE_TXT), requested_destination_scope=other_scope, run_id="scope-run")
    run_ingestion(req, staging_root=staging)
    promote_bundle("scope-run", destination_scope=other_scope, staging_root=staging, workspace_root=workspace)

    store = WorkspaceKnowledgeStore(persist_dir=workspace)
    text = FIXTURE_TXT.read_text(encoding="utf-8")
    word = text.split()[5]
    retriever = KnowledgeRetriever(store)
    assert retriever.retrieve(request_text=word, workspace_id=DEFAULT_WORKSPACE_ID) == []
    assert retriever.retrieve(request_text=word, workspace_id="workspace.other") != []


# 10. retrieval obeys item/char budget.
def test_retrieval_obeys_bounds(tmp_path: Path):
    _, _, _, workspace = _ingest_and_promote(tmp_path)
    store = WorkspaceKnowledgeStore(persist_dir=workspace)
    retriever = KnowledgeRetriever(store)
    text = FIXTURE_TXT.read_text(encoding="utf-8")
    items = retriever.retrieve(request_text=text, max_objects=1)
    assert len(items) <= 1
    items2 = retriever.retrieve(request_text=text, char_budget=20)
    total = sum(len(i.title) + len(i.excerpt) for i in items2)
    # FOUNDATION-CORR-001 §8: hard budget — truncation applies even to the
    # first item now, so total payload never exceeds the configured budget.
    assert total <= 20


# 11. explicit selection gets priority.
def test_explicit_selection_gets_priority(tmp_path: Path):
    _, bundle, _, workspace = _ingest_and_promote(tmp_path)
    store = WorkspaceKnowledgeStore(persist_dir=workspace)
    segs = store.get_segments(bundle.sources[0].id, scope_id=DEFAULT_WORKSPACE_ID)
    assert segs
    target = segs[-1]  # pick a segment unlikely to score highly on its own
    retriever = KnowledgeRetriever(store)
    items = retriever.retrieve(request_text="completely unrelated banana spaceship", explicit_ids=[target.id])
    assert any(i.object_id == target.id for i in items)


# 12. ContextAssembler includes Knowledge separately from Personal Context.
def test_context_assembler_separates_knowledge_and_personal_context(tmp_path: Path):
    _, _, _, workspace = _ingest_and_promote(tmp_path)
    store = WorkspaceKnowledgeStore(persist_dir=workspace)
    retriever = KnowledgeRetriever(store)
    pc = PersonalContextStore(persist=True, persist_dir=tmp_path / "context")
    pc.create(category="LANGUAGE", title="Language", content="Prefer Traditional Chinese.")

    assembler = ContextAssembler(personal_context=pc, knowledge_retriever=retriever)
    text = FIXTURE_TXT.read_text(encoding="utf-8")
    word = text.split()[5]
    assembled = assembler.assemble(SaiRequest(input=f"tell me about {word}"), ConversationSession())

    assert assembled.personal_context_ids  # personal context present
    assert assembled.knowledge_used  # knowledge present
    assert "Workspace Knowledge" in assembled.prompt
    assert "Declared Workspace context" in assembled.prompt
    # two distinct blocks, not merged into one
    kn_idx = assembled.prompt.index("Workspace Knowledge")
    pc_idx = assembled.prompt.index("Declared Workspace context")
    assert kn_idx != pc_idx


# 13. SaiCore still calls ModelRouter.
def test_sai_core_still_uses_model_router(tmp_path: Path):
    _, _, _, workspace = _ingest_and_promote(tmp_path)
    core = SaiCore(prefer_mock=True, development_mode=True, knowledge=WorkspaceKnowledgeStore(persist_dir=workspace))
    text = FIXTURE_TXT.read_text(encoding="utf-8")
    word = text.split()[5]
    resp = core.handle(SaiRequest(input=f"what do my notes say about {word}"))  # RUNTIME-ANSWER-THEN-RELATE-001: 'my' makes it PERSONAL, so Knowledge is in context
    assert resp.provider == "mock"
    assert resp.run.knowledge_used
    # A WORLD question answers without Knowledge; the item waits in the Librarian's catalogue.
    world = core.handle(SaiRequest(input=f"what do you know about {word}"))
    assert world.run.knowledge_used == [] and world.metadata["relate"]["question_type"] == "WORLD"
    assert world.metadata["relate"]["k"] >= 1


# 14. RuntimeEvent stores IDs, not full content.
def test_runtime_event_stores_ids_not_content(tmp_path: Path):
    _, _, _, workspace = _ingest_and_promote(tmp_path)
    store = RuntimeEventStore(persist=True, persist_dir=tmp_path / "events")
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
    resp = core.handle(SaiRequest(input=f"what do you know about {word}"))
    events = core.get_events_for_run(resp.run_id)
    context_event = next(e for e in events if e["event_type"] == RuntimeEventType.CORE_CONTEXT_ASSEMBLED.value)
    assert "knowledge_used" in context_event["safe_metadata"]
    assert "knowledge_sources_used" in context_event["safe_metadata"]
    blob = json.dumps(events)
    assert text not in blob  # full document body never enters the event stream


# 15. run_summary exposes knowledge IDs/source IDs.
def test_run_summary_exposes_knowledge_ids(tmp_path: Path):
    _, _, _, workspace = _ingest_and_promote(tmp_path)
    core = SaiCore(prefer_mock=True, development_mode=True, knowledge=WorkspaceKnowledgeStore(persist_dir=workspace))
    text = FIXTURE_TXT.read_text(encoding="utf-8")
    word = text.split()[5]
    resp = core.handle(SaiRequest(input=f"what do my notes say about {word}"))  # RUNTIME-ANSWER-THEN-RELATE-001: 'my' makes it PERSONAL, so Knowledge is in context
    summary = core.run_summary(resp.run_id)
    assert summary["knowledge_used"]
    assert summary["knowledge_sources_used"]
    assert "SOURCE" in summary["knowledge_types_used"]


# 16. response metadata exposes safe knowledge basis.
def test_response_metadata_exposes_knowledge_basis(tmp_path: Path):
    _, _, _, workspace = _ingest_and_promote(tmp_path)
    core = SaiCore(prefer_mock=True, development_mode=True, knowledge=WorkspaceKnowledgeStore(persist_dir=workspace))
    text = FIXTURE_TXT.read_text(encoding="utf-8")
    word = text.split()[5]
    resp = core.handle(SaiRequest(input=f"what do my notes say about {word}"))  # RUNTIME-ANSWER-THEN-RELATE-001: 'my' makes it PERSONAL, so Knowledge is in context
    basis = resp.metadata["knowledge_basis"]
    assert basis
    required = {"object_id", "source_id", "type", "title"}
    assert required <= set(basis[0].keys())
    # RUNTIME-CHAT-001: cite_id/display_id/excerpt are presentation overlays
    # on the same basis — never a second provenance store.
    assert "cite_id" in basis[0]
    assert basis[0]["cite_id"].startswith("S")


# 17. search/import/activation API or equivalent works.
def test_http_knowledge_import_activate_search(tmp_path: Path):
    from http.server import ThreadingHTTPServer
    from threading import Thread
    import time
    import urllib.request

    import sai.runtime.server as srv

    srv._CORE = SaiCore(
        prefer_mock=True,
        development_mode=True,
        knowledge=WorkspaceKnowledgeStore(persist_dir=tmp_path / "workspace"),
        memory=MemoryStore(persist=True, persist_dir=tmp_path / "memory"),
        personal_context=PersonalContextStore(persist=True, persist_dir=tmp_path / "context"),
    )
    httpd = ThreadingHTTPServer(("127.0.0.1", 8806), srv.SaiRuntimeHandler)
    Thread(target=httpd.serve_forever, daemon=True).start()
    time.sleep(0.15)
    # unique per test run — server.py's import handler uses the real shared staging
    # dir (data/knowledge/staging/), by design, so a fixed or test-name-derived id
    # (tmp_path.name is deterministic, not random) would collide with a leftover
    # directory from a previous pytest invocation instead of exercising fresh behavior.
    from uuid import uuid4

    run_id = f"http-run-{uuid4().hex[:12]}"
    try:
        # RUNTIME-CHAT-003A: an HTTP client can no longer name a local file
        # for Sai to read — the import endpoint refuses a source_path outright.
        import urllib.error

        import_req = urllib.request.Request(
            "http://127.0.0.1:8806/v1/knowledge/import",
            data=json.dumps({"source_path": str(FIXTURE_TXT), "run_id": run_id}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as refused:
            urllib.request.urlopen(import_req)
        assert refused.value.code == 403
        assert json.loads(refused.value.read().decode())["error"] == "local_path_import_not_allowed"

        # Staging stays a trusted local operation (what the CLI does); the
        # rest of the lifecycle — activate, search — is still HTTP.
        imported = run_ingestion(
            IngestionRequest(
                source_path=str(FIXTURE_TXT),
                run_id=run_id,
                requested_destination_scope=KnowledgeScope(
                    kind=KnowledgeScopeKind.WORKSPACE, id=DEFAULT_WORKSPACE_ID
                ),
            )
        )
        assert imported.status.value == "STAGED"

        with urllib.request.urlopen("http://127.0.0.1:8806/v1/knowledge") as r:
            before_activate = json.loads(r.read().decode())
        assert before_activate["count"] == 0  # staged only, not yet active

        activate_req = urllib.request.Request(
            f"http://127.0.0.1:8806/v1/knowledge/{run_id}/activate",
            data=b"{}",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(activate_req) as r:
            activated = json.loads(r.read().decode())
        assert activated["ok"] is True
        assert activated["sources"]

        with urllib.request.urlopen("http://127.0.0.1:8806/v1/knowledge") as r:
            after_activate = json.loads(r.read().decode())
        assert after_activate["count"] == 1

        text = FIXTURE_TXT.read_text(encoding="utf-8")
        word = text.split()[5]
        with urllib.request.urlopen(f"http://127.0.0.1:8806/v1/knowledge/search?q={word}") as r:
            searched = json.loads(r.read().decode())
        assert searched["count"] >= 1
    finally:
        httpd.shutdown()
        # this test unavoidably writes into the real shared staging dir (server.py's
        # import handler has no override seam, by design) — clean up after ourselves.
        import shutil

        shutil.rmtree(get_sai_root() / "data" / "knowledge" / "staging" / run_id, ignore_errors=True)


# 18. malformed persisted knowledge does not crash startup.
def test_malformed_bundle_file_does_not_crash_startup(tmp_path: Path):
    _, _, _, workspace = _ingest_and_promote(tmp_path)
    scope_dir = workspace / DEFAULT_WORKSPACE_ID
    (scope_dir / "broken.yaml").write_text("{ this is not: valid: yaml: [", encoding="utf-8")

    reloaded = WorkspaceKnowledgeStore(persist_dir=workspace)  # must not raise
    assert reloaded.stats()["skipped_files"] >= 1
    assert reloaded.stats()["bundles_loaded"] >= 1  # the good bundle still loaded


# 19. restart restores workspace knowledge.
def test_restart_restores_workspace_knowledge(tmp_path: Path):
    _, bundle, _, workspace = _ingest_and_promote(tmp_path)
    # --- simulate restart: fresh store, same dir ---
    reloaded = WorkspaceKnowledgeStore(persist_dir=workspace)
    assert reloaded.get_segments(bundle.sources[0].id, scope_id=DEFAULT_WORKSPACE_ID)
    retriever = KnowledgeRetriever(reloaded)
    text = FIXTURE_TXT.read_text(encoding="utf-8")
    word = text.split()[5]
    assert retriever.retrieve(request_text=word)


# 20. Personal Context + Knowledge coexist in same run.
def test_personal_context_and_knowledge_coexist(tmp_path: Path):
    _, _, _, workspace = _ingest_and_promote(tmp_path, source=FIXTURE_MD, run_id="combo-run")
    pc = PersonalContextStore(persist=True, persist_dir=tmp_path / "context")
    # LANGUAGE is always-relevant regardless of query wording (sai.runtime.personal_context) —
    # a GOAL/PROJECT item would depend on lexical overlap with whatever word the test happens
    # to pick from the markdown fixture, which is not what this test is trying to prove.
    pc.create(category="LANGUAGE", title="Language preference", content="Prefer Traditional Chinese.")

    core = SaiCore(
        prefer_mock=True,
        development_mode=True,
        personal_context=pc,
        knowledge=WorkspaceKnowledgeStore(persist_dir=workspace),
    )
    text = FIXTURE_MD.read_text(encoding="utf-8")
    word = [w for w in text.split() if len(w) > 4][0]
    resp = core.handle(SaiRequest(input=f"regarding {word}, what should I do next?"))
    assert resp.run.personal_context_used  # GOAL is always likely selected... but assert independently below
    assert resp.run.knowledge_used
    # independent trace fields — neither overwrote the other
    assert resp.run.personal_context_used != resp.run.knowledge_used


# 21. MemoryRecord store remains untouched.
def test_memory_store_remains_untouched(tmp_path: Path):
    _, _, _, workspace = _ingest_and_promote(tmp_path)
    memory = MemoryStore(persist=True, persist_dir=tmp_path / "memory")
    core = SaiCore(
        prefer_mock=True,
        development_mode=True,
        memory=memory,
        knowledge=WorkspaceKnowledgeStore(persist_dir=workspace),
    )
    text = FIXTURE_TXT.read_text(encoding="utf-8")
    word = text.split()[5]
    core.handle(SaiRequest(input=f"what do you know about {word}"))
    assert memory.count() == 0  # knowledge retrieval never spilled into MemoryRecord


# 22/23. existing MVP-001/002 tests + full suite — verified via the full-suite run
# in the completion report; not re-imported here to avoid coupling.
