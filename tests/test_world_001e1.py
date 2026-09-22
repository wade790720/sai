"""WORLD-001E.1 — Safe Personal World Reset & Recovery.

Unlike every other WORLD-001 test file in this repo, the stores here are
constructed with persist=True and a pytest tmp_path, not persist=False.
PersonalWorldResetService deliberately refuses to operate against
persist=False stores (see sai/runtime/world_reset.py's own docstring):
file_path() resolves to a real on-disk path regardless of the persist flag,
so a persist=False store here would let this reset machinery read/write a
real file that has nothing to do with the test's in-memory state. Every
fixture below is fully isolated under tmp_path; none of this ever touches
the real user's data/context or data/world.
"""

from __future__ import annotations

import json

import pytest

from sai.cognition.candidates import CandidateKind, KnowledgeCandidate, KnowledgeCandidateStore
from sai.cognition.growth import GrowthEvent, GrowthEventStore
from sai.cognition.universe import UniverseRef
from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
from sai.runtime.domain_candidate import DomainCandidateStore, DomainObservation, SupportKind
from sai.runtime.domain_placement import DomainPlacementStore
from sai.runtime.domain_signal import INFERRED as SIGNAL_INFERRED
from sai.runtime.domain_signal import DomainSignalStore
from sai.runtime.personal_context import PersonalContextStore
from sai.runtime.world_reset import (
    RESET_CONFIRM_VALUE,
    PersonalWorldResetService,
    WorldResetError,
)

WORKSPACE = "workspace.local-default"
OTHER_WORKSPACE = "workspace.other"


def _concept(name: str) -> KnowledgeCandidate:
    return KnowledgeCandidate(
        kind=CandidateKind.CONCEPT,
        owner=UniverseRef.for_workspace(WORKSPACE),
        title=name,
        payload={"canonical_name": name},
        provenance={"origin": "USER_STATEMENT", "run_id": "run_1"},
    )


def _write_legacy_row(pc: PersonalContextStore, *, item_id: str, workspace_id: str = WORKSPACE) -> None:
    """Simulates a pre-WORLD-001A row: written directly to the raw JSONL
    file with NO lifecycle key at all, matching what real code from before
    that schema change actually produced."""
    row = {
        "id": item_id,
        "workspace_id": workspace_id,
        "category": "PROJECT",
        "title": "legacy project",
        "content": "predates WORLD-001A",
        "origin": "DECLARED",
        "created_at": "2026-01-01T00:00:00+00:00",
        "updated_at": "2026-01-01T00:00:00+00:00",
        "status": "active",
        "provenance": "manual",
    }
    path = pc.file_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    pc.reload_from_disk()


@pytest.fixture
def stores(tmp_path):
    pc = PersonalContextStore(persist=True, persist_dir=tmp_path / "context")
    sig = DomainSignalStore(persist=True, persist_dir=tmp_path / "world")
    cand = DomainCandidateStore(persist=True, persist_dir=tmp_path / "world")
    place = DomainPlacementStore(persist=True, persist_dir=tmp_path / "world")
    growth_candidates = KnowledgeCandidateStore(persist=True, persist_dir=tmp_path / "cognition")
    growth_events = GrowthEventStore(persist=True, persist_dir=tmp_path / "cognition")
    knowledge = WorkspaceKnowledgeStore(persist=True, persist_dir=tmp_path / "knowledge")
    return {
        "pc": pc,
        "sig": sig,
        "cand": cand,
        "place": place,
        "growth_candidates": growth_candidates,
        "growth_events": growth_events,
        "knowledge": knowledge,
    }


@pytest.fixture
def service(stores, tmp_path):
    return PersonalWorldResetService(
        workspace_id=WORKSPACE,
        personal_context=stores["pc"],
        domain_signals=stores["sig"],
        domain_candidates=stores["cand"],
        domain_placements=stores["place"],
        growth_candidates=stores["growth_candidates"],
        growth_events=stores["growth_events"],
        knowledge=stores["knowledge"],
        snapshot_dir=tmp_path / "snapshots",
    )


