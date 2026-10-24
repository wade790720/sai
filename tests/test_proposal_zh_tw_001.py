"""PROPOSAL-ZH-TW-001: a proposal stores the data behind its English sentences; GET /v1/proposals
passes only the allow-listed keys, of this Workspace only. Old proposals keep their raw text."""

from __future__ import annotations

from pathlib import Path

import pytest

from sai.runtime import self_review
from sai.runtime.core import SaiCore
from sai.runtime.proposal import AdjustmentProposal, ProposalStore
from tests.test_excerpts_m2 import _call
from tests.test_mvp005 import _build_core, _outcome_run, _two_repeated_rejections
from tests.test_reset_context_workspace import _serve

WS = "workspace.local-default"
TEXT = {"review_class": "ROUTING_ISSUE", "outcome_count": 3, "outcome_type": None, "capability": "chat",
        "direction": "negative", "failed_provider": "kimi", "suggested_target": "anthropic"}


@pytest.fixture
def served(monkeypatch, tmp_path):
    core = SaiCore(prefer_mock=True, development_mode=True, workspace_id=WS,
                   proposals=ProposalStore(persist=True, persist_dir=tmp_path / "proposals"))
    httpd, base = _serve(monkeypatch, core)
    yield core, base
    httpd.shutdown()


def test_allow_list_is_the_sentence_data():
    assert self_review.PROPOSAL_TEXT_KEYS == ("review_class", "outcome_count", "outcome_type", "capability",
                                              "direction", "failed_provider", "suggested_target")


def test_new_proposal_stores_its_sentence_data(tmp_path: Path):
    core, _ = _build_core(tmp_path)
    r1, r2 = _two_repeated_rejections(core)
    proposal = core.run_self_review(source_run_ids=[r1, r2])["proposal"]
    assert proposal["metadata"] == {"review_class": "REPEATED_FAILURE", "outcome_count": 2, "outcome_type": "REJECTED",
                                    "capability": "VISUAL_DESIGN", "direction": "negative", "failed_provider": None,
                                    "suggested_target": None}
    # the English text is unchanged; the internal keys stay in the store
    assert proposal["observation"] == "2 REJECTED outcome(s) observed for VISUAL_DESIGN tasks in this workspace."
    stored = core.proposals.get(proposal["id"]).metadata
    assert stored["signature"] and stored["review_ids"] and stored["review_type"] == "REPEATED_FAILURE"


def test_merge_recomputes_count_and_english_text_together(tmp_path: Path):
    core, _ = _build_core(tmp_path)
    r1, r2 = _two_repeated_rejections(core)
    first = core.run_self_review(source_run_ids=[r1, r2])["proposal"]
    r3, _ = _outcome_run(core, "redesign ui again a third time", "REJECTED", "again too broad", capability="VISUAL_DESIGN")
    merged = core.run_self_review(source_run_ids=[r3, r1])["proposal"]  # a later review need not repeat every run
    assert merged["id"] == first["id"]
    assert merged["metadata"]["outcome_count"] == 3 and merged["evidence"]["count"] == 3
    assert merged["observation"] == "3 REJECTED outcome(s) observed for VISUAL_DESIGN tasks in this workspace."
    assert core.list_proposals()[0]["observation"] == merged["observation"]  # the stored row, not only the reply
    assert set(merged["evidence"]["outcome_ids"]) >= set(first["evidence"]["outcome_ids"])


def test_workflow_pattern_points_positive(tmp_path: Path):
    core, _ = _build_core(tmp_path)
    runs = [_outcome_run(core, f"write a note {i}", "ACCEPTED", "good", capability="WRITING")[0] for i in range(2)]
    proposal = core.run_self_review(source_run_ids=runs)["proposal"]
    assert proposal["metadata"]["review_class"] == "WORKFLOW_PATTERN"
    assert proposal["metadata"]["direction"] == "positive"


def test_get_proposals_passes_only_allow_listed_keys_of_this_workspace(served):
    core, base = served
    own = core.proposals.append(AdjustmentProposal(
        workspace_id=WS, observation="Provider kimi failed 3 time(s)", proposed_change="Prefer anthropic",
        target_scope="RUNTIME_ROUTING",
        metadata={**TEXT, "signature": [WS, "ROUTING_ISSUE", "chat"], "review_ids": ["srv_secret"]}))
    core.proposals.append(AdjustmentProposal(workspace_id="ws.other", observation="foreign",
                                             metadata={**TEXT, "capability": "foreign_cap"}))
    body = _call("GET", f"{base}/v1/proposals")[1]
    assert [p["id"] for p in body["proposals"]] == [own.id]  # same Workspace only
    assert body["proposals"][0]["metadata"] == TEXT
    assert "srv_secret" not in str(body) and "foreign" not in str(body)
    one = _call("GET", f"{base}/v1/proposals/{own.id}")[1]["proposal"]
    assert one["metadata"] == TEXT
    assert _call("GET", f"{base}/v1/proposals/{core.proposals.list_recent(10, workspace_id='ws.other')[0].id}")[0] == 404


def test_old_proposal_has_no_sentence_data_and_keeps_its_raw_text(served):
    core, base = served
    old = core.proposals.append(AdjustmentProposal(
        workspace_id=WS, observation="2 REJECTED outcome(s) observed for chat tasks in this workspace.",
        proposed_change="Prefer smaller changes.", target_scope="WORKFLOW",
        metadata={"signature": [WS, "REPEATED_FAILURE", "chat"], "review_type": "REPEATED_FAILURE",
                  "review_ids": ["srv_1"]}))
    item = _call("GET", f"{base}/v1/proposals")[1]["proposals"][0]
    assert item["id"] == old.id and item["metadata"] == {}  # no backfill: the UI shows the raw text
    assert item["observation"].startswith("2 REJECTED") and item["proposed_change"] == "Prefer smaller changes."
