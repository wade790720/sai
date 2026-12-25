"""SAI-701. After an answer, Sai shows at most two passages of the person's own Library that can help, each with its
source, a quote and a choice that lasts. Real imports and the real HTTP routes; the embedding model is a fake."""

from __future__ import annotations

import json
import re
import shutil
import threading
import urllib.error
import urllib.request
from collections.abc import Iterator
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

from sai.cognition.candidates import CandidateKind, KnowledgeCandidate
from sai.knowledge import retrieval_grant
from sai.models import ModelRouter
from sai.models.embedding import Embedded, EmbeddingError, EmbeddingProvider, Reranked
from sai.models.providers.mock import MockProvider
from sai.models.schema import ModelResponse
from sai.runtime import hints, librarian
from sai.runtime.conversation import MessageRole
from sai.runtime.core import SaiCore
from sai.vocabulary import REJECTED_STATUS
from tests.runtime.test_v15_http_e2e import _call, _feed
from tests.test_reset_context_workspace import _serve

WS = "workspace.local-default"
QUOTE = "先問對方的標準是什麼，再把你的數字放到桌上。"
SOURCES = {
    "談判筆記": f"# 被拒絕時\n\n- [ ] **先問**對方的標準是什麼，再把你的數字放到桌上。\n\n# 暖場\n\n{'見面先聊天氣，讓彼此都放鬆下來。'}\n",
    "加薪筆記": "# 開口之前\n\n把這一年做成的三件事寫成一頁，帶進會議室。\n",
    "主管筆記": "# 主管怎麼想\n\n主管要向上交代，所以給他一個好交代的理由。\n",
    "堆肥筆記": "# 翻堆\n\n熱堆肥每三天翻一次，溫度才會夠高。\n",
}
SITUATION = "下週要跟老闆談薪水，怕又被一句話打發掉"
HELPS = ("標準", "三件事", "交代")


class Fake(EmbeddingProvider):
    """The three pay notes help with the pay situation, and a note about Sai with any text that names it."""

    name, embedding_model, rerank_model, dim, host = "mock", "mock-embed", "mock-rerank", 2, "127.0.0.1"
    fail = False

    def __init__(self) -> None:
        self.sent: list[str] = []

    def embed(self, texts: list[str]) -> Embedded:
        if self.fail:
            raise EmbeddingError("down")
        self.sent += texts
        return Embedded([[1.0, 0.1] if any(w in t for w in (*HELPS, "薪水")) else [0.1, 1.0] for t in texts], 0)

    def rerank(self, query: str, documents: list[str]) -> Reranked:
        self.sent += [query, *documents]
        named = "sai" in query.lower()
        fits = [("薪水" in query and any(w in d for w in HELPS)) or (named and "Sai" in d) for d in documents]
        return Reranked(
            sorted(((i, 0.99 - i / 1000 if fit else 0.01) for i, fit in enumerate(fits)), key=lambda s: -s[1]), 0
        )


class Cites(MockProvider):
    reply = "你可以先準備好。"

    def generate(self, prompt: str, **kwargs: Any) -> ModelResponse:
        return ModelResponse(text=self.reply, provider="mock", model="mock", finish_reason="stop")


def _core() -> SaiCore:
    router = ModelRouter()
    router.providers = {"mock": Cites()}
    router.model_sources = {}
    core = SaiCore(
        prefer_mock=True,
        development_mode=True,
        workspace_id=WS,
        persist_knowledge=True,
        router=router,
        persist_outcomes=True,
        persist_conversations=True,
        growth_enabled=True,
    )
    retriever = core.assembler.hybrid_retriever
    assert retriever is not None
    retriever.embedder = Fake()
    retriever.permit = lambda _chars: None
    return core


@pytest.fixture()
def world(monkeypatch) -> Iterator[dict[str, Any]]:
    core = _core()
    collection = core.collections.create(WS, "hints")
    for title, text in SOURCES.items():
        core.collections.add_file(collection["id"], WS, f"{title}.md", _feed(text.encode()))
    httpd, base = _serve(monkeypatch, core)
    try:
        for row in core.collections.inventory(collection["id"], WS)["items"]:
            status, out = _call(f"{base}/v1/knowledge/{row['run_id']}/activate", {})
            assert status == 200, out
        retriever = core.assembler.hybrid_retriever
        assert retriever is not None and retriever.build(WS)["pending"] == 0
        yield {"base": base, "core": core, "ids": {s["title"]: s["id"] for s in core.library.list_sources()}}
    finally:
        httpd.shutdown()


