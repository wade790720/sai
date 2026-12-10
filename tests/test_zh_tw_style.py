"""Every prompt that writes zh-TW for the person carries the one shared style rule; English prompts do not."""

from __future__ import annotations

from collections.abc import Callable

import pytest

from sai.runtime import essence, letter, self_document, weekly
from sai.runtime.context import LANGUAGE_LINE, ContextAssembler
from sai.runtime.personal_context import PersonalContextStore
from sai.runtime.schema import SaiRequest
from sai.runtime.self_portrait.inputs import system_prompt as portrait_system
from sai.runtime.session import ConversationSession
from sai.runtime.zh_tw_style import ZH_TW_PROSE_STYLE
from tests.timing import LINEAR_8X, growth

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


@pytest.mark.parametrize(
    "text, said",
    [
        ("What hydration does the country loaf use?", True),
        ("Quelle hydratation ?", True),
        ("Why does `df.head()` print nothing?", True),
        ("I tried feeding the starter twice a day; why does it still smell sour?", True),
        ("What is the difference between == and is in Python?", True),
        ("Is x = 5 a sensible default here?", True),
        ("How do I use {name} placeholders in templates?", True),
        ("Error: what does this message in my notes mean?", True),
        ("how do I reset my password", True),
        ("git rebase or merge?", True),
        ("make sure the loaf rises", True),
        ("poetry about the sea, please", True),
        ("brew coffee at home", True),
        ("node is down again", True),
        ("helm of the ship", True),
        ("bun recipe for dinner", True),
        ("scoop of ice cream please", True),
        ("cargo ship tracking please", True),
        ("python is better than ruby for scripting", True),
        ("git rebase vs merge, which one should I use", True),
        ("docker or podman for a home lab", True),
        ("> node modules are huge", True),
        ("這條麵包的含水量是多少？", False),
        ("Brindle Hollow 的含水量是多少？", False),
        ("12 + 30 = ?", False),
        ("https://example.com/article/123", False),
        ("const total = items.reduce((a, b) => a + b, 0);", False),
        ("```\nraise ValueError(bad input)\n```", False),
        ("TypeError: x is undefined", False),
        ('Traceback (most recent call last):\n  File "app.py", line 3, in <module>\nKeyError: name', False),
        ("report_q3.xlsx", False),
        (r"C:\Users\me\notes\draft.md", False),
        ("ok", False),
        ("npm install react", False),
        ("$ pip install requests", False),
        ("git push origin main", False),
        ("docker compose up", False),
        ("npm install react\ngit commit -m first", False),
        ("cd my-app", False),
        ("ls -la", False),
        ("python -m venv .venv", False),
        ("sudo apt update && sudo apt upgrade", False),
        ("git add .", False),
        ("npm i react", False),
        ("npm i", False),
        ("pnpm i", False),
        # known limit: a lowercase line led by a listed program, with no function word or punctuation, is a command
        ("git blame shows nothing", False),
        ('git commit -m "fix the bug in the login form"', False),
    ],
)
def test_a_message_not_in_chinese_ends_with_the_language_rule(text: str, said: bool) -> None:
    prompt = ContextAssembler().assemble(SaiRequest(input=text), ConversationSession()).prompt
    assert prompt.endswith(f"USER: {text}\n\n{LANGUAGE_LINE}" if said else f"USER: {text}")


def test_a_declared_language_in_personal_context_keeps_its_place() -> None:
    pc = PersonalContextStore(persist=False)
    pc.create(category="LANGUAGE", title="回答語言", content="一律用繁體中文回答", workspace_id="ws")
    text = "What does my library say about sourdough hydration?"
    prompt = (
        ContextAssembler(personal_context=pc, workspace_id="ws")
        .assemble(SaiRequest(input=text), ConversationSession())
        .prompt
    )
    assert "一律用繁體中文回答" in prompt and LANGUAGE_LINE not in prompt


@pytest.mark.parametrize(
    "message",
    [lambda n: "a" * n, lambda n: "hello world\n" + " \n" * (n // 2), lambda n: "\n" * n + "x"],
    ids=["one long word", "blank lines", "leading newlines"],
)
def test_a_long_message_does_not_stall_the_language_check(message: Callable[[int], str]) -> None:
    assembler, session = ContextAssembler(), ConversationSession()  # built once: building takes longer than the scan

    def assemble(text: str) -> None:
        assembler.assemble(SaiRequest(input=text), session)

    ratio, small, large = growth(assemble, message(10_000), message(80_000))
    assert ratio < LINEAR_8X, f"{small:.4f}s -> {large:.4f}s (x{ratio:.1f})"