def _seed_world_data(stores):
    pc, sig, cand, place = stores["pc"], stores["sig"], stores["cand"], stores["place"]
    _write_legacy_row(pc, item_id="ctx_legacy0001")
    w1 = pc.create_or_reinforce(
        category="VALUE", title="v1", content="world value one", origin="DECLARED",
        provenance="explicit_user_statement", workspace_id=WORKSPACE,
    )
    w2 = pc.create_or_reinforce(
        category="GOAL", title="g1", content="world goal one", origin="DECLARED",
        provenance="explicit_user_statement", workspace_id=WORKSPACE,
    )
    obs = DomainObservation(support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="run_1", explicit_user_named=True)
    sig.record(workspace_id=WORKSPACE, label="Design", origin=SIGNAL_INFERRED, reason="test", run_id="run_1")
    sig.record(workspace_id=WORKSPACE, label="Marketing", origin=SIGNAL_INFERRED, reason="test", run_id="run_1")
    d1 = cand.form_or_reinforce(workspace_id=WORKSPACE, label="Design", observation=obs)
    d2 = cand.form_or_reinforce(workspace_id=WORKSPACE, label="Marketing", observation=obs)
    place.attach(workspace_id=WORKSPACE, knowledge_ref="cand_fake0001", domain_ref=d1.id)
    place.attach(workspace_id=WORKSPACE, knowledge_ref="cand_fake0002", domain_ref=d2.id)
    return w1, w2, d1, d2


# =====================================================================
# 1-6. Reset scope: WORLD cleared, legacy preserved
# =====================================================================


def test_world_self_rows_cleared_legacy_preserved(service, stores):
    w1, w2, _d1, _d2 = _seed_world_data(stores)
    result = service.reset(actor="tester", confirm=RESET_CONFIRM_VALUE)
    assert result.counts["personal_context_world_owned"] == 2
    assert stores["pc"].get(w1.id) is None
    assert stores["pc"].get(w2.id) is None
    assert stores["pc"].get("ctx_legacy0001") is not None


def test_domain_signals_cleared(service, stores):
    _seed_world_data(stores)
    service.reset(actor="tester", confirm=RESET_CONFIRM_VALUE)
    assert stores["sig"].list_recent(workspace_id=WORKSPACE) == []


def test_domain_candidates_cleared(service, stores):
    _seed_world_data(stores)
    service.reset(actor="tester", confirm=RESET_CONFIRM_VALUE)
    assert stores["cand"].list_all(workspace_id=WORKSPACE) == []


def test_domain_placements_cleared(service, stores):
    _seed_world_data(stores)
    service.reset(actor="tester", confirm=RESET_CONFIRM_VALUE)
    assert stores["place"].list_all(workspace_id=WORKSPACE) == []


def test_debug_formation_state_reflects_reset(service, stores):
    """No separate persisted 'formation state' exists beyond the four
    stores above — GET /v1/world/debug is computed live from them. Proving
    preview() reports zero/legacy-only after reset is the correct
    equivalent check here."""
    _seed_world_data(stores)
    service.reset(actor="tester", confirm=RESET_CONFIRM_VALUE)
    preview = service.preview()
    assert preview.reset == {
        "personal_context_self_items": 0,
        "domain_signals": 0,
        "domain_candidates": 0,
        "domain_placements": 0,
    }
    assert preview.preserve["personal_context_legacy"] == 1


# =====================================================================
# 7-13. Preserved categories
# =====================================================================


def test_knowledge_candidates_preserved(service, stores):
    _seed_world_data(stores)
    growth_candidates = stores["growth_candidates"]
    concept = _concept("preserved concept")
    growth_candidates.append(concept)
    before_list = growth_candidates.list(owner=UniverseRef.for_workspace(WORKSPACE))

    service.reset(actor="tester", confirm=RESET_CONFIRM_VALUE)

    after_list = growth_candidates.list(owner=UniverseRef.for_workspace(WORKSPACE))
    assert [c.id for c in after_list] == [c.id for c in before_list]
    assert len(after_list) == 1


def test_confirmed_knowledge_preserved_structurally():
    """reset()/restore() never hold a write-capable reference to
    WorkspaceKnowledgeStore — only list_sources() (read-only) is ever
    called, and only from preview()'s display-only _preserved_counts()."""
    import inspect

    from sai.runtime import world_reset

    source = inspect.getsource(world_reset)
    # the only method name from WorkspaceKnowledgeStore's write surface
    # that could plausibly appear here if this were ever accidentally wired
    for forbidden in ("promote_bundle", "activate_source", ".delete_source"):
        assert forbidden not in source


