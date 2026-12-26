"""SAI-740: claims that say the same with other words reach the model, and nothing merges before it says so both ways."""

from __future__ import annotations

import itertools
import json
import re
from collections.abc import Callable
from typing import Any

import pytest

from sai.knowledge import claim_check, claim_wordings
from sai.knowledge.claims import ClaimStore
from sai.runtime import support
from tests.knowledge.test_claim_store_library import regions
from tests.knowledge.test_claim_support_check import ROUTE, _consent
from tests.knowledge.test_library_reorg import FakeRouter
from tests.knowledge.test_sai_729_claims_judged import _answers, _claim, _library

SHOP, BRANCH = "開分店之前，先確認一家店能獲利", "拓點前要弄清楚單店賺不賺錢，不然開越多虧越多"
OTHER = "招牌的字要大到對街看得見"
Same = Callable[[str, str], bool]


def _model(says: Same, may: Same | None = None) -> FakeRouter:
    """Names every pair `may` accepts (default: the same as `says`), then answers each direction by `says`."""
    judge = _answers(lambda a, b: support.ENTAILED if a == b or says(a, b) else support.NEUTRAL)

    def answer(request: Any) -> str:
        if request.system != claim_wordings.NAME_SYSTEM:
            return str(judge.reply(request))
        shown = [(int(n), text) for n, text in re.findall(r"^(\d+)\. (.*)$", request.prompt, re.MULTILINE)]
        groups = [[n, m] for (n, a), (m, b) in itertools.combinations(shown, 2) if (may or says)(a, b)]
        return json.dumps({"groups": groups})

    return FakeRouter(answer)


def _region(tmp_path: Any, *texts: str) -> tuple[ClaimStore, str, list[str]]:
    _lib, store, rid, sources = _library(tmp_path, *(f"{t}。" for t in texts))
    for source, text in zip(sources, texts, strict=True):
        _claim(store, source, text)
    return store, rid, sources


def _run(store: ClaimStore, rid: str, router: FakeRouter) -> tuple[dict[str, Any], dict[str, Any]]:
    view = claim_check.preview(store, router, ROUTE, rid)
    assert view["ok"], view["error"]
    return view, claim_check.run(store, router, ROUTE, {"region_id": rid, "consent": _consent(view)})["check"]


def _shown(router: FakeRouter) -> list[str]:
    return [r.prompt for r in router.requests if r.system == claim_wordings.NAME_SYSTEM]


def _pair(a: str, b: str) -> bool:
    return {a, b} == {SHOP, BRANCH}


def test_two_wordings_with_no_word_in_common_are_asked_about_and_merged(tmp_path):
    store, rid, _sources = _region(tmp_path, SHOP, BRANCH, OTHER)
    router = _model(_pair)
    _view, out = _run(store, rid, router)
    assert [r["text"] for r in out["results"] if r["outcome"] == "same"]
    assert [bool(c.fold_into) for c in store.list()] == [False, True, False]
    assert claim_check.preview(store, router, ROUTE, rid)["error"] == "nothing_to_check"
    raw = store.file.with_name(claim_wordings.FILE_NAME).read_text("utf-8")
    (row,) = [r for r in map(json.loads, raw.splitlines()) if r.get("kind") == "named"]
    assert (row["v"], row["workspace_id"]) == (1, store.tenant_id)
    assert SHOP not in raw and BRANCH not in json.dumps(row, ensure_ascii=False)


def test_a_named_pair_stays_two_claims_when_one_direction_is_no(tmp_path):
    store, rid, _sources = _region(tmp_path, SHOP, BRANCH)
    router = _model(lambda _a, _b: False, may=_pair)
    _view, out = _run(store, rid, router)
    assert [c.fold_into for c in store.list()] == [None, None]
    assert [r["outcome"] for r in out["results"]].count("different") == 1


@pytest.mark.parametrize("says", [True, False])
def test_the_second_direction_is_asked_only_after_a_yes(tmp_path, monkeypatch, says):
    monkeypatch.setattr(claim_check, "BATCH", 1)
    store, rid, _sources = _region(tmp_path, SHOP, BRANCH)
    router = _model(lambda _a, _b: says, may=_pair)
    view, out = _run(store, rid, router)
    assert (view["calls"], out["calls"]) == (5, 5 if says else 4)
    assert out["not_checked"] == 0


