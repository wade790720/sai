"""Contradictions between sources, recorded as counter evidence on the claim contract.

Fake router only; every file lives under tmp_path.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from sai.knowledge import claim_check, contradictions
from sai.knowledge.claims import ClaimError, ClaimStore, EvidenceRef
from sai.runtime import essence
from tests.knowledge.test_claim_store_library import _get, _post, _serve
from tests.knowledge.test_claim_support_check import ROUTE, _consent, _labels
from tests.knowledge.test_library_reorg import FakeRouter, _core, _html, _setup

QUOTE_CHECK = {"label": "SUPPORTED", "basis": "test"}


def _library(tmp_path, a: str, b: str, c: str = "煙燻鮭魚要冷藏 12 小時再切片。"):
    library, _s, ids, _v = _setup(tmp_path, {"drop/a.html": _html("a", a), "drop/b.html": _html("b", b),
                                             "drop/c.html": _html("c", c)})
    return library, [ids["a.html"], ids["b.html"], ids["c.html"]]


def _claim(store: ClaimStore, sid: str, text: str, quote: str, *, key: str | None = None):
    ref = EvidenceRef(source_id=sid, quote=quote, independence_key=key or sid, context=quote, origin="essence")
    return store.propose(text, [ref], [QUOTE_CHECK])


def _two(tmp_path, a="老苔酵種每 12 小時餵一次。", b="老苔酵種每 24 小時餵一次。", **kw):
    library, ids = _library(tmp_path, a, b)
    store = ClaimStore.for_library(library)
    x = _claim(store, ids[0], a.rstrip("。"), a.rstrip("。"))
    y = _claim(store, ids[1], b.rstrip("。"), b.rstrip("。"), **kw)
    _claim(store, ids[2], "煙燻鮭魚要冷藏 12 小時再切片", "煙燻鮭魚要冷藏 12 小時再切片")
    return library, store, ids, x, y


def test_the_local_pass_records_each_side_as_the_others_counter_evidence(tmp_path):
    library, store, ids, x, y = _two(tmp_path)
    assert contradictions.record_local(library) == {"written": 2, "time": 0, "condition": 0}
    got = {c.id: c for c in store.list()}
    for claim, other in ((got[x.id], ids[1]), (got[y.id], ids[0])):
        assert claim.counter_count == 1 and claim.status == "candidate"
        counter = claim.counter[0]
        assert (counter.ref.source_id, counter.ref.origin, counter.counted) == (other, "contradiction", "counter")
        assert counter.quote_check["basis"] == "quote_in_source" and counter.support_label == "CONTRADICTED"
        assert claim.support_count == 0 and claim.quote_only_count == 1  # a counter never becomes support
    assert all(c.counter == [] for c in store.list() if c.id not in (x.id, y.id))  # same unit, another subject
    lines = store.file.read_text(encoding="utf-8").splitlines()
    assert contradictions.record_local(library)["written"] == 0
    assert store.file.read_text(encoding="utf-8").splitlines() == lines


def test_sources_on_two_topics_are_compared_and_each_topic_shows_the_claim(tmp_path):
    a, b = "老苔酵種每 12 小時餵一次。", "老苔酵種每 24 小時餵一次。"
    library, ids = _library(tmp_path, a, b)
    library.reshelve(ids[0], domain="烘焙", topic="酸種")
    library.reshelve(ids[1], domain="廚房筆記", topic="發酵")
    store = ClaimStore.for_library(library)
    x = _claim(store, ids[0], a.rstrip("。"), a.rstrip("。"))
    y = _claim(store, ids[1], b.rstrip("。"), b.rstrip("。"))
    assert x.topic_ids != y.topic_ids
    assert contradictions.record_local(library)["written"] == 2
    for topic_id in (x.topic_ids[0], y.topic_ids[0]):
        assert {c.id for c in store.list(topic_id=topic_id) if c.counter_count} == {x.id, y.id}


@pytest.mark.parametrize("a, why", [("2020 年老苔酵種每 12 小時餵一次。", "time"),
                                    ("如果室溫高於 28 度，老苔酵種每 12 小時餵一次。", "condition")])
def test_another_period_or_condition_is_not_a_contradiction(tmp_path, a, why):
    library, store, _ids, _x, _y = _two(tmp_path, a=a)
    out = contradictions.record_local(library)
    assert out["written"] == 0 and out[why] == 2
    assert all(c.counter_count == 0 for c in store.list())


def test_one_source_never_counters_a_claim_it_supports(tmp_path):
    library, _ids = _library(tmp_path, "老苔酵種每 12 小時餵一次。老苔酵種每 24 小時餵一次。", "無關的文字。")
    store = ClaimStore.for_library(library)
    _claim(store, _ids[0], "老苔酵種每 12 小時餵一次", "老苔酵種每 12 小時餵一次", key="doc-1")
    _claim(store, _ids[0], "老苔酵種每 24 小時餵一次", "老苔酵種每 24 小時餵一次", key="doc-1")
    assert contradictions.record_local(library)["written"] == 0


def test_a_new_counter_disputes_a_confirmed_claim_and_the_owner_decides(tmp_path):
    library, store, _ids, x, _y = _two(tmp_path)
    store.act(x.id, "confirm", x.version)
    contradictions.record_local(library)
    disputed = store.list(review="disputed")
    assert [c.id for c in disputed] == [x.id]
    after = store.act(x.id, "confirm", disputed[0].version)  # the Owner read both sides: the claim holds
    assert after.review == "none" and after.counter_count == 1
    assert [v.event for v in store.get(x.id)[1]] == ["proposed", "confirmed", "reviewed"]


def test_essence_runs_the_local_pass_after_it_writes_claims(tmp_path):
    a, b = "老苔酵種每 12 小時餵一次。", "老苔酵種每 24 小時餵一次。"
    library, ids = _library(tmp_path, a, b)
    reply = json.dumps({"logic": [
        {"text": a.rstrip("。"), "source_ids": [ids[0]], "kind": "stated", "support": [{"source_id": ids[0], "quote": a.rstrip("。")}]},
        {"text": b.rstrip("。"), "source_ids": [ids[1]], "kind": "stated", "support": [{"source_id": ids[1], "quote": b.rstrip("。")}]},
    ], "stances": []}, ensure_ascii=False)
    router = FakeRouter(reply)
    assert essence.respond(_core(library, router), {"topic": library.page(ids[0])["topic"], "language": "zh-TW"})["ok"]
    assert len(router.requests) == 1  # the essence call only; the contradiction pass calls no model
    assert sorted(c.counter_count for c in ClaimStore.for_library(library).list()) == [1, 1]


def _open_pair(tmp_path):
    a, b = "老苔酵種適合放在冰箱保存。", "老苔酵種最好放在室溫保存。"
    library, ids = _library(tmp_path, a, b)
    store = ClaimStore.for_library(library)
    x = _claim(store, ids[0], a.rstrip("。"), a.rstrip("。"))
    _claim(store, ids[1], b.rstrip("。"), b.rstrip("。"))
    assert contradictions.record_local(library)["written"] == 0  # local checks leave this pair open
    return library, store, x.topic_ids[0]


def test_the_model_check_previews_without_sending_and_needs_consent(tmp_path):
    _library, store, topic_id = _open_pair(tmp_path)
    router = FakeRouter(_labels("CONTRADICTED"))
    view = claim_check.preview(store, router, ROUTE, topic_id, "contradictions")
    assert view["ok"] and view["evidence"] == 2 and view["calls"] == 1 and view["tokens_est"] > 0
    with pytest.raises(ClaimError) as err:
        claim_check.run(store, router, ROUTE, {"topic_id": topic_id}, "contradictions")
    assert err.value.code == "consent_required"
    with pytest.raises(ClaimError) as err:
        claim_check.run(store, router, ROUTE, {"topic_id": topic_id, "consent": {**_consent(view), "scope": "x"}},
                        "contradictions")
    assert err.value.code == "consent_mismatch"
    assert router.requests == [] and all(c.counter == [] for c in store.list())


@pytest.mark.parametrize("label, counted", [("CONTRADICTED", 1), ("NEUTRAL", 0)])
def test_a_consented_model_check_writes_each_answer_once(tmp_path, label, counted):
    _library, store, topic_id = _open_pair(tmp_path)
    router = FakeRouter(_labels(label))
    view = claim_check.preview(store, router, ROUTE, topic_id, "contradictions")
    out = claim_check.run(store, router, ROUTE, {"topic_id": topic_id, "consent": _consent(view)}, "contradictions")
    assert out["labelled"] == 2
    for claim in store.list():
        assert claim.counter_count == counted and len(claim.counter) == 1
        assert claim.counter[0].model == "fakeprov/mock-model" and claim.counter[0].model_label == label
    assert claim_check.preview(store, router, ROUTE, topic_id, "contradictions")["error"] == "nothing_to_check"


def test_http_contradiction_check_routes(tmp_path, monkeypatch):
    library, store, topic_id = _open_pair(tmp_path)
    router = FakeRouter(_labels("CONTRADICTED"))
    reorg = SimpleNamespace(router=None, route=lambda: ROUTE)
    core = SimpleNamespace(library=library, router=router, library_reorg=reorg, workspace_id=library.workspace_id)
    httpd, base = _serve(monkeypatch, core)
    try:
        status, body = _get(f"{base}/v1/claims/contradiction-check?topic_id={topic_id}")
        assert status == 200 and body["preview"]["evidence"] == 2 and router.requests == []
        consent = _consent(body["preview"])
        assert _post(f"{base}/v1/claims/contradiction-check", {"topic_id": topic_id, "consent": consent},
                     origin="http://evil.example")[0] == 403
        assert router.requests == []
        status, body = _post(f"{base}/v1/claims/contradiction-check", {"topic_id": topic_id, "consent": consent})
        assert status == 200 and sorted(c["counter_count"] for c in body["claims"]) == [1, 1]
        status, body = _get(f"{base}/v1/claims?scope=library&status=all")
        assert status == 200 and all(c["counter"][0]["ref"]["origin"] == "contradiction" for c in body["claims"])
    finally:
        httpd.shutdown()
