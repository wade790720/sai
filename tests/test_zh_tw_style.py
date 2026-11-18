"""Every prompt that writes zh-TW for the person carries the one shared style rule; English prompts do not."""

from __future__ import annotations

import pytest

from sai.runtime import essence, letter, self_document, weekly
from sai.runtime.context import ContextAssembler
from sai.runtime.schema import SaiRequest
from sai.runtime.self_portrait.inputs import system_prompt as portrait_system
from sai.runtime.session import ConversationSession
from sai.runtime.zh_tw_style import ZH_TW_PROSE_STYLE

pytestmark = pytest.mark.quick


def test_rule_holds_the_owner_punctuation_rules() -> None:
    for must in ("full-width", "「、」", "no space after 「。」", "「／」", "「：」", "「我」", "long dash", "verbatim"):
        assert must in ZH_TW_PROSE_STYLE, must


@pytest.mark.parametrize(
    "name, prompt",
    [
        ("chat", lambda: ContextAssembler().assemble(SaiRequest(input="你好"), ConversationSession()).system),
        ("letter", lambda: letter.SYSTEM),
        ("weekly", lambda: weekly.SYSTEM),
        ("self document narrative", lambda: self_document.NARRATIVE_SYSTEM),
        ("self portrait zh-TW", lambda: portrait_system("zh-TW")),
        ("essence zh-TW", lambda: essence.ESSENCE_SYSTEM + essence.language_rule("zh-TW")),
        ("essence, language of the question", lambda: essence.ESSENCE_SYSTEM + essence.language_rule(None)),
    ],
)
def test_every_zh_tw_prompt_carries_the_rule(name: str, prompt) -> None:
    assert ZH_TW_PROSE_STYLE in prompt(), name


def test_english_only_prompts_leave_it_out() -> None:
    assert ZH_TW_PROSE_STYLE not in portrait_system("en")
    assert ZH_TW_PROSE_STYLE not in essence.language_rule("en")
