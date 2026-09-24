"""AUDIT-CORR-001 — permanent regression tests for the P1 contract violations.

Each test names the contract it protects. They were written to FAIL against
the pre-fix code: every one reproduces the audit's counterexample first.

Everything here runs against temp directories and fake transports — no test
in this file may touch real Sai user data or call a paid provider.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

import pytest

from sai.core.event_bus import EventBus
from sai.errors import PersistenceError
from sai.jsonl_store import read_jsonl_safe
from sai.knowledge.ingestion import IngestionRequest, run_ingestion
from sai.knowledge.models import KnowledgeScope, KnowledgeScopeKind
from sai.knowledge.workspace_store import (
    WorkspaceKnowledgeError,
    safe_scope_dir,
    WorkspaceKnowledgeStore,
    promote_bundle,
)
from sai.models.routing import ModelRouter
from sai.paths import get_sai_root
from sai.runtime.conversation import ConversationStore
from sai.runtime.core import SaiCore
from sai.runtime.integrity import RunIntegrityStore
from sai.runtime.knowledge_retriever import KnowledgeRetriever
from sai.runtime.memory import MemoryRecord, MemoryRecordKind, MemoryStore
from sai.runtime.outcome import OutcomeStore
from sai.runtime.personal_context import DEFAULT_WORKSPACE_ID
from sai.runtime.proposal import ProposalStore
from sai.runtime.review import SelfReviewStore
from sai.runtime.schema import SaiRequest
from sai.runtime.stream import RuntimeEventPublisher, RuntimeEventStore

FIXTURE_TXT = get_sai_root() / "data" / "knowledge" / "fixtures" / "k003a_plain.txt"


def _dirs(tmp_path: Path) -> dict:
    return {
        "events": tmp_path / "events",
        "integrity": tmp_path / "integrity",
        "memory": tmp_path / "memory",
        "outcomes": tmp_path / "outcomes",
        "reviews": tmp_path / "reviews",
        "proposals": tmp_path / "proposals",
        "conversations": tmp_path / "conversations",
        # TEST-ISOLATION-001: Knowledge and attachments were left to their
        # defaults, and the Knowledge default is the real workspace directory.
        "knowledge": tmp_path / "knowledge-workspace",
        "attachments": tmp_path / "attachments",
    }


def _build_core(
    dirs: dict,
    *,
    workspace_id: str = DEFAULT_WORKSPACE_ID,
    persist_events: bool = True,
    shared: Optional[dict] = None,
) -> SaiCore:
    """A Core wired entirely to temp directories.

    `shared` lets two workspaces deliberately point at the same stores, which
    is what makes cross-workspace ownership testable at all (F03).
    """
    if shared is None:
        store = RuntimeEventStore(persist=persist_events, persist_dir=dirs["events"])
        integrity = RunIntegrityStore(persist=persist_events, persist_dir=dirs["integrity"])
        pub = RuntimeEventPublisher(
            bus=EventBus(), store=store, persist=persist_events, integrity_store=integrity
        )
        shared = {
            "events": pub,
            "memory": MemoryStore(persist=True, persist_dir=dirs["memory"]),
            "outcomes": OutcomeStore(persist=True, persist_dir=dirs["outcomes"]),
            "reviews": SelfReviewStore(persist=True, persist_dir=dirs["reviews"]),
            "proposals": ProposalStore(persist=True, persist_dir=dirs["proposals"]),
            "conversations": ConversationStore(persist=True, persist_dir=dirs["conversations"]),
        }
    if "knowledge" not in shared:
        from sai.attachments import AttachmentService
        from sai.knowledge.workspace_store import WorkspaceKnowledgeStore

        shared["knowledge"] = WorkspaceKnowledgeStore(persist_dir=dirs["knowledge"])
        shared["attachments"] = AttachmentService(root=dirs["attachments"])
    return SaiCore(
        prefer_mock=True,
        development_mode=True,
        events=shared["events"],
        persist_events=persist_events,
        memory=shared["memory"],
        persist_memory=True,
        outcomes=shared["outcomes"],
        persist_outcomes=True,
        reviews=shared["reviews"],
        persist_reviews=True,
        proposals=shared["proposals"],
        persist_proposals=True,
        conversations=shared["conversations"],
        persist_conversations=True,
        knowledge=shared["knowledge"],
        attachments=shared["attachments"],
        workspace_id=workspace_id,
    ), shared


# =====================================================================
# F01 — a request may only mutate the session of the thread it started in
# =====================================================================


def test_f01_late_completion_cannot_contaminate_another_thread(tmp_path: Path) -> None:
    """Contract: model context is owned by a thread.

    Counterexample: while thread A's request is in flight the user opens
    thread B. A completes and appends its turns into whatever session is now
    active, so B's next prompt carries A's content.
    """
    core, _ = _build_core(_dirs(tmp_path))

    _, thread_a = core.chat(SaiRequest(input="ALPHA-SECRET topic about alpha"))
    _, thread_b = core.chat(SaiRequest(input="BETA topic about beta"))

    # Reproduce the interleaving precisely: the user opens B while A's model
    # call is still in flight, i.e. before handle() appends A's turns to the
    # session. Switching at the router is the real seam.
    original_generate = core.router.generate_request

    def generate_switching_threads(*args, **kwargs):
        response = original_generate(*args, **kwargs)
        core.open_thread(thread_b["id"])  # user opens B mid-request
        return response

    core.router.generate_request = generate_switching_threads  # type: ignore[method-assign]
    try:
        core.chat(SaiRequest(input="ALPHA follow-up still about alpha"), thread_id=thread_a["id"])
    finally:
        core.router.generate_request = original_generate  # type: ignore[method-assign]

    # Inspect the session exactly as it now stands — this is the context a
    # next message in B would be sent with. Re-opening B here would rebuild
    # the session from B's transcript and hide the contamination.
    assert core.active_thread_id == thread_b["id"], "the user is now in B"
    context_text = " ".join(t.text for t in core.session.recent(limit=50))
    assert "ALPHA-SECRET" not in context_text
    assert "ALPHA follow-up" not in context_text

    # ...and A's turns must still belong to A's transcript.
    a_messages = core.list_thread_messages(thread_a["id"]) or []
    assert any("ALPHA follow-up" in m["content"] for m in a_messages)
    b_messages = core.list_thread_messages(thread_b["id"]) or []
    assert all("ALPHA" not in m["content"] for m in b_messages)


# =====================================================================
# F02 — Pattern evidence must be independent
# =====================================================================


def test_f02_duplicate_outcome_for_one_run_cannot_create_a_pattern(tmp_path: Path) -> None:
    """Contract: N CASEs from ONE run is one piece of evidence, not N.

    Counterexample: submitting the same Outcome twice produced two CASEs,
    crossing PATTERN_MIN_EVIDENCE from a single source run.
    """
    core, _ = _build_core(_dirs(tmp_path))
    response = core.handle(SaiRequest(input="do the same task"))
    run_id = response.run_id

    core.record_outcome(run_id, outcome_type="SUCCESS", feedback="worked well")
    core.record_outcome(run_id, outcome_type="SUCCESS", feedback="worked well")

    patterns = core.memory.list_by_kind(
        MemoryRecordKind.PATTERN.value, workspace_id=core.workspace_id, limit=100
    )
    assert patterns == [], "one run must never be enough evidence for a Pattern"

    cases = core.memory.list_by_kind(
        MemoryRecordKind.CASE.value, workspace_id=core.workspace_id, limit=100
    )
    distinct_runs = {rid for c in cases for rid in (c.source_run_ids or [])}
    assert distinct_runs == {run_id}


def test_f02_two_distinct_runs_still_produce_a_pattern_candidate(tmp_path: Path) -> None:
    """The fix must not break real learning: genuinely independent runs still
    cross the threshold."""
    core, _ = _build_core(_dirs(tmp_path))
    for _ in range(2):
        response = core.handle(SaiRequest(input="summarise the quarterly report"))
        core.record_outcome(response.run_id, outcome_type="SUCCESS", feedback="useful summary")

    patterns = core.memory.list_by_kind(
        MemoryRecordKind.PATTERN.value, workspace_id=core.workspace_id, limit=100
    )
    assert len(patterns) == 1
    assert len({rid for rid in (patterns[0].source_run_ids or [])}) >= 2


# =====================================================================
# F03 — cross-store references must be ownership-checked
# =====================================================================


def test_f03_workspace_b_cannot_record_an_outcome_for_workspace_a_run(tmp_path: Path) -> None:
    """Contract: an id existing globally is not proof of ownership."""
    dirs = _dirs(tmp_path)
    core_a, shared = _build_core(dirs, workspace_id="workspace.a")
    core_b, _ = _build_core(dirs, workspace_id="workspace.b", shared=shared)

    response = core_a.handle(SaiRequest(input="workspace A private task"))

    with pytest.raises((KeyError, PermissionError, ValueError)):
        core_b.record_outcome(response.run_id, outcome_type="SUCCESS", feedback="stolen")

    # A's own workspace still works.
    assert core_a.record_outcome(response.run_id, outcome_type="SUCCESS")["outcome"]


def test_f03_workspace_b_cannot_self_review_a_foreign_outcome(tmp_path: Path) -> None:
    dirs = _dirs(tmp_path)
    core_a, shared = _build_core(dirs, workspace_id="workspace.a")
    core_b, _ = _build_core(dirs, workspace_id="workspace.b", shared=shared)

    response = core_a.handle(SaiRequest(input="workspace A private task"))
    outcome = core_a.record_outcome(response.run_id, outcome_type="FAILURE", feedback="bad")
    outcome_id = outcome["outcome"]["id"]

    with pytest.raises((KeyError, PermissionError, ValueError)):
        core_b.run_self_review(outcome_ids=[outcome_id])


def test_f03_workspace_b_cannot_mutate_a_foreign_memory_record(tmp_path: Path) -> None:
    dirs = _dirs(tmp_path)
    core_a, shared = _build_core(dirs, workspace_id="workspace.a")
    core_b, _ = _build_core(dirs, workspace_id="workspace.b", shared=shared)

    record = core_a.memory.append(
        MemoryRecord(
            kind=MemoryRecordKind.PATTERN.value,
            workspace_id="workspace.a",
            title="A pattern",
            content="belongs to A",
            status="CANDIDATE",
        )
    )
    with pytest.raises((KeyError, PermissionError, ValueError)):
        core_b.confirm_memory(record.id, "CONFIRMED")

    assert core_a.memory.get(record.id).status == "CANDIDATE"


# =====================================================================
# F04 — a failed durable write must not leave a usable in-memory record
# =====================================================================


def test_f04_failed_persist_leaves_no_ghost_record(tmp_path: Path, monkeypatch) -> None:
    """Contract: never expose a write as current when persistence failed.

    Counterexample: RAM was mutated first, the disk append raised, and the
    record stayed readable until restart — then vanished. Two truths.
    """
    dirs = _dirs(tmp_path)
    store = MemoryStore(persist=True, persist_dir=dirs["memory"])

    record = MemoryRecord(
        kind=MemoryRecordKind.CASE.value,
        workspace_id=DEFAULT_WORKSPACE_ID,
        title="doomed",
        content="this write will fail",
        status="OBSERVED",
    )

    def explode(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(Path, "open", explode)
    with pytest.raises(PersistenceError):
        store.append(record)
    monkeypatch.undo()

    assert store.get(record.id) is None, "failed write must not be retrievable"
    assert all(r.id != record.id for r in store.list_recent(100))

    # Current process and post-restart state must agree.
    reloaded = MemoryStore(persist=True, persist_dir=dirs["memory"])
    assert reloaded.get(record.id) is None


# =====================================================================
# F05 — a corrupt tail must not erase valid earlier rows
# =====================================================================


def test_f05_truncated_utf8_tail_preserves_earlier_rows(tmp_path: Path) -> None:
    """Contract: corruption is partial and observable, never "there is no data".

    Counterexample: read_text() decoded the whole file, so one truncated
    multibyte tail returned zero rows with skipped_lines == 0.
    """
    path = tmp_path / "history.jsonl"
    with path.open("wb") as f:
        f.write(json.dumps({"id": "row1"}).encode("utf-8") + b"\n")
        f.write(json.dumps({"id": "row2"}).encode("utf-8") + b"\n")
        f.write('{"id":"row3","note":"中文'.encode("utf-8")[:-1])  # truncated codepoint

    rows, stats = read_jsonl_safe(path)

    assert [r["id"] for r in rows] == ["row1", "row2"]
    assert stats["skipped_lines"] >= 1, "corruption must be observable, not silent"


# =====================================================================
# F07 — knowledge storage paths must stay inside the workspace root
# =====================================================================


@pytest.mark.parametrize(
    "hostile_id",
    ["../escape", "..\\escape", "a/../../escape", "/absolute/escape", "nested/../../../escape"],
)
def test_f07_scope_id_cannot_escape_the_workspace_root(tmp_path: Path, hostile_id: str) -> None:
    """Contract: every path component derived from an id is containment-checked."""
    scope = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=hostile_id)
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir(parents=True)
    staging = tmp_path / "staging"

    run_id = "escape-run"
    try:
        run_ingestion(
            IngestionRequest(
                source_path=str(FIXTURE_TXT), requested_destination_scope=scope, run_id=run_id
            ),
            staging_root=staging,
        )
    except Exception:
        return  # rejected even earlier, which satisfies the contract

    # Containment is asserted BEFORE the call as well: the first run of this
    # test (pre-fix) wrote bundle files to a real absolute path outside the
    # temp tree, so the guard has to be proven directly, never by inspecting
    # the filesystem afterwards.
    with pytest.raises((WorkspaceKnowledgeError, ValueError)):
        safe_scope_dir(workspace_root, hostile_id)

    with pytest.raises((WorkspaceKnowledgeError, ValueError)):
        promote_bundle(
            run_id,
            destination_scope=scope,
            staging_root=staging,
            workspace_root=workspace_root,
        )

    # Nothing may have been created for this scope inside the root either.
    assert list(workspace_root.iterdir()) == []


def test_f07_legitimate_scope_id_still_promotes(tmp_path: Path) -> None:
    scope = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id="workspace.local-default")
    workspace_root = tmp_path / "workspace"
    staging = tmp_path / "staging"
    run_id = "ok-run"
    run_ingestion(
        IngestionRequest(
            source_path=str(FIXTURE_TXT), requested_destination_scope=scope, run_id=run_id
        ),
        staging_root=staging,
    )
    bundle = promote_bundle(
        run_id, destination_scope=scope, staging_root=staging, workspace_root=workspace_root
    )
    assert bundle.id


# =====================================================================
# F08 — segment identity must include the owning bundle
# =====================================================================


def test_f08_same_source_id_in_two_bundles_does_not_mix_segments(tmp_path: Path) -> None:
    """Contract: retrieval provenance must name the bundle the text came from.

    Counterexample: segments were keyed (scope_id, source_id), so a second
    bundle reusing a source_id overwrote the first and provenance lied.
    """
    scope = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id="workspace.collide")
    workspace_root = tmp_path / "workspace"

    alpha_txt = tmp_path / "alpha.txt"
    alpha_txt.write_text("ALPHAUNIQUE alpha bundle content about gardening.", encoding="utf-8")
    beta_txt = tmp_path / "beta.txt"
    beta_txt.write_text("BETAUNIQUE beta bundle content about astronomy.", encoding="utf-8")

    bundles = {}
    for name, src in (("alpha", alpha_txt), ("beta", beta_txt)):
        staging = tmp_path / f"staging_{name}"
        run_ingestion(
            IngestionRequest(
                source_path=str(src), requested_destination_scope=scope, run_id=f"run-{name}"
            ),
            staging_root=staging,
        )
        bundles[name] = promote_bundle(
            f"run-{name}",
            destination_scope=scope,
            staging_root=staging,
            workspace_root=workspace_root,
        )

    store = WorkspaceKnowledgeStore(persist_dir=workspace_root)
    retriever = KnowledgeRetriever(store)
    items = retriever.retrieve(request_text="BETAUNIQUE astronomy", workspace_id=scope.id)

    # Whatever is retrieved, its text must belong to the bundle it names.
    by_bundle = {b.id: name for name, b in bundles.items()}
    for item in items:
        text = getattr(item, "text", "") or ""
        claimed = by_bundle.get(getattr(item, "bundle_id", None))
        if claimed == "beta":
            assert "ALPHAUNIQUE" not in text, "alpha text labelled as beta"
        if claimed == "alpha":
            assert "BETAUNIQUE" not in text, "beta text labelled as alpha"

    # Both bundles must still own their own segments.
    alpha_segments = store.get_segments_for_bundle(bundles["alpha"].id, scope_id=scope.id)
    beta_segments = store.get_segments_for_bundle(bundles["beta"].id, scope_id=scope.id)
    assert alpha_segments and beta_segments
    assert "ALPHAUNIQUE" in " ".join(s.text for s in alpha_segments)
    assert "BETAUNIQUE" in " ".join(s.text for s in beta_segments)
    assert "BETAUNIQUE" not in " ".join(s.text for s in alpha_segments)


# =====================================================================
# F09 — privacy is a hard constraint, including on every fallback
# =====================================================================


def test_f09_local_only_never_reaches_a_cloud_provider() -> None:
    """Contract: a provider excluded by privacy filtering is never reintroduced.

    Counterexample: route_model appended the unfiltered `order`, and
    _fallback_chain hardcoded anthropic/openai/... with no filtering at all.
    """
    router = ModelRouter()
    allow = set(router.config["privacy_preference"]["local_only"]["allow"])

    chain = router._fallback_chain(
        provider=None,
        task_type="default",
        capability=None,
        latency_requirement="medium",
        privacy_requirement="local_only",
        complexity="low",
    )
    leaked = [name for name in chain if name not in allow]
    assert leaked == [], f"local_only leaked to {leaked}"

    selected = router.route_model(task_type="default", privacy_requirement="local_only")
    assert selected.name in allow


def test_f09_balanced_routing_still_allows_cloud() -> None:
    """The constraint must not break normal routing."""
    router = ModelRouter()
    chain = router._fallback_chain(
        provider=None,
        task_type="default",
        capability=None,
        latency_requirement="medium",
        privacy_requirement="balanced",
        complexity="low",
    )
    assert any(name in {"anthropic", "openai", "qwen", "kimi"} for name in chain)


# =====================================================================
# F12 — normalized ModelRequest semantics must survive adapter translation
# =====================================================================


def test_f12_openai_compatible_adapter_forwards_system_and_max_tokens() -> None:
    """Contract: providers are interchangeable, so system/max_tokens cannot be
    silently dropped by the compatible adapter used by Qwen/Kimi/Llama/local."""
    from sai.models.providers.openai_compatible import OpenAICompatibleProvider
    from sai.models.schema import ModelRequest

    captured: dict[str, Any] = {}

    class FakeResponse:
        status_code = 200

        @staticmethod
        def json() -> dict:
            return {"choices": [{"message": {"content": "ok"}}]}

    class FakeClient:
        def __init__(self, *_a, **_k) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_a) -> bool:
            return False

        def post(self, _url, **kwargs):
            captured.update(kwargs.get("json") or {})
            return FakeResponse()

    provider = OpenAICompatibleProvider(
        name="qwen", base_url="https://example.invalid/v1", api_key="k", model="qwen-plus"
    )
    request = ModelRequest(
        prompt="user question",
        system="SYSTEM-INSTRUCTION-MARKER",
        max_tokens=321,
    )
    provider.generate_request(request, http_client_factory=FakeClient)

    roles = [m.get("role") for m in captured.get("messages", [])]
    assert "system" in roles, "system instruction was dropped"
    assert "user" in roles
    system_text = " ".join(
        m.get("content", "") for m in captured["messages"] if m.get("role") == "system"
    )
    assert "SYSTEM-INSTRUCTION-MARKER" in system_text
    assert captured.get("max_tokens") == 321

    user_text = " ".join(
        m.get("content", "") for m in captured["messages"] if m.get("role") == "user"
    )
    assert "SYSTEM-INSTRUCTION-MARKER" not in user_text, "system must not be folded into user"


# =====================================================================
# F13 — durable must mean persistence actually happened
# =====================================================================


def test_f13_non_persistent_run_is_not_durable_and_does_not_auto_learn(tmp_path: Path) -> None:
    """Contract: logical completeness of an in-memory run is not durability.

    Counterexample: with persist_events=False there were no write errors, so
    history reported COMPLETE and durable learning proceeded on evidence that
    would not survive a restart.
    """
    core, _ = _build_core(_dirs(tmp_path), persist_events=False)
    response = core.handle(SaiRequest(input="ephemeral run"))

    integrity = core.events.history_integrity(response.run_id)
    assert integrity.get("durable") is False
    assert core.events.run_history_is_trustworthy(response.run_id) is False

    result = core.record_outcome(response.run_id, outcome_type="SUCCESS", feedback="fine")
    assert result.get("learning_status") != "CREATED"
    assert core.memory.list_by_kind(
        MemoryRecordKind.CASE.value, workspace_id=core.workspace_id, limit=10
    ) == []


def test_f13_persistent_run_remains_trusted(tmp_path: Path) -> None:
    """The durability gate must not break the normal persisted configuration."""
    core, _ = _build_core(_dirs(tmp_path), persist_events=True)
    response = core.handle(SaiRequest(input="persisted run"))
    integrity = core.events.history_integrity(response.run_id)
    assert integrity["status"] == "COMPLETE"
    assert integrity.get("durable") is True
    assert core.events.run_history_is_trustworthy(response.run_id) is True


# =====================================================================
# F15 — knowledge activation is all-or-nothing
# =====================================================================


def test_f15_failed_segment_write_does_not_leave_an_active_ghost_source(
    tmp_path: Path, monkeypatch
) -> None:
    """Contract: a partially activated bundle is never treated as active.

    Counterexample: the bundle YAML was written, the segments write then
    failed, and on reload the Source appeared active with zero segments and
    no visible error.
    """
    scope = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id="workspace.partial")
    workspace_root = tmp_path / "workspace"
    staging = tmp_path / "staging"
    run_id = "partial-run"

    run_ingestion(
        IngestionRequest(
            source_path=str(FIXTURE_TXT), requested_destination_scope=scope, run_id=run_id
        ),
        staging_root=staging,
    )

    real_write_text = Path.write_text

    def fail_on_segments(self: Path, *args, **kwargs):
        if "segments" in self.name:
            raise OSError("disk full during segment write")
        return real_write_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", fail_on_segments)
    with pytest.raises(Exception):
        promote_bundle(
            run_id,
            destination_scope=scope,
            staging_root=staging,
            workspace_root=workspace_root,
        )
    monkeypatch.undo()

    store = WorkspaceKnowledgeStore(persist_dir=workspace_root)
    sources = store.list_sources(scope_id=scope.id)
    assert sources == [], "a bundle whose segments failed must not be active"


def test_f15_successful_activation_still_works(tmp_path: Path) -> None:
    scope = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id="workspace.ok")
    workspace_root = tmp_path / "workspace"
    staging = tmp_path / "staging"
    run_ingestion(
        IngestionRequest(
            source_path=str(FIXTURE_TXT), requested_destination_scope=scope, run_id="ok-run"
        ),
        staging_root=staging,
    )
    promote_bundle(
        "ok-run", destination_scope=scope, staging_root=staging, workspace_root=workspace_root
    )
    store = WorkspaceKnowledgeStore(persist_dir=workspace_root)
    assert store.list_sources(scope_id=scope.id)


# =====================================================================
# F11 — local HTTP mutation boundary
# =====================================================================


def _serve(tmp_path: Path):
    """A real loopback server on an ephemeral port, wired to temp stores."""
    import threading
    from http.server import ThreadingHTTPServer

    from sai.runtime import server as server_module

    from tests.isolation import assert_isolated

    dirs = _dirs(tmp_path)
    core, _ = _build_core(dirs)
    assert_isolated(core, tmp_path)  # TEST-ISOLATION-001: before the server accepts a single write
    server_module._CORE = core
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server_module.SaiRuntimeHandler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return httpd, core, f"http://127.0.0.1:{httpd.server_address[1]}"


def _post(url: str, body: str, *, origin: Optional[str], content_type: str) -> int:
    import urllib.error
    import urllib.request

    headers = {"Content-Type": content_type}
    if origin:
        headers["Origin"] = origin
    req = urllib.request.Request(url, data=body.encode("utf-8"), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status
    except urllib.error.HTTPError as exc:
        return exc.code


def test_f11_untrusted_origin_cannot_mutate_personal_context(tmp_path: Path) -> None:
    """Contract: a foreign page may not cause a local state change.

    Counterexample: CORS headers only govern reading the response, so a
    text/plain POST from any site mutated Personal Context successfully.
    """
    httpd, core, base = _serve(tmp_path)
    try:
        before = len(core.personal_context.list_active())

        status = _post(
            f"{base}/v1/context",
            json.dumps({"title": "injected", "content": "by a foreign page"}),
            origin="https://evil.example",
            content_type="text/plain",
        )
        assert status == 403
        assert len(core.personal_context.list_active()) == before

        # Same body, same content type, no Origin at all (curl-style) is still
        # refused for the simple-request content type.
        status = _post(
            f"{base}/v1/context",
            json.dumps({"title": "injected2", "content": "still forged"}),
            origin=None,
            content_type="text/plain",
        )
        assert status == 403
        assert len(core.personal_context.list_active()) == before
    finally:
        httpd.shutdown()


def test_f11_legitimate_local_ui_mutation_still_succeeds(tmp_path: Path) -> None:
    """The boundary must not break the real Sai UI."""
    httpd, core, base = _serve(tmp_path)
    try:
        before = len(core.personal_context.list_active())
        status = _post(
            f"{base}/v1/context",
            json.dumps({"title": "real", "content": "from the local UI"}),
            origin="http://localhost:5173",
            content_type="application/json",
        )
        assert status in (200, 201)
        assert len(core.personal_context.list_active()) == before + 1
    finally:
        httpd.shutdown()