def _ask(world, text: str = SITUATION) -> tuple[str, dict[str, Any]]:
    status, chat = _call(f"{world['base']}/v1/chat", {"input": text})
    assert status == 200, chat
    return chat["response"]["run_id"], chat["response"]["metadata"]


def _hints(world, run_id: str) -> list[dict[str, Any]]:
    status, body = _call(f"{world['base']}/v1/runs/{run_id}/hints")
    assert status == 200, body
    return body["hints"]


def _titles(world, text: str = SITUATION) -> list[str]:
    return [h["title"] for h in _hints(world, _ask(world, text)[0])]


def test_two_hints_with_a_verbatim_quote_that_opens_at_its_passage(world) -> None:
    run_id, metadata = _ask(world)
    found = _hints(world, run_id)
    assert len(found) == 2 and len({h["source_id"] for h in found}) == 2
    assert {h["title"] for h in found} <= {"談判筆記", "加薪筆記", "主管筆記"}
    for h in found:
        _status, passage = _call(
            f"{world['base']}/v1/library/sources/{h['source_id']}/passage?segment_id={h['segment_id']}"
        )
        assert h["quote"] in json.dumps(passage, ensure_ascii=False).replace("**", "")
        assert h["heading"] and h["useful"] is None
    assert _hints(world, run_id) == found, "asking again gives the same hints"
    assert "discovery" not in metadata


def test_a_source_the_answer_cites_is_not_a_hint(world) -> None:
    core = world["core"]
    core.router.providers["mock"].reply = "先問對方的標準 [S1]。"
    run_id, metadata = _ask(world)
    cited = {c["source_id"] for c in metadata["citations"]}
    assert cited and not cited & {h["source_id"] for h in _hints(world, run_id)}
    pay = {world["ids"][t] for t in ("談判筆記", "加薪筆記", "主管筆記")}
    core.hints.expect("run_all", SITUATION, pay)
    assert _hints(world, "run_all") == []


def test_nothing_shows_when_nothing_helps_or_nothing_may_be_sent(world) -> None:
    core = world["core"]
    assert _titles(world, "今天台北會下雨嗎") == []
    retriever = core.assembler.hybrid_retriever
    retriever.permit = lambda _chars: "no_grant"
    retriever.embedder.sent.clear()
    assert _titles(world) == [] and _titles(world, "主管要向上交代，我卻不知道怎麼幫他") == []
    assert retriever.embedder.sent == []
    core.assembler.hybrid_retriever = None
    assert _titles(world) == []
    assert _hints(world, "run_of_long_ago") == []
    assert not core.hints._file().exists()


ADDRESSED = """早安，Sai|Sai 早安|hi Sai|Hello Sai|嗨 Sai|Sai 你好|謝謝 Sai|謝謝你，Sai|Sai，今天先這樣|good morning, Sai
good night Sai|thanks Sai|Sai 在嗎|Sai，幫我把這句翻成英文|晚安 Sai|Sai，現在幾點
早安Sai|SAI，現在幾點？|謝謝你 sai！明天見|謝謝，Sai，今天先這樣|嗨 Sai 幫我把這句翻成英文|hi Sai can you translate this|謝謝 Sai 😊
@Sai 你覺得呢|Sai|Sai？"""
ABOUT_SAI = """Sai 怎麼存檔案？|我想知道 Sai 怎麼把檔案存起來|How does Sai store my files?|Does Sai store my files?
Sai's way to store files|Sai 的檔案存在哪裡|我要跟投資人介紹 Sai 這個產品，不知道怎麼開場|「Sai」是什麼"""


