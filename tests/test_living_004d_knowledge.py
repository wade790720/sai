"""LIVING-004D — human-governed Knowledge handoff: the proposal preview.

The preview shows what a proposal would be (wording, checked quotes, both sides
of the evidence, limitations, provenance after an edit) and writes nothing;
research completion itself never creates a Candidate. Saving is a separate,
explicit action (OQ-028, tests/test_living_004d_claim_candidate.py).
Synthetic stores, scripted models. TEST-ISOLATION-001/002.
"""

from __future__ import annotations

import json
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

from sai.cognition.candidates import KnowledgeCandidateStore
from sai.cognition.capabilities import CognitivePlane
from sai.cognition.growth import GrowthEventStore
from sai.cognition.universe import UniverseRef
from sai.runtime.core import SaiCore
from sai.runtime.growth_service import GrowthService
from sai.runtime.read_now import ReadNowService, ReadNowStore
from sai.runtime.research import ResearchStore
from sai.runtime.schema import SaiRequest
from tests.test_living_004b import FakeFetcher, Scripted, _chat, _runs
from tests.test_living_004d_evidence import PAGES

WS = "workspace.local-default"
CONV_RUN = "run_0123456789ab"
CLAIM = "Culex mosquitoes carry West Nile virus."
SUPPORT = [{"claim": CLAIM, "source": "S1", "relation": "SUPPORTS", "quote": "Culex mosquitoes carry West Nile virus"},
           {"claim": CLAIM, "source": "S2", "relation": "SUPPORTS", "quote": "confirmed West Nile virus in Culex mosquitoes"}]
URLS = "https://uni-a.example/study https://lab-b.example/report"


def _world(tmp_path: Path, entries=SUPPORT, ws: str = WS, rs: ResearchStore | None = None):
    cands = KnowledgeCandidateStore(persist=True, persist_dir=tmp_path / "cand")
    grow = GrowthEventStore(persist=True, persist_dir=tmp_path / "grow")
    svc = GrowthService(workspace_id=ws, candidates=cands, growth=grow, enabled=True)
    plane = CognitivePlane(UniverseRef.for_workspace(ws), candidates=cands, growth=grow, run_id=CONV_RUN)
    core = SaiCore(router=Scripted(ledger={"entries": entries}, answer="Culex carries WNV [S1]."), prefer_mock=False,
                   development_mode=False, growth=svc, workspace_id=ws,
                   research_store=rs or ResearchStore(persist=True, persist_dir=tmp_path / "research"),
                   read_now=ReadNowService(fetcher=FakeFetcher(PAGES), store=ReadNowStore(persist=False)))
    return core, plane, cands


def _all(cands: KnowledgeCandidateStore) -> list:
    return cands.list(limit=10_000)


def test_research_completion_alone_creates_no_candidate(tmp_path: Path) -> None:
    core, _, cands = _world(tmp_path)
    resp, _ = _chat(core, f"幫我研究 {URLS}", "k-4dk-async")  # async post-turn (production path)
    assert _all(cands) == [] and resp.metadata.get("cognition") is None
    assert resp.metadata["turn"]["post_turn_status"] == "not_applicable"
    resp2, _ = core.chat(SaiRequest(input=f"幫我研究 {URLS}"), client_turn_id="k-4dk-inline", async_cognition=False)
    assert _all(cands) == []  # inline post-turn growth is skipped for research turns too
    assert core.cognition_jobs.get_for_run(resp.run_id, workspace_id=WS) is None


def test_preview_is_read_only_and_explains_everything(tmp_path: Path) -> None:
    core, _, cands = _world(tmp_path)
    resp, _ = _chat(core, f"幫我研究 {URLS}", "k-4dk-prev1")
    rid = resp.metadata["research"]["research_run_id"]
    before = json.dumps(core.research.store.get(rid), sort_keys=True)
    p = core.research_claim_preview(rid, 0)
    assert p["claim"] == CLAIM and p["wording"] == CLAIM and p["edited"] is False
    assert p["eligible"] is True and p["reasons"] == []
    assert p["can_save"] is True and p["save_blocked"] is None and p["proposed_candidate_id"] is None
    assert p["would_be"] == {"kind": "CLAIM", "status": "CANDIDATE"}
    assert p["provenance"]["origin"] == "SOURCE_GROUNDED" and p["provenance"]["support"]
    assert {e["cite_id"] for e in p["supporting"]} == {"S1", "S2"} and p["challenging"] == []
    assert p["relation_origin"] == "MODEL_DERIVED" and p["external_verification"] == "NOT_PERFORMED"
    assert p["confirmation_means"] == "USER_ADOPTION"  # CONFIRMED = the person adopted it, never 'verified'
    assert "PLATFORM_VERIFIED" not in json.dumps(p)
    assert _all(cands) == [] and json.dumps(core.research.store.get(rid), sort_keys=True) == before


