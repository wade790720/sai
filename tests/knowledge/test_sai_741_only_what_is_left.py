"""SAI-741: a claim that lost a source is sent only in words that come from what is left, each batch goes out as the data
stands, and a big group of wordings always ends settled. Made-up text, no model."""

from __future__ import annotations

import itertools
import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from sai.knowledge import claim_check, claim_meaning, claim_wordings, claims, contradictions
from sai.knowledge.claims import Claim, ClaimStore, EvidenceRef
from sai.knowledge.taken_away import RECLASSIFIED
from sai.runtime import essence, support
from tests.knowledge.test_claim_store_library import regions
from tests.knowledge.test_library_reorg import FakeRouter
from tests.knowledge.test_sai683_import_edges import _held_by_another_program
from tests.knowledge.test_sai_705_personal_reimport import NOTE
from tests.knowledge.test_sai_712_personal_always_leaves import _active
from tests.knowledge.test_sai_718_unreadable_collection_file import _forget, _path, _sid
from tests.knowledge.test_sai_729_claims_judged import OK, ROUTE, _answers, _claim, _consent, _library
from tests.knowledge.test_sai_740_named_together import _region, _run
from tests.knowledge.test_sai_741_claim_check_small_fixes import _same_thought
from tests.test_audit_corr_001 import _serve
from tests.test_runtime_chat_003a import http

KEEP, GONE = "老苔酵種每天要餵一次", "張醫師說母親的血壓藥要減半"
NOT_SENT = {
    "both quotes word for word": (f"{KEEP}，{GONE}", KEEP, GONE),
    "the quote left is a part of the claim": (f"{GONE}，每天", "每天", GONE),
    "one word changed": ("張醫師說母親的血壓藥需減半", KEEP, GONE),
    "other characters": ("张医师说母亲的血压药要减半", KEEP, GONE),
    "another sentence of the source": ("母親的血壓藥要減半", KEEP, "張醫師說的話要記下來"),
    "the deleted quote": (GONE, KEEP, GONE),
    "a wording made from both": ("血壓藥要減半，酵種每天餵", KEEP, GONE),
    "a wording nobody can place": ("酵種需要每日照顧", KEEP, GONE),
    "an empty quote is left": ("酵種要有規律地照顧", "", GONE),
}


def _two(tmp_path: Path, text: str, keep: str, gone: str = GONE) -> tuple[Any, ClaimStore, str, list[str], Claim]:
    """A claim with a quote of source 0 and one of source 1."""
    library, store, rid, sources = _library(
        tmp_path, f"{KEEP}。", f"{GONE}。張醫師說的話要記下來。母親的血壓藥要減半。"
    )
    refs = [
        EvidenceRef(source_id=sid, quote=quote, independence_key=sid, context=quote, origin="essence")
        for sid, quote in zip(sources, (keep, gone), strict=True)
    ]
    claim = store.propose(text, refs[:1], [OK])
    assert claim is not None
    store.add_evidence(claim.id, "support", refs[1], OK)
    return library, store, rid, sources, claim


def _anywhere(store: ClaimStore, rid: str) -> str:
    """All that either check would send of this region."""
    asked = [claim_check._to_ask(store, rid, kind) for kind in ("support", "contradictions")]
    return str([*asked, store.wordings().to_name(store.askable(), rid)])


def _held_back(store: ClaimStore, rid: str) -> int:
    return int(claim_check.preview(store, _answers(lambda _a, _b: support.NEUTRAL), ROUTE, rid)["held_back"])


@pytest.mark.parametrize("away", ["delete", "off", "personal"])
@pytest.mark.parametrize("case", NOT_SENT)
def test_a_wording_that_may_come_from_the_source_taken_away_is_not_sent_and_is_counted(
    tmp_path: Path, case: str, away: str
) -> None:
    text, keep, gone = NOT_SENT[case]
    library, store, rid, sources, _made = _two(tmp_path, text, keep, gone)
    _claim(store, sources[0], "老苔酵種每天要餵三次，血壓藥要減半", KEEP)
    if case != "an empty quote is left":
        assert text in _anywhere(store, rid)
    {
        "delete": lambda: library.delete(sources[1]),
        "off": lambda: library.set_off([sources[1]], True),
        "personal": lambda: library.withdraw(sources[1], reason=RECLASSIFIED),
    }[away]()
    sent = _anywhere(store, rid)
    assert text not in sent and gone not in sent
    assert _held_back(store, rid) == 1
    assert _held_back(store, "another region") == 0


