"""SAI-231: weak negation, claims past one support call, quantifiers, and the 一 of 一起."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from sai.knowledge import claim_check, contradictions
from sai.knowledge.claims import ClaimError
from sai.runtime import support, understand
from sai.runtime import understand_numbers as numbers
from sai.runtime.support import CONTRADICTED, ENTAILED, NEUTRAL, UNCHECKED
from scripts import support_differential
from tests.knowledge.test_claim_store import OK, _ref, _store
from tests.knowledge.test_claim_support_check import ROUTE, _consent, _labels, _region_with_claim
from tests.knowledge.test_contradictions import _two
from tests.knowledge.test_lib_ideal_004_support import SupportRouter
from tests.knowledge.test_library_reorg import FakeRouter
from tests.knowledge.test_long_document_understanding import _long_source

FIXTURES = Path(support_differential.__file__).parents[1] / "tests" / "fixtures" / "support_pairs"


def _label(claim: str, quote: str, model: str | None = None, context: str | None = None) -> tuple[str, str | None]:
    return support.combine(support.local_checks(claim, quote, context), model)


@pytest.mark.parametrize(
    "a, b",
    [
        ("這份配方使用無鹽奶油。", "這份配方使用加鹽奶油。"),
        ("這個協會是非營利組織。", "這個協會是營利組織。"),
        ("這杯咖啡無糖。", "這杯咖啡含糖。"),
        ("本公司是非營利組織", "本公司是營利組織。"),
        ("這款飲料無糖。", "這款飲料含糖。"),
        ("這款飲料是無糖的。", "這款飲料是有糖的。"),
        ("本公司是非營利組織。", "該公司是營利組織。"),
        ("這杯咖啡無糖。", "這瓶咖啡含糖。"),
        ("這份湯無鹽。", "本款湯含鹽。"),
        ("配方使用無鹽奶油。", "這份配方使用加鹽奶油。"),
        ("這款飲料無糖。", "這款飲料是含糖的。"),
    ],
)
def test_one_thing_with_and_without_a_property_is_left_to_a_model_in_both_directions(a, b):
    for claim, quote in ((a, b), (b, a)):
        for context in (None, quote, f"去年{quote}"):
            checks = support.local_checks(claim, quote, context)
            assert not support.firm(checks) and support.combine(checks) == (NEUTRAL, "negation")
            assert support.combine(checks, ENTAILED) == (ENTAILED, "model")
            assert support.combine(checks, CONTRADICTED) == (CONTRADICTED, "model")


QUESTIONS = [
    ("這款飲料無糖", "這款飲料含糖", "這款飲料含糖？不，完全沒有加。"),
    ("協會是非營利組織", "協會是營利組織", "協會是營利組織？不是。"),
    ("配方使用無鹽奶油", "配方使用加鹽奶油", "配方使用加鹽奶油？錯了。"),
    ("協會是非營利組織", "協會是營利組織", "協會是營利組織！？後面還有別的話。"),
    ("這杯咖啡有糖", "這杯咖啡無糖", "這杯咖啡無糖!? 後面還有別的話。"),
]


@pytest.mark.parametrize("stored_by", ["support/6", support.SUPPORT_VERSION])
@pytest.mark.parametrize("claim, quote, source", QUESTIONS)
def test_a_quote_cut_from_a_question_is_left_to_a_model(tmp_path, monkeypatch, claim, quote, source, stored_by):
    store = _store(tmp_path)
    assert support.wider(quote, support.sentence_around(source, quote))
    with monkeypatch.context() as old:
        if stored_by != support.SUPPORT_VERSION:
            old.setattr(support, "SUPPORT_VERSION", stored_by)
            old.setattr(support, "local_checks", lambda c, q, context=None: support._checks(c, q, context))
        made = store.propose(claim, [_ref("s1", quote, context=quote)], [OK])
    row = store.get(made.id)[0]
    assert (row.support[0].support_label, row.support[0].counted, row.counter_count) == (NEUTRAL, "quote_only", 0)
    assert [r["text"] for r in store.to_check("dom_a")] == [claim]
    answered = store.set_support(row.support[0].id, ENTAILED, "p/m", support.SUPPORT_VERSION)
    assert (answered.support[0].support_label, answered.support_count, answered.counter_count) == (ENTAILED, 1, 0)


SOURCES = [
    ("這款飲料無糖。", "這款飲料含糖。"),
    ("配方使用無鹽奶油。", "配方使用加鹽奶油。"),
    ("協會是非營利組織。", "協會是營利組織。"),
    ("本公司是非營利組織。", "本公司是營利組織。"),
]


@pytest.mark.parametrize("a, b", SOURCES)
def test_two_sources_a_weak_cue_sets_apart_are_listed_for_a_model_and_only_its_answer_counts(tmp_path, a, b):
    library, store, _ids, x, _y = _two(tmp_path, a=a, b=b)
    asked = contradictions.to_ask(store, x.region_ids[0])
    assert sorted(r["text"] for r in asked) == sorted([a.rstrip("。"), b.rstrip("。")])
    write = contradictions.writer(store, library)
    write(asked[0], NEUTRAL, "p/m")
    write(asked[1], CONTRADICTED, "p/m")
    counters = {c.text: [k.support_label for k in c.counter] for c in store.list() if c.counter}
    assert counters == {asked[0]["text"]: [NEUTRAL], asked[1]["text"]: [CONTRADICTED]}
    assert {c.text: c.counter_count for c in store.list() if c.counter} == {asked[0]["text"]: 0, asked[1]["text"]: 1}


def test_the_claim_guard_reads_hedges_as_it_did():
    assert (
        not support.claim_guard("大多數會員同意")["hedged"] and not support.claim_guard("Most users renewed")["hedged"]
    )
    assert support.claim_guard("會員續約")["hedged"]


@pytest.mark.parametrize(
    "claim, quote",
    [
        ("無鹽奶油適合烘焙。", "加鹽奶油適合烘焙。"),
        ("超市的無鹽奶油賣得好。", "超市的加鹽奶油賣得好。"),
        ("小店賣無糖豆漿。", "小店賣含糖豆漿。"),
        ("這款飲料無糖。", "那款飲料含糖。"),
        ("A 款是無糖的。", "B 款是含糖的。"),
        ("這款飲料無糖。", "這款飲料也有含糖。"),
        ("這款飲料無糖。", "這款飲料可以加糖。"),
        ("這款飲料無糖。", "這款飲料含糖量低。"),
        ("配方不使用無鹽奶油。", "配方不使用加鹽奶油。"),
        ("這項補助適用無殼蝸牛。", "這項補助適用有殼蝸牛。"),
        ("非營利組織可以募款。", "營利組織可以募款。"),
        ("這款飲料無糖。", "這款飲料不含糖。"),
        ("配方使用無鹽奶油。", "配方使用不加鹽的奶油。"),
        ("他來自非洲。", "他來自歐洲。"),
        ("這款飲料無糖。", "如果選少女款，這款飲料含糖。"),
        ("這款飲料無糖。", "去年剛上市時，這款飲料含糖。"),
        ("The drink is made without sugar.", "The drink does not contain sugar."),
        ("專案今天非得交。", "專案今天得交。"),
        ("他非得去。", "他得去。"),
        ("他非要去。", "他要去。"),
        ("他是非要去的人。", "他是要去的人。"),
        ("報告非交不可。", "報告要交。"),
        ("會員無須付費。", "會員不必付費。"),
        ("有些飲料無糖。", "有些飲料含糖。"),
        ("有的飲料無糖。", "有的飲料含糖。"),
        ("少數會員是非營利組織。", "少數會員是營利組織。"),
        ("三家公司是非營利組織。", "三家公司是營利組織。"),
        ("幾款飲料無糖。", "幾款飲料含糖。"),
        ("許多飲料無糖。", "許多飲料含糖。"),
        ("三成飲料無糖。", "三成飲料含糖。"),
        ("一半飲料無糖。", "一半飲料含糖。"),
        ("其中一款是無糖的。", "其中一款是含糖的。"),
        ("有人用無鹽奶油。", "有人用加鹽奶油。"),
        ("飲料有無糖的。", "飲料有含糖的。"),
        ("這些飲料無糖。", "這些飲料含糖。"),
        ("這款飲料有時無糖。", "這款飲料有時含糖。"),
        ("這款飲料無糖。", "這款飲料含糖？"),
        ("這款飲料無糖。", "聽說這款飲料含糖。"),
        ("這家店用無鹽奶油。", "這家店用加鹽奶油。"),
    ],
)
def test_a_weak_cue_is_never_a_firm_contradiction(claim, quote):
    for a, b in ((claim, quote), (quote, claim)):
        assert _label(a, b)[0] != CONTRADICTED


PERIODS = [
    ("Revenue rose 15% in the third quarter.", "Revenue rose 12% in the third quarter."),
    ("The team cut costs by 10% last quarter.", "The team cut costs by 25% last quarter."),
    ("Sales fell 30% in the second half of the year.", "Sales fell 40% in the second half of the year."),
    ("30% of users renewed.", "40% of users renewed, half of them in May."),
    ("使用者增加 30%，進入第一成長階段。", "使用者增加 40%，進入第一成長階段。"),
    ("退貨率是 5%。", "退貨率是 8%，其中兩成是尺寸問題。"),
    ("這十二成員的出席率是 90%。", "這十二成員的出席率是 70%。"),
]


@pytest.mark.parametrize("claim, quote", PERIODS)
def test_another_percentage_is_found_beside_a_period_or_a_share_word(claim, quote):
    checks = support._checks(claim, quote, None)
    assert support.combine(checks) == (CONTRADICTED, "numbers")
    assert _label(claim, quote) == (NEUTRAL, "numbers")


def test_a_percentage_contradiction_beside_a_period_is_still_listed_for_a_model(tmp_path):
    _library, store, _ids, x, _y = _two(tmp_path, a=PERIODS[0][0], b=PERIODS[0][1])
    assert len(contradictions.to_ask(store, x.region_ids[0])) == 2


def test_the_citation_check_stops_every_generated_count():
    counts = [row for row in support_differential.perturbed() if row[0] == "count"]
    assert len(counts) >= 150
    for _kind, _gold, claim, quote, _source in counts:
        assert numbers.missing(claim, quote), (claim, quote)


@pytest.mark.parametrize(
    "claim, quote",
    [
        ("選項一直接採用。", "第二個選項直接採用。"),
        ("選項一定價較高。", "第二個選項定價較高。"),
        ("表一致使誤解。", "第二張表致使誤解。"),
    ],
)
def test_the_citation_check_reads_a_label_as_a_number_and_the_support_check_asks_a_model(claim, quote):
    assert numbers.missing(claim, quote)
    assert not support.firm(support.local_checks(claim, quote))


def _claims(n: int) -> list[dict]:
    text = "Old Moss is fed every 12 hours."
    return [
        {"id": f"c{i}", "text": text, "label": "SUPPORTED", "citations": [{"segment_id": "s", "quote": text}]}
        for i in range(n)
    ]


def test_claims_past_sixty_are_still_to_ask():
    claims = _claims(130)
    support.apply(claims, {})
    assert len(support.to_ask(claims)) == 130 and support.counts(claims)["not_checked"] == 130


def _to_check(monkeypatch, store, rows):
    monkeypatch.setattr(
        store, "to_check", lambda _region, only=None, *_a: [r for r in rows if only is None or r["id"] in only]
    )


def test_evidence_no_call_reached_stays_counted_as_unchecked(tmp_path, monkeypatch):
    _library, store, region_id = _region_with_claim(tmp_path)
    (row,) = store.to_check(region_id)
    rows = [{**row, "id": f"e{i}"} for i in range(claim_check.BATCH)] + [row]
    _to_check(monkeypatch, store, rows)
    monkeypatch.setattr(store, "set_supports", lambda *a: None)
    answers = iter([({}, {"answered_model": "m"}), ({}, {"error": "down"})])
    monkeypatch.setattr(support, "model_check", lambda *a, **kw: next(answers))
    view = claim_check.preview(store, FakeRouter(""), ROUTE, region_id)
    with pytest.raises(ClaimError):
        claim_check.run(store, FakeRouter(""), ROUTE, {"region_id": region_id, "consent": _consent(view)})
    seen = claim_check.last(store, region_id)
    assert (seen["asked"], seen["labelled"], view["evidence"]) == (claim_check.BATCH, 0, len(rows))
    assert {r["outcome"] for r in seen["results"]} == {claim_check.NO_ANSWER}
    (claim,) = store.list(region_id=region_id)
    assert claim.quote_only_count == 1 and claim.support_count == 0


def test_an_uncertain_local_label_nobody_checked_does_not_look_checked():
    claims = [
        {"id": "c", "text": "無鹽奶油適合烘焙。", "citations": [{"segment_id": "s", "quote": "加鹽奶油適合烘焙。"}]}
    ]
    support.apply(claims, {})
    assert claims[0]["support_label"] == NEUTRAL and claims[0]["support"]["not_checked"]
    assert support.counts(claims)["not_checked"] == 1
    claims[0]["text"] = "會員續約。"
    claims[0]["citations"][0]["quote"] = "會員不續約。"
    support.apply(claims, {"s": {"text": "會員不續約。"}})
    assert claims[0]["support_label"] == NEUTRAL and support.counts(claims)["not_checked"] == 1


def test_the_consent_preview_counts_every_call_past_sixty_claims(tmp_path, monkeypatch):
    _library, store, region_id = _region_with_claim(tmp_path)
    (row,) = store.to_check(region_id)
    _to_check(monkeypatch, store, [{**row, "id": f"e{i}"} for i in range(65)])
    monkeypatch.setattr(store, "set_supports", lambda *a: None)
    router = FakeRouter(_labels(ENTAILED))
    view = claim_check.preview(store, router, ROUTE, region_id)
    assert (view["evidence"], view["calls"], router.requests) == (65, 7, [])
    out = claim_check.run(store, router, ROUTE, {"region_id": region_id, "consent": _consent(view)})
    assert len(router.requests) == view["calls"] and (out["asked"], out["labelled"]) == (65, 65)


@pytest.mark.parametrize(
    "claim, quote",
    [
        ("他一直在等。", "他始終在等。"),
        ("麵團一定要冷藏。", "麵團必須冷藏。"),
        ("有一些人反對。", "有幾個人反對。"),
        ("大家意見一致。", "大家意見相同。"),
    ],
)
def test_a_rewording_of_such_a_word_is_left_to_the_model(claim, quote):
    assert _label(claim, quote, model=ENTAILED) == (ENTAILED, "model")


@pytest.mark.parametrize(
    "a, b",
    [
        ("買了一件衣服。", "買了兩件衣服。"),
        ("每天餵一次。", "每天餵三次。"),
        ("去年發生一起事故。", "去年發生兩起事故。"),
        ("去年只有一起。", "去年有三起。"),
        ("警方偵破一起搶案。", "警方偵破 3 件搶案。"),
        ("警方偵破一起搶案。", "警方偵破 3 宗搶案。"),
        ("警方偵破一起重大搶案。", "警方偵破搶案 3 件。"),
        ("昨天發現一起竊案。", "昨天發現 4 件竊案。"),
        ("本月通報一起詐騙。", "本月通報 5 件詐騙。"),
        ("新增一起確診。", "新增 4 例確診。"),
        ("昨晚有一起爆炸。", "昨晚有兩次爆炸。"),
        ("警方通報一起槍擊。", "警方通報三次槍擊。"),
        ("今年完成一起併購。", "今年完成三筆併購。"),
        ("法院受理一起訴訟。", "法院受理 6 場訴訟。"),
        ("星期一起實施。", "星期二起實施。"),
        ("牛頓第一定律。", "牛頓第二定律。"),
        ("方案一直接採用。", "方案二直接採用。"),
        ("週一定期開會。", "週二定期開會。"),
    ],
)
def test_a_real_count_is_compared_in_both_directions(a, b):
    for claim, quote in ((a, b), (b, a)):
        assert numbers.missing(claim, quote)
        assert _label(claim, quote) == (NEUTRAL, "numbers")
        assert not numbers.values_equal(claim, quote)


@pytest.mark.parametrize("claim, quote", [("計畫一直接通過。", "計畫二通過。"), ("他高一起就住校。", "他高二就住校。")])
def test_a_label_is_compared_when_the_source_writes_another_numeral_in_its_place(claim, quote):
    assert numbers.missing(claim, quote)
    assert _label(claim, quote) == (NEUTRAL, "numbers")


def test_yi_ban_stays_a_span():
    assert numbers.tokens("一般成人") == ["一般成人"]
    assert numbers.missing("一般成人要睡 8 小時。", "成人要睡 8 小時。") == ["一般成人要"]


@pytest.mark.parametrize(
    "claim, quote, checked_again",
    [
        ("這款飲料無糖", "這款飲料含糖", (ENTAILED, 1, 0)),
        ("成本降低 30%", "成本增加 30%", (ENTAILED, 1, 0)),
        ("會員續約", "會員不續約", (ENTAILED, 1, 0)),
    ],
)
def test_a_model_verdict_saved_by_support_6_stands_on_read_and_in_a_new_check(
    tmp_path, monkeypatch, claim, quote, checked_again
):
    store = _store(tmp_path)
    with monkeypatch.context() as old:
        old.setattr(support, "SUPPORT_VERSION", "support/6")
        old.setattr(support, "local_checks", lambda *a, **k: [{"check": "negation", "result": "pass"}])
        c = store.propose(claim, [_ref("s1", quote, context=quote)], [OK])
        store.set_support(c.support[0].id, ENTAILED, "p/m", "support/6")
    before = store.file.read_text(encoding="utf-8")
    seen = store.get(c.id)[0]
    assert (seen.support[0].support_label, seen.support_count, seen.counter_count) == (ENTAILED, 1, 0)
    assert store.file.read_text(encoding="utf-8") == before
    checked = store.set_support(c.support[0].id, ENTAILED, "p/m", support.SUPPORT_VERSION)
    assert (checked.support[0].support_label, checked.support_count, checked.counter_count) == checked_again


def test_a_saved_understand_claim_a_model_answered_keeps_its_label_on_read():
    saved = {"label": ENTAILED, "set_by": "model", "checks": [], "model": ENTAILED, "version": "support/6"}
    claim = {"id": "c", "text": "這款飲料無糖。", "citations": [{"quote": "這款飲料含糖。"}], "support": dict(saved)}
    support.apply([claim], {})
    assert claim["support"] == saved and claim["support_label"] == ENTAILED


def test_a_row_saved_before_this_version_loads_and_is_marked(tmp_path):
    library, _service, sid = _long_source(tmp_path)
    understand.extract(library, SupportRouter(), sid, provider="mock")
    path = understand.store_file(library)
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    for row in rows:
        if row.get("type") == "result":
            row["result"]["support_version"] = "support/6"
            row["result"]["counts"]["support"].pop("not_checked", None)
            for claim in row["result"]["claims"]:
                claim["support"].pop("not_checked", None)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    got = understand.saved(library, sid)
    assert got["support_version"] == support.SUPPORT_VERSION and got["counts"]["support"]["not_checked"] > 0


@pytest.mark.parametrize("name", ["pairs.yaml", "word_rules.yaml", "cut_quotes.yaml", "wide_context.yaml"])
def test_no_local_check_settles_a_claim(name):
    """Every rule on words was wrong on some sentence, so a model reads each pair and its answer stands."""
    found = 0
    for _kind, _gold, a, b, source in support_differential.read_pairs(FIXTURES / name):
        for claim, quote, context in ((a, b, source or None), (b, a, None)):
            checks = support.local_checks(claim, quote, context)
            found += any(c["result"] == "fail" for c in checks)
            assert not support.firm(checks) and support.combine(checks)[0] in (NEUTRAL, UNCHECKED)
            for label in (ENTAILED, CONTRADICTED, NEUTRAL):
                assert support.combine(checks, label) == (label, "model")
    assert found > {"cut_quotes.yaml": 10, "wide_context.yaml": 10}.get(name, 100)


@pytest.mark.parametrize(
    "claim, quote",
    [
        ("有些飲料不含糖", "有些飲料含糖"),
        ("三家公司不是營利組織", "三家公司是營利組織"),
        ("有些店午餐賣 120 元", "有些店午餐賣 150 元"),
        ("這扇門關著", "這扇門沒有開"),
        ("三成的會員續約", "30% 的會員續約"),
        ("她每天練習", "她天天練習"),
        ("大家一起討論配方", "大家共同討論配方"),
        ("這款飲料含咖啡因", "這款飲料無咖啡因，不是低咖啡因"),
    ],
)
def test_the_region_check_asks_about_the_pair_and_keeps_the_models_answer(tmp_path, claim, quote):
    for n, label in enumerate((ENTAILED, CONTRADICTED, NEUTRAL)):
        store = _store(tmp_path / str(n))
        made = store.propose(claim, [_ref("s1", quote, context=quote)], [OK])
        assert (made.quote_only_count, made.counter_count, made.mismatch_count) == (1, 0, 0)
        assert [r["text"] for r in support.to_ask(store.to_check("dom_a"))] == [claim]
        seen = store.set_support(made.support[0].id, label, "p/m", support.SUPPORT_VERSION)
        assert seen.support[0].support_label == label


def test_a_contrast_row_a_model_answered_under_support_7_keeps_its_label():
    stored = [{"check": "contrast", "result": "pass", "quote_contrast_x": True}]
    assert support.combine(stored, CONTRADICTED) == (NEUTRAL, "contrast")
    fresh = support.local_checks("這款飲料含咖啡因", "這款飲料無咖啡因，不是低咖啡因")
    assert not any(c.get("quote_contrast_x") for c in fresh)


@pytest.mark.parametrize(
    "a, b",
    [
        ("這款飲料無糖。", "這款飲料不含糖。"),
        ("他一直在月台等車。", "他始終在月台等車。"),
        ("票價是一百二十元。", "票價是 120 元。"),
        ("票價是一百二十元。", "票價是 150 元。"),
        ("藥每天吃 5 毫克。", "藥每月吃 5 毫克。"),
    ],
)
def test_no_local_check_keeps_two_sources_from_the_model(tmp_path, a, b):
    library, store, _ids, x, _y = _two(tmp_path, a=a, b=b)
    asked = contradictions.to_ask(store, x.region_ids[0])
    assert len(asked) == 2 and all(c.counter_count == 0 for c in store.list())
    write = contradictions.writer(store, library)
    for row in asked:
        write(row, NEUTRAL, "p/m")
    kept = [json.loads(line) for line in store.file.read_text(encoding="utf-8").splitlines()]
    counters = {e["id"] for op in kept for e in op["claim_evidence"] if e["side"] == "counter"}
    checks = [c for op in kept for s in op["claim_support"] if s["evidence_id"] in counters for c in s["checks"]]
    assert len(counters) == 2 and not support.firm(checks)
    assert all(c.counter_count == 0 for c in store.list())


@pytest.mark.parametrize(
    "claim, quote",
    [
        ("大家一起討論", "大家共同討論"),
        ("大家一起討論配方。", "大家共同討論配方。"),
        ("大家一起討論 3 個方案。", "大家共同討論 3 個方案。"),
        ("成員一起成長。", "成員在 2024 年共同成長。"),
        ("早起是一件重要的事。", "早起這件事很重要。"),
    ],
)
def test_together_and_a_thing_pass_the_citation_check(claim, quote):
    assert numbers.missing(claim, quote) == []


@pytest.mark.parametrize(
    "claim, quote",
    [
        ("買了一件衣服", "買了五個衣服"),
        ("買了一件衣服", "買了好幾個衣服"),
        ("買了一件衣服", "買了 2000 個衣服"),
        ("買了一件衣服和五個杯子", "買了五個衣服和五個杯子"),
        ("買了一件衣服", "衣服買了五個"),
        ("只有一種方法", "方法有五個"),
        ("今年有一起爆炸。", "今年爆炸了兩次。"),
        ("今年有一起爆炸。", "今年多次爆炸。"),
        ("共有一起。", "共有 3 件。"),
        ("新車一起上路。", "新車兩起上路。"),
        ("星期一起營業", "星期日起營業"),
        ("週一起營業", "週日起營業"),
        ("這是同一起事故", "這是事故"),
    ],
)
def test_another_measure_word_or_label_does_not_let_a_count_pass(claim, quote):
    assert numbers.missing(claim, quote)
    assert _label(claim, quote) == (NEUTRAL, "numbers")
    assert _label(claim, quote, model=CONTRADICTED) == (CONTRADICTED, "model")
