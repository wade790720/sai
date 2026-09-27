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


# ---------------------------------------------------------------------------
# OQ-028 contract (owner ticket "Implement Approved OQ-028"): versioned schema,
# trusted server-side provenance, COMPLETED-only persistence, eligible sources,
# material edits, legacy reads, restart / partial write / retry / concurrency.
# ---------------------------------------------------------------------------

from sai.cognition.candidates import (  # noqa: E402
    CLAIM_SCHEMA_VERSION,
    KnowledgeCandidate,
    KnowledgeCandidateStore,
    RevisionConflict,
)
from sai.cognition.universe import UniverseRef  # noqa: E402


def test_claim_schema_is_versioned_and_server_side_required(tmp_path: Path) -> None:
    core, _, _ = _world(tmp_path)
    rid = _run(core, "k-oq28-schema1")
    c = core.research_claim_propose(rid, 0)["candidate"]
    assert c["schema_version"] == CLAIM_SCHEMA_VERSION == 1 and c["created_at"]
    pay = c["payload"]
    rec = core.research.store.get(rid)
    by_cite = {s["cite_id"]: s for s in rec["sources"] if s.get("cite_id")}
    assert [s["cite_id"] for s in pay["sources"]] == ["S1", "S2"]
    for s in pay["sources"]:  # immutable finalized refs, copied from the server-side run record
        src = by_cite[s["cite_id"]]
        assert s["source_ref"] == src["source_ref"] and s["content_hash"] == src["content_hash"]
        assert s["acquisition_mode"] == "FRESH_FETCH" and s["included_at"] == src["included_at"]
    assert c["source_refs"] == [s["source_ref"] for s in pay["sources"]]
    receipt = pay["proposal_receipt"]
    assert receipt["action"] == "EXPLICIT_USER_PROPOSAL" and receipt["actor"] == "user"
    assert receipt["at"] and len(receipt["idempotency_key"]) == 64
    assert pay["consent"] == {"search": "NOT_APPLICABLE", "knowledge_write": "EXPLICIT_USER_PROPOSAL"}
    assert pay["evidence_scope"] == "CURRENT_WORDING"
    owner = UniverseRef.for_workspace(WS)
    with pytest.raises(ValueError):  # a CLAIM without its research provenance cannot exist
        KnowledgeCandidate(kind=CandidateKind.CLAIM, owner=owner, title="x", payload={"statement": "x"})
    with pytest.raises(ValueError):  # nor without its schema version
        KnowledgeCandidate(kind=CandidateKind.CLAIM, owner=owner, title="x", payload=pay, provenance=c["provenance"])
    ok = KnowledgeCandidate(kind=CandidateKind.CLAIM, owner=owner, title="x", payload=pay,
                            provenance=c["provenance"], schema_version=1)
    assert ok.schema_version == 1
    assert KnowledgeCandidate(kind=CandidateKind.CONCEPT, owner=owner, title="legacy").schema_version is None


@pytest.mark.parametrize("patch", [
    {"state": "PARTIAL", "stop_reason": "MODEL_CALL_LIMIT"},
    {"state": "CANCELLED", "stop_reason": "CANCELLED"},
    {"state": "FAILED", "stop_reason": "MODEL_FAILURE"},
    {"state": "TIMED_OUT", "stop_reason": "TIME_BUDGET"},
    {"state": "SYNTHESIZING", "stop_reason": None, "terminal_at": None},
    {"state": "COMPLETED", "stop_reason": "TIME_BUDGET"},  # ambiguous: fail closed
    {"state": "COMPLETED", "terminal_at": None},  # not finalized
    {"state": "MYSTERY"},
])
def test_only_a_cleanly_completed_run_can_be_saved(tmp_path: Path, patch: dict) -> None:
    core, _, cands = _world(tmp_path)
    rid = _run(core, "k-oq28-term01")
    core.research.store.save({**core.research.store.get(rid), **patch})
    p = core.research_claim_preview(rid, 0)
    assert p["can_save"] is False and "RUN_NOT_ELIGIBLE" in p["reasons"]
    with pytest.raises(ValueError, match="RUN_NOT_ELIGIBLE"):
        core.research_claim_propose(rid, 0)
    assert _all(cands) == []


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
    else:  # the ledger row names a cite the run never issued
        rec["claims"][0]["supporting"][1]["cite_id"] = "S9"
    core.research.store.save(rec)
    p = core.research_claim_preview(rid, 0)
    assert [e["cite_id"] for e in p["supporting"]] == ["S1"]
    pay = core.research_claim_propose(rid, 0)["candidate"]["payload"]
    assert [s["cite_id"] for s in pay["sources"]] == ["S1"] and len(pay["supporting"]) == 1


