"""SAI-735. Personal Context items are chosen by what they mean, through the retrieval service on this computer and only
under the person's grant (ADR-139). Without it words decide, and a limit on the body still comes. The service is a fake."""

from __future__ import annotations

import json
import random
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from sai.models.embedding import Embedded, EmbeddingError, OpenAICompatibleEmbedding
from sai.runtime import hybrid_retriever
from sai.runtime.hybrid_retriever import _PARTS_OF_LIFE, HybridRetriever
from sai.runtime.knowledge_retriever import KnowledgeRetriever
from sai.runtime.personal_context import (
    BODY_LIMIT_SCORE,
    DEFAULT_CHAR_BUDGET,
    DEFAULT_SELECTION_LIMIT,
    PersonalContextItem,
    PersonalContextStore,
    items_to_rank,
    select_relevant_context,
)
from sai.runtime.schema import SaiRequest
from sai.runtime.session import ConversationSession
from tests.test_sai_660_page_subject import _core

pytestmark = pytest.mark.quick

WORKSPACE = "workspace.local-default"
DINNER = "晚餐想煮點什麼，給我三道菜"
PEANUTS = "對花生過敏"
#: Axis 0 is what a person takes in, axis 1 using the body, axis 11 the shop.
AXIS = {"晚餐": 0, "花生": 0, "搬": 1, "膝蓋": 1, "手腕": 1, "店": 11, "生意": 11}


class Service:
    name, embedding_model, rerank_model, dim, host = "fake", "fake-embed", "fake-rerank", 12, "127.0.0.1"

    def __init__(self, host: str = "127.0.0.1", error: Exception | None = None, seconds: float = 0) -> None:
        self.host, self.error, self.seconds = host, error, seconds
        self.sent: list[str] = []
        self.fingerprint = "one"

    def embed(self, texts: list[str]) -> Embedded:
        self.sent += texts
        time.sleep(self.seconds)
        if self.error:
            raise self.error
        return Embedded([self._vector(t) for t in texts], len(texts), self.fingerprint)

    def _vector(self, text: str) -> list[float]:
        vector = [0.0] * self.dim
        if text in _PARTS_OF_LIFE:
            vector[_PARTS_OF_LIFE.index(text)] = 1.0
        # The question asked for facts stays away from the two parts of life, as the real model keeps them apart.
        elif text.startswith("Instruct") and "店" not in text and "生意" not in text:
            return vector
        else:
            for word, axis in AXIS.items():
                vector[axis] = 1.0 if word in text else vector[axis]
        return vector


def _store(*rows: tuple[str, str]) -> PersonalContextStore:
    store = PersonalContextStore(persist=False)
    for category, content in rows:
        store.create(category=category, title=content[:4], content=content, workspace_id=WORKSPACE)
    return store


def _retriever(service: Service | OpenAICompatibleEmbedding, permit=lambda _tokens: None) -> HybridRetriever:
    return HybridRetriever(KnowledgeRetriever(), embedder=service, index_root=Path("unused"), permit=permit)


def _chosen(
    store: PersonalContextStore, question: str, retriever: HybridRetriever | None = None
) -> list[PersonalContextItem]:
    items = store.list_active(workspace_id=WORKSPACE)
    if retriever is None:
        return select_relevant_context(items, request_text=question)
    bearing = retriever.bearing(question, items_to_rank(items))
    return select_relevant_context(items, request_text=question, bearing=bearing)


def _texts(items: list[PersonalContextItem]) -> list[str]:
    return [i.content for i in items]


SHELF = (("CONSTRAINT", PEANUTS), ("CONSTRAINT", "膝蓋受過傷"), ("GOAL", "把店的生意做穩"))


def test_the_allergy_comes_with_dinner_and_the_injury_and_the_shop_do_not() -> None:
    service = Service()
    assert _texts(_chosen(_store(*SHELF), DINNER, _retriever(service))) == [PEANUTS]
    assert any(PEANUTS in sent for sent in service.sent)


def test_the_injury_comes_with_lifting_and_a_question_about_neither_brings_no_limit() -> None:
    retriever = _retriever(Service())
    assert _texts(_chosen(_store(*SHELF), "這箱書我自己搬可以嗎", retriever)) == ["膝蓋受過傷"]
    assert _texts(_chosen(_store(*SHELF), "店面的燈要換哪一種", retriever)) == ["把店的生意做穩"]


