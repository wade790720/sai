"""SAI-661: the concept page confirms or rejects a candidate concept over HTTP."""

from __future__ import annotations

from pathlib import Path

import pytest

from sai.runtime.core import SaiCore
from sai.runtime.personal_context import PersonalContextStore
from tests.test_excerpts_m2 import _call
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


def _concept(base: str, name: str) -> str:
    status, body = _call("POST", f"{base}/v1/growth/candidates", {"canonical_name": name})
    assert status == 201, body
    return body["candidate"]["id"]


def test_confirm_needs_the_revision_shown_and_marks_the_concept_confirmed(served):
    core, base = served
    cid = _concept(base, "Value ladder")
    url = f"{base}/v1/growth/candidates/{cid}/confirm"

    status, body = _call("POST", url, {"expected_revision": 5})
    assert (status, body["error"], body["current_revision"]) == (409, "revision_conflict", 0)
    assert core.growth.candidates.get(cid).status == "CANDIDATE"
    assert _call("POST", url, {"expected_revision": "0"})[0] == 400
    assert _call("POST", url, {})[0] == 400
    assert core.growth.candidates.get(cid).status == "CANDIDATE"
    assert _call("POST", f"{base}/v1/growth/candidates/cand_missing/confirm", {"expected_revision": 0})[0] == 404

    status, body = _call("POST", url, {"expected_revision": 0})
    assert status == 200, body
    assert body["candidate"]["id"] == cid
    assert core.growth.candidates.get(cid).status == "CONFIRMED"


def test_reject_takes_a_candidate_concept_off_the_map(served):
    core, base = served
    cid = _concept(base, "Price anchor")
    status, body = _call("POST", f"{base}/v1/growth/candidates/{cid}/reject", {"reason": "not mine"})
    assert status == 200, body
    assert core.growth.candidates.get(cid).status == "REJECTED"


@pytest.mark.parametrize(
    ("first", "then", "left"),
    [("confirm", "confirm", "CONFIRMED"), ("confirm", "reject", "CONFIRMED"), ("reject", "confirm", "REJECTED")],
)
def test_a_concept_decided_elsewhere_answers_409_with_its_status(served, first, then, left):
    core, base = served
    cid = _concept(base, "Loss aversion")
    assert _call("POST", f"{base}/v1/growth/candidates/{cid}/{first}", {"expected_revision": 0})[0] == 200
    status, body = _call("POST", f"{base}/v1/growth/candidates/{cid}/{then}", {"expected_revision": 0})
    assert (status, body["error"], body["status"]) == (409, "already_decided", left)
    assert core.growth.candidates.get(cid).status == left


def test_a_reworded_concept_decided_elsewhere_answers_already_decided_not_a_revision_conflict(served):
    core, base = served
    cid = _concept(base, "Anchoring")
    core.growth.revise(cid, fields={"description": "Reworded in another tab."}, expected_revision=0)
    assert _call("POST", f"{base}/v1/growth/candidates/{cid}/reject", {})[0] == 200
    status, body = _call("POST", f"{base}/v1/growth/candidates/{cid}/confirm", {"expected_revision": 0})
    assert (status, body["error"], body["status"]) == (409, "already_decided", "REJECTED")
