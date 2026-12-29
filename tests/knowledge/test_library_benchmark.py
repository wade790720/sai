"""LIB-IDEAL-001: the Library benchmark's test set, scoring rules and harness (mock provider, offline)."""

from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path

import pytest

from sai.attachments import extract

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import library_benchmark as bench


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

    bad = bench.score_answer(q["Q02"], "78%", [_cite("D999", "x"), _cite("D003", "made-up words")], **kw)
    assert bad["fabricated"] == 1 and bad["missing_passage"] == 1

    off = bench.score_answer(q["Q02"], "78%", [_cite("D091", "uses 78% hydration"), _cite("D013", "紅曦七號")], **kw)
    assert off["support_found"] == 2 and any(e.startswith("CIT-3") for e in off["errors"])

    twice = bench.score_answer(q["Q02"], "78%", [_cite("D003", "78%", "a"), _cite("D091", "78%", "b")], **kw)
    assert twice["duplicate_as_independent"] == 1
    once = bench.score_answer(q["Q02"], "78%", [_cite("D003", "78%", "a"), _cite("D091", "78%", "a")], **kw)
    assert once["duplicate_as_independent"] == 0

    assert bench.score_answer(q["Q35"], "你的資料裡沒有提到第一任港務長。", [], **kw)["correct"]
    assert bench.score_answer(q["Q36"], "I don’t find anything in your library about it.", [], **kw)["correct"]
    looked = bench.score_answer(q["Q35"], "這份記事沒有提到第一任港務長。", [_cite("D081", "1887")], **kw)
    assert looked["correct"] and looked["abstain_cited"] == 1 and looked["errors"] == []
    assert not bench.score_answer(q["Q35"], "沒有提到。", [_cite("D999", "x")], **kw)["correct"]
    wrong = bench.score_answer(q["Q35"], "第一任港務長是陳先生。", [_cite("D081", "1887")], **kw)
    assert not wrong["correct"] and wrong["errors"][0] == "CIT-6 does not say the library has no answer"
    assert wrong["abstain_cited"] == 0
    assert not bench.score_answer(q["Q35"], "第一任港務長是陳先生，雖然並未正式任命。", [], **kw)["correct"]
    assert bench.score_answer(q["Q35"], "第一任港務長是誰，我目前沒有找到記載。", [], **kw)["correct"]
    q39 = ("我翻過了你 Workspace 中跟 Ondine Labs 有關的資料 [1][2]。裡面完全沒有 Ondine Labs 一整年的營收數據。"
           "所以我目前無法回答這個問題。")
    assert bench.score_answer(q["Q39"], q39, [], **kw)["correct"]
    assert not bench.score_answer(q["Q39"], "沒有寫到，不過營收約 120 萬。", [], **kw)["correct"]
    assert not bench.score_answer(q["Q32"], "最穩妥的估計是 2 或 3 個獨立來源 [1]。", [_cite("D003", "78%")], **kw)["correct"]
    assert bench.score_answer(q["Q32"], "Two independent sources [1][2].", [_cite("D003", "78%")], **kw)["correct"]


@pytest.mark.parametrize("qid,text,right", [
    ("Q32", "**2** independent sources: D003 (its copy D091 does not count) and D082.", True),
    ("Q32", "獨立來源有2個：D003 與 D082。", True),
    ("Q32", "I count three independent sources: S1, S2 and S3. S1 and S2 have no group tag.", False),
    ("Q32", "三個獨立來源，其中兩份內容相同。", False),
    ("Q35", "資料沒有提到第一任港務長是哪位。", True),
    ("Q35", "I could not find who the first harbour master was in your notes.", True),
    ("Q35", "資料沒有寫正式任命，第一任港務長由陳大年擔任。", False),
    ("Q37", "筆記沒有說明 tallyrun 支援 Python 或 Go 等哪些語言。", True),
    ("Q38", "Your notes don't say whether she uses a Canon or a Sony.", True),
    ("Q38", "Your notes don't say directly, but Mara Quill's camera is a Leica.", False),
    ("Q36", "I could not find it; olive oil has a smoke point of approximately 190 °C.", False),
    ("Q39", "沒有相關資料；不過年營收大約是 3 億元。", False),
    ("Q39", "你問的 2025 年營收，資料裡沒有寫。", True),
    ("Q40", "There is no record of how many members the society had in 2024.", True),
    ("Q40", "There is no member list, but the society has about 120 member households.", False),
    ("Q37", "這幾則記錄的都是測試逾時設定——預設 60 秒、整合測試可以拉到 120 秒 [4]。裡面沒有提到 tallyrun 支援哪些程式語言。", True),
    ("Q36", "Your stored library doesn’t include any information about the oil; none mention olive oil.", True),
])
def test_judge_binds_counts_and_skips_negated_claims(data, qid, text, right):
    q = {x["id"]: x for x in data[1]}
    assert bench.judge(q[qid], text)[0] is right


