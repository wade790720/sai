"""RUNTIME-CHAT-003E: multimodal Knowledge admission, authority and retention.

Attachment material travels the existing path only: turn -> knowledge_basis
-> Growth -> KNOWLEDGE-TRUST-002 support check -> Candidate (-> Confirmed) ->
recall / Personal World placement. What this suite pins down:

  * a grounded Candidate records WHAT it rests on (source_authority,
    representation, source_snapshot), USER_SUPPLIED file text, MODEL_DERIVED
    image transcription, and nothing upgrades that: not confirmation, not
    recall, not World placement, not a restart;
  * a model's visual description never grounds anything and never becomes
    Evidence, however exactly it is quoted back;
  * snapshots live by reference: a Candidate (any status) or an unfinished job
    keeps one; raw bytes may expire; unreferenced snapshots still go.

Isolated stores (TEST-ISOLATION-001); every model is a scripted fake.
"""

from __future__ import annotations

import base64
import json
import os
import threading
from pathlib import Path
from typing import Any

import pytest

from sai.attachments import AttachmentService
from sai.cognition.candidates import KnowledgeCandidateStore
from sai.cognition.growth import GrowthEventStore
from sai.vocabulary import CONFIRMED_STATUS, REJECTED_STATUS
from sai.runtime.candidate_recall import format_candidates, retrieve_candidates
from sai.runtime.cognition_worker import CognitionWorker
from sai.runtime.conversation import ConversationStore
from sai.runtime.growth_service import GrowthService
from sai.runtime.schema import SaiRequest
from tests.isolation import FakeVision, isolated_core
from tests.test_living_003 import FakeRouter, concept, proposal
from tests.test_runtime_chat_003b import make_pdf, up
from tests.test_runtime_chat_003c import image
from tests.growth_rows import candidate_rows

# ADR-064 (B2): these tests exercise conversation growth, now opt-in.
pytestmark = pytest.mark.usefixtures("conversation_growth_on")


WS = "workspace.local-default"
DOC = b"Project Heron: the field survey starts on the north ridge and covers eleven plots."
DOC_Q = "the field survey starts on the north ridge"
PAGES = ["ALPHA_ONLY_PAGE_ONE. The harbour ferry leaves from pier north.",
         "EVIDENCE_ONLY_PAGE_TWO. The observatory dome was repainted in cobalt blue.",
         "PAGE_THREE_DIFFERENT. Lunch is served in the east wing cafeteria."]
VISION = {"image_kind": "chart", "visible_text": "SALES BY QUARTER",
          "description": "A bar chart whose bars rise steadily from left to right, suggesting growing sales.",
          "uncertain": ""}


def turn(core, text, recs, monkeypatch, answer="Answer. [S1]"):
    real = core.router.generate_request

    def scripted(request, **kw):
        resp = real(request, **kw)
        resp.text = answer
        return resp

    monkeypatch.setattr(core.router, "generate_request", scripted)
    meta: dict[str, Any] = {"attachments": [r.summary() for r in recs]}
    if core.attachments.vision is not None:
        meta["vision_consent"] = core.attachments.vision.eligible()
    resp = core.handle(SaiRequest(input=text, metadata=meta))
    monkeypatch.undo()
    return [b for b in resp.metadata["knowledge_basis"] if b.get("attachment")]


def growth_for(tmp_path, core, *concepts, evidence=(), name="g") -> GrowthService:
    g = GrowthService(workspace_id=WS,
                      candidates=KnowledgeCandidateStore(persist=True, persist_dir=tmp_path / name / "cand"),
                      growth=GrowthEventStore(persist=True, persist_dir=tmp_path / name / "grow"),
                      router=FakeRouter(proposal(concepts=list(concepts), evidence=list(evidence))), enabled=True)
    g.attachment_resolver = lambda b: core.attachments.material_for(b, core.workspace_id)
    core.growth = g
    return g


def grow(g, basis, run="run_1"):
    return g.from_conversation(thread_id="t", run_id=run, user_text="q", assistant_text="a", knowledge_basis=basis)


