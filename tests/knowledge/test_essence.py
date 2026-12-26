"""ESSENCE-SYNTHESIS-001: one reading, cited stances, no files."""

import json
import os
import subprocess
import sys
from pathlib import Path

from sai.models.schema import ModelRequest, ModelResponse
from sai.runtime.essence import MAX_SOURCES, catalogue, parse, respond, select_passage, synthesize


class _Seg:
    def __init__(self, text: str) -> None:
        self.text = text


class _Knowledge:
    def __init__(self, texts: dict[str, str]) -> None:
        self.texts = texts

    def get_segments(self, source_id: str, *, scope_id: str):
        text = self.texts.get(source_id)
        return [] if text is None else [_Seg(text)]


class _Library:
    def __init__(self, pages: dict[str, dict]) -> None:
        self.pages = pages

    def page(self, source_id: str):
        return self.pages.get(source_id)

    head = page

    def taken_away(self, _source_ids):
        return set()

    def list_sources(self, *, region_id: str = "", q: str = ""):
        return [p for p in self.pages.values() if not region_id or p.get("region_id") == region_id]

    def region_index(self, shelves=None):
        from sai.knowledge.primary_region import RegionIndex

        return RegionIndex(names={"dom_price": "定價", "dom_cost": "成本"})


class _Router:
    def __init__(self, text: str) -> None:
        self.text = text
        self.calls: list[ModelRequest] = []

    def generate_request(self, request, **kwargs):
        self.calls.append(request)
        return ModelResponse(text=self.text, provider="mock", model="mock", status="ok")


def test_a_stance_without_a_catalogue_id_is_dropped_and_the_logic_stays():
    payload = {
        "logic": [{
            "text": "Both sources treat the list price as the number a buyer sees first.",
            "source_ids": ["source.a"],
        }],
        "stances": [
            {"source_id": "source.a", "position": "The list price is published."},
            {"source_id": "source.missing", "position": "This source was not in the catalogue."},
            {"position": "No id at all."},
        ],
    }
    router = _Router(json.dumps(payload))
    result = synthesize(router, [
        {"id": "source.a", "title": "A", "text": "The list price is published."},
        {"id": "source.b", "title": "B", "text": "Buyers see the list price first."},
    ], question="What do they share?")
    assert result["ok"] is True
    assert result["logic"]
    assert result["stances"] == [{"source_id": "source.a", "position": "The list price is published."}]
    assert result["dropped"] == 2
    assert len(router.calls) == 1


def test_the_catalogue_stops_at_eight_sources():
    sources = [{"id": f"source.{i}", "title": str(i), "text": "x" * 2000} for i in range(10)]
    rows = catalogue(sources)
    assert len(rows) == MAX_SOURCES
    assert len(rows[0]["text"]) == 1200
    assert rows[-1]["id"] == "source.7"


def test_a_source_outside_this_workspace_is_not_read():
    pages = {
        "source.here": {"id": "source.here", "title": "Here", "source_folder": "定價"},
    }
    core = type("Core", (), {})()
    core.workspace_id = "workspace.local-default"
    core.knowledge = _Knowledge({"source.here": "The list price is what a buyer sees."})
    core.library = _Library(pages)
    core.router = _Router(json.dumps({
        "logic": [{
            "text": "The list price is the published number.",
            "source_ids": ["source.here"],
        }],
        "stances": [{"source_id": "source.here", "position": "It is published."}],
    }))
    result = respond(core, {"source_ids": ["source.here", "source.elsewhere"]})
    assert result["used"] == ["source.here"]
    assert "source.elsewhere" not in core.router.calls[0].prompt


def test_a_region_reads_only_the_sources_whose_primary_region_it_is():
    pages = {
        "source.here": {"id": "source.here", "title": "Here", "region_id": "dom_price"},
        "source.other": {"id": "source.other", "title": "Other", "region_id": "dom_cost"},
    }
    core = type("Core", (), {})()
    core.workspace_id = "workspace.local-default"
    core.knowledge = _Knowledge({
        "source.here": "The list price is published.",
        "source.other": "Cost is not the price.",
    })
    core.library = _Library(pages)
    core.router = _Router(json.dumps({
        "logic": [{
            "text": "The list price is the published number.",
            "source_ids": ["source.here"],
        }],
        "stances": [{"source_id": "source.here", "position": "It is published."}],
    }))
    result = respond(core, {"region_id": "dom_price"})
    assert result["used"] == ["source.here"]
    assert "source.other" not in core.router.calls[0].prompt


def test_an_empty_logic_is_not_a_result():
    assert parse('{"logic": "  ", "stances": []}', {"source.a"}) is None


