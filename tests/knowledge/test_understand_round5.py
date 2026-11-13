"""LIB-IDEAL-003 round 5: the third verifier's findings, as repository tests. Mock routers only."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from sai.runtime import understand
from sai.runtime import understand_numbers as numbers
from tests.knowledge.test_long_document_understanding import LINE, Router, _long_source
from tests.timing import LINEAR_8X, growth


def _fresh(fn):
    """fn with the number reader's caches emptied first, so every timed run reads the text."""
    def run(text):
        numbers._analyse.cache_clear()
        numbers._spans.cache_clear()
        return fn(text)
    return run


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
    # Round 7: a merge needs the same numbers, so a number-free member joins neither; nothing merges.
    assert ok and [c["id"] for c in kept] == ["w0.k1", "w1.k1", "w2.k1"]


def test_the_local_concept_merge_checks_the_whole_group(tmp_path):
    library, _s, sid = _long_source(tmp_path)
    defs = iter(["The house starter.", "Fed every 12 hours.", "Fed every 24 hours."])

    def fn(p, lines):
        s, t = lines[0]
        return {"concepts": [{"name": "Old Moss", "definition": next(defs, "x"), "segment_id": s, "quote": t}],
                "claims": []}

    result = understand.extract(library, _mapper(fn), sid)
    moss = [c for c in result["concepts"] if c["name"] == "Old Moss"]
    assert len(moss) == 3  # round 7: different numbers (none, 12, 24) never merge


def test_bare_numbers_in_definitions_keep_concepts_apart():
    concepts = [_concept("w0.k1", "Batch size 12."), _concept("w1.k1", "Batch size 24.")]
    kept, _cl, _c, _ok = understand.apply_consolidation(json.dumps({"same": [["w0.k1", "w1.k1"]]}), concepts, [])
    assert len(kept) == 2


# -- 2. Chinese numerals only before a unit; "one" only before a unit -------------------------------

# -- 3. a full-width colon is a label, never a ratio ------------------------------------------------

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
    text = "一二三四五六七八九十百千萬" * 20000
    ratio, small, large = growth(_fresh(numbers.quantities), text[:len(text) // 8], text)
    assert ratio < LINEAR_8X, f"{small:.3f}s -> {large:.3f}s (x{ratio:.1f})"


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