def test_the_name_as_a_form_of_address_finds_nothing_and_as_the_topic_it_does(world) -> None:
    core = world["core"]
    _add(world, "Sai 說明", "# 存檔\n\nSai 把每一份檔案的原件存在檔案庫裡。\n")
    found = lambda said: [h["title"] for h in hints.find(core, said, set())]
    assert [said for said in re.split(r"[|\n]", ADDRESSED) if found(said)] == []
    assert [said for said in re.split(r"[|\n]", ABOUT_SAI) if found(said) != ["Sai 說明"]] == []
    assert len(found(f"Sai，{SITUATION}")) == 2 and "Sai 說明" not in found(f"Sai，{SITUATION}")
    core.assembler.hybrid_retriever.embedder.sent.clear()
    assert found("Sai？") == [] and core.assembler.hybrid_retriever.embedder.sent == []


def _grant(world) -> dict[str, Any]:
    """The real consent instead of the fixture's yes to everything."""
    jobs, retriever = world["core"].library_jobs, world["core"].assembler.hybrid_retriever
    retriever.permit = jobs.retrieval_permit
    shown = _call(f"{world['base']}/v1/library/retrieval")[1]
    consent = {k: shown[k] for k in ("purpose", "provider", "models", "egress_host", "download") if shown.get(k)}
    status, out = _call(f"{world['base']}/v1/library/grants", {"consent": consent})
    assert status in (200, 201), out
    # The consent starts a background index build, and its probe counts as use. It must land before a test reads the use.
    for build in [t for t in threading.enumerate() if t.name == "retrieval-server"]:
        build.join(60)
        assert not build.is_alive(), "the background index build did not end"
    grant = retrieval_grant.current(jobs)
    assert grant is not None
    return grant


def _used(world) -> tuple[int, int]:
    grant = _call(f"{world['base']}/v1/library/retrieval")[1]["grant"]
    return grant["used_calls"], grant["used_tokens_est"]


def _spend_all_but(world, grant: dict[str, Any], left: int) -> None:
    use = {"v": 1, "grant_id": grant["id"], "used_calls": 1, "used_tokens_est": grant["max_tokens"] - left}
    retrieval_grant.write_use(world["core"].library_jobs, use)


def test_every_character_sent_for_hints_counts_in_the_use_the_person_sees(world) -> None:
    fake = world["core"].assembler.hybrid_retriever.embedder
    _grant(world)
    run_id, _metadata = _ask(world)
    calls, used = _used(world)
    fake.sent.clear()
    assert len(_hints(world, run_id)) == 2
    passages = sum(len(text) for text in fake.sent if SITUATION not in text)
    after = (calls + 3, used + 3 * len(SITUATION) + passages)
    assert passages and _used(world) == after
    fake.sent.clear()
    assert _hints(world, run_id) and fake.sent == [] and _used(world) == after, "reading them again sends nothing"


@pytest.mark.parametrize("why", ["no_grant", "revoked", "spent", "other_host"])
def test_nothing_is_sent_for_hints_without_a_usable_grant_for_this_computer(world, why: str) -> None:
    retriever = world["core"].assembler.hybrid_retriever
    fake = retriever.embedder
    if why == "other_host":
        fake.host = "retrieval.example"
    if why == "no_grant":
        retriever.permit = world["core"].library_jobs.retrieval_permit
    else:
        grant = _grant(world)
    if why == "revoked":
        assert _call(f"{world['base']}/v1/library/grants/{grant['id']}/revoke", {})[0] == 200
    run_id, _metadata = _ask(world)
    if why == "spent":
        _spend_all_but(world, grant, 0)
    assert (retriever.permit(1) is None) == (why == "other_host")
    fake.sent.clear()
    assert _hints(world, run_id) == [] and fake.sent == []


def test_a_budget_that_ends_with_the_question_sends_no_passage(world) -> None:
    fake = world["core"].assembler.hybrid_retriever.embedder
    grant = _grant(world)
    run_id, _metadata = _ask(world)
    _spend_all_but(world, grant, len(SITUATION))
    fake.sent.clear()
    assert _hints(world, run_id) == [] and fake.sent == [hints._NEAR.format(SITUATION)]