def test_a_quote_that_is_not_in_the_source_left_tells_nothing(tmp_path: Path) -> None:
    library, store, _rid, sources, claim = _two(tmp_path, GONE, KEEP)
    ref = EvidenceRef(source_id=sources[0], quote=GONE, independence_key=sources[0], origin="essence")
    store.add_evidence(claim.id, "support", ref, {"label": "FAILED"})
    library.delete(sources[1])
    assert store.askable() == []


@pytest.mark.parametrize("read_gone", [False, True])
def test_a_wording_goes_out_when_a_call_that_read_only_what_is_left_wrote_it(tmp_path: Path, read_gone: bool) -> None:
    text = "酵種需要每日照顧"
    library, store, rid, sources, _made = _two(tmp_path, text, KEEP)
    checks = [{"source_id": sources[0], "quote": KEEP, "ok": True, "reason": None}]
    result = {
        "logic": [{"text": text}],
        "evidence": [{"label": "SUPPORTED", "kind": "stated", "checks": checks}],
        "used": sources if read_gone else sources[:1],
    }
    essence.write_claims(library, result)
    library.delete(sources[1])
    assert [r["citations"][0]["quote"] for r in store.to_check(rid)] == ([] if read_gone else [KEEP])
    assert _held_back(store, rid) == int(read_gone)
    raw = store.file.with_name(claim_wordings.FILE_NAME).read_text("utf-8")
    assert text not in raw and json.loads(raw)["v"] == 1 and json.loads(raw)["workspace_id"] == store.tenant_id


def test_a_wording_the_person_wrote_is_sent_and_new_punctuation_is_no_new_wording(tmp_path: Path) -> None:
    library, store, _rid, sources, claim = _two(tmp_path, GONE, KEEP)
    library.delete(sources[1])
    claim = store.act(claim.id, "edit", claim.version, f"{GONE}！")
    assert store.askable() == []
    claim = store.act(claim.id, "correct", claim.version, "血壓藥的劑量要問醫師")
    assert [c.text for c in store.askable()] == ["血壓藥的劑量要問醫師"]
    claim = store.act(claim.id, "correct", claim.version, GONE)
    assert store.askable() == []
    claim = store.act(claim.id, "correct", claim.version, "張醫師把血壓藥減半", by="sai")
    assert store.askable() == []
    store.act(claim.id, "correct", claim.version, "血壓藥的劑量要問醫師")
    library.delete(sources[0])
    assert store.askable() == []


@pytest.mark.parametrize(
    ("text", "quote", "stands"),
    [
        ("每天要餵一次！", KEEP, True),
        ("He is ill.", "Today he is ill, again", True),
        ("he is ill", "she is ill", False),
        ("冰箱要 -5 度", "冰箱要 5 度", False),
        ("Кровь 5", "5", False),
        ("血圧の薬", "血圧薬", False),
        ("。", "！", False),
    ],
)
def test_only_words_that_stand_whole_in_a_quote_count(text: str, quote: str, stands: bool) -> None:
    assert claim_meaning.stands_in(text, [quote]) is stands


def _sent_claims(prompt: str) -> list[str]:
    return re.findall(r"^  claim: (.*)$", prompt, re.MULTILINE)


def _go(store: ClaimStore, rid: str, answer: Callable[[Any], str], kind: str = "support") -> dict[str, Any]:
    router = FakeRouter(answer)
    view = claim_check.preview(store, router, ROUTE, rid, kind)
    body = {"region_id": rid, "consent": _consent(view)}
    return dict(claim_check.run(store, router, ROUTE, body, kind)["check"])


def test_a_batch_goes_out_with_the_wording_of_that_moment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(claim_check, "BATCH", 1)
    _lib, store, rid, _sources, claim = _two(tmp_path, KEEP, KEEP)
    judge, sent, new = _answers(lambda _a, _b: support.NEUTRAL), list[str](), "老苔酵種，每天要餵一次！"

    def answer(request: Any) -> str:
        sent.extend(_sent_claims(request.prompt))
        if len(sent) == 1:
            store.act(claim.id, "edit", claim.version, new)
        return str(judge.reply(request))

    _go(store, rid, answer)
    assert sent == [KEEP, new]


@pytest.mark.parametrize("kind", ["support", "contradictions"])
def test_a_batch_goes_out_with_the_text_around_its_quote_of_that_moment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    monkeypatch.setattr(claim_check, "BATCH", 1)
    store, rid, _sources = _region(tmp_path, *(f"老苔酵種每天要餵{n}次" for n in "一二三"))
    around, seen = ["舊的旁邊文字"], list[bool]()
    monkeypatch.setattr(support, "context_of", lambda _library, ref, _read=None: f"{ref.quote}。{around[0]}。")
    judge = _answers(lambda _a, _b: support.NEUTRAL)

    def answer(request: Any) -> str:
        if "context:" in request.prompt:
            seen.append("舊的旁邊文字" in request.prompt)
            around[0] = "新的旁邊文字"
        return str(judge.reply(request))

    _go(store, rid, answer, kind)
    assert len(seen) > 1 and seen == [True] + [False] * (len(seen) - 1)


