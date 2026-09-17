"""LIVING-001 — Personal Universe and safe cognitive growth.

The question behind every test here is the same one: can Sai grow its own
knowledge without being able to grow into the machine that runs it.

Temp roots only. No provider calls, no writes to real user data.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from sai.cognition.candidates import (
    AUTO_CREATABLE_KINDS,
    CandidateError,
    CandidateKind,
    KnowledgeCandidate,
    KnowledgeCandidateStore,
    approve_candidate,
    reject_candidate,
)
from sai.cognition.capabilities import (
    CAPABILITIES,
    CONTROL_PLANE_CAPABILITIES,
    CapabilityDenied,
    CognitivePlane,
    CognitiveProvenance,
    ProvenanceOrigin,
)
from sai.cognition.growth import GrowthDelta, GrowthEventStore
from sai.cognition.source import SourceEnvelope, SourceEnvelopeError, SourceProvider
from sai.cognition.universe import (
    DEFAULT_UNIVERSE_ID,
    SEED_GALAXIES,
    GalaxyStatus,
    PersonalUniverse,
    UniverseError,
    UniverseRef,
    universe_id_for_workspace,
)
from sai.knowledge.models import KnowledgeScope, KnowledgeScopeKind, SourceKind
from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
from sai.runtime.personal_context import DEFAULT_WORKSPACE_ID

PROV = CognitiveProvenance(origin=ProvenanceOrigin.CONVERSATION, run_id="run_test")


@pytest.fixture()
def plane(tmp_path: Path) -> CognitivePlane:
    return CognitivePlane(
        UniverseRef.default(),
        candidates=KnowledgeCandidateStore(persist=True, persist_dir=tmp_path / "cand"),
        growth=GrowthEventStore(persist=True, persist_dir=tmp_path / "grow"),
        run_id="run_test",
    )


# =====================================================================
# 1. Personal Universe — creation and default resolution
# =====================================================================


def test_a_default_universe_resolves_without_being_created() -> None:
    """Nothing has to exist on disk before knowledge can be written.

    A universe that must be provisioned first is a universe that is missing
    the first time anything tries to use it.
    """
    universe = PersonalUniverse.resolve()
    assert universe.id == DEFAULT_UNIVERSE_ID
    assert universe.workspace_id == DEFAULT_WORKSPACE_ID
    assert PersonalUniverse.resolve().id == universe.id, "resolution must be deterministic"


def test_b_universe_id_is_derived_from_workspace_not_stored() -> None:
    """Derivation is what makes LIVING-001 non-destructive: every row already
    on disk gains a correct universe on read, with no migration."""
    assert universe_id_for_workspace(DEFAULT_WORKSPACE_ID) == DEFAULT_UNIVERSE_ID
    assert universe_id_for_workspace("workspace.skool") == "universe.skool"
    # Same input, same answer — twice, and for a bare id without the prefix.
    assert universe_id_for_workspace("skool") == "universe.skool"
    with pytest.raises(UniverseError):
        universe_id_for_workspace("")


def test_c_seed_galaxies_survive(tmp_path: Path) -> None:
    """Marketing / Psychology / Anthropology must still be there, and must
    still point at the `domain.*` ids the 3D scene already draws."""
    universe = PersonalUniverse.resolve()
    labels = {g.label for g in universe.galaxies}
    assert {"Marketing", "Psychology", "Anthropology"} <= labels

    refs = {g.knowledge_ref for g in universe.galaxies}
    assert {"domain.marketing", "domain.psychology", "domain.anthropology"} <= refs

    assert all(g.status == GalaxyStatus.SEED for g in SEED_GALAXIES)
    assert len(universe.seed_galaxy_ids()) == 3

    # The layout config the UI reads must still name them, or the galaxies
    # exist in the model and nowhere on screen.
    layout = json.loads(
        (Path(__file__).resolve().parent.parent / "ui" / "config" / "knowledge-layout-v01.json")
        .read_text(encoding="utf-8")
    )
    assert {d["knowledge_ref"] for d in layout["domains"]} >= refs


def test_d_three_galaxies_are_not_the_ceiling() -> None:
    """The point of the container: a universe must be able to hold a fourth."""
    universe = PersonalUniverse.resolve()
    assert universe.galaxy("galaxy.finance") is None
    grown = universe.model_copy(
        update={
            "galaxies": [
                *universe.galaxies,
                SEED_GALAXIES[0].model_copy(
                    update={"id": "galaxy.finance", "label": "Finance", "status": GalaxyStatus.ACTIVE}
                ),
            ]
        }
    )
    assert grown.galaxy("galaxy.finance") is not None
    assert len(grown.seed_galaxy_ids()) == 3, "a promoted galaxy is not a seed"


# =====================================================================
# 2. Ownership
# =====================================================================


def test_e_workspace_id_is_the_existing_one_not_a_second_vocabulary() -> None:
    """A second meaning for 'workspace' is how two halves of one system end
    up disagreeing about whose data they are holding."""
    assert UniverseRef.default().workspace_id == DEFAULT_WORKSPACE_ID


def test_f_inconsistent_ownership_is_rejected_at_construction() -> None:
    bad = UniverseRef(
        owner_id="local-user", workspace_id="workspace.a", universe_id="universe.b"
    )
    assert not bad.consistent()
    with pytest.raises(CapabilityDenied):
        CognitivePlane(bad)


def test_g_cross_workspace_mutation_is_rejected(plane: CognitivePlane) -> None:
    """The shape a tool-calling model's cross-tenant write would take."""
    other = UniverseRef.for_workspace("workspace.someone-else")
    with pytest.raises(CapabilityDenied, match="cross-universe"):
        plane.invoke(
            "knowledge.propose_concept",
            {"canonical_name": "Leakage", "provenance": PROV, "owner": other.model_dump()},
        )
    assert plane.delta.is_empty(), "a rejected write must not count as growth"


