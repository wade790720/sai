"""SAI-231: weak negation, claims past one support call, quantifiers, and the 一 of 一起."""

from __future__ import annotations

import json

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
    store, now = _store(tmp_path), support.local_checks
    assert support.sentence_around(source, quote) == quote
    with monkeypatch.context() as old:
        if stored_by != support.SUPPORT_VERSION:
            old.setattr(support, "SUPPORT_VERSION", stored_by)
            old.setattr(support, "local_checks", lambda c, q, context=None, new=True: now(c, q, context, new=False))
        made = store.propose(claim, [_ref("s1", quote, context=quote)], [OK])
    row = store.get(made.id)[0]
    assert (row.support[0].support_label, row.support[0].counted, row.counter_count) == (NEUTRAL, "quote_only", 0)
    assert [r["text"] for r in store.to_check("dom_a")] == [claim]
    answered = store.set_support(row.support[0].id, ENTAILED, "p/m", support.SUPPORT_VERSION)
    assert (answered.support[0].support_label, answered.support_count, answered.counter_count) == (ENTAILED, 1, 0)


def test_a_new_rule_never_stays_firm_where_the_older_rules_were_not():
    after = [
        {"check": "negation", "result": "fail", "label": CONTRADICTED},
        {"check": "numbers", "result": "fail", "label": NEUTRAL},
    ]
    assert [c.get("uncertain") for c in support._settle(after, list)] == [True, True]
    assert support._settle(after, lambda: after[:1]) == after


SOURCES = [
    ("這款飲料無糖。", "這款飲料含糖。"),
    ("配方使用無鹽奶油。", "配方使用加鹽奶油。"),
    ("協會是非營利組織。", "協會是營利組織。"),
    ("本公司是非營利組織。", "本公司是營利組織。"),
]


@pytest.mark.parametrize("a, b", SOURCES)
def test_two_sources_a_weak_cue_sets_apart_are_listed_for_a_model_and_only_its_answer_counts(tmp_path, a, b):
    library, store, _ids, x, _y = _two(tmp_path, a=a, b=b)
    assert contradictions.record_local(library) == {"written": 0, "time": 0, "condition": 0, "wording": 0}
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
def test_another_percentage_still_contradicts_beside_a_period_or_a_share_word(claim, quote):
    assert _label(claim, quote) == (CONTRADICTED, "numbers")
    assert _label(claim, quote, model=ENTAILED) == (CONTRADICTED, "numbers")


def test_a_percentage_contradiction_beside_a_period_is_still_written_as_counter_evidence(tmp_path):
    library, *_ = _two(tmp_path, a=PERIODS[0][0], b=PERIODS[0][1])
    assert contradictions.record_local(library)["written"] == 2


@pytest.mark.parametrize(
    "claim, quote",
    [
        ("20% of users left.", "About a fifth of the users left, and 30% of staff left."),
        ("20% 的會員續約。", "五分之一的會員續約，30% 的員工離職。"),
        ("20% 的會員續約。", "兩成會員續約，30% 的員工離職。"),
        ("50% of users renewed.", "40% of users renewed, half of them in May."),
    ],
)
def test_the_claims_percentage_as_a_share_in_words_leaves_the_pair_to_a_model(claim, quote):
    checks = support.local_checks(claim, quote)
    assert not support.firm(checks) and support.combine(checks) == (NEUTRAL, "numbers")
    assert support.combine(checks, ENTAILED) == (ENTAILED, "model")
    assert support.combine(checks, CONTRADICTED) == (CONTRADICTED, "model")


@pytest.mark.parametrize(
    "claim, quote",
    [
        ("Sleep matters for recovery.", "Sleep matters most for recovery."),
        ("What matters is sleep.", "What matters most is sleep."),
        ("Price matters to buyers.", "Price matters most to buyers."),
        ("This tool helps when the file is large.", "This tool helps most when the file is large."),
        (
            "Taichung is the second city of Taiwan by population.",
            "Taichung is the second most populous city of Taiwan.",
        ),
        ("Women prefer tea.", "Most women prefer tea."),
        ("會員會提早續約。", "大多數會員會提早續約。"),
    ],
)
def test_an_added_hedge_word_never_closes_a_pair_to_the_model(claim, quote):
    checks = support.local_checks(claim, quote)
    assert not support.firm(checks) and support.to_ask(
        [{"citations": [{"quote": quote}], "support": {"checks": checks}}]
    )
    assert support.combine(checks, ENTAILED) == (ENTAILED, "model")