def test_eval_script_finishes_ten_fixtures():
    root = Path(__file__).resolve().parents[2]
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.run(
        [sys.executable, str(root / "scripts" / "eval_essence.py")],
        cwd=root, capture_output=True, text=True, encoding="utf-8", check=False, env=env,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.count("\nlogic:") == 10


def test_key_paragraphs_keep_the_words_in_the_question():
    filler = "這段只談天氣和行程，跟價錢無關。" * 80
    hit = "標價是買方先看到的數字。"
    picked, shown = select_passage(filler + "\n\n" + hit, "標價")
    assert hit in picked
    assert shown == "parts"
    assert len(picked) <= 1200


def test_the_model_request_asks_for_the_essence_token_budget():
    from sai.runtime.essence import ESSENCE_MAX_TOKENS

    router = _Router(json.dumps({
        "logic": [{"text": "One sentence.", "source_ids": ["source.a"]}],
        "stances": [],
    }))
    synthesize(router, [{"id": "source.a", "title": "A", "text": "A sentence."}])
    assert router.calls[0].max_tokens == ESSENCE_MAX_TOKENS


def test_a_truncated_empty_answer_is_retried_with_a_larger_budget():
    """gpt-oss-style models can burn the first budget on hidden tokens."""
    from sai.runtime.essence import ESSENCE_MAX_TOKENS, ESSENCE_RETRY_MAX_TOKENS

    good = json.dumps({
        "logic": [{"text": "The list price is published.", "source_ids": ["source.a"]}],
        "stances": [],
    })

    class _TruncThenOk:
        def __init__(self) -> None:
            self.calls: list[ModelRequest] = []

        def generate_request(self, request, **kwargs):
            self.calls.append(request)
            if len(self.calls) == 1:
                return ModelResponse(
                    text="", provider="mock", model="mock", status="ok",
                    finish_reason="length", truncated=True,
                )
            return ModelResponse(text=good, provider="mock", model="mock", status="ok")

    router = _TruncThenOk()
    result = synthesize(router, [{"id": "source.a", "title": "A", "text": "The list price is published."}])
    assert result["ok"] is True
    assert [call.max_tokens for call in router.calls] == [ESSENCE_MAX_TOKENS, ESSENCE_RETRY_MAX_TOKENS]


def test_a_source_left_out_of_the_smaller_retry_is_named_as_unread():
    ids = [f"source.{n}" for n in range(5)]

    class Router(_Router):
        def generate_request(self, request, **kwargs):
            self.text = (
                "no JSON"
                if not self.calls
                else json.dumps(
                    {"logic": [{"text": "The list price is published.", "source_ids": ["source.0"]}], "stances": []}
                )
            )
            return super().generate_request(request, **kwargs)

    core = type("Core", (), {})()
    core.workspace_id = "workspace.local-default"
    core.knowledge = _Knowledge({sid: "The list price is published." for sid in ids})
    core.library = _Library({sid: {"id": sid, "title": sid} for sid in ids})
    core.router = Router("")
    result = respond(core, {"source_ids": ids})
    assert result["ok"] and result["used"] == ids[:3]
    assert result["unread"] == [{"id": sid, "title": sid, "reason": "not_sent"} for sid in ids[3:]]
    assert result["partial"] is True


def test_a_logic_sentence_without_a_citation_is_dropped():
    payload = {
        "logic": [
            {"text": "The list price is published.", "source_ids": ["source.a"]},
            {"text": "This sentence cites nothing.", "source_ids": []},
            {"text": "This sentence cites a missing source.", "source_ids": ["source.missing"]},
        ],
        "stances": [],
    }
    result = synthesize(_Router(json.dumps(payload)), [
        {"id": "source.a", "title": "A", "text": "The list price is published."},
    ])
    assert result["ok"] is True
    assert result["logic"] == [{"text": "The list price is published.", "source_ids": ["source.a"]}]
    assert result["logic_dropped"] == 2


def test_every_uncited_sentence_is_not_a_result():
    payload = {"logic": [{"text": "No source.", "source_ids": []}], "stances": []}
    result = synthesize(_Router(json.dumps(payload)), [
        {"id": "source.a", "title": "A", "text": "Something."},
    ])
    assert result["ok"] is False
    assert result["error"] == "no_logic"


def test_eval_script_dir_finishes_one_three_source_fixture(tmp_path: Path):
    fixture = {
        "id": "tmp-1",
        "question": "這幾篇對定價有什麼共同的邏輯？",
        "sources": [
            {"id": "source.tmp.a", "title": "A", "text": "標價是買方先看到的數字。"},
            {"id": "source.tmp.b", "title": "B", "text": "折扣從標價往下算。"},
            {"id": "source.tmp.c", "title": "C", "text": "沒有標價，折扣就沒有起點。"},
        ],
    }
    (tmp_path / "one.json").write_text(json.dumps(fixture, ensure_ascii=False), encoding="utf-8")
    root = Path(__file__).resolve().parents[2]
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.run(
        [sys.executable, str(root / "scripts" / "eval_essence.py"), "--dir", str(tmp_path)],
        cwd=root, capture_output=True, text=True, encoding="utf-8", check=False, env=env,
    )
    assert proc.returncode == 0, proc.stderr
    assert "\nlogic:" in proc.stdout


def test_the_screen_language_fixes_the_answer_language():
    reply = json.dumps({"logic": [{"text": "一句。", "source_ids": ["source.a"]}], "stances": []})
    sources = [{"id": "source.a", "title": "A", "text": "An English sentence."}]
    router = _Router(reply)
    synthesize(router, sources, "", "zh-TW")
    assert "Traditional Chinese as used in Taiwan" in router.calls[0].system
    router = _Router(reply)
    synthesize(router, sources, "", "en")
    assert "in English" in router.calls[0].system
    router = _Router(reply)
    synthesize(router, sources)
    assert "language of the QUESTION" in router.calls[0].system


def test_respond_passes_the_language_from_the_request():
    reply = json.dumps({"logic": [{"text": "一句。", "source_ids": ["source.a"]}], "stances": []})
    router = _Router(reply)

    class _Core:
        workspace_id = "workspace.local-default"
        knowledge = _Knowledge({"source.a": "An English sentence."})
        library = _Library({"source.a": {"id": "source.a", "title": "A", "source_folder": "t"}})

    _Core.router = router
    out = respond(_Core(), {"source_ids": ["source.a"], "language": "zh-TW"})
    assert out["ok"] is True
    assert "Traditional Chinese" in router.calls[0].system


def test_target_key_treats_the_same_sources_as_one_target():
    from sai.runtime.essence import target_key

    assert target_key({"source_ids": ["b", "a", "a"]}) == "sources:a,b"
    assert target_key({"source_ids": "b,a"}) == "sources:a,b"
    assert target_key({"source_ids": ["a"], "region_id": "dom_a"}) == "sources:a"
    assert target_key({"region_id": " dom_a ", "topic": "t"}) == "region:dom_a"
    assert target_key({"topic": " t "}) == "topic:t"
    assert target_key({}) is None


def test_the_summary_is_narrative_paragraphs():
    """Owner 2026-10-28: the summary reads as prose; 2026-12-20: in short paragraphs, each with one marked phrase."""
    from sai.runtime.essence import ESSENCE_SYSTEM, MAX_SUMMARY

    assert "no lists" in ESSENCE_SYSTEM and '"summary"' in ESSENCE_SYSTEM and "**this phrase**" in ESSENCE_SYSTEM
    logic = [{"text": "Prices rise.", "source_ids": ["source.a"]}]
    sources = [{"id": "source.a", "title": "A", "text": "Prices rise over time."}]
    text = "這份來源談價格。\n  它說明為什麼會漲。\n\n  第二段談**影響**。" + "長" * 900
    result = synthesize(_Router(json.dumps({"summary": text, "logic": logic, "stances": []})), sources)
    assert result["summary"].startswith("這份來源談價格。 它說明為什麼會漲。\n\n第二段談**影響**。")
    assert len(result["summary"]) == MAX_SUMMARY
    assert synthesize(_Router(json.dumps({"logic": logic, "stances": []})), sources)["summary"] == ""


def _shelf(tmp_path: Path):
    from types import SimpleNamespace

    return SimpleNamespace(library=SimpleNamespace(file=tmp_path / "shelves.jsonl"))


def test_a_torn_last_line_does_not_hide_the_saved_essence(tmp_path: Path):
    from sai.runtime.essence import _save, saved

    core = _shelf(tmp_path)
    assert _save(core, "topic:t", "zh-TW", {"summary": "完整的"})
    with (tmp_path / "essence.jsonl").open("ab") as f:
        f.write('{"key": "topic:t", "language": "zh-TW", "result": {"summary": "斷'.encode()[:-1])
    got = saved(core, {"topic": "t", "language": "zh-TW"})
    assert got is not None and got["summary"] == "完整的"


def test_a_lone_surrogate_in_the_answer_is_still_saved(tmp_path: Path):
    from sai.runtime.essence import _save, saved

    core = _shelf(tmp_path)
    assert _save(core, "topic:t", "zh-TW", {"summary": "前\ud800後", "logic": [{"text": "\udfff"}]})
    got = saved(core, {"topic": "t", "language": "zh-TW"})
    assert got is not None
    summary, logic = got["summary"], got["logic"][0]["text"]
    assert summary[0] == "前" and summary[-1] == "後" and set(summary[1:-1]) == set(logic) == {"\ufffd"}
