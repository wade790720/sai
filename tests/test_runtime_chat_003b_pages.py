"""RUNTIME-CHAT-003B final closure — page attribution.

Invariant: page-specific provenance requires page-specific support. File-level
support cannot manufacture a page locator.

All pages of a PDF share one file-level ref (file:<sha16>); the page ordinal
lives on the basis row / material. The Growth extractor names either a page's
material (M2) — then only that page is searched — or the file ref — then a page
is recorded only when the quote occurs on exactly one page. The page that
validation established is persisted as provenance.locator ("page:N"); nothing
else can put a page there. Isolated stores; the answer and extractor models are
scripted fakes (TEST-ISOLATION-001).
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import pytest

from sai.attachments import AttachmentService
from sai.cognition.grounding import SourceMaterial, check_support
from sai.runtime.conversation import ConversationStore
from sai.runtime.schema import SaiRequest
from tests.isolation import isolated_core
from tests.test_living_003 import concept, proposal, service
from tests.test_runtime_chat_003b import make_pdf, up

# ADR-064 (B2): these tests exercise conversation growth, now opt-in.
pytestmark = pytest.mark.usefixtures("conversation_growth_on")


P = ["ALPHA_ONLY_PAGE_ONE. The harbour ferry leaves from pier north.",
     "EVIDENCE_ONLY_PAGE_TWO. The observatory dome was repainted in cobalt blue.",
     "PAGE_THREE_DIFFERENT. Lunch is served in the east wing cafeteria."]
Q2 = "The observatory dome was repainted in cobalt blue"
DUP = ["ALPHA_ONLY_PAGE_ONE. The harbour ferry leaves from pier north.",
       "EVIDENCE_ONLY_PAGE_TWO. The shared sentence about granite steps appears here.",
       "PAGE_THREE_DIFFERENT. The shared sentence about granite steps appears here."]
QD = "The shared sentence about granite steps appears here"


def answer_with(core, monkeypatch, text: str):
    real = core.router.generate_request

    def scripted(request, **kw):
        resp = real(request, **kw)
        resp.text = text
        return resp

    monkeypatch.setattr(core.router, "generate_request", scripted)


def turn(core, recs, monkeypatch, question="Which page mentions the observatory, the ferry and lunch?",
         answer="The dome was repainted in cobalt blue. [S2]"):
    answer_with(core, monkeypatch, answer)
    resp = core.handle(SaiRequest(input=question, metadata={"attachments": [r.summary() for r in recs]}))
    monkeypatch.undo()
    return resp


def basis_of(resp) -> list[dict]:
    return [b for b in resp.metadata["knowledge_basis"] if b.get("attachment")]


def grow(tmp_path: Path, core, basis, *concepts, name="g"):
    g = service(tmp_path / name, proposal(concepts=list(concepts)))
    g.attachment_resolver = lambda b: core.attachments.material_for(b, core.workspace_id)
    outcome = g.from_conversation(thread_id="t", run_id=f"run_{name}", user_text="q", assistant_text="a",
                                  knowledge_basis=basis)
    return g, outcome, {c["title"]: c["provenance"] for c in g.list_candidates()}


def grounded(name: str, material: str, quote: str) -> dict:
    return concept(name, origin="SOURCE_GROUNDED", material=material, support=quote, description=quote)


@pytest.fixture
def pdf(tmp_path):
    core = isolated_core(tmp_path)
    rec = up(core.attachments, make_pdf(P), "facts.pdf")
    return core, rec


def ref_of(rec) -> str:
    return f"file:{rec.sha256[:16]}"


# -- the fixture is what it claims -------------------------------------------------------------


def test_fixture_pages_do_not_overlap(pdf, monkeypatch):
    core, rec = pdf
    basis = basis_of(turn(core, [rec], monkeypatch))
    assert [b["page"] for b in basis] == [1, 2, 3]  # -> M1 M2 M3, one ref
    assert {b["source_id"] for b in basis} == {ref_of(rec)}
    texts = [core.attachments.material_for(b, core.workspace_id) for b in basis]
    assert [Q2 in t for t in texts] == [False, True, False]


# -- 1-4: support vs locator -------------------------------------------------------------------


def test_1_p2_quote_on_p2_is_page_specific(tmp_path, pdf, monkeypatch):
    core, rec = pdf
    _, _, prov = grow(tmp_path, core, basis_of(turn(core, [rec], monkeypatch)), grounded("Dome", "M2", Q2))
    assert prov["Dome"]["origin"] == "SOURCE_GROUNDED" and prov["Dome"]["source_refs"] == [ref_of(rec)]
    assert prov["Dome"]["locator"] == "page:2"


def test_2_p2_quote_asserted_on_p3_is_rejected(tmp_path, pdf, monkeypatch):
    core, rec = pdf
    _, outcome, prov = grow(tmp_path, core, basis_of(turn(core, [rec], monkeypatch)), grounded("Dome", "M3", Q2))
    assert prov["Dome"]["origin"] == "ASSISTANT_INFERENCE"
    assert not prov["Dome"]["source_refs"] and not prov["Dome"].get("locator")
    assert outcome.downgraded[0]["reason"] == "the quote is not in M3"


def test_3_file_level_claim_gets_only_the_page_the_quote_is_on(tmp_path, pdf, monkeypatch):
    core, rec = pdf
    _, _, prov = grow(tmp_path, core, basis_of(turn(core, [rec], monkeypatch)), grounded("Dome", ref_of(rec), Q2))
    assert prov["Dome"]["origin"] == "SOURCE_GROUNDED" and prov["Dome"]["source_refs"] == [ref_of(rec)]
    assert prov["Dome"]["locator"] == "page:2"  # established by the text itself: it is on page 2 only


def test_4_quote_on_no_page_is_never_grounded(tmp_path, pdf, monkeypatch):
    core, rec = pdf
    _, _, prov = grow(tmp_path, core, basis_of(turn(core, [rec], monkeypatch)),
                      grounded("Ghost", ref_of(rec), "The observatory dome was repainted in scarlet"),
                      grounded("Ghost2", "M2", "The observatory dome was repainted in scarlet"))
    for n in ("Ghost", "Ghost2"):
        assert prov[n]["origin"] == "ASSISTANT_INFERENCE" and not prov[n].get("locator")


# -- 6: the same quote on two pages ------------------------------------------------------------


def test_6_duplicate_quote_is_not_resolved_to_one_page(tmp_path, monkeypatch):
    core = isolated_core(tmp_path)
    rec = up(core.attachments, make_pdf(DUP), "dup.pdf")
    basis = basis_of(turn(core, [rec], monkeypatch, question="granite steps, ferry and harbour?", answer="Steps. [S2]"))
    mid = {b["page"]: f"M{i + 1}" for i, b in enumerate(basis)}  # the material id of each page shown
    assert {2, 3} <= set(mid)
    _, _, prov = grow(tmp_path, core, basis, grounded("By File", ref_of(rec), QD), grounded("On Third", mid[3], QD),
                      grounded("On Second", mid[2], QD))
    assert prov["By File"]["origin"] == "SOURCE_GROUNDED" and prov["By File"].get("locator") is None
    assert not prov["By File"]["support"].startswith(mid[2] + " ")  # no page implied through a material id
    assert prov["On Third"]["locator"] == "page:3" and prov["On Second"]["locator"] == "page:2"  # asserted AND on it
    # (names carry no digits: every figure in a claim must be in its quote)


def test_check_support_unit_contract():
    ref = "file:abc"
    mats = [SourceMaterial("M1", ref, "f · 第 1 頁", "USER_SUPPLIED", "file", "one alpha", page=1),
            SourceMaterial("M2", ref, "f · 第 2 頁", "USER_SUPPLIED", "file", "shared beta words", page=2),
            SourceMaterial("M3", ref, "f · 第 3 頁", "USER_SUPPLIED", "file", "shared beta words", page=3)]
    assert check_support("x", "M1", "one alpha", mats)[0].page == 1
    assert check_support("x", "M2", "one alpha", mats)[0] is None
    assert check_support("x", ref, "one alpha", mats)[0].page == 1
    assert check_support("x", ref, "shared beta words", mats)[0].page is None
    assert check_support("x", "M3", "shared beta words", mats)[0].page == 3


# -- 5, 12: the visible answer -----------------------------------------------------------------


def test_5_current_turn_cites_the_real_page(pdf, monkeypatch):
    core, rec = pdf
    resp = turn(core, [rec], monkeypatch, answer="The dome was repainted in cobalt blue. [S2]")
    c = resp.metadata["citations"]
    assert [(x["page"], x["title"], x["url"]) for x in c] == [(2, "facts.pdf · 第 2 頁", None)]


def test_12_explicit_reattach_in_a_new_turn_keeps_the_mapping(tmp_path, pdf, monkeypatch):
    core, rec = pdf
    core.conversations = ConversationStore(persist=True, persist_dir=tmp_path / "conv")
    ask = lambda text, recs, ans: (answer_with(core, monkeypatch, ans), core.chat(  # noqa: E731
        SaiRequest(input=text, metadata={"attachments": [r.summary() for r in recs]}),
        thread_id=getattr(ask, "thread", None), attachment_records=recs or None))[1]
    first, thread = ask("dome colour?", [rec], "Cobalt blue. [S2]")
    ask.thread = thread["id"]
    follow, _ = ask("and why?", [], "As said [1].")
    again, _ = ask("look again: dome colour?", [rec], "Cobalt blue. [S2]")
    assert [c["page"] for c in first.metadata["citations"]] == [2] == [c["page"] for c in again.metadata["citations"]]
    assert follow.metadata["citations"] == []


# -- 7, 8, 10: cache, restart, another handle to the same bytes --------------------------------


def test_7_8_10_cache_restart_and_second_handle_keep_the_mapping(tmp_path, pdf, monkeypatch):
    core, rec = pdf
    first = basis_of(turn(core, [rec], monkeypatch))
    cached = basis_of(turn(core, [rec], monkeypatch))  # 7: snapshot cache hit
    assert [(b["page"], b["spans"], b["text_hash"]) for b in cached] == \
        [(b["page"], b["spans"], b["text_hash"]) for b in first]
    twin = up(core.attachments, make_pdf(P), "copy-of-facts.pdf")  # 10: same bytes, new logical handle
    other = basis_of(turn(core, [twin], monkeypatch))
    assert twin.attachment_id != rec.attachment_id
    assert [(b["page"], b["text_hash"]) for b in other] == [(b["page"], b["text_hash"]) for b in first]
    restarted = AttachmentService(root=tmp_path / "att")  # 8: a new process over the same store (isolated_core root)
    for b in first:
        assert restarted.material_for(b, core.workspace_id) == P[b["page"] - 1]
        assert restarted.material_for(b, "workspace.someone-else") is None  # scope survives the dedupe


def test_9_persisted_candidate_locator_survives_reload(tmp_path, pdf, monkeypatch):
    core, rec = pdf
    g, _, _ = grow(tmp_path, core, basis_of(turn(core, [rec], monkeypatch)), grounded("Dome", "M2", Q2))
    reloaded = service(tmp_path / "g", proposal())  # same stores, fresh process
    prov = {c["title"]: c["provenance"] for c in reloaded.list_candidates()}
    assert prov["Dome"]["locator"] == "page:2" and prov["Dome"]["source_refs"] == [ref_of(rec)]


# -- 11: durable same-turn replay --------------------------------------------------------------


def test_11_same_key_replay_does_not_reextract_or_remap(tmp_path, pdf, monkeypatch):
    core, rec = pdf
    calls: list[str] = []
    real = core.attachments.extract
    monkeypatch.setattr(core.attachments, "extract", lambda r, *a, **k: (calls.append(r.attachment_id), real(r, *a, **k))[1])
    answer_with(core, monkeypatch, "Cobalt blue. [S2]")
    req = SaiRequest(input="dome colour?", metadata={"attachments": [rec.summary()]})
    first, _ = core.chat(req, client_turn_id="ctid-page-0001", attachment_records=[rec])
    n = len(calls)
    replay, _ = core.chat(req, client_turn_id="ctid-page-0001", attachment_records=[rec])
    assert replay.metadata["turn"]["replayed"] and len(calls) == n
    assert replay.metadata["citations"] == first.metadata["citations"]
    assert [c["page"] for c in replay.metadata["citations"]] == [2]


# -- 13, 14: no page where there are no pages --------------------------------------------------


def test_13_text_files_get_no_page_locator(tmp_path, monkeypatch):
    core = isolated_core(tmp_path)
    rec = up(core.attachments, b"The observatory dome was repainted in cobalt blue.", "notes.md")
    resp = turn(core, [rec], monkeypatch, answer="Cobalt blue. [S1]")
    assert [c["page"] for c in resp.metadata["citations"]] == [None]
    _, _, prov = grow(tmp_path, core, basis_of(resp), grounded("Dome", "M1", Q2))
    assert prov["Dome"]["origin"] == "SOURCE_GROUNDED" and prov["Dome"].get("locator") is None


def test_14_web_and_workspace_material_carry_no_page():
    from sai.runtime.growth_service import GrowthService

    g = GrowthService.__new__(GrowthService)
    g.material_resolver = lambda h: "Taipei is the capital."
    g.attachment_resolver = None
    mats = GrowthService.source_material(g, [
        {"source_id": "web:x", "read_now": True, "read_status": "READ", "content_hash": "h", "title": "T"},
        {"source_id": "ws:1", "excerpt": "A stored note.", "title": "N"}])
    assert [m.page for m in mats] == [None, None]
    assert check_support("x", "web:x", "Taipei is the capital", mats)[0].page is None
