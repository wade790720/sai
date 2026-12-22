from __future__ import annotations

import json
import random
from types import SimpleNamespace

import pytest

from sai.knowledge import claim_check, contradictions
from sai.knowledge.claims import ClaimError, ClaimStore, EvidenceRef
from sai.runtime import essence, support
from tests.knowledge.test_claim_store_library import _get, _post, _serve, regions
from tests.knowledge.test_claim_support_check import ROUTE, _consent, _labels
from tests.knowledge.test_library_reorg import FakeRouter, _core, _html, _setup

QUOTE_CHECK = {"label": "SUPPORTED", "basis": "test"}


def _library(tmp_path, a: str, b: str, c: str = "煙燻鮭魚要冷藏 12 小時再切片。"):
    library, _s, ids, _v = _setup(tmp_path, {"drop/a.html": _html("a", a), "drop/b.html": _html("b", b),
                                             "drop/c.html": _html("c", c)})
    (rid,) = regions(library, "發酵")
    for sid in ids.values():
        library.move_to_region(sid, rid)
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
    assert contradictions.record_local(library) == {"written": 2, "time": 0, "condition": 0, "wording": 0}
    got = {c.id: c for c in store.list()}
    for claim, other in ((got[x.id], ids[1]), (got[y.id], ids[0])):
        assert claim.counter_count == 1 and claim.status == "candidate"
        counter = claim.counter[0]
        assert (counter.ref.source_id, counter.ref.origin, counter.counted) == (other, "contradiction", "counter")
        assert counter.quote_check["basis"] == "quote_in_source" and counter.support_label == "CONTRADICTED"
        assert claim.support_count == 0 and claim.quote_only_count == 1
    assert all(c.counter == [] for c in store.list() if c.id not in (x.id, y.id))
    lines = store.file.read_text(encoding="utf-8").splitlines()
    assert contradictions.record_local(library)["written"] == 0
    assert store.file.read_text(encoding="utf-8").splitlines() == lines


def test_sources_in_two_regions_are_compared_and_each_region_shows_the_claim(tmp_path):
    a, b = "老苔酵種每 12 小時餵一次。", "老苔酵種每 24 小時餵一次。"
    library, _s, got, _v = _setup(tmp_path, {"in/酸種/a.html": _html("a", a), "in/發酵/b.html": _html("b", b)})
    ids = [got["酸種/a.html"], got["發酵/b.html"]]
    ra, rb = regions(library, "酸種", "發酵")
    library.move_to_region(ids[0], ra)
    library.move_to_region(ids[1], rb)
    store = ClaimStore.for_library(library)
    x = _claim(store, ids[0], a.rstrip("。"), a.rstrip("。"))
    y = _claim(store, ids[1], b.rstrip("。"), b.rstrip("。"))
    assert (x.region_ids, y.region_ids) == ([ra], [rb])
    assert contradictions.record_local(library)["written"] == 2
    for region_id in (ra, rb):
        assert {c.id for c in store.list(region_id=region_id) if c.counter_count} == {x.id, y.id}


@pytest.mark.parametrize("a, why", [("2020 年老苔酵種每 12 小時餵一次。", "time"),
                                    ("如果室溫高於 28 度，老苔酵種每 12 小時餵一次。", "condition")])
def test_another_period_or_condition_is_not_a_contradiction(tmp_path, a, why):
    library, store, _ids, _x, _y = _two(tmp_path, a=a)
    out = contradictions.record_local(library)
    assert out["written"] == 0 and out[why] == 2
    assert all(c.counter_count == 0 for c in store.list())


@pytest.mark.parametrize("a, b", [("這套方法適合小團隊。", "這套方法不適合大團隊。"),
                                  ("老苔酵種在冬天每 12 小時餵一次。", "老苔酵種在夏天每 24 小時餵一次。"),
                                  ("跑步每週 3 次可以改善心肺。", "每週 5 次。")])
def test_wordings_that_differ_beyond_a_number_or_a_negation_are_not_written(tmp_path, a, b):
    library, store, _ids, _x, _y = _two(tmp_path, a=a, b=b)
    assert contradictions.record_local(library)["written"] == 0
    assert all(c.counter == [] for c in store.list())


@pytest.mark.parametrize("a, b", [("冬天", "夏天"), ("早上", "晚上"), ("on weekdays", "on weekends"), ("週一", "週末")])
def test_another_season_part_of_day_or_weekday_is_another_period(a, b):
    assert contradictions.differs(f"老苔酵種 {a} 要餵", f"老苔酵種 {b} 要餵") == "time"
    assert contradictions.differs(f"老苔酵種 {a} 要餵", f"老苔酵種 {a} 要餵") is None