def test_the_chat_prompt_holds_the_limit_and_the_service_got_no_guess(tmp_path) -> None:
    core = _core(tmp_path, {"source.a": ("Notes", "Water the plants.")})
    store = core.assembler.personal_context
    assert store is not None
    workspace = core.assembler.workspace_id
    store.create(category="CONSTRAINT", title="飲食", content=PEANUTS, workspace_id=workspace)
    store.create(category="CONSTRAINT", title="身體", content="膝蓋受過傷", workspace_id=workspace)
    guess = store.create(
        category="CONSTRAINT", title="猜測", content="晚餐不能吃花生糖", workspace_id=workspace, origin="INFERRED"
    )
    service = Service()
    retriever = _retriever(service)
    retriever.index_root = tmp_path / "index"
    core.assembler.hybrid_retriever = retriever
    prompt = str(core.assembler.assemble(SaiRequest(input=DINNER), ConversationSession()))
    assert PEANUTS in prompt
    assert "膝蓋受過傷" not in prompt, "by words every limit comes, so the choice by meaning did not reach the prompt"
    assert guess.content not in prompt
    assert any(PEANUTS in sent for sent in service.sent)
    assert not any(guess.content in sent for sent in service.sent)


@pytest.mark.parametrize(
    ("host", "permit"),
    [("127.0.0.1", lambda _t: "no_grant"), ("retrieval.sai.example", lambda _t: None), ("10.0.0.5", lambda _t: None)],
)
def test_without_a_grant_or_on_another_host_nothing_is_sent_and_the_allergy_still_comes(host, permit) -> None:
    service = Service(host)
    assert PEANUTS in _texts(_chosen(_store(*SHELF), DINNER, _retriever(service, permit)))
    assert service.sent == []


def test_a_revoke_stops_the_next_request() -> None:
    service, answers = Service(), iter([None, None, "no_grant"])
    retriever = _retriever(service, lambda _t: next(answers, "no_grant"))
    # The check before the call and the first request pass; the question itself is not sent.
    assert retriever.bearing(DINNER, items_to_rank(_store(*SHELF).list_active(workspace_id=WORKSPACE))) is None
    assert service.sent and not any(DINNER in sent for sent in service.sent)


@pytest.mark.parametrize("error", [EmbeddingError("down"), OSError("refused")])
def test_a_service_that_is_down_is_left_alone_for_a_minute_and_words_decide(error) -> None:
    service = Service(error=error)
    retriever = _retriever(service)
    assert PEANUTS in _texts(_chosen(_store(*SHELF), DINNER, retriever))
    asked = len(service.sent)
    assert PEANUTS in _texts(_chosen(_store(*SHELF), DINNER, retriever))
    assert len(service.sent) == asked


def test_a_slow_service_holds_a_turn_no_longer_than_the_limit(monkeypatch) -> None:
    monkeypatch.setattr(hybrid_retriever, "BEARING_SECONDS", 0.05)
    started = time.monotonic()
    assert PEANUTS in _texts(_chosen(_store(*SHELF), DINNER, _retriever(Service(seconds=1))))
    assert time.monotonic() - started < 0.8


def test_an_item_is_sent_once_until_the_model_files_change() -> None:
    service = Service()
    retriever, store = _retriever(service), _store(*SHELF)
    _chosen(store, DINNER, retriever)
    _chosen(store, "午餐呢", retriever)
    assert sum(PEANUTS in sent for sent in service.sent) == 1
    service.fingerprint = "two"
    _chosen(store, DINNER, retriever)  # learns that the files changed; words decide this turn
    assert _texts(_chosen(store, DINNER, retriever)) == [PEANUTS]
    assert sum(PEANUTS in sent for sent in service.sent) == 2


def test_by_words_a_shared_function_word_brings_nothing() -> None:
    store = _store(("INTEREST", "Podcasts on the history of design"), ("GOAL", "我們的店要開第二家"))
    assert _chosen(store, "What is the capital of France?") == []
    assert _chosen(store, "我們的宇宙多大？") == []
    assert _texts(_chosen(store, "design history")) == ["Podcasts on the history of design"]