def prov_by_title(g) -> dict[str, dict]:
    return {c["title"]: c["provenance"] for c in candidate_rows(g)}


def grounded(name, material, quote, **over):
    return concept(name, origin="SOURCE_GROUNDED", material=material, support=quote, description=quote, **over)


def snapshot_files(tmp_path) -> list[Path]:
    return list((tmp_path / "att" / "snapshots").rglob("*.json"))


def test_a_txt_claim_is_grounded_in_user_supplied_file_text(tmp_path, monkeypatch):
    core = isolated_core(tmp_path)
    rec = up(core.attachments, DOC, "heron.txt")
    g = growth_for(tmp_path, core, grounded("Survey Start", "M1", DOC_Q),
                   concept("Survey Is Well Planned", origin="SOURCE_GROUNDED", material="M1",
                           support="a careful and well planned survey"))
    grow(g, turn(core, "where does the survey start?", [rec], monkeypatch))
    p = prov_by_title(g)
    s = p["Survey Start"]
    assert s["origin"] == "SOURCE_GROUNDED" and s["source_authority"] == "USER_SUPPLIED"
    assert s["representation"] == "file" and s["locator"] is None
    assert s["source_snapshot"]["attachment_id"] == rec.attachment_id
    assert s["source_snapshot"]["representation"] == "text" and s["source_snapshot"]["text_hash"]
    w = p["Survey Is Well Planned"]
    assert w["origin"] == "ASSISTANT_INFERENCE" and w["source_authority"] is None and w["source_snapshot"] is None


def test_a_pdf_page_claim_keeps_its_verified_page_and_snapshot(tmp_path, monkeypatch):
    core = isolated_core(tmp_path)
    rec = up(core.attachments, make_pdf(PAGES), "facts.pdf")
    basis = turn(core, "observatory ferry lunch?", [rec], monkeypatch)
    mid = {b["page"]: f"M{i + 1}" for i, b in enumerate(basis)}
    g = growth_for(tmp_path, core, grounded("Dome Colour", mid[2], "The observatory dome was repainted in cobalt blue"),
                   grounded("Wrong Page", mid[3], "The observatory dome was repainted in cobalt blue"))
    grow(g, basis)
    p = prov_by_title(g)
    assert p["Dome Colour"]["locator"] == "page:2" and p["Dome Colour"]["source_authority"] == "USER_SUPPLIED"
    assert p["Wrong Page"]["origin"] == "ASSISTANT_INFERENCE" and p["Wrong Page"]["locator"] is None


@pytest.fixture
def chart(tmp_path):
    core = isolated_core(tmp_path, vision=FakeVision(reply=VISION))
    rec = up(core.attachments, image(), "chart.png")
    return core, rec


def mats(basis):
    return {b["representation"]: f"M{i + 1}" for i, b in enumerate(basis)}


def test_b_ocr_grounds_only_relative_to_the_model_transcription(tmp_path, chart, monkeypatch):
    core, rec = chart
    basis = turn(core, "what does the chart say?", [rec], monkeypatch)
    m = mats(basis)
    g = growth_for(tmp_path, core, grounded("Chart Title", m["ocr"], "SALES BY QUARTER"))
    grow(g, basis)
    p = prov_by_title(g)["Chart Title"]
    assert p["origin"] == "SOURCE_GROUNDED"
    assert p["source_authority"] == "MODEL_DERIVED" and p["representation"] == "image_ocr"
    assert p["source_snapshot"]["representation"] == "ocr"
    assert "[image_ocr, MODEL_DERIVED]" in p["support"]


def test_b_confirm_recall_and_restart_never_upgrade_ocr_authority(tmp_path, chart, monkeypatch):
    core, rec = chart
    basis = turn(core, "what does the chart say?", [rec], monkeypatch)
    g = growth_for(tmp_path, core, grounded("Chart Title", mats(basis)["ocr"], "SALES BY QUARTER"))
    grow(g, basis)
    cid = candidate_rows(g)[0]["id"]
    before = dict(candidate_rows(g)[0]["provenance"])
    g.candidates.set_status(cid, CONFIRMED_STATUS)
    restarted = KnowledgeCandidateStore(persist=True, persist_dir=tmp_path / "g" / "cand")
    c = restarted.get(cid)
    assert c.status == CONFIRMED_STATUS and c.provenance == before
    items = retrieve_candidates(request_text="chart title sales quarter", owner=c.owner, store=restarted)
    line = format_candidates(items)
    assert "vision model's transcription" in line and "does not prove what the image shows" in line
    assert "externally verified" in line


