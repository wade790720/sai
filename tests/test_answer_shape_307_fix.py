"""SAI-307 fix round: trailer variants, code safety, and the turn paths around the trailer."""

from __future__ import annotations

import pytest

from sai.runtime.answer_shape import source_mix, split_follow_ups
from tests.test_runtime_chat_001_2 import Turns

pytestmark = pytest.mark.quick


@pytest.mark.parametrize("trailer", [
    "**FOLLOW_UPS:** 一二三|四五六",
    "FOLLOW_UPS： 一二三｜四五六",
    "- FOLLOW_UPS: 一二三|四五六",
    "Follow_ups: 一二三|四五六",
    "FOLLOW_UPS:\n- 一二三\n- 四五六",
    "**FOLLOW_UPS**:\n1. 一二三\n2. 四五六",
])
def test_split_cuts_every_trailer_variant(trailer):
    text, qs = split_follow_ups("答案。\n\n" + trailer)
    assert text == "答案。" and qs == ["一二三", "四五六"]


def test_split_cuts_a_marker_at_the_end_of_a_sentence():
    text, qs = split_follow_ups("答案在這裡。FOLLOW_UPS: 一二三|四五六")
    assert text == "答案在這裡。" and qs == ["一二三", "四五六"]


def test_split_leaves_a_marker_inside_code_alone():
    code = "說明：\n\n```\nFOLLOW_UPS: 不是問題\n```\n\n完。"
    assert split_follow_ups(code) == (code, [])
    text, qs = split_follow_ups(code + "\nFOLLOW_UPS: 一二三|四五六")
    assert text == code and qs == ["一二三", "四五六"]
    inline = "寫 `FOLLOW_UPS: x` 就行。"
    assert split_follow_ups(inline) == (inline, [])


def test_split_cuts_only_the_last_trailer_span():
    text, qs = split_follow_ups("甲\nFOLLOW_UPS: 一二三\n\n乙\nFOLLOW_UPS: 四五六|七八九")
    assert text == "甲\nFOLLOW_UPS: 一二三\n\n乙" and qs == ["四五六", "七八九"]


def test_split_keeps_the_original_when_only_a_trailer_is_left():
    only = "FOLLOW_UPS: 一二三|四五六"
    assert split_follow_ups(only) == (only, [])


@pytest.mark.parametrize("counts", [[1, 1, 1], [2, 1], [1, 1, 1, 1], [5, 3, 2, 2]])
def test_legend_percents_add_up_to_100(counts):
    kinds = [{}, {"excerpt": True}, {"read_now": True}]
    cites = []
    for i, n in enumerate(counts):
        cites += [{**kinds[i % 3], "source_id": f"s{i}-{j}", "excerpt_id": f"e{i}-{j}"} for j in range(n)]
    assert sum(p["percent"] for p in source_mix(cites)["parts"]) == 100


def flag_responses(t, monkeypatch, **flags):
    real = t.core.router.generate_request

    def wrapped(request, **kw):
        resp = real(request, **kw)
        for k, v in flags.items():
            setattr(resp, k, v)
        return resp

    monkeypatch.setattr(t.core.router, "generate_request", wrapped)


def test_a_cut_off_answer_gets_no_follow_ups(tmp_path, monkeypatch):
    t = Turns(tmp_path, monkeypatch)
    flag_responses(t, monkeypatch, truncated=True)
    r = t.send("問", "半個答案。\nFOLLOW_UPS: 一二三|四五六")
    assert "FOLLOW_UPS" not in r.text and "follow_ups" not in r.metadata


def test_a_mock_fallback_answer_has_no_source_mix(tmp_path, monkeypatch):
    t = Turns(tmp_path, monkeypatch)
    flag_responses(t, monkeypatch, mock=True)
    r = t.send("問", "答。\nFOLLOW_UPS: 一二三|四五六")
    assert r.development_fallback and "source_mix" not in r.metadata and "follow_ups" not in r.metadata


def test_a_same_key_replay_keeps_the_mix_and_follow_ups(tmp_path, monkeypatch):
    t = Turns(tmp_path, monkeypatch)
    flag_responses(t, monkeypatch, mock=False, provider="real")
    first = t.send("你好嗎？", "我很好。\nFOLLOW_UPS: 你是誰？|你能做什麼？", key="ctid-shape-0001")
    again = t.send("你好嗎？", "NOT USED", key="ctid-shape-0001")
    assert again.metadata["turn"]["replayed"]
    assert again.metadata["source_mix"] == first.metadata["source_mix"]
    assert again.metadata["follow_ups"] == ["你是誰？", "你能做什麼？"]


def test_the_librarian_judges_the_text_without_the_trailer(tmp_path, monkeypatch):
    from sai.runtime import librarian

    t = Turns(tmp_path, monkeypatch)
    t.core.assembler.answer_then_relate = True
    seen: list[str] = []
    monkeypatch.setattr(librarian, "judge", lambda router, q, answer, *a, **k: seen.append(answer) or librarian.skipped("test"))
    monkeypatch.setattr(librarian, "catalogue_rows", lambda catalog: [1])
    t.send("問", "答案。\nFOLLOW_UPS: 一二三|四五六")
    assert seen == ["答案。"]



import pytest as _pytest


@_pytest.mark.parametrize("text", [
    "Set the key follow_ups: 3 in the config.\nThen restart.\nDone.",
    "the field my_follow_ups: true is ignored.",
    "Config:\nfollow_ups_x: true\nsource_mix: false\n\nThat is all.",
])
def test_prose_that_mentions_the_word_is_left_alone(text):
    from sai.runtime.answer_shape import split_follow_ups

    assert split_follow_ups(text) == (text, [])


def test_text_after_the_trailer_stays_in_the_answer():
    from sai.runtime.answer_shape import split_follow_ups

    kept, qs = split_follow_ups("答案。\nFOLLOW_UPS: 甲甲？|乙乙？\n補充一句。")
    assert qs == ["甲甲？", "乙乙？"] and "補充一句。" in kept and "FOLLOW_UPS" not in kept


def test_bullets_under_a_bare_marker_are_the_questions():
    from sai.runtime.answer_shape import split_follow_ups

    kept, qs = split_follow_ups("答案。\n\nFOLLOW_UPS:\n- 甲甲？\n- 乙乙？\n")
    assert kept == "答案。" and qs == ["甲甲？", "乙乙？"]


def test_windows_line_endings_leave_no_stray_character():
    from sai.runtime.answer_shape import split_follow_ups

    assert split_follow_ups("答案。\r\nFOLLOW_UPS: 甲甲？|乙乙？\r\n")[1] == ["甲甲？", "乙乙？"]
