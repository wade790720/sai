"""SAI-605: words that hold a numeral or 別 are read as what they say, so a correct rewording is not lowered."""

from __future__ import annotations

import pytest

from sai.runtime import support
from sai.runtime import understand_numbers as numbers
from sai.runtime.support import CONTRADICTED, ENTAILED, NEUTRAL, UNCHECKED


def _label(claim: str, quote: str, model: str | None = None) -> tuple[str, str | None]:
    """The verdict of the literal rules, which still choose the pairs of two sources (contradictions.py)."""
    return support.combine(support.local_checks(claim, quote, new=False), model)


@pytest.mark.parametrize("text", ["大家參與討論", "人參茶", "一併處理"])
def test_words_hold_no_number(text):
    assert numbers.tokens(text) == [] and numbers.stray(text) == []
    assert support._quantities(text) == []


@pytest.mark.parametrize(
    "claim, quote, missing",
    [
        ("LIVING-002A 是唯讀的。", "這個 client 是唯讀的。", []),
        ("兩者都重要。", "雙方都重要。", []),
        ("先做好一件事。", "先把這件事做好。", []),
        ("記住一段話。", "記住這段話。", []),
        ("這是一種方法。", "這是個方法。", []),
        ("再讀一遍。", "再讀一次就好。", []),
        ("LIVING-002A 需要 3 天完成。", "這個 client 3 天可完成。", ["3天完成"]),
        ("LIVING-002A 在 12 月上線。", "這個 client 在 12 月正式上線。", ["12月上線"]),
        ("LIVING-002A 已完成。", "這個 client 於 2026 年 12 月完成。", []),
        ("COVID-19 讓遠距工作普及。", "新冠疫情在 2020 年讓遠距工作普及。", []),
        ("type-2 糖尿病要注意。", "第二型糖尿病要注意。", []),
        ("Phase-3 試驗成功。", "第三期試驗成功。", []),
    ],
)
def test_a_code_or_a_meaning_a_is_forgiven_when_the_source_has_no_such_count(claim, quote, missing):
    # 3天完成 against 3天可完成 stays missing: the citation check compares plain spans as written.
    assert numbers.missing(claim, quote) == missing
    assert _label(claim, quote, model=ENTAILED) == (ENTAILED, "model")


@pytest.mark.parametrize(
    "text, spans",
    [
        ("一百人參加", ["一百人"]),
        ("約三成的人", ["三成的人"]),
        ("第一件事", ["一件事"]),
        ("壹萬參仟元", ["壹萬參仟元"]),
        ("十一件事", ["十一件事"]),
        ("兩人參加", ["兩人"]),
    ],
)
def test_real_quantities_are_still_read(text, spans):
    assert numbers.tokens(text) == spans


@pytest.mark.parametrize(
    "claim, quote",
    [
        ("大家一併參與討論，兩者都要顧到。", "所有人一起參與討論，兩邊都要顧到。"),
        ("先做好一件事。", "先把這件事做好。"),
        ("別急著給建議。", "不要急著給建議。"),
    ],
)
def test_a_correct_rewording_reaches_the_model(claim, quote):
    assert _label(claim, quote) == (UNCHECKED, None)
    assert _label(claim, quote, model=ENTAILED) == (ENTAILED, "model")


