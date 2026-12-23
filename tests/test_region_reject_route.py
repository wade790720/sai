"""SAI-676: a region Sai grew can be rejected with one tap; a region the person built cannot."""

from __future__ import annotations

from pathlib import Path

import pytest

from sai.cognition.candidates import CandidateError, CandidateKind, KnowledgeCandidate
from sai.cognition.capabilities import CognitivePlane
from sai.cognition.universe import UniverseRef
from sai.knowledge.models import RelationType
from sai.knowledge.primary_region import is_owner_placement, region_one_tap_rejectable
from sai.runtime.core import SaiCore
from sai.runtime.domain_candidate import DomainObservation, SupportKind
from sai.runtime.personal_context import PersonalContextStore
from tests.http_json import _call
from tests.test_reset_context_workspace import _serve

WS = "workspace.local-default"


@pytest.fixture
def served(monkeypatch, tmp_path: Path):
    core = SaiCore(
        prefer_mock=True,
        development_mode=True,
        workspace_id=WS,
        personal_context=PersonalContextStore(persist=True, persist_dir=tmp_path / "context"),
    )
    httpd, base = _serve(monkeypatch, core)
    yield core, base
    httpd.shutdown()


def _region(core: SaiCore, label: str, *, named: bool = False):
    return core.domain_candidates.form_or_reinforce(
        workspace_id=WS,
        label=label,
        observation=DomainObservation(
            observation_ref="o1",
            support_kind=SupportKind.SOURCE_GROUNDED_SIGNAL,
            knowledge_ref="k1",
            independence_key="s1",
            explicit_user_named=named,
        ),
    )


def test_reject_takes_a_sai_grown_region_off_and_the_same_label_does_not_return(served):
    core, base = served
    domain = _region(core, "半馬訓練")
    assert domain is not None
    status, body = _call("POST", f"{base}/v1/world/domains/{domain.id}/reject", {"reason": "not mine"})
    assert status == 200, body
    assert core.domain_candidates.get(domain.id, workspace_id=WS).lifecycle == "REJECTED"
    again = core.domain_candidates.form_or_reinforce(
        workspace_id=WS,
        label="半馬訓練",
        observation=DomainObservation(
            observation_ref="o2",
            support_kind=SupportKind.SOURCE_GROUNDED_SIGNAL,
            knowledge_ref="k2",
            independence_key="s2",
        ),
    )
    assert again is None
    assert [d.lifecycle for d in core.domain_candidates.list_all(workspace_id=WS) if d.label == "半馬訓練"] == [
        "REJECTED"
    ]


def test_a_region_with_an_owner_placement_cannot_be_rejected(served):
    core, base = served
    domain = _region(core, "木工")
    assert domain is not None
    placed = core.domain_placements.attach(workspace_id=WS, knowledge_ref="src-1", domain_ref=domain.id)
    assert is_owner_placement(placed)
    live = [p for p in core.domain_placements.list_all(workspace_id=WS, limit=100) if p.lifecycle != "REJECTED"]
    assert region_one_tap_rejectable(domain, live) is False
    status, body = _call("POST", f"{base}/v1/world/domains/{domain.id}/reject", {})
    assert (status, body["error"]) == (409, "region_kept")
    assert core.domain_candidates.get(domain.id, workspace_id=WS).lifecycle != "REJECTED"
    districts = _call("GET", f"{base}/v1/world/districts")[1]["districts"]
    if domain.id in districts:
        assert districts[domain.id]["rejectable"] is False


def test_a_region_named_in_chat_cannot_be_rejected_even_with_no_placed_source(served):
    core, base = served
    domain = _region(core, "我想學的攝影", named=True)
    assert domain is not None and domain.explicit_user_named
    status, body = _call("POST", f"{base}/v1/world/domains/{domain.id}/reject", {})
    assert (status, body["error"]) == (409, "region_kept")
    assert core.domain_candidates.get(domain.id, workspace_id=WS).lifecycle != "REJECTED"


def test_reject_of_a_missing_region_is_404(served):
    _core, base = served
    assert _call("POST", f"{base}/v1/world/domains/dom_missing/reject", {})[0] == 404


def test_a_rejected_concept_is_not_formed_again_under_the_same_label(served):
    core, base = served
    status, body = _call("POST", f"{base}/v1/growth/candidates", {"canonical_name": "Price anchor"})
    assert status == 201, body
    cid = body["candidate"]["id"]
    assert _call("POST", f"{base}/v1/growth/candidates/{cid}/reject", {"reason": "not mine"})[0] == 200
    status, body = _call("POST", f"{base}/v1/growth/candidates", {"canonical_name": "Price anchor"})
    assert status == 400, body
    assert core.growth.candidates.get(cid).status == "REJECTED"
    live = [c for c in core.growth.candidates.list(limit=100) if c.title == "Price anchor" and c.status != "REJECTED"]
    assert live == []