def test_no_eligible_source_left_means_no_save(tmp_path: Path) -> None:
    core, _, cands = _world(tmp_path)
    rid = _run(core, "k-oq28-src002")
    rec = json.loads(json.dumps(core.research.store.get(rid)))
    for s in rec["sources"]:
        s["state"] = "HISTORICAL_REFERENCE"
    core.research.store.save(rec)
    assert "NO_ELIGIBLE_EVIDENCE" in core.research_claim_preview(rid, 0)["reasons"]
    with pytest.raises(ValueError, match="NO_ELIGIBLE_EVIDENCE"):
        core.research_claim_propose(rid, 0)
    assert _all(cands) == []


def test_search_consent_is_recorded_only_when_a_search_was_sent(tmp_path: Path) -> None:
    core, _, _ = _world(tmp_path)
    rid = _run(core, "k-oq28-cons01")
    rec = json.loads(json.dumps(core.research.store.get(rid)))
    grant = {"research_run_id": rid, "client_turn_id": "k-oq28-cons01", "provider": "tavily",
             "egress_host": "api.tavily.com", "max_searches": 5, "granted_at": "2026-09-27T00:00:00+00:00",
             "source": "UI_EXPLICIT"}
    rec["search"].update(requested=True, consent=grant, calls=0)  # consented, but nothing was sent
    core.research.store.save(rec)
    pay = core.research_claim_propose(rid, 0)["candidate"]["payload"]
    assert pay["consent"]["search"] == "NOT_APPLICABLE"
    rec["search"]["calls"] = 1
    core.research.store.save(rec)
    pay = core.research_claim_propose(rid, 0, wording="Culex mosquitoes carry West Nile virus in cities.")[
        "candidate"]["payload"]
    assert pay["consent"]["search"] == grant  # the receipt of the search that happened
    assert pay["consent"]["knowledge_write"] == "EXPLICIT_USER_PROPOSAL"  # never inferred from search consent


def test_trivial_edits_keep_grounding_and_material_edits_become_statements(tmp_path: Path) -> None:
    core, _, _ = _world(tmp_path)
    rid = _run(core, "k-oq28-mat001")
    p = core.research_claim_preview(rid, 0, wording="  culex mosquitoes carry West Nile virus  ")
    assert p["edited"] is False and p["provenance"]["origin"] == "SOURCE_GROUNDED"
    c = core.research_claim_propose(rid, 0)["candidate"]
    same = core.research_claim_propose(rid, 0, wording="Culex mosquitoes carry West Nile virus!")
    assert same["existing"] is True and same["candidate"]["id"] == c["id"]  # the same proposal
    v1 = core.growth.revise(c["id"], fields={"statement": "Culex mosquitoes carry West Nile virus"},
                            expected_revision=0)
    assert v1["provenance"]["origin"] == "SOURCE_GROUNDED" and v1["payload"]["evidence_scope"] == "CURRENT_WORDING"
    v2 = core.growth.revise(c["id"], fields={"statement": "Culex mosquitoes never carry West Nile virus."},
                            expected_revision=1)
    assert v2["provenance"]["origin"] == "USER_STATEMENT" and v2["provenance"].get("support") is None
    assert v2["payload"]["evidence_scope"] == "ORIGINAL_CLAIM_ONLY" and v2["grounding"] is None
    assert v2["payload"]["sources"] == c["payload"]["sources"]  # lineage is immutable
    with pytest.raises(RevisionConflict):  # a stale tab cannot overwrite the newer wording
        core.growth.revise(c["id"], fields={"statement": "stale"}, expected_revision=1)