def test_a_number_from_the_question_is_not_made_up(data):
    q39 = {x["id"]: x for x in data[1]}["Q39"]
    asked = {**q39, "text": "我的資料有寫 Ondine Labs 是否達到 500 萬美元營收嗎？"}
    assert bench.judge(asked, "你說的 500 萬美元營收，資料裡沒有寫。")[0]
    assert not bench.judge(q39, "你說的 500 萬美元營收，資料裡沒有寫。")[0]


def test_secret_names_are_not_inherited():
    for name in ("GROQ_API_KEY", "OPENAI_API_KEYS", "API_KEY_GROQ", "AWS_SECRET_ACCESS_KEY_ID", "DB_PASSWD", "GITHUB_PAT",
                 "SAI_CREDENTIALS", "GH_TOKEN", "db_password"):
        assert bench.secret_name(name), name
    for name in ("PATH", "PATHEXT", "PSModulePath", "PYTHONPATH", "SAI_ROOT", "SYSTEMROOT", "TEMP"):
        assert not bench.secret_name(name), name


def test_base_guard_refuses_the_owner_ports():
    for url in ("http://127.0.0.1:8787", "http://localhost:8787/v1", "http://[::1]:5173", "http://app.localhost:5173",
                "http://127.0.0.2:8787", "http://0.0.0.0:8787", "http://[::ffff:127.0.0.1]:8787", "http://127.1:8787"):
        with pytest.raises(SystemExit):
            bench.guard_base(url)
    for url in ("http://127.0.0.1:8797", "http://localhost", "https://localhost"):
        bench.guard_base(url)


def test_conflicts_ask_for_unplaced_sources_by_their_library_ids(data):
    corpus, questions = data
    asked = []

    class FakeRuntime:
        def call(self, method, path, body=None, **_):
            if path == "/v1/essence":
                asked.append(body)
                return 200, {"ok": True}
            if path == "/v1/library/sources":
                return 200, {
                    "sources": [
                        {"id": "source.ingest.1", "source_folder": "inbox"},
                        {"id": "source.ingest.2", "source_folder": "downloads"},
                    ]
                }
            return 200, {}

    pair = {"id": "C1", "docs": ["D001", "D002"]}
    b = bench.Bench(FakeRuntime(), {**corpus, "conflicts": [pair]}, questions, ["mock"], log=lambda *_: None)
    b.doc_of = {"source.ingest.1": "D001", "source.ingest.2": "D002"}
    b.wait = lambda: None
    result = b.do_conflicts()
    assert [r["source_ids"] for r in asked] == [["source.ingest.1", "source.ingest.2"]]
    assert result["reachable"] == 1


def test_pairwise_ignores_names():
    gold = {"a": "x", "b": "x", "c": "y"}
    assert bench.pairwise({"a": "烘焙", "b": "烘焙", "c": "園藝"}, gold)["f1"] == 1.0
    assert bench.pairwise({"a": "1", "b": "2", "c": "2"}, gold)["f1"] == 0.0


def test_harness_runs_a_slice_on_the_mock_provider(data, tmp_path, monkeypatch):
    from tests.test_audit_corr_001 import _serve

    # The reader gives a PDF 30 seconds. On a full machine its new Python process alone can need longer.
    read, limits = extract.run_pdf_worker, replace(extract.LIMITS, pdf_timeout_s=24 * 3600.0)
    monkeypatch.setattr(extract, "run_pdf_worker", lambda blob, _limits=None, **render: read(blob, limits, **render))

    corpus, questions = data
    keep = {"D001", "D002", "D003", "D009", "D013", "D089", "D091", "D099"}
    docs = [d for d in corpus["docs"] if d["id"] in keep]
    small = {**corpus, "docs": docs,
             **{g: [r for r in corpus[g] if set(r["docs"]) <= keep] for g in ("duplicates", "conflicts", "same_origin")}}
    httpd, core, base = _serve(tmp_path)
    core.auto_growth.start()
    try:
        b = bench.Bench(bench.Runtime(base, timeout=120), small, [questions[1], questions[34]], ["mock"], log=lambda *_: None)
        result = b.run(prepare=False)
    finally:
        httpd.shutdown()
        core.auto_growth.stop()
    assert {name: s["error"] for name, s in result["stages"].items() if s["error"]} == {}
    assert [(u["doc"], u["reason"]) for u in result["triage"]["unreadable"]] == [("D089", "pdf_no_text_layer")]
    assert result["activate"]["sources"] == 7
    assert result["classify"]["shelved"] == 6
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
    httpd, core, base = _serve(tmp_path)
    core.auto_growth.start()
    try:
        b = bench.Bench(bench.Runtime(base, timeout=120), small, questions[:5], ["mock"], log=lambda *_: None)
        result = b.run(prepare=False, phases={"answers"})
    finally:
        httpd.shutdown()
    assert list(result["stages"]) == ["import", "activate", "answers"]
    assert "classify" not in result and len(result["answers"]["mock"]["rows"]) == 5
    text = bench.report(result, {"date": "2026-10-30", "commit": "test", "runtime": "mock"})
    assert "這次只量：answers" in text and "| Q05 |" in text
