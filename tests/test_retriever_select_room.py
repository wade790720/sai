"""select() sends a passage only when room is left for some of its text."""

from __future__ import annotations

from sai.runtime.knowledge_retriever import KnowledgeRetriever, Ranked, _Candidate


def _ranked(n: int, title: str, text: str, source: str = "source.a") -> Ranked:
    return Ranked(_Candidate("ws", "b", f"segment.{n:04d}", source, "SOURCE", title, text), 3.0 - n)


def test_a_passage_with_no_room_for_its_text_is_not_sent() -> None:
    first = _ranked(0, "Heading", "x" * 80)
    second = _ranked(1, "A long heading of the next passage", "y" * 200, source="source.b")

    got = KnowledgeRetriever.select([first, second], char_budget=100)

    assert [i.object_id for i in got] == ["segment.0000"]
    assert all(i.excerpt for i in got)


def test_a_passage_is_cut_when_room_is_left_for_some_of_it() -> None:
    first = _ranked(0, "Heading", "x" * 40)
    second = _ranked(1, "Next", "word " * 40, source="source.b")

    got = KnowledgeRetriever.select([first, second], char_budget=100)

    assert [i.object_id for i in got] == ["segment.0000", "segment.0001"]
    assert (
        got[1].title == "Next" and got[1].excerpt.endswith("[truncated]") and len(got[1].excerpt) > len("[truncated]")
    )
    assert sum(len(i.title) + len(i.excerpt) for i in got) <= 100


def test_a_short_passage_that_fits_whole_in_the_last_room_is_sent() -> None:
    first = _ranked(0, "Heading", "x" * 80)
    second = _ranked(1, "PIN", "8492", source="source.b")

    got = KnowledgeRetriever.select([first, second], char_budget=100)

    assert [(i.title, i.excerpt) for i in got][1] == ("PIN", "8492")


def test_a_passage_without_text_is_not_sent() -> None:
    got = KnowledgeRetriever.select([_ranked(0, "Heading only", ""), _ranked(1, "Next", "text")])

    assert [i.object_id for i in got] == ["segment.0001"]