@pytest.mark.parametrize(
    "claim, quote",
    [
        ("一百人參加。", "兩百人參加。"),
        ("約三成的人同意。", "約四成的人同意。"),
        ("用 GPT-5 寫的。", "用 GPT-4 寫的。"),
        ("符合 ISO-9001 標準。", "符合 ISO-14001 標準。"),
        ("sales doubled post-2008.", "sales doubled post-2020."),
        ("a top-10 list", "a top-5 list"),
        ("Windows-11 支援", "Windows-10 支援"),
        ("LIVING-002A 是唯讀的。", "LIVING-003B 是唯讀的。"),
        ("只有一種方法。", "有三種方法。"),
        ("有三種方法。", "只有一種方法。"),
        ("買了一件衣服。", "買了兩件衣服。"),
        ("讀一遍就懂。", "讀三遍才懂。"),
        ("兩者都要。", "三者都要。"),
        ("type-2 diabetes needs insulin.", "type 1 diabetes needs insulin."),
        ("type-2 糖尿病要注意。", "第一型糖尿病要注意。"),
        ("omega-3 脂肪酸有益。", "omega 6 脂肪酸有益。"),
        ("吃維生素 B-12。", "吃維生素 B6。"),
        ("用 GPT-5 寫的。", "用 GPT 4 寫的。"),
        ("用 GPT-5 寫的。", "用 GPT4 寫的。"),
        ("試驗進入 Phase-3。", "試驗進入 Phase 2。"),
        ("Windows-11 支援", "Windows 10 支援"),
        ("sales doubled in early-2020.", "sales doubled in 2021."),
        ("the fy-2023 budget grew", "the 2024 budget grew"),
        ("只有一種方法。", "有很多種方法。"),
        ("只有一種方法。", "有多種方法。"),
        ("只有一種方法。", "方法很多。"),
        ("只有一件事。", "有幾件事。"),
        ("讀一遍就懂。", "讀了好幾遍才懂。"),
        ("Phase-3 trial succeeded.", "The phase two trial succeeded."),
        ("Phase-3 trial succeeded.", "Trial number two succeeded."),
        ("type-2 diabetes is common.", "diabetes type one is common."),
        ("type-2 糖尿病要注意。", "糖尿病類型為 1。"),
    ],
)
def test_real_differences_still_lower_support(claim, quote):
    assert _label(claim, quote) == (NEUTRAL, "numbers")
    assert numbers.missing(claim, quote)


def test_a_real_negation_still_contradicts():
    assert _label("要急著給建議。", "不要急著給建議。", model=ENTAILED) == (CONTRADICTED, "negation")


@pytest.mark.parametrize(
    "claim, quote",
    [
        ("別急著給建議。", "要急著給建議。"),
        ("還別說，他真的來了。", "說真的，他真的來了。"),
        ("別緻的小屋。", "精緻的小屋。"),
        ("辭別在即。", "離開在即。"),
    ],
)
def test_bie_alone_never_makes_a_firm_contradiction(claim, quote):
    assert support._negated(claim) and not support._negated(quote)
    checks = support.local_checks(claim, quote)
    assert not support.firm(checks)
    assert _label(claim, quote) == (NEUTRAL, "negation")


@pytest.mark.parametrize(
    "text, negated",
    [
        ("別急著給建議", True),
        ("你別再說了", True),
        ("老師別急著給建議", True),
        ("千萬別忘了", True),
        ("不要急著給建議", True),
        ("別人急著給建議", False),
        ("特別急著給建議", False),
        ("分別給建議", False),
        ("她與丈夫道別後離開", False),
        ("兩人久別重逢", False),
        ("結果千差萬別", False),
        ("這個設計別出心裁", False),
        ("兩者有別", False),
        ("臨別時他送了一本書", False),
        ("要分門別類", False),
        ("依組別排序", False),
        ("這裡也別有一番風味", False),
        ("他別有用心", False),
        ("依國家別統計", False),
        ("兩者之別在於價格", False),
        ("這很難，更別說三天完成", False),
        ("鑒別在於細節", False),
        ("大家別擔心", True),
    ],
)
def test_bie_negates_only_as_dont(text, negated):
    assert support._negated(text) is negated


@pytest.mark.parametrize(
    "claim, quote",
    [
        ("她與丈夫道別後離開。", "她與丈夫說再見後離開。"),
        ("兩人久別重逢。", "兩人多年後重逢。"),
        ("結果千差萬別。", "結果差異很大。"),
        ("這個設計別出心裁。", "這個設計很新穎。"),
        ("兩者有別。", "兩者不同。"),
        ("臨別時他送了一本書。", "離開時他送了一本書。"),
        ("要分門別類。", "要分類整理。"),
        ("依組別排序。", "依組排序。"),
        ("這裡也別有一番風味。", "這裡也很有風味。"),
        ("依國家別統計。", "依國家統計。"),
        ("兩者之別在於價格。", "兩者的差異在於價格。"),
        ("這很難，更別說三天完成。", "這很難，三天完成更難。"),
        ("鑒別在於細節。", "辨認在於細節。"),
    ],
)
def test_bie_in_a_word_is_no_negation(claim, quote):
    assert _label(claim, quote, model=ENTAILED) != (CONTRADICTED, "negation")


@pytest.mark.parametrize("claim, quote", [("他別無選擇。", "他沒有選擇。"), ("他也別無他法。", "他也沒有其他辦法。")])
def test_bie_wu_against_a_plain_negation_is_no_firm_contradiction(claim, quote):
    assert not support.firm(support.local_checks(claim, quote))
    assert _label(claim, quote, model=ENTAILED) == (ENTAILED, "model")