def test_the_language_place_goes_to_the_item_that_fits_and_not_to_the_one_that_names_the_language() -> None:
    store = _store(("LANGUAGE", "信件草稿用英文寫"), ("LANGUAGE", "回答一律用繁體中文"))
    drafts, answers = store.list_active(workspace_id=WORKSPACE)
    drafts.updated_at, answers.updated_at = "2026-12-01T00:00:00Z", "2026-12-02T00:00:00Z"
    assert _chosen(store, "幫我寫一封信件草稿")[0].content == "信件草稿用英文寫"
    assert _chosen(store, "How do I say this in 英文?")[0].content == "回答一律用繁體中文"


def test_eight_items_and_1200_characters_hold_with_many_limits() -> None:
    store = _store(*(("CONSTRAINT", f"對第{n}種花生過敏" + "，" * 200) for n in range(12)))
    chosen = _chosen(store, DINNER, _retriever(Service()))
    assert 0 < len(chosen) <= DEFAULT_SELECTION_LIMIT
    assert sum(len(i.title) + len(i.content) for i in chosen) <= DEFAULT_CHAR_BUDGET


def test_a_limit_with_no_health_word_and_an_allergy_filed_as_profile_come_by_meaning() -> None:
    retriever = _retriever(Service())
    shelf = (("CONSTRAINT", "手腕一轉就痛"), ("PROFILE", PEANUTS), ("CONSTRAINT", "店休那天不回訊息"))
    assert _texts(_chosen(_store(*shelf), "這箱書我自己搬可以嗎", retriever)) == ["手腕一轉就痛"]
    assert _texts(_chosen(_store(*shelf), DINNER, retriever)) == [PEANUTS]


@pytest.mark.parametrize(
    "limit", ["不能吃蛋", "不可以再喝酒", "不能提行李", "手肘動過刀", "Can’t eat eggs", "cannot lift boxes"]
)
def test_by_words_the_general_forms_of_a_limit_come_with_every_question(limit) -> None:
    assert _texts(_chosen(_store(("CONSTRAINT", limit)), "鐵達尼號哪一年沉沒")) == [limit]


@pytest.mark.parametrize(
    "other", ["用藥妝店的牌子就好", "不想接用藥品牌的案子", "不能提到前男友", "不能提前公布", "不能搬家"]
)
def test_by_words_what_only_looks_like_a_limit_on_the_body_stays_out(other) -> None:
    assert _chosen(_store(("CONSTRAINT", other)), "鐵達尼號哪一年沉沒") == []


def _aged(*rows: tuple[str, str]) -> PersonalContextStore:
    """The rows from oldest to newest."""
    store = _store(*rows)
    for n, item in enumerate(store.list_active(workspace_id=WORKSPACE)):
        item.updated_at = f"2026-12-01T00:{n:02d}:00Z"
    return store


@pytest.mark.parametrize("length", [0, 400])
def test_by_words_many_limits_leave_the_item_that_fits_the_question_whole(length) -> None:
    project = "母親節花束的預購頁面，月底上線。" * 30
    limits = [("CONSTRAINT", f"第{n}節骨折" + "，" * length) for n in range(10)]
    chosen = _texts(_chosen(_aged(("PROJECT", project), *limits), "母親節花束的預購頁面要寫什麼？"))
    assert chosen[0] == project
    assert len(chosen) == DEFAULT_SELECTION_LIMIT


def test_by_words_the_oldest_allergy_outlives_newer_injuries_and_long_items() -> None:
    injuries = [("CONSTRAINT", f"第{n}節骨折") for n in range(10)]
    long_note, long_wish = ("PROJECT", "晚餐食譜書" + "，" * 2000), ("LANGUAGE", "用繁體中文" + "，" * 2000)
    store = _aged(("CONSTRAINT", PEANUTS), *injuries, long_note, long_wish)
    store.create(
        category="CONSTRAINT",
        title="先問",
        content="先問我" + "，" * 2000,
        workspace_id=WORKSPACE,
        metadata={"global_priority": True},
    )
    chosen = _chosen(store, DINNER)
    assert PEANUTS in _texts(chosen)
    assert sum(len(i.title) + len(i.content) for i in chosen) <= DEFAULT_CHAR_BUDGET