def test_a_hedge_known_before_still_fails_firmly():
    assert _label("Users prefer tea.", "Users probably prefer tea.", model=ENTAILED) == (NEUTRAL, "hedge")


def test_every_firm_verdict_is_one_the_older_rules_give():
    listed = support_differential.read_pairs(support_differential.FIXTURE) + support_differential.perturbed()
    firm_now = 0
    for _kind, _gold, a, b, source in listed:
        for claim, quote, text in ((a, b, source), (b, a, a if source == b else "")):
            context = support.sentence_around(text, quote) if text else None
            after = support.local_checks(claim, quote, context)
            if support.firm(after):
                firm_now += 1
                before = support._checks(claim, quote, context, new=False)
                assert support.firm(before) and support.combine(before)[0] == support.combine(after)[0], (claim, quote)
    assert len(listed) > 250 and firm_now > 100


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
        ("他一直在等。", "他始終在等。"),
    ],
)
def test_the_citation_check_reads_every_one_as_a_number_and_the_support_check_asks_a_model(claim, quote):
    assert numbers.missing(claim, quote)
    assert not support.firm(support.local_checks(claim, quote))


@pytest.mark.parametrize(
    "claim, quote",
    [
        ("今年有一起爆炸。", "今年爆炸了兩次。"),
        ("今年通報一起個資外洩。", "今年通報個資外洩共 5 次。"),
        ("今年通報一起個資外洩。", "今年個資外洩通報 5 次。"),
        ("本季完成一起收購。", "本季完成 3 收購案。"),
        ("共有一起。", "共有 3 件。"),
        ("大家一起討論配方。", "大家共同討論配方。"),
        ("新車一起上路。", "新車兩起上路。"),
    ],
)
def test_yi_qi_is_read_as_a_number_as_it_was(claim, quote):
    assert numbers.missing(claim, quote)
    assert _label(claim, quote, model=ENTAILED) == (NEUTRAL, "numbers")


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


def test_evidence_no_call_reached_stays_counted_as_unchecked(tmp_path, monkeypatch):
    _library, store, region_id = _region_with_claim(tmp_path)
    (row,) = store.to_check(region_id)
    rows = [{**row, "id": f"e{i}"} for i in range(claim_check.BATCH)] + [row]
    monkeypatch.setattr(store, "to_check", lambda _region: rows)
    monkeypatch.setattr(store, "set_support", lambda *a: None)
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
    assert claims[0]["support_label"] == CONTRADICTED and support.counts(claims)["not_checked"] == 0


def test_the_consent_preview_counts_every_call_past_sixty_claims(tmp_path, monkeypatch):
    _library, store, region_id = _region_with_claim(tmp_path)
    (row,) = store.to_check(region_id)
    monkeypatch.setattr(store, "to_check", lambda _region: [{**row, "id": f"e{i}"} for i in range(65)])
    monkeypatch.setattr(store, "set_support", lambda *a: None)
    router = FakeRouter(_labels(ENTAILED))
    view = claim_check.preview(store, router, ROUTE, region_id)
    assert (view["evidence"], view["calls"], router.requests) == (65, 7, [])
    out = claim_check.run(store, router, ROUTE, {"region_id": region_id, "consent": _consent(view)})
    assert len(router.requests) == view["calls"] and (out["asked"], out["labelled"]) == (65, 65)


@pytest.mark.parametrize(
    "claim, quote",
    [
        ("A fifth of users left.", "20% of users left."),
        ("One fifth of users left.", "20 percent of users left."),
        ("20% of users left.", "A fifth of users left and 30% of staff left."),
        ("A fifth of users renewed early.", "Of 500 users, 20% renewed early."),
        ("20% of users renewed early.", "Of 500 users, 20% renewed early."),
        ("Half of the users left.", "50% of the users left."),
    ],
)
def test_a_share_matches_its_percentage(claim, quote):
    assert _label(claim, quote) == (UNCHECKED, None)
    assert _label(claim, quote, model=ENTAILED) == (ENTAILED, "model")