def test_the_local_pass_reads_once_and_writes_one_op_for_every_hit(tmp_path, monkeypatch):
    texts = ("老苔酵種每 12 小時餵一次。", "老苔酵種每 24 小時餵一次。", "老苔酵種每 36 小時餵一次。")

    def build(root):
        library, ids = _library(root, *texts)
        store = ClaimStore.for_library(library)
        for sid, t in zip(ids, texts):
            _claim(store, sid, t.rstrip("。"), t.rstrip("。"))
        return library, store

    def counters(store):
        return sorted((c.text, e.ref.quote, e.support_label)
                      for c in store.list() for e in c.counter)

    library, store = build(tmp_path / "one")
    before = len(store.file.read_text(encoding="utf-8").splitlines())
    loads = []
    real = ClaimStore._load
    monkeypatch.setattr(ClaimStore, "_load", lambda self: loads.append(1) or real(self))
    assert contradictions.record_local(library)["written"] == 6
    assert len(loads) == 2
    assert len(store.file.read_text(encoding="utf-8").splitlines()) == before + 1
    monkeypatch.setattr(ClaimStore, "_load", real)

    ref_library, ref_store = build(tmp_path / "each")
    for _near, a, _b, ev in contradictions._pairs(ref_store.list()):
        contradictions._add(ref_store, ref_library, a.id, ev)
    assert counters(store) == counters(ref_store) and len(counters(store)) == 6


def test_a_batch_counts_only_rows_it_writes(tmp_path):
    library, store, ids, x, y = _two(tmp_path)
    ref = EvidenceRef(source_id=ids[1], quote="老苔酵種每 24 小時餵一次", independence_key=ids[1], origin="contradiction")
    check = {"label": "SUPPORTED", "basis": "quote_in_source"}
    assert len(store.add_evidence_many([(x.id, "counter", ref, check), (x.id, "counter", ref, check)])) == 1
    assert store.add_evidence_many([(x.id, "counter", ref, check)]) == []
    assert store.verify()["ok"]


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
    after = store.act(x.id, "confirm", disputed[0].version)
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
    assert essence.respond(_core(library, router), {"region_id": library.page(ids[0])["primary_region"]["id"], "language": "zh-TW"})["ok"]
    assert len(router.requests) == 1
    assert sorted(c.counter_count for c in ClaimStore.for_library(library).list()) == [1, 1]


def _open_pair(tmp_path):
    a, b = "老苔酵種適合放在冰箱保存。", "老苔酵種最好放在室溫保存。"
    library, ids = _library(tmp_path, a, b)
    store = ClaimStore.for_library(library)
    x = _claim(store, ids[0], a.rstrip("。"), a.rstrip("。"))
    _claim(store, ids[1], b.rstrip("。"), b.rstrip("。"))
    assert contradictions.record_local(library)["written"] == 0
    return library, store, x.region_ids[0]


def test_the_per_call_cap_does_not_cut_the_pairs_to_ask(tmp_path, monkeypatch):
    _library, store, region_id = _open_pair(tmp_path)
    monkeypatch.setattr(support, "MAX_MODEL_CLAIMS", 1)
    monkeypatch.setattr(claim_check, "BATCH", 1)
    assert len(contradictions.to_ask(store, region_id)) == 2
    view = claim_check.preview(store, FakeRouter(_labels("NEUTRAL")), ROUTE, region_id, "contradictions")
    assert (view["evidence"], view["calls"]) == (2, 2)


def test_the_model_check_previews_without_sending_and_needs_consent(tmp_path):
    _library, store, region_id = _open_pair(tmp_path)
    router = FakeRouter(_labels("CONTRADICTED"))
    view = claim_check.preview(store, router, ROUTE, region_id, "contradictions")
    assert view["ok"] and view["evidence"] == 2 and view["calls"] == 1 and view["tokens_est"] > 0
    with pytest.raises(ClaimError) as err:
        claim_check.run(store, router, ROUTE, {"region_id": region_id}, "contradictions")
    assert err.value.code == "consent_required"
    with pytest.raises(ClaimError) as err:
        claim_check.run(store, router, ROUTE, {"region_id": region_id, "consent": {**_consent(view), "scope": "x"}},
                        "contradictions")
    assert err.value.code == "consent_mismatch"
    assert router.requests == [] and all(c.counter == [] for c in store.list())


def test_pairs_about_another_period_are_never_sent_to_a_model(tmp_path):
    a, b = "老苔酵種在冬天適合放在冰箱保存。", "老苔酵種在夏天最好放在室溫保存。"
    library, ids = _library(tmp_path, a, b)
    store = ClaimStore.for_library(library)
    x = _claim(store, ids[0], a.rstrip("。"), a.rstrip("。"))
    _claim(store, ids[1], b.rstrip("。"), b.rstrip("。"))
    assert contradictions.to_ask(store, x.region_ids[0]) == []
    assert claim_check.preview(store, FakeRouter(_labels("CONTRADICTED")), ROUTE, x.region_ids[0],
                               "contradictions")["error"] == "nothing_to_check"


