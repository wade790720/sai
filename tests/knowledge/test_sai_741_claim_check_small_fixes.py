"""SAI-741: what the reviews of the claim check left. Made-up text, no model."""

from __future__ import annotations

import itertools
import json
from pathlib import Path
from typing import Any

import pytest

from sai.knowledge import claim_check, claim_meaning, claim_wordings, claims, contradictions
from sai.knowledge.claims import ClaimStore, EvidenceRef
from sai.runtime import support
from tests.knowledge.test_library_reorg import FakeRouter
from tests.knowledge.test_sai_729_claims_judged import OK, ROUTE, _answers, _claim, _consent, _library
from tests.knowledge.test_sai_740_named_together import _region, _run

SAID, OTHER_WORDS = "老苔酵種每天要餵一次", "每天餵一次，酵種才會穩定"


def _second_source(store: ClaimStore, claim_id: str, source: str, quote: str) -> None:
    ref = EvidenceRef(source_id=source, quote=quote, independence_key=source, context=quote, origin="essence")
    store.add_evidence(claim_id, "support", ref, OK)


def _prompts(router: FakeRouter) -> str:
    return "\n".join(str(r.prompt) for r in router.requests)


def test_the_quote_of_the_source_that_is_left_is_still_checked(tmp_path: Path) -> None:
    library, store, rid, sources = _library(tmp_path, f"{SAID}。", f"{OTHER_WORDS}。")
    claim = _claim(store, sources[0], SAID)
    _second_source(store, claim.id, sources[1], OTHER_WORDS)
    library.delete(sources[1])
    assert [r["citations"][0]["quote"] for r in store.to_check(rid)] == [SAID]
    router = _answers(lambda _claim, _quote: support.ENTAILED)
    _run(store, rid, router)
    assert OTHER_WORDS not in _prompts(router)
    (now,) = store.list()
    assert (now.support_count, now.quote_only_count) == (1, 1)


def test_a_claim_in_the_words_of_the_deleted_source_is_not_sent(tmp_path: Path) -> None:
    library, store, rid, sources = _library(tmp_path, f"{SAID}。", f"{OTHER_WORDS}。")
    claim = _claim(store, sources[0], SAID)
    _second_source(store, claim.id, sources[1], OTHER_WORDS)
    library.delete(sources[0])
    assert store.askable() == [] and store.to_check(rid) == []


def test_the_quote_of_a_deleted_source_is_in_no_contradiction_pair(tmp_path: Path) -> None:
    library, store, rid, sources = _library(tmp_path, f"{SAID}。", f"{OTHER_WORDS}。", "老苔酵種每天要餵三次。")
    claim = _claim(store, sources[0], SAID)
    _second_source(store, claim.id, sources[1], OTHER_WORDS)
    _claim(store, sources[2], "老苔酵種每天要餵三次")
    assert OTHER_WORDS in str(contradictions.to_ask(store, rid))
    library.delete(sources[1])
    rows = contradictions.to_ask(store, rid)
    assert len(rows) == 2 and OTHER_WORDS not in str(rows)