@pytest.mark.parametrize(
    "claim, quote",
    [
        ("A fifth of users left.", "30% of users left."),
        ("A fifth of users left.", "120% of users left."),
        ("The fifth of ten users left.", "20% of ten users left."),
        ("A fifth user left.", "20% of users left."),
        ("A third of users left.", "30% of users left."),
        ("A fifth of users left.", "20% of staff left."),
        ("A fifth of the 90 staff left.", "20% of the 40 men left."),
        ("A fifth of users left.", "20% of staff and 30% of users left."),
        ("50% of the budget was spent.", "The second half of the budget was spent."),
        ("First half of the year.", "50% of the year."),
        ("The other half of the class passed.", "50% of the class passed."),
        ("Three and a half of them left.", "Three and 50% of them left."),
        ("A fifth of users left.", "-20% of users left."),
        ("A fifth of users left.", "1.20% of users left."),
        ("The project slipped by a quarter.", "The project slipped by 25%."),
    ],
)
def test_a_share_that_is_not_that_percentage_stays_not_enough(claim, quote):
    assert _label(claim, quote, model=ENTAILED) == (NEUTRAL, "numbers")


@pytest.mark.parametrize(
    "claim, quote, dropped",
    [
        ("Users prefer tea.", "Most users prefer tea.", True),
        ("Women prefer tea.", "Most women prefer tea.", True),
        ("Children sleep well.", "Most children sleep well.", True),
        ("Men prefer tea.", "Most men prefer tea.", True),
        ("Staff prefer tea.", "Most staff prefer tea.", True),
        ("Data is lost.", "Most data is lost.", True),
        ("Work is done.", "Most work is done.", True),
        ("New users prefer tea.", "Most new users prefer tea.", True),
        ("American households own a car.", "Most American households own a car.", True),
        ("Tea suits women.", "Tea suits most women.", True),
        ("Their popular tea sells well.", "Their most popular tea sells well.", False),
        ("The map is useful.", "The map is most useful.", False),
        ("The users prefer tea.", "Most of the users prefer tea.", True),
        ("使用者偏好茶。", "大多數使用者偏好茶。", True),
        ("Most users prefer tea.", "Most users prefer tea.", False),
        ("大多數使用者偏好茶。", "Most users prefer tea.", False),
        ("The majority of users prefer tea.", "Most users prefer tea.", False),
        ("Tea is the main drink.", "Tea is the most famous main drink.", False),
        ("Rest at 20 minutes.", "Rest at most 20 minutes.", False),
        ("委員會採多數決。", "委員會以多數決決定。", False),
        ("會員會提早續約。", "大多數會員會提早續約。", True),
        ("合作夥伴要簽名。", "合約夥伴要簽名。", False),
    ],
)
def test_most_is_a_hedge_a_claim_may_not_drop(claim, quote, dropped):
    assert (_label(claim, quote) == (NEUTRAL, "hedge")) is dropped


@pytest.mark.parametrize(
    "text",
    [
        "他一直在等",
        "雨一直下",
        "一定要準時",
        "這一定是真的",
        "有一些人",
        "這一些資料",
        "意見一致",
        "前後不一致",
        "上週一直下雨",
    ],
)
def test_one_in_a_word_is_no_number_for_the_support_check(text):
    assert numbers.tokens(text, words=True) == [] and numbers.stray(text, words=True) == []
    assert support._quantities(text, as_words=True) == [] and numbers.tokens(text)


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
        assert _label(claim, quote, model=ENTAILED)[0] != ENTAILED
        assert not numbers.values_equal(claim, quote)


@pytest.mark.parametrize("claim, quote", [("計畫一直接通過。", "計畫二通過。"), ("他高一起就住校。", "他高二就住校。")])
def test_a_label_is_compared_when_the_source_writes_another_numeral_in_its_place(claim, quote):
    assert numbers.missing(claim, quote)
    assert _label(claim, quote, model=ENTAILED)[0] != ENTAILED


def test_yi_ban_stays_a_span():
    assert numbers.tokens("一般成人") == ["一般成人"]
    assert numbers.missing("一般成人要睡 8 小時。", "成人要睡 8 小時。") == ["一般成人要"]


@pytest.mark.parametrize(
    "claim, quote, checked_again",
    [
        ("這款飲料無糖", "這款飲料含糖", (ENTAILED, 1, 0)),
        ("成本降低 30%", "成本增加 30%", (CONTRADICTED, 0, 1)),
        ("會員續約", "會員不續約", (CONTRADICTED, 0, 1)),
    ],
)
def test_a_model_verdict_saved_by_support_6_changes_only_in_a_new_check(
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
