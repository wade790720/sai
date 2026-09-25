"""KNOWLEDGE-GOV-001 — Edit Before Confirm.

A person may reword an undecided Knowledge Candidate and then, separately,
confirm it. The edit is a governed human action on the existing candidate
log (one new row for the same id, like Confirm/Reject), never a capability
the CognitivePlane can reach, and never a confirmation by itself.

Evidence contract after an edit:
- SOURCE_GROUNDED -> the new wording is the person's, not the source's:
  origin becomes USER_STATEMENT; the old support quote / page / authority
  move to provenance.revised_from; source_refs and source_snapshot stay.
- ASSISTANT_INFERENCE stays ASSISTANT_INFERENCE (editing never makes Sai's
  inference the person's statement or Evidence).
- CONFIRMED still means human acceptance, not verification.
"""

from __future__ import annotations

import json
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from sai.cognition.candidates import (
    CandidateError,
    KnowledgeCandidateStore,
    RevisionConflict,
)
from sai.cognition.capabilities import CAPABILITIES, CognitivePlane
from sai.cognition.growth import GrowthEventStore
from sai.cognition.universe import UniverseRef
from sai.runtime.growth_service import GrowthService
from tests.test_runtime_settings_002 import _post

WS = "workspace.local-default"
SNAP = {"attachment_id": "att_1", "snapshot_version": 1, "text_hash": "h" * 64, "representation": "file"}
GROUNDED = {"origin": "SOURCE_GROUNDED", "run_id": "run_1", "source_refs": ["attachment:att_1"],
            "support": "M1: The Heron survey starts on the north ridge.", "locator": "page:2",
            "source_authority": "USER_SUPPLIED", "representation": "file", "source_snapshot": SNAP}
INFERENCE = {"origin": "ASSISTANT_INFERENCE", "run_id": "run_1"}


def _setup(tmp_path: Path, workspace: str = WS):
    store = KnowledgeCandidateStore(persist=True, persist_dir=tmp_path / "cand")
    growth = GrowthEventStore(persist=True, persist_dir=tmp_path / "grow")
    plane = CognitivePlane(UniverseRef.for_workspace(workspace), candidates=store, growth=growth, run_id="run_1")
    svc = GrowthService(workspace_id=workspace, candidates=store, growth=growth, enabled=True)
    return store, growth, plane, svc


def _concept(plane, prov=GROUNDED, name="Heron survey start"):
    return plane.propose_concept(canonical_name=name, description="Starts on the north ridge.", provenance=dict(prov))


def test_edit_then_explicit_confirm(tmp_path: Path) -> None:
    store, _, plane, svc = _setup(tmp_path)
    c = _concept(plane)
    edited = svc.revise(c.id, fields={"description": "Probably starts near the north ridge."}, expected_revision=0)
    assert edited["status"] == "CANDIDATE"  # an edit is never a confirmation
    assert edited["payload"]["description"] == "Probably starts near the north ridge."
    assert edited["metadata"]["revision"] == 1 and edited["metadata"]["user_edited"] is True
    [entry] = edited["metadata"]["revisions"]
    assert entry["before"] == {"description": "Starts on the north ridge."}
    assert entry["after"] == {"description": "Probably starts near the north ridge."} and entry["by"] == "user"
    confirmed = svc.confirm(c.id, expected_revision=1)
    assert confirmed["status"] == "CONFIRMED" and confirmed["payload"]["description"].startswith("Probably")
    assert confirmed["id"] == c.id and confirmed["metadata"]["revisions"] == edited["metadata"]["revisions"]