KNEE_AND_MARATHON = "膝蓋會痛，這週半馬的練習要怎麼排？"
#: Clauses that a cut limit must still hold, and clauses that say nothing about one.
NAMING = (
    "對蝦子過敏",
    "I can't eat peanuts",
    "去年骨折",
    "對 penicillin過敏",
    "Allergic to eggs, milk, wheat, soy and kiwi",
)
TURNS = (
    "但是現在已經好了",
    "but I must never kneel or lift more than 10 kg",
    "醫生說不能再做劇烈的動作",
    "尤其是花生跟腰果",
)
FILLERS = (
    "那段時間家裡的人輪流陪著去了好幾趟醫院",
    "the clinic near the old station kept all of the papers from that year",
    "每次回診都要先在櫃台等上大約半個小時",
    "the whole visit took about 2.5 hours on a rainy day in the spring",
)


def _random_limit(pick: random.Random, named: bool) -> tuple[str, list[str]]:
    needed = pick.sample(NAMING, pick.randint(1, 2)) + pick.sample(TURNS, pick.randint(0, 1))
    clauses = pick.choices(FILLERS, k=pick.randint(0, 12))
    for clause in needed:
        clauses.insert(pick.randint(0, len(clauses)), clause)
    text = "".join(clause + pick.choice(["，", "。", "；", ", ", ". ", "; ", "\n"]) for clause in clauses)
    return ("膝蓋受過傷，" if named else "") + text, needed + (["膝蓋受過傷"] if named else [])


@pytest.mark.parametrize("seed", range(150))
def test_any_limit_that_is_sent_keeps_its_meaning_whatever_the_budget(seed) -> None:
    pick = random.Random(seed)
    store, needed, named = PersonalContextStore(persist=False), {}, set()
    for n in range(pick.randint(1, 12)):
        kind = pick.choice(["named", "unnamed", "unnamed", "other"])
        text, must = _random_limit(pick, kind == "named")
        if kind == "other":
            text, must = (
                pick.choice(["半馬，", "今年的計畫，"]) + "，".join(pick.choices(FILLERS, k=pick.randint(1, 30))),
                [],
            )
        item = store.create(category="GOAL" if kind == "other" else "CONSTRAINT", title=f"T{n}", content=text)
        needed[item.id] = must
        named |= {item.id} if kind == "named" else set()
    items = store.list_active(workspace_id=WORKSPACE)
    whole = {i.id: i.content for i in items}
    budget = pick.choice([0, 5, 40, 150, 400, 800, DEFAULT_CHAR_BUDGET, pick.randint(0, 3000)])

    def choose(among: list[PersonalContextItem]) -> list[PersonalContextItem]:
        return select_relevant_context(among, request_text=KNEE_AND_MARATHON, char_budget=budget)

    chosen = choose(items)
    assert len(chosen) <= DEFAULT_SELECTION_LIMIT
    assert sum(len(i.title) + len(i.content) for i in chosen) <= budget
    for item in chosen:
        assert all(clause in item.content for clause in needed[item.id])
        if item.content != whole[item.id]:
            kept = item.content.removesuffix("[truncated]")
            assert kept != item.content and whole[item.id].startswith(kept)
            assert kept == "" or re.search(r"[。；，,.;\n]$", kept)
    got = {i.id for i in chosen}
    unnamed = {i for i, must in needed.items() if must} - named
    if got & unnamed and named - got:
        alone = {i.id for i in choose([i for i in items if i.id not in unnamed])}
        assert not (named - got) & alone, (
            "a limit that the question names was out to make room for one it does not name"
        )


