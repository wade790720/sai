"""SAI-799: what the claim check left open, and a merged concept on the star map. Made-up text, no model."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, ExitStack, contextmanager
from pathlib import Path
from typing import Any

import pytest

from sai.cognition.candidates import KnowledgeCandidateStore
from sai.cognition.universe import UniverseRef
from sai.knowledge import claim_check, contradictions
from sai.knowledge.claims import ClaimStore
from sai.knowledge.ingestion.stored import CollectionBusy
from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
from sai.runtime import support
from sai.runtime.versions import concept_regions
from tests.knowledge.test_library_reorg import FakeRouter
from tests.knowledge.test_merge import _bundle
from tests.knowledge.test_sai_729_claims_judged import ROUTE, _answers, _claim, _consent, _entailed, _library
from tests.knowledge.test_sai_741_only_what_is_left import GONE, KEEP, _held_back, _two
from tests.knowledge.test_sai_756_export_says_what_is_missing import REAL_LOCK
from tests.test_living_004c_search import _lock
from tests.test_world_001c import _concept, _stack

OTHER = "老苔酵種每天都要記得餵一次"
THIRD = "老苔酵種每天要記得餵養一次"


def _run(store: ClaimStore, router: FakeRouter, rid: str, kind: str = "support") -> dict[str, Any]:
    """The check as the screen starts it, without the raise of `run` after a failure."""
    shown, asked = claim_check._plan(store, router, ROUTE, rid, kind)
    return claim_check._execute(store, router, ROUTE, rid, shown, asked, kind)


def _says_the_same(store: ClaimStore, a: str, b: str) -> None:
    for one, two in ((a, b), (b, a)):
        store.wordings().add(one, two, support.ENTAILED, "fakeprov/mock-model")


def test_a_wording_of_a_claim_that_cannot_be_checked_is_still_compared(tmp_path: Path) -> None:
    library, store, rid, sources, held = _two(tmp_path, f"{KEEP}，{GONE}", KEEP)
    wording = _claim(store, sources[0], OTHER, KEEP)
    _says_the_same(store, held.text, OTHER)
    _claim(store, sources[0], THIRD, KEEP)
    library.delete(sources[1])
    asking = store.read_askable()
    assert [c.id for c in asking.held] == [held.id]
    assert [c.fold_into for c in asking.claims if c.id == wording.id] == [None]
    (together,) = store.wordings().to_name(asking.claims, rid)
    assert set(together.values()) == {OTHER, THIRD}


def test_two_wordings_of_a_claim_that_cannot_be_checked_are_compared_with_each_other(tmp_path: Path) -> None:
    library, store, rid, sources, held = _two(tmp_path, f"{KEEP}，{GONE}", KEEP)
    for text in (OTHER, THIRD):
        _claim(store, sources[0], text, KEEP)
        _says_the_same(store, held.text, text)
    library.delete(sources[1])
    pairs = [r for r in claim_check._to_ask(store, rid, "support") if "wording" in r]
    assert {r["text"] for r in pairs} == {OTHER, THIRD}


def _busy_after(monkeypatch: pytest.MonkeyPatch, library: Any, answers: int, router: FakeRouter) -> None:
    """Another program takes the import record once this many answers came."""
    real: Callable[[Any], Any] = library.taken_away

    def taken_away(ids: Any) -> Any:
        if len(router.requests) >= answers:
            raise CollectionBusy("col_1.json")
        return real(ids)

    monkeypatch.setattr(library, "taken_away", taken_away)


def _three_claims(tmp_path: Path) -> tuple[Any, ClaimStore, str]:
    texts = ("老苔酵種每天要餵一次", "磅秤要先歸零再量麵粉", "烤箱需要預熱三十分鐘")
    library, store, rid, sources = _library(tmp_path, "。".join(texts) + "。")
    for text in texts:
        _claim(store, sources[0], text)
    return library, store, rid


@pytest.mark.parametrize(
    "answers, asked, left",
    [(1, 0, 3), (2, 1, 2), (3, 2, 1)],
    ids=["after the claims were compared", "after one quote", "after two quotes"],
)
def test_a_check_whose_import_record_is_taken_midway_leaves_a_record_with_the_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, answers: int, asked: int, left: int
) -> None:
    monkeypatch.setattr(claim_check, "BATCH", 1)
    library, store, rid = _three_claims(tmp_path)
    router = _answers(_entailed)
    _busy_after(monkeypatch, library, answers, router)
    row = _run(store, router, rid)
    assert (row["error"], row["calls"]) == ("collection_busy", answers)
    assert (row["asked"], row["labelled"], row["not_checked"]) == (asked, asked, left)
    kept = claim_check.last(store, rid)
    assert kept is not None and (kept["error"], kept["results"]) == (row["error"], row["results"])


def test_a_pair_of_wordings_that_is_settled_is_not_counted_as_not_checked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(claim_check, "BATCH", 1)
    library, store, rid, sources = _library(tmp_path, f"{OTHER}。{THIRD}。")
    for text in (OTHER, THIRD):
        _claim(store, sources[0], text)
    router = _answers(lambda claim, quote: support.ENTAILED if claim == quote else support.NEUTRAL)
    _busy_after(monkeypatch, library, 4, router)  # the claims together, two quotes, one direction of the pair
    row = _run(store, router, rid)
    assert (row["error"], row["calls"], row["asked"], row["not_checked"]) == ("collection_busy", 4, 3, 0)


def test_a_contradiction_check_whose_import_record_is_taken_midway_leaves_a_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(claim_check, "BATCH", 1)
    library, store, rid, sources = _library(tmp_path, f"{OTHER}。", f"{THIRD}。")
    _claim(store, sources[0], OTHER)
    _claim(store, sources[1], THIRD)
    router = _answers(lambda _a, _b: support.NEUTRAL)
    _busy_after(monkeypatch, library, 1, router)
    row = _run(store, router, rid, "contradictions")
    assert (row["error"], row["calls"], row["not_checked"]) == ("collection_busy", 1, 1)
    assert claim_check.last(store, rid, "contradictions") is not None


@contextmanager
def _held(path: Path) -> Iterator[None]:
    with pytest.MonkeyPatch.context() as patch:
        _lock(patch, "read_bytes", path)
        yield


@pytest.mark.parametrize("kind", ["support", "contradictions"])
@pytest.mark.parametrize("hold", [REAL_LOCK, pytest.param(_held, id="held")])
def test_a_shelf_log_that_another_program_takes_midway_loses_no_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, hold: Callable[[Path], AbstractContextManager[None]], kind: str
) -> None:
    monkeypatch.setattr(claim_check, "BATCH", 1)
    library, store, rid, sources = _library(tmp_path, f"{OTHER}。", f"{THIRD}。")
    for sid, text in zip(sources, (OTHER, THIRD), strict=True):
        _claim(store, sid, text)
    if kind == "support":
        _says_the_same(store, OTHER, THIRD)
    before = len(claim_check._to_ask(store, rid, kind))
    with ExitStack() as held:

        def answer(_claim: str, _quote: str) -> str:
            held.enter_context(hold(library.file))
            return support.NEUTRAL

        row = _run(store, router := _answers(answer), rid, kind)
    assert (row["error"], row["calls"], len(router.requests)) == ("collection_busy", 1, 1)
    assert (row["labelled"], row["not_checked"]) == (1, before - 1)
    kept = claim_check.last(store, rid, kind)
    assert kept is not None and kept["results"] == row["results"]
    assert len(claim_check._to_ask(store, rid, kind)) == before - 1, "the answer that was paid for is not asked again"


def test_a_job_of_the_screen_ends_as_failed_when_the_import_record_is_taken(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    library, store, rid = _three_claims(tmp_path)
    router = _answers(_entailed)
    _busy_after(monkeypatch, library, 1, router)
    body = {"region_id": rid, "consent": _consent(claim_check.preview(store, router, ROUTE, rid))}
    with pytest.raises(claim_check.ClaimError) as said:
        claim_check.run(store, router, ROUTE, body)
    assert said.value.payload()["reason"] == "collection_busy"


def test_a_claim_that_has_its_answer_is_not_counted_as_not_checked(tmp_path: Path) -> None:
    library, store, rid, sources, _claim_of_both = _two(tmp_path, f"{KEEP}，{GONE}", KEEP)
    row = _run(store, _answers(_entailed), rid)
    assert row["labelled"] == 2 and _held_back(store, rid) == 0
    library.delete(sources[1])
    assert store.read_askable().held and _held_back(store, rid) == 0


def test_a_claim_that_waits_for_an_answer_is_still_counted(tmp_path: Path) -> None:
    library, store, rid, sources, _claim_of_both = _two(tmp_path, f"{KEEP}，{GONE}", KEEP)
    _run(store, _answers(lambda _a, quote: support.ENTAILED if quote == GONE else ""), rid)
    library.delete(sources[1])
    assert _held_back(store, rid) == 1


def test_a_claim_that_waits_for_an_answer_is_counted_when_its_only_source_is_turned_off(tmp_path: Path) -> None:
    library, store, rid, sources = _library(tmp_path, f"{KEEP}。")
    _claim(store, sources[0], KEEP)
    library.set_off([sources[0]], True)
    assert _held_back(store, rid) == 1


@pytest.mark.parametrize("label", [support.NEUTRAL, support.CONTRADICTED])
def test_claims_that_share_a_quote_are_asked_about_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, label: str
) -> None:
    monkeypatch.setattr(claim_check, "BATCH", 2)
    _library_of, store, rid, sources = _library(tmp_path, "老苔酵種放冰箱保存。", "老苔酵種放室溫保存最好。")
    _claim(store, sources[0], "老苔酵種放冰箱保存")
    shared = "老苔酵種放室溫保存最好"
    for text in ("老苔酵種放室溫保存", "老苔酵種要放室溫保存", "老苔酵種都放室溫保存"):
        _claim(store, sources[1], text, shared)
    router = _answers(lambda _a, _b: label)
    shown, asked = claim_check._plan(store, router, ROUTE, rid, "contradictions")
    questions = [(r["text"], r["citations"][0]["quote"]) for r in asked]
    assert len(questions) == 4 and len(set(questions)) == 4
    row = claim_check._execute(store, router, ROUTE, rid, shown, asked, "contradictions")
    assert (row["calls"], row["asked"], row["not_checked"], shown["calls"]) == (2, 4, 0, 2)
    assert contradictions.to_ask(store, rid) == []


def test_a_merged_concept_leaves_the_star_map_and_its_counts() -> None:
    _context, _signals, _domains, placements, knowledge, _formation, graph = _stack()
    keep, drop = knowledge.append(_concept("定價策略")), knowledge.append(_concept("訂價策略"))
    before = graph.build()["metadata"]
    knowledge.merge(keep.id, [drop.id], placements=placements, workspace_id=keep.owner.workspace_id)
    after = graph.build()
    assert [n["id"] for n in after["knowledge_nodes"]] == [keep.id]
    counts = ("knowledge_node_count", "unassigned_knowledge_count")
    assert [(before[k], after["metadata"][k]) for k in counts] == [(2, 1), (2, 1)]
    assert drop.id not in concept_regions(after)


def test_a_source_lists_the_concept_it_gave_once_after_a_merge(tmp_path: Path) -> None:
    library, _store, _rid, sources = _library(tmp_path, f"{KEEP}。")
    library.candidates = KnowledgeCandidateStore(persist=False)
    owner = UniverseRef.for_workspace(library.workspace_id)
    keep, drop = (
        library.candidates.append(_concept(name).model_copy(update={"owner": owner, "source_refs": [sources[0]]}))
        for name in ("餵養", "餵食")
    )
    assert {c["id"] for c in library.page(sources[0])["concepts"]} == {keep.id, drop.id}
    library.candidates.merge(keep.id, [drop.id])
    assert [c["id"] for c in library.page(sources[0])["concepts"]] == [keep.id]


def test_a_source_lists_the_activated_concept_it_gave_once_after_a_merge(tmp_path: Path) -> None:
    library, _store, _rid, _sources = _library(tmp_path, f"{KEEP}。")
    _bundle(tmp_path / "bundles", library.workspace_id)
    library.knowledge = WorkspaceKnowledgeStore(persist_dir=tmp_path / "bundles")
    assert [c["id"] for c in library.page("s2")["concepts"]] == ["concept.drop"]
    library.knowledge.merge_concepts(scope_id=library.workspace_id, keep="concept.keep", drop=["concept.drop"])
    assert [c["id"] for c in library.page("s2")["concepts"]] == ["concept.keep"]
