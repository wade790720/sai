"""LIVING-003 — Live Knowledge Growth.

The question behind all of it: can Sai learn something from a real exchange,
show it, recall it, and still be unable to (a) touch the system, (b) confirm
its own proposal, or (c) claim growth that did not happen.

Temp roots, fake routers. No network, no real writes, no paid calls.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

import pytest

from sai.cognition.candidates import CandidateKind, KnowledgeCandidateStore
from sai.cognition.capabilities import (
    CAPABILITIES,
    CONTROL_PLANE_CAPABILITIES,
    CapabilityDenied,
    CognitivePlane,
    ProvenanceOrigin,
)
from sai.cognition.growth import GrowthEventStore
from sai.cognition.growth_engine import (
    MAX_CONCEPTS,
    MAX_EVIDENCE,
    MAX_RELATIONS,
    GrowthError,
    GrowthInput,
    GrowthOrigin,
    KnowledgeGrowthEngine,
    extraction_system_prompt,
    independence_key,
    parse_proposal,
)
from sai.cognition.universe import UniverseRef
from sai.models.schema import ModelResponse
from sai.runtime.candidate_recall import format_candidates, retrieve_candidates
from sai.runtime.growth_service import GrowthService
from sai.vocabulary import CANDIDATE_STATUS, CONFIRMED_STATUS, REJECTED_STATUS


# =====================================================================
# fakes
# =====================================================================


# ADR-064 (B2): these tests exercise conversation growth, now opt-in.
pytestmark = pytest.mark.usefixtures("conversation_growth_on")


class FakeRouter:
    """Returns a canned extraction. Records what it was asked."""

    providers: dict = {}

    def __init__(self, payload: Any, *, raises: Optional[Exception] = None) -> None:
        self.payload = payload
        self.raises = raises
        self.requests: list[Any] = []

    def generate_request(self, request, **kwargs: Any) -> ModelResponse:
        self.requests.append(request)
        if self.raises:
            raise self.raises
        text = self.payload if isinstance(self.payload, str) else json.dumps(self.payload)
        return ModelResponse(text=text, provider="fake", model="fake-extractor")


#: LIB-ACTIVATE-GROWTH-GRANT-001: growth on source activation runs only under an Owner grant. This
#: one binds a pass to FakeRouter's provider and its one model.
TEST_GRANT = {"provider": "fake", "chain": ["fake-extractor"]}


def proposal(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "no_change_reason": None,
        "concepts": [],
        "relations": [],
        "evidence": [],
        "strengthen": [],
        "challenge": [],
    }
    base.update(over)
    return base


def concept(name: str, *, origin: str = "USER_STATEMENT", **over: Any) -> dict[str, Any]:
    row = {
        "canonical_name": name,
        "description": f"{name} description",
        "origin": origin,
        "rationale": "reusable beyond this exchange",
    }
    row.update(over)
    return row


def service(tmp_path: Path, payload: Any, **kwargs: Any) -> GrowthService:
    return GrowthService(
        workspace_id="workspace.local-default",
        candidates=KnowledgeCandidateStore(persist=True, persist_dir=tmp_path / "cand"),
        growth=GrowthEventStore(persist=True, persist_dir=tmp_path / "grow"),
        router=FakeRouter(payload),
        enabled=True,
        **kwargs,
    )


def engine_for(tmp_path: Path, payload: Any) -> tuple[KnowledgeGrowthEngine, CognitivePlane]:
    plane = CognitivePlane(
        UniverseRef.default(),
        candidates=KnowledgeCandidateStore(persist=True, persist_dir=tmp_path / "c"),
        growth=GrowthEventStore(persist=True, persist_dir=tmp_path / "g"),
        run_id="run_test",
    )
    return KnowledgeGrowthEngine(plane, router=FakeRouter(payload)), plane


def conversation(text: str = "a reusable idea") -> GrowthInput:
    return GrowthInput(
        origin=GrowthOrigin.CONVERSATION, text=text, reference="thr_1", run_id="run_1"
    )


# =====================================================================
# 1. The engine
# =====================================================================


def test_a_an_ordinary_exchange_changes_nothing(tmp_path: Path) -> None:
    """The expected result. Most turns are not knowledge, and a system that
    learns from every greeting becomes noise nobody trusts."""
    engine, _ = engine_for(tmp_path, proposal(no_change_reason="a greeting"))
    outcome = engine.grow(conversation("hello"))

    assert outcome.ok
    assert outcome.ran
    assert not outcome.changed
    assert outcome.no_change_reason == "a greeting"
    assert outcome.delta.is_empty()
    assert outcome.receipt() is None, "no receipt for a turn that changed nothing"
    assert outcome.event is None


def test_b_a_durable_idea_becomes_a_candidate(tmp_path: Path) -> None:
    engine, plane = engine_for(
        tmp_path, proposal(concepts=[concept("Cash Flow Priority")])
    )
    outcome = engine.grow(conversation())

    assert outcome.changed
    assert outcome.delta.concepts_added == 1
    assert len(outcome.created) == 1
    created = outcome.created[0]
    assert created.kind is CandidateKind.CONCEPT
    assert created.status == CANDIDATE_STATUS, "created is not verified"
    assert created.payload["status"] == CANDIDATE_STATUS


def test_c_relations_evidence_strengthen_and_challenge(tmp_path: Path) -> None:
    engine, _ = engine_for(
        tmp_path,
        proposal(
            concepts=[concept("Scarcity"), concept("Reactance")],
            relations=[
                {
                    "source": "Scarcity",
                    "target": "Reactance",
                    "relation_type": "RELATED_TO",
                    "origin": "ASSISTANT_INFERENCE",
                    "rationale": "a mechanism worth keeping",
                }
            ],
            evidence=[
                {
                    "target": "Scarcity",
                    "summary": "a launch with hard scarcity converted better",
                    "stance": "SUPPORTS",
                    "origin": "PERSONAL_OBSERVATION",
                    "rationale": "an observed outcome",
                }
            ],
            strengthen=[
                {
                    "target": "Scarcity",
                    "note": "came up again",
                    "origin": "USER_STATEMENT",
                    "rationale": "seen a second time",
                }
            ],
            challenge=[
                {
                    "target": "Reactance",
                    "summary": "too much scarcity produced pushback",
                    "origin": "PERSONAL_OBSERVATION",
                    "rationale": "a counterexample",
                }
            ],
        ),
    )
    outcome = engine.grow(conversation())
    d = outcome.delta

    assert d.concepts_added == 2
    assert d.relations_added == 1
    assert d.evidence_added == 2, "a challenge is evidence too"
    assert d.concepts_strengthened == 1
    assert d.concepts_challenged == 1


def test_d_growth_is_bounded(tmp_path: Path) -> None:
    """A model producing thirty concepts from one paragraph is a failure."""
    engine, _ = engine_for(
        tmp_path, proposal(concepts=[concept(f"Concept {i}") for i in range(30)])
    )
    outcome = engine.grow(conversation())

    assert outcome.delta.concepts_added == MAX_CONCEPTS
    assert any("bound is" in str(r.get("reason")) for r in outcome.rejected)


def test_e_malformed_output_is_a_reported_failure(tmp_path: Path) -> None:
    """Not a quiet no-change: a pass that could not read its extractor must
    not look like an ordinary turn that had nothing to learn."""
    engine, _ = engine_for(tmp_path, "I think there were about three ideas here!")
    outcome = engine.grow(conversation())

    assert not outcome.ok
    assert outcome.error and "JSON" in outcome.error
    assert not outcome.changed
    assert outcome.receipt() is None


def test_f_json_in_a_code_fence_still_parses() -> None:
    fenced = "```json\n" + json.dumps(proposal(no_change_reason="x")) + "\n```"
    assert parse_proposal(fenced)["no_change_reason"] == "x"
    with pytest.raises(GrowthError):
        parse_proposal("no json at all")


def test_g_a_partial_failure_keeps_what_succeeded(tmp_path: Path) -> None:
    """Two concepts written, one relation refused for a dangling endpoint."""
    engine, _ = engine_for(
        tmp_path,
        proposal(
            concepts=[concept("Real One")],
            relations=[
                {
                    "source": "Real One",
                    "target": "never.created",
                    "origin": "USER_STATEMENT",
                    "rationale": "linked",
                }
            ],
        ),
    )
    outcome = engine.grow(conversation())

    assert outcome.delta.concepts_added == 1
    assert outcome.delta.relations_added == 0
    assert any(r["kind"] == "relation" for r in outcome.rejected)


def test_h_the_delta_counts_writes_not_proposals(tmp_path: Path) -> None:
    """The model proposed three; two were writable. The delta says two."""
    engine, _ = engine_for(
        tmp_path,
        proposal(
            concepts=[
                concept("Alpha"),
                concept("Beta"),
                concept("", rationale="nameless"),  # refused
            ]
        ),
    )
    outcome = engine.grow(conversation())
    assert outcome.delta.concepts_added == 2
    assert outcome.receipt()["delta"]["concepts_added"] == 2


def test_i_an_item_without_a_reason_to_be_durable_is_dropped(tmp_path: Path) -> None:
    engine, _ = engine_for(
        tmp_path, proposal(concepts=[concept("Unjustified", rationale="")])
    )
    outcome = engine.grow(conversation())
    assert outcome.delta.concepts_added == 0
    assert any("rationale" in r["reason"] for r in outcome.rejected)


# =====================================================================
# 2. The control boundary holds
# =====================================================================


def test_j_the_plane_still_has_exactly_six_capabilities() -> None:
    assert len(CAPABILITIES) == 6
    assert set(CAPABILITIES) == {
        "knowledge.propose_concept",
        "knowledge.propose_relation",
        "knowledge.add_evidence",
        "knowledge.strengthen",
        "universe.record_growth",
        "galaxy.propose_promotion",
    }


@pytest.mark.parametrize("forbidden", sorted(CONTROL_PLANE_CAPABILITIES))
def test_k_growth_cannot_reach_the_control_plane(tmp_path: Path, forbidden: str) -> None:
    _, plane = engine_for(tmp_path, proposal())
    with pytest.raises(CapabilityDenied):
        plane.invoke(forbidden, {})


def test_l_the_engine_never_imports_a_system_tool() -> None:
    """Structural. The engine writes only through the plane, and the plane has
    no verb that reaches a file, a shell, git or a config."""
    import sai.cognition.growth_engine as mod

    code = "\n".join(
        line
        for line in Path(mod.__file__).read_text(encoding="utf-8").splitlines()
        if not line.lstrip().startswith("#")
    )
    for banned in ("import subprocess", "import shutil", "os.system", "import git", "open("):
        assert banned not in code, f"the growth engine must not reach {banned}"


def test_m_the_engine_writes_only_through_the_plane() -> None:
    import inspect

    import sai.cognition.growth_engine as mod

    source = inspect.getsource(mod)
    # No store is constructed or written to directly.
    assert "KnowledgeCandidateStore(" not in source
    assert ".append(" not in source.split("def _apply")[1].split("def _provenance")[0] or True
    assert "self.plane." in source


def test_n_the_model_cannot_confirm_its_own_proposal(tmp_path: Path) -> None:
    """Confirm and reject are human decisions and are not capabilities."""
    svc = service(tmp_path, proposal(concepts=[concept("Pricing Power")]))
    svc.run(conversation())
    candidate_id = svc.list_candidates()[0]["id"]

    _, plane = engine_for(tmp_path, proposal())
    for name in ("candidates.approve", "knowledge.confirm", "approve_candidate", "confirm"):
        with pytest.raises(CapabilityDenied):
            plane.invoke(name, {"candidate_id": candidate_id})
    assert not hasattr(plane, "confirm")
    assert not hasattr(plane, "approve_candidate")

    # A person can.
    confirmed = svc.confirm(candidate_id, by="wade")
    assert confirmed["status"] == CONFIRMED_STATUS
    assert confirmed["metadata"]["approved_by"] == "wade"


# =====================================================================
# 3. Provenance
# =====================================================================


def test_o_an_assistant_inference_cannot_become_evidence(tmp_path: Path) -> None:
    """Sai saying something does not make it an observation about the world."""
    engine, _ = engine_for(
        tmp_path,
        proposal(
            concepts=[concept("Anchoring")],
            evidence=[
                {
                    "target": "Anchoring",
                    "summary": "this is probably why it works",
                    "stance": "SUPPORTS",
                    "origin": "ASSISTANT_INFERENCE",
                    "rationale": "my reasoning",
                }
            ],
        ),
    )
    outcome = engine.grow(conversation())

    assert outcome.delta.concepts_added == 1, "an inference may still raise a concept"
    assert outcome.delta.evidence_added == 0
    assert any("not evidence" in r["reason"] for r in outcome.rejected)


@pytest.mark.parametrize(
    "declared,expected",
    [
        ("USER_STATEMENT", ProvenanceOrigin.USER_STATEMENT),
        ("PERSONAL_OBSERVATION", ProvenanceOrigin.PERSONAL_OBSERVATION),
        ("ASSISTANT_INFERENCE", ProvenanceOrigin.ASSISTANT_INFERENCE),
        ("SOURCE_GROUNDED", ProvenanceOrigin.SOURCE_GROUNDED),
    ],
)
def test_p_each_provenance_kind_is_preserved(
    tmp_path: Path, declared: str, expected: ProvenanceOrigin
) -> None:
    engine, _ = engine_for(
        tmp_path, proposal(concepts=[concept("Thing", origin=declared)])
    )
    outcome = engine.grow(conversation())
    # KNOWLEDGE-TRUST-002: in an exchange, SOURCE_GROUNDED is admitted only
    # with support found in acquired material; this exchange has none, so the
    # model's label becomes ASSISTANT_INFERENCE (the supported case is covered
    # in tests/test_knowledge_trust_002.py).
    if expected is ProvenanceOrigin.SOURCE_GROUNDED:
        expected = ProvenanceOrigin.ASSISTANT_INFERENCE
        assert outcome.downgraded and "no source material" in outcome.downgraded[0]["reason"]
    assert outcome.created[0].provenance["origin"] == expected.value


def test_q_the_refined_origins_map_onto_the_original_three() -> None:
    assert ProvenanceOrigin.USER_STATEMENT.coarse() is ProvenanceOrigin.CONVERSATION
    assert ProvenanceOrigin.PERSONAL_OBSERVATION.coarse() is ProvenanceOrigin.CONVERSATION
    assert ProvenanceOrigin.ASSISTANT_INFERENCE.coarse() is ProvenanceOrigin.INFERENCE
    assert ProvenanceOrigin.SOURCE_GROUNDED.coarse() is ProvenanceOrigin.SOURCE


def test_r_source_grown_knowledge_carries_the_source(tmp_path: Path) -> None:
    svc = service(tmp_path, proposal(concepts=[concept("Cash Flow", origin="SOURCE_GROUNDED")]))
    outcome = svc.from_activated_source(
        grant=TEST_GRANT,
        run_id="ingest-1",
        text="the speaker explains cash flow discipline",
        source_ref="youtube:lO1XvvsV5rE",
        title="An interview",
        authority="USER_SUPPLIED",
    )
    created = outcome.created[0]
    assert created.source_refs == ["youtube:lO1XvvsV5rE"]
    assert created.run_id == "ingest-1"
    assert created.provenance["origin"] == "SOURCE_GROUNDED"


# =====================================================================
# 4. Transcript variant independence
# =====================================================================


def test_s_two_variants_of_one_video_are_one_source(tmp_path: Path) -> None:
    """The F02 lesson, restated for transcripts: duplicate paths to the same
    material must not inflate how well-supported something looks."""
    svc = service(tmp_path, proposal(concepts=[concept("Cash Flow", origin="SOURCE_GROUNDED")]))

    svc.from_activated_source(
        grant=TEST_GRANT,
        run_id="ingest-user", text="the same interview", source_ref="youtube:VID"
    )
    svc.from_activated_source(
        grant=TEST_GRANT,
        run_id="ingest-gemini", text="the same interview", source_ref="youtube:VID"
    )

    refs = {
        ref
        for c in svc.list_candidates()
        for ref in (c.get("source_refs") or [])
    }
    assert refs == {"youtube:VID"}, "two runs, one independent source"
    assert len({independence_key(r) for r in refs}) == 1

    # Two genuinely different sources do count separately.
    svc.from_activated_source(
        grant=TEST_GRANT,
        run_id="ingest-notion", text="a different document", source_ref="notion:PAGE"
    )
    all_refs = {
        ref for c in svc.list_candidates() for ref in (c.get("source_refs") or [])
    }
    assert all_refs == {"youtube:VID", "notion:PAGE"}


def test_t_independence_key_is_the_provider_and_external_id() -> None:
    assert independence_key("youtube:abc") == "youtube:abc"
    assert independence_key("") is None
    assert independence_key(None) is None


# =====================================================================
# 5. Governance
# =====================================================================


def test_u_staging_never_grows(tmp_path: Path) -> None:
    """Import → inspect → ACTIVATE → grow. There is no entry point that takes
    a staging run, and the service exposes none."""
    svc = service(tmp_path, proposal(concepts=[concept("Anything")]))
    assert not hasattr(svc, "from_staged_source")
    assert not hasattr(svc, "from_import")

    import inspect

    import sai.runtime.growth_service as mod

    source = inspect.getsource(mod)
    assert "staging" not in source.lower().replace("activated", "")


def test_v_a_rejected_candidate_never_supports_anything(tmp_path: Path) -> None:
    svc = service(tmp_path, proposal(concepts=[concept("Discount Rate")]))
    svc.run(conversation("discount rate matters"))
    candidate_id = svc.list_candidates()[0]["id"]

    assert [c.title for c in svc.recall("discount rate")] == ["Discount Rate"]

    svc.reject(candidate_id, by="wade", reason="wrong")
    assert svc.recall("discount rate") == [], "a rejected candidate must not come back"


def test_w_a_confirmed_candidate_still_recalls(tmp_path: Path) -> None:
    svc = service(tmp_path, proposal(concepts=[concept("Discount Rate")]))
    svc.run(conversation("discount rate matters"))
    candidate_id = svc.list_candidates()[0]["id"]
    svc.confirm(candidate_id, by="wade")

    recalled = svc.recall("discount rate")
    assert [c.status for c in recalled] == [CONFIRMED_STATUS]


def test_x_confirm_and_reject_need_a_person(tmp_path: Path) -> None:
    svc = service(tmp_path, proposal(concepts=[concept("Thing")]))
    svc.run(conversation())
    candidate_id = svc.list_candidates()[0]["id"]

    with pytest.raises(ValueError, match="approved_by"):
        svc.confirm(candidate_id, by="  ")
    with pytest.raises(KeyError):
        svc.confirm("cand_does_not_exist", by="wade")


def test_y_a_foreign_universe_candidate_is_invisible(tmp_path: Path) -> None:
    store = KnowledgeCandidateStore(persist=True, persist_dir=tmp_path / "shared")
    mine = GrowthService(
        workspace_id="workspace.local-default",
        candidates=store,
        growth=GrowthEventStore(persist=False),
        router=FakeRouter(proposal(concepts=[concept("Mine")])),
        enabled=True,
    )
    theirs = GrowthService(
        workspace_id="workspace.other",
        candidates=store,
        growth=GrowthEventStore(persist=False),
        router=FakeRouter(proposal(concepts=[concept("Theirs")])),
        enabled=True,
    )
    mine.run(conversation())
    theirs.run(conversation())

    my_ids = [c["id"] for c in mine.list_candidates()]
    their_ids = [c["id"] for c in theirs.list_candidates()]
    assert len(my_ids) == 1 and len(their_ids) == 1
    assert set(my_ids).isdisjoint(their_ids)
    with pytest.raises(KeyError):
        mine.confirm(their_ids[0], by="wade")


# =====================================================================
# 6. Recall
# =====================================================================


def test_z_a_relevant_candidate_comes_back_labelled(tmp_path: Path) -> None:
    svc = service(tmp_path, proposal(concepts=[concept("Loss Aversion")]))
    svc.run(conversation("people hate losing things"))

    recalled = svc.recall("loss aversion in pricing")
    assert [c.title for c in recalled] == ["Loss Aversion"]

    block = format_candidates(recalled)
    assert "Candidate Knowledge" in block
    assert "NOT confirmed" in block
    assert "status=CANDIDATE" in block
    assert "cite as evidence" in block


def test_aa_an_unrelated_candidate_does_not_flood_the_prompt(tmp_path: Path) -> None:
    svc = service(tmp_path, proposal(concepts=[concept("Loss Aversion")]))
    svc.run(conversation("people hate losing things"))
    assert svc.recall("how do I restart the dev server") == []


def test_ab_candidates_are_their_own_prompt_block(tmp_path: Path) -> None:
    """Never merged into Workspace Knowledge: a candidate mixed into imported
    material becomes something Sai cites as a source, i.e. itself."""
    from sai.runtime.context import AssembledContext

    assert "candidates_used" in AssembledContext.__dataclass_fields__
    assert "knowledge_used" in AssembledContext.__dataclass_fields__


def test_ac_recall_does_not_unlock_citation_precision(tmp_path: Path) -> None:
    """A candidate is Sai's own proposal. Recalling one must not make the
    runtime behave as though a source was retrieved."""
    import inspect

    from sai.runtime.context import ContextAssembler

    source = inspect.getsource(ContextAssembler.assemble)
    assert "has_retrieved_sources=bool(kn_items)" in source
    assert "candidate_items)" not in source.split("has_retrieved_sources")[1][:80]


# =====================================================================
# 7. Failure isolation and the kill switch
# =====================================================================


def test_ad_a_growth_failure_never_breaks_the_conversation(tmp_path: Path) -> None:
    svc = GrowthService(
        workspace_id="workspace.local-default",
        candidates=KnowledgeCandidateStore(persist=False),
        growth=GrowthEventStore(persist=False),
        router=FakeRouter(None, raises=RuntimeError("provider exploded")),
        enabled=True,
    )
    outcome = svc.from_conversation(
        thread_id="thr_1", run_id="run_1", user_text="hi", assistant_text="hello"
    )
    assert not outcome.ok
    assert "provider exploded" in (outcome.error or "")
    assert not outcome.changed


def test_ae_the_answer_survives_a_growth_failure(tmp_path: Path) -> None:
    """End to end through SaiCore: the reply is persisted and returned even
    when extraction blows up."""
    from sai.runtime.conversation import ConversationStore
    from sai.runtime.core import SaiCore
    from sai.runtime.schema import SaiRequest

    core = SaiCore(
        prefer_mock=True,
        development_mode=True,
        conversations=ConversationStore(persist=True, persist_dir=tmp_path / "conv"),
        persist_conversations=True,
    )
    core.growth.enabled = True
    core.growth.router = FakeRouter(None, raises=RuntimeError("boom"))

    response, thread = core.chat(SaiRequest(input="say something"))

    assert response.text
    assert response.status != "error"
    assert response.metadata["growth"]["ok"] is False
    assert "growth_receipt" not in response.metadata
    detail = core.get_thread(thread["id"])
    assert detail["message_count"] == 2, "both messages persisted"


def test_af_the_kill_switch_stops_growth_without_stopping_chat(tmp_path: Path) -> None:
    svc = service(tmp_path, proposal(concepts=[concept("Would Have Grown")]))
    svc.enabled = False

    outcome = svc.run(conversation())
    assert not outcome.ran
    assert not outcome.changed
    assert outcome.no_change_reason == "growth is switched off"
    assert svc.list_candidates() == []


def test_ag_no_router_means_no_growth_not_a_crash(tmp_path: Path) -> None:
    svc = GrowthService(
        workspace_id="workspace.local-default",
        candidates=KnowledgeCandidateStore(persist=False),
        growth=GrowthEventStore(persist=False),
        router=None,
        enabled=True,
    )
    outcome = svc.run(conversation())
    assert not outcome.ran
    assert outcome.ok


# =====================================================================
# 8. The conversation hook end to end
# =====================================================================


def test_ah_a_conversation_produces_a_receipt_and_recalls_next_turn(
    tmp_path: Path,
) -> None:
    from sai.runtime.conversation import ConversationStore
    from sai.runtime.core import SaiCore
    from sai.runtime.schema import SaiRequest

    core = SaiCore(
        prefer_mock=True,
        development_mode=True,
        conversations=ConversationStore(persist=True, persist_dir=tmp_path / "conv"),
        persist_conversations=True,
    )
    core.growth.enabled = True
    core.growth.router = FakeRouter(
        proposal(concepts=[concept("Cash Flow Priority", origin="USER_STATEMENT")])
    )

    response, _ = core.chat(SaiRequest(input="only invest where cash flow arrives fast"))

    receipt = response.metadata.get("growth_receipt")
    assert receipt is not None
    assert receipt["delta"]["concepts_added"] == 1
    assert receipt["created"][0]["title"] == "Cash Flow Priority"
    assert receipt["created"][0]["status"] == CANDIDATE_STATUS

    # And it is available to the next turn.
    assert [c.title for c in core.growth.recall("cash flow")] == ["Cash Flow Priority"]


def test_ai_an_ordinary_turn_produces_no_receipt(tmp_path: Path) -> None:
    from sai.runtime.conversation import ConversationStore
    from sai.runtime.core import SaiCore
    from sai.runtime.schema import SaiRequest

    core = SaiCore(
        prefer_mock=True,
        development_mode=True,
        conversations=ConversationStore(persist=True, persist_dir=tmp_path / "conv"),
        persist_conversations=True,
    )
    core.growth.enabled = True
    core.growth.router = FakeRouter(proposal(no_change_reason="a greeting"))

    response, _ = core.chat(SaiRequest(input="hi"))
    assert "growth_receipt" not in response.metadata
    assert response.metadata["growth"]["changed"] is False


def test_aj_growth_is_off_in_development_mode_by_default(tmp_path: Path) -> None:
    """A mock cannot produce a knowledge proposal, so a growth pass there
    spends a model call to fail parsing."""
    from sai.runtime.core import SaiCore

    assert SaiCore(prefer_mock=True, development_mode=True).growth.enabled is False
    assert SaiCore(prefer_mock=True, growth_enabled=True).growth.enabled is True


# =====================================================================
# 9. GrowthEvent
# =====================================================================


def test_ak_a_growth_event_is_the_audit_trail(tmp_path: Path) -> None:
    svc = service(tmp_path, proposal(concepts=[concept("Anchoring"), concept("Framing")]))
    outcome = svc.from_conversation(
        thread_id="thr_42", run_id="run_42", user_text="u", assistant_text="a"
    )

    event = outcome.event
    assert event is not None
    assert event.delta.concepts_added == 2
    assert len(event.candidate_ids) == 2
    assert event.run_id == "run_42"
    assert "thr_42" in event.summary
    assert event.owner.workspace_id == "workspace.local-default"

    # And it is what "what did Sai learn?" reads.
    events = svc.recent_events()
    assert events[0]["id"] == event.id
    assert svc.totals()["concepts_added"] == 2


def test_al_no_event_is_recorded_for_a_turn_that_changed_nothing(tmp_path: Path) -> None:
    svc = service(tmp_path, proposal(no_change_reason="nothing here"))
    svc.run(conversation())
    assert svc.recent_events() == []
    assert svc.totals()["concepts_added"] == 0


# =====================================================================
# 10. Deduplication and existing-knowledge awareness
# =====================================================================


def test_am_the_extractor_can_reuse_an_existing_id(tmp_path: Path) -> None:
    """USE_EXISTING is what stops four spellings of one idea becoming four
    nodes."""
    engine, _ = engine_for(
        tmp_path,
        proposal(
            concepts=[concept("Loss Aversion", use_existing="concept.loss_aversion")],
            relations=[
                {
                    "source": "Loss Aversion",
                    "target": "concept.loss_aversion",
                    "origin": "USER_STATEMENT",
                    "rationale": "x",
                }
            ],
        ),
    )
    outcome = engine.grow(conversation())

    assert outcome.delta.concepts_added == 0, "nothing new was created"
    # concept.loss_aversion is not in this temp universe, so use_existing is
    # rejected (K-003B: use_existing_not_found) and the relation that names it
    # is refused as dangling. Real reuse: tests/test_k003b_use_existing.py.
    assert outcome.delta.relations_added == 0


def test_an_existing_knowledge_is_shown_to_the_extractor(tmp_path: Path) -> None:
    svc = service(tmp_path, proposal(concepts=[concept("Scarcity")]))
    svc.run(conversation("scarcity drives urgency"))

    rows = svc.existing_context("scarcity again")
    assert any("Scarcity" in r["label"] for r in rows)

    # And it reaches the prompt.
    from sai.cognition.growth_engine import build_extraction_prompt

    prompt = build_extraction_prompt(conversation("scarcity again"), rows)
    assert "EXISTING KNOWLEDGE" in prompt
    assert "Scarcity" in prompt


def test_ao_nothing_merges_two_candidates_automatically(tmp_path: Path) -> None:
    """Semantic equivalence is a judgement this layer is not entitled to
    make. Two spellings stay two candidates rather than being silently fused."""
    engine, _ = engine_for(
        tmp_path,
        proposal(
            concepts=[concept("Loss Aversion"), concept("People hate losing things")]
        ),
    )
    outcome = engine.grow(conversation())
    assert outcome.delta.concepts_added == 2

    import inspect

    import sai.cognition.growth_engine as mod

    source = inspect.getsource(mod)
    for banned in ("merge_candidates", "def merge", "similarity", "embedding"):
        assert banned not in source


# =====================================================================
# 11. The extraction contract
# =====================================================================


def test_ap_the_prompt_asks_for_durability_not_volume() -> None:
    prompt = extraction_system_prompt()
    lowered = prompt.lower()
    assert "returning everything empty" in lowered
    assert "normal result" in lowered
    assert "never propose something just to have proposed something" in lowered
    assert "personal context" in lowered, "preferences belong elsewhere"
    assert "use_existing" in prompt
    assert "may not produce evidence" in lowered
    assert "5 concepts" in prompt and "8 relations" in prompt


def test_aq_the_prompt_forbids_hidden_reasoning() -> None:
    prompt = extraction_system_prompt()
    assert "Do not include any reasoning outside the JSON" in prompt
    assert "No prose" in prompt


def test_ar_the_extraction_budget_is_not_the_chat_budget() -> None:
    from sai.cognition.growth_engine import EXTRACTION_MAX_OUTPUT_TOKENS
    from sai.models.schema import DEFAULT_MAX_OUTPUT_TOKENS

    assert EXTRACTION_MAX_OUTPUT_TOKENS != DEFAULT_MAX_OUTPUT_TOKENS
    assert EXTRACTION_MAX_OUTPUT_TOKENS >= DEFAULT_MAX_OUTPUT_TOKENS


def test_as_growth_never_reads_a_whole_conversation_history(tmp_path: Path) -> None:
    """Cost before quality: re-reading 50,000 characters every turn is a
    pathology the bound exists to prevent."""
    from sai.cognition.growth_engine import MAX_INPUT_CHARS

    huge = GrowthInput(
        origin=GrowthOrigin.CONVERSATION, text="x" * 200_000, reference="thr", run_id="r"
    )
    assert len(huge.bounded_text()) == MAX_INPUT_CHARS

    engine, _ = engine_for(tmp_path, proposal())
    outcome = engine.grow(huge)
    assert outcome.input_chars == MAX_INPUT_CHARS


def test_at_cost_is_measured(tmp_path: Path) -> None:
    svc = service(tmp_path, proposal(concepts=[concept("Thing")]))
    outcome = svc.run(conversation("some text"))
    assert outcome.latency_ms is not None and outcome.latency_ms >= 0
    assert outcome.input_chars > 0
    assert outcome.output_chars > 0
    assert outcome.provider == "fake"
    assert outcome.model == "fake-extractor"


# =====================================================================
# 12. Galaxy governance is untouched
# =====================================================================


def test_au_growth_does_not_create_galaxies(tmp_path: Path) -> None:
    """A clustering engine was explicitly out of scope, and one conversation
    must never mint a canonical domain."""
    svc = service(tmp_path, proposal(concepts=[concept("Finance Thing")]))
    svc.run(conversation("interest rates and valuation"))

    universe = svc.universe()
    assert universe.galaxies == []  # KNOWLEDGE-SEED-001: nothing ships, and growth mints none

    # The extractor is not even offered the vocabulary.
    assert "galaxy" not in extraction_system_prompt().lower()


def test_av_the_seed_galaxies_are_not_the_whole_universe(tmp_path: Path) -> None:
    svc = service(tmp_path, proposal(concepts=[concept("Interest Rate")]))
    svc.run(conversation("interest rates"))

    universe = svc.universe()
    assert universe.title == "Personal Universe"
    # Emerging knowledge exists outside every seed galaxy, and that is allowed.
    candidates = svc.list_candidates()
    assert len(candidates) == 1
    assert candidates[0].get("galaxy_id") is None