def test_the_answer_does_not_wait_for_hints_or_fail_with_them(world) -> None:
    fake = world["core"].assembler.hybrid_retriever.embedder
    run_id, _metadata = _ask(world)
    assert not any(hints._HELPS.format(SITUATION) in s for s in fake.sent), "no hint work before the screen asks"
    fake.fail = True
    assert _hints(world, run_id) == []


def test_a_choice_lasts_changes_and_counts_in_its_week(world) -> None:
    run_id, _metadata = _ask(world)
    first, second = _hints(world, run_id)
    rate = lambda hint, useful: _call(f"{world['base']}/v1/hints/{hint}/feedback", {"useful": useful})
    assert rate(first["id"], False)[0] == rate(second["id"], True)[0] == 200
    assert rate("hint_unknown", True)[0] == 404 and rate(first["id"], "yes")[0] == 400

    week = _call(f"{world['base']}/v1/hints/weekly")[1]
    assert (week["shown"], week["useful"], week["not_useful"]) == (2, 1, 1)
    assert _call(f"{world['base']}/v1/hints/weekly?week=2020-01-01")[1]["shown"] == 0
    assert _call(f"{world['base']}/v1/hints/weekly?week=x")[0] == 400

    again = hints.HintStore(persist=True)
    assert [h["useful"] for h in again.for_run(world["core"], run_id)] == [False, True]
    assert not again.choose("workspace.other", first["id"], True)
    assert rate(first["id"], True)[0] == 200
    assert [h["useful"] for h in _hints(world, run_id)] == [True, True]
    assert _call(f"{world['base']}/v1/hints/weekly")[1]["useful"] == 2


def test_a_passage_shown_under_two_answers_counts_once_in_its_week(world) -> None:
    first, again = (_hints(world, _ask(world)[0]) for _ in range(2))
    assert [h["quote"] for h in first] == [h["quote"] for h in again]
    store = world["core"].hints
    week = lambda: _call(f"{world['base']}/v1/hints/weekly")[1]
    assert week()["shown"] == 2
    store.choose(WS, first[0]["id"], True)
    store.choose(WS, again[0]["id"], False)
    assert (week()["shown"], week()["useful"], week()["not_useful"]) == (2, 0, 1), "the latest choice on it"
    store.choose(WS, first[0]["id"], True)
    assert (week()["useful"], week()["not_useful"]) == (1, 0)


def test_not_useful_under_one_answer_hides_the_passage_under_an_earlier_one(world) -> None:
    core, rest = world["core"], {world["ids"]["加薪筆記"], world["ids"]["主管筆記"]}
    for run in ("run_a", "run_b"):
        core.hints.expect(run, SITUATION, rest)
    (a,), (b,) = _hints(world, "run_a"), _hints(world, "run_b")
    assert a["quote"] == b["quote"]
    core.hints.choose(WS, b["id"], False)
    assert _hints(world, "run_a") == []
    assert [h["useful"] for h in _hints(world, "run_b")] == [False], "the person can still change this choice"
    core.hints.choose(WS, b["id"], True)
    assert [h["id"] for h in _hints(world, "run_a")] == [a["id"]]


@pytest.mark.parametrize("gone", ["delete", "withdraw", "wrong_concept"])
def test_a_hint_already_shown_goes_when_its_source_or_concept_is_refused(world, gone: str) -> None:
    core = world["core"]
    run_id, _metadata = _ask(world)
    first, second = _hints(world, run_id)
    core.hints.choose(WS, first["id"], False)
    if gone == "delete":
        core.library.delete(first["source_id"])
    elif gone == "withdraw":
        core.library.withdraw(first["source_id"], reason="test")
    else:
        _refuse_concept(core, first["source_id"], first["segment_id"])
    assert [h["id"] for h in _hints(world, run_id)] == [second["id"]]
    core.hints = hints.HintStore(persist=True)
    assert [h["id"] for h in _hints(world, run_id)] == [second["id"]], "after a start too"


