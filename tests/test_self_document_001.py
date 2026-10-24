"""SELF-DOCUMENT-001 — "Sai 怎麼看我", the editable Self document.

Spec: SAI_SELF_DOCUMENT_SPEC_zh-TW.md §2–§11. Mock or stub providers only;
no real data, no network. W1: two Workspaces share one synthetic SAI_ROOT.
"""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from typing import Any, Optional

import pytest

from sai.paths import get_sai_root
from sai.runtime.conversation import ConversationStore
from sai.runtime.core import SaiCore
from sai.runtime.personal_context import PersonalContextStore
from sai.runtime.schema import SaiRequest
from sai.runtime.self_document import (
    AUTHOR_OWNER,
    SelfNarrative,
    SelfNarrativeStore,
    check_cites,
    split_sentences,
)

A, B = "workspace.a", "workspace.b"


@pytest.fixture()
def shared() -> dict[str, Any]:
    """Durable stores under the test's own SAI_ROOT, shared by two Workspaces (W1)."""
    return dict(personal_context=PersonalContextStore(persist=True), narratives=SelfNarrativeStore(persist=True),
                conversations=ConversationStore(persist=False))


@pytest.fixture()
def cores(shared) -> dict[str, SaiCore]:
    return {ws: SaiCore(prefer_mock=True, development_mode=True, workspace_id=ws, **shared) for ws in (A, B)}


@pytest.fixture()
def http(monkeypatch):
    """call(core, method, path, body=None) -> (status, json) on a loopback ephemeral port."""
    from sai.runtime import server as srv

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.SaiRuntimeHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"

    def call(core: SaiCore, method: str, path: str, body: Optional[dict] = None) -> tuple[int, dict]:
        monkeypatch.setattr(srv, "_CORE", core)
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(base + path, data=data, method=method,
                                     headers={"Content-Type": "application/json"} if data is not None else {})
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read() or b"{}")

    yield call
    httpd.shutdown()
    httpd.server_close()


def _section(doc: dict, category: str) -> dict:
    return next(s for s in doc["sections"] if s["category"] == category)


# ------------------------------------------------- a. store + cites check


def test_store_appends_to_its_own_file_and_latest_per_workspace_category_wins():
    store = SelfNarrativeStore()
    first = store.append(SelfNarrative(workspace_id=A, category="PROFILE", text="one [ctx_aaaaaaaaaaaa]"))
    store.append(SelfNarrative(workspace_id=B, category="PROFILE", text="b's"))
    second = store.append(SelfNarrative(workspace_id=A, category="PROFILE", text="two", supersedes=first.id))
    path = get_sai_root() / "data" / "context" / "narratives.jsonl"
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert [r["text"] for r in rows] == ["one [ctx_aaaaaaaaaaaa]", "b's", "two"]  # append-only
    assert all(r["workspace_id"] in (A, B) for r in rows)
    reloaded = SelfNarrativeStore()
    assert reloaded.latest(A, "PROFILE").id == second.id
    assert reloaded.latest(B, "PROFILE").text == "b's"
    assert reloaded.latest(A, "GOAL") is None
    # Not the Personal Context file.
    assert not (path.parent / "items.jsonl").exists()


def test_split_sentences_keeps_trailing_cites_with_their_sentence():
    text = "你重視安靜。[ctx_aaaaaaaaaaaa] 你喜歡早起[ctx_bbbbbbbbbbbb]！\n沒有引用的一句。You read 3.5 books. [ctx_aaaaaaaaaaaa]"
    assert split_sentences(text) == [
        "你重視安靜。[ctx_aaaaaaaaaaaa]",
        "你喜歡早起[ctx_bbbbbbbbbbbb]！",
        "沒有引用的一句。",
        "You read 3.5 books. [ctx_aaaaaaaaaaaa]",
    ]


def test_cites_check_drops_uncited_and_unknown_ids():  # §10 test 2 (unit part)
    allowed = {"ctx_aaaaaaaaaaaa", "ctx_bbbbbbbbbbbb"}
    text = ("你重視安靜。[ctx_aaaaaaaaaaaa] 這句沒有引用。"
            "這句只引用了別段的項目。[ctx_cccccccccccc] 你喜歡早起[ctx_bbbbbbbbbbbb][ctx_cccccccccccc]。")
    out = check_cites(text, allowed)
    assert out.kept == 2 and out.dropped == 2
    assert out.cites == ["ctx_aaaaaaaaaaaa", "ctx_bbbbbbbbbbbb"]
    assert "ctx_cccccccccccc" not in out.text and "沒有引用" not in out.text
    nothing = check_cites("全部都沒有引用。真的沒有。", allowed)
    assert nothing.kept == 0 and nothing.text == "" and nothing.dropped == 2


def test_cites_check_caps_the_text_at_600_characters():
    long = "長" * 400 + "。[ctx_aaaaaaaaaaaa]"
    out = check_cites(long + long, {"ctx_aaaaaaaaaaaa"})
    assert out.kept == 1 and out.dropped == 1 and len(out.text) <= 600


def test_owner_rows_round_trip():
    store = SelfNarrativeStore()
    store.append(SelfNarrative(workspace_id=A, category="VALUE", text="mine", author=AUTHOR_OWNER,
                               provenance="manual", lifecycle="CONFIRMED"))
    n = SelfNarrativeStore().latest(A, "VALUE")
    assert (n.author, n.provenance, n.lifecycle) == ("OWNER", "manual", "CONFIRMED")


# ------------------------------------------------------ b. GET /v1/self/document