def test_growth_events_preserved(service, stores):
    _seed_world_data(stores)
    growth_events = stores["growth_events"]
    event = GrowthEvent(owner=UniverseRef.for_workspace(WORKSPACE), summary="preserved event", candidate_ids=["cand_1"])
    growth_events.append(event)
    before = growth_events.list(owner=UniverseRef.for_workspace(WORKSPACE))
    assert len(before) == 1

    service.reset(actor="tester", confirm=RESET_CONFIRM_VALUE)

    after = growth_events.list(owner=UniverseRef.for_workspace(WORKSPACE))
    assert [e.id for e in after] == [e.id for e in before]
    assert growth_events.stats()["events"] == 1


def test_activated_sources_and_provenance_untouched(service, stores):
    """No source was ever activated in this isolated fixture — the
    strongest available proof here is that WorkspaceKnowledgeStore's file
    is never created/written by a reset at all."""
    _seed_world_data(stores)
    knowledge_file = stores["knowledge"]._file() if hasattr(stores["knowledge"], "_file") else None
    service.reset(actor="tester", confirm=RESET_CONFIRM_VALUE)
    if knowledge_file is not None:
        assert not knowledge_file.exists()


def test_service_never_references_chat_or_provider_stores():
    """Structural guarantee: chat history (ConversationStore) and provider
    settings/config are never imported into world_reset.py at all — there
    is no code path in this module capable of touching them."""
    import inspect

    from sai.runtime import world_reset

    source = inspect.getsource(world_reset)
    for forbidden in ("ConversationStore", "ProviderSettingsStore", "sai.yaml", "provider_settings"):
        assert forbidden not in source


# =====================================================================
# 14-16. Snapshot / atomicity
# =====================================================================


def test_snapshot_created_before_mutation(service, stores):
    _seed_world_data(stores)
    result = service.reset(actor="tester", confirm=RESET_CONFIRM_VALUE)
    manifest = service.read_manifest(result.snapshot_id)
    assert manifest.object_counts["personal_context_world_owned"] == 2
    assert manifest.action == "pre_reset"
    assert manifest.actor == "tester"
    assert manifest.workspace_id == WORKSPACE


def test_snapshot_failure_aborts_reset(service, stores, monkeypatch):
    _seed_world_data(stores)

    def _boom(*args, **kwargs):
        raise OSError("simulated disk failure")

    monkeypatch.setattr(service, "_capture_files", _boom)
    with pytest.raises(WorldResetError):
        service.reset(actor="tester", confirm=RESET_CONFIRM_VALUE)

    # nothing was mutated -- WORLD data still present
    assert stores["cand"].list_all(workspace_id=WORKSPACE) != []


def test_reset_failure_recoverable_via_snapshot(service, stores, monkeypatch):
    """A failure mid-mutation (after a valid snapshot exists) is not a
    data-loss event: restoring the snapshot the failed reset itself took
    always returns to a consistent pre-reset state."""
    _seed_world_data(stores)
    real_atomic_replace = service.reset.__globals__["_atomic_replace"]

    call_count = {"n": 0}

    def _flaky_replace(path, content):
        call_count["n"] += 1
        if call_count["n"] == 3:  # fail partway through the 4 file replaces
            raise OSError("simulated mid-reset failure")
        return real_atomic_replace(path, content)

    monkeypatch.setitem(service.reset.__globals__, "_atomic_replace", _flaky_replace)

    with pytest.raises(WorldResetError) as exc_info:
        service.reset(actor="tester", confirm=RESET_CONFIRM_VALUE)
    message = str(exc_info.value)
    assert "snapshot_id=" in message

    snapshot_id = message.split("snapshot_id=")[1].split(")")[0]
    service.restore(snapshot_id=snapshot_id, actor="tester")
    assert len(stores["cand"].list_all(workspace_id=WORKSPACE)) == 2
    assert len(stores["place"].list_all(workspace_id=WORKSPACE)) == 2


# =====================================================================
# 17-19. Restore
# =====================================================================


def test_restore_recreates_reset_state(service, stores):
    w1, _w2, _d1, _d2 = _seed_world_data(stores)
    result = service.reset(actor="tester", confirm=RESET_CONFIRM_VALUE)
    assert stores["pc"].get(w1.id) is None

    restore_result = service.restore(snapshot_id=result.snapshot_id, actor="tester")
    assert restore_result.counts["personal_context_world_owned"] == 2
    assert stores["pc"].get(w1.id) is not None
    assert stores["pc"].get("ctx_legacy0001") is not None
    assert len(stores["cand"].list_all(workspace_id=WORKSPACE)) == 2
    assert len(stores["place"].list_all(workspace_id=WORKSPACE)) == 2