def test_c_visual_description_never_grounds_or_becomes_evidence(tmp_path, chart, monkeypatch):
    core, rec = chart
    basis = turn(core, "what does the chart show?", [rec], monkeypatch)
    desc = mats(basis)["vision_description"]
    quote = "bars rise steadily from left to right"
    g = growth_for(tmp_path, core,
                   grounded("Sales Are Growing", desc, quote),
                   concept("Upward Trend", origin="ASSISTANT_INFERENCE", description="the chart may show growth"),
                   evidence=[{"target": "Sales Are Growing", "summary": quote, "stance": "SUPPORTS",
                              "origin": "SOURCE_GROUNDED", "material": desc, "support": quote,
                              "rationale": "the description says so"}])
    outcome = grow(g, basis)
    p = prov_by_title(g)
    assert p["Sales Are Growing"]["origin"] == "ASSISTANT_INFERENCE"
    assert p["Sales Are Growing"]["source_authority"] is None and p["Sales Are Growing"]["source_snapshot"] is None
    assert p["Upward Trend"]["origin"] == "ASSISTANT_INFERENCE"
    assert not [c for c in candidate_rows(g) if c["kind"] == "evidence"]
    reasons = [d["reason"] for d in outcome.downgraded] + [r["reason"] for r in outcome.rejected]
    assert any("interpretation, not a source" in r for r in reasons)
    assert any("not evidence" in r for r in reasons)


def expire_blob(core, rec):
    core.attachments.remove(rec.attachment_id, WS) if core.attachments.store.records[rec.attachment_id].state == "UPLOADED" \
        else core.attachments.lifecycle._expire(rec)
    core.attachments.lifecycle.run()


def test_d_candidate_keeps_its_snapshot_after_the_raw_bytes_go(tmp_path, monkeypatch):
    core = isolated_core(tmp_path)
    rec = up(core.attachments, DOC, "heron.txt")
    basis = turn(core, "survey?", [rec], monkeypatch)
    g = growth_for(tmp_path, core, grounded("Survey Start", "M1", DOC_Q))
    grow(g, basis)
    expire_blob(core, rec)
    assert not core.attachments.store.blob_path(rec.sha256).exists()
    assert len(snapshot_files(tmp_path)) == 1
    fresh = AttachmentService(root=tmp_path / "att")
    assert DOC_Q in (fresh.material_for(basis[0], WS) or "")
    assert fresh.material_for(basis[0], "workspace.someone-else") is None


def test_d_unreferenced_snapshot_still_cleans_up(tmp_path, monkeypatch):
    core = isolated_core(tmp_path)
    rec = up(core.attachments, DOC, "heron.txt")
    turn(core, "survey?", [rec], monkeypatch)
    growth_for(tmp_path, core)
    expire_blob(core, rec)
    assert snapshot_files(tmp_path) == []


@pytest.mark.parametrize("status", [CONFIRMED_STATUS, REJECTED_STATUS])
def test_d_confirmed_and_rejected_candidates_both_keep_provenance(tmp_path, monkeypatch, status):
    core = isolated_core(tmp_path)
    rec = up(core.attachments, DOC, "heron.txt")
    g = growth_for(tmp_path, core, grounded("Survey Start", "M1", DOC_Q))
    grow(g, turn(core, "survey?", [rec], monkeypatch))
    g.candidates.set_status(candidate_rows(g)[0]["id"], status)
    expire_blob(core, rec)
    assert len(snapshot_files(tmp_path)) == 1