def test_what_the_person_marked_not_useful_never_comes_back_until_they_change_it(world) -> None:
    core = world["core"]
    core.hints.expect("run_1", SITUATION, {world["ids"]["加薪筆記"], world["ids"]["主管筆記"]})
    (hint,) = _hints(world, "run_1")
    assert (hint["title"], hint["quote"]) == ("談判筆記", QUOTE)
    core.hints.choose(WS, hint["id"], False)
    assert set(_titles(world)) == {"加薪筆記", "主管筆記"}
    core.hints.choose(WS, hint["id"], True)
    core.hints.expect("run_2", SITUATION, {world["ids"]["加薪筆記"], world["ids"]["主管筆記"]})
    assert [h["title"] for h in _hints(world, "run_2")] == ["談判筆記"]


def _add(world, title: str, text: str) -> str:
    core = world["core"]
    collection = core.collections.create(WS, title)
    core.collections.add_file(collection["id"], WS, f"{title}.md", _feed(text.encode()))
    (row,) = core.collections.inventory(collection["id"], WS)["items"]
    assert _call(f"{world['base']}/v1/knowledge/{row['run_id']}/activate", {})[0] == 200
    assert core.assembler.hybrid_retriever.build(WS)["pending"] == 0
    return next(s["id"] for s in core.library.list_sources() if s["title"] == title)


@pytest.mark.parametrize("refuse", ["quote", "concept"])
@pytest.mark.parametrize("heading, left", [("", ["把三件事寫成一頁，帶進會議室。"]), ("# 開口\n\n", [])])
def test_a_refusal_takes_the_section_but_only_the_passage_in_a_source_of_one_section(
    world, refuse: str, heading: str, left: list[str]
) -> None:
    """The second source has another section, so there the unit is the section."""
    core, others = world["core"], set(world["ids"].values())
    more = "\n\n# 暖場\n\n見面先聊天氣，讓彼此都放鬆下來。" if heading else ""
    _add(world, "長筆記", f"{heading}先問清楚對方的標準是什麼。\n\n把三件事寫成一頁，帶進會議室。{more}\n")
    core.hints.expect("run_1", SITUATION, others)
    (first,) = _hints(world, "run_1")
    assert first["quote"] == "先問清楚對方的標準是什麼。"
    beside = next(
        c for c in core.assembler.hybrid_retriever.lexical.candidates(WS) if c.text == "把三件事寫成一頁，帶進會議室。"
    )
    shown_before = {**first, "id": "hint_beside", "segment_id": beside.object_id, "quote": beside.text}
    core.hints._append(WS, "run_0", hints=[shown_before])
    if refuse == "quote":
        core.hints.choose(WS, first["id"], False)
    else:
        _refuse_concept(core, first["source_id"], first["segment_id"])
    core.hints.expect("run_2", SITUATION, others)
    assert [h["quote"] for h in _hints(world, "run_2")] == left
    assert [h["quote"] for h in _hints(world, "run_0")] == left
    assert [h["quote"] for h in _hints(world, "run_1")] == ([first["quote"]] if refuse == "quote" else [])


def _refuse_concept(core: SaiCore, source_id: str, segment_id: str) -> None:
    core.growth.candidates.append(
        KnowledgeCandidate(
            kind=CandidateKind.CONCEPT,
            owner=core.growth.ref,
            title="先問標準",
            status=REJECTED_STATUS,
            payload={"canonical_name": "先問標準"},
            source_refs=[source_id],
            provenance={"origin": "SOURCE_GROUNDED", "support": f"{segment_id}: 先問對方的標準是什麼"},
        )
    )


def test_a_withdrawn_source_and_the_passage_of_a_rejected_concept_give_no_hint(world) -> None:
    core, ids = world["core"], world["ids"]
    core.library.withdraw(ids["加薪筆記"], reason="test")
    segment = next(
        c.object_id
        for c in core.assembler.hybrid_retriever.lexical.candidates(WS)
        if c.source_id == ids["談判筆記"] and "標準" in c.text
    )
    _refuse_concept(core, ids["談判筆記"], segment)
    assert _titles(world) == ["主管筆記"]


@pytest.mark.parametrize("weak", ["section", "sentence"])
def test_the_section_and_the_quoted_sentence_each_need_their_own_score(world, monkeypatch, weak: str) -> None:
    plain = Fake.rerank

    def one_weak(self: Fake, query: str, documents: list[str]) -> Reranked:
        found = plain(self, query, documents)
        ranked = "section" if any("\n" in d for d in documents) else "sentence"
        return Reranked([(i, s * (0.7 if ranked == weak else 1)) for i, s in found.scores], 0)

    monkeypatch.setattr(Fake, "rerank", one_weak)
    assert _titles(world) == []