def test_document_holds_only_this_workspace(cores, shared, http):  # §10 test 1
    pc = shared["personal_context"]
    mine = pc.create(category="PROFILE", title="A-me", content="A secret", workspace_id=A)
    guess = pc.create(category="PROFILE", title="A-guess", content="maybe", origin="INFERRED",
                      provenance="future_inference_proposal", workspace_id=A)
    theirs = pc.create(category="PROFILE", title="B-me", content="B secret", workspace_id=B)
    shared["narratives"].append(SelfNarrative(workspace_id=B, category="PROFILE", text="B narrative"))
    status, body = http(cores[A], "GET", f"/v1/self/document?workspace_id={B}")
    assert status == 200
    doc = body["document"]
    assert [s["category"] for s in doc["sections"]] == [
        "PROFILE", "PREFERENCE", "VALUE", "GOAL", "INTEREST", "CONSTRAINT", "LANGUAGE"]
    profile = _section(doc, "PROFILE")
    assert [i["id"] for i in profile["confirmed"]] == [mine.id]
    assert [i["id"] for i in profile["candidates"]] == [guess.id]
    assert profile["narrative"] is None
    text = json.dumps(body, ensure_ascii=False)
    assert "B secret" not in text and "B narrative" not in text and theirs.id not in text
    # B sees its own, and only its own.
    _, body = http(cores[B], "GET", "/v1/self/document")
    profile = _section(body["document"], "PROFILE")
    assert [i["id"] for i in profile["confirmed"]] == [theirs.id] and profile["narrative"]["text"] == "B narrative"
    assert "A secret" not in json.dumps(body, ensure_ascii=False)


def test_document_shows_the_source_and_the_change_list(cores, shared, http):
    core = cores[A]
    thread = core.new_thread(title="聊人類圖")
    item = shared["personal_context"].create(
        category="VALUE", title="沉澱", content="你在決策前需要時間沉澱", workspace_id=A, source_run_ids=["run_1"],
        metadata={"source_thread_id": thread["id"], "quote_span": "情緒權威"})
    gone = shared["personal_context"].create(category="GOAL", title="old goal", content="x", workspace_id=A)
    shared["personal_context"].deactivate(gone.id)
    _, body = http(core, "GET", "/v1/self/document")
    doc = body["document"]
    src = _section(doc, "VALUE")["confirmed"][0]["source"]
    assert src == {"provenance": "manual", "origin": "DECLARED", "thread_title": "聊人類圖", "run_count": 1,
                   "quote": "情緒權威"}
    kinds = {(c["item_id"], c["kind"]) for c in doc["changes"]}
    assert (item.id, "added") in kinds and (gone.id, "archived") in kinds
    assert doc["route"]["provider"] == "mock"


# ------------------------------------------------- c. POST /v1/context/{id}/correct


def _assembled_ids(core: SaiCore, text: str) -> list[str]:
    return core.assembler.assemble(SaiRequest(input=text), core.session).personal_context_ids


def test_correcting_a_settled_item_declares_a_new_one(cores, shared, http):  # §10 test 3
    pc = shared["personal_context"]
    old = pc.create(category="PREFERENCE", title="咖啡", content="你喜歡咖啡", workspace_id=A)
    assert _assembled_ids(cores[A], "咖啡") == [old.id]
    status, body = http(cores[A], "POST", f"/v1/context/{old.id}/correct", {"content": "你喜歡茶，不喝咖啡"})
    assert status == 200
    new = body["item"]
    assert (new["origin"], new["provenance"], new["lifecycle"], new["status"]) == (
        "DECLARED", "manual", "CONFIRMED", "active")
    assert new["supersedes"] == old.id and new["title"] == "咖啡" and new["id"] != old.id
    retired = pc.get(old.id)
    assert retired.status == "archived" and retired.lifecycle == "CONFIRMED"
    assert retired.metadata["archived_reason"] == "owner_corrected"
    assert retired.content == "你喜歡咖啡"  # never rewritten in place
    assert _assembled_ids(cores[A], "咖啡") == [new["id"]]
    # The superseded version cannot be corrected again.
    assert http(cores[A], "POST", f"/v1/context/{old.id}/correct", {"content": "x"})[0] == 404


def test_correcting_a_guess_rejects_it(cores, shared, http):  # §10 test 4
    pc = shared["personal_context"]
    guess = pc.create(category="GOAL", title="跑馬拉松", content="你想跑馬拉松", origin="INFERRED",
                      provenance="future_inference_proposal", workspace_id=A)
    status, body = http(cores[A], "POST", f"/v1/context/{guess.id}/correct",
                        {"title": "半馬", "content": "我想跑半程馬拉松"})
    assert status == 200 and body["item"]["origin"] == "DECLARED" and body["item"]["title"] == "半馬"
    old = pc.get(guess.id)
    assert (old.status, old.lifecycle, old.metadata["reason"]) == ("archived", "REJECTED", "owner_corrected")
    changes = {c["kind"]: c for c in http(cores[A], "GET", "/v1/self/document")[1]["document"]["changes"]}
    assert changes["corrected"]["previous"]["content"] == "你想跑馬拉松"


def test_correct_refuses_a_foreign_item_and_empty_content(cores, shared, http):  # W1
    theirs = shared["personal_context"].create(category="VALUE", title="B", content="B value", workspace_id=B)
    assert http(cores[A], "POST", f"/v1/context/{theirs.id}/correct", {"content": "stolen"}) ==         http(cores[A], "POST", "/v1/context/ctx_nope/correct", {"content": "stolen"})
    assert shared["personal_context"].get(theirs.id).status == "active"
    assert http(cores[B], "POST", f"/v1/context/{theirs.id}/correct", {"content": "  "})[0] == 400
