"""KNOWLEDGE-FILE-PICKER: "+ New concept" in the file-under picker creates one
CONCEPT candidate (a human proposal, never the model's) and places it in the
domain the person chose."""

from __future__ import annotations

from pathlib import Path

import pytest

from sai.runtime.core import SaiCore
from sai.runtime.domain_candidate import DomainObservation, SupportKind
from sai.runtime.personal_context import PersonalContextStore
from tests.test_excerpts_m2 import _call
from tests.test_reset_context_workspace import _serve

WS = "workspace.local-default"


@pytest.fixture
def served(monkeypatch, tmp_path: Path):
    core = SaiCore(prefer_mock=True, development_mode=True, workspace_id=WS,
                   personal_context=PersonalContextStore(persist=True, persist_dir=tmp_path / "context"))
    httpd, base = _serve(monkeypatch, core)
    yield core, base
    httpd.shutdown()


def test_new_concept_is_one_candidate_placed_in_the_chosen_domain(served):
    core, base = served
    domain = core.domain_candidates.form_or_reinforce(
        workspace_id=WS, label="Pricing",
        observation=DomainObservation(support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref="t", explicit_user_named=True))

    status, body = _call("POST", f"{base}/v1/growth/candidates", {"canonical_name": " Value  ladder ", "domain_ref": domain.id})
    assert status == 201, body
    cid = body["candidate"]["id"]
    assert body["existing"] is False and body["candidate"]["title"] == "Value ladder"
    assert cid in core.growth.known_concepts()  # a highlight may be filed under it at once
    placements = core.domain_placements.list_all(workspace_id=WS)
    assert [(p.knowledge_ref, p.domain_ref) for p in placements] == [(cid, domain.id)]

    # The same name again, in any case or spacing, is the same concept.
    status, again = _call("POST", f"{base}/v1/growth/candidates", {"canonical_name": "value LADDER"})
    assert (status, again["existing"], again["candidate"]["id"]) == (200, True, cid)

    # The person can still reword it: the payload is a real Concept, so revise accepts it.
    status, revised = _call("POST", f"{base}/v1/growth/candidates/{cid}/revise",
                            {"by": "user", "fields": {"canonical_name": "Value ladder (renamed)"}, "expected_revision": 0})
    assert (status, revised["candidate"]["title"]) == (200, "Value ladder (renamed)"), revised

    # Refusals: an empty name, a foreign or missing domain, any other kind.
    assert _call("POST", f"{base}/v1/growth/candidates", {"canonical_name": "  "})[0] == 400
    assert _call("POST", f"{base}/v1/growth/candidates", {"canonical_name": "x", "domain_ref": "dom_missing"})[0] == 404
    assert _call("POST", f"{base}/v1/growth/candidates", {"kind": "CLAIM", "canonical_name": "x"})[0] == 400