def test_a_server_on_another_host_gets_nothing_for_hints(world) -> None:
    fake = world["core"].assembler.hybrid_retriever.embedder
    run_id, _metadata = _ask(world)
    fake.host = "retrieval.example"
    fake.sent.clear()
    assert _hints(world, run_id) == [] and fake.sent == []


@pytest.mark.parametrize(
    "question, passage, shared",
    [
        ("I need motivation for the presentation", "The education of the negotiation team", ""),
        ("What do I do after the first month?", "He left after the first meeting", "after the first"),
        ("Tell me whether they agree", "Ask whether the price holds", ""),
        ("I froze in the salary talk", "Prepare for the salary talk early.", "the salary talk"),
        ("我不知道怎麼開口", "很多人不知道怎麼拒絕", ""),
        ("他說「我再想想」就走了", "只會得到「我再想想」。", "我再想想"),
        ("先看 App 的留存", "留存低，先看 App 的首頁", "先看 App"),
        ("我睡了 5.5 小時，還是很睏", "每次只練 5 小時。", ""),
        ("我每天只睡 5.5 小時", "午睡限制在 1.5 小時。", ""),
        ("we have 3.5 million users", "They had 0.5 million users.", ""),
        ("營收 1,200 萬元", "成本是 3,200 萬元", ""),
        ("we have 1,000 users", "It failed at 9,000 users", ""),
        ("我睡了５．５ 小時", "只練 ５ 小時", ""),
        ("營收１，２００ 萬元", "成本是３，２００ 萬元", ""),
        ("我睡 5-6 小時", "只睡 6 小時", ""),
        ("我睡 5～6 小時", "只睡 6 小時", ""),
        ("我睡 5 到 6 小時", "只睡 6 小時", ""),
        ("I sleep 5 1/2 hours", "He sleeps 1/2 hours", ""),
        ("I wait .5 hours", "They wait 5 hours", ""),
        ("約 10:30 開會", "改到 9:30 開會", ""),
        ("期限是 2026/12/23 中午", "期限是 2025/12/23 中午", ""),
        ("版本 3.10 很慢", "版本 2.10 很慢", ""),
        ("我想休兩、三個月", "先休息，三個月就好", ""),
        ("拖了兩、三個月", "拖了兩、三個月", ""),
        ("我們拖了兩, 三個月了", "休息，三個月了", ""),
        ("我們拖了兩 三個月了", "我們拖了兩 年", ""),
        ("營收 1,200 萬元的預算", "成本 3,200 萬元的預算", ""),
        ("I slept twenty five years", "Only five years", ""),
        ("we have five hundred users", "only three hundred users", ""),
        ("You should rest", "He should go", ""),
        ("we lost the big client", "They lost the big client too", "lost the big client"),
    ],
)
def test_shared_wording_is_whole_words_that_both_say(question: str, passage: str, shared: str) -> None:
    assert hints._shared(question, passage) == shared


def test_the_reason_names_only_wording_that_the_question_and_the_passage_both_have(world) -> None:
    said = "談薪水時，先問對方的標準是什麼"
    found = _hints(world, _ask(world, said)[0])
    named = [h["shared"] for h in found if h["shared"]]
    assert named == ["先問對方的標準是什麼"]
    assert all(h["shared"] in said and h["shared"] in f"{h['heading']}\n{h['quote']}" for h in found)


def test_the_reason_never_joins_the_words_on_both_sides_of_the_name(world) -> None:
    mine = _add(world, "請託筆記", "# 請託\n\n請幫我把今年做成的三件事寫清楚再帶進會議室。\n")
    said = "談薪水時，請Sai幫我把今年做成的三件事寫清楚再帶進會議室"
    others = {s["id"] for s in world["core"].library.list_sources()} - {mine}
    (hint,) = hints.find(world["core"], said, others)
    assert hint["title"] == "請託筆記" and hint["shared"] in said


