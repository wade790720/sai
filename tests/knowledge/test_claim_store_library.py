"""SAI-304 (ADR-112) against the real Library: the essence writer and the HTTP routes.

SAI-383: the regions of a claim are the primary regions of its evidence sources, derived when read. Mock model
only; every file lives under tmp_path.
"""

from __future__ import annotations

import json
import threading
import urllib.request
from http.server import ThreadingHTTPServer

from sai.knowledge.claims import ClaimStore, EvidenceRef
from sai.runtime import essence
from tests.knowledge.test_library_reorg import FILES, FakeRouter, _core, _setup

WS = "workspace.local-default"


def _reply(text: str, source_id: str, quote: str, kind: str = "stated") -> str:
    return json.dumps({"logic": [{"text": text, "source_ids": [source_id], "kind": kind,
                                  "support": [{"source_id": source_id, "quote": quote}]}], "stances": []},
                      ensure_ascii=False)


def regions(library, *labels: str) -> list[str]:
    """In-memory region stores on a test Library, and one region per label. Returns their ids."""
    from sai.runtime.domain_candidate import DomainCandidateStore, DomainObservation, SupportKind
    from sai.runtime.domain_placement import DomainPlacementStore

    library.domains = library.domains or DomainCandidateStore(persist=False)
    library.placements = library.placements or DomainPlacementStore(persist=False)
    return [library.domains.form_or_reinforce(workspace_id=library.workspace_id, label=label, observation=DomainObservation(
        support_kind=SupportKind.EXPLICIT_USER_NAMED, observation_ref=f"form:{label}", explicit_user_named=True)).id
        for label in labels]


def test_a_region_essence_writes_candidate_claims_in_the_source_region(tmp_path):
    library, _s, ids, _v = _setup(tmp_path, FILES)
    a = ids["note.html"]
    (rid,) = regions(library, "護理")
    library.move_to_region(a, rid)
    shelf = library.page(a)
    core = _core(library, FakeRouter(_reply("評估血壓很重要", a, "血壓 高血壓 護理 評估")))
    made = essence.respond(core, {"region_id": rid, "language": "zh-TW"})
    assert made["ok"] and made["evidence"][0]["label"] == "SUPPORTED"
    store = ClaimStore.for_library(library)
    claims = store.list(scope="library")
    assert len(claims) == 1 and claims[0].status == "candidate" and claims[0].quote_only_count == 1
    assert claims[0].region_ids == [rid]
    assert claims[0].support[0].ref.source_rev == shelf.get("content_hash") and claims[0].support[0].ref.origin == "essence"
    essence.respond(core, {"region_id": rid, "language": "zh-TW"})  # a rerun adds nothing
    assert len(store.file.read_text(encoding="utf-8").splitlines()) == 1


def test_an_answer_to_a_question_and_an_inferred_sentence_write_no_claim(tmp_path):
    library, _s, ids, _v = _setup(tmp_path, FILES)
    a = ids["note.html"]
    (rid,) = regions(library, "護理")
    library.move_to_region(a, rid)
    core = _core(library, FakeRouter(_reply("評估血壓很重要", a, "血壓 高血壓 護理 評估")))
    assert essence.respond(core, {"region_id": rid, "question": "重點？", "language": "zh-TW"})["ok"]
    core = _core(library, FakeRouter(_reply("評估血壓很重要", a, "血壓 高血壓 護理 評估", kind="inferred")))
    assert essence.respond(core, {"region_id": rid, "language": "zh-TW"})["ok"]
    assert not ClaimStore.for_library(library).file.exists()


def _claim_on(library, text: str, *source_ids: str):
    refs = [EvidenceRef(source_id=sid, quote=f"{text} {sid}", independence_key=sid, origin="essence") for sid in source_ids]
    return ClaimStore.for_library(library).propose(text, refs, [{"label": "SUPPORTED"}] * len(refs))


def test_a_moved_source_takes_its_claims_and_writes_no_claim_row(tmp_path):
    library, _s, ids, _v = _setup(tmp_path, FILES)
    a = ids["note.html"]
    ra, rb = regions(library, "A 區", "B 區")
    library.move_to_region(a, ra)
    claim = _claim_on(library, "評估血壓很重要", a)
    store = ClaimStore.for_library(library)
    before = store.file.read_bytes()
    total = len(store.list(scope="library"))
    assert [c.id for c in store.list(region_id=ra)] == [claim.id] and store.list(region_id=rb) == []
    library.move_to_region(a, rb)
    assert store.list(region_id=ra) == [] and [c.id for c in store.list(region_id=rb)] == [claim.id]
    assert len(store.list(scope="library")) == total and store.file.read_bytes() == before


def test_evidence_in_two_regions_lists_the_claim_in_both(tmp_path):
    library, _s, ids, _v = _setup(tmp_path, FILES)
    a, b = ids["note.html"], ids["n2.html"]
    ra, rb = regions(library, "A 區", "B 區")
    library.move_to_region(a, ra)
    library.move_to_region(b, rb)
    claim = _claim_on(library, "護理很重要", a, b)
    store = ClaimStore.for_library(library)
    assert claim.region_ids == [ra, rb]
    assert [c.id for c in store.list(region_id=ra)] == [claim.id] == [c.id for c in store.list(region_id=rb)]


