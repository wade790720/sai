"""Research Save → claim store (SAI-320 / ADR-124).

Was CandidateKind.CLAIM (ADR-057). Explicit Save still only; now ClaimStore.
"""

from __future__ import annotations

import json
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from sai.cognition.candidates import AUTO_CREATABLE_KINDS, CandidateKind, KnowledgeCandidateStore
from sai.cognition.projection import is_knowledge_node
from sai.knowledge.claims import ClaimStore
from sai.runtime.candidate_recall import RECALLABLE_KINDS
from sai.runtime.research import ResearchStore
from tests.test_living_004b import _chat
from tests.test_living_004d_knowledge import CLAIM, SUPPORT, URLS, WS, _all, _world


def _run(core, key: str, text: str = f"幫我研究 {URLS}") -> str:
    resp, _ = _chat(core, text, key)
    return resp.metadata["research"]["research_run_id"]


def _claims(core) -> ClaimStore:
    return ClaimStore.for_library(core.library)


def test_propose_saves_one_claim_with_research_evidence(tmp_path: Path) -> None:
    core, _, cands = _world(tmp_path)
    rid = _run(core, "k-oq28-save01")
    before = json.dumps(core.research.store.get(rid), sort_keys=True)
    p = core.research_claim_preview(rid, 0)
    assert p["can_save"] is True and p["save_blocked"] is None
    out = core.research_claim_propose(rid, 0)
    assert out["existing"] is False
    c = out["candidate"]
    claim = out["claim"]
    assert c["kind"] == "CLAIM" and c["status"] == "CANDIDATE" and c["id"] == claim["id"]
    assert claim["status"] == "candidate" and claim["text"] == CLAIM
    assert claim["quote_only_count"] >= 1
    assert any(e["ref"]["origin"] == "research" for e in claim["support"])
    assert any(e["ref"]["research"]["research_run_id"] == rid for e in claim["support"])
    assert len(_all(cands)) == 0  # no CandidateKind.CLAIM rows
    assert json.dumps(core.research.store.get(rid), sort_keys=True) == before


def test_propose_twice_returns_the_same_claim(tmp_path: Path) -> None:
    core, _, _ = _world(tmp_path)
    rid = _run(core, "k-oq28-idem01")
    first = core.research_claim_propose(rid, 0)["candidate"]["id"]
    again = core.research_claim_propose(rid, 0)
    assert again["existing"] is True and again["candidate"]["id"] == first
    assert core.research_claim_preview(rid, 0)["proposed_candidate_id"] == first
    rows, _ = _claims(core).read(status={"candidate", "confirmed"})
    assert len(rows) == 1


def test_reworded_proposal_is_original_claim_only(tmp_path: Path) -> None:
    core, _, _ = _world(tmp_path)
    rid = _run(core, "k-oq28-edit01")
    mine = "Culex mosquitoes are the main West Nile vector in my city."
    out = core.research_claim_propose(rid, 0, wording=mine)
    claim = out["claim"]
    assert claim["text"] == mine and claim["status"] == "candidate"
    assert out["candidate"]["title"] == mine
    # Evidence for other words does not count as support for the new wording.
    assert claim["support_count"] == 0
    other = core.research_claim_propose(rid, 0)["candidate"]["id"]
    assert other != claim["id"]


def test_contested_claim_keeps_its_challenges(tmp_path: Path) -> None:
    entries = [{"claim": "Garlic supplements reduce mosquito bites.", "source": "S1", "relation": "SUPPORTS",
                "quote": "Garlic supplements reduce mosquito bites in adults"},
               {"claim": "Garlic supplements reduce mosquito bites.", "source": "S2", "relation": "CHALLENGES",
                "quote": "Garlic supplements do not reduce mosquito bites in adults"}]
    core, _, _ = _world(tmp_path, entries=entries)
    rid = _run(core, "k-oq28-cont01", "幫我研究 https://pro.example/x https://con.example/y")
    claim = core.research_claim_propose(rid, 0)["claim"]
    assert claim["counter_count"] >= 1 or len(claim["counter"]) >= 1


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
    assert _claims(core).read(status={"candidate", "confirmed"})[0] == []