def test_the_names_are_asked_with_the_wording_of_that_moment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store, rid, _sources = _region(tmp_path, "Feed it daily", "Keep the jar closed")
    real, once = claim_wordings.name_same, list[int]()

    def edited_first(router: Any, texts: Any, **kw: Any) -> Any:
        if not once:
            once.append(1)
            own = store.list()[0]
            store.act(own.id, "edit", own.version, "FEED it daily")
        return real(router, texts, **kw)

    monkeypatch.setattr(claim_check, "name_same", edited_first)
    prompts, judge = list[str](), _answers(lambda _a, _b: support.NEUTRAL)

    def answer(request: Any) -> str:
        prompts.append(request.prompt)
        return str(judge.reply(request))

    _go(store, rid, answer)
    assert "FEED it daily" in prompts[0]


def _quotes_checked(store: ClaimStore) -> None:
    for claim in store.list():
        store.set_support(claim.support[0].id, support.ENTAILED, "p/m", support.SUPPORT_VERSION)


def test_after_a_no_the_rows_that_still_wait_fill_whole_batches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(claim_check, "BATCH", 2)
    texts = _same_thought(8)
    store, rid, _sources = _region(tmp_path, *texts)
    _quotes_checked(store)
    no = {texts[0], texts[4]}
    judge = _answers(lambda a, b: support.NEUTRAL if {a, b} & no else support.ENTAILED)
    named = json.dumps({"groups": [[1, 2], [3, 4], [5, 6], [7, 8]]})
    out = _go(store, rid, lambda r: named if r.system == claim_wordings.NAME_SYSTEM else str(judge.reply(r)))
    # One call names, two ask the four pairs, and one asks the two pairs that got a yes the other way round.
    assert (out["calls"], out["not_checked"]) == (4, 0)


Says = Callable[[str, str], bool]


def _all_named(says: Says) -> FakeRouter:
    """A model that names all it is shown as one thought and says yes where `says` does."""
    judge = _answers(lambda a, b: support.ENTAILED if a == b or says(a, b) else support.NEUTRAL)

    def answer(request: Any) -> str:
        if request.system != claim_wordings.NAME_SYSTEM:
            return str(judge.reply(request))
        shown = len(re.findall(r"^\d+\. ", request.prompt, re.MULTILINE))
        return json.dumps({"groups": [list(range(1, shown + 1))]})

    return FakeRouter(answer)


def _until_checked(store: ClaimStore, rid: str, router: FakeRouter) -> int:
    """Checks until nothing is left to check. Returns how many claims are listed."""
    for _ in range(40):
        view = claim_check.preview(store, router, ROUTE, rid)
        if not view["ok"]:
            break
        out = _run(store, rid, router)[1]
        assert out["error"] is None and out["calls"] <= view["calls"]
        if not out["not_checked"]:
            assert claim_check.preview(store, router, ROUTE, rid)["error"] == "nothing_to_check"
    assert view["error"] == "nothing_to_check"
    return sum(not c.fold_into for c in store.list())


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> None:
    seconds = itertools.count()
    monkeypatch.setattr(claims, "_now", lambda: "2026-12-30T00:{:02d}:{:02d}+00:00".format(*divmod(next(seconds), 60)))


@pytest.mark.usefixtures("clock")
@pytest.mark.parametrize("count", [11, 12, 20])
@pytest.mark.parametrize("odd", [0, 5])
def test_one_odd_wording_does_not_keep_the_others_apart(tmp_path: Path, count: int, odd: int) -> None:
    texts = _same_thought(count)
    store, rid, _sources = _region(tmp_path, *texts)
    assert _until_checked(store, rid, _all_named(lambda a, b: texts[odd] not in (a, b))) == 2


@pytest.mark.usefixtures("clock")
@pytest.mark.parametrize("count", [11, 12])
@pytest.mark.parametrize("act", ["confirm", "split", "reject"])
def test_what_the_person_says_never_splits_a_big_group_for_good(tmp_path: Path, count: int, act: str) -> None:
    store, rid, _sources = _region(tmp_path, *_same_thought(count))
    router = _all_named(lambda _a, _b: True)
    if act == "reject":
        first = store.list()[0]
        store.wordings().add_named([c.text for c in store.list()], [range(count)], "p/m")
        store.act(first.id, "reject", first.version)
        assert _until_checked(store, rid, router) == 1
        return
    assert _until_checked(store, rid, router) == 1
    own = store.list()[5]
    if act == "confirm":
        store.act(own.id, "confirm", own.version)
        assert _until_checked(store, rid, router) == 1
        assert {c.fold_into for c in store.list() if c.id != own.id} == {own.id}
    else:
        store.split(own.id, own.version)
        assert _until_checked(store, rid, router) == 2


