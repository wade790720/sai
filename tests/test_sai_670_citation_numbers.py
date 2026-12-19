"""SAI-670: answer citation numbers start at [1] in first-appearance order."""

from __future__ import annotations

from sai.runtime.citations import finalize_citations
from sai.runtime.turn_stream import StageEvent, StageName, TurnStream, encode_event


def _catalog(n: int = 7) -> list[dict[str, str]]:
    return [
        {
            "cite_id": f"S{i}",
            "display_id": str(i),
            "id": str(i),
            "source_type": "SOURCE",
            "title": f"來源{i}",
        }
        for i in range(1, n + 1)
    ]


def test_citing_catalog_items_4_to_7_shows_1_to_4() -> None:
    catalog = _catalog(7)
    text, citations, rejected = finalize_citations("甲。[S4] 乙。[S5] 丙。[S6] 丁。[S7]", catalog)
    assert rejected == []
    assert text == "甲。[1] 乙。[2] 丙。[3] 丁。[4]"
    assert [c["display_id"] for c in citations] == ["1", "2", "3", "4"]
    assert [c["id"] for c in citations] == ["1", "2", "3", "4"]
    assert [c["cite_id"] for c in citations] == ["S4", "S5", "S6", "S7"]
    assert [c["title"] for c in citations] == ["來源4", "來源5", "來源6", "來源7"]


def test_repeat_cite_keeps_the_same_appearance_number() -> None:
    catalog = _catalog(7)
    text, citations, _ = finalize_citations("先。[S4] 再。[S5] 又。[S4]", catalog)
    assert text == "先。[1] 再。[2] 又。[1]"
    assert [c["cite_id"] for c in citations] == ["S4", "S5"]
    assert [c["display_id"] for c in citations] == ["1", "2"]


def test_bare_n_is_still_dropped() -> None:
    catalog = _catalog(7)
    text, citations, rejected = finalize_citations("猜的 [4]。有根據的 [S4]。", catalog)
    assert text == "猜的。有根據的 [1]。"
    assert [c["cite_id"] for c in citations] == ["S4"]
    assert "[4]" in rejected


def test_preparing_stage_carries_catalog_cite_ids() -> None:
    seen: list[object] = []
    stream = TurnStream(seen.append)
    stream.stage(StageName.RETRIEVING)
    stream.stage(StageName.PREPARING, cite_ids=["S1", "S4"])
    preparing = seen[1]
    assert isinstance(preparing, StageEvent)
    assert preparing.cite_ids == ("S1", "S4")
    payload = encode_event(preparing).decode()
    assert '"cite_ids": ["S1", "S4"]' in payload
