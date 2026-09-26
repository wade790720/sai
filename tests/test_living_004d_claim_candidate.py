"""LIVING-004D / OQ-028 (owner-approved 2026-09-27) — a research claim saved as a
CLAIM Knowledge Candidate, only on the person's explicit action.

A CLAIM Candidate keeps its lineage (run, claim, checked quote, both sides of the
evidence as they stood when proposed). Reworded, it is the person's statement.
Confirming it means the person adopted it — never that Sai verified it. Research
completion never creates one; the model cannot create one; it is not recalled
into conversations. Synthetic stores, scripted models. TEST-ISOLATION-001/002.
"""

from __future__ import annotations

import json
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from sai.cognition.candidates import AUTO_CREATABLE_KINDS, CandidateKind
from sai.cognition.projection import is_knowledge_node
from sai.runtime.candidate_recall import RECALLABLE_KINDS
from sai.runtime.research import ResearchStore
from tests.test_living_004b import _chat
from tests.test_living_004d_knowledge import CLAIM, SUPPORT, URLS, WS, _all, _world


def _run(core, key: str, text: str = f"幫我研究 {URLS}") -> str:
    resp, _ = _chat(core, text, key)
    return resp.metadata["research"]["research_run_id"]


def test_propose_saves_one_claim_candidate_with_lineage(tmp_path: Path) -> None:
    core, _, cands = _world(tmp_path)
    rid = _run(core, "k-oq28-save01")
    before = json.dumps(core.research.store.get(rid), sort_keys=True)
    p = core.research_claim_preview(rid, 0)
    assert p["can_save"] is True and p["save_blocked"] is None
    out = core.research_claim_propose(rid, 0)
    assert out["existing"] is False
    c = out["candidate"]
    assert c["kind"] == "CLAIM" and c["status"] == "CANDIDATE" and c["governable"] is True
    assert c["owner"]["workspace_id"] == WS and c["title"] == CLAIM
    pay, prov = c["payload"], c["provenance"]
    assert pay["statement"] == CLAIM and pay["original_claim"] == CLAIM and pay["claim_index"] == 0
    assert pay["research_run_id"] == rid and pay["evidence_status"] == "TEXTUALLY_SUPPORTED_MULTI_GROUP"
    assert {e["cite_id"] for e in pay["supporting"]} == {"S1", "S2"} and pay["challenging"] == []
    assert pay["relation_origin"] == "MODEL_DERIVED" and pay["external_verification"] == "NOT_PERFORMED"
    assert pay["confirmation_means"] == "USER_ADOPTION"
    assert prov["origin"] == "SOURCE_GROUNDED" and prov["support"] and prov["research_run_id"] == rid
    assert c["source_refs"] and c["grounding"] == "QUOTE_CHECKED"
    assert "PLATFORM_VERIFIED" not in json.dumps(c) and "VERIFIED\"" not in json.dumps(pay)
    assert len(_all(cands)) == 1
    assert json.dumps(core.research.store.get(rid), sort_keys=True) == before  # the run is never mutated


def test_propose_twice_returns_the_same_candidate(tmp_path: Path) -> None:
    core, _, cands = _world(tmp_path)
    rid = _run(core, "k-oq28-idem01")
    first = core.research_claim_propose(rid, 0)["candidate"]["id"]
    again = core.research_claim_propose(rid, 0)
    assert again["existing"] is True and again["candidate"]["id"] == first and len(_all(cands)) == 1
    assert core.research_claim_preview(rid, 0)["proposed_candidate_id"] == first


def test_reworded_proposal_is_a_user_statement(tmp_path: Path) -> None:
    core, _, cands = _world(tmp_path)
    rid = _run(core, "k-oq28-edit01")
    mine = "Culex mosquitoes are the main West Nile vector in my city."
    c = core.research_claim_propose(rid, 0, wording=mine)["candidate"]
    assert c["payload"]["statement"] == mine and c["title"] == mine and c["payload"]["original_claim"] == CLAIM
    prov = c["provenance"]
    assert prov["origin"] == "USER_STATEMENT" and prov.get("support") is None
    assert prov["revised_from"]["claim"] == CLAIM and prov["revised_from"]["support"]
    assert c["grounding"] is None  # not SOURCE_GROUNDED: the old quote is lineage, not support
    # a different wording is a different proposal
    assert core.research_claim_propose(rid, 0)["candidate"]["id"] != c["id"] and len(_all(cands)) == 2


def test_contested_claim_keeps_its_challenges(tmp_path: Path) -> None:
    entries = [{"claim": "Garlic supplements reduce mosquito bites.", "source": "S1", "relation": "SUPPORTS",
                "quote": "Garlic supplements reduce mosquito bites in adults"},
               {"claim": "Garlic supplements reduce mosquito bites.", "source": "S2", "relation": "CHALLENGES",
                "quote": "Garlic supplements do not reduce mosquito bites in adults"}]
    core, _, _ = _world(tmp_path, entries=entries)
    rid = _run(core, "k-oq28-cont01", "幫我研究 https://pro.example/x https://con.example/y")
    pay = core.research_claim_propose(rid, 0)["candidate"]["payload"]
    assert pay["evidence_status"] == "CONTESTED" and "SOURCES_DISAGREE" in pay["unresolved"]
    assert [e["cite_id"] for e in pay["challenging"]] == ["S2"]


