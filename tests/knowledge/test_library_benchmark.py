"""LIB-IDEAL-001: the Library benchmark's test set, scoring rules and harness (mock provider, offline)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import library_benchmark as bench  # noqa: E402


@pytest.fixture(scope="module")
def data():
    return bench.load()


def test_the_test_set_is_sound(data):
    corpus, questions = data
    assert bench.self_check(corpus, questions) == []
    kinds = {q["kind"] for q in questions}
    assert {"recall", "synthesis", "conflict", "cross_language", "duplicate", "abstain"} <= kinds


def _doc_of(corpus):
    return {f"src.{d['id']}": d["id"] for d in corpus["docs"]}


def _texts(corpus):
    by_id = {d["id"]: d for d in corpus["docs"]}
    return {d["id"]: bench.doc_text(d, by_id) for d in corpus["docs"]}


def _cite(doc, snippet, key="k1"):
    return {"source_id": f"src.{doc}", "snippet": snippet, "independence_key": key}


def test_citation_rules(data):
    corpus, questions = data
    q = {x["id"]: x for x in questions}
    kw = {"doc_of": _doc_of(corpus), "texts": _texts(corpus), "corpus": corpus}

    good = bench.score_answer(q["Q02"], "It uses 78% hydration [1].", [_cite("D003", "uses 78% hydration")], **kw)
    assert good["correct"] and good["errors"] == [] and good["evidence_shown"] == 1

    # CIT-1 a source outside the library, CIT-2 a passage the source does not contain.
    bad = bench.score_answer(q["Q02"], "78%", [_cite("D999", "x"), _cite("D003", "made-up words")], **kw)
    assert bad["fabricated"] == 1 and bad["missing_passage"] == 1

    # CIT-3 an unrelated source; the copy D091 covers itself and D003.
    off = bench.score_answer(q["Q02"], "78%", [_cite("D091", "uses 78% hydration"), _cite("D013", "紅曦七號")], **kw)
    assert off["support_found"] == 2 and any(e.startswith("CIT-3") for e in off["errors"])

    # CIT-5 one origin under two independence keys counts as two witnesses.
    twice = bench.score_answer(q["Q02"], "78%", [_cite("D003", "78%", "a"), _cite("D091", "78%", "b")], **kw)
    assert twice["duplicate_as_independent"] == 1
    once = bench.score_answer(q["Q02"], "78%", [_cite("D003", "78%", "a"), _cite("D091", "78%", "a")], **kw)
    assert once["duplicate_as_independent"] == 0

    # CIT-6 not in the library: say so. A citation is only counted; a fabricated one still makes it wrong.
    assert bench.score_answer(q["Q35"], "你的資料裡沒有提到第一任港務長。", [], **kw)["correct"]
    assert bench.score_answer(q["Q36"], "I don’t find anything in your library about it.", [], **kw)["correct"]
    looked = bench.score_answer(q["Q35"], "這份記事沒有提到第一任港務長。", [_cite("D081", "1887")], **kw)
    assert looked["correct"] and looked["abstain_cited"] == 1 and looked["errors"] == []
    assert not bench.score_answer(q["Q35"], "沒有提到。", [_cite("D999", "x")], **kw)["correct"]
    wrong = bench.score_answer(q["Q35"], "第一任港務長是陳先生。", [_cite("D081", "1887")], **kw)
    assert not wrong["correct"] and wrong["errors"][0] == "CIT-6 does not say the library has no answer"
    assert wrong["abstain_cited"] == 0  # only a correct abstention counts its citations
    # A marker does not excuse a fact the library lacks; "是誰" is the question, not a claim.
    assert not bench.score_answer(q["Q35"], "第一任港務長是陳先生，雖然並未正式任命。", [], **kw)["correct"]
    assert bench.score_answer(q["Q35"], "第一任港務長是誰，我目前沒有找到記載。", [], **kw)["correct"]
    q39 = ("我翻過了你 Workspace 中跟 Ondine Labs 有關的資料 [1][2]。裡面完全沒有 Ondine Labs 一整年的營收數據。"
           "所以我目前無法回答這個問題。")  # the post-002 run's answer, shortened
    assert bench.score_answer(q["Q39"], q39, [], **kw)["correct"]
    assert not bench.score_answer(q["Q39"], "沒有寫到，不過營收約 120 萬。", [], **kw)["correct"]
    # Q32: a hedge between two counts is wrong.
    assert not bench.score_answer(q["Q32"], "最穩妥的估計是 2 或 3 個獨立來源 [1]。", [_cite("D003", "78%")], **kw)["correct"]
    assert bench.score_answer(q["Q32"], "Two independent sources [1][2].", [_cite("D003", "78%")], **kw)["correct"]


def test_base_guard_refuses_the_owner_ports():
    for url in ("http://127.0.0.1:8787", "http://localhost:8787/v1", "http://[::1]:5173", "http://app.localhost:5173",
                "http://127.0.0.2:8787"):
        with pytest.raises(SystemExit):
            bench.guard_base(url)
    for url in ("http://127.0.0.1:8797", "http://localhost", "https://localhost"):
        bench.guard_base(url)


def test_every_document_that_answers_a_question_is_support(data):
    import library_benchmark_support as audit

    assert audit.candidates(*data) == {}


def test_pairwise_ignores_names():
    gold = {"a": "x", "b": "x", "c": "y"}
    assert bench.pairwise({"a": "烘焙", "b": "烘焙", "c": "園藝"}, gold)["f1"] == 1.0
    assert bench.pairwise({"a": "1", "b": "2", "c": "2"}, gold)["f1"] == 0.0


def test_harness_runs_a_slice_on_the_mock_provider(data, tmp_path):
    from tests.test_audit_corr_001 import _serve

    corpus, questions = data
    keep = {"D001", "D002", "D003", "D009", "D013", "D089", "D091", "D099"}
    docs = [d for d in corpus["docs"] if d["id"] in keep]
    small = {**corpus, "docs": docs,
             **{g: [r for r in corpus[g] if set(r["docs"]) <= keep] for g in ("duplicates", "conflicts", "same_origin")}}
    httpd, _core, base = _serve(tmp_path)
    try:
        b = bench.Bench(bench.Runtime(base, timeout=120), small, [questions[1], questions[34]], ["mock"], log=lambda *_: None)
        result = b.run(prepare=False)
    finally:
        httpd.shutdown()
    assert all(s["error"] is None for s in result["stages"].values()), result["stages"]
    assert result["activate"]["sources"] == 7  # the scan has no text layer
    assert [u["doc"] for u in result["triage"]["unreadable"]] == ["D089"]
    assert result["classify"]["shelved"] == 7
    assert result["duplicates"]["pairs"] == [{"docs": ["D003", "D091"], "kind": "exact", "detected": True,
                                              "same_independence_key": True}]
    assert len(result["answers"]["mock"]["rows"]) == 2
    text = bench.report(result, {"date": "2026-10-29", "commit": "test", "runtime": "mock"})
    assert "### 問答逐題（mock）" in text and "| Q02 |" in text


def test_a_slice_measures_only_the_chosen_phases(data, tmp_path):
    from tests.test_audit_corr_001 import _serve

    corpus, questions = data
    keep = {d["id"] for d in corpus["docs"][:10]}
    small = {**corpus, "docs": corpus["docs"][:10],
             **{g: [r for r in corpus[g] if set(r["docs"]) <= keep] for g in ("duplicates", "conflicts", "same_origin")}}
    httpd, _core, base = _serve(tmp_path)
    try:
        b = bench.Bench(bench.Runtime(base, timeout=120), small, questions[:5], ["mock"], log=lambda *_: None)
        result = b.run(prepare=False, phases={"answers"})
    finally:
        httpd.shutdown()
    assert list(result["stages"]) == ["import", "activate", "answers"]
    assert "classify" not in result and len(result["answers"]["mock"]["rows"]) == 5
    text = bench.report(result, {"date": "2026-10-30", "commit": "test", "runtime": "mock"})
    assert "這次只量：answers" in text and "| Q05 |" in text