def test_a_pair_the_person_split_is_neither_asked_nor_merged_when_a_model_names_it_again(tmp_path):
    store, rid, sources = _region(tmp_path, SHOP, BRANCH)
    router = _model(_pair)
    _run(store, rid, router)
    folded = next(c for c in store.list() if c.fold_into)
    store.split(folded.id, folded.version)
    _claim(store, sources[0], OTHER, quote=SHOP)
    router.requests.clear()
    _run(store, rid, router)
    assert len(_shown(router)) == 1
    asked = [r.prompt for r in router.requests if r.system != claim_wordings.NAME_SYSTEM]
    assert not any(f"claim: {SHOP}" in p or f"claim: {BRANCH}" in p for p in asked)
    assert not any(c.fold_into for c in store.list())


def test_a_check_never_makes_more_calls_than_its_preview_and_the_rest_waits(tmp_path, monkeypatch):
    monkeypatch.setattr(claim_check, "BATCH", 2)
    texts = ["鹽要最後放", "刀要常磨", "鍋子先燒熱", "菜葉瀝乾再炒", "湯用小火煮", "麵水留一杯"]
    store, rid, _sources = _region(tmp_path, *texts)
    router = _model(lambda _a, _b: False, may=lambda _a, _b: True)
    left = []
    for _ in range(9):
        view = claim_check.preview(store, router, ROUTE, rid)
        if not view["ok"]:
            break
        router.requests.clear()
        _view, out = _run(store, rid, router)
        assert len(router.requests) == out["calls"] <= view["calls"]
        left.append(out["not_checked"])
    assert view["error"] == "nothing_to_check"
    assert left[0] > 0 and left[-1] == 0


def test_in_a_long_region_every_two_claims_are_shown_together_once(tmp_path, monkeypatch):
    monkeypatch.setattr(claim_wordings, "NAME_AT_ONCE", 4)
    texts = ["鹽要最後放", "刀要常磨", "鍋子先燒熱", "菜葉瀝乾再炒", "湯用小火煮", "麵水留一杯"]
    store, rid, sources = _region(tmp_path, *texts)
    router = _model(lambda _a, _b: False)
    _run(store, rid, router)
    shown = _shown(router)
    assert len(shown) == 3 and all(sum(t in p for t in texts) <= 4 for p in shown)
    assert all(any(a in p and b in p for p in shown) for a, b in itertools.combinations(texts, 2))
    _claim(store, sources[0], OTHER, quote=texts[0])
    router.requests.clear()
    _run(store, rid, router)
    assert _shown(router) and all(OTHER in p for p in _shown(router))


def _names(answer: str, says: Same = lambda _a, _b: False) -> FakeRouter:
    judge = _model(says)
    return FakeRouter(lambda r: answer if r.system == claim_wordings.NAME_SYSTEM else judge.reply(r))


@pytest.mark.parametrize(
    "groups",
    [[["1", "2"]], [{"claims": [1, 2]}], [1, 2], [[1.0, 2.0]], [[True, 2]], [[1, 99]], [[1, 2], [0, 1]], {"1": 2}],
)
def test_an_answer_in_another_shape_is_a_failed_call_and_the_claims_are_shown_again(tmp_path, groups):
    store, rid, _sources = _region(tmp_path, SHOP, BRANCH)
    with pytest.raises(claim_check.ClaimError, match="model_failed"):
        _run(store, rid, _names(json.dumps({"groups": groups})))
    last = claim_check.last(store, rid)
    assert last is not None and (last["error"], last["not_checked"]) == ("not_json", 2)
    good = _model(_pair)
    _run(store, rid, good)
    assert len(_shown(good)) == 1
    assert sum(bool(c.fold_into) for c in store.list()) == 1


@pytest.mark.parametrize("groups", [[], [[1]], [[1, 1], [2]]])
def test_an_answer_that_names_no_two_claims_is_kept(tmp_path, groups):
    store, rid, _sources = _region(tmp_path, SHOP, BRANCH)
    _view, out = _run(store, rid, _names(json.dumps({"groups": groups})))
    assert (out["error"], out["not_checked"]) == (None, 0)
    assert claim_check.preview(store, _model(_pair), ROUTE, rid)["error"] == "nothing_to_check"