def test_grounded_wording_edit_does_not_inherit_the_source(tmp_path: Path) -> None:
    store, _, plane, svc = _setup(tmp_path)
    c = _concept(plane)
    edited = svc.revise(c.id, fields={"canonical_name": "Heron survey"}, expected_revision=0)
    prov = edited["provenance"]
    assert prov["origin"] == "USER_STATEMENT"
    assert prov.get("support") is None and prov.get("locator") is None and prov.get("source_authority") is None
    assert prov["revised_from"] == {"origin": "SOURCE_GROUNDED", "support": GROUNDED["support"], "locator": "page:2",
                                    "source_authority": "USER_SUPPLIED", "representation": "file"}
    assert prov["source_refs"] == ["attachment:att_1"] and prov["source_snapshot"] == SNAP  # kept, not claimed
    assert edited["source_refs"] == c.source_refs
    assert edited["metadata"]["revisions"][0]["grounding"] == "SUPERSEDED"
    assert edited["payload"]["id"] == c.payload["id"]  # relations keep pointing at it
    # recall no longer calls it source-grounded
    from sai.runtime.candidate_recall import format_candidates, retrieve_candidates

    text = format_candidates(retrieve_candidates(request_text="Heron survey", owner=svc.ref, store=store))
    assert "from a file the user supplied" not in text
    # the original row is still in the append-only log
    rows = [json.loads(l) for l in (tmp_path / "cand" / "candidates.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [r["provenance"]["origin"] for r in rows if r["id"] == c.id] == ["SOURCE_GROUNDED", "USER_STATEMENT"]


def test_inference_stays_inference_after_edit(tmp_path: Path) -> None:
    _, _, plane, svc = _setup(tmp_path)
    c = _concept(plane, prov=INFERENCE, name="Survey habit")
    edited = svc.revise(c.id, fields={"description": "Maybe a weekly habit."}, expected_revision=0)
    assert edited["provenance"]["origin"] == "ASSISTANT_INFERENCE"
    assert "revised_from" not in edited["provenance"]


def test_evidence_and_relation_edit_only_their_text(tmp_path: Path) -> None:
    _, _, plane, svc = _setup(tmp_path)
    a, b = _concept(plane, name="Alpha"), _concept(plane, name="Beta")
    rel = plane.propose_relation(source_ref=a.payload["id"], target_ref=b.payload["id"], notes="linked",
                                 provenance=dict(INFERENCE))
    ev = plane.add_evidence(target_ref=a.payload["id"], summary="The report says so.", provenance=dict(GROUNDED))
    r = svc.revise(rel.id, fields={"notes": "loosely linked"}, expected_revision=0)
    assert r["payload"]["notes"] == "loosely linked" and r["payload"]["source_ref"] == a.payload["id"]
    e = svc.revise(ev.id, fields={"summary": "I think the report says so."}, expected_revision=0)
    assert e["payload"]["summary"].startswith("I think") and e["provenance"]["origin"] == "USER_STATEMENT"
    for bad in ({"source_ref": "concept.x"}, {"relation_type": "CAUSES"}):
        with pytest.raises(CandidateError):
            svc.revise(rel.id, fields=bad, expected_revision=1)
    with pytest.raises(CandidateError):
        svc.revise(a.id, fields={"canonical_name": "   "}, expected_revision=0)
    with pytest.raises(CandidateError):
        svc.revise(a.id, fields={"description": "x" * 2001}, expected_revision=0)
    with pytest.raises(CandidateError):
        svc.revise(a.id, fields={"description": 5}, expected_revision=0)  # type: ignore[dict-item]


def test_cancel_and_no_op_write_nothing(tmp_path: Path) -> None:
    store, _, plane, svc = _setup(tmp_path)
    c = _concept(plane)
    path = tmp_path / "cand" / "candidates.jsonl"
    before = path.read_bytes()
    same = svc.revise(c.id, fields={"description": "Starts on the north ridge."}, expected_revision=0)
    assert same["metadata"].get("revision", 0) == 0 and path.read_bytes() == before
    # Cancel is the UI not sending anything: the candidate is exactly as proposed.
    assert svc.get_candidate(c.id)["payload"] == c.payload


def test_confirm_and_reject_unchanged_and_decided_candidates_are_locked(tmp_path: Path) -> None:
    _, _, plane, svc = _setup(tmp_path)
    a, b = _concept(plane, name="A1"), _concept(plane, name="B1")
    assert svc.confirm(a.id)["status"] == "CONFIRMED"  # no expected_revision: old clients still work
    assert svc.reject(b.id, reason="wrong")["status"] == "REJECTED"
    for cid in (a.id, b.id):
        with pytest.raises(CandidateError):
            svc.revise(cid, fields={"description": "changed"}, expected_revision=0)
    reinf = plane.strengthen(target_ref=a.payload["id"], note="seen again", provenance=dict(INFERENCE))
    with pytest.raises(KeyError):
        svc.revise(reinf.id, fields={"note": "x"}, expected_revision=0)


def test_workspace_ownership(tmp_path: Path) -> None:
    store, growth, plane, _ = _setup(tmp_path)
    c = _concept(plane)
    other = GrowthService(workspace_id="workspace.other", candidates=store, growth=growth, enabled=True)
    with pytest.raises(KeyError):
        other.revise(c.id, fields={"description": "hijack"}, expected_revision=0)
    assert store.get(c.id).payload["description"] == "Starts on the north ridge."


def test_version_conflict_and_confirm_of_a_stale_view(tmp_path: Path) -> None:
    _, _, plane, svc = _setup(tmp_path)
    c = _concept(plane)
    svc.revise(c.id, fields={"description": "first"}, expected_revision=0)
    with pytest.raises(RevisionConflict) as exc:
        svc.revise(c.id, fields={"description": "second tab"}, expected_revision=0)
    assert exc.value.current_revision == 1
    with pytest.raises(RevisionConflict):
        svc.confirm(c.id, expected_revision=0)  # the person saw the old wording
    assert svc.get_candidate(c.id)["status"] == "CANDIDATE"


def test_concurrent_edits_one_wins(tmp_path: Path) -> None:
    store, _, plane, svc = _setup(tmp_path)
    c = _concept(plane)
    results: list[str] = []

    def edit(text: str) -> None:
        try:
            svc.revise(c.id, fields={"description": text}, expected_revision=0)
            results.append("ok")
        except RevisionConflict:
            results.append("conflict")

    threads = [threading.Thread(target=edit, args=(f"edit {i}",)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == ["conflict"] * 7 + ["ok"]
    assert store.get(c.id).metadata["revision"] == 1


def test_retry_replay_and_restart(tmp_path: Path) -> None:
    store, growth, plane, svc = _setup(tmp_path)
    c = _concept(plane)
    first = svc.revise(c.id, fields={"description": "revised"}, expected_revision=0)
    again = svc.revise(c.id, fields={"description": "revised"}, expected_revision=0)  # retried send
    assert again["metadata"]["revision"] == 1 == first["metadata"]["revision"]
    lines = (tmp_path / "cand" / "candidates.jsonl").read_text(encoding="utf-8").splitlines()
    assert sum(1 for l in lines if json.loads(l)["id"] == c.id) == 2  # proposal + one edit
    events_before = len(growth.list(limit=1000))
    # restart: new stores over the same files
    store2 = KnowledgeCandidateStore(persist=True, persist_dir=tmp_path / "cand")
    svc2 = GrowthService(workspace_id=WS, candidates=store2,
                         growth=GrowthEventStore(persist=True, persist_dir=tmp_path / "grow"), enabled=True)
    after = svc2.get_candidate(c.id)
    assert after["payload"]["description"] == "revised" and after["metadata"]["revision"] == 1
    assert svc2.confirm(c.id, expected_revision=1)["status"] == "CONFIRMED"
    assert len(svc2.list_candidates()) == len(svc.list_candidates())  # no duplicate candidate
    assert len(growth.list(limit=1000)) == events_before  # no Growth side effect


def test_the_plane_cannot_edit() -> None:
    assert not any("revise" in v or "edit" in v for v in CAPABILITIES.values())
    assert not hasattr(CognitivePlane, "revise") and not hasattr(CognitivePlane, "revise_candidate")


def test_http_revise_confirm_and_guards(monkeypatch, tmp_path: Path) -> None:
    from sai.runtime import server as server_module
    from sai.runtime.core import SaiCore

    core = SaiCore(prefer_mock=True, development_mode=True, growth_enabled=True)
    store = core.growth.candidates
    plane = CognitivePlane(core.growth.ref, candidates=store, growth=core.growth.growth, run_id="run_1")
    c = _concept(plane)
    monkeypatch.setattr(server_module, "_CORE", core)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server_module.SaiRuntimeHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}/v1/growth/candidates/{c.id}"
    try:
        status, body = _post(f"{base}/revise", {"fields": {"description": "revised"}, "expected_revision": 0})
        assert status == 200 and body["candidate"]["metadata"]["revision"] == 1 and body["changed"] is True
        status, body = _post(f"{base}/revise", {"fields": {"description": "other"}, "expected_revision": 0})
        assert status == 409 and body["error"] == "revision_conflict" and body["current_revision"] == 1
        status, _ = _post(f"{base}/revise", {"fields": {"description": "x"}, "expected_revision": 1},
                          origin="https://evil.example")
        assert status == 403
        status, _ = _post(f"{base}/revise", {"fields": {"canonical_name": ""}, "expected_revision": 1})
        assert status == 400
        status, _ = _post(f"{base}/confirm", {"by": "user", "expected_revision": 0})
        assert status == 409
        status, body = _post(f"{base}/confirm", {"by": "user", "expected_revision": 1})
        assert status == 200 and body["candidate"]["status"] == "CONFIRMED"
        status, _ = _post(f"{base}/revise", {"fields": {"description": "late"}, "expected_revision": 1})
        assert status == 400  # decided: locked
        status, _ = _post(f"http://127.0.0.1:{httpd.server_address[1]}/v1/growth/candidates/cand_nope/revise",
                          {"fields": {"description": "x"}, "expected_revision": 0})
        assert status == 404
    finally:
        httpd.shutdown()


def test_inspector_offers_edit_preview_and_cancel_bilingually() -> None:
    root = Path(__file__).resolve().parents[1]
    src = (root / "ui" / "src" / "features" / "knowledge-universe" / "PersonalUniversePanel.tsx").read_text(encoding="utf-8")
    for needle in ("編輯後確認", "Edit before confirming", "取消", "Cancel", "預覽", "Preview",
                   "aria-label", "你修改過的文字", "role=\"status\""):
        assert needle in src, needle
    api = (root / "ui" / "src" / "lib" / "runtimeApi.ts").read_text(encoding="utf-8")
    assert "/revise" in api and "expected_revision" in api
