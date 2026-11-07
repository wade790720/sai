"""SAI-307 — the source mix and the follow-ups of one answer come from the turn itself.

The model is the mock with its text scripted per turn; nothing calls a provider.
"""

from __future__ import annotations

import pytest

from sai.runtime.answer_shape import source_mix, split_follow_ups
from tests.test_runtime_chat_001_2 import Turns
from tests.test_answer_shape_307_fix import flag_responses
from tests.test_runtime_chat_003b import up

pytestmark = pytest.mark.quick


def test_split_keeps_valid_questions_and_cuts_the_trailer():
    text, qs = split_follow_ups("答案。\nFOLLOW_UPS: 預算多少？｜下一步是什麼？ | 預算多少？")
    assert text == "答案。" and qs == ["預算多少？", "下一步是什麼？"]


def test_split_drops_citation_markers_and_caps_at_three():
    text, qs = split_follow_ups("答。\nFOLLOW_UPS: 看 [S1]|一二|三三|四四|五五")
    assert "FOLLOW_UPS" not in text and qs == ["一二", "三三", "四四"]


def test_split_without_trailer_is_unchanged():
    assert split_follow_ups("只有答案。") == ("只有答案。", [])


def test_mix_without_citations_is_all_model():
    assert source_mix([]) == {"total": 1, "parts": [{"kind": "model", "count": 1, "share": 1.0, "percent": 100}]}


def test_mix_counts_distinct_cited_sources_by_kind():
    mix = source_mix([
        {"source_id": "a"}, {"source_id": "a"}, {"source_id": "b"},
        {"source_id": "w", "read_now": True}, {"excerpt": True, "excerpt_id": "e"},
    ])
    assert mix["total"] == 4
    assert [(p["kind"], p["count"]) for p in mix["parts"]] == [("library", 2), ("personal", 1), ("web", 1)]
    assert sum(p["share"] for p in mix["parts"]) == pytest.approx(1.0, abs=0.01)


def test_turn_stores_mix_and_follow_ups_and_old_messages_still_load(tmp_path, monkeypatch):
    t = Turns(tmp_path, monkeypatch)
    flag_responses(t, monkeypatch, mock=False, provider="real")
    plain = t.send("你好嗎？", "我很好。\nFOLLOW_UPS: 你是誰？|你能做什麼？")
    assert plain.text == "我很好。"
    assert plain.metadata["source_mix"]["parts"][0]["kind"] == "model"
    assert plain.metadata["follow_ups"] == ["你是誰？", "你能做什麼？"]
    f = up(t.core.attachments, b"Alpha notes: the launch is in March.", "alpha.txt")
    cited = t.send("launch?", "March. [S1]", (f,))
    assert cited.metadata["source_mix"]["parts"] == [{"kind": "personal", "count": 1, "share": 1.0, "percent": 100}]
    assert "follow_ups" not in cited.metadata
    stored = t.core.conversations.list_messages(t.thread)
    assistants = [m for m in stored if m.role == "ASSISTANT"]
    assert assistants[0].metadata["follow_ups"] == ["你是誰？", "你能做什麼？"]
    assert assistants[1].metadata["source_mix"]["total"] == 1


def test_a_message_saved_before_this_field_has_neither(tmp_path):
    from sai.runtime.conversation import ConversationStore

    store = ConversationStore(persist=False)
    th = store.create_thread()
    m = store.append_message(thread_id=th.id, role="ASSISTANT", content="舊的回答", metadata={"citations": []})
    assert "source_mix" not in m.metadata and "follow_ups" not in m.metadata