def test_h_one_universe_cannot_read_anothers_candidates(tmp_path: Path) -> None:
    store = KnowledgeCandidateStore(persist=True, persist_dir=tmp_path / "shared")
    mine = UniverseRef.default()
    theirs = UniverseRef.for_workspace("workspace.other")
    for ref in (mine, theirs):
        CognitivePlane(
            ref, candidates=store, growth=GrowthEventStore(persist=False)
        ).propose_concept(canonical_name=f"concept for {ref.workspace_id}", provenance=PROV)

    assert len(store.list(owner=mine)) == 1
    assert len(store.list(owner=theirs)) == 1
    assert store.list(owner=mine)[0].owner.workspace_id == DEFAULT_WORKSPACE_ID


# =====================================================================
# 3. SourceEnvelope
# =====================================================================


def _envelope(**overrides) -> SourceEnvelope:
    base = dict(
        envelope_id="env_1",
        provider=SourceProvider.LOCAL_FILE,
        owner=UniverseRef.default(),
        title="A note",
        content="body text",
    )
    base.update(overrides)
    return SourceEnvelope(**base)


def test_i_envelope_requires_exactly_one_content_form() -> None:
    """Neither is a promise of material that does not exist; both is two
    answers to the question provenance exists to settle."""
    with pytest.raises(ValueError, match="exactly one"):
        _envelope(content=None)
    with pytest.raises(ValueError, match="exactly one"):
        _envelope(content="a", content_ref="/tmp/a.md")
    assert _envelope().content == "body text"
    assert _envelope(content=None, content_ref="/tmp/a.md").content_ref == "/tmp/a.md"


def test_j_remote_providers_must_identify_the_item() -> None:
    with pytest.raises(ValueError, match="external_id"):
        _envelope(provider=SourceProvider.NOTION)
    ok = _envelope(provider=SourceProvider.NOTION, external_id="page-abc")
    assert ok.external_ref() == "notion:page-abc"
    assert _envelope().external_ref() is None