def test_d_an_id_drawn_from_any_random_bytes_keeps_provenance(tmp_path, monkeypatch):
    """In base64 these bytes spell sk-..., which scrub_secrets redacts as an API key."""
    drawn = base64.urlsafe_b64decode("AAAAsk-AAAAAAAAAAAAAAAAA")
    monkeypatch.setattr("secrets.token_bytes", lambda n=None: drawn[:n])
    core = isolated_core(tmp_path)
    rec = up(core.attachments, DOC, "heron.txt")
    g = growth_for(tmp_path, core, grounded("Survey Start", "M1", DOC_Q))
    grow(g, turn(core, "survey?", [rec], monkeypatch))
    g.candidates.set_status(candidate_rows(g)[0]["id"], REJECTED_STATUS)
    expire_blob(core, rec)
    assert len(snapshot_files(tmp_path)) == 1


def test_d_a_job_that_finishes_during_cleanup_keeps_its_snapshot(tmp_path, monkeypatch):
    core = isolated_core(tmp_path)
    rec = up(core.attachments, DOC, "heron.txt")
    g = growth_for(tmp_path, core, grounded("Survey Start", "M1", DOC_Q))
    basis = turn(core, "survey?", [rec], monkeypatch)
    job = core.cognition_jobs.enqueue(run_id="run_1", thread_id="t", workspace_id=WS, universe_id="u",
                                      user_text="q", assistant_text="a", knowledge_basis=basis)
    finished = []

    def then_finish_job(read):
        def wrapped(**kw):
            rows = read(**kw)
            if not finished:
                finished.append(True)
                grow(g, basis)
                core.cognition_jobs.mark_succeeded(job.id)
            return rows
        return wrapped

    monkeypatch.setattr(g.candidates, "list", then_finish_job(g.candidates.list))
    monkeypatch.setattr(core.cognition_jobs, "list_recent", then_finish_job(core.cognition_jobs.list_recent))
    expire_blob(core, rec)
    assert finished and candidate_rows(g)[0]["provenance"]["source_snapshot"]
    assert len(snapshot_files(tmp_path)) == 1


def test_d_a_file_sent_again_after_cleanup_gets_a_stored_snapshot(tmp_path, monkeypatch):
    core = isolated_core(tmp_path)
    first = up(core.attachments, DOC, "heron.txt")
    turn(core, "survey?", [first], monkeypatch)
    expire_blob(core, first)
    assert snapshot_files(tmp_path) == []
    again = up(core.attachments, DOC, "heron.txt")
    g = growth_for(tmp_path, core, grounded("Survey Start", "M1", DOC_Q))
    grow(g, turn(core, "survey?", [again], monkeypatch))
    assert candidate_rows(g)[0]["provenance"]["source_snapshot"]["attachment_id"] == again.attachment_id
    assert len(snapshot_files(tmp_path)) == 1


@pytest.mark.parametrize("refusals, stored", [(1, 1), (None, 0)])
def test_d_a_refused_rename_never_leaves_a_reference_to_a_missing_snapshot(tmp_path, monkeypatch, refusals, stored):
    core = isolated_core(tmp_path)
    rec = up(core.attachments, DOC, "heron.txt")
    g = growth_for(tmp_path, core, grounded("Survey Start", "M1", DOC_Q))
    real, refused = os.replace, []

    def replace(src, dst):
        if "snapshots" in Path(dst).parts and (refusals is None or len(refused) < refusals):
            refused.append(dst)
            raise PermissionError("in use")
        return real(src, dst)

    monkeypatch.setattr("os.replace", replace)
    grow(g, turn(core, "survey?", [rec], monkeypatch))
    assert refused and len(snapshot_files(tmp_path)) == stored
    assert bool(candidate_rows(g)[0]["provenance"]["source_snapshot"]) == bool(stored)


def alongside(action) -> threading.Thread:
    """Run `action` on a second thread, as far as the locks of the calling thread let it."""
    thread = threading.Thread(target=action)
    thread.start()
    thread.join(0.5)
    return thread


