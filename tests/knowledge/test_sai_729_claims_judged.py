"""SAI-729 (ADR-137): a model judges a claim's wordings and contradictions; a literal comparison never does."""

from __future__ import annotations

import itertools
import json
from collections.abc import Callable

import pytest

from sai.knowledge import claim_check, claims, contradictions
from sai.knowledge.claim_wordings import NAME_SYSTEM
from sai.knowledge.claims import Claim, ClaimStore, EvidenceRef
from sai.knowledge.workspace_store import WorkspaceKnowledgeStore
from sai.runtime import support
from sai.runtime.context import ContextAssembler
from sai.runtime.knowledge_retriever import KnowledgeRetriever
from sai.runtime.personal_context import PersonalContextStore
from sai.runtime.schema import SaiRequest
from sai.runtime.session import ConversationSession
from tests.knowledge.test_claim_store_library import _get, _post, _serve, regions
from tests.knowledge.test_claim_support_check import ROUTE, _consent
from tests.knowledge.test_library_reorg import FakeRouter, _core, _html, _setup

OK = {"label": "SUPPORTED", "basis": "test"}
WARM, COLD = "老苔酵種適合放在室溫保存", "老苔酵種適合放在冰箱保存"
ONCE, AGAIN = "老苔酵種運用過去的紀錄調整餵養時間", "老苔酵種參考以前的紀錄調整餵養時間"


def _library(tmp_path, *texts: str):
    library, _s, ids, _v = _setup(tmp_path, {f"drop/{n}.html": _html(f"book {n}", t) for n, t in enumerate(texts)})
    (rid,) = regions(library, "發酵")
    sources = [ids[f"{n}.html"] for n in range(len(texts))]
    for sid in sources:
        library.move_to_region(sid, rid)
    return library, ClaimStore.for_library(library), rid, sources


def _claim(store: ClaimStore, source: str, text: str, quote: str | None = None) -> Claim:
    rev = store.library.head(source)["content_hash"]
    ref = EvidenceRef(
        source_id=source,
        quote=quote or text,
        independence_key=source,
        source_rev=rev,
        context=quote or text,
        origin="essence",
    )
    claim = store.propose(text, [ref], [OK])
    assert claim is not None
    return claim


def _answers(label: Callable[[str, str], str]) -> FakeRouter:
    """A model that labels each asked row from its claim and quote, and names no claims as the same."""

    def answer(request) -> str:
        if request.system == NAME_SYSTEM:
            return '{"groups": []}'
        lines = [
            line for line in request.prompt.splitlines()[1:] if line and not line.startswith(("<<<", "  context: "))
        ]
        rows = [
            (lines[n], lines[n + 1].removeprefix("  claim: "), lines[n + 2].removeprefix("  quote: "))
            for n in range(0, len(lines), 3)
        ]
        return json.dumps({"labels": [{"id": i, "label": label(claim, quote)} for i, claim, quote in rows]})

    return FakeRouter(answer)


def _check(store: ClaimStore, region_id: str, label: Callable[[str, str], str], kind: str = "support") -> dict:
    router = _answers(label)
    view = claim_check.preview(store, router, ROUTE, region_id, kind)
    assert view["ok"], view["error"]
    return claim_check.run(store, router, ROUTE, {"region_id": region_id, "consent": _consent(view)}, kind)


def _entailed(_claim: str, _quote: str) -> str:
    return support.ENTAILED


def _same_text(claim: str, quote: str) -> str:
    return support.ENTAILED if claim == quote else support.CONTRADICTED


def _opposed(tmp_path):
    library, store, rid, sources = _library(tmp_path, f"{WARM}。", f"{COLD}。")
    a, b = _claim(store, sources[0], WARM), _claim(store, sources[1], COLD)
    _check(store, rid, _same_text)
    _check(store, rid, _same_text, "contradictions")
    return library, store, rid, a, b


def _questions(store: ClaimStore) -> list[Claim]:
    return [c for c in store.list() if c.question]


