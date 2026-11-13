"""The refine fixtures, the clear-structure rule and the scripted rubric items. No model."""

from __future__ import annotations

from sai.knowledge.ingestion.normalize import normalize_text
from sai.knowledge.ingestion.segment import segment_text
from sai.runtime.understand import windows
from scripts import refine_eval as ev
from sai.runtime.refine_structure import has_clear_structure, structure_counts


def _segments(name: str) -> list[dict]:
    text = (ev.FIXTURES / name).read_text(encoding="utf-8")
    return [{"id": s.id, "text": s.text, "heading": s.heading} for s in segment_text(normalize_text(text), source_ref="t")]


def test_rule_splits_the_fixtures():
    for name, kind in ev.KINDS.items():
        assert has_clear_structure(_segments(name)) is (kind == "finished"), name


def test_two_messy_fixtures_span_two_windows():
    multi = [n for n, k in ev.KINDS.items() if k == "messy" and len(windows(_segments(n))) >= 2]
    assert len(multi) >= 2


def _refine2(cited: bool = True) -> dict:
    cite = [1] if cited else []
    return {
        "key_points": [{"text": f"重點{i}", "citations": cite, "label": "ok" if cited else "INSUFFICIENT"} for i in range(3)],
        "body": {"sections": [
            {"heading": "現況", "blocks": [
                {"kind": "paragraph", "text": "營收少了 71 萬元。[1]", "citations": [1]},
                {"kind": "table", "header_rows": 1, "rows": [{"cells": ["年度", "合計"], "citations": [2]},
                                                           {"cells": ["2023", "450"], "citations": [2]}]},
            ]},
            {"heading": "方案", "blocks": [{"kind": "list", "items": [{"text": "每月一本書", "citations": [3]}]}]},
            {"heading": "時程", "blocks": [{"kind": "paragraph", "text": "一月開始。[4]", "citations": [4]}]},
        ]},
    }


def test_scripted_items_on_a_refine2_draft():
    source = {"chars": 100, "headings": 3, "lists": 1, "list_items": 1, "tables": 1, "table_rows": 3}
    assert ev.structure_kept(source, _refine2())["pass"]
    assert not ev.structure_kept(source, {"body": {"paragraphs": [{"text": "一段。[1]"}]}})["pass"]
    assert ev.key_points(_refine2())["score"] == 2
    assert ev.key_points(_refine2(cited=False))["score"] == 1
    assert ev.key_points({"body": {"paragraphs": []}})["score"] == 0


def test_new_facts_flags_numbers_and_names():
    got = ev.new_facts("營收少了 71 萬元。", "營收少了 72 萬元，Notion 說「大成功」。[1]")
    assert not got["pass"] and got["numbers"] and "71" not in " ".join(got["numbers"])
    assert got["latin"] == ["Notion"] and got["quoted"] == ["大成功"]
    assert ev.new_facts("營收少了 71 萬元。", "營收少了 71 萬元。[1]")["pass"]


def test_counts_tables_and_loose_lists():
    segs = [{"text": "- 一", "heading": "甲"}, {"text": "- 二", "heading": "甲"},
            {"text": "| a | b |\n|---|---|\n| 1 | 2 |", "heading": "乙"}]
    got = structure_counts(segs)
    assert (got["headings"], got["lists"], got["list_items"], got["tables"], got["table_rows"]) == (2, 1, 2, 1, 2)


def test_finished_fixtures_are_skipped_with_an_outline():
    from sai.runtime.refine_structure import skipped

    for name, kind in ev.KINDS.items():
        got = skipped(_segments(name))
        if kind == "messy":
            assert got is None, name
            continue
        assert got["mode"] == "skipped" and got["calls"] == [] and got["rule"]["sections_per_1k"] >= 1.0
        source = structure_counts(_segments(name))
        assert len(got["outline"]) == source["headings"] and all(o["segment_id"] for o in got["outline"])
        assert ev.structure_kept(source, got)["pass"] and ev.key_points(got)["score"] == 2


def _probe(text: str) -> list[dict]:
    return [{"id": s.id, "text": s.text, "heading": s.heading} for s in segment_text(normalize_text(text), source_ref="p")]


def test_short_headings_are_not_structure():
    """Date, speaker and topic lines written as headings sit over a line or two: not a finished document."""
    from sai.runtime.refine_structure import skipped

    daily = "\n\n".join(f"## 11/{d}\n\n- 買菜\n- 回信給阿明\n今天好累" for d in range(3, 12))
    speakers = "\n\n".join(f"# {n} 10:0{i}\n\n嗯對，我覺得可以，下週再說。" for i, n in enumerate(["小王", "小李", "小王", "小陳", "小李", "小王"]))
    chat = "\n\n".join(f"# 團購 {i}\n\n+1 我要兩盒" for i in range(8))
    for text in (daily, speakers, chat):
        assert not has_clear_structure(_probe(text)) and skipped(_probe(text)) is None
    assert not has_clear_structure(_segments("daily_notes.md"))


