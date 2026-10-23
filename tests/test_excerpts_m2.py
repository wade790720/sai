"""SAI-V4-PRODUCTION-M2 (ADR-064): the person's highlights + B2 switch."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path
from typing import Optional

import pytest

from sai.runtime.citations import finalize_citations
from sai.runtime.cognition_job import JOB_SUCCEEDED, PHASE_GROWTH, PHASE_WORLD, PHASE_SUCCEEDED
from sai.runtime.cognition_worker import CognitionWorker
from sai.runtime.core import SaiCore
from sai.runtime.excerpts import ExcerptStore, quote_hash
from sai.runtime.growth_service import GrowthService, conversation_growth_enabled_from_config
from sai.runtime.schema import SaiRequest
from tests.test_reset_context_workspace import _serve
from tests.test_runtime_settings_002 import _post

ORIGIN = "http://localhost:5173"
USER_TEXT = "I think **cash flow discipline** matters more than growth for a small studio."
SAI_TEXT = "A useful rule: keep six months of runway before hiring [1]. See [the guide](https://x.y)."


def _call(method: str, url: str, body: Optional[dict] = None, origin: Optional[str] = ORIGIN) -> tuple[int, dict]:
    headers = {"Content-Type": "application/json"}
    if origin:
        headers["Origin"] = origin
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"{}")


def _core(tmp_path: Path, ws: str = "workspace.local-default") -> SaiCore:
    core = SaiCore(prefer_mock=True, development_mode=True, workspace_id=ws,
                   excerpts=ExcerptStore(persist=True, persist_dir=tmp_path / "highlights"))
    core.growth.known_concepts = lambda: {"cand_cash": "cash flow discipline"}
    return core


def _thread(core: SaiCore) -> tuple[str, str, str]:
    t = core.conversations.create_thread(workspace_id=core.workspace_id, title="Studio money")
    u = core.conversations.append_message(thread_id=t.id, role="USER", content=USER_TEXT,
                                          workspace_id=core.workspace_id)
    a = core.conversations.append_message(thread_id=t.id, role="ASSISTANT", content=SAI_TEXT,
                                          workspace_id=core.workspace_id)
    return t.id, u.id, a.id


def _body(thread_id: str, message_id: str, quote: str = "cash flow discipline matters", **extra) -> dict:
    return {"quote": quote, "note": "my studio rule", "intent": "INSIGHT",
            "anchor": {"kind": "chat", "thread_id": thread_id, "message_id": message_id, "start": 0, "end": 5,
                       "quote_hash": "client-value-ignored"}, **extra}


def test_http_create_list_update_delete_with_revisions(monkeypatch, tmp_path):
    core = _core(tmp_path)
    tid, uid, aid = _thread(core)
    httpd, base = _serve(monkeypatch, core)
    try:
        status, body = _post(f"{base}/v1/highlights", _body(tid, uid, filing_ref="cand_cash", quote_origin="SAI_REPLY"))
        assert status == 201, body
        exc = body["excerpt"]
        assert exc["id"].startswith("exc_") and len(exc["id"]) == 16
        assert exc["quote_origin"] == "USER_TEXT"  # derived, the client value is ignored
        assert exc["anchor"]["quote_hash"] == quote_hash("cash flow discipline matters")
        assert exc["filing"] == {"concept_ref": "cand_cash", "status": "CONFIRMED", "origin": "USER",
                                 "label": "cash flow discipline"}
        assert exc["confirmation_means"] == "USER_AUTHORED" and exc["revision"] == 1

        status, second = _post(f"{base}/v1/highlights", _body(tid, aid, quote="keep six months of runway before hiring",
                                                              link_ids=[exc["id"]]))
        assert status == 201, second
        sec = second["excerpt"]
        assert sec["quote_origin"] == "SAI_REPLY"
        assert sec["links"] == [{"excerpt_id": exc["id"], "status": "CANDIDATE", "quote": exc["quote"]}]

        status, listed = _call("GET", f"{base}/v1/highlights?thread_id={tid}")
        assert status == 200 and listed["count"] == 2
        status, filed = _call("GET", f"{base}/v1/highlights?concept_ref=cand_cash")
        assert [i["id"] for i in filed["items"]] == [exc["id"]]
        assert _call("GET", f"{base}/v1/highlights?limit=abc")[0] == 400

        url = f"{base}/v1/highlights/{sec['id']}"
        status, upd = _call("PATCH", url, {"expected_revision": 1, "note": "hire later", "remove_link": exc["id"],
                                           "filing_ref": "cand_cash"})
        assert status == 200, upd
        assert upd["excerpt"]["revision"] == 2 and upd["excerpt"]["note"] == "hire later"
        assert upd["excerpt"]["links"][0]["status"] == "REJECTED"
        status, stale = _call("PATCH", url, {"expected_revision": 1, "note": "x"})
        assert status == 409 and stale == {"ok": False, "error": "revision_conflict", "current_revision": 2}
        status, unfiled = _call("PATCH", url, {"expected_revision": 2, "filing_ref": None})
        assert status == 200 and unfiled["excerpt"]["filing"]["concept_ref"] is None
        assert _call("PATCH", url, {"expected_revision": 3, "filing_ref": "nope"})[0] == 400

        assert _call("DELETE", f"{url}?expected_revision=1")[0] == 409
        status, gone = _call("DELETE", f"{url}?expected_revision=3")
        assert status == 200 and gone["excerpt"]["status"] == "DELETED"
        assert _call("DELETE", f"{url}?expected_revision=4")[0] == 404
        assert _call("GET", f"{base}/v1/highlights")[1]["count"] == 1
    finally:
        httpd.shutdown()
    # replay from disk: last row per id wins
    reloaded = ExcerptStore(persist=True, persist_dir=tmp_path / "highlights")
    assert [e.id for e in reloaded.list(workspace_id=core.workspace_id)] == [exc["id"]]
    assert reloaded.get(sec["id"]).status == "DELETED" and reloaded.get(sec["id"]).revision == 4


def test_http_refusals(monkeypatch, tmp_path):
    core = _core(tmp_path)
    tid, uid, _ = _thread(core)
    other = _core(tmp_path / "other", ws="workspace.other")
    foreign = other.excerpts.create(workspace_id="workspace.other", quote="q", note="", intent="INSIGHT",
                                    anchor={"kind": "chat", "thread_id": "thr_x", "message_id": "msg_x"},
                                    quote_origin="USER_TEXT", filing={"concept_ref": None}, link_ids=[])
    core.excerpts._current[foreign.id] = foreign  # same store file, other Workspace
    httpd, base = _serve(monkeypatch, core)
    try:
        assert _post(f"{base}/v1/highlights", _body(tid, uid), origin="https://evil.example")[0] == 403
        status, body = _post(f"{base}/v1/highlights", _body(tid, uid, quote="growth matters more than discipline"))
        assert (status, body["error"]) == (400, "quote_not_in_message")
        assert _post(f"{base}/v1/highlights", _body(tid, "msg_missing"))[0] == 404
        assert _post(f"{base}/v1/highlights", _body("thr_missing", uid))[0] == 404
        assert _post(f"{base}/v1/highlights", _body(tid, uid, intent="LOVE"))[0] == 400
        assert _post(f"{base}/v1/highlights", _body(tid, uid, quote="x" * 501))[0] == 400
        assert _post(f"{base}/v1/highlights", _body(tid, uid, link_ids=[foreign.id]))[0] == 400
        bad = _body(tid, uid)
        bad["anchor"]["kind"] = "video"
        assert _post(f"{base}/v1/highlights", bad)[0] == 400
        assert _call("PATCH", f"{base}/v1/highlights/{foreign.id}", {"expected_revision": 1, "note": "x"})[0] == 404
        assert _call("DELETE", f"{base}/v1/highlights/{foreign.id}?expected_revision=1")[0] == 404
        assert _call("GET", f"{base}/v1/highlights")[1]["count"] == 0
    finally:
        httpd.shutdown()


def test_quote_matches_rendered_text_without_markdown(tmp_path):
    core = _core(tmp_path)
    tid, uid, aid = _thread(core)
    assert core.create_excerpt(_body(tid, uid, quote="cash   flow discipline matters")).quote_origin == "USER_TEXT"
    assert core.create_excerpt(_body(tid, aid, quote="before hiring. See the guide")).quote_origin == "SAI_REPLY"


def test_suggest_is_deterministic_and_writes_nothing(monkeypatch, tmp_path):
    core = _core(tmp_path)
    tid, uid, _ = _thread(core)
    first = core.create_excerpt(_body(tid, uid))
    httpd, base = _serve(monkeypatch, core)
    try:
        status, body = _post(f"{base}/v1/highlights/suggest",
                             {"quote": "cash flow discipline first", "note": "", "intent": "INSIGHT"})
    finally:
        httpd.shutdown()
    assert status == 200
    assert body["filing"] == {"concept_ref": "cand_cash", "label": "cash flow discipline"}
    assert [lk["excerpt_id"] for lk in body["links"]] == [first.id]
    assert core.excerpts.stats()["active"] == 1


def test_delete_thread_marks_source_deleted(tmp_path):
    core = _core(tmp_path)
    tid, uid, _ = _thread(core)
    exc = core.create_excerpt(_body(tid, uid))
    core.delete_thread(tid)
    after = core.excerpts.get(exc.id)
    assert after.source_state == "SOURCE_DELETED" and after.status == "ACTIVE" and after.revision == 2
    assert after.anchor["thread_id"] == tid
    with pytest.raises(Exception):
        core.create_excerpt(_body(tid, uid))  # the thread is gone now


def test_recall_block_citation_and_never_growth_material(tmp_path):
    core = _core(tmp_path)
    tid, uid, aid = _thread(core)
    mine = core.create_excerpt(_body(tid, uid, filing_ref="cand_cash"))
    theirs = core.create_excerpt(_body(tid, aid, quote="keep six months of runway before hiring"))
    assembled = core.assembler.assemble(SaiRequest(input="How should I think about cash flow discipline and runway "
                                                         "before hiring?"), core.session)
    assert "The person's highlights" in assembled.prompt
    assert "your saved note on an earlier Sai answer" in assembled.prompt
    assert "my studio rule" in assembled.prompt
    entries = {e["excerpt_id"]: e for e in assembled.citation_catalog if e.get("excerpt")}
    assert set(entries) == {mine.id, theirs.id}
    entry = entries[theirs.id]
    assert entry["quote_origin"] == "SAI_REPLY" and entry["thread_id"] == tid and entry["message_id"] == aid
    assert entry["authority"] == "USER_SUPPLIED"
    _, cited, rejected = finalize_citations(f"As you noted [{entry['cite_id']}].", assembled.citation_catalog)
    assert not rejected and cited[0]["excerpt"] is True and cited[0]["excerpt_id"] == theirs.id
    # never growth material
    assert not any("excerpt:" in str(b.get("source_id")) for b in assembled.knowledge_basis)
    assert core.growth.source_material(assembled.knowledge_basis) == []
    # unrelated request recalls nothing
    assert "The person's highlights" not in core.assembler.assemble(SaiRequest(input="weather today"),
                                                                     core.session).prompt


def test_malformed_lines_are_skipped(tmp_path):
    store = ExcerptStore(persist=True, persist_dir=tmp_path)
    exc = store.create(workspace_id="ws", quote="q", note="", intent="APPLY",
                       anchor={"kind": "chat", "thread_id": "thr_a", "message_id": "msg_a"},
                       quote_origin="USER_TEXT", filing={"concept_ref": None}, link_ids=[])
    with open(store.file_path(), "a", encoding="utf-8") as fh:
        fh.write("{not json\n" + json.dumps({"id": "bad"}) + "\n")
    again = ExcerptStore(persist=True, persist_dir=tmp_path)
    assert again.get(exc.id) is not None
    assert again.stats()["skipped_lines"] == 2 and again.stats()["degraded"] is True



def test_quote_across_list_items_and_table_cells_matches():
    from sai.runtime.excerpts import match_text
    # Rendered "A" / "B" bullets select as "A B"; list markers and table pipes are not in the rendered text.
    assert match_text("- Alpha one\n- Beta two") == "AlphaoneBetatwo"
    assert match_text("1. First\n2. Second | cell") == "FirstSecondcell"


# The Owner's case (bug: 400 quote_not_in_message). Quotes are what Chrome's
# Selection.toString() returns for the rendered MarkdownMessage + CitationMark DOM:
# a chip contributes "[5]", ordered-list numbers contribute nothing, blocks break with "\n".
OWNER_HEADING = (
    "前一段的結尾。\n\n"
    "### 6. 損失厭惡（Loss Aversion）\n\n"
    "**說明**：人對失去的痛苦感受遠大於獲得的快感。文字說「丟 100 塊的痛苦，是撿到 100 塊快樂的兩倍」[5]，"
    "視覺則以哭泣與微笑的對比呈現 [6]。**行銷應用**：\n"
    "- 使用「錯過即失」的語句，例如「最後 3 天」\n"
    "  - 限時優惠倒數\n"
    "- 第二點 [S7]\n"
)
OWNER_LIST = OWNER_HEADING.replace("### 6. 損失厭惡（Loss Aversion）", "6. **損失厭惡**（Loss Aversion）")


@pytest.mark.parametrize("content", [OWNER_HEADING, OWNER_LIST])
@pytest.mark.parametrize("quote", [
    # heading + paragraph (a heading keeps its "6."; an <ol> item does not)
    "6. 損失厭惡（Loss Aversion）\n說明：人對失去的痛苦感受遠大於獲得的快感。",
    "損失厭惡（Loss Aversion）\n說明：人對失去的痛苦",
    # from the previous section into the heading: "6." starts a line mid-quote
    "前一段的結尾。\n6. 損失厭惡（Loss Aversion）\n說明：人",
    # paragraph with chips, as Selection.toString() gives them and as the UI builder gives them
    "兩倍」[5]，視覺則以哭泣與微笑的對比呈現 [6]。行銷應用：",
    "兩倍」，視覺則以哭泣與微笑的對比呈現 。行銷應用：",
    # across list items, nested list included
    "行銷應用：\n\n使用「錯過即失」的語句，例如「最後 3 天」\n限時優惠倒數\n第二點",
    "例如「最後 3 天」 限時優惠倒數 第二點 [7]",
    # what the UI's quoteText() returned in Chrome for heading → into the nested list
    "6. 損失厭惡（Loss Aversion）\n說明：人對失去的痛苦感受遠大於獲得的快感。文字說「丟 100 塊的痛苦，是撿到 100 塊快樂的兩倍」，"
    "視覺則以哭泣與微笑的對比呈現 。行銷應用：\n使用「錯過即失」的語句，例如「最後 3 天」\n限時優惠",
    # the whole block, joined without separators (Range.toString / textContent)
    "6. 損失厭惡（Loss Aversion）說明：人對失去的痛苦感受遠大於獲得的快感。文字說「丟 100 塊的痛苦，是撿到 100 塊快樂的兩倍」[5]，"
    "視覺則以哭泣與微笑的對比呈現 [6]。行銷應用：使用「錯過即失」的語句，例如「最後 3 天」限時優惠倒數",
])
def test_owner_selection_across_heading_paragraph_and_lists_matches(content, quote):
    from sai.runtime.excerpts import quote_in_message
    if content is OWNER_LIST and quote.startswith(("6.", "前一段的結尾。\n6.")):
        quote = quote.replace("6. ", "")  # an <ol> number is not selectable text
    assert quote_in_message(quote, content)


@pytest.mark.parametrize("quote", [
    "損失厭惡（Loss Aversion）說明：人對獲得的痛苦",  # changed word
    "說明：人對失去的痛苦感受遠大於獲得的快感。視覺則以",  # text skipped in the middle
    "限時優惠倒數 第三點",
    "[5]",  # only a chip: nothing left to match
    "6.",
])
def test_quote_not_in_owner_message_is_still_refused(quote):
    from sai.runtime.excerpts import quote_in_message
    assert not quote_in_message(quote, OWNER_HEADING)


def test_owner_case_saves_through_create_excerpt(tmp_path):
    core = _core(tmp_path)
    t = core.conversations.create_thread(workspace_id=core.workspace_id, title="行銷心理")
    a = core.conversations.append_message(thread_id=t.id, role="ASSISTANT", content=OWNER_HEADING,
                                          workspace_id=core.workspace_id)
    quote = "6. 損失厭惡（Loss Aversion） 說明：人對失去的痛苦感受遠大於獲得的快感。文字說「丟 100 塊的痛苦，是撿到 100 塊快樂的兩倍」，視覺"
    assert core.create_excerpt(_body(t.id, a.id, quote=quote)).quote_origin == "SAI_REPLY"
    with pytest.raises(Exception, match="quote_not_in_message"):
        core.create_excerpt(_body(t.id, a.id, quote="損失厭惡 說明：人對獲得的痛苦"))


def test_wrong_shape_row_is_skipped_not_fatal(tmp_path):
    store = ExcerptStore(persist=True, persist_dir=tmp_path)
    with open(store.file_path(), "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"id": "exc_000000000001", "workspace_id": "ws", "revision": 1, "anchor": "x",
                             "filing": None, "links": [], "quote": "q", "note": ""}) + "\n")
    again = ExcerptStore(persist=True, persist_dir=tmp_path)
    assert again.list(workspace_id="ws") == [] and again.stats()["skipped_lines"] == 1


def test_non_ascii_digits_are_a_400_not_a_500(monkeypatch, tmp_path):
    httpd, base = _serve(monkeypatch, _core(tmp_path))
    try:
        status, body = _call("GET", f"{base}/v1/highlights?limit=%C2%B2")
    finally:
        httpd.shutdown()
    assert status == 400 and body["ok"] is False


# -- B2 -----------------------------------------------------------------------


def test_b2_conversation_growth_is_off_by_default_and_runs_when_on(tmp_path):
    from tests.test_living_003 import FakeRouter, concept, proposal

    assert conversation_growth_enabled_from_config() is False  # sandbox copy of config/sai.yaml
    off = GrowthService(workspace_id="ws", router=FakeRouter(proposal(concepts=[concept("Runway")])), enabled=True)
    out = off.from_conversation(thread_id="thr_1", run_id="run_1", user_text="u", assistant_text="a")
    assert out.ok and not out.ran and out.no_change_reason == "conversation growth is switched off"
    assert off.list_candidates() == []

    on = GrowthService(workspace_id="ws", router=FakeRouter(proposal(concepts=[concept("Runway")])), enabled=True, conversation_enabled=True)
    assert on.from_conversation(thread_id="thr_1", run_id="run_1", user_text="u", assistant_text="a").created


def test_b2_world_phase_still_runs_with_conversation_growth_off(tmp_path):
    from tests.test_world_001e2 import TURN_TEXT, build_core

    core, growth_router, world_router = build_core(tmp_path)
    assert core.growth.conversation_enabled is False
    response, _ = core.chat(SaiRequest(input=TURN_TEXT), async_cognition=True)
    job = CognitionWorker(core=core).process_job(core.cognition_jobs.get(response.metadata["cognition"]["job_id"]))
    assert job.status == JOB_SUCCEEDED
    assert job.phases[PHASE_GROWTH]["summary"]["ran"] is False
    assert job.phases[PHASE_WORLD]["status"] == PHASE_SUCCEEDED
    assert len(growth_router.requests) == 0 and len(world_router.requests) == 1


def test_b2_flag_is_reported(monkeypatch, tmp_path):
    core = _core(tmp_path)
    httpd, base = _serve(monkeypatch, core)
    try:
        assert _call("GET", f"{base}/v1/growth")[1]["conversation_enabled"] is False
        assert _call("GET", f"{base}/v1/universe")[1]["growth"]["conversation_enabled"] is False
    finally:
        httpd.shutdown()


def test_turn_records_excerpts_used_without_a_citation(tmp_path):
    core = _core(tmp_path)
    tid, uid, _ = _thread(core)
    exc = core.create_excerpt(_body(tid, uid))
    response, thread = core.chat(SaiRequest(input="Remind me about cash flow discipline for my studio"), thread_id=tid)
    expected = [{"excerpt_id": exc.id, "thread_id": tid, "message_id": uid, "quote_origin": "USER_TEXT"}]
    assert "[S" not in response.text  # the mock provider cites nothing
    assert response.metadata["excerpts_used"] == expected
    stored = core.conversations.list_messages(thread["id"], workspace_id=core.workspace_id)[-1]
    assert stored.role == "ASSISTANT" and stored.metadata["excerpts_used"] == expected