SAME_MEANING = [
    ("市場定位應聚焦特定客群，不必讓所有人喜歡", "與其討好所有人，不如讓特定族群強烈喜歡"),
    ("創業初期要先做出少數人很愛的產品", "創業初期不要做很多人只覺得還可以的產品"),
]


@pytest.mark.parametrize("text, quote", SAME_MEANING)
def test_two_sentences_with_the_same_meaning_are_not_a_contradiction(tmp_path, text, quote):
    _lib, store, rid, sources = _library(tmp_path, f"{quote}。")
    claim = _claim(store, sources[0], text, quote)
    assert (claim.counter_count, claim.quote_only_count, claim.review) == (0, 1, "none")
    assert [row["text"] for row in store.to_check(rid)] == [text]
    _check(store, rid, _entailed)
    (claim,) = store.list()
    assert (claim.counter_count, claim.support_count, claim.question) == (0, 1, None)


def test_a_literal_result_is_no_contradiction_until_a_model_answers(tmp_path):
    a, b = "老苔酵種每 12 小時餵一次", "老苔酵種每 24 小時餵一次"
    _lib, store, rid, sources = _library(tmp_path, f"{a}。", f"{b}。")
    x, _y = _claim(store, sources[0], a), _claim(store, sources[1], b)
    literal = EvidenceRef(source_id=sources[1], quote=b, independence_key=sources[1], origin="contradiction")
    store.add_evidence(x.id, "counter", literal, OK)
    assert [c.counter_count for c in store.list()] == [0, 0] and _questions(store) == []
    assert sorted(row["text"] for row in contradictions.to_ask(store, rid)) == [a, b]


def test_a_model_confirmed_contradiction_is_one_question_that_names_both_quotes(tmp_path):
    _lib, store, _rid, a, b = _opposed(tmp_path)
    (asked,) = _questions(store)
    quotes = {e.id: e.ref.quote for e in (*asked.support, *asked.counter)}
    assert {quotes[asked.question.said], quotes[asked.question.against]} == {WARM, COLD}
    assert asked.id in (a.id, b.id)


def test_nothing_is_asked_while_a_model_has_not_read_the_claims_own_quote(tmp_path):
    _lib, store, rid, sources = _library(tmp_path, f"{WARM}。", f"{COLD}。")
    _claim(store, sources[0], WARM)
    _claim(store, sources[1], COLD)
    _check(store, rid, _same_text, "contradictions")
    assert _questions(store) == []


@pytest.mark.parametrize("action", ["confirm", "reject"])
def test_one_answer_settles_the_pair(tmp_path, action):
    _lib, store, _rid, _a, _b = _opposed(tmp_path)
    (asked,) = _questions(store)
    store.act(asked.id, action, asked.version)
    assert _questions(store) == []


def test_the_answer_on_a_wording_settles_the_pair_when_the_listed_claim_was_confirmed_before(tmp_path, monkeypatch):
    seconds = itertools.count()
    monkeypatch.setattr(claims, "_now", lambda: f"2026-12-24T00:00:{next(seconds):02d}+00:00")
    _lib, store, rid, sources = _library(tmp_path, f"{ONCE}。", f"{AGAIN}。", "老苔酵種不看紀錄調整餵養時間。")
    first, second = _claim(store, sources[0], ONCE), _claim(store, sources[1], AGAIN)
    store.act(first.id, "confirm", first.version)
    _check(store, rid, _entailed)
    against = EvidenceRef(
        source_id=sources[2], quote="老苔酵種不看紀錄調整餵養時間", independence_key=sources[2], origin="contradiction"
    )
    added = store.add_evidence(second.id, "counter", against, OK)
    store.set_support(added.counter[0].id, support.CONTRADICTED, "p/m", support.SUPPORT_VERSION)
    (asked,) = _questions(store)
    assert (asked.id, asked.fold_into) == (second.id, first.id)
    store.act(asked.id, "confirm", asked.version)
    assert _questions(store) == []