def test_restart_partial_write_and_retry_stay_idempotent(tmp_path: Path) -> None:
    core, _, _ = _world(tmp_path)
    rid = _run(core, "k-oq28-rest01")
    first = core.research_claim_propose(rid, 0)["candidate"]["id"]
    path = tmp_path / "cand" / "candidates.jsonl"
    with path.open("a", encoding="utf-8") as f:
        f.write('{"id": "cand_torn", "kind": "CLAIM", "owner":')  # a write torn by a crash
    reloaded = KnowledgeCandidateStore(persist=True, persist_dir=tmp_path / "cand")
    assert reloaded.get(first) is not None and reloaded.get("cand_torn") is None
    assert reloaded.stats()["skipped_lines"] == 1
    core.growth.candidates = reloaded  # the runtime after a restart
    again = core.research_claim_propose(rid, 0)
    assert again["existing"] is True and again["candidate"]["id"] == first
    assert len([c for c in reloaded.list(limit=100) if c.kind is CandidateKind.CLAIM]) == 1


def test_concurrent_proposals_write_one_row(tmp_path: Path) -> None:
    core, _, cands = _world(tmp_path)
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
    assert not errors and len(set(ids)) == 1 and len(_all(cands)) == 1
    assert len((tmp_path / "cand" / "candidates.jsonl").read_text("utf-8").splitlines()) == 1


def test_legacy_rows_are_read_unchanged_and_unknown_kinds_skipped(tmp_path: Path) -> None:
    owner = UniverseRef.for_workspace(WS).model_dump(mode="json")
    rows = [
        {"id": "cand_legacy00001", "kind": "CONCEPT", "owner": owner, "title": "Old concept",
         "payload": {"canonical_name": "Old concept"}, "provenance": {"origin": "SOURCE_GROUNDED"}},
        {"id": "cand_future00001", "kind": "FUTURE_KIND", "owner": owner, "title": "From a newer runtime"},
        {"id": "cand_claimbad001", "kind": "CLAIM", "owner": owner, "title": "No provenance",
         "payload": {"statement": "No provenance"}},
    ]
    d = tmp_path / "legacy"
    d.mkdir()
    (d / "candidates.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), "utf-8")
    before = (d / "candidates.jsonl").read_bytes()
    store = KnowledgeCandidateStore(persist=True, persist_dir=d)
    assert [c.id for c in store.list(limit=10)] == ["cand_legacy00001"]  # no backfill, no relabel
    assert store.get("cand_legacy00001").schema_version is None
    assert store.stats()["skipped_lines"] == 2  # unknown kind and an unprovenanced CLAIM fail closed
    assert (d / "candidates.jsonl").read_bytes() == before  # loading never rewrites history


def test_http_ignores_client_asserted_provenance(monkeypatch, tmp_path: Path) -> None:
    from sai.runtime import server as server_module
    from tests.test_runtime_settings_002 import _post

    core, _, cands = _world(tmp_path)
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
    c = body["candidate"]
    assert c["status"] == "CANDIDATE" and c["schema_version"] == 1 and c["owner"]["workspace_id"] == WS
    assert c["payload"]["research_run_id"] == rid and c["payload"]["proposal_receipt"]["actor"] == "user"
    assert "web:forged" not in json.dumps(c) and "attacker" not in json.dumps(c) and "1999" not in c["created_at"]
    assert c["provenance"]["origin"] == "SOURCE_GROUNDED" and len(_all(cands)) == 1


def test_ui_treats_unknown_kinds_as_read_only() -> None:
    ui = Path(__file__).resolve().parents[1] / "ui" / "src" / "features" / "knowledge-universe"
    pu = (ui / "PersonalUniversePanel.tsx").read_text("utf-8")
    assert "SUPPORTED_KINDS" in pu and "!supported" in pu
    assert "evidence_scope" in pu  # edited CLAIMs show old evidence only as the original claim's history
