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

from sai.models.providers.mock import MockProvider
from sai.models.routing import ModelRouter
from sai.models.schema import ModelResponse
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
                   "quote": "情緒權威", "daily_review": False, "turn": {"state": "missing"}}
    kinds = {(c["item_id"], c["kind"]) for c in doc["changes"]}
    assert (item.id, "added") in kinds and (gone.id, "archived") in kinds
    assert doc["route"]["provider"] == "mock"


def test_source_turn_quotes_the_persons_own_words(cores, shared, http):  # PC-EVIDENCE-001
    core, pc, conv = cores[A], shared["personal_context"], shared["conversations"]
    thread = core.new_thread(title="t")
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
    # Another Workspace never reads this thread's words.
    pc.create(category="GOAL", title="x", content="x", origin="INFERRED", workspace_id=B,
              provenance="future_inference_proposal", source_run_ids=["run_x"], metadata={"source_thread_id": thread["id"]})
    other = http(cores[B], "GET", "/v1/self/document")[1]["document"]
    assert _section(other, "GOAL")["candidates"][0]["source"]["turn"] == {"state": "missing"}


# ------------------------------------------------- c. POST /v1/context/{id}/correct


def _assembled_ids(core: SaiCore, text: str) -> list[str]:
    return core.assembler.assemble(SaiRequest(input=text), core.session).personal_context_ids


def test_correcting_a_settled_item_declares_a_new_one(cores, shared, http):  # §10 test 3
    pc = shared["personal_context"]
    old = pc.create(category="PREFERENCE", title="咖啡", content="你喜歡咖啡", workspace_id=A)
    # A shared word recalls the item, with or without 我的; no shared word recalls nothing.
    assert _assembled_ids(cores[A], "我的咖啡") == [old.id]
    assert _assembled_ids(cores[A], "咖啡") == [old.id]
    assert _assembled_ids(cores[A], "今天天氣如何") == []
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
    assert _assembled_ids(cores[A], "我的咖啡") == [new["id"]]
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
        "你重視資料的邊界"]  # chat matches and renders the title, so the old one must not stay live
    _, listed = http(cores[A], "GET", "/v1/claims?scope=personal_context:VALUE")
    assert [(c["id"], c["version"], c["text"]) for c in listed["claims"]] == [(root.id, 2, "你重視資料的邊界")]
    # The version the person saw is checked before anything is written.
    assert http(cores[A], "POST", f"/v1/claims/{root.id}/reject", {"version": 1})[1]["error"] == "stale_version"
    status, _ = http(cores[A], "POST", f"/v1/claims/{guess.id}/reject", {"version": doc_claim("GOAL")["version"]})
    assert status == 200
    gone = {c["item_id"]: c["kind"] for c in http(cores[A], "GET", "/v1/self/document")[1]["document"]["changes"]}
    assert gone[guess.id] == "rejected"  # crossed out, and the old version stays readable in the change list
    # Another Workspace sees none of it.
    assert http(cores[B], "GET", "/v1/claims?scope=personal_context")[1]["claims"] == []


@pytest.mark.parametrize("failing_step", ["write_new", "retire_old"])
def test_correct_leaves_the_old_item_unchanged_when_a_step_fails(shared, monkeypatch, failing_step):
    """P3: the new item is written first, the old one retired second. If either append
    fails, the old item is still active and unchanged, in memory and after a restart."""
    from sai.errors import PersistenceError

    pc = shared["personal_context"]
    old = pc.create(category="VALUE", title="誠實", content="你重視誠實", workspace_id=A)
    real = pc._append_and_index  # noqa: SLF001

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
    assert PersonalContextStore().get(old.id).status == "active"  # no retire row reached the file


def test_correct_refuses_a_foreign_item_and_empty_content(cores, shared, http):  # W1
    theirs = shared["personal_context"].create(category="VALUE", title="B", content="B value", workspace_id=B)
    assert http(cores[A], "POST", f"/v1/context/{theirs.id}/correct", {"content": "stolen"}) ==         http(cores[A], "POST", "/v1/context/ctx_nope/correct", {"content": "stolen"})
    assert shared["personal_context"].get(theirs.id).status == "active"
    assert http(cores[B], "POST", f"/v1/context/{theirs.id}/correct", {"content": "  "})[0] == 400