def test_two_wordings_of_one_meaning_become_one_claim_when_a_model_says_so_both_ways(tmp_path):
    library, store, rid, sources = _library(tmp_path, f"{ONCE}。", f"{AGAIN}。")
    first, second = _claim(store, sources[0], ONCE), _claim(store, sources[1], AGAIN)
    assert [c.fold_into for c in store.list()] == [None, None]
    out = _check(store, rid, _entailed)
    assert {c.id: c.fold_into for c in store.list()} == {first.id: None, second.id: first.id}
    assert [r["outcome"] for r in out["check"]["results"] if r["outcome"] == "same"] == ["same"]
    assert claim_check.preview(store, _answers(_entailed), ROUTE, rid)["error"] == "nothing_to_check"
    assert {c.text for c in store.list()} == {ONCE, AGAIN}
    row = json.loads(store.file.with_name("claim_wordings.jsonl").read_text("utf-8").splitlines()[0])
    assert row["v"] == 1 and row["workspace_id"] == library.workspace_id
    assert ONCE not in json.dumps(row, ensure_ascii=False)


def test_a_claim_that_says_more_than_the_other_stays_two_claims(tmp_path):
    _lib, store, rid, sources = _library(tmp_path, f"{ONCE}。", f"{AGAIN}。")
    _claim(store, sources[0], ONCE)
    _claim(store, sources[1], AGAIN)
    out = _check(store, rid, lambda claim, _quote: support.ENTAILED if claim == ONCE else support.NEUTRAL)
    assert [c.fold_into for c in store.list()] == [None, None]
    assert [r["outcome"] for r in out["check"]["results"]].count("different") == 1


def test_another_workspaces_or_an_unreadable_wording_row_merges_nothing(tmp_path):
    _lib, store, rid, sources = _library(tmp_path, f"{ONCE}。", f"{AGAIN}。")
    _claim(store, sources[0], ONCE)
    _claim(store, sources[1], AGAIN)
    _check(store, rid, _entailed)
    path = store.file.with_name("claim_wordings.jsonl")
    rows = [json.loads(line) for line in path.read_text("utf-8").splitlines()]
    for change in ({"workspace_id": "workspace.other"}, {"v": 2}, {"claim": None}):
        path.write_text("".join(json.dumps({**r, **change}) + "\n" for r in rows) + "{torn", "utf-8")
        assert [c.fold_into for c in store.list()] == [None, None]


def test_the_library_and_the_region_show_the_same_number(tmp_path, monkeypatch):
    library, store, rid, sources = _library(tmp_path, f"{ONCE}。", f"{AGAIN}。", f"{WARM}。", f"{COLD}。")
    for source, text in zip(sources, (ONCE, AGAIN, WARM, COLD), strict=True):
        _claim(store, source, text)
    _check(
        store,
        rid,
        lambda claim, quote: support.ENTAILED if {claim, quote} <= {ONCE, AGAIN} else _same_text(claim, quote),
    )
    _check(store, rid, _same_text, "contradictions")
    httpd, base = _serve(monkeypatch, _core(library, FakeRouter("")))
    try:
        counts = [_get(f"{base}/v1/claims?{scope}")[1]["count"] for scope in ("scope=library", f"region_id={rid}")]
    finally:
        httpd.shutdown()
    assert counts == [3, 3]


def test_not_right_on_a_merged_claim_removes_every_wording_of_it_in_one_write(tmp_path):
    _lib, store, rid, sources = _library(tmp_path, f"{ONCE}。", f"{AGAIN}。")
    first = _claim(store, sources[0], ONCE)
    _claim(store, sources[1], AGAIN)
    _check(store, rid, _entailed)
    lines = len(store.file.read_text("utf-8").splitlines())
    store.act(first.id, "reject", first.version)
    assert store.list() == [] and len(store.list(status={"rejected"})) == 2
    assert len(store.file.read_text("utf-8").splitlines()) == lines + 1 and store.verify()["ok"]


def test_not_right_on_one_wording_leaves_the_others(tmp_path):
    _lib, store, rid, sources = _library(tmp_path, f"{ONCE}。", f"{AGAIN}。")
    first, second = _claim(store, sources[0], ONCE), _claim(store, sources[1], AGAIN)
    _check(store, rid, _entailed)
    store.act(second.id, "reject", second.version)
    assert [c.id for c in store.list()] == [first.id]


