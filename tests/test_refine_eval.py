"""The refine fixtures, the clear-structure rule and the scripted rubric items. No model."""

from __future__ import annotations

from sai.knowledge.ingestion.normalize import normalize_text
from sai.knowledge.ingestion.segment import segment_text
from sai.runtime.understand import windows
from scripts import refine_eval as ev
from scripts.refine_structure import has_clear_structure, structure_counts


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
    from scripts.refine_structure import skipped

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
    from scripts.refine_structure import skipped

    daily = "\n\n".join(f"## 11/{d}\n\n- 買菜\n- 回信給阿明\n今天好累" for d in range(3, 12))
    speakers = "\n\n".join(f"# {n} 10:0{i}\n\n嗯對，我覺得可以，下週再說。" for i, n in enumerate(["小王", "小李", "小王", "小陳", "小李", "小王"]))
    chat = "\n\n".join(f"# 團購 {i}\n\n+1 我要兩盒" for i in range(8))
    for text in (daily, speakers, chat):
        assert not has_clear_structure(_probe(text)) and skipped(_probe(text)) is None
    assert not has_clear_structure(_segments("daily_notes.md"))


def test_a_finished_fixture_sits_in_the_real_density_range():
    from scripts.refine_structure import sections_per_1k

    density = sections_per_1k(structure_counts(_segments("finished_policy.md")))
    assert 2.0 <= density <= 4.0 and has_clear_structure(_segments("finished_policy.md"))