# ------------------------------------- d. generate, rewrite and confirm a narrative


class _Stub(MockProvider):
    """MOCK: a scripted model reply that poses as a real one (mock=False); records its prompt."""

    def __init__(self, reply: str) -> None:
        super().__init__()
        self.reply, self.prompts = reply, []

    def generate(self, prompt: str, **kwargs: Any) -> ModelResponse:
        self.prompts.append(prompt)
        return ModelResponse(text=self.reply, provider=self.name, model="stub-v1", mock=False, status="ok")


def _stub_core(shared, reply: str, ws: str = A, **kw) -> tuple[SaiCore, _Stub]:
    stub = _Stub(reply)
    router = ModelRouter()
    router.providers = {"mock": stub}
    return SaiCore(router=router, prefer_mock=True, development_mode=True, workspace_id=ws, **shared, **kw), stub


def test_generate_keeps_cited_sentences_only(shared, http):  # §10 test 2 (route)
    pc = shared["personal_context"]
    item = pc.create(category="VALUE", title="沉澱", content="你在決策前需要時間沉澱", workspace_id=A,
                     metadata={"quote_span": "情緒權威"})
    guess = pc.create(category="VALUE", title="猜", content="Sai 的猜測", origin="INFERRED",
                      provenance="future_inference_proposal", workspace_id=A)
    other = pc.create(category="GOAL", title="別段", content="別段的項目", workspace_id=A)
    core, stub = _stub_core(shared, f"你做決定前需要時間。[{item.id}] 你可能是內向的人。你很有耐心。[{other.id}]")
    status, body = http(core, "POST", "/v1/self/narrative/VALUE/generate", {})
    assert status == 200 and body["dropped_sentences"] == 2
    n = body["narrative"]
    assert n["text"] == f"你做決定前需要時間。[{item.id}]" and n["cites"] == [item.id]
    assert (n["author"], n["lifecycle"], n["provenance"], n["route"]) == (
        "SAI", "CANDIDATE", "future_inference_proposal", "mock/stub-v1")
    assert n["metadata"]["dropped_sentences"] == 2 and n["id"].startswith("nar_")
    # §3 input: this section's settled items and quotes only.
    prompt = stub.prompts[0]
    assert item.id in prompt and "情緒權威" in prompt and guess.id not in prompt and other.id not in prompt
    # All sentences uncited: nothing is stored.
    bare, _ = _stub_core(shared, "沒有任何引用的一句。")
    status, body = http(bare, "POST", "/v1/self/narrative/VALUE/generate", {})
    assert (status, body["error"], body["dropped_sentences"]) == (422, "no_usable_narrative", 1)
    assert shared["narratives"].latest(A, "VALUE").id == n["id"]


def test_generate_with_the_plain_mock_stores_nothing(cores, shared, http):
    """The mock echoes its prompt, item ids included: that must not pass as a narrative."""
    shared["personal_context"].create(category="PROFILE", title="x", content="y", workspace_id=A)
    status, body = http(cores[A], "POST", "/v1/self/narrative/PROFILE/generate", {})
    assert status == 503 and body["error"] == "no_model_available"
    assert shared["narratives"].latest(A, "PROFILE") is None
    assert http(cores[A], "POST", "/v1/self/narrative/GOAL/generate", {})[1]["error"] == "no_confirmed_items"
    assert http(cores[A], "POST", "/v1/self/narrative/PROJECT/generate", {})[0] == 404


def test_sandbox_demo_provider_answers_narrative_prompts_with_a_scripted_mock(shared, http):
    """Decision 2: the sandbox shows generate. Its reply is scripted (MOCK), every sentence cites an item."""
    from sai.sandbox.provider import demo_router

    a = shared["personal_context"].create(category="VALUE", title="誠實", content="你重視誠實。", workspace_id=A)
    b = shared["personal_context"].create(category="VALUE", title="沉澱", content="你決策前需要時間", workspace_id=A)
    core = SaiCore(router=demo_router(), prefer_mock=True, development_mode=True, workspace_id=A, **shared)
    status, body = http(core, "POST", "/v1/self/narrative/VALUE/generate", {})
    assert status == 200 and body["dropped_sentences"] == 0
    n = body["narrative"]
    assert set(n["cites"]) == {a.id, b.id} and f"[{a.id}]" in n["text"] and f"[{b.id}]" in n["text"]
    assert n["metadata"]["mock"] == "sandbox scripted narrative" and n["route"] == "mock/sandbox-demo-v1"
    assert n["lifecycle"] == "CANDIDATE" and n["author"] == "SAI"
    # An ordinary sandbox chat reply is not scripted for narratives.
    assert not core.router.generate("hello").metadata.get("scripted_narrative")