def test_a_model_never_makes_a_claim_the_persons_own(tmp_path):
    """Confirmed means the person said so. No model answer, merge or check writes that status."""
    _lib, store, _rid, _a, _b = _opposed(tmp_path)
    assert {c.status for c in store.list(status={"candidate", "confirmed", "rejected", "retired", "archived"})} == {
        "candidate"
    }
    assert all(v.by == "sai" for c in store.list() for v in store.get(c.id)[1])


def test_an_unconfirmed_claim_never_reaches_an_answer_as_the_persons_view(tmp_path):
    """Chat reads the sources of this workspace and the person's own context, never the claims."""
    library, store, _rid, sources = _library(tmp_path, f"{ONCE}。")
    said = _claim(store, sources[0], "餵養時間應該每週檢討一次", quote=ONCE)
    assert (said.status, store.file.parent.parent.parent) == ("candidate", library.root)
    context = PersonalContextStore(persist=False)
    context.create(category="LANGUAGE", title="語言", content="請用繁體中文", workspace_id=store.tenant_id)
    assembler = ContextAssembler(
        knowledge_retriever=KnowledgeRetriever(WorkspaceKnowledgeStore(persist_dir=library.root)),
        personal_context=context,
        workspace_id=store.tenant_id,
    )
    got = assembler.assemble(SaiRequest(input="餵養時間應該多久檢討一次？"), ConversationSession())
    assert "請用繁體中文" in got.prompt and said.text not in f"{got.system}\n{got.prompt}"


def test_a_withdrawn_source_is_never_sent_to_a_model(tmp_path):
    library, store, rid, sources = _library(tmp_path, f"{WARM}。", f"{COLD}。", f"{ONCE}。", f"{AGAIN}。")
    for source, text in zip(sources, (WARM, COLD, ONCE, AGAIN), strict=True):
        _claim(store, source, text)
    router = _answers(_entailed)
    assert claim_check.preview(store, router, ROUTE, rid, "contradictions")["ok"]
    library.withdraw(sources[1], reason="test")
    library.withdraw(sources[3], reason="test")
    sent = [*store.to_check(rid), *contradictions.to_ask(store, rid)]
    texts = json.dumps([[r["text"], r["citations"]] for r in sent], ensure_ascii=False)
    assert COLD not in texts and AGAIN not in texts and WARM in texts
    assert claim_check.preview(store, router, ROUTE, rid)["evidence"] == 4  # two quotes, two claims to compare


def _merged(tmp_path):
    library, store, rid, sources = _library(tmp_path, f"{ONCE}。", f"{AGAIN}。")
    first, second = _claim(store, sources[0], ONCE), _claim(store, sources[1], AGAIN)
    _check(store, rid, _entailed)
    assert [c.fold_into for c in store.list()] == [None, first.id]
    return library, store, rid, first, second


@pytest.mark.parametrize("kind", ["support", "contradictions"])
def test_a_source_deleted_during_a_check_is_not_in_a_later_call(tmp_path, monkeypatch, kind):
    monkeypatch.setattr(claim_check, "BATCH", 1)
    library, store, rid, sources = _library(tmp_path, f"{WARM}。", f"{COLD}。")
    _claim(store, sources[0], WARM)
    _claim(store, sources[1], COLD)
    answer = _answers(lambda _claim, _quote: support.NEUTRAL)
    sent = []

    def delete_then_answer(request):
        sent.append(request.prompt)
        library.delete(sources[1])
        return answer.generate_request(request).text

    router = FakeRouter(delete_then_answer)
    view = claim_check.preview(store, router, ROUTE, rid, kind)
    out = claim_check.run(store, router, ROUTE, {"region_id": rid, "consent": _consent(view)}, kind)["check"]
    assert view["calls"] > 1
    assert not any(COLD in prompt for prompt in sent[1:])
    assert (out["calls"], out["not_checked"], out["error"]) == (len(sent), 0, None)