@pytest.mark.parametrize("kind", ["support", "contradictions"])
def test_text_deleted_between_two_batches_is_not_sent_and_the_rest_of_the_claim_is(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    monkeypatch.setattr(claim_check, "BATCH", 1)
    library, store, rid, sources = _library(tmp_path, f"{SAID}。", f"{OTHER_WORDS}。", "老苔酵種每天要餵三次。")
    claim = _claim(store, sources[0], SAID)
    _claim(store, sources[2], "老苔酵種每天要餵三次")
    _second_source(store, claim.id, sources[1], OTHER_WORDS)
    before, after = list[str](), list[str]()
    judge = _answers(lambda _claim, _quote: support.NEUTRAL)

    def answer(request: Any) -> str:
        (after if before else before).append(request.prompt)
        if len(before) == 1 and not after:
            library.delete(sources[1])
        return str(judge.reply(request))

    router = FakeRouter(answer)
    view = claim_check.preview(store, router, ROUTE, rid, kind)
    planned = str(claim_check._to_ask(store, rid, kind))
    out = claim_check.run(store, router, ROUTE, {"region_id": rid, "consent": _consent(view)}, kind)["check"]
    assert OTHER_WORDS in planned and after
    assert not any(OTHER_WORDS in prompt for prompt in after)
    assert any(SAID in prompt for prompt in after)
    assert (out["error"], out["not_checked"]) == (None, 0)


def test_what_the_person_split_is_not_asked_about_when_the_same_source_rule_merged_it(tmp_path: Path) -> None:
    base = "團隊每季回顧定價留存與交付並把結論寫進備忘供對照使用"
    texts = (base, f"{base}並")
    _lib, store, rid, sources = _library(tmp_path, *(f"{t}。" for t in texts))
    first, second = (_claim(store, source, text) for source, text in zip(sources, texts, strict=True))
    for claim, other in ((first, second), (second, first)):
        store.add_evidence(claim.id, "support", other.support[0].ref, OK)
    assert [c.fold_into for c in store.list()] == [None, first.id]
    store.split(second.id, second.version)
    assert store.wordings().to_ask(store.askable(), rid) == []


def test_two_hundred_claims_of_two_sources_read_each_wording_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rows = [(f"c{n}", f"第 {n} 桌的客人點了 {n} 份湯", frozenset({f"s{n % 2}"})) for n in range(200)]
    read = list[str]()
    guard = support.claim_guard

    def counted(text: str) -> dict[str, Any]:
        read.append(text)
        return guard(text)

    monkeypatch.setattr(support, "claim_guard", counted)
    assert claim_meaning.fold_claims(rows) == {}
    assert len(read) == 200


def test_the_reread_around_a_batch_reads_the_store_once_and_compares_no_other_claims(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, rid, _sources = _region(tmp_path, SAID, OTHER_WORDS, "老苔酵種每天要餵三次")
    rows = {kind: claim_check._to_ask(store, rid, kind) for kind in ("support", "contradictions")}
    loads, compared = list[int](), list[int]()
    load, related = ClaimStore._load, claim_meaning.related

    def counted_load(self: ClaimStore) -> Any:
        loads.append(1)
        return load(self)

    def counted_related(texts: list[str]) -> Any:
        compared.append(1)
        return related(texts)

    monkeypatch.setattr(ClaimStore, "_load", counted_load)
    for module in (claim_wordings, contradictions):
        monkeypatch.setattr(module, "related", counted_related)
    for kind, asked in rows.items():
        loads.clear()
        assert asked and claim_check._still_asked(store, rid, kind, asked) == asked
        assert (len(loads), compared) == (1, [])


def _same_thought(count: int) -> list[str]:
    """Wordings with no two words in common, so only naming can bring them together."""
    letters = "春夏秋冬東西南北金木水火土日月星辰山川河海花鳥魚蟲風雲雷雨冰霜雪露江湖溪谷林森草石"
    return [f"{letters[2 * n]}{letters[2 * n + 1]}" * 3 for n in range(count)]


def _one_thought(count: int) -> FakeRouter:
    """A model that names all the wordings as one thought and says yes to every pair."""
    whole = json.dumps({"groups": [list(range(1, count + 1))]})
    judge = _answers(lambda _claim, _quote: support.ENTAILED)
    return FakeRouter(lambda r: whole if r.system == claim_wordings.NAME_SYSTEM else judge.reply(r))


@pytest.mark.parametrize("count", [11, 12, 20])
def test_many_wordings_of_one_thought_become_one_claim(tmp_path: Path, count: int) -> None:
    texts = _same_thought(count)
    store, rid, _sources = _region(tmp_path, *texts)
    router = _one_thought(count)
    for _ in range(9):
        view = claim_check.preview(store, router, ROUTE, rid)
        if not view["ok"]:
            break
        assert _run(store, rid, router)[1]["error"] is None
    assert view["error"] == "nothing_to_check"
    assert [bool(c.fold_into) for c in store.list()] == [False] + [True] * (count - 1)


def test_the_claim_the_person_confirmed_is_the_one_the_others_are_asked_about(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seconds = itertools.count()
    monkeypatch.setattr(claims, "_now", lambda: f"2026-12-30T00:{next(seconds) // 60:02d}:00+00:00")
    texts = _same_thought(12)
    store, rid, _sources = _region(tmp_path, *texts)
    own = store.list()[7]
    store.act(own.id, "confirm", own.version)
    router = _one_thought(12)
    for _ in range(9):
        if not claim_check.preview(store, router, ROUTE, rid)["ok"]:
            break
        assert _run(store, rid, router)[1]["error"] is None
    assert {c.fold_into for c in store.list() if c.id != own.id} == {own.id}