def test_ineligible_claims_cannot_be_saved(tmp_path: Path) -> None:
    core, _, cands = _world(tmp_path)
    rid = _run(core, "k-oq28-inel01")
    rec = core.research.store.get(rid)
    core.research.store.save({**rec, "state": "CANCELLED"})
    assert core.research_claim_preview(rid, 0)["can_save"] is False
    with pytest.raises(ValueError, match="RUN_NOT_ELIGIBLE"):
        core.research_claim_propose(rid, 0)
    assert core.research_claim_propose(rid, 42) is None
    entries = [{"claim": "Unsupported claim", "source": "S9", "relation": "SUPPORTS", "quote": "nothing"}]
    core2, _, cands2 = _world(tmp_path / "b", entries=entries)
    rid2 = _run(core2, "k-oq28-inel02", "幫我研究 Unsupported claim https://uni-a.example/study")
    with pytest.raises(ValueError, match="NO_ELIGIBLE_EVIDENCE"):
        core2.research_claim_propose(rid2, 0)
    assert _all(cands) == [] and _all(cands2) == []


def test_claim_candidate_follows_human_governance(tmp_path: Path) -> None:
    core, _, cands = _world(tmp_path)
    rid = _run(core, "k-oq28-gov001")
    cid = core.research_claim_propose(rid, 0)["candidate"]["id"]
    assert any(n["id"] == cid for n in core.growth.list_knowledge_nodes())
    edited = core.growth.revise(cid, fields={"statement": "In my words: Culex carries WNV."}, expected_revision=0)
    assert edited["provenance"]["origin"] == "USER_STATEMENT" and edited["provenance"]["revised_from"]["support"]
    assert edited["title"] == "In my words: Culex carries WNV." and edited["status"] == "CANDIDATE"
    done = core.growth.confirm(cid, expected_revision=1)
    assert done["status"] == "CONFIRMED" and done["lifecycle"] == "CONFIRMED"
    assert done["payload"]["confirmation_means"] == "USER_ADOPTION"
    assert done["payload"]["external_verification"] == "NOT_PERFORMED"
    cid2 = core.research_claim_propose(rid, 0, wording="Another wording.")["candidate"]["id"]
    core.growth.reject(cid2, reason="not mine")
    assert core.growth.get_candidate(cid)["status"] == "CONFIRMED"  # rejecting one never touches another
    assert len(_all(cands)) >= 2


def test_model_cannot_create_claims_and_they_are_not_recalled() -> None:
    from sai.cognition.capabilities import CognitivePlane

    assert CandidateKind.CLAIM not in AUTO_CREATABLE_KINDS
    assert CandidateKind.CLAIM not in RECALLABLE_KINDS
    assert not [n for n in dir(CognitivePlane) if "claim" in n.lower()]
    assert is_knowledge_node({"kind": "CLAIM", "payload": {"statement": "x"}})


def test_propose_http_is_explicit_scoped_and_guarded(monkeypatch, tmp_path: Path) -> None:
    from sai.runtime import server as server_module
    from tests.test_runtime_settings_002 import _post

    rs = ResearchStore(persist=True, persist_dir=tmp_path / "research")
    mine, _, cands = _world(tmp_path / "a", rs=rs)
    other, _, other_cands = _world(tmp_path / "b", ws="workspace.other", rs=rs)
    rid = _run(mine, "k-oq28-http01")
    monkeypatch.setattr(server_module, "_CORE", mine)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server_module.SaiRuntimeHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        assert _post(f"{base}/v1/research/{rid}/claims/0/propose", {}, origin="https://evil.example")[0] == 403
        status, body = _post(f"{base}/v1/research/{rid}/claims/0/propose", {"wording": "My words."})
        assert status == 200 and body["candidate"]["kind"] == "CLAIM" and body["existing"] is False
        assert _post(f"{base}/v1/research/{rid}/claims/9/propose", {})[0] == 404
        rec = mine.research.store.get(rid)
        mine.research.store.save({**rec, "state": "FAILED"})
        status, body = _post(f"{base}/v1/research/{rid}/claims/0/propose", {})
        assert status == 409 and body["reason"] == "RUN_NOT_ELIGIBLE"
        monkeypatch.setattr(server_module, "_CORE", other)
        assert _post(f"{base}/v1/research/{rid}/claims/0/propose", {})[0] == 404
    finally:
        httpd.shutdown()
    assert len(_all(cands)) == 1 and _all(other_cands) == []


def test_ui_saves_only_on_an_explicit_click() -> None:
    ui = Path(__file__).resolve().parents[1] / "ui" / "src"
    src = (ui / "features" / "home" / "ResearchEvidence.tsx").read_text("utf-8")
    api = (ui / "lib" / "runtimeApi.ts").read_text("utf-8")
    assert "runtimeResearchClaimPropose" in src and "onClick={save}" in src
    assert src.count("runtimeResearchClaimPropose(") == 1  # one call site: the save button, never an effect
    fn = api[api.index("export async function runtimeResearchClaimPropose"):]
    fn = fn[:fn.index("\n}\n")]
    assert "method: 'POST'" in fn and "/propose" in fn and "?wording" not in fn
    for loc in ("zh-TW", "en"):
        home = json.loads((ui / "locales" / loc / "home.json").read_text("utf-8"))["research"]["proposal"]
        assert home["save"] and home["saved"] and home["savedExisting"] and home["reason"]["RUN_NOT_ELIGIBLE"]
        pu = (ui / "features" / "knowledge-universe" / "PersonalUniversePanel.tsx").read_text("utf-8")
        assert "CLAIM" in pu
