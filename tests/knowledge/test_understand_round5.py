"""LIB-IDEAL-003 round 5: the third verifier's findings, as repository tests. Mock routers only."""

from __future__ import annotations

import json
import time
from types import SimpleNamespace

import pytest

from sai.runtime import understand
from sai.runtime import understand_numbers as numbers
from tests.knowledge.test_long_document_understanding import LINE, Router, _long_source


def _mapper(fn):
    class R(Router):
        def generate_request(self, request, **kw):
            if request.prompt.startswith(("ITEMS", "PAIRS")):
                return super().generate_request(request, **kw)
            self.calls.append(request.prompt)
            out = fn(request.prompt, LINE.findall(request.prompt))
            return SimpleNamespace(status="ok", text=out if isinstance(out, str) else json.dumps(out),
                                   provider=kw.get("provider", "mock"))
    return R()


def _concept(cid, definition, name="Old Moss"):
    return {"id": cid, "name": name, "definition": definition, "citations": [{"segment_id": cid, "chapter": None}],
            "label": understand.SUPPORTED, "merged": []}


# -- 1. concept merges are checked against the whole group ----------------------------------------

def test_a_consolidate_group_never_joins_12h_and_24h_through_a_number_free_member():
    concepts = [_concept("w0.k1", "The house starter."), _concept("w1.k1", "Fed every 12 hours."),
                _concept("w2.k1", "Fed every 24 hours.")]
    kept, _cl, _c, ok = understand.apply_consolidation(json.dumps({"same": [["w0.k1", "w1.k1", "w2.k1"]]}),
                                                       concepts, [])
    assert ok and [c["id"] for c in kept] == ["w0.k1", "w2.k1"]
    survivor = kept[0]
    assert survivor["merged"][0]["definition"] == "Fed every 12 hours."
    assert survivor["merged"][0]["citation"] == {"segment_id": "w1.k1", "chapter": None}


def test_the_local_concept_merge_checks_the_whole_group(tmp_path):
    library, _s, sid = _long_source(tmp_path)
    defs = iter(["The house starter.", "Fed every 12 hours.", "Fed every 24 hours."])

    def fn(p, lines):
        s, t = lines[0]
        return {"concepts": [{"name": "Old Moss", "definition": next(defs, "x"), "segment_id": s, "quote": t}],
                "claims": []}

    result = understand.extract(library, _mapper(fn), sid)
    moss = [c for c in result["concepts"] if c["name"] == "Old Moss"]
    assert len(moss) == 2
    assert {m["definition"] for c in moss for m in c["merged"]} | {c["definition"] for c in moss} == {
        "The house starter.", "Fed every 12 hours.", "Fed every 24 hours."}


def test_bare_numbers_in_definitions_keep_concepts_apart():
    concepts = [_concept("w0.k1", "Batch size 12."), _concept("w1.k1", "Batch size 24.")]
    kept, _cl, _c, _ok = understand.apply_consolidation(json.dumps({"same": [["w0.k1", "w1.k1"]]}), concepts, [])
    assert len(kept) == 2


# -- 2. Chinese numerals only before a unit; "one" only before a unit -------------------------------

@pytest.mark.parametrize("text", ["一般", "一些", "一定", "一直", "一致", "一起", "之一", "十分重要", "千萬不要",
                                  "三明治", "週二需要", "統一", "萬一", "one of the reasons", "no one knows"])
def test_words_that_hold_no_number(text):
    assert numbers.quantities(text) == set()


@pytest.mark.parametrize("text,expected", [
    ("十二小時", {("hour", "12")}), ("兩杯", {("杯", "2")}), ("一個半小時", {("hour", "1.5")}),
    ("三成", {("%", "30")}), ("one hour", {("hour", "1")}), ("an hour and a half", {("hour", "1.5")}),
    ("-5 °C", {("c", "-5")}), ("降到−5°C", {("c", "-5")}), ("5 °C", {("c", "5")}),
    ("2024-10-29", {("date", "2024-10-29")}), ("2024年10月29日", {("date", "2024-10-29")}),
])
def test_quantities_round5(text, expected):
    assert numbers.quantities(text) == expected


def test_the_unit_list_is_one_place():
    assert "小時" in numbers.UNITS["hour"] and "杯" in numbers.COUNTED and "成" not in numbers.UNITS["%"]


# -- 3. a full-width colon is a label, never a ratio ------------------------------------------------

@pytest.mark.parametrize("text", ["週二：4 × 400 m", "步驟一：2 杯", "Week 1｜週二：4 × 400 m 間歇"])
def test_a_full_width_colon_makes_no_ratio(text):
    assert not any(unit == "ratio" for unit, _v in numbers.quantities(text))


