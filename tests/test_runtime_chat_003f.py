"""RUNTIME-CHAT-003F Phase A — the governed multimodal pipeline, end to end.

attachment/image -> acquisition -> extraction/vision -> grounded chat -> durable
cognition job -> Growth -> Candidate -> Confirmed/Rejected -> recall -> Personal
World -> restart -> cleanup. Each 003A-003E invariant is re-checked here on the
whole chain rather than on its own unit. In-process only (no TCP: RUNTIME-NET-001
owns the transport gates); isolated stores; every model is a scripted fake.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

import pytest

from sai.attachments import AttachmentService
from sai.runtime.candidate_recall import format_candidates, retrieve_candidates
from sai.runtime.cognition_worker import CognitionWorker
from sai.runtime.conversation import ConversationStore
from sai.runtime.schema import SaiRequest
from sai.vocabulary import CONFIRMED_STATUS, REJECTED_STATUS
from tests.isolation import FakeVision, use_vision
from tests.test_living_003 import concept, proposal
from tests.test_runtime_chat_003b import make_pdf, up
from tests.test_runtime_chat_003c import image
from tests.test_world_001e2 import build_core

# ADR-064 (B2): these tests exercise conversation growth, now opt-in.
pytestmark = pytest.mark.usefixtures("conversation_growth_on")


PAGES = ["ALPHA_ONLY_PAGE_ONE. The harbour ferry leaves from pier north.",
         "EVIDENCE_ONLY_PAGE_TWO. The Heron field survey starts on the north ridge.",
         "PAGE_THREE_DIFFERENT. Lunch is served in the east wing cafeteria."]
P2_QUOTE = "The Heron field survey starts on the north ridge"
DOC = b"Maintenance note: the pump house key hangs behind the blue door."
DOC_QUOTE = "the pump house key hangs behind the blue door"
VISION = {"image_kind": "photo", "visible_text": "PERMIT HX-204",
          "description": "A calm lake at sunset with low hills; the water looks still.", "uncertain": ""}


class Pipeline:
    """A core wired like the live runtime (async cognition, persisted stores),
    with every store under tmp_path — calling it again is a process restart."""

    def __init__(self, tmp_path: Path, monkeypatch, vision: Optional[FakeVision] = None) -> None:
        self.tmp = tmp_path
        self.monkeypatch = monkeypatch
        self.vision = vision or FakeVision(reply=VISION)
        self.start()

    def start(self) -> None:
        core, self.growth_router, self.world_router = build_core(self.tmp, growth_payload=proposal())
        core.conversations = ConversationStore(persist=True, persist_dir=self.tmp / "conv")
        core.attachments = AttachmentService(root=self.tmp / "att")
        core.growth.attachment_resolver = lambda b: core.attachments.material_for(b, core.workspace_id)
        core.attachments.lifecycle.snapshot_protectors.append(core._referenced_snapshots)
        use_vision(core, self.vision)
        self.core = core
        self.answers = 0
        self.answer = "Answer. [S1]"
        real = core.router.generate_request

        def scripted(request, **kw):
            resp = real(request, **kw)
            self.answers += 1
            resp.text = self.answer
            return resp

        self.monkeypatch.setattr(core.router, "generate_request", scripted)
        self.worker = CognitionWorker(core=core)

    def send(self, text: str, recs: list, key: str, *, answer: str = "Answer. [S1]", growth: Any = None,
             consent: bool = True, thread: Optional[str] = None):
        self.answer = answer
        if growth is not None:
            self.growth_router.payload = growth
        meta: dict[str, Any] = {"attachments": [r.summary() for r in recs]}
        if consent and any(r.kind in ("png", "jpeg", "webp") for r in recs):
            meta["vision_consent"] = self.core.attachments.vision.eligible()
        resp, th = self.core.chat(SaiRequest(input=text, metadata=meta), thread_id=thread, async_cognition=True,
                                  client_turn_id=key, attachment_records=recs or None)
        job = (resp.metadata.get("cognition") or {}).get("job_id")
        if job:
            self.worker.process_job(self.core.cognition_jobs.get(job))
        return resp, th

    def candidates(self) -> dict[str, dict]:
        return {c["title"]: c for c in self.core.growth.list_candidates()}

    def placements(self) -> int:
        return len(self.core.domain_placements.list_all(workspace_id=self.core.workspace_id))

    def snapshots(self) -> list[Path]:
        return list((self.tmp / "att" / "snapshots").rglob("*.json"))


def grounded(name, material, quote):
    return concept(name, origin="SOURCE_GROUNDED", material=material, support=quote, description=quote)


def mid_of(resp, representation: str) -> str:
    rows = [b for b in resp.metadata["knowledge_basis"] if b.get("attachment")]
    return next(f"M{i + 1}" for i, b in enumerate(rows) if (b.get("representation") or "text") == representation)


# -- the whole chain, once ------------------------------------------------------------------------


def test_pipeline_end_to_end_with_governance_restart_retry_and_cleanup(tmp_path, monkeypatch):
    p = Pipeline(tmp_path, monkeypatch)
    pdf = up(p.core.attachments, make_pdf(PAGES), "heron.pdf")
    photo = up(p.core.attachments, image(), "permit.png")
    knowledge_before = p.core.knowledge.stats()

    # 1. document: the file-level claim is pinned to page 2 because only page 2 holds the quote
    pdf_ref = f"file:{pdf.sha256[:16]}"
    pre = p.core.handle(SaiRequest(input="Where does the Heron survey start?",
                                   metadata={"attachments": [pdf.summary()]}))
    pages = [b["page"] for b in pre.metadata["knowledge_basis"] if b.get("attachment")]
    s2 = f"S{pages.index(2) + 1}"  # this turn's id for page 2
    r1, th = p.send("Where does the Heron survey start?", [pdf], "ctid-003f-pdf",
                    answer=f"It starts on the north ridge. [{s2}]",
                    growth=proposal(concepts=[grounded("Survey Start", pdf_ref, P2_QUOTE),
                                              concept("Survey Seems Early", origin="ASSISTANT_INFERENCE",
                                                      description="the survey may start early in the season")]))
    assert [(x["page"], x["url"]) for x in r1.metadata["citations"]] == [(2, None)]
    # 2. image: OCR grounds relative to the transcription; the description never does
    r0 = p.core.handle(SaiRequest(input="permit?", metadata={"attachments": [photo.summary()],
                                                             "vision_consent": p.core.attachments.vision.eligible()}))
    ocr_m, desc_m = mid_of(r0, "ocr"), mid_of(r0, "vision_description")
    r2, _ = p.send("What does the permit say?", [photo], "ctid-003f-img", thread=th["id"],
                   growth=proposal(concepts=[grounded("Permit Code", ocr_m, "PERMIT HX-204"),
                                             grounded("Lake Is Calm", desc_m, "the water looks still")],
                                   evidence=[{"target": "Lake Is Calm", "summary": "the water looks still",
                                              "stance": "SUPPORTS", "origin": "SOURCE_GROUNDED", "material": desc_m,
                                              "support": "the water looks still", "rationale": "description"}]))
    assert len(p.vision.calls) == 1  # the direct handle() read it; the chat turn reused the snapshot
    c = p.candidates()
    assert c["Survey Start"]["provenance"]["locator"] == "page:2"
    assert c["Survey Start"]["provenance"]["source_authority"] == "USER_SUPPLIED"
    assert c["Survey Seems Early"]["provenance"]["origin"] == "ASSISTANT_INFERENCE"
    assert c["Permit Code"]["provenance"]["source_authority"] == "MODEL_DERIVED"
    assert c["Permit Code"]["provenance"]["representation"] == "image_ocr"
    assert c["Lake Is Calm"]["provenance"]["origin"] == "ASSISTANT_INFERENCE"
    assert not [x for x in c.values() if x["kind"] == "evidence"]  # the description made no Evidence
    assert all(x["status"] == "CANDIDATE" for x in c.values())  # nothing auto-confirmed

    # 3. governance: confirm one, reject one; neither touches authority; no promotion to Knowledge
    before = {k: dict(v["provenance"]) for k, v in c.items()}
    p.core.growth.candidates.set_status(c["Permit Code"]["id"], CONFIRMED_STATUS)
    p.core.growth.candidates.set_status(c["Survey Start"]["id"], REJECTED_STATUS)
    after = p.candidates()
    assert {k: v["provenance"] for k, v in after.items()} == before
    assert p.core.knowledge.stats() == knowledge_before
    items = retrieve_candidates(request_text="permit code HX-204", owner=p.core.growth.ref,
                                store=p.core.growth.candidates)
    assert "vision model's transcription" in format_candidates(items)

    # 4. World got references only
    ids = {v["id"] for v in after.values()}
    placements = p.core.domain_placements.list_all(workspace_id=p.core.workspace_id)
    assert all(pl.knowledge_ref in ids for pl in placements)
    counts = (len(after), p.placements(), len(p.growth_router.requests), len(p.world_router.requests))

    # 5. restart, then the same sends again: one logical turn each, nothing new anywhere
    p.start()
    for text, recs, key in (("Where does the Heron survey start?", [pdf], "ctid-003f-pdf"),
                            ("What does the permit say?", [photo], "ctid-003f-img")):
        resp, _ = p.send(text, recs, key, thread=th["id"] if key.endswith("img") else None)
        assert resp.metadata["turn"]["replayed"]
    for job in p.core.cognition_jobs.list_recent(limit=100):
        p.worker.process_job(job)  # re-running finished jobs adds nothing
    assert p.answers == 0 and len(p.vision.calls) == 1
    assert (len(p.candidates()), p.placements()) == counts[:2]
    assert {k: v["provenance"] for k, v in p.candidates().items()} == before

    # 6. cleanup: raw bytes go, the two referenced snapshots stay (the REJECTED one too: audit)
    for rec in list(p.core.attachments.store.records.values()):
        p.core.attachments.lifecycle._expire(rec)
    p.core.attachments.lifecycle.run()
    assert not list(p.core.attachments.store.blob_hashes())
    assert len(p.snapshots()) == 2
    for title in ("Survey Start", "Permit Code"):
        snap = p.candidates()[title]["provenance"]["source_snapshot"]
        rec = p.core.attachments.store.records[snap["attachment_id"]]
        assert p.core.attachments.snapshots.get(rec.sha256, snap["snapshot_version"]) is not None


# -- provider / consent failure inside the chain ----------------------------------------------------


def test_vision_outage_leaves_the_image_unread_and_ungroundable(tmp_path, monkeypatch):
    p = Pipeline(tmp_path, monkeypatch, vision=FakeVision(fail="VISION_PROVIDER_ERROR"))
    photo = up(p.core.attachments, image(), "p.png")
    resp, _ = p.send("permit?", [photo], "ctid-003f-down",
                     growth=proposal(concepts=[grounded("Permit Code", "M1", "PERMIT HX-204")]))
    reads = resp.metadata["attachment_reads"]
    assert reads[0]["status"] == "UNREAD" and reads[0]["failure_code"] == "VISION_PROVIDER_ERROR"
    assert not [b for b in resp.metadata.get("knowledge_basis") or [] if b.get("attachment")]
    assert p.candidates()["Permit Code"]["provenance"]["origin"] == "ASSISTANT_INFERENCE"


def test_denied_consent_sends_nothing_and_grounds_nothing(tmp_path, monkeypatch):
    p = Pipeline(tmp_path, monkeypatch)
    photo = up(p.core.attachments, image(), "p.png")
    resp, _ = p.send("permit?", [photo], "ctid-003f-noconsent", consent=False,
                     growth=proposal(concepts=[grounded("Permit Code", "M1", "PERMIT HX-204")]))
    assert p.vision.calls == []
    assert resp.metadata["attachment_reads"][0]["failure_code"] == "VISION_CONSENT_REQUIRED"
    assert p.candidates()["Permit Code"]["provenance"]["origin"] == "ASSISTANT_INFERENCE"


# -- nothing sensitive in any persisted store -----------------------------------------------------


def test_no_key_path_or_raw_bytes_in_any_persisted_record(tmp_path, monkeypatch):
    secret = "sk-003f-DO-NOT-PERSIST-9f8e7d"
    monkeypatch.setenv("DASHSCOPE_API_KEY", secret)
    p = Pipeline(tmp_path, monkeypatch)
    pdf, photo, doc = (up(p.core.attachments, make_pdf(PAGES), "a.pdf"), up(p.core.attachments, image(), "b.png"),
                       up(p.core.attachments, DOC, "c.txt"))
    p.send("all three?", [pdf, photo, doc], "ctid-003f-leak",
           growth=proposal(concepts=[grounded("Pump Key", "M1", DOC_QUOTE)]))
    blobs = tmp_path / "att" / "blobs"
    checked = 0
    for f in tmp_path.rglob("*"):
        if not f.is_file() or blobs in f.parents or f.suffix not in (".json", ".jsonl"):
            continue
        raw = f.read_bytes()
        text = raw.decode("utf-8", "replace")
        checked += 1
        assert secret not in text, f.name
        assert str(tmp_path) not in text and str(tmp_path).replace("\\", "\\\\") not in text, f.name
        assert b"\x89PNG" not in raw and b"%PDF-" not in raw and "data:image" not in text, f.name
    assert checked >= 5


# -- heavy use --------------------------------------------------------------------------------------


def test_heavy_mixed_use_with_cleanup_and_restart_stays_stable(tmp_path, monkeypatch):
    p = Pipeline(tmp_path, monkeypatch)
    files = [("a.pdf", make_pdf(PAGES)), ("b.png", image()), ("c.txt", DOC), ("d.md", b"# Notes\nRoute 7 is closed."),
             ("e.png", image("PNG", size=(300, 180)))]
    sent = []
    for i in range(24):
        name, data = files[i % len(files)]
        rec = up(p.core.attachments, data, name)  # repeats: a new handle to the same bytes each time
        growth = proposal(concepts=[grounded(f"Pump Key {chr(65 + i)}", "M1", DOC_QUOTE)]) if name == "c.txt" \
            else proposal()
        key = f"ctid-003f-heavy-{i:02d}"
        p.send(f"what is in {name}?", [rec], key, growth=growth)
        sent.append((f"what is in {name}?", rec, key))
        if i % 6 == 5:
            p.core.attachments.lifecycle.run()  # cleanup under protected references
        if i == 12:
            p.start()  # restart mid-run
    vision_calls = len(p.vision.calls)
    before = (len(p.candidates()), p.placements())
    p.start()
    for text, rec, key in sent:
        resp, _ = p.send(text, [rec], key)
        assert resp.metadata["turn"]["replayed"]
    assert (len(p.candidates()), p.placements()) == before and p.answers == 0
    assert vision_calls == 2  # two distinct images; every repeat (and the restart) reused the snapshot cache
    grounded_titles = [t for t, c in p.candidates().items() if c["provenance"]["origin"] == "SOURCE_GROUNDED"]
    assert len(grounded_titles) == 5 and all(p.candidates()[t]["provenance"]["source_authority"] == "USER_SUPPLIED"
                                             for t in grounded_titles)
    for rec in list(p.core.attachments.store.records.values()):
        p.core.attachments.lifecycle._expire(rec)
    p.core.attachments.lifecycle.run()
    assert len(p.snapshots()) == 1  # only the text file's snapshot is referenced by a Candidate