@pytest.mark.parametrize(
    ("question", "text"),
    [
        (
            "What should I cook for dinner tonight?",
            (
                "I had stomach trouble for years and after a round of tests in the spring my doctor told me I am allergic to "
                "peanuts and shellfish."
            ),
        ),
        (
            "What should I cook for dinner tonight?",
            "Allergic to eggs, milk, wheat, soy, sesame, kiwi, mango, celery, mustard, peanuts and shellfish.",
        ),
        (
            "What should I cook for dinner tonight?",
            "My childhood allergy to eggs is gone and I can eat them again, but I can't eat peanuts, they close my throat.",
        ),
        (
            DINNER,
            (
                "I had knee surgery in 2019 and the doctor says that I can run and jump again, but I must never kneel or lift "
                "more than 10 kg."
            ),
        ),
        (
            DINNER,
            (
                "對 penicillin過敏，發作時全身起疹子而且呼吸困難，曾經送過急診兩次，之後每次看醫生都要先主動說明這件事情，家人也都知道，"
                "包括牙醫和藥局"
            ),
        ),
        (
            DINNER,
            (
                "小時候常跑醫院，長大後體質好很多，每年都固定做健康檢查，去年秋天做了一次完整的過敏原檢測，醫生說報告裡最要小心的是花生和"
                "帶殼海鮮，吃到會休克。"
            ),
        ),
    ],
)
def test_a_limit_is_whole_while_there_is_room_and_whole_or_out_when_its_end_matters(question, text) -> None:
    shelf = [("CONSTRAINT", text), ("PROJECT", "網站改版"), ("CONSTRAINT", "膝蓋受過傷")]
    assert text in _texts(_chosen(_aged(*shelf), question))
    newer = [("CONSTRAINT", f"對第{n}種海鮮過敏。" + FILLERS[0] * 6) for n in range(11)]
    crowded = _texts(_chosen(_aged(shelf[0], *newer[:7]), question))
    assert len(crowded) >= 7
    assert all(t == text or t.startswith("對第") for t in crowded)


@pytest.mark.parametrize("allergies", [6, 7, 8, 10])
def test_the_injury_that_the_question_names_comes_before_allergies_it_does_not_name(allergies) -> None:
    others = [
        ("CONSTRAINT", f"對{food}過敏")
        for food in ("花生", "蝦", "蛋", "牛奶", "芒果", "塵蟎", "花粉", "貓毛", "藥", "蜂蜜")
    ]
    shelf = [
        ("CONSTRAINT", "膝蓋韌帶受過傷，不能跑步"),
        ("GOAL", "十二月跑完半馬，每週練習跑步三次"),
        *others[:allergies],
    ]
    chosen = _texts(_chosen(_aged(*shelf), "膝蓋會痛，這週半馬的練習跑步要怎麼排？"))
    assert chosen[:2] == [shelf[1][1], shelf[0][1]]
    assert len(chosen) == min(DEFAULT_SELECTION_LIMIT, 2 + allergies)


def test_with_the_service_long_limits_give_way_from_the_least_important_one() -> None:
    end = "，平常外食都會先跟店家問清楚用的是哪一種油和醬料" * 7 + "，吃到花生會休克"
    store = _store(*(("CONSTRAINT", f"對第{n}種堅果過敏{end}") for n in range(8)))
    items = store.list_active(workspace_id=WORKSPACE)
    bearing = {item.id: BODY_LIMIT_SCORE + 0.9 - n / 100 for n, item in enumerate(items)}
    chosen = select_relevant_context(items, request_text=DINNER, bearing=bearing)
    assert _texts(chosen) == _texts(items)[: len(chosen)]
    assert len(chosen) == DEFAULT_CHAR_BUDGET // (len(items[0].title) + len(items[0].content))


@pytest.mark.parametrize(
    "text",
    [
        "過敏：\n- 在便利商店常常買得到的那種花生麵包\n- 帶殼的海鮮跟用它們熬煮出來的湯頭",
        "Allergic to St. John's wort in every form that the shop sells",
        "Allergic to nuts, e.g. the roasted peanuts that they serve on planes",
        "Allergic to eggs. Peanuts.",
    ],
)
def test_a_cut_never_falls_before_what_the_person_is_allergic_to(text) -> None:
    filler = "。那段時間家裡的人輪流陪著去了好幾趟醫院" * 100
    item = _store(("CONSTRAINT", text + filler)).list_active(workspace_id=WORKSPACE)
    (chosen,) = select_relevant_context(item, request_text=DINNER)
    assert chosen.content.startswith(text)
    assert chosen.content.endswith("。[truncated]")
    for budget in range(len(text) + 20):
        got = select_relevant_context(item, request_text=DINNER, char_budget=budget)
        assert all(text in i.content for i in got)