def test_an_unplaced_or_withdrawn_evidence_source_puts_the_claim_in_unplaced(tmp_path):
    library, _s, ids, _v = _setup(tmp_path, FILES)
    a, b = ids["note.html"], ids["n2.html"]
    (ra,) = regions(library, "A 區")
    assert _claim_on(library, "沒有區域的句子", b).region_ids == []  # b has no region: 未歸屬
    library.move_to_region(a, ra)
    claim = _claim_on(library, "撤下的來源", a)
    assert claim.region_ids == [ra]
    library.withdraw(a, reason="test")
    store = ClaimStore.for_library(library)
    assert store.get(claim.id)[0].region_ids == [] and store.list(region_id=ra) == []


def test_a_renamed_region_keeps_its_claims_and_its_saved_essence(tmp_path):
    library, _s, ids, _v = _setup(tmp_path, FILES)
    a = ids["note.html"]
    (rid,) = regions(library, "護理")
    library.move_to_region(a, rid)
    core = _core(library, FakeRouter(_reply("評估血壓很重要", a, "血壓 高血壓 護理 評估")))
    assert essence.respond(core, {"region_id": rid, "language": "zh-TW"})["ok"]
    library.domains.set_display_name(rid, name="臨床護理")
    got = essence.saved(core, {"region_id": rid, "language": "zh-TW"})
    assert got is not None and got["stale"] is False and got["used"] == [a]
    assert [c.region_ids for c in ClaimStore.for_library(library).list()] == [[rid]]


def test_two_regions_with_the_same_folder_name_keep_their_own_members(tmp_path):
    """B18: a folder name shared by two regions no longer mixes their essence members."""
    library, _s, ids, _v = _setup(tmp_path, FILES)
    a, b = ids["note.html"], ids["n2.html"]
    assert library.page(a)["source_folder"] == library.page(b)["source_folder"]
    ra, rb = regions(library, "A 區", "B 區")
    library.move_to_region(a, ra)
    library.move_to_region(b, rb)
    assert essence.region_members(library, ra) == [a] and essence.region_members(library, rb) == [b]


def test_an_essence_saved_under_an_old_topic_key_is_history_only(tmp_path):
    library, _s, ids, _v = _setup(tmp_path, FILES)
    a = ids["note.html"]
    (rid,) = regions(library, "護理")
    library.move_to_region(a, rid)
    core = _core(library, FakeRouter(_reply("評估血壓很重要", a, "血壓 高血壓 護理 評估")))
    row = {"key": "topic:drop", "language": "zh-TW", "question": "", "deps": {"members": [a]},
           "at": "2026-11-01T00:00:00+00:00", "result": {"summary": "舊的", "logic": [{"text": "舊"}], "used": [a]}}
    (library.file.parent / "essence.jsonl").write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")
    old = essence.saved(core, {"topic": "drop", "language": "zh-TW"})
    assert old["summary"] == "舊的" and old["stale"] is True and old["stale_reason"] == "topic_retired"
    assert essence.saved(core, {"region_id": rid, "language": "zh-TW"}) is None  # never re-attached
    assert essence.respond(core, {"topic": "drop"})["error"] == "topic_retired"
    assert essence.respond(core, {})["error"] == "target_required"


def test_an_old_topics_file_on_disk_is_ignored(tmp_path):
    """The registry is deleted (SAI-383). A workspace that still has topics.jsonl loads as before."""
    library, _s, ids, _v = _setup(tmp_path, FILES)
    old = library.file.parent / "topics.jsonl"
    row = {"format": 1, "id": "tpc_000000000001", "tenant_id": WS, "domain": "舊", "name": "T", "aliases": [], "by": "sai",
           "at": "2026-11-01T00:00:00+00:00"}
    old.write_text(json.dumps(row, ensure_ascii=False) + "\n{torn", encoding="utf-8")
    before = old.read_bytes()
    claim = _claim_on(library, "評估血壓很重要", ids["note.html"])
    assert [c.id for c in ClaimStore.for_library(library).list()] == [claim.id]
    assert library.tree()["groups"] and ClaimStore.for_library(library).verify()["ok"]
    assert old.read_bytes() == before


def test_backfill_proposes_the_claims_a_saved_essence_should_have_made(tmp_path, monkeypatch):
    import scripts.claims_check as check

    library, _s, ids, _v = _setup(tmp_path, FILES)
    a = ids["note.html"]
    (rid,) = regions(library, "護理")
    library.move_to_region(a, rid)
    monkeypatch.setattr(essence, "write_claims", lambda *_a: (_ for _ in ()).throw(OSError("claims down")))
    core = _core(library, FakeRouter(_reply("評估血壓很重要", a, "血壓 高血壓 護理 評估")))
    assert essence.respond(core, {"region_id": rid, "language": "zh-TW"})["ok"]  # the essence is kept
    monkeypatch.undo()
    store = ClaimStore.for_library(library)
    assert store.list(scope="library") == []
    monkeypatch.setattr(check, "Library", lambda ws, root: library)
    monkeypatch.setattr(check, "require_runtime_stopped", lambda port: None)  # never probe the real 8787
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
        assert body["claims"][0]["region_ids"] == []  # s1 is no library source: 未歸屬
        assert _get(f"{base}/v1/claims?region_id=dom_none")[1]["count"] == 0
        assert _get(f"{base}/v1/claims?topic_id=tpc_none")[1]["error"] == "scope_required"  # retired
        status, body = _get(f"{base}/v1/claims/{claim.id}")
        assert status == 200 and len(body["versions"]) == 1 and "integrity" in body and "links" not in body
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