def test_k_two_different_providers_normalize_into_one_contract() -> None:
    """The whole point of the envelope. Two adapters, written here as the
    three lines they really are, produce the same type — and nothing
    provider-shaped reaches Knowledge.
    """
    notion_page = {
        "id": "abc123",
        "parent": {"workspace_id": "ws-77"},
        "properties": {"title": "投資筆記"},
        "url": "https://notion.so/abc123",
        "markdown": "# 投資筆記\n現金流優先",
    }
    youtube_video = {
        "videoId": "dQw4w9",
        "channelId": "UC-xyz",
        "title": "Positioning explained",
        "transcript": "positioning is about...",
        "publishedAt": "2026-02-01",
    }

    from_notion = SourceEnvelope(
        envelope_id="env_notion_abc123",
        provider=SourceProvider.NOTION,
        owner=UniverseRef.default(),
        external_id=notion_page["id"],
        external_scope=notion_page["parent"]["workspace_id"],
        title=notion_page["properties"]["title"],
        source_kind=SourceKind.ARTICLE,
        content=notion_page["markdown"],
        uri=notion_page["url"],
        metadata={"notion_parent": notion_page["parent"]},
    )
    from_youtube = SourceEnvelope(
        envelope_id="env_yt_dQw4w9",
        provider=SourceProvider.YOUTUBE,
        owner=UniverseRef.default(),
        external_id=youtube_video["videoId"],
        external_scope=youtube_video["channelId"],
        title=youtube_video["title"],
        source_kind=SourceKind.TRANSCRIPT,
        content=youtube_video["transcript"],
        published_at=youtube_video["publishedAt"],
        metadata={"youtube_channel": youtube_video["channelId"]},
    )

    assert type(from_notion) is type(from_youtube)
    for env in (from_notion, from_youtube):
        prov = env.provenance()
        assert prov["universe_id"] == DEFAULT_UNIVERSE_ID
        assert prov["external_ref"] and prov["external_scope"]
    # Provider-specific detail stayed in metadata, out of the shared fields.
    assert set(SourceEnvelope.model_fields) >= {"provider", "external_id", "external_scope", "owner"}


def test_l_envelope_bridges_into_the_existing_pipeline(tmp_path: Path) -> None:
    """A SourceEnvelope must reach the ingestion pipeline that already
    exists, not a second one written beside it."""
    note = tmp_path / "note.md"
    note.write_text("# Note\nbody", encoding="utf-8")
    env = _envelope(content=None, content_ref=str(note), title="Note")

    request = env.to_ingestion_request()
    assert request.source_path == str(note)
    assert request.requested_destination_scope.kind == KnowledgeScopeKind.WORKSPACE
    assert request.requested_destination_scope.id == DEFAULT_WORKSPACE_ID
    assert request.metadata["source_envelope"]["envelope_id"] == "env_1"

    # Inline content cannot silently become a temp file behind the caller.
    with pytest.raises(SourceEnvelopeError, match="content_ref"):
        _envelope().to_ingestion_request()


# =====================================================================
# 4. Cognitive plane vs control plane
# =====================================================================


def test_m_only_six_capabilities_exist() -> None:
    assert CognitivePlane.describe() == sorted(CAPABILITIES)
    assert len(CAPABILITIES) == 6


@pytest.mark.parametrize("forbidden", sorted(CONTROL_PLANE_CAPABILITIES))
def test_n_control_plane_capabilities_are_denied(plane: CognitivePlane, forbidden: str) -> None:
    with pytest.raises(CapabilityDenied):
        plane.invoke(forbidden, {})


@pytest.mark.parametrize(
    "invented",
    ["", "write_file", "knowledge.delete_everything", "__init__", "_record", "approve_candidate"],
)
def test_o_anything_not_on_the_allow_list_is_denied(plane: CognitivePlane, invented: str) -> None:
    """Including this class's own private methods: `invoke` must not be a
    getattr on caller-controlled input."""
    with pytest.raises(CapabilityDenied):
        plane.invoke(invented, {})


def test_p_the_module_never_imports_a_control_plane_tool() -> None:
    """Structural, not behavioural: if the imports are not there, no future
    edit can reach a shell or the repo without this test noticing."""
    import sai.cognition.capabilities as mod

    source = Path(mod.__file__).read_text(encoding="utf-8")
    for banned in ("import subprocess", "import shutil", "os.system", "import git", "eval(", "exec("):
        assert banned not in source, f"cognitive plane must not reach {banned}"


def test_q_no_capability_writes_to_a_caller_supplied_path(plane: CognitivePlane) -> None:
    """A path parameter is how a knowledge verb becomes a file-write verb."""
    import inspect

    for name, method_name in CAPABILITIES.items():
        params = set(inspect.signature(getattr(plane, method_name)).parameters)
        assert not params & {"path", "file_path", "dest", "target_path", "cwd"}, (
            f"{name} accepts a filesystem path"
        )


def test_r_approval_is_not_reachable_from_the_plane(plane: CognitivePlane) -> None:
    """Human approval lives outside the class the model drives."""
    assert not hasattr(plane, "approve_candidate")
    assert "approve_candidate" not in CAPABILITIES.values()


# =====================================================================
# 5. Safe growth, provenance, lifecycle
# =====================================================================