def test_a_limit_known_by_its_title_or_its_meaning_only_is_whole_or_out() -> None:
    store = PersonalContextStore(persist=False)
    store.create(category="CONSTRAINT", title="過敏", content="花生。" + FILLERS[0] + "。蝦子")
    store.create(category="CONSTRAINT", title="身體", content="手腕一轉就痛。" + FILLERS[0] + "。左手比較嚴重")
    items = store.list_active(workspace_id=WORKSPACE)
    bearing = {i.id: BODY_LIMIT_SCORE + 0.5 for i in items}
    whole = set(_texts(items))
    for budget in range(80):
        chosen = select_relevant_context(items, request_text=DINNER, bearing=bearing, char_budget=budget)
        assert set(_texts(chosen)) <= whole


def test_a_long_question_is_sent_short_with_both_ends() -> None:
    service = Service()
    question = "晚餐想煮什麼" + "，" * 10_000 + "給我三道菜"
    assert _texts(_chosen(_store(*SHELF), question, _retriever(service))) == [PEANUTS]
    asked = [t for t in service.sent if "晚餐想煮什麼" in t]
    assert asked and all("給我三道菜" in t and len(t) < 1500 for t in asked)


class QuietServer(ThreadingHTTPServer):
    def handle_error(self, request, client_address) -> None:
        """A client that hangs up is no error here."""


@pytest.fixture
def serve():
    """Starts loopback servers. Each gives its base URL and the bodies it got."""
    servers = []

    def start(status: int = 200, body: bytes | None = None) -> tuple[str, list[str]]:
        got: list[str] = []

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"  # a server that closes first gives some clients a reset on Windows

            def log_message(self, *_args) -> None:
                pass

            def do_POST(self) -> None:
                request = self.rfile.read(int(self.headers["content-length"])).decode()
                got.append(request)
                sent = json.loads(request)
                answer = {
                    "detail": sent,
                    "data": [{"index": n, "embedding": [0.1] * 12} for n in range(len(sent.get("input", [])))],
                    "results": [{"index": 0, "relevance_score": 0.5}],
                }
                out = body or json.dumps(answer, ensure_ascii=False).encode()
                self.send_response(status)
                self.send_header("content-length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

        server = QuietServer(("127.0.0.1", 0), Handler)
        servers.append(server)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return f"http://127.0.0.1:{server.server_address[1]}", got

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def _client(url: str) -> OpenAICompatibleEmbedding:
    return OpenAICompatibleEmbedding(
        name="local",
        base_url=f"{url}/v1",
        api_key="local",
        embedding_model="embed",
        dim=12,
        rerank_model="rerank",
        rerank_url=f"{url}/v1/reranks",
    )


@pytest.mark.parametrize("variable", ["HTTP_PROXY", "ALL_PROXY"])
def test_a_proxy_gets_nothing_that_goes_to_this_computer(serve, monkeypatch, variable) -> None:
    for name in ("HTTP_PROXY", "ALL_PROXY", "NO_PROXY"):
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)
    (service, got), (proxy, leaked) = serve(), serve()
    monkeypatch.setenv(variable, proxy)
    for url in (service, service.replace("127.0.0.1", "localhost")):
        got.clear()
        client = _client(url)
        client.embed([PEANUTS])
        client.rerank(DINNER, [PEANUTS])
        assert sum(PEANUTS in body for body in got) == 2
    assert leaked == []
    _client("http://retrieval.sai.example").embed(["a passage"])
    assert len(leaked) == 1, "another host keeps the proxy settings"


@pytest.mark.parametrize("body", [b"[]", b"null", b'"text"', b'{"usage": "none"}', b'{"usage": {"total_tokens": []}}'])
def test_an_answer_of_the_wrong_shape_lets_words_decide_and_rests_the_service(serve, body) -> None:
    url, got = serve(body=body)
    retriever = _retriever(_client(url))
    for _ in range(2):
        assert PEANUTS in _texts(_chosen(_store(*SHELF), DINNER, retriever))
    assert len(got) == 1


def test_the_log_names_the_error_and_holds_no_item(serve, caplog) -> None:
    url, got = serve(status=422)
    assert PEANUTS in _texts(_chosen(_store(*SHELF), DINNER, _retriever(_client(url))))
    assert any(PEANUTS in body for body in got)
    assert "personal context is chosen by words" in caplog.text
    assert PEANUTS not in caplog.text
