"""LIB-IDEAL-003 round 4: the second verifier's findings, as repository tests. Mock routers only."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from sai.runtime import understand
from sai.runtime import understand_numbers as numbers
from tests.knowledge.test_long_document_understanding import LINE, Router, _long_source


def _mapper(fn):
    """A router whose map answers come from fn(prompt, lines); consolidate and pairs as Router."""
    class R(Router):
        def generate_request(self, request, **kw):
            if request.prompt.startswith(("ITEMS", "PAIRS")):
                return super().generate_request(request, **kw)
            self.calls.append(request.prompt)
            return SimpleNamespace(status="ok", text=json.dumps(fn(request.prompt, LINE.findall(request.prompt))),
                                   provider=kw.get("provider", "mock"))
    return R()


def _claim(cid, text, **kw):
    return {"id": cid, "text": text, "citations": [{"segment_id": cid, "chapter": None}], "label": understand.SUPPORTED,
            "flags": kw.get("flags", []), "conditions": [], "because": kw.get("because", []), "contradicted_by": [],
            "merged": [], "modality": kw.get("modality", "asserted"), "ambiguous": kw.get("ambiguous")}


# -- 1. a because on a concept id -------------------------------------------------------------

def test_a_because_on_a_concept_is_ignored_and_a_rerun_does_not_crash(tmp_path):
    library, _s, sid = _long_source(tmp_path)

    def answer(prompt):
        concept = next(line.split(" | ")[0] for line in prompt.splitlines() if " | concept | " in line)
        claim = next(line.split(" | ")[0] for line in prompt.splitlines() if " | claim | " in line)
        return {"because": [{"claim": concept, "reasons": [claim]}, {"claim": claim, "reasons": [concept]}]}

    for _ in range(2):  # the second run reuses the stored consolidate answer
        result = understand.extract(library, Router(consolidate=answer), sid)
        assert result["ok"] and result["consolidated"]
        assert all(not c["because"] or all(".c" in b for b in c["because"]) for c in result["claims"])
    assert not understand._RUNNING


# -- 2. an answer with neither list --------------------------------------------------------------

@pytest.mark.parametrize("body", [{"result": {"concepts": [], "claims": [{"id": "a1", "text": "x"}]}},
                                  {"answer": "sorry"}, {}])
def test_an_answer_with_no_concepts_or_claims_fails_and_is_asked_again(tmp_path, body):
    library, _s, sid = _long_source(tmp_path)
    router = _mapper(lambda p, lines: body)
    first = understand.extract(library, router, sid)
    assert first["partial"] and first["windows_failed"]
    router.calls.clear()
    understand.extract(library, router, sid)
    assert router.calls  # asked again, never reused


def test_an_explicit_empty_part_is_a_valid_answer(tmp_path):
    library, _s, sid = _long_source(tmp_path)
    result = understand.extract(library, _mapper(lambda p, lines: {"concepts": [], "claims": []}), sid)
    assert result["windows_failed"] == [] and not result["partial"]


# -- 3. numbers in other notations ------------------------------------------------------------------

@pytest.mark.parametrize("text,expected", [
    ("每十二小時", {("hour", "12")}), ("每二十四小時", {("hour", "24")}), ("一百零五年", {("year", "105")}),
    ("兩天", {("day", "2")}), ("半公尺", {("m", "0.5")}), ("twelve hours", {("hour", "12")}),
    ("twenty-four hours", {("hour", "24")}), ("a 12-hour feed", {("hour", "12")}),
    ("12 h", {("hour", "12")}), ("12 hr", {("hour", "12")}), ("5 min", {("minute", "5")}),
    ("5 分鐘", {("minute", "5")}), ("3 天", {("day", "3")}), ("3 days", {("day", "3")}),
    ("30%", {("%", "30")}),  # round 7: ratios and ranges are read as separate numbers (test_understand_round7)
    ("百分之三十", {("%", "30")}), ("1,000 g", {("g", "1000")}), ("1.000 g", {("g", "1")}),
])
def test_quantities_read_every_notation(text, expected):
    assert numbers.quantities(text) == expected


@pytest.mark.parametrize("a,b", [("fed every 12 h", "fed every 24 hours"), ("a 12-hour feed", "a 24-hour feed"),
                                 ("ratio 1:2", "ratio 1:5"), ("12–18 小時", "12–24 小時"), ("每十二小時", "每二十四小時"),
                                 ("every twelve hours", "every twenty-four hours"), ("30%", "百分之四十"),
                                 ("1,000 g", "1.000 g")])
def test_different_numbers_never_agree(a, b):
    assert understand._numbers_agree(a, b) is False


def test_same_numbers_in_other_notations_agree():
    assert understand._numbers_agree("every 12 hours", "每十二小時")
    assert understand._numbers_agree("twelve-hourly", "every 12 h")


def test_a_whole_number_is_never_matched_inside_another():
    assert numbers.missing("Old Moss is fed every 2 hours", "Old Moss is fed every 12 hours at 1:2:2.") == ["2 hour"]
    assert numbers.missing("Old Moss is fed every twelve hours.", "Old Moss is fed every 12 hours at 1:2:2.") == []


@pytest.mark.parametrize("a,b", [("老苔每十二小時餵一次。", "老苔每二十四小時餵一次。"),
                                 ("Old Moss is fed every twelve hours.", "Old Moss is fed every twenty-four hours.")])
def test_claims_with_different_numbers_in_words_never_merge(a, b):
    _k, kept, _c, ok = understand.apply_consolidation(json.dumps({"same": [["w0.c1", "w1.c1"]]}), [],
                                                      [_claim("w0.c1", a), _claim("w1.c1", b)])
    assert ok and len(kept) == 2


def test_a_wrong_number_in_chinese_numerals_is_not_supported(tmp_path):
    library, _s, sid = _long_source(tmp_path)

    def fn(p, lines):
        return {"concepts": [], "claims": [{"id": "a1", "text": "Old Moss 每二十四小時餵一次", "segment_id": s, "quote": t}
                                           for s, t in lines if t.startswith("Old Moss is fed every 12")]}

    claim = next(c for c in understand.extract(library, _mapper(fn), sid)["claims"] if "二十四" in c["text"])
    assert claim["label"] == understand.INSUFFICIENT and "24 hour" in claim["citations"][0]["reason"]


@pytest.mark.parametrize("d12,d24", [("每十二小時餵一次的酵種", "每二十四小時餵一次的酵種"),
                                     ("A starter fed every 12 h.", "A starter fed every 24 hours."),
                                     ("A starter fed twelve-hourly.", "A starter fed every twenty-four hours.")])
def test_a_concept_merge_keeps_both_definitions(tmp_path, d12, d24):
    library, _s, sid = _long_source(tmp_path)

    def fn(p, lines):
        out = []
        for s, t in lines:
            if t.startswith("Old Moss is fed every 12"):
                out.append({"name": "Old Moss", "definition": d12, "segment_id": s, "quote": t})
            if t.startswith("Old Moss is fed every 24"):
                out.append({"name": "Old Moss", "definition": d24, "segment_id": s, "quote": t})
        return {"concepts": out, "claims": []}

    result = understand.extract(library, _mapper(fn), sid)
    shown = json.dumps([c.get("definition") or c.get("text") for c in result["concepts"] + result["claims"]],
                       ensure_ascii=False)
    assert d12 in shown and d24 in shown


# -- 4. a failed run does not hide a good one -------------------------------------------------------

def test_a_failed_run_does_not_hide_the_last_good_result(tmp_path):
    library, _s, sid = _long_source(tmp_path)
    good = understand.extract(library, Router(), sid)

    class Down(Router):
        def generate_request(self, request, **kw):
            raise TimeoutError("down")

    failed = understand.extract(library, Down(), sid, force=True)
    shown = understand.saved(library, sid)
    assert shown["at"] == good["at"] and shown["claims"]
    assert shown["newer_failed"] == {"at": failed["at"], "error": "windows_failed"}
    rows = [json.loads(line) for line in understand.store_file(library).read_text(encoding="utf-8").splitlines()]
    assert sum(1 for r in rows if r["type"] == "result") == 2  # the failed run stays as a record
    understand.extract(library, Router(), sid, force=True)
    assert understand.saved(library, sid)["newer_failed"] is None


# -- 5. a merge keeps the absorbed claim's reasons and marks -------------------------------------

def test_a_merge_keeps_because_modality_and_ambiguity():
    claims = [_claim("w0.c1", "Same claim."),
              _claim("w1.c1", "Same claim.", because=["w2.c1"], flags=["hedged", "ambiguous"], modality="hedged",
                     ambiguous="two readings"),
              _claim("w2.c1", "A reason.")]
    claims[0]["ambiguous"] = "unclear subject"
    _k, kept, _c, _ok = understand.apply_consolidation(json.dumps({"same": [["w0.c1", "w1.c1"]]}), [], claims)
    merged = kept[0]
    assert merged["because"] == ["w2.c1"] and set(merged["flags"]) >= {"hedged", "ambiguous"}
    assert merged["modalities"] == ["asserted", "hedged"]
    assert merged["ambiguous"] == "unclear subject | two readings"


# -- 6. thinking off when the route names no model -----------------------------------------------

def test_thinking_off_resolves_the_model_the_router_will_use():
    router = SimpleNamespace(providers={"qwen": SimpleNamespace(model="qwen3.8-max"),
                                        "other": SimpleNamespace(model="qwen-plus")})
    assert understand.thinking_off("qwen", None, router)
    assert not understand.thinking_off("qwen", None, SimpleNamespace(providers={"qwen": SimpleNamespace(model="qwen-max")}))
    assert understand.thinking_off("qwen", None, None)  # unknown model on Qwen: send thinking off
    assert not understand.thinking_off("other", None, router)


def test_a_run_with_no_model_records_the_model_used(tmp_path):
    library, _s, sid = _long_source(tmp_path)

    class QwenRouter(Router):
        providers = {"qwen": SimpleNamespace(model="qwen3.5-plus-2026-02-15")}

        def generate_request(self, request, **kw):
            self.extra = (request.metadata or {}).get("extra_body")
            return super().generate_request(request, **kw)

    router = QwenRouter()
    result = understand.extract(library, router, sid, provider="qwen")
    assert result["used_model"] == "qwen3.5-plus-2026-02-15" and result["thinking_off"]
    assert router.extra == {"enable_thinking": False}


# -- 7. JSON is read from the first { -----------------------------------------------------------------

def test_json_is_read_from_the_first_brace_only():
    assert understand._json('Sure: {"pairs": []} and also {"pairs": [1]}') == {"pairs": []}
    assert understand._json('{"pairs": [] trailing') is None
    assert understand._json("no json here") is None


# -- the run guard is released on every path ------------------------------------------------------------

def test_the_guard_is_released_after_an_error(tmp_path, monkeypatch):
    library, _s, sid = _long_source(tmp_path)
    real = understand._append
    monkeypatch.setattr(understand, "_append", lambda *_a: (_ for _ in ()).throw(OSError("full")))
    with pytest.raises(OSError):
        understand.extract(library, Router(), sid)
    monkeypatch.setattr(understand, "_append", real)
    assert not understand._RUNNING and understand.extract(library, Router(), sid)["ok"]