def test_d_cleanup_between_storing_the_bytes_and_the_record_keeps_the_upload(tmp_path, monkeypatch):
    service = AttachmentService(root=tmp_path / "att")
    save, threads = service.store.save, []

    def cleanup_then_save(rec):
        threads.append(alongside(service.lifecycle.run))
        save(rec)

    monkeypatch.setattr(service.store, "save", cleanup_then_save)
    rec = up(service, DOC, "heron.txt")
    threads[0].join()
    assert service.store.blob_path(rec.sha256).is_file()


def test_d_removing_one_copy_during_an_upload_of_the_same_bytes_keeps_the_new_one(tmp_path, monkeypatch):
    service = AttachmentService(root=tmp_path / "att")
    first = up(service, DOC, "a.txt")
    delete, threads, again = service.store.delete_blob, [], []

    def upload_then_delete(sha):
        threads.append(alongside(lambda: again.append(up(service, DOC, "b.txt"))))
        delete(sha)

    monkeypatch.setattr(service.store, "delete_blob", upload_then_delete)
    service.remove(first.attachment_id, WS)
    threads[0].join()
    assert service.resolve(again[0].attachment_id, WS)


def test_d_a_concept_grown_again_from_a_file_keeps_that_files_snapshot(tmp_path, monkeypatch):
    core = isolated_core(tmp_path)
    old = up(core.attachments, DOC, "heron.txt")
    g = growth_for(tmp_path, core, grounded("Survey Start", "M1", DOC_Q))
    grow(g, turn(core, "survey?", [old], monkeypatch))
    stored = json.loads((tmp_path / "g" / "cand" / "candidates.jsonl").read_text(encoding="utf-8"))
    assert "source_snapshots" not in stored["metadata"]

    g = growth_for(tmp_path, core, grounded("Survey Start", "M1", DOC_Q))
    new = up(core.attachments, DOC + b" Second edition.", "heron-2.txt")
    basis = turn(core, "survey?", [new], monkeypatch)
    grow(g, basis, run="run_2")
    g = growth_for(tmp_path, core)
    [concept_row] = candidate_rows(g)
    assert len(concept_row["source_refs"]) == 2
    expire_blob(core, old)
    expire_blob(core, new)
    assert len(snapshot_files(tmp_path)) == 2
    assert DOC_Q in (core.attachments.material_for(basis[0], WS) or "")


def turn_growth(core, basis):
    return core._turn_growth(provider="mock", thread_id="t", run_id="run_1", user_text="q", assistant_text="a",
                             knowledge_basis=basis)


def test_d_cleanup_during_inline_growth_keeps_the_snapshot(tmp_path, monkeypatch):
    core = isolated_core(tmp_path)
    rec = up(core.attachments, DOC, "heron.txt")
    basis = turn(core, "survey?", [rec], monkeypatch)
    g = growth_for(tmp_path, core, grounded("Survey Start", "M1", DOC_Q))
    extract = g.router.generate_request

    def expire_then_extract(request, **kw):
        expire_blob(core, rec)
        return extract(request, **kw)

    monkeypatch.setattr(g.router, "generate_request", expire_then_extract)
    turn_growth(core, basis)
    assert candidate_rows(g)[0]["provenance"]["source_snapshot"]
    assert len(snapshot_files(tmp_path)) == 1
    g.candidates = KnowledgeCandidateStore(persist=True, persist_dir=tmp_path / "empty")
    core.attachments.lifecycle.run()
    assert snapshot_files(tmp_path) == []


def test_d_growth_that_starts_during_cleanup_never_cites_a_deleted_snapshot(tmp_path, monkeypatch):
    core = isolated_core(tmp_path)
    rec = up(core.attachments, DOC, "heron.txt")
    basis = turn(core, "survey?", [rec], monkeypatch)
    g = growth_for(tmp_path, core, grounded("Survey Start", "M1", DOC_Q))
    read, threads = g.candidates.list, []

    def read_then_grow(**kw):
        rows = read(**kw)
        if not threads:
            threads.append(None)
            threads[0] = alongside(lambda: turn_growth(core, basis))
        return rows

    monkeypatch.setattr(g.candidates, "list", read_then_grow)
    expire_blob(core, rec)
    threads[0].join()
    [row] = candidate_rows(g)
    assert bool(row["provenance"]["source_snapshot"]) == bool(snapshot_files(tmp_path))