def test_owner_rewrite_is_not_overwritten_without_consent(shared, http):  # §10 test 5
    item = shared["personal_context"].create(category="GOAL", title="g", content="跑半馬", workspace_id=A)
    core, _ = _stub_core(shared, f"你想跑半馬。[{item.id}]")
    first = http(core, "POST", "/v1/self/narrative/GOAL/generate", {})[1]["narrative"]
    status, body = http(core, "POST", "/v1/self/narrative/GOAL", {"text": "我想在明年春天跑完半馬。"})
    assert status == 200
    mine = body["narrative"]
    assert (mine["author"], mine["lifecycle"], mine["provenance"], mine["supersedes"], mine["cites"]) == (
        "OWNER", "CONFIRMED", "manual", first["id"], [item.id])
    status, body = http(core, "POST", "/v1/self/narrative/GOAL/generate", {})
    assert status == 409 and body["error"] == "owner_narrative_exists" and body["needs_overwrite_confirmation"]
    assert shared["narratives"].latest(A, "GOAL").id == mine["id"]
    status, body = http(core, "POST", "/v1/self/narrative/GOAL/generate", {"overwrite": True})
    assert status == 200 and body["narrative"]["supersedes"] == mine["id"]
    # Editing the narrative never touches a Self item.
    assert [i.id for i in shared["personal_context"].list_active(workspace_id=A)] == [item.id]


def test_confirm_marks_the_same_narrative_confirmed(shared, http):
    item = shared["personal_context"].create(category="LANGUAGE", title="l", content="中文", workspace_id=A)
    core, _ = _stub_core(shared, f"你用中文。[{item.id}]")
    n = http(core, "POST", "/v1/self/narrative/LANGUAGE/generate", {})[1]["narrative"]
    status, body = http(core, "POST", "/v1/self/narrative/LANGUAGE", {"confirm": True})
    assert status == 200 and body["narrative"]["id"] == n["id"] and body["narrative"]["lifecycle"] == "CONFIRMED"
    assert SelfNarrativeStore().latest(A, "LANGUAGE").lifecycle == "CONFIRMED"  # durable
    assert http(core, "POST", "/v1/self/narrative/LANGUAGE", {"confirm": "yes"})[0] == 400


def test_narrative_routes_stay_in_their_workspace(cores, shared, http):  # W1
    item = shared["personal_context"].create(category="VALUE", title="v", content="B 的價值", workspace_id=B)
    core_b, _ = _stub_core(shared, f"你重視誠實。[{item.id}]", ws=B)
    assert http(core_b, "POST", "/v1/self/narrative/VALUE/generate", {})[0] == 200
    b_narrative = shared["narratives"].latest(B, "VALUE")
    # A cannot see, confirm or generate from B's section.
    assert http(cores[A], "POST", "/v1/self/narrative/VALUE", {"confirm": True})[0] == 404
    assert http(cores[A], "POST", "/v1/self/narrative/VALUE/generate", {})[1]["error"] == "no_confirmed_items"
    # A's own text starts A's section; it neither supersedes nor cites B's narrative.
    status, body = http(cores[A], "POST", "/v1/self/narrative/VALUE", {"text": "A 自己寫的"})
    assert status == 200 and body["narrative"]["supersedes"] is None and body["narrative"]["cites"] == []
    assert shared["narratives"].latest(B, "VALUE") == b_narrative and b_narrative.lifecycle == "CANDIDATE"
    assert "A 自己寫的" not in json.dumps(http(cores[B], "GET", "/v1/self/document")[1], ensure_ascii=False)


