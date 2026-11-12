"""SAI-304 (ADR-112) against the real Library: the essence writer and the HTTP routes.

Mock model only; every file lives under tmp_path.
"""

from __future__ import annotations

import json
import threading
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from sai.knowledge.claims import ClaimStore, EvidenceRef
from sai.knowledge.topics import TopicRegistry
from sai.runtime import essence
from tests.knowledge.test_library_reorg import FILES, FakeRouter, _core, _setup

WS = "workspace.local-default"


def _reply(text: str, source_id: str, quote: str, kind: str = "stated") -> str:
    return json.dumps({"logic": [{"text": text, "source_ids": [source_id], "kind": kind,
                                  "support": [{"source_id": source_id, "quote": quote}]}], "stances": []},
                      ensure_ascii=False)


def test_a_topic_essence_writes_candidate_claims_linked_to_the_source_shelf(tmp_path):
    library, _s, ids, _v = _setup(tmp_path, FILES)
    a = ids["note.html"]
    shelf = library.page(a)
    core = _core(library, FakeRouter(_reply("評估血壓很重要", a, "血壓 高血壓 護理 評估")))
    made = essence.respond(core, {"topic": shelf["source_folder"], "language": "zh-TW"})
    assert made["ok"] and made["evidence"][0]["label"] == "SUPPORTED"
    store = ClaimStore.for_library(library)
    claims = store.list(scope="library")
    assert len(claims) == 1 and claims[0].status == "candidate" and claims[0].quote_only_count == 1
    registry = TopicRegistry.for_library(library)
    region = shelf["primary_region"]["name"] if shelf["primary_region"] else "未歸屬"
    assert claims[0].topic_ids == [registry.resolve(region, shelf["source_folder"], create=False)]
    assert claims[0].topic_ids[0] is not None
    assert claims[0].support[0].ref.source_rev == shelf.get("content_hash") and claims[0].support[0].ref.origin == "essence"
    essence.respond(core, {"topic": shelf["source_folder"], "language": "zh-TW"})  # a rerun adds nothing
    assert len(store.file.read_text(encoding="utf-8").splitlines()) == 1


def test_an_answer_to_a_question_and_an_inferred_sentence_write_no_claim(tmp_path):
    library, _s, ids, _v = _setup(tmp_path, FILES)
    a = ids["note.html"]
    topic = library.page(a)["source_folder"]
    core = _core(library, FakeRouter(_reply("評估血壓很重要", a, "血壓 高血壓 護理 評估")))
    assert essence.respond(core, {"topic": topic, "question": "重點？", "language": "zh-TW"})["ok"]
    core = _core(library, FakeRouter(_reply("評估血壓很重要", a, "血壓 高血壓 護理 評估", kind="inferred")))
    assert essence.respond(core, {"topic": topic, "language": "zh-TW"})["ok"]
    assert not ClaimStore.for_library(library).file.exists()


def test_backfill_proposes_the_claims_a_saved_essence_should_have_made(tmp_path, monkeypatch):
    import scripts.claims_check as check

    library, _s, ids, _v = _setup(tmp_path, FILES)
    a = ids["note.html"]
    topic = library.page(a)["source_folder"]
    monkeypatch.setattr(essence, "write_claims", lambda *_a: (_ for _ in ()).throw(OSError("claims down")))
    core = _core(library, FakeRouter(_reply("評估血壓很重要", a, "血壓 高血壓 護理 評估")))
    assert essence.respond(core, {"topic": topic, "language": "zh-TW"})["ok"]  # the essence is kept
    monkeypatch.undo()
    store = ClaimStore.for_library(library)
    assert store.list(scope="library") == []
    monkeypatch.setattr(check, "Library", lambda ws, root: library)
    check.main(["--knowledge-root", str(tmp_path), "--backfill"])
    assert len(store.list(scope="library")) == 1
    check.main(["--knowledge-root", str(tmp_path), "--backfill"])
    assert len(store.file.read_text(encoding="utf-8").splitlines()) == 1


# -- HTTP ---------------------------------------------------------------------------------------------------------


def _serve(monkeypatch, core):
    from sai.runtime import server as srv

    monkeypatch.setattr(srv, "_CORE", core)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.SaiRuntimeHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, f"http://127.0.0.1:{httpd.server_address[1]}"


def _get(url):
    try:
        with urllib.request.urlopen(url, timeout=30) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"{}")


def _post(url, body, origin="http://localhost:5173", content_type="application/json"):
    headers = {"Content-Type": content_type}
    if origin:
        headers["Origin"] = origin
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"{}")