def test_a_correction_after_the_preview_breaks_the_consent(tmp_path):
    _library, store, region_id = _open_pair(tmp_path)
    x = next(c for c in store.list() if "冰箱" in c.text)
    router = FakeRouter(_labels("CONTRADICTED"))
    view = claim_check.preview(store, router, ROUTE, region_id, "contradictions")
    before = {r["pair"][1].id: r["id"] for r in contradictions.to_ask(store, region_id) if r["pair"][0] == x.id}
    store.act(x.id, "correct", x.version, "老苔酵種適合放在冰箱裡保存")
    after = {r["pair"][1].id: r["id"] for r in contradictions.to_ask(store, region_id) if r["pair"][0] == x.id}
    assert before.keys() == after.keys() and set(before.values()).isdisjoint(after.values())
    with pytest.raises(ClaimError) as err:
        claim_check.run(store, router, ROUTE, {"region_id": region_id, "consent": _consent(view)}, "contradictions")
    assert (err.value.code, err.value.extra["reason"]) == ("consent_mismatch", "scope_changed")
    assert router.requests == []


@pytest.mark.parametrize("label, counted", [("CONTRADICTED", 1), ("NEUTRAL", 0)])
def test_a_consented_model_check_writes_each_answer_once(tmp_path, label, counted):
    _library, store, region_id = _open_pair(tmp_path)
    router = FakeRouter(_labels(label))
    view = claim_check.preview(store, router, ROUTE, region_id, "contradictions")
    out = claim_check.run(store, router, ROUTE, {"region_id": region_id, "consent": _consent(view)}, "contradictions")
    assert out["labelled"] == 2
    for claim in store.list():
        assert claim.counter_count == counted and len(claim.counter) == 1
        assert claim.counter[0].model == "fakeprov/mock-model" and claim.counter[0].model_label == label
    assert claim_check.preview(store, router, ROUTE, region_id, "contradictions")["error"] == "nothing_to_check"


def test_http_contradiction_check_routes(tmp_path, monkeypatch):
    library, store, region_id = _open_pair(tmp_path)
    router = FakeRouter(_labels("CONTRADICTED"))
    reorg = SimpleNamespace(router=None, route=lambda: ROUTE)
    core = SimpleNamespace(library=library, router=router, library_reorg=reorg, workspace_id=library.workspace_id)
    httpd, base = _serve(monkeypatch, core)
    try:
        status, body = _get(f"{base}/v1/claims/contradiction-check?region_id={region_id}")
        assert status == 200 and body["preview"]["evidence"] == 2 and router.requests == []
        consent = _consent(body["preview"])
        assert _post(f"{base}/v1/claims/contradiction-check", {"region_id": region_id, "consent": consent},
                     origin="http://evil.example")[0] == 403
        assert router.requests == []
        status, body = _post(f"{base}/v1/claims/contradiction-check", {"region_id": region_id, "consent": consent})
        assert status == 200 and sorted(c["counter_count"] for c in body["claims"]) == [1, 1]
        status, body = _get(f"{base}/v1/claims?scope=library&status=all")
        assert status == 200 and all(c["counter"][0]["ref"]["origin"] == "contradiction" for c in body["claims"])
    finally:
        httpd.shutdown()


def test_the_pair_search_finds_what_comparing_every_two_claims_finds():
    words = ["starter", "water", "flour", "oven", "price", "margin", "酵種餵養", "冷藏時間", "定價策略"]
    rng = random.Random(7)

    def evidence(n: int, k: int) -> SimpleNamespace:
        ref = SimpleNamespace(
            source_id=f"s{n}", segment_id=None, quote=f"quote {n} {k}", independence_key=f"k{rng.randrange(9)}"
        )
        return SimpleNamespace(
            ref=ref, current=rng.random() < 0.9, quote_check={"label": "SUPPORTED" if rng.random() < 0.8 else "FAILED"}
        )

    claims = [
        SimpleNamespace(
            id=f"c{n}",
            text=" ".join(rng.sample(words, rng.randrange(1, 6))) if n else "",
            support=[evidence(n, k) for k in range(2)],
            counter=[],
            region_ids=rng.sample(["r1", "r2"], n % 3),
        )
        for n in range(40)
    ]
    claims[5].counter = [claims[6].support[0]]

    def every_two(region_id: str | None) -> list[tuple]:
        out = []
        for a in claims:
            for b in claims:
                wa, wb = support._content(a.text), support._content(b.text)
                shared = len(wa & wb)
                if (
                    a is b
                    or shared < contradictions.MIN_SHARED
                    or shared / min(len(wa), len(wb)) < contradictions.ASK
                    or (region_id and region_id not in [*a.region_ids, *b.region_ids])
                ):
                    continue
                own = {e.ref.independence_key for e in a.support}
                out += [
                    (shared / min(len(wa), len(wb)), a.id, b.id, ev.ref.quote)
                    for ev in b.support
                    if ev.current
                    and ev.quote_check["label"] == "SUPPORTED"
                    and ev.ref.independence_key not in own
                    and ev not in a.counter
                ]
        return sorted(out, key=lambda row: -row[0])

    for region_id in (None, "r1"):
        got = [(near, a.id, b.id, ev.ref.quote) for near, a, b, ev in contradictions._pairs(claims, region_id)]
        assert got == every_two(region_id) and len(got) > 20
