"""SELF-DOCUMENT-001: "Sai 怎麼看我", the editable Self document.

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
    split_sentences,
)

A, B = "workspace.a", "workspace.b"


@pytest.fixture()
def shared() -> dict[str, Any]:
    return dict(personal_context=PersonalContextStore(persist=True), narratives=SelfNarrativeStore(persist=True),
                conversations=ConversationStore(persist=False))


@pytest.fixture()
def cores(shared) -> dict[str, SaiCore]:
    return {ws: SaiCore(prefer_mock=True, development_mode=True, workspace_id=ws, **shared) for ws in (A, B)}


@pytest.fixture()
def http(monkeypatch):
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


def test_store_appends_to_its_own_file_and_latest_per_workspace_category_wins():
    store = SelfNarrativeStore()
    first = store.append(SelfNarrative(workspace_id=A, category="PROFILE", text="one [ctx_aaaaaaaaaaaa]"))
    store.append(SelfNarrative(workspace_id=B, category="PROFILE", text="b's"))
    second = store.append(SelfNarrative(workspace_id=A, category="PROFILE", text="two", supersedes=first.id))
    path = get_sai_root() / "data" / "context" / "narratives.jsonl"
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert [r["text"] for r in rows] == ["one [ctx_aaaaaaaaaaaa]", "b's", "two"]
    assert all(r["workspace_id"] in (A, B) for r in rows)
    reloaded = SelfNarrativeStore()
    assert reloaded.latest(A, "PROFILE").id == second.id
    assert reloaded.latest(B, "PROFILE").text == "b's"
    assert reloaded.latest(A, "GOAL") is None
    assert not (path.parent / "items.jsonl").exists()


def test_split_sentences_keeps_trailing_cites_with_their_sentence():
    text = "你重視安靜。[ctx_aaaaaaaaaaaa] 你喜歡早起[ctx_bbbbbbbbbbbb]！\n沒有引用的一句。You read 3.5 books. [ctx_aaaaaaaaaaaa]"
    assert split_sentences(text) == [
        "你重視安靜。[ctx_aaaaaaaaaaaa]",
        "你喜歡早起[ctx_bbbbbbbbbbbb]！",
        "沒有引用的一句。",
        "You read 3.5 books. [ctx_aaaaaaaaaaaa]",
    ]


def test_owner_rows_round_trip():
    store = SelfNarrativeStore()
    store.append(SelfNarrative(workspace_id=A, category="VALUE", text="mine", author=AUTHOR_OWNER,
                               provenance="manual", lifecycle="CONFIRMED"))
    n = SelfNarrativeStore().latest(A, "VALUE")
    assert (n.author, n.provenance, n.lifecycle) == ("OWNER", "manual", "CONFIRMED")


def test_document_holds_only_this_workspace(cores, shared, http):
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
    _, body = http(cores[B], "GET", "/v1/self/document")
    profile = _section(body["document"], "PROFILE")
    assert [i["id"] for i in profile["confirmed"]] == [theirs.id] and profile["narrative"]["text"] == "B narrative"
    assert "A secret" not in json.dumps(body, ensure_ascii=False)


def test_document_shows_the_source_and_the_change_list(cores, shared, http):
    core = cores[A]
    thread = core.conversations.create_thread(workspace_id=core.workspace_id, title="聊人類圖").to_safe_dict()
    item = shared["personal_context"].create(
        category="VALUE", title="沉澱", content="你在決策前需要時間沉澱", workspace_id=A, source_run_ids=["run_1"],
        metadata={"source_thread_id": thread["id"], "quote_span": "情緒權威"})
    gone = shared["personal_context"].create(category="GOAL", title="old goal", content="x", workspace_id=A)
    shared["personal_context"].deactivate(gone.id)
    _, body = http(core, "GET", "/v1/self/document")
    doc = body["document"]
    src = _section(doc, "VALUE")["confirmed"][0]["source"]
    assert src == {"provenance": "manual", "origin": "DECLARED", "thread_title": "聊人類圖", "run_count": 1,
                   "quote": "情緒權威", "daily_review": False, "turn": {"state": "missing"}}
    kinds = {(c["item_id"], c["kind"]) for c in doc["changes"]}
    assert (item.id, "added") in kinds and (gone.id, "archived") in kinds
    assert doc["route"]["provider"] == "mock"


def test_source_turn_quotes_the_persons_own_words(cores, shared, http):
    core, pc, conv = cores[A], shared["personal_context"], shared["conversations"]
    thread = core.conversations.create_thread(workspace_id=core.workspace_id, title="t").to_safe_dict()
    conv.append_message(thread_id=thread["id"], role="USER", content="我  其實每天\n早上跑步" + "。" * 200, workspace_id=A)
    conv.append_message(thread_id=thread["id"], role="ASSISTANT", content="好", workspace_id=A, run_id="run_x")
    said = pc.create(category="GOAL", title="跑步", content="你每天跑步", origin="INFERRED", workspace_id=A,
                     provenance="future_inference_proposal", source_run_ids=["run_gone", "run_x"],
                     metadata={"source_thread_id": thread["id"]})
    lost = pc.create(category="GOAL", title="遠行", content="你想遠行", origin="INFERRED", workspace_id=A,
                     provenance="future_inference_proposal", source_run_ids=["run_y"],
                     metadata={"source_thread_id": "thr_missing"})
    daily = pc.create(category="PROFILE", title="晚睡", content="你常晚睡", origin="INFERRED", workspace_id=A,
                      provenance="future_inference_proposal", metadata={"inferred_by": "daily_sync"})
    doc = http(core, "GET", "/v1/self/document")[1]["document"]
    by_id = {i["id"]: i["source"] for s in doc["sections"] for i in s["candidates"]}
    turn = by_id[said.id]["turn"]
    assert (turn["state"], turn["thread_id"]) == ("found", thread["id"])
    assert turn["text"].startswith("我 其實每天 早上跑步") and len(turn["text"]) == 140 and turn["text"].endswith("…")
    assert turn["message_id"] and turn["at"]
    assert by_id[lost.id]["turn"] == {"state": "missing"}
    assert (by_id[daily.id]["daily_review"], by_id[daily.id]["turn"]) == (True, None)
    pc.create(category="GOAL", title="x", content="x", origin="INFERRED", workspace_id=B,
              provenance="future_inference_proposal", source_run_ids=["run_x"], metadata={"source_thread_id": thread["id"]})
    other = http(cores[B], "GET", "/v1/self/document")[1]["document"]
    assert _section(other, "GOAL")["candidates"][0]["source"]["turn"] == {"state": "missing"}


def _assembled_ids(core: SaiCore, text: str) -> list[str]:
    return core.assembler.assemble(SaiRequest(input=text), core.session).personal_context_ids


def test_correcting_a_settled_item_declares_a_new_one(cores, shared, http):
    pc = shared["personal_context"]
    old = pc.create(category="PREFERENCE", title="咖啡", content="你喜歡咖啡", workspace_id=A)
    assert _assembled_ids(cores[A], "我的咖啡") == [old.id]
    assert _assembled_ids(cores[A], "咖啡") == [old.id]
    assert _assembled_ids(cores[A], "今天天氣如何") == []
    new = pc.correct(old.id, content="你喜歡茶，不喝咖啡")
    assert (new.origin, new.provenance, new.lifecycle, new.status) == ("DECLARED", "manual", "CONFIRMED", "active")
    assert new.supersedes == old.id and new.title == "咖啡" and new.id != old.id
    retired = pc.get(old.id)
    assert retired.status == "archived" and retired.lifecycle == "CONFIRMED"
    assert retired.metadata["archived_reason"] == "owner_corrected"
    assert retired.content == "你喜歡咖啡"
    assert _assembled_ids(cores[A], "我的咖啡") == [new.id]
    with pytest.raises(KeyError):
        pc.correct(old.id, content="x")


def test_correcting_a_guess_rejects_it(cores, shared, http):
    pc = shared["personal_context"]
    guess = pc.create(category="GOAL", title="跑馬拉松", content="你想跑馬拉松", origin="INFERRED",
                      provenance="future_inference_proposal", workspace_id=A)
    new = pc.correct(guess.id, title="半馬", content="我想跑半程馬拉松")
    assert new.origin == "DECLARED" and new.title == "半馬"
    old = pc.get(guess.id)
    assert (old.status, old.lifecycle, old.metadata["reason"]) == ("archived", "REJECTED", "owner_corrected")
    changes = {c["kind"]: c for c in http(cores[A], "GET", "/v1/self/document")[1]["document"]["changes"]}
    assert changes["corrected"]["previous"]["content"] == "你想跑馬拉松"


def test_document_items_name_their_claim_and_act_through_it(cores, shared, http):
    """Sai's view of you reads the items and acts on them as claims: the id is the chain's root, the version its length."""
    pc = shared["personal_context"]
    root = pc.create(category="VALUE", title="慢", content="你寧可慢，也不要資料外流", workspace_id=A)
    guess = pc.create(category="GOAL", title="半馬", content="你想跑半馬", origin="INFERRED",
                      provenance="future_inference_proposal", workspace_id=A)

    def doc_claim(category: str) -> dict:
        section = _section(http(cores[A], "GET", "/v1/self/document")[1]["document"], category)
        (item,) = section["confirmed"] + section["candidates"]
        return item["claim"]

    assert doc_claim("VALUE") == {"id": root.id, "version": 1}
    status, body = http(cores[A], "POST", f"/v1/claims/{root.id}/correct", {"version": 1, "text": "你重視資料的邊界"})
    assert status == 200 and body["claim"]["version"] == 2
    assert doc_claim("VALUE") == {"id": root.id, "version": 2}
    assert [i.title for i in pc.list_all(workspace_id=A) if i.status == "active" and i.category == "VALUE"] == [
        "你重視資料的邊界"]
    _, listed = http(cores[A], "GET", "/v1/claims?scope=personal_context:VALUE")
    assert [(c["id"], c["version"], c["text"]) for c in listed["claims"]] == [(root.id, 2, "你重視資料的邊界")]
    assert http(cores[A], "POST", f"/v1/claims/{root.id}/reject", {"version": 1})[1]["error"] == "stale_version"
    status, _ = http(cores[A], "POST", f"/v1/claims/{guess.id}/reject", {"version": doc_claim("GOAL")["version"]})
    assert status == 200
    gone = {c["item_id"]: c["kind"] for c in http(cores[A], "GET", "/v1/self/document")[1]["document"]["changes"]}
    assert gone[guess.id] == "rejected"
    assert http(cores[B], "GET", "/v1/claims?scope=personal_context")[1]["claims"] == []


@pytest.mark.parametrize("failing_step", ["write_new", "retire_old"])
def test_correct_leaves_the_old_item_unchanged_when_a_step_fails(shared, monkeypatch, failing_step):
    """P3: the new item is written first, the old one retired second. If either append
    fails, the old item is still active and unchanged, in memory and after a restart."""
    from sai.errors import PersistenceError

    pc = shared["personal_context"]
    old = pc.create(category="VALUE", title="誠實", content="你重視誠實", workspace_id=A)
    real = pc._append_and_index

    def inject(item):
        hit = item.supersedes == old.id if failing_step == "write_new" else item.id == old.id
        if hit:
            raise PersistenceError(subsystem="test", operation="append", path_category="x", cause=OSError("disk full"))
        return real(item)

    monkeypatch.setattr(pc, "_append_and_index", inject)
    with pytest.raises(PersistenceError):
        pc.correct(old.id, content="你重視溫和的誠實")
    monkeypatch.undo()
    kept = pc.get(old.id)
    assert (kept.status, kept.lifecycle, kept.content, kept.metadata) == ("active", "CONFIRMED", "你重視誠實", {})
    assert PersonalContextStore().get(old.id).status == "active"