@pytest.mark.parametrize("reply", ["", "MOCK not json", '{"labels": []}'])
def test_answers_without_a_label_leave_everything_unchecked_and_the_check_unfinished(tmp_path, reply):
    _lib, store, rid, sources = _library(tmp_path, f"{ONCE}。", f"{AGAIN}。")
    _claim(store, sources[0], ONCE)
    _claim(store, sources[1], AGAIN)
    router = FakeRouter(reply)
    view = claim_check.preview(store, router, ROUTE, rid)
    with pytest.raises(claims.ClaimError, match="model_failed"):
        claim_check.run(store, router, ROUTE, {"region_id": rid, "consent": _consent(view)})
    last = claim_check.last(store, rid)
    assert last["error"] and (last["labelled"], last["not_checked"]) == (0, view["evidence"])
    assert len(router.requests) == view["calls"]
    assert [(c.fold_into, c.quote_only_count, c.support_count) for c in store.list()] == [(None, 1, 0)] * 2
    assert claim_check.preview(store, router, ROUTE, rid)["scope"] == view["scope"]


def test_a_pair_answered_in_one_direction_only_does_not_merge(tmp_path):
    _lib, store, rid, sources = _library(tmp_path, f"{ONCE}。", f"{AGAIN}。")
    _claim(store, sources[0], ONCE)
    _claim(store, sources[1], AGAIN)
    store.wordings().add(ONCE, AGAIN, support.ENTAILED, "p/m")
    assert [c.fold_into for c in store.list()] == [None, None]
    (row,) = store.wordings().to_ask(store.askable(), rid)
    assert (row["text"], row["citations"]) == (AGAIN, [{"quote": ONCE}])


def test_the_persons_not_the_same_splits_the_pair_for_good(tmp_path):
    library, _store, rid, first, second = _merged(tmp_path)
    _store.split(second.id, second.version)
    again = ClaimStore.for_library(library)
    assert [(c.id, c.fold_into, c.version) for c in again.list()] == [(first.id, None, 1), (second.id, None, 1)]
    assert again.wordings().to_ask(again.askable(), rid) == []
    for pair in ((ONCE, AGAIN), (AGAIN, ONCE)):
        again.wordings().add(*pair, support.ENTAILED, "p/m")
    assert [c.fold_into for c in again.list()] == [None, None]
    again.act(first.id, "reject", 1)
    assert [c.id for c in again.list()] == [second.id]


def test_not_the_same_also_splits_what_the_same_source_rule_merged(tmp_path):
    texts = (
        "團隊每季回顧定價留存與交付並把結論寫進備忘供對照使用",
        "團隊每季回顧定價留存與交付並把結論寫進備忘供對照使用並",
    )
    _lib, store, _rid, sources = _library(tmp_path, f"{texts[0]}。", f"{texts[1]}。")
    first, second = (_claim(store, source, text) for source, text in zip(sources, texts, strict=True))
    for claim, other in ((first, second), (second, first)):
        store.add_evidence(claim.id, "support", other.support[0].ref, OK)
    assert [c.fold_into for c in store.list()] == [None, first.id]
    store.split(second.id, second.version)
    assert [c.fold_into for c in store.list()] == [None, None]


def test_the_split_route_names_a_stale_version_and_a_claim_that_is_not_merged(tmp_path, monkeypatch):
    library, _store, _rid, first, second = _merged(tmp_path)
    httpd, base = _serve(monkeypatch, _core(library, FakeRouter("")))
    try:
        asks = [(second.id, 9), (first.id, 1), ("clm_none", 1), (second.id, 1)]
        got = [_post(f"{base}/v1/claims/{cid}/split", {"version": version}) for cid, version in asks]
        count = _get(f"{base}/v1/claims?scope=library")[1]["count"]
    finally:
        httpd.shutdown()
    assert [(status, body.get("error")) for status, body in got] == [
        (409, "stale_version"),
        (409, "bad_transition"),
        (404, "not_found"),
        (200, None),
    ]
    assert count == 2