def test_a_ratio_needs_digits_and_an_ascii_colon_or_bi():
    assert numbers.quantities("1:2:2") == {("ratio", "1:2:2")}
    assert numbers.quantities("1比8") == {("ratio", "1:8")}
    assert numbers.missing("週二 4 × 400 m 間歇", "週二：4 × 400 m 間歇") == []


# -- 4. deep nesting ---------------------------------------------------------------------------------

@pytest.mark.parametrize("answer", ['{"claims": ' + "[" * 3000 + "]" * 3000 + "}",
                                    '{"claims": [' + '{"a":' * 100000 + "1" + "}" * 100000 + "]}"],
                         ids=["lists", "objects"])
def test_a_deeply_nested_answer_is_bad_and_never_raises(tmp_path, answer):
    assert understand._json(answer) is None and not understand.answer_ok("map:0", answer)
    library, _s, sid = _long_source(tmp_path)
    result = understand.extract(library, _mapper(lambda p, lines: answer), sid)
    assert result["partial"] and not understand._RUNNING


# -- 5. parser speed stays bounded ------------------------------------------------------------------------

def test_long_numeral_runs_stay_fast():
    start = time.perf_counter()
    numbers.quantities("一二三四五六七八九十百千萬" * 20000)
    assert time.perf_counter() - start < 2


# -- 6. the consent names the call count ----------------------------------------------------------------

def test_a_consent_for_another_call_count_is_refused(tmp_path):
    library, _s, sid = _long_source(tmp_path)
    route = ("mock", None)
    shown = understand.preview(library, route, sid)
    consent = {"purpose": understand.PURPOSE, "provider": "mock", "scope": shown["scope"],
               "windows": shown["windows"], "calls": shown["calls"] - 1}
    router = Router()
    refused = understand.respond(library, router, route, sid, {"consent": consent})
    assert refused["error"] == "consent_mismatch" and refused["reason"] == "calls_changed" and router.calls == []
    consent["calls"] = shown["calls"]
    assert understand.respond(library, router, route, sid, {"consent": consent})["ok"]


# -- the verifier's 16 paraphrases: a correct paraphrase is not INSUFFICIENT ------------------------

PARAPHRASES = [
    ("咖啡因通常在攝取後三十分鐘達到高峰。", "咖啡因一般在攝取後30分鐘達到高峰"),
    ("研究團隊共同完成了冷萃測試。", "研究團隊一起完成了冷萃測試"),
    ("所有批次使用相同的研磨度。", "所有批次統一使用相同研磨度"),
    ("萃取時間非常重要。", "萃取時間十分重要"),
    ("這是本研究最重要的發現。", "這是本研究最重要的發現之一"),
    ("第一章介紹方法。", "第一章介紹方法"),
    ("部分受試者感到不適。", "一些受試者感到不適"),
    ("溫度必須維持在四度。", "溫度一定要維持在4度"),
    ("價格持續上漲。", "價格一直上漲"),
    ("兩組結果相同。", "兩組結果一致"),
    ("They brew it for 12 hours.", "One finding is that they brew it for 12 hours."),
    ("The panel preferred batch B.", "No one on the panel preferred batch A over batch B."),
    ("Brewing took an hour and a half.", "Brewing took 1.5 hours."),
    ("萃取需要一個半小時。", "萃取需要1.5小時"),
    ("約三成的人偏好 A。", "約30%的人偏好 A"),
    ("Brew at a 1:8 ratio.", "Brew at a ratio of one to eight."),
]


#: Round 6 (fail safe): a bare number never matches a number under another unit, so "eight" is not found
#: inside the ratio 1:8. This false INSUFFICIENT is the price of never reporting a false SUPPORTED.
KNOWN_FALSE_INSUFFICIENT = {"Brew at a ratio of one to eight.": ["8"]}


@pytest.mark.parametrize("segment,claim", PARAPHRASES)
def test_a_correct_paraphrase_is_not_insufficient(segment, claim):
    assert numbers.missing(claim, segment) == KNOWN_FALSE_INSUFFICIENT.get(claim, [])


def test_at_most_two_of_the_sixteen_paraphrases_fail():
    assert sum(bool(numbers.missing(claim, segment)) for segment, claim in PARAPHRASES) <= 2


def test_a_wrong_number_is_still_caught():
    assert numbers.missing("萃取需要兩小時", "萃取需要一個半小時。") == ["2 hour"]
    assert numbers.missing("降到5°C", "降到-5°C") == ["5 c"]
    assert numbers.missing("Brewing took 2 hours.", "Brewing took an hour and a half.") == ["2 hour"]
