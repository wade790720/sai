"""LIB-IDEAL-003 round 6: merges read counts broadly and fail safe; the citation check fails toward
INSUFFICIENT. The fourth verifier's checks as repository tests. Mock routers only."""

from __future__ import annotations

import json

import pytest

from sai.runtime import understand
from sai.runtime import understand_numbers as numbers
from tests.knowledge.test_long_document_understanding import _long_source
from tests.knowledge.test_understand_round5 import _concept, _mapper


def _claim(cid, text):
    return {"id": cid, "text": text, "citations": [{"segment_id": cid, "chapter": None, "quote": text}],
            "label": understand.SUPPORTED, "modality": "asserted", "conditions": [], "ambiguous": None,
            "flags": [], "because": [], "contradicted_by": [], "merged": []}


DIFFERENT_COUNTS = [("需要三張表格", "需要五張表格"), ("共兩本書", "共三本書"), ("分成三種", "分成四種"),
                    ("列出四項原則", "列出五項原則"), ("發表兩篇論文", "發表六篇論文"), ("六位主管簽核", "兩位主管簽核"),
                    ("需要3張表格", "需要5張表格"), ("共10頁", "共12頁"), ("五人小組", "三人小組"),
                    ("費用30元", "費用50元"), ("three pages", "five pages"), ("two reviewers", "four reviewers")]


@pytest.mark.parametrize("a,b", DIFFERENT_COUNTS)
def test_claims_with_different_counts_never_merge(a, b):
    _k, kept, _c, _ok = understand.apply_consolidation(json.dumps({"same": [["w0.c1", "w1.c1"]]}), [],
                                                      [_claim("w0.c1", a), _claim("w1.c1", b)])
    assert len(kept) == 2


@pytest.mark.parametrize("a,b", DIFFERENT_COUNTS)
def test_concepts_with_different_counts_never_merge(a, b):
    kept, _cl, _c, _ok = understand.apply_consolidation(json.dumps({"same": [["w0.k1", "w1.k1"]]}),
                                                        [_concept("w0.k1", a), _concept("w1.k1", b)], [])
    assert len(kept) == 2


@pytest.mark.parametrize("claim,segment", [("需要五張表格", "本流程需要三張表格。"),
                                           ("每週澆水一次", "每週澆水三次。"),
                                           ("one meeting per week", "three meetings per week"),
                                           ("共兩本書", "共三本書。"),
                                           ("需要5張表格", "第5章：本流程需要3張表格。")])
def test_the_citation_check_catches_a_wrong_count(claim, segment):
    by_id = {"s1": {"id": "s1", "text": segment, "page": None, "heading": None}}
    assert not understand._cite(claim, "s1", segment.rstrip("。"), by_id)["ok"]


def test_a_mixed_unit_group_of_five():
    concepts = [_concept("w0.k1", "The starter."), _concept("w1.k1", "Fed every 12 hours at 25 °C."),
                _concept("w2.k1", "Kept at 25 °C."), _concept("w3.k1", "Fed every 24 hours."),
                _concept("w4.k1", "Uses 50 g flour, at 28 °C.")]
    kept, _cl, _c, _ok = understand.apply_consolidation(
        json.dumps({"same": [["w0.k1", "w1.k1", "w2.k1", "w3.k1", "w4.k1"]]}), concepts, [])
    ids = [c["id"] for c in kept]
    assert ids == ["w0.k1", "w1.k1", "w2.k1", "w3.k1", "w4.k1"]  # round 7: no two hold the same numbers


def test_split_groups_never_rejoin_through_a_second_same_list():
    concepts = [_concept("w0.k1", "Fed every 12 hours."), _concept("w1.k1", "The starter."),
                _concept("w2.k1", "Fed every 24 hours."), _concept("w3.k1", "Old.")]
    answer = {"same": [["w1.k1", "w0.k1"], ["w3.k1", "w2.k1"], ["w3.k1", "w1.k1"]]}
    kept, _cl, _c, _ok = understand.apply_consolidation(json.dumps(answer), concepts, [])
    for c in kept:
        defs = [c["definition"]] + [m["definition"] for m in c["merged"]]
        assert len({v for d in defs for v in numbers.grouped(d).get("hour", set())}) <= 1


def test_same_name_definitions_with_different_counts_stay_apart_and_become_claims(tmp_path):
    library, _s, sid = _long_source(tmp_path)
    defs = iter(["需要三位主管簽核。", "需要兩位主管簽核。"])

    def fn(p, lines):
        s, t = lines[0]
        return {"concepts": [{"name": "簽核流程", "definition": next(defs, "x"), "segment_id": s, "quote": t}],
                "claims": []}

    result = understand.extract(library, _mapper(fn), sid)
    assert len([c for c in result["concepts"] if c["name"] == "簽核流程"]) >= 2
    texts = {c["text"] for c in result["claims"]}
    assert {"需要三位主管簽核。", "需要兩位主管簽核。"} <= texts
    # Their quotes do not hold 三位 or 兩位, so both stay visible, labelled INSUFFICIENT, never SUPPORTED.
    assert all(c["label"] == understand.INSUFFICIENT for c in result["claims"] if c["text"] in texts and "位" in c["text"])