def test_http_claims_routes(monkeypatch):
    from sai.runtime.core import SaiCore

    core = SaiCore(prefer_mock=True, development_mode=True, workspace_id=WS, persist_knowledge=True)
    store = ClaimStore.for_library(core.library)
    claim = store.propose("成本降低 30%", [EvidenceRef(source_id="s1", quote="成本降低 30%", independence_key="s1",
                                                        origin="essence")], [{"label": "SUPPORTED"}])
    item = core.personal_context.create(category="GOAL", title="g", content="想學日文", origin="INFERRED", workspace_id=WS)
    httpd, base = _serve(monkeypatch, core)
    try:
        status, body = _get(f"{base}/v1/claims")
        assert (status, body["error"]) == (400, "scope_required")
        for scope in ("nowhere", "personal_contextual", "personal_context:nope", "library:x"):
            assert _get(f"{base}/v1/claims?scope={scope}")[1]["error"] == "bad_scope", scope
        status, body = _get(f"{base}/v1/claims?scope=library")
        assert status == 200 and body["count"] == 1 and body["claims"][0]["id"] == claim.id
        assert body["integrity"] == {"skipped_lines": 0, "duplicate_ops": 0, "invalid_ops": 0}
        assert _get(f"{base}/v1/claims?topic_id=tpc_none")[1]["count"] == 0
        status, body = _get(f"{base}/v1/claims/{claim.id}")
        assert status == 200 and len(body["versions"]) == 1 and "integrity" in body and body["links"] == []
        assert _get(f"{base}/v1/claims/clm_nope")[0] == 404
        status, body = _post(f"{base}/v1/claims/{claim.id}/confirm", {"version": 1, "status": "confirmed"})
        assert (status, body["error"], body["fields"]) == (400, "field_not_allowed", ["status"])
        assert _post(f"{base}/v1/claims/{claim.id}/confirm", {"version": 1}, origin="http://evil.example")[0] == 403
        assert _post(f"{base}/v1/claims/{claim.id}/confirm", {"version": 1}, content_type="text/plain")[0] == 403
        status, body = _post(f"{base}/v1/claims/{claim.id}/confirm", {"version": 1})
        assert status == 200 and body["claim"]["status"] == "confirmed" and body["claim"]["version"] == 2
        status, body = _post(f"{base}/v1/claims/{claim.id}/reject", {"version": 1})
        assert (status, body["error"]) == (409, "stale_version")
        status, body = _post(f"{base}/v1/claims/{claim.id}/correct", {"version": 2, "text": ""})
        assert (status, body["error"]) == (400, "text_empty")
        status, body = _post(f"{base}/v1/claims/{claim.id}/correct", {"version": 2, "text": "x" * 401})
        assert (status, body["error"]) == (400, "text_too_long")
        assert _post(f"{base}/v1/claims/{claim.id}/explode", {"version": 2})[1]["error"] == "bad_action"
        assert _get(f"{base}/v1/claims?scope=library&status=rejected")[1]["count"] == 0
        assert _get(f"{base}/v1/claims?scope=library&status=all")[1]["count"] == 1
        # Personal Context, read as claims
        status, body = _get(f"{base}/v1/claims?scope=personal_context:goal")
        assert status == 200 and body["claims"][0]["id"] == item.id and body["claims"][0]["status"] == "candidate"
        assert _get(f"{base}/v1/claims?scope=personal_context:profile")[1]["count"] == 0
        status, body = _post(f"{base}/v1/claims/{item.id}/confirm", {"version": 1})
        assert status == 200 and body["claim"]["status"] == "confirmed" and body["claim"]["version"] == 1
        status, body = _post(f"{base}/v1/claims/{item.id}/retire", {"version": 1})
        assert (status, body["error"]) == (400, "not_supported_for_personal_context")
        status, body = _post(f"{base}/v1/claims/{item.id}/correct", {"version": 1, "text": "想學韓文"})
        assert status == 200 and body["claim"]["version"] == 2 and body["claim"]["id"] == item.id
        assert _get(f"{base}/v1/claims/{item.id}")[1]["claim"]["text"] == "想學韓文"
        monkeypatch.setattr(core, "library", None)  # a Personal Context request never needs the library
        assert _get(f"{base}/v1/claims?scope=personal_context")[0] == 200
        assert _get(f"{base}/v1/claims/{item.id}")[0] == 200
    finally:
        httpd.shutdown()


def test_one_refused_sentence_does_not_end_the_essence_batch(tmp_path):
    library, _s, ids, _v = _setup(tmp_path, FILES)
    a = ids["note.html"]
    check = {"source_id": a, "quote": "血壓 高血壓 護理 評估", "ok": True, "reason": None}
    label = {"label": "SUPPORTED", "kind": "stated", "checks": [check]}
    result = {"logic": [{"text": "長" * 401}, {"text": "評估血壓很重要"}], "evidence": [label, label]}
    assert essence.write_claims(library, result) == 1
    assert [c.text for c in ClaimStore.for_library(library).list(scope="library")] == ["評估血壓很重要"]