def test_s_created_knowledge_is_a_candidate_never_a_truth(plane: CognitivePlane) -> None:
    cand = plane.propose_concept(canonical_name="Positioning", provenance=PROV)
    assert cand.kind == CandidateKind.CONCEPT
    assert cand.status == "CANDIDATE"
    assert cand.payload["status"] == "CANDIDATE"
    assert cand.owner.matches(plane.ref)


def test_t_provenance_is_required_and_preserved(plane: CognitivePlane) -> None:
    with pytest.raises(CandidateError, match="provenance"):
        plane.propose_concept(canonical_name="Unsourced", provenance=None)

    # Provenance that points nowhere is not provenance.
    with pytest.raises(CandidateError):
        plane.propose_concept(
            canonical_name="Unsourced", provenance={"origin": "INFERENCE"}
        )

    cand = plane.propose_concept(
        canonical_name="Sourced",
        provenance={"origin": "SOURCE", "source_refs": ["source.note"], "run_id": "run_9"},
    )
    assert cand.provenance["origin"] == "SOURCE"
    assert cand.source_refs == ["source.note"]
    assert cand.run_id == "run_9"


def test_u_relations_may_not_dangle(plane: CognitivePlane) -> None:
    a = plane.propose_concept(canonical_name="Scarcity", provenance=PROV)
    with pytest.raises(CandidateError, match="does not exist"):
        plane.propose_relation(
            source_ref=a.payload["id"], target_ref="concept.never_created", provenance=PROV
        )
    b = plane.propose_concept(canonical_name="Loss Aversion", provenance=PROV)
    rel = plane.propose_relation(
        source_ref=a.payload["id"],
        target_ref=b.payload["id"],
        relation_type="RELATED_TO",
        provenance=PROV,
    )
    assert rel.payload["status"] == "HYPOTHESIZED"


def test_v_relations_may_point_at_already_activated_knowledge(tmp_path: Path) -> None:
    """Reference integrity must not mean "only things this run created"."""
    scope_dir = tmp_path / "knowledge" / DEFAULT_WORKSPACE_ID
    scope_dir.mkdir(parents=True)
    (scope_dir / "bundle.workspace.seed.yaml").write_text(
        yaml.safe_dump(
            {
                "id": "bundle.workspace.seed",
                "version": "0.1",
                "title": "seed",
                "created_at": "2026-09-17T00:00:00+08:00",
                "scope": {"kind": "workspace", "id": DEFAULT_WORKSPACE_ID},
                "sources": [],
                "concepts": [
                    {
                        "id": "concept.existing",
                        "type": "CONCEPT",
                        "canonical_name": "Existing",
                    }
                ],
            },
            sort_keys=False,
            allow_unicode=True,
        ),
        encoding="utf-8",
    )
    plane = CognitivePlane(
        UniverseRef.default(),
        candidates=KnowledgeCandidateStore(persist=True, persist_dir=tmp_path / "cand"),
        growth=GrowthEventStore(persist=False),
        knowledge=WorkspaceKnowledgeStore(persist=True, persist_dir=tmp_path / "knowledge"),
    )
    new = plane.propose_concept(canonical_name="Fresh", provenance=PROV)
    rel = plane.propose_relation(
        source_ref="concept.existing", target_ref=new.payload["id"], provenance=PROV
    )
    assert rel.payload["source_ref"] == "concept.existing"


def test_w_unsupported_knowledge_types_are_rejected(plane: CognitivePlane) -> None:
    a = plane.propose_concept(canonical_name="A", provenance=PROV).payload["id"]
    b = plane.propose_concept(canonical_name="B", provenance=PROV).payload["id"]
    with pytest.raises(CandidateError, match="relation_type"):
        plane.propose_relation(
            source_ref=a, target_ref=b, relation_type="CAUSES_OBVIOUSLY", provenance=PROV
        )
    with pytest.raises(CandidateError, match="stance"):
        plane.add_evidence(target_ref=a, summary="x", stance="AGREES_A_LOT", provenance=PROV)


def test_x_principles_are_not_auto_creatable() -> None:
    """Automatic growth is for low-risk objects. A Principle is not one, and
    the way to guarantee that is for no capability to produce one."""
    assert CandidateKind.GALAXY_PROMOTION not in AUTO_CREATABLE_KINDS
    assert not any("principle" in name for name in CAPABILITIES)
    assert not any("promote" in name for name in CAPABILITIES if "propose" not in name)