def test_an_answer_that_names_too_many_pairs_is_refused_and_said(tmp_path, monkeypatch):
    monkeypatch.setattr(claim_wordings, "NAMED_AT_MOST", 3)
    store, rid, _sources = _region(tmp_path, "鹽要最後放", "刀要常磨", "鍋子先燒熱", "菜葉瀝乾再炒")
    with pytest.raises(claim_check.ClaimError, match="model_failed"):
        _run(store, rid, _names('{"groups": [[1, 2, 3, 4]]}'))
    last = claim_check.last(store, rid)
    assert last is not None and (last["error"], last["labelled"], last["not_checked"]) == ("named_too_many", 4, 4)
    view, out = _run(store, rid, _names('{"groups": [[1, 2, 3], [3, 2, 1]]}'))
    assert view["evidence"] == 4 and out["error"] is None


def test_a_run_sends_only_claims_of_the_region_their_quotes_and_close_claims_of_another_region(tmp_path):
    near, far = "開分店之前，要先確認一家店能獲利才行", "鍋子要先燒熱"
    library, store, rid, sources = _library(tmp_path, *(f"{t}。" for t in (SHOP, BRANCH, near, far)))
    (other,) = regions(library, "廚房")
    for source in sources[2:]:
        library.move_to_region(source, other)
    for source, text in zip(sources, (SHOP, BRANCH, near, far), strict=True):
        _claim(store, source, text)
    router = _model(lambda _a, _b: False)
    _run(store, rid, router)
    sent = {
        re.sub(r"^(\d+\. | {2}claim: | {2}quote: )", "", line)
        for r in router.requests
        for line in r.prompt.splitlines()[1:]
        if re.match(r"\d+\. | {2}(claim|quote): ", line)
    }
    assert sent == {SHOP, BRANCH, near}
    assert near not in "".join(_shown(router))


def test_a_consent_does_not_cover_a_claim_that_joined_the_ones_to_compare(tmp_path):
    store, rid, sources = _region(tmp_path, SHOP, BRANCH)
    router = _model(_pair)
    view = claim_check.preview(store, router, ROUTE, rid)
    added = _claim(store, sources[0], OTHER, quote=SHOP)
    store.set_support(added.support[0].id, support.ENTAILED, "p/m", support.SUPPORT_VERSION)
    assert len(store.to_check(rid)) == 2
    with pytest.raises(claim_check.ClaimError) as stale:
        claim_check.run(store, router, ROUTE, {"region_id": rid, "consent": _consent(view)})
    assert (stale.value.status, stale.value.payload()["reason"]) == (409, "scope_changed")
    assert router.requests == []


def test_an_unusable_answer_leaves_the_claims_to_compare_for_the_next_check(tmp_path):
    store, rid, _sources = _region(tmp_path, SHOP, BRANCH)
    good = _model(_pair)
    router = FakeRouter(lambda r: "MOCK" if r.system == claim_wordings.NAME_SYSTEM else good.reply(r))
    with pytest.raises(claim_check.ClaimError, match="model_failed"):
        _run(store, rid, router)
    last = claim_check.last(store, rid)
    assert last is not None and (last["error"], last["labelled"], last["not_checked"]) == ("not_json", 2, 2)
    _run(store, rid, good)
    assert sum(bool(c.fold_into) for c in store.list()) == 1


def test_another_workspaces_named_row_is_not_read_and_older_rows_still_load(tmp_path):
    store, rid, _sources = _region(tmp_path, SHOP, BRANCH)
    path = store.file.with_name(claim_wordings.FILE_NAME)
    store.wordings().add_named([SHOP, BRANCH], [[0, 1]], "p/m")
    assert len(store.wordings().to_ask(store.askable(), rid)) == 2
    row = json.loads(path.read_text("utf-8"))
    old = {"v": 1, "workspace_id": store.tenant_id, "label": "ENTAILED", "model": "p/m", "at": "2026-12-24"}
    one, two = row["claims"]
    path.write_text(
        "".join(
            json.dumps(r) + "\n"
            for r in ({**row, "workspace_id": "workspace.other"}, old | {"claim": one, "quote": two})
        ),
        "utf-8",
    )
    assert store.wordings().to_ask(store.askable(), rid) == []
    assert store.wordings().to_name(store.askable(), rid)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(old | {"claim": two, "quote": one}) + "\n")
    assert sum(bool(c.fold_into) for c in store.list()) == 1
