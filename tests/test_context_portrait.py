"""ADR-120 point 6: the digest of 「Sai 認識的你」 in every chat turn."""

from __future__ import annotations

from typing import Any

from sai.runtime.about_you import PORTRAIT_ENABLED
from sai.runtime.context import GROUNDING_OWN_KNOWLEDGE, GROUNDING_PORTRAIT_BACKGROUND, RELEVANCE_LINE
from sai.runtime.core import SaiCore
from sai.runtime.schema import SaiRequest
from sai.runtime.self_portrait import (
    AUTHOR_SAI,
    AUTHOR_USER,
    CONTEXT_CHARS,
    CONTEXT_HEADER,
    KIND_SAI_RUN,
    Cite,
    PortraitVersion,
    Proposal,
    Section,
    Sentence,
)
from tests.test_self_portrait import WS, item, say, stores  # noqa: F401 — the fixture

QUESTION = "請推薦一部電影"  # no word in common with anything below


def _version(stores: dict[str, Any], sections: tuple[Section, ...]) -> PortraitVersion:
    v = PortraitVersion(tenant_id=WS, version=1, kind=KIND_SAI_RUN, locale="zh-TW", title="t", sections=sections,
                        cursor=None, input_digest="")
    return stores["portrait"].append_version(v)


def _s(text: str, *cites: Cite) -> Sentence:
    return Sentence(f"sen_{abs(hash(text)) % 10**8:08d}", text, cites, "CONFIRMED")


def _article(stores: dict[str, Any]) -> dict[str, Any]:
    settled = item(stores, "沉澱", "決策前需要時間沉澱")
    guess = item(stores, "內向", "可能偏內向", guess=True)
    _, msg = say(stores, "我在學陶藝")
    pc, g = Cite("pc", id=settled.id), Cite("pc", id=guess.id)
    m = Cite("msg", id=msg.id, thread_id=msg.thread_id)
    page = Cite("page", version_id="ayn_x", quote="我喜歡登山")
    _version(stores, (
        Section("sec_a", "工作", AUTHOR_SAI, 1, (_s("對話句一。", m), _s("確認句一。", pc), _s("推測句。", g),
                                                _s("你寫到：登山。", page), _s("確認句二。", pc))),
        Section("sec_b", "自己", AUTHOR_USER, 1, (), "使用者寫的段落。",
                Proposal("自己", "提案文字。", "k", 1)),
    ))
    return {"settled": settled, "guess": guess, "msg": msg}


def _prompt(core: SaiCore, text: str = QUESTION):
    return core.assembler.assemble(SaiRequest(input=text), core.session)


def test_the_digest_goes_in_without_a_word_match_in_order_and_without_cites(stores):  # noqa: F811
    _article(stores)
    core = SaiCore(prefer_mock=True, development_mode=True, workspace_id=WS, **stores)
    assembled = _prompt(core)
    block = assembled.prompt.split(CONTEXT_HEADER + "\n", 1)[1].split("\n\n", 1)[0]
    assert block.splitlines() == ["使用者寫的段落。", "確認句一。", "確認句二。", "對話句一。"]
    assert assembled.portrait_used["chars"] == len("\n".join(block.splitlines()))
    assert assembled.portrait_used["version_id"].startswith("por_")
    for absent in ("推測句", "登山", "提案文字", "ctx_", "msg_", "[c1]"):
        assert absent not in block
    assert RELEVANCE_LINE in assembled.prompt


def test_the_digest_stays_within_1000_characters_dropping_whole_pieces_from_the_end(stores):  # noqa: F811
    settled = item(stores, "沉澱", "決策前需要時間沉澱")
    pc = Cite("pc", id=settled.id)
    _version(stores, (Section("sec_a", "h", AUTHOR_SAI, 1, tuple(_s(f"{n:02d}" + "句" * 150 + "。", pc)
                                                                   for n in range(8))),))
    core = SaiCore(prefer_mock=True, development_mode=True, workspace_id=WS, **stores)
    assembled = _prompt(core)
    block = assembled.prompt.split(CONTEXT_HEADER + "\n", 1)[1].split("\n\n", 1)[0]
    lines = block.splitlines()
    assert len("\n".join(lines)) <= CONTEXT_CHARS and [line[:2] for line in lines] == ["00", "01", "02", "03", "04", "05"]
    assert all(line.endswith("。") for line in lines)