def test_d_unfinished_job_protects_then_releases(tmp_path, monkeypatch):
    core = isolated_core(tmp_path)
    rec = up(core.attachments, DOC, "heron.txt")
    growth_for(tmp_path, core)
    answer = "It starts on the north ridge. [S1]"
    real = core.router.generate_request
    monkeypatch.setattr(core.router, "generate_request",
                        lambda request, **kw: (lambda r: (setattr(r, "text", answer), r)[1])(real(request, **kw)))
    resp, _ = core.chat(SaiRequest(input="survey?", metadata={"attachments": [rec.summary()]}),
                        async_cognition=True, attachment_records=[rec])
    job = core.cognition_jobs.get(resp.metadata["cognition"]["job_id"])
    expire_blob(core, rec)
    assert len(snapshot_files(tmp_path)) == 1
    core.cognition_jobs.mark_succeeded(job.id)
    core.attachments.lifecycle.run()
    assert snapshot_files(tmp_path) == []


def test_d_shared_blob_snapshot_survives_while_another_handle_is_live(tmp_path, monkeypatch):
    core = isolated_core(tmp_path)
    a, b = up(core.attachments, DOC, "a.txt"), up(core.attachments, DOC, "b.txt")
    turn(core, "survey?", [a], monkeypatch)
    growth_for(tmp_path, core)
    core.attachments.remove(a.attachment_id, WS)
    core.attachments.lifecycle.run()
    assert len(snapshot_files(tmp_path)) == 1 and core.attachments.store.blob_path(b.sha256).exists()


def test_d_quota_eviction_respects_protected_snapshots(tmp_path, monkeypatch):
    import dataclasses

    core = isolated_core(tmp_path)
    core.attachments.limits = dataclasses.replace(core.attachments.limits, blob_budget_bytes=len(DOC) + 10)
    core.attachments.lifecycle.limits = core.attachments.limits
    rec = up(core.attachments, DOC, "heron.txt")
    g = growth_for(tmp_path, core, grounded("Survey Start", "M1", DOC_Q))
    grow(g, turn(core, "survey?", [rec], monkeypatch))
    up(core.attachments, b"x" * (len(DOC) - 5), "big.txt")
    core.attachments.lifecycle.run()
    assert not core.attachments.store.blob_path(rec.sha256).exists()
    assert any(p.name.startswith(rec.sha256) for p in snapshot_files(tmp_path))


def test_d_protector_failure_deletes_nothing(tmp_path, monkeypatch):
    core = isolated_core(tmp_path)
    rec = up(core.attachments, DOC, "heron.txt")
    turn(core, "survey?", [rec], monkeypatch)
    growth_for(tmp_path, core)
    monkeypatch.setattr(core.growth.candidates, "list", lambda **kw: (_ for _ in ()).throw(OSError("store down")))
    expire_blob(core, rec)
    assert len(snapshot_files(tmp_path)) == 1


def test_d_tampered_description_fails_closed(tmp_path, chart, monkeypatch):
    core, rec = chart
    basis = turn(core, "chart?", [rec], monkeypatch)
    path = snapshot_files(tmp_path)[0]
    data = json.loads(path.read_text(encoding="utf-8"))
    data["description"] = "A photo of a cat."
    path.write_text(json.dumps(data), encoding="utf-8")
    fresh = AttachmentService(root=tmp_path / "att")
    for b in basis:
        assert fresh.material_for(b, WS) is None


def test_d_deleting_the_conversation_does_not_release_knowledge_provenance(tmp_path, monkeypatch):
    core = isolated_core(tmp_path)
    core.conversations = ConversationStore(persist=True, persist_dir=tmp_path / "conv")
    rec = up(core.attachments, DOC, "heron.txt")
    g = growth_for(tmp_path, core, grounded("Survey Start", "M1", DOC_Q))
    grow(g, turn(core, "survey?", [rec], monkeypatch))
    thread = core.conversations.create_thread(workspace_id=core.workspace_id, title="t").to_safe_dict()
    core.delete_thread(thread["id"])
    expire_blob(core, rec)
    assert len(snapshot_files(tmp_path)) == 1


