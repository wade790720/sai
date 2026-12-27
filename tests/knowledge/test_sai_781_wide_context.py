"""SAI-781: a model is shown the condition that stands outside the quote's own clause, a quote nobody can find in its
source is no full support, and a 一 that counts nothing is no missing number."""

from __future__ import annotations

import json
import re

import pytest

from sai.knowledge import claim_check, contradictions
from sai.knowledge.claims import ClaimStore, EvidenceRef
from sai.runtime import support
from sai.runtime import understand_numbers as numbers
from sai.runtime.source_passage import MAX_AFTER, MAX_BEFORE, passage
from sai.runtime.support import ENTAILED, NEUTRAL
from tests.knowledge.test_claim_store import OK, _ref, _store
from tests.knowledge.test_claim_support_check import ROUTE, _consent
from tests.knowledge.test_contradictions import _library, _two
from tests.knowledge.test_library_reorg import FakeRouter

CONDITION = "不過只有切開之後才需要"


@pytest.mark.parametrize(
    "source, quote, shown",
    [
        (f"番茄要冷藏；{CONDITION}。", "番茄要冷藏", CONDITION),
        ("除非同時飲酒，\n這種藥可以減輕疼痛。", "這種藥可以減輕疼痛", "除非同時飲酒"),
        ("# 常見迷思\n\n甲說法。\n\n乙說法。\n\n丙說法。\n\n喝冰水會變胖。", "喝冰水會變胖", "[常見迷思]"),
        ("常見迷思\n\n甲說法很多。\n\n乙說法很多。\n\n丙說法很多。\n\n喝冰水會變胖。", "喝冰水會變胖", "[常見迷思]"),
        ("以下都沒有根據：\n- 甲說法\n- 乙說法\n- 丙說法\n- 喝冰水會變胖", "喝冰水會變胖", "[以下都沒有根據：]"),
        ("以下說法沒有根據。很多人都聽過。喝冰水會變胖。", "喝冰水會變胖", "以下說法沒有根據"),
        ("以下說法沒有根據。\n很多人\n都聽過。喝冰水會變胖。", "喝冰水會變胖", "以下說法沒有根據"),
        ("這種蘑菇可以生吃。不過只限人工栽培的品種。", "這種蘑菇可以生吃。", "不過只限人工栽培"),
        ("Unless taken with\nalcohol, the drug\nhelps; most people agree.", "the drug helps", "Unless taken with"),
    ],
)
def test_a_limit_outside_the_quotes_clause_is_shown(source, quote, shown):
    assert shown in (passage(source, quote) or "")


def test_another_section_and_a_far_sentence_are_not_shown_and_the_passage_is_bounded():
    source = "# 甲\n\n甲段的條件。\n\n# 乙\n\n第一句話。第二句話。第三句話。番茄要冷藏。下一句話。再下一句。\n\n# 丙\n\n丙段。"
    assert passage(source, "番茄要冷藏") == "[乙] 第二句話。第三句話。番茄要冷藏。下一句話。"
    assert passage("甲" * 5000 + "番茄要冷藏" + "乙" * 5000, "番茄要冷藏") == (
        "…" + "甲" * MAX_BEFORE + "番茄要冷藏" + "乙" * MAX_AFTER + "…"
    )
    assert passage(source, "沒有這一句") is None


def _reader(request) -> str:
    """A model that says ENTAILED unless the row shows it a condition."""
    rows = re.findall(r"^(\S+)\n  claim: .*\n  quote: .*(\n  context: .*)?$", request.prompt, re.MULTILINE)
    return json.dumps({"labels": [{"id": i, "label": NEUTRAL if CONDITION in seen else ENTAILED} for i, seen in rows]})


def _run(store: ClaimStore, region_id: str) -> tuple[dict, dict]:
    router = FakeRouter(_reader)
    view = claim_check.preview(store, router, ROUTE, region_id)
    return view, claim_check.run(store, router, ROUTE, {"region_id": region_id, "consent": _consent(view)})["check"]


@pytest.mark.parametrize("stored", ["番茄要冷藏", None])
def test_the_region_check_sends_the_condition_for_new_and_stored_rows_and_rewrites_none(tmp_path, stored):
    library, ids = _library(tmp_path, f"番茄要冷藏；{CONDITION}。", "吐司要放涼再切。")
    store = ClaimStore.for_library(library)
    ref = EvidenceRef(source_id=ids[0], quote="番茄要冷藏", independence_key=ids[0], context=stored, origin="essence")
    made = store.propose("番茄要冷藏", [ref], [OK])
    before = store.file.read_text(encoding="utf-8")
    view, check = _run(store, made.region_ids[0])
    seen = store.get(made.id)[0]
    assert [r["outcome"] for r in check["results"]] == ["unclear"]
    assert (seen.support_count, seen.support[0].support_label) == (0, NEUTRAL)
    assert store.file.read_text(encoding="utf-8").startswith(before) and seen.support[0].ref.context == stored
    assert view["tokens_est"] > len(support.SUPPORT_SYSTEM) + support.MODEL_OUTPUT_TOKENS + len(CONDITION)