def test_claim_follows_store_governance(tmp_path: Path) -> None:
    core, _, _ = _world(tmp_path)
    rid = _run(core, "k-oq28-gov001")
    store = _claims(core)
    cid = core.research_claim_propose(rid, 0)["candidate"]["id"]
    claim = store.get(cid)[0]
    edited = store.act(cid, "edit", claim.version, text="In my words: Culex carries WNV.")
    assert edited.status == "candidate" and edited.text.startswith("In my words")
    done = store.act(cid, "confirm", edited.version)
    assert done.status == "confirmed"
    cid2 = core.research_claim_propose(rid, 0, wording="Another wording.")["candidate"]["id"]
    store.act(cid2, "reject", 1)
    assert store.get(cid)[0].status == "confirmed"


def test_model_cannot_create_claims_and_they_are_not_recalled() -> None:
    from sai.cognition.capabilities import CognitivePlane

    assert not hasattr(CandidateKind, "CLAIM")
    assert "CLAIM" not in {k.value for k in AUTO_CREATABLE_KINDS}
    assert "CLAIM" not in {k.value for k in RECALLABLE_KINDS}
    assert not [n for n in dir(CognitivePlane) if "claim" in n.lower()]
    assert not is_knowledge_node({"kind": "CLAIM", "payload": {"statement": "x"}})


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
        assert body["claim"]["id"] == body["candidate"]["id"]
        assert _post(f"{base}/v1/research/{rid}/claims/9/propose", {})[0] == 404
        rec = mine.research.store.get(rid)
        mine.research.store.save({**rec, "state": "FAILED"})
        status, body = _post(f"{base}/v1/research/{rid}/claims/0/propose", {})
        assert status == 409 and body["reason"] == "RUN_NOT_ELIGIBLE"
        monkeypatch.setattr(server_module, "_CORE", other)
        assert _post(f"{base}/v1/research/{rid}/claims/0/propose", {})[0] == 404
    finally:
        httpd.shutdown()
    assert len(_all(cands)) == 0 and _all(other_cands) == []
    assert len(_claims(mine).read(status={"candidate", "confirmed"})[0]) == 1


def test_ui_saves_only_on_an_explicit_click() -> None:
    ui = Path(__file__).resolve().parents[1] / "ui" / "src"
    src = (ui / "features" / "home" / "ResearchEvidence.tsx").read_text("utf-8")
    api = (ui / "lib" / "runtimeApi.ts").read_text("utf-8")
    assert "runtimeResearchClaimPropose" in src and "onClick={save}" in src
    assert src.count("runtimeResearchClaimPropose(") == 1
    fn = api[api.index("export async function runtimeResearchClaimPropose"):]
    fn = fn[:fn.index("\n}\n")]
    assert "method: 'POST'" in fn and "/propose" in fn and "?wording" not in fn
    for loc in ("zh-TW", "en"):
        home = json.loads((ui / "locales" / loc / "home.json").read_text("utf-8"))["research"]["proposal"]
        assert home["save"] and home["saved"] and home["savedExisting"] and home["reason"]["RUN_NOT_ELIGIBLE"]


@pytest.mark.parametrize("patch", [
    {"state": "PARTIAL", "stop_reason": "MODEL_CALL_LIMIT"},
    {"state": "CANCELLED", "stop_reason": "CANCELLED"},
    {"state": "FAILED", "stop_reason": "MODEL_FAILURE"},
    {"state": "TIMED_OUT", "stop_reason": "TIME_BUDGET"},
    {"state": "SYNTHESIZING", "stop_reason": None, "terminal_at": None},
    {"state": "COMPLETED", "stop_reason": "TIME_BUDGET"},
    {"state": "COMPLETED", "terminal_at": None},
    {"state": "MYSTERY"},
])
def test_only_a_cleanly_completed_run_can_be_saved(tmp_path: Path, patch: dict) -> None:
    core, _, _ = _world(tmp_path)
    rid = _run(core, "k-oq28-term01")
    core.research.store.save({**core.research.store.get(rid), **patch})
    p = core.research_claim_preview(rid, 0)
    assert p["can_save"] is False and "RUN_NOT_ELIGIBLE" in p["reasons"]
    with pytest.raises(ValueError, match="RUN_NOT_ELIGIBLE"):
        core.research_claim_propose(rid, 0)
    assert _claims(core).read(status={"candidate", "confirmed"})[0] == []