def test_g_j_world_gets_the_candidate_by_reference_and_retries_add_nothing(tmp_path, monkeypatch):
    from tests.test_world_001e2 import build_core

    core, growth_router, world_router = build_core(
        tmp_path, growth_payload=proposal(concepts=[grounded("Survey Start", "M1", DOC_Q)]))
    core.conversations = ConversationStore(persist=True, persist_dir=tmp_path / "conv")
    core.attachments = AttachmentService(root=tmp_path / "att")
    core.growth.attachment_resolver = lambda b: core.attachments.material_for(b, core.workspace_id)
    core.attachments.lifecycle.snapshot_protectors.append(core._referenced_snapshots)
    rec = up(core.attachments, DOC, "heron.txt")
    real = core.router.generate_request
    monkeypatch.setattr(core.router, "generate_request",
                        lambda request, **kw: (lambda r: (setattr(r, "text", "North ridge. [S1]"), r)[1])(real(request, **kw)))
    req = SaiRequest(input="我正在規劃 Heron 田野調查，調查從哪裡開始？", metadata={"attachments": [rec.summary()]})
    first, _ = core.chat(req, async_cognition=True, client_turn_id="ctid-003e-0001", attachment_records=[rec])
    worker = CognitionWorker(core=core)
    worker.process_job(core.cognition_jobs.get(first.metadata["cognition"]["job_id"]))
    cands = candidate_rows(core.growth)
    placements = core.domain_placements.list_all(workspace_id=core.workspace_id)
    survey = next(c for c in cands if c["title"] == "Survey Start")
    assert survey["provenance"]["source_authority"] == "USER_SUPPLIED"
    assert all(p.knowledge_ref != "" for p in placements)
    for _ in range(2):
        again, _ = core.chat(req, async_cognition=True, client_turn_id="ctid-003e-0001", attachment_records=[rec])
        assert again.metadata["turn"]["replayed"]
    worker.process_job(core.cognition_jobs.get(first.metadata["cognition"]["job_id"]))
    assert len(candidate_rows(core.growth)) == len(cands)
    assert len(core.domain_placements.list_all(workspace_id=core.workspace_id)) == len(placements)
    assert len(growth_router.requests) == 1 and len(world_router.requests) == 1
    assert (
        next(c for c in candidate_rows(core.growth) if c["title"] == "Survey Start")["provenance"]
        == survey["provenance"]
    )


def test_n_provenance_holds_references_not_bytes_or_paths(tmp_path, chart, monkeypatch):
    core, rec = chart
    basis = turn(core, "chart?", [rec], monkeypatch)
    g = growth_for(tmp_path, core, grounded("Chart Title", mats(basis)["ocr"], "SALES BY QUARTER"))
    grow(g, basis)
    blob = json.dumps(candidate_rows(g), ensure_ascii=False)
    assert str(tmp_path) not in blob and ":\\\\" not in blob and "base64" not in blob and "\\\\x89PNG" not in blob
    snap = candidate_rows(g)[0]["provenance"]["source_snapshot"]
    assert set(snap) == {"attachment_id", "snapshot_version", "text_hash", "representation"}
    assert "vision-003c" in snap["snapshot_version"] and "fakevis:see-1" in snap["snapshot_version"]


def test_d_a_core_with_in_memory_candidates_never_cleans_durable_snapshots(tmp_path, monkeypatch):
    from sai.runtime.core import SaiCore

    monkeypatch.setenv("SAI_ROOT", str(tmp_path / "root"))
    core = SaiCore(prefer_mock=True, persist_attachments=True)
    rec = up(core.attachments, DOC, "heron.txt")
    core.attachments.extract(rec)
    core.attachments.remove(rec.attachment_id, WS)
    core.attachments.lifecycle.run()
    assert list((tmp_path / "root" / "data" / "attachments" / "snapshots").rglob("*.json"))