def test_a_source_the_second_layer_already_shows_is_not_a_hint(world, monkeypatch) -> None:
    named = {"ran": True, "none": False, "related": [{"cite_id": "S1", "source_id": world["ids"]["談判筆記"]}]}
    monkeypatch.setattr(librarian, "judge", lambda *_a, **_k: named)
    run_id, metadata = _ask(world)
    assert metadata["relate"]["related"]
    assert {h["title"] for h in _hints(world, run_id)} == {"加薪筆記", "主管筆記"}


def test_hints_are_read_only_by_sais_own_screen_and_its_own_workspace(world) -> None:
    run_id, _metadata = _ask(world)
    assert _hints(world, run_id)
    request = urllib.request.Request(
        f"{world['base']}/v1/runs/{run_id}/hints", headers={"Origin": "https://elsewhere.example"}
    )
    with pytest.raises(urllib.error.HTTPError) as refused:
        urllib.request.urlopen(request, timeout=10)
    assert refused.value.code == 403
    path = world["core"].hints._file()
    row = {
        **json.loads(path.read_text("utf-8").splitlines()[0]),
        "workspace_id": "workspace.other",
        "run_id": "run_other",
    }
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    assert hints.HintStore(persist=True).for_run(world["core"], "run_other") == []


def test_a_hint_is_never_growth_material_or_a_citation(world) -> None:
    run_id, metadata = _ask(world)
    before = json.dumps(world["core"].get_thread(world["core"].list_threads()[0]["id"]), ensure_ascii=False)
    quotes = [h["quote"] for h in _hints(world, run_id)]
    after = json.dumps(world["core"].get_thread(world["core"].list_threads()[0]["id"]), ensure_ascii=False)
    assert before == after and quotes and metadata["citations"] == []


def test_stored_rows_carry_version_and_workspace_and_a_bad_row_is_counted(world) -> None:
    run_id, _metadata = _ask(world)
    hint = _hints(world, run_id)[0]
    world["core"].hints.choose(WS, hint["id"], True)
    path = world["core"].hints._file()
    rows = [json.loads(line) for line in path.read_text("utf-8").splitlines()]
    assert all(
        r["v"] == 1 and r["workspace_id"] == WS and datetime.fromisoformat(r["at"]).tzinfo == timezone.utc for r in rows
    )
    other = Path(path.parent / "other")
    other.mkdir()
    shutil.copy(path, other / "hints.jsonl")
    with (other / "hints.jsonl").open("a", encoding="utf-8") as f:
        f.write('not json\n{"v": 1, "run_id": "r"}\n')
    store = hints.HintStore(persist=True, persist_dir=other)
    assert store._load_stats["skipped_lines"] == 2
    assert store.for_run(world["core"], run_id)[0]["useful"] is True


def test_an_answer_saved_with_the_old_discovery_field_still_opens(world) -> None:
    core = world["core"]
    thread = core.conversations.create_thread(workspace_id=WS, title="舊對話")
    core.conversations.append_message(
        thread_id=thread.id,
        role=MessageRole.ASSISTANT.value,
        content="舊回答",
        workspace_id=WS,
        run_id="run_old",
        metadata={"status": "ok", "discovery": [{"source_id": "s", "title": "舊提示"}]},
    )
    assert core.list_thread_messages(thread.id)[0]["content"] == "舊回答"
    assert _hints(world, "run_old") == []


@pytest.mark.parametrize(
    "text, kept",
    [
        ("- [ ] **先問**對方的標準是什麼，再說。", ["先問對方的標準是什麼，再說。"]),
        ("![圖：一張很長很長的說明文字](img/a.png)", []),
        ("| 欄位一的名稱很長 | 欄位二的名稱很長 |", []),
        ("一頁總覽", []),
        (
            "範例金鑰是 sk-abcdefghijklmnopqrstuvwxyz123456 請保管好。把金鑰放在密碼管理員裡面。",
            ["把金鑰放在密碼管理員裡面。"],
        ),
    ],
)
def test_only_a_readable_sentence_is_a_quote(text: str, kept: list[str]) -> None:
    assert list(hints._sentences(text)) == kept