def test_a_pair_without_an_answer_is_not_sent_again_in_the_same_check(tmp_path: Path) -> None:
    store, rid, _sources = _region(tmp_path, *_same_thought(12))
    _quotes_checked(store)
    judge, sent = _all_named(lambda _a, _b: True), list[tuple[str, ...]]()

    def answer(request: Any) -> str:
        said = json.loads(judge.reply(request))
        if "labels" in said:
            lines = re.findall(r"^  (?:claim|quote): .*$", request.prompt, re.MULTILINE)
            sent.extend(zip(lines[::2], lines[1::2], strict=True))
            said["labels"] = said["labels"][1:]
        return json.dumps(said)

    _go(store, rid, answer)
    assert len(sent) == len(set(sent)) > 12


@pytest.mark.usefixtures("clock")
def test_a_check_does_not_say_it_is_done_while_a_no_gave_new_pairs(tmp_path: Path) -> None:
    texts = _same_thought(12)
    store, rid, _sources = _region(tmp_path, *texts)
    _quotes_checked(store)
    store.wordings().add_named(texts, [range(12)], "p/m")
    assert len(claim_check._to_ask(store, rid, "support")) == 2 * 11
    router = _all_named(lambda a, b: texts[0] not in (a, b))
    out = _run(store, rid, router)[1]
    assert claim_check.preview(store, router, ROUTE, rid)["ok"] and out["not_checked"] > 0


@pytest.mark.usefixtures("clock")
def test_a_big_group_is_asked_about_the_claim_the_others_fold_into(tmp_path: Path) -> None:
    texts = _same_thought(12)
    store, rid, _sources = _region(tmp_path, *texts)
    _quotes_checked(store)
    store.wordings().add_named(texts, [range(12)], "p/m")
    own = store.list()[5]
    store.act(own.id, "confirm", own.version)
    rows = claim_check._to_ask(store, rid, "support")
    assert len(rows) == 2 * 11 and all(own.text in (r["text"], r["citations"][0]["quote"]) for r in rows)


@pytest.mark.usefixtures("clock")
def test_a_small_group_beside_a_big_one_is_settled_whole(tmp_path: Path) -> None:
    texts = _same_thought(16)
    big, small = set(texts[:12]), set(texts[12:])
    store, rid, _sources = _region(tmp_path, *texts)
    judge = _all_named(lambda a, b: {a, b} <= big or ({a, b} <= small and texts[12] not in (a, b)))
    named = json.dumps({"groups": [list(range(1, 13)), list(range(13, 17))]})
    router = FakeRouter(lambda r: named if r.system == claim_wordings.NAME_SYSTEM else str(judge.reply(r)))
    assert _until_checked(store, rid, router) == 3


def test_a_region_says_how_many_of_its_claims_an_unread_import_record_hides(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    httpd, core, base = _serve(tmp_path)
    try:
        cid, run = _active(core, NOTE)
        one, two = regions(core.library, "發酵", "廚房")
        core.library.move_to_region(_sid(run), one)
        _claim(ClaimStore.for_library(core.library), _sid(run), KEEP)

        def seen(region: str) -> tuple[int, int]:
            body = http("GET", f"{base}/v1/claims?region_id={region}")[1]
            return body["count"], body["hidden"]

        before = seen(one)
        _forget(core)
        with monkeypatch.context() as held:
            _held_by_another_program(held, _path(core, cid))
            during = seen(one), seen(two)
        assert (before, during, seen(one)) == ((1, 0), ((0, 1), (0, 0)), (1, 0))
    finally:
        httpd.shutdown()


def test_a_claim_the_region_still_lists_is_not_counted_as_hidden(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    library, store, rid, sources, _made = _two(tmp_path, KEEP, KEEP)
    monkeypatch.setattr(library, "hidden_rows", lambda: {sources[1]: library._current_map()[sources[1]]})
    assert store.hidden(rid) == 0


def test_the_contradiction_check_counts_the_claims_it_leaves_out(tmp_path: Path) -> None:
    library, store, rid, sources, _made = _two(tmp_path, f"{KEEP}，{GONE}", KEEP)
    library.delete(sources[1])
    router = _answers(lambda _a, _b: support.NEUTRAL)
    assert claim_check.preview(store, router, ROUTE, rid, "contradictions")["held_back"] == 1
    assert contradictions.to_ask(store, rid) == []