def test_a_finished_fixture_sits_in_the_real_density_range():
    from sai.runtime.refine_structure import sections_per_1k

    density = sections_per_1k(structure_counts(_segments("finished_policy.md")))
    assert 2.0 <= density <= 4.0 and has_clear_structure(_segments("finished_policy.md"))


DIARY_DAY = ("今天又是忙到很晚，早上本來想去跑步但是下雨就沒去，中午跟同事吃了拉麵，下午開了兩個會，"
             "其中一個其實可以用一封信解決，晚上回家看了一點書就睡著了，明天希望可以早點起床。")


def test_long_dated_diary_is_not_structure():
    text = "\n\n".join(f"# 11/{d}\n\n{DIARY_DAY}" for d in range(1, 8))
    assert not has_clear_structure(_probe(text))


def test_chat_with_speaker_headings_and_long_messages_is_not_structure():
    message = "我覺得這個方案可以再想一下，因為預算的部分還沒有跟老闆確認，而且時間上可能有點趕，要不要先約下週二再討論一次，順便把廠商的報價也帶來？"
    text = "\n\n".join(f"# {who} 21:{m:02d}\n\n{message}" for m, who in enumerate(["阿明", "小美", "阿明", "大雄", "小美", "阿明"]))
    assert not has_clear_structure(_probe(text))


def test_agenda_minutes_with_four_bullets_per_item_are_not_structure():
    item = "- 負責人：小林\n- 期限：下週五\n- 目前進度：已完成初稿，等待回覆\n- 備註：需要再確認預算與場地"
    text = "\n\n".join(f"## 議題{n}\n\n{item}" for n in "一二三四五六")
    assert not has_clear_structure(_probe(text))


def test_new_facts_compares_whole_numbers():
    source = "報名共 15 人，預算三百萬元，2027 年開始。"
    for draft in ("報名共 5 人。", "預算百萬元。", "有 2 人缺席。"):
        assert not ev.new_facts(source, draft)["pass"], draft
    assert ev.new_facts(source, "報名共 15 人，預算三百萬元，2027 年開始。")["pass"]


SECTION = ("這一段說明本節的做法。我們先列出現況，再說明為什麼要調整，最後寫下負責的人和完成的期限。"
           "如果期限內無法完成，負責人要在週會上說明原因，並提出新的期限，讓大家知道進度。"
           "所有的調整都會記在共用的表單裡，每週五下午由組長檢查一次。")


def test_body_per_heading_alone_rejects_a_near_line_source():
    """About 139 body characters per heading at density 7.2: only the 150-character minimum catches it."""
    from sai.runtime.refine_structure import body_per_heading, sections_per_1k

    text = "\n\n".join(f"## 第{n}節：本季營運調整的做法與時程\n\n{SECTION}組長確認以後，會在群組回覆一句已確認，大家就可以開始。"
                       for n in "一二三四五六")
    counts = structure_counts(_probe(text))
    assert 1.0 <= sections_per_1k(counts) <= 8.0 and 80 <= body_per_heading(counts) < 150
    assert not has_clear_structure(_probe(text))


def test_density_cap_alone_rejects_a_near_line_source():
    """About 153 body characters per section, each with a small table: only the density cap of 8 catches it."""
    from sai.runtime.refine_structure import body_per_heading, sections_per_1k

    table = "| 項目 | 數量 |\n|---|---|\n| 甲 | 3 |\n| 乙 | 5 |"
    text = "\n\n".join(f"## 第{n}節\n\n{SECTION}\n\n{table}" for n in "一二三四五六")
    counts = structure_counts(_probe(text))
    assert body_per_heading(counts) >= 150 and sections_per_1k(counts) > 8.0
    assert not has_clear_structure(_probe(text))


def test_replay_answers_each_call_by_its_phase():
    """SAI-420: stored answers come back by phase: the outline, a section, or a window; a bad row is never replayed."""
    from types import SimpleNamespace

    rows = [{"phase": p, "text": p} for p in ("outline", "section:1", "window:1")] + [
        {"phase": "window:0", "text": "bad", "bad": True}, {"phase": "window:0", "text": "window:0"}]
    router = ev.ReplayRouter(rows)

    def ask(prompt: str) -> str:
        return router.generate_request(SimpleNamespace(prompt=prompt)).text

    assert ask("OUTLINE\n\n[segment.0001] x") == "outline"
    assert ask("PART 2 OF 3\nSection heading: 電梯\nRefine") == "section:1"
    assert ask("PART 2 OF 2\nRefine") == "window:1"
    assert ask("PART 1 OF 2\nRefine") == "window:0"