def test_a_rejected_link_is_not_formed_again_for_the_same_ends(served):
    core, _base = served
    owner = UniverseRef.for_workspace(WS)
    first = core.growth.candidates.append(
        KnowledgeCandidate(
            kind=CandidateKind.RELATION,
            owner=owner,
            title="a SUPPORTS b",
            payload={"source_ref": "a", "target_ref": "b", "relation_type": "SUPPORTS"},
        )
    )
    core.growth.reject(first.id, reason="not mine")
    with pytest.raises(CandidateError, match="rejected label"):
        core.growth.candidates.append(
            KnowledgeCandidate(
                kind=CandidateKind.RELATION,
                owner=owner,
                title="a SUPPORTS b",
                payload={"source_ref": "a", "target_ref": "b", "relation_type": "SUPPORTS"},
            )
        )


def _link(source: str, target: str, relation: str) -> KnowledgeCandidate:
    return KnowledgeCandidate(
        kind=CandidateKind.RELATION,
        owner=UniverseRef.for_workspace(WS),
        title=f"{source} {relation} {target}",
        payload={"source_ref": source, "target_ref": target, "relation_type": relation},
    )


def test_a_rejected_link_is_not_formed_again_the_other_way_round(served):
    core, _base = served
    link = _link
    rows = core.growth.candidates
    core.growth.reject(rows.append(link("a", "b", "SUPPORTS")).id, reason="not mine")
    with pytest.raises(CandidateError, match="rejected label"):
        rows.append(link("b", "a", "SUPPORTS"))
    assert rows.append(link("b", "a", "CONTRADICTS")).status == "CANDIDATE", "another type is another link"
    assert rows.append(link("b", "c", "SUPPORTS")).status == "CANDIDATE", "other ends are another link"


@pytest.mark.parametrize("relation", [t.value for t in RelationType])
def test_only_a_link_that_reads_the_same_both_ways_stays_out_in_both_directions(served, relation):
    core, _base = served
    rows = core.growth.candidates
    core.growth.reject(rows.append(_link("cat", "animal", relation)).id, reason="wrong way round")
    with pytest.raises(CandidateError, match="rejected label"):
        rows.append(_link("cat", "animal", relation))
    if relation in {"SUPPORTS", "CONTRADICTS", "ANALOGOUS_TO", "RELATED_TO"}:
        with pytest.raises(CandidateError, match="rejected label"):
            rows.append(_link("animal", "cat", relation))
    else:
        assert rows.append(_link("animal", "cat", relation)).status == "CANDIDATE"


def _plane(core: SaiCore, run_id: str) -> CognitivePlane:
    return CognitivePlane(
        UniverseRef.for_workspace(WS),
        candidates=core.growth.candidates,
        growth=core.growth.growth,
        knowledge=core.growth.knowledge,
        run_id=run_id,
    )


def test_a_rejected_growth_link_is_not_formed_again_when_the_next_pass_uses_store_ids(served):
    core, _base = served
    first = _plane(core, "run_growth_1")
    prov = {"origin": "USER_STATEMENT", "run_id": "run_growth_1"}
    left = first.propose_concept(canonical_name="Loss aversion", provenance=prov)
    right = first.propose_concept(canonical_name="Anchoring", provenance=prov)
    rel = first.propose_relation(
        source_ref=str(left.payload["id"]),
        target_ref=str(right.payload["id"]),
        relation_type="SUPPORTS",
        provenance=prov,
    )
    core.growth.reject(rel.id, reason="not mine")
    assert core.growth.candidates.get(rel.id).status == "REJECTED"
    later = _plane(core, "run_growth_2")
    later_prov = {"origin": "USER_STATEMENT", "run_id": "run_growth_2"}
    with pytest.raises(CandidateError, match="rejected label"):
        later.propose_relation(
            source_ref=left.id,
            target_ref=right.id,
            relation_type="SUPPORTS",
            provenance=later_prov,
        )
    live = [c for c in core.growth.candidates.list(kind=CandidateKind.RELATION, limit=100) if c.status != "REJECTED"]
    assert live == []


def test_a_same_run_retry_does_not_return_a_rejected_link(served):
    core, _base = served
    plane = _plane(core, "run_growth_retry")
    prov = {"origin": "USER_STATEMENT", "run_id": "run_growth_retry"}
    left = plane.propose_concept(canonical_name="Loss aversion", provenance=prov)
    right = plane.propose_concept(canonical_name="Anchoring", provenance=prov)
    rel = plane.propose_relation(
        source_ref=str(left.payload["id"]),
        target_ref=str(right.payload["id"]),
        relation_type="SUPPORTS",
        provenance=prov,
    )
    core.growth.reject(rel.id, reason="not mine")
    retry = _plane(core, "run_growth_retry")
    with pytest.raises(CandidateError, match="rejected label"):
        retry.propose_relation(
            source_ref=str(left.payload["id"]),
            target_ref=str(right.payload["id"]),
            relation_type="SUPPORTS",
            provenance=prov,
        )
    assert core.growth.candidates.get(rel.id).status == "REJECTED"
