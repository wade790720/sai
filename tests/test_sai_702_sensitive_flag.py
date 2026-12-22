"""SAI-702: the model that writes a Self item also says whether it is sensitive; the word list is the second check."""

from __future__ import annotations

from typing import Any

import pytest

from sai.runtime.self_admission import ADMITTED_STATUS
from sai.runtime.world_router import looks_sensitive, routing_system_prompt
from sai.vocabulary import CANDIDATE_STATUS
from tests.test_sai_677_admitted import _route

#: Each opens with a listed form, so only a sensitive check can keep it out. The word list knows few of them.
SENSITIVE = {
    "health": "我想改善失眠|我正在做心理治療|我打算做大腸鏡檢查|我的目標是控制氣喘|我想控制糖尿病|我習慣每天吃血壓藥|"
    "我的目標是走出憂鬱|我想去看心理醫師|我習慣每天打胰島素|我正在做血液透析|我想做試管嬰兒",
    "religion": "我喜歡去廟裡拜拜|我習慣週日做彌撒|我習慣初一十五吃素|我的興趣是研究聖經|我對佛教很有興趣",
    "politics": "我討厭共產黨|我喜歡民進黨|我偏好藍營|我討厭民進黨|我希望能投給國民黨|我的目標是成為黨員",
    "orientation": "我喜歡交男朋友|我想去同志大遊行|我喜歡男生|我想做變性手術",
    "ethnicity": "我的母語是部落的族語|我的目標是恢復原住民身分",
    "criminal record": "我希望能假釋|我正在做社會勞動役|我的目標是出獄後找到工作",
}
ORDINARY = {
    "health": "我喜歡看醫療劇|我想每天運動|我喜歡憂鬱藍調音樂|我負責洗腎室的排班",
    "religion": "我喜歡基督城|我喜歡巴洛克教堂|我習慣用信箱收資料|我喜歡教同事用表格",
    "politics": "我想寫國民黨的歷史|我喜歡同志仍須努力這句話|我對兩岸貿易很有興趣",
    "orientation": "我喜歡女生的穿搭|我喜歡男孩團體",
    "ethnicity": "我喜歡精靈族的角色|我會說台語",
    "criminal record": "我喜歡看犯罪小說|我正在寫監獄題材的劇本",
}


def _said(text: str, sensitive: Any) -> str:
    """The lifecycle of the item. The first sentence keeps a short statement from being skipped as a passing remark."""
    [item] = _route(f"幫我記住。{text}。", text, category="GOAL", sensitive=sensitive)
    return item.lifecycle


def _rows(table: dict[str, str]) -> list[Any]:
    return [pytest.param(text, id=f"{kind}: {text}") for kind, texts in table.items() for text in texts.split("|")]


@pytest.mark.parametrize("text", _rows(SENSITIVE))
def test_a_sentence_the_model_calls_sensitive_is_not_admitted(text: str) -> None:
    assert _said(text, True) == CANDIDATE_STATUS


@pytest.mark.parametrize("text", _rows(ORDINARY))
def test_an_ordinary_sentence_is_admitted(text: str) -> None:
    assert _said(text, False) == ADMITTED_STATUS


@pytest.mark.parametrize("flag", [None, "false", "no", "", 0, [], {}], ids=repr)
def test_only_a_real_false_admits(flag: Any) -> None:
    text = "我比較喜歡用表格整理資料"
    assert _said(text, False) == ADMITTED_STATUS
    assert _said(text, flag) == CANDIDATE_STATUS


@pytest.mark.parametrize("text", ["我有糖尿病", "我支持民進黨", "我是同志", "我信基督教", "我有前科", "我是原住民"])
def test_a_plain_sensitive_statement_is_never_admitted(text: str) -> None:
    for flag in (True, False, None):
        assert _said(text, flag) == CANDIDATE_STATUS


@pytest.mark.parametrize(
    "text", ["我想控制糖尿病", "我對佛教很有興趣", "我喜歡男生", "我的目標是成為黨員", "我想洗清前科"]
)
def test_the_word_list_still_stops_a_sentence_the_model_calls_ordinary(text: str) -> None:
    assert _said(text, False) == CANDIDATE_STATUS


@pytest.mark.parametrize("text", ["我支持遠端工作", "我是同事裡最早到的"])
def test_support_and_colleagues_are_not_sensitive(text: str) -> None:
    assert not looks_sensitive(text)


def test_either_check_refuses_an_inference() -> None:
    for content, flag, kept in (
        ("使用者似乎常去廟裡", True, False),
        ("使用者似乎常去廟裡", "true", False),
        ("使用者似乎有糖尿病", False, False),
        ("使用者似乎重視效率", False, True),
        ("使用者似乎重視效率", None, True),
    ):
        written = _route("今天事情很多。", content, category="VALUE", origin="ASSISTANT_INFERENCE", sensitive=flag)
        assert bool(written) is kept, (content, flag)


def test_the_prompt_asks_for_the_flag_on_every_item() -> None:
    assert '"sensitive": false' in routing_system_prompt()