def test_one_long_section_of_the_person_is_cut_to_the_limit(stores):  # noqa: F811
    _version(stores, (Section("sec_b", "h", AUTHOR_USER, 1, (), "長" * 1500),))
    core = SaiCore(prefer_mock=True, development_mode=True, workspace_id=WS, **stores)
    assembled = _prompt(core)
    assert assembled.portrait_used["chars"] == CONTEXT_CHARS and "長" * 999 + "…" in assembled.prompt


def test_a_deleted_chat_leaves_the_digest_at_once(stores):  # noqa: F811
    refs = _article(stores)
    core = SaiCore(prefer_mock=True, development_mode=True, workspace_id=WS, **stores)
    core.delete_thread(refs["msg"].thread_id)
    assert "對話句一" not in _prompt(core).prompt


def test_switch_off_leaves_the_digest_out(stores):  # noqa: F811
    _article(stores)
    stores["about_you"].set_setting(WS, PORTRAIT_ENABLED, False)
    core = SaiCore(prefer_mock=True, development_mode=True, workspace_id=WS, **stores)
    assembled = _prompt(core)
    assert CONTEXT_HEADER not in assembled.prompt and assembled.portrait_used is None
    assert RELEVANCE_LINE not in assembled.prompt


def test_the_digest_is_not_something_found_for_the_question(stores):  # noqa: F811
    """ADR-110 point 4: with only the digest, the model still answers from its own knowledge."""
    _version(stores, (Section("sec_b", "h", AUTHOR_USER, 1, (), "使用者寫的段落。"),))
    core = SaiCore(prefer_mock=True, development_mode=True, workspace_id=WS, **stores)
    assembled = _prompt(core)
    assert "使用者寫的段落。" in assembled.prompt and GROUNDING_OWN_KNOWLEDGE in assembled.system
    # The own-knowledge text says no user data is here, so one more clause names the digest as background only.
    assert GROUNDING_PORTRAIT_BACKGROUND in assembled.system
    stores["about_you"].set_setting(WS, PORTRAIT_ENABLED, False)
    assert GROUNDING_PORTRAIT_BACKGROUND not in _prompt(core).system


def test_cite_markers_never_reach_the_digest(stores):  # noqa: F811
    settled = item(stores, "沉澱", "決策前需要時間沉澱")
    pc = Cite("pc", id=settled.id)
    _version(stores, (Section("sec_a", "h", AUTHOR_SAI, 1, (_s("確認句（c1、p3）。", pc), _s("另一句[c1, m2]。", pc),
                                                            _s("第三句【m2】。", pc))),))
    core = SaiCore(prefer_mock=True, development_mode=True, workspace_id=WS, **stores)
    block = _prompt(core).prompt.split(CONTEXT_HEADER + "\n", 1)[1].split("\n\n", 1)[0]
    assert block.splitlines() == ["確認句。", "另一句。", "第三句。"]


def test_a_chat_turn_records_that_it_carried_the_digest(stores):  # noqa: F811
    _article(stores)
    core = SaiCore(prefer_mock=True, development_mode=True, workspace_id=WS, **stores)
    response, _ = core.chat(SaiRequest(input=QUESTION))
    assert response.metadata["portrait_used"]["version_id"].startswith("por_")
    saved = next(m for m in core.conversations.all_messages(WS) if m.run_id == response.run_id)
    assert saved.metadata["portrait_used"] == response.metadata["portrait_used"]
    stores["about_you"].set_setting(WS, PORTRAIT_ENABLED, False)
    assert "portrait_used" not in core.chat(SaiRequest(input=QUESTION))[0].metadata