def test_y_status_transitions_are_governed(tmp_path: Path) -> None:
    store = KnowledgeCandidateStore(persist=True, persist_dir=tmp_path / "c")
    plane = CognitivePlane(
        UniverseRef.default(), candidates=store, growth=GrowthEventStore(persist=False)
    )
    cand = plane.propose_concept(canonical_name="Pricing", provenance=PROV)

    approved = approve_candidate(store, cand.id, approved_by="wade")
    assert approved.status == "CONFIRMED"
    assert approved.metadata["approved_by"] == "wade"

    # Terminal. Re-deciding is a governance change, not a write.
    with pytest.raises(CandidateError, match="illegal transition"):
        store.set_status(cand.id, "REJECTED")

    # An unattributed approval is not one.
    other = plane.propose_concept(canonical_name="Churn", provenance=PROV)
    with pytest.raises(CandidateError, match="approved_by"):
        approve_candidate(store, other.id, approved_by="  ")
    rejected = reject_candidate(store, other.id, rejected_by="wade", reason="duplicate")
    assert rejected.status == "REJECTED"
    assert rejected.metadata["rejection_reason"] == "duplicate"


def test_z_history_is_append_only(tmp_path: Path) -> None:
    """A status change must add a line, never edit one — the audit trail is
    the only reason to trust the status."""
    store = KnowledgeCandidateStore(persist=True, persist_dir=tmp_path / "c")
    plane = CognitivePlane(
        UniverseRef.default(), candidates=store, growth=GrowthEventStore(persist=False)
    )
    cand = plane.propose_concept(canonical_name="Retention", provenance=PROV)
    approve_candidate(store, cand.id, approved_by="wade")

    lines = (tmp_path / "c" / "candidates.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2
    assert json.loads(lines[0])["status"] == "CANDIDATE"
    assert json.loads(lines[1])["status"] == "CONFIRMED"

    reloaded = KnowledgeCandidateStore(persist=True, persist_dir=tmp_path / "c")
    assert reloaded.get(cand.id).status == "CONFIRMED", "last write wins on replay"


# =====================================================================
# 6. Galaxy governance
# =====================================================================


def test_aa_galaxy_promotion_needs_a_human(tmp_path: Path) -> None:
    """Sai may notice that Finance looks like a domain. It may not decide."""
    store = KnowledgeCandidateStore(persist=True, persist_dir=tmp_path / "c")
    plane = CognitivePlane(
        UniverseRef.default(), candidates=store, growth=GrowthEventStore(persist=False)
    )
    proposal = plane.propose_galaxy_promotion(
        label="Finance", rationale="six related concepts appeared over three weeks", provenance=PROV
    )
    assert proposal.kind == CandidateKind.GALAXY_PROMOTION
    assert proposal.status == "CANDIDATE"
    assert proposal.payload["proposed_galaxy_id"] == "galaxy.finance"

    # Still not in the universe.
    assert PersonalUniverse.resolve(plane.ref).galaxy("galaxy.finance") is None

    # And there is no capability that would put it there.
    for name in CAPABILITIES:
        assert "approve" not in name and "activate" not in name

    approved = approve_candidate(store, proposal.id, approved_by="wade")
    assert approved.status == "CONFIRMED"


def test_ab_no_invented_maturity_numbers(plane: CognitivePlane) -> None:
    """A percentage nobody can derive from the data is a lie with a decimal
    point. GrowthDelta carries counts only."""
    proposal = plane.propose_galaxy_promotion(
        label="Finance", rationale="clustered", provenance=PROV
    )
    assert "maturity" not in json.dumps(proposal.payload).lower()
    assert all(
        GrowthDelta.model_fields[f].annotation is int for f in GrowthDelta.model_fields
    )


def test_ac_a_galaxy_promotion_requires_a_rationale(plane: CognitivePlane) -> None:
    with pytest.raises(CandidateError, match="rationale"):
        plane.propose_galaxy_promotion(label="Finance", rationale="", provenance=PROV)


# =====================================================================
# 7. GrowthDelta
# =====================================================================


def test_ad_growth_delta_counts_what_actually_happened(plane: CognitivePlane) -> None:
    a = plane.propose_concept(canonical_name="Anchoring", provenance=PROV)
    b = plane.propose_concept(canonical_name="Framing", provenance=PROV)
    plane.propose_relation(source_ref=a.payload["id"], target_ref=b.payload["id"], provenance=PROV)
    plane.add_evidence(target_ref=a.payload["id"], summary="observed twice", provenance=PROV)
    plane.add_evidence(
        target_ref=b.payload["id"], summary="did not hold", stance="CHALLENGES", provenance=PROV
    )
    plane.strengthen(target_ref=a.payload["id"], provenance=PROV)

    delta = plane.delta
    assert delta.concepts_added == 2
    assert delta.relations_added == 1
    assert delta.evidence_added == 2
    assert delta.concepts_challenged == 1
    assert delta.concepts_strengthened == 1


def test_ae_a_failed_write_does_not_count_as_growth(plane: CognitivePlane) -> None:
    """The reason the delta is accumulated from writes instead of authored."""
    plane.propose_concept(canonical_name="Real", provenance=PROV)
    with pytest.raises(CandidateError):
        plane.propose_relation(source_ref="nope", target_ref="also_nope", provenance=PROV)
    with pytest.raises(CandidateError):
        plane.propose_concept(canonical_name="", provenance=PROV)

    assert plane.delta.concepts_added == 1
    assert plane.delta.relations_added == 0


def test_af_recorded_growth_is_checkable_against_the_candidates(tmp_path: Path) -> None:
    store = KnowledgeCandidateStore(persist=True, persist_dir=tmp_path / "c")
    growth = GrowthEventStore(persist=True, persist_dir=tmp_path / "g")
    plane = CognitivePlane(
        UniverseRef.default(), candidates=store, growth=growth, run_id="run_af"
    )
    plane.propose_concept(canonical_name="Cohort", provenance=PROV)
    plane.propose_concept(canonical_name="Churn", provenance=PROV)
    event = plane.record_growth(summary="from one conversation")

    assert event.delta.concepts_added == 2
    assert len(event.candidate_ids) == 2
    for cid in event.candidate_ids:
        assert store.get(cid) is not None, "the delta must name rows that exist"
    assert growth.total_for(plane.ref).concepts_added == 2


def test_ag_recording_nothing_is_still_an_answer(plane: CognitivePlane) -> None:
    event = plane.record_growth(summary="quiet run")
    assert event.delta.is_empty()
    assert event.delta.total() == 0


# =====================================================================
# 8. Backwards compatibility
# =====================================================================


def test_ah_nothing_new_is_written_to_existing_stores(tmp_path: Path) -> None:
    """The cognitive plane must not have touched Memory, Knowledge bundles or
    Personal Context — the stores real user data already lives in."""
    plane = CognitivePlane(
        UniverseRef.default(),
        candidates=KnowledgeCandidateStore(persist=True, persist_dir=tmp_path / "cognition"),
        growth=GrowthEventStore(persist=True, persist_dir=tmp_path / "cognition"),
    )
    plane.propose_concept(canonical_name="Isolated", provenance=PROV)
    plane.record_growth()

    written = {p.name for p in (tmp_path / "cognition").iterdir()}
    assert written == {"candidates.jsonl", "growth.jsonl"}
    assert not (tmp_path / "memory").exists()
    assert not (tmp_path / "knowledge").exists()


def test_ai_existing_knowledge_scope_contract_is_untouched() -> None:
    """LIVING-001 adds a container above bundles; it must not redefine the
    bundle scope vocabulary underneath them."""
    assert {k.value for k in KnowledgeScopeKind} == {"workspace", "knowledge_pack", "staging"}
    scope = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=DEFAULT_WORKSPACE_ID)
    assert scope.id == DEFAULT_WORKSPACE_ID


def test_aj_candidate_store_survives_a_corrupt_line(tmp_path: Path) -> None:
    """Same contract as every other JSONL store here: partial and observable,
    never 'there is no data'."""
    path = tmp_path / "c"
    path.mkdir()
    good = KnowledgeCandidate(
        kind=CandidateKind.CONCEPT, owner=UniverseRef.default(), title="fine"
    )
    (path / "candidates.jsonl").write_text(
        json.dumps(good.to_safe_dict(), ensure_ascii=False) + "\n{ not json\n",
        encoding="utf-8",
    )
    store = KnowledgeCandidateStore(persist=True, persist_dir=path)
    assert store.stats()["candidates"] == 1
    assert store.stats()["skipped_lines"] == 1