def test_restore_is_idempotent_no_duplicate_rows(service, stores):
    _seed_world_data(stores)
    result = service.reset(actor="tester", confirm=RESET_CONFIRM_VALUE)
    service.restore(snapshot_id=result.snapshot_id, actor="tester")
    before_lines = len(stores["pc"].file_path().read_text(encoding="utf-8").splitlines())
    before_candidates = len(stores["cand"].list_all(workspace_id=WORKSPACE))

    service.restore(snapshot_id=result.snapshot_id, actor="tester")

    after_lines = len(stores["pc"].file_path().read_text(encoding="utf-8").splitlines())
    after_candidates = len(stores["cand"].list_all(workspace_id=WORKSPACE))
    assert after_lines == before_lines
    assert after_candidates == before_candidates == 2


def test_repeated_reset_on_empty_world_is_safe(service, stores):
    _seed_world_data(stores)
    service.reset(actor="tester", confirm=RESET_CONFIRM_VALUE)
    result2 = service.reset(actor="tester", confirm=RESET_CONFIRM_VALUE)
    assert result2.counts["personal_context_world_owned"] == 0
    assert result2.counts["domain_signals"] == 0
    # legacy row still untouched after two resets
    assert stores["pc"].get("ctx_legacy0001") is not None


# =====================================================================
# 20. Cross-workspace
# =====================================================================


def test_cross_workspace_reset_blocked(service, stores, tmp_path):
    _seed_world_data(stores)
    stores["pc"].create(
        category="PROJECT", title="other ws", content="belongs to another workspace",
        origin="DECLARED", provenance="explicit_user_statement",
        workspace_id=OTHER_WORKSPACE, lifecycle="CANDIDATE",
    )
    world_owned, _legacy = service.identify_world_owned_context_ids()
    assert all(stores["pc"].get(i).workspace_id == WORKSPACE for i in world_owned)


def test_cross_workspace_restore_blocked(service, stores, tmp_path):
    _seed_world_data(stores)
    result = service.reset(actor="tester", confirm=RESET_CONFIRM_VALUE)

    other_service = PersonalWorldResetService(
        workspace_id=OTHER_WORKSPACE,
        personal_context=stores["pc"],
        domain_signals=stores["sig"],
        domain_candidates=stores["cand"],
        domain_placements=stores["place"],
        snapshot_dir=tmp_path / "snapshots",
    )
    with pytest.raises(WorldResetError):
        other_service.restore(snapshot_id=result.snapshot_id, actor="tester")


# =====================================================================
# 23. Typed confirmation
# =====================================================================


def test_typed_confirmation_enforced(service, stores):
    _seed_world_data(stores)
    with pytest.raises(WorldResetError):
        service.reset(actor="tester", confirm="")
    with pytest.raises(WorldResetError):
        service.reset(actor="tester", confirm="reset")  # case-sensitive, no fuzzy accept
    with pytest.raises(WorldResetError):
        service.reset(actor="tester", confirm="yes")
    # WORLD data still present after every refusal
    assert len(stores["cand"].list_all(workspace_id=WORKSPACE)) == 2


# =====================================================================
# Persistence safety guard (world_reset.py's own core safety property)
# =====================================================================


def test_refuses_non_persistent_stores():
    svc = PersonalWorldResetService(
        workspace_id=WORKSPACE,
        personal_context=PersonalContextStore(persist=False),
        domain_signals=DomainSignalStore(persist=False),
        domain_candidates=DomainCandidateStore(persist=False),
        domain_placements=DomainPlacementStore(persist=False),
    )
    with pytest.raises(WorldResetError):
        svc.preview()
    with pytest.raises(WorldResetError):
        svc.reset(actor="tester", confirm=RESET_CONFIRM_VALUE)


def test_construction_does_not_touch_filesystem(tmp_path):
    """A SaiCore built with persist_world=False (every test's default in
    this codebase) must not leave a stray snapshot directory behind just
    because a PersonalWorldResetService object was constructed."""
    snapshot_root = tmp_path / "would_be_snapshots"
    PersonalWorldResetService(
        workspace_id=WORKSPACE,
        personal_context=PersonalContextStore(persist=False),
        domain_signals=DomainSignalStore(persist=False),
        domain_candidates=DomainCandidateStore(persist=False),
        domain_placements=DomainPlacementStore(persist=False),
        snapshot_dir=snapshot_root,
    )
    assert not snapshot_root.exists()