def test_entailed_is_no_full_support_when_the_quote_is_not_in_its_source(tmp_path):
    library, ids = _library(tmp_path, "吐司要放涼再切。", "番茄要洗。")
    store = ClaimStore.for_library(library)
    ref = EvidenceRef(source_id=ids[0], quote="番茄要冷藏", independence_key=ids[0], origin="essence")
    made = store.propose("番茄要冷藏", [ref], [OK])
    _view, check = _run(store, made.region_ids[0])
    seen = store.get(made.id)[0]
    assert [r["outcome"] for r in check["results"]] == ["not_supported"]
    assert (seen.support_count, seen.mismatch_count, seen.support[0].set_by) == (0, 1, "source")
    assert store.to_check(made.region_ids[0]) == []


def test_a_stored_sentence_stands_in_when_the_source_no_longer_holds_the_quote(tmp_path):
    store = _store(tmp_path)
    made = store.propose("番茄要冷藏", [_ref("s1", "番茄要冷藏", context=f"番茄要冷藏，{CONDITION}")], [OK])
    (row,) = store.to_check("dom_a")
    assert CONDITION in row["citations"][0]["context"]
    assert store.set_support(made.support[0].id, ENTAILED, "p/m", support.SUPPORT_VERSION).support_count == 1


def test_an_old_full_support_without_a_sentence_is_asked_again_and_not_rewritten(tmp_path, monkeypatch):
    store = _store(tmp_path)
    made = store.propose("番茄要冷藏", [_ref("s1", "番茄要冷藏", context=None)], [OK])
    with monkeypatch.context() as old:
        old.setattr(support, "placed", lambda checks, _ref, _context: checks)
        store.set_support(made.support[0].id, ENTAILED, "p/m", "support/8")
    before = store.file.read_text(encoding="utf-8")
    seen = store.get(made.id)[0]
    assert (seen.support_count, seen.quote_only_count, seen.support[0].model_label) == (0, 1, None)
    assert len(store.to_check("dom_a")) == 1 and store.file.read_text(encoding="utf-8") == before


def test_a_research_quote_keeps_the_models_answer(tmp_path):
    store = _store(tmp_path)
    made = store.propose("番茄要冷藏", [_ref("s1", "番茄要冷藏", context=None, origin="research")], [OK])
    assert store.set_support(made.support[0].id, ENTAILED, "p/m", support.SUPPORT_VERSION).support_count == 1


def test_a_price_in_words_and_another_in_digits_are_asked_about(tmp_path):
    _lib, store, _ids, x, _y = _two(tmp_path, a="票價一百二十元。", b="票價 150 元。")
    assert len(contradictions.to_ask(store, x.region_ids[0])) == 2


HABIT = "早睡是一種好習慣。"


@pytest.mark.parametrize(
    "claim, source",
    [
        *(
            (HABIT, f"{since}大家都說早睡是好習慣。")
            for since in (
                "幾十年來",
                "十幾年來",
                "十多年來",
                "幾週以來",
                "幾個星期以來",
                "這幾小時",
                "幾個小時內",
                "幾分鐘內",
                "幾世紀以來",
                "幾代以來",
                "數百小時後",
            )
        ),
        *(
            (HABIT, f"{who}說早睡是好習慣。")
            for who in ("幾位專家", "幾名學者", "幾百位醫師", "三十餘位醫師", "幾經討論，大家")
        ),
        ("他一直住在台中。", "他始終住在台中的 3 號公寓。"),
        ("他一定會來。", "他肯定會來，還有 5 個人也會來。"),
        ("他吃了一些水果。", "他吃了少許水果，花了 50 元。"),
        ("兩位專家的看法一致。", "兩位專家的看法相同，共 3 點。"),
        ("他每週一定要運動。", "他每週都非運動不可。"),
    ],
)
def test_a_word_a_time_or_people_leave_no_number_missing(claim, source):
    assert numbers.missing(claim, source) == []


@pytest.mark.parametrize(
    "claim, source",
    [
        ("他買了一種月餅。", "他買了幾個月餅。"),
        ("他看到一種月台。", "他看到幾個月台。"),
        ("畫裡有一種天使。", "畫裡有幾個天使。"),
        ("他買了一件衣服。", "他買了五個衣服。"),
        ("他買了一件衣服。", "他買了幾十件衣服。"),
        ("他試了一種方法。", "幾位專家試了幾個方法。"),
        ("他試了一種方法。", "十幾位專家試了十個方法。"),
        ("方案一直到五月才通過。", "方案二直到五月才通過。"),
        ("週一定期打掃。", "每月定期打掃。"),
        ("票價一直是 300 元。", "票價是 200 元。"),
    ],
)
def test_a_count_of_things_and_a_label_are_still_compared(claim, source):
    assert numbers.missing(claim, source)