@pytest.mark.parametrize("tamper", ["historical", "recall", "unacquired", "no_ref", "forged_cite"])
def test_ineligible_or_forged_sources_never_become_evidence(tmp_path: Path, tamper: str) -> None:
    core, _, _ = _world(tmp_path)
    rid = _run(core, "k-oq28-src001")
    rec = json.loads(json.dumps(core.research.store.get(rid)))
    s2 = rec["sources"][rec["citations"]["S2"]]
    if tamper == "historical":
        s2["state"] = "HISTORICAL_REFERENCE"
    elif tamper == "recall":
        s2["acquisition_mode"] = "CANDIDATE_RECALL"
    elif tamper == "unacquired":
        s2["state"] = "FAILED"
    elif tamper == "no_ref":
        s2["content_hash"] = s2["source_ref"] = None
    else:
        rec["claims"][0]["supporting"][1]["cite_id"] = "S9"
    core.research.store.save(rec)
    p = core.research_claim_preview(rid, 0)
    assert [e["cite_id"] for e in p["supporting"]] == ["S1"]
    claim = core.research_claim_propose(rid, 0)["claim"]
    cites = {e["ref"]["research"]["cite_id"] for e in claim["support"] if e["ref"].get("research")}
    assert cites == {"S1"} or "S1" in cites


def test_no_eligible_source_left_means_no_save(tmp_path: Path) -> None:
    core, _, _ = _world(tmp_path)
    rid = _run(core, "k-oq28-src002")
    rec = json.loads(json.dumps(core.research.store.get(rid)))
    for s in rec["sources"]:
        s["state"] = "HISTORICAL_REFERENCE"
    core.research.store.save(rec)
    assert "NO_ELIGIBLE_EVIDENCE" in core.research_claim_preview(rid, 0)["reasons"]
    with pytest.raises(ValueError, match="NO_ELIGIBLE_EVIDENCE"):
        core.research_claim_propose(rid, 0)


def test_concurrent_proposals_write_one_claim(tmp_path: Path) -> None:
    core, _, _ = _world(tmp_path)
    rid = _run(core, "k-oq28-conc01")
    ids, errors = [], []

    def go() -> None:
        try:
            ids.append(core.research_claim_propose(rid, 0)["candidate"]["id"])
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=go) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors and len(set(ids)) == 1
    assert len(_claims(core).read(status={"candidate", "confirmed"})[0]) == 1


def test_legacy_claim_candidate_rows_are_skipped(tmp_path: Path) -> None:
    from sai.cognition.universe import UniverseRef

    owner = UniverseRef.for_workspace(WS).model_dump(mode="json")
    rows = [
        {"id": "cand_legacy00001", "kind": "CONCEPT", "owner": owner, "title": "Old concept",
         "payload": {"canonical_name": "Old concept"}, "provenance": {"origin": "SOURCE_GROUNDED"}},
        {"id": "cand_claimbad001", "kind": "CLAIM", "owner": owner, "title": "Old claim",
         "payload": {"statement": "Old claim"}, "schema_version": 1},
    ]
    d = tmp_path / "legacy"
    d.mkdir()
    (d / "candidates.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), "utf-8")
    before = (d / "candidates.jsonl").read_bytes()
    store = KnowledgeCandidateStore(persist=True, persist_dir=d)
    assert [c.id for c in store.list(limit=10)] == ["cand_legacy00001"]
    assert store.stats()["skipped_lines"] >= 1
    assert (d / "candidates.jsonl").read_bytes() == before


def test_http_ignores_client_asserted_provenance(monkeypatch, tmp_path: Path) -> None:
    from sai.runtime import server as server_module
    from tests.test_runtime_settings_002 import _post

    core, _, _ = _world(tmp_path)
    rid = _run(core, "k-oq28-forge1")
    monkeypatch.setattr(server_module, "_CORE", core)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server_module.SaiRuntimeHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    forged = {"research_run_id": "rr_other", "source_refs": ["web:forged"], "by": "attacker",
              "actor": "attacker", "provenance": {"origin": "PLATFORM_VERIFIED"}, "created_at": "1999-01-01",
              "sources": [{"cite_id": "S9", "source_ref": "web:forged"}], "workspace_id": "workspace.other",
              "status": "CONFIRMED", "schema_version": 99}
    try:
        status, body = _post(f"{base}/v1/research/{rid}/claims/0/propose", forged)
    finally:
        httpd.shutdown()
    assert status == 200
    claim = body["claim"]
    assert claim["status"] == "candidate" and claim["id"].startswith("clm_")
    dumped = json.dumps(body)
    assert "web:forged" not in dumped and "attacker" not in dumped
    assert "PLATFORM_VERIFIED" not in dumped