def test_edited_wording_becomes_user_statement_with_lineage(tmp_path: Path) -> None:
    core, _, _ = _world(tmp_path)
    resp, _ = _chat(core, f"幫我研究 {URLS}", "k-4dk-edit1")
    p = core.research_claim_preview(resp.metadata["research"]["research_run_id"], 0,
                                    wording="Culex mosquitoes are the main West Nile vector in my city.")
    assert p["edited"] is True and p["provenance"]["origin"] == "USER_STATEMENT"
    lineage = p["provenance"]["revised_from"]
    assert lineage["claim"] == CLAIM and lineage["support"] and lineage["source_refs"]
    assert "support" not in {k for k in p["provenance"] if k != "revised_from"}  # the old quote is lineage only


def test_cancelled_or_failed_runs_are_not_eligible(tmp_path: Path) -> None:
    core, _, cands = _world(tmp_path)
    resp, _ = _chat(core, f"幫我研究 {URLS}", "k-4dk-cancel")
    rid = resp.metadata["research"]["research_run_id"]
    rec = core.research.store.get(rid)
    for state in ("CANCELLED", "FAILED"):
        core.research.store.save({**rec, "state": state})
        p = core.research_claim_preview(rid, 0)
        assert p["eligible"] is False and "RUN_NOT_ELIGIBLE" in p["reasons"]
    assert _all(cands) == []


def test_G_legacy_candidate_is_never_current_evidence(tmp_path: Path) -> None:
    entries = [{"claim": "Culex virus legacy claim", "source": "S2", "relation": "SUPPORTS", "quote": "old note"}]
    core, plane, _ = _world(tmp_path, entries=entries)
    legacy = plane.propose_concept(canonical_name="Culex virus legacy claim",
                                   provenance={"origin": "SOURCE_GROUNDED", "run_id": CONV_RUN})
    resp, _ = _chat(core, "幫我研究 Culex virus legacy claim https://uni-a.example/study", "k-4dk-legacy")
    [run] = _runs(core)
    [c] = run["claims"]
    # S2 names no source acquired in this run: the claim rests on nothing current
    assert c["status"] == "MODEL_INFERENCE" and not c["supporting"] and c["unmatched"][0]["cite_id"] is None
    assert legacy.id not in json.dumps(c)
    p = core.research_claim_preview(run["research_run_id"], 0)
    assert p["eligible"] is False and "NO_ELIGIBLE_EVIDENCE" in p["reasons"]


def test_H_revised_from_quote_is_lineage_not_support(tmp_path: Path) -> None:
    old = "The heron colony was surveyed on the north ridge"
    entries = [{"claim": "Culex heron survey claim", "source": "S1", "relation": "SUPPORTS", "quote": old}]
    core, plane, _ = _world(tmp_path, entries=entries)
    c0 = plane.propose_concept(canonical_name="Culex heron survey claim",
                               provenance={"origin": "SOURCE_GROUNDED", "run_id": CONV_RUN, "support": old,
                                           "source_refs": ["file:abc"]})
    core.growth.revise(c0.id, fields={"description": "My own wording now."}, expected_revision=0)
    _chat(core, "幫我研究 Culex heron survey claim https://uni-a.example/study", "k-4dk-lineage")
    [run] = _runs(core)
    [c] = run["claims"]
    assert c["status"] == "QUOTE_MISMATCH" and not c["supporting"] and not c["context"]
    assert all(e["quote_found"] is False for e in c["unmatched"])  # the old quote is not in this run's source
    assert core.research_claim_preview(run["research_run_id"], 0)["eligible"] is False


def test_preview_is_workspace_scoped_and_http_guarded(monkeypatch, tmp_path: Path) -> None:
    from sai.runtime import server as server_module
    from tests.test_runtime_settings_002 import _post

    rs = ResearchStore(persist=True, persist_dir=tmp_path / "research")
    mine, _, _ = _world(tmp_path / "a", rs=rs)
    other, _, _ = _world(tmp_path / "b", ws="workspace.other", rs=rs)
    resp, _ = _chat(mine, f"幫我研究 {URLS}", "k-4dk-ws0001")
    rid = resp.metadata["research"]["research_run_id"]
    assert other.research_claim_preview(rid, 0) is None
    assert mine.research_claim_preview(rid, 99) is None
    monkeypatch.setattr(server_module, "_CORE", mine)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server_module.SaiRuntimeHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        status, body = _post(f"{base}/v1/research/{rid}/claims/0/preview", {"wording": "Edited by me."})
        assert status == 200 and body["preview"]["edited"] is True and body["preview"]["can_save"] is True
        assert mine.growth.candidates.list(limit=10) == []  # the preview route never writes
        assert _post(f"{base}/v1/research/{rid}/claims/0/preview", {}, origin="https://evil.example")[0] == 403
        assert _post(f"{base}/v1/research/{rid}/claims/7/preview", {})[0] == 404
        monkeypatch.setattr(server_module, "_CORE", other)
        assert _post(f"{base}/v1/research/{rid}/claims/0/preview", {})[0] == 404
    finally:
        httpd.shutdown()