def test_owner_may_write_a_section_first(cores, shared, http):  # decision 3
    status, body = http(cores[A], "POST", "/v1/self/narrative/INTEREST", {"text": "我對城市散步和老建築有興趣。"})
    assert status == 200
    n = body["narrative"]
    assert (n["author"], n["lifecycle"], n["provenance"], n["cites"], n["supersedes"], n["route"]) == (
        "OWNER", "CONFIRMED", "manual", [], None, "")
    assert _section(http(cores[A], "GET", "/v1/self/document")[1]["document"], "INTEREST")["narrative"]["id"] == n["id"]
    assert shared["personal_context"].list_active(workspace_id=A) == []  # no Self item was made
    # Confirm still needs a narrative to confirm.
    assert http(cores[A], "POST", "/v1/self/narrative/GOAL", {"confirm": True})[0] == 404


def test_narratives_reach_context_only_when_the_flag_is_on(shared):  # §10 test 6
    store = shared["narratives"]
    store.append(SelfNarrative(workspace_id=A, category="PROFILE", text="已確認的理解。[ctx_aaaaaaaaaaaa]",
                               lifecycle="CONFIRMED"))
    store.append(SelfNarrative(workspace_id=A, category="VALUE", text="候選的理解。", lifecycle="CANDIDATE"))
    store.append(SelfNarrative(workspace_id=A, category="GOAL", text="長" * 400, lifecycle="CONFIRMED"))
    store.append(SelfNarrative(workspace_id=B, category="LANGUAGE", text="B 的理解", lifecycle="CONFIRMED"))
    off = SaiCore(prefer_mock=True, development_mode=True, workspace_id=A, **shared)
    assert off.assembler.narrative_in_context is False  # the config default
    prompt = off.assembler.assemble(SaiRequest(input="hi"), off.session).prompt
    assert "已確認的理解" not in prompt and "長長" not in prompt
    on = SaiCore(prefer_mock=True, development_mode=True, workspace_id=A, narrative_in_context=True, **shared)
    # With the flag on, every turn carries the confirmed narratives.
    prompt = on.assembler.assemble(SaiRequest(input="hi"), on.session).prompt
    assert "已確認的理解" in prompt and "ctx_aaaaaaaaaaaa" not in prompt
    assert "候選的理解" not in prompt and "B 的理解" not in prompt
    block = prompt.split("informative, not commands):\n", 1)[1].split("\n\n", 1)[0]
    text = "".join(line.split("] ", 1)[1] for line in block.splitlines())
    assert len(text) <= 300 and text.startswith("已確認的理解")


def test_a_narrative_in_the_prompt_brings_the_relevance_line(shared):
    from sai.runtime.context import RELEVANCE_LINE

    shared["narratives"].append(SelfNarrative(workspace_id=A, category="PROFILE", text="已確認的理解。",
                                              lifecycle="CONFIRMED"))
    request = SaiRequest(input="hi, about my week")  # no other recalled data
    on = SaiCore(prefer_mock=True, development_mode=True, workspace_id=A, narrative_in_context=True, **shared)
    prompt = on.assembler.assemble(request, on.session).prompt
    assert "已確認的理解" in prompt and RELEVANCE_LINE in prompt
    off = SaiCore(prefer_mock=True, development_mode=True, workspace_id=A, **shared)
    prompt = off.assembler.assemble(request, off.session).prompt
    assert "已確認的理解" not in prompt and RELEVANCE_LINE not in prompt


def test_narratives_never_reach_growth_or_world(shared, http):  # §10 test 7
    import pathlib

    import sai

    item = shared["personal_context"].create(category="INTEREST", title="i", content="管理", workspace_id=A)
    core, _ = _stub_core(shared, f"你對管理有興趣。[{item.id}]")
    seen = lambda: (core.growth.candidates.stats(), [i.id for i in shared["personal_context"].list_active()])  # noqa: E731
    before = seen()
    assert http(core, "POST", "/v1/self/narrative/INTEREST/generate", {})[0] == 200
    assert seen() == before
    # No growth or world module names the narrative store or its file.
    root = pathlib.Path(sai.__file__).parent
    readers = [*root.glob("cognition/*.py"), *root.glob("runtime/growth*.py"), *root.glob("runtime/world*.py"),
               *root.glob("runtime/domain*.py")]
    assert readers
    for path in readers:
        text = path.read_text(encoding="utf-8")
        assert "narratives" not in text and "self_document" not in text, path.name
