"""What the model is shown of each source: sized by its context window, picked by section."""

import json
from types import SimpleNamespace

import pytest

from sai.knowledge.library import Library
from sai.models.schema import ModelResponse
from sai.runtime import essence

QUESTION = "這三篇對定價有什麼共同的邏輯與分歧？"
FILLER = "今天談的是天氣、行程和午餐，大家都很開心。"


class _Router:
    """The answering provider reports `window` tokens per model, or nothing when window is None."""

    def __init__(self, window=None, replies=(), chain=("m1",)) -> None:
        engine = SimpleNamespace(model=chain[0])
        if window is not None:
            engine.context_window = (lambda model: window.get(model)) if isinstance(window, dict) else (lambda model: window)
        self.providers = {"alpha": engine}
        self.chain = list(chain)
        self.replies = list(replies)
        self.requests = []

    def active_answer_route(self, **_kwargs):
        return {"provider": "alpha", "model": self.chain[0]}

    def model_chain(self, _provider, _capability=None):
        return self.chain

    def generate_request(self, request, **_kwargs):
        self.requests.append(request)
        text = self.replies.pop(0) if self.replies else json.dumps(
            {"logic": [{"text": "一句。", "source_ids": ["s0"]}], "stances": []})
        return ModelResponse(text=text, provider="alpha", model="m1", status="ok")


def shown_rows(request):
    return [json.loads(line) for line in request.prompt.splitlines() if line.startswith("{")]


def book(chapter: str) -> str:
    """A long text whose one chapter on the subject sits near the end."""
    plain = "\n\n".join(f"## 第 {i} 章\n\n{FILLER * 20}" for i in range(60))
    return f"{plain}\n\n{chapter}\n\n## 附錄\n\n{FILLER * 20}"


def three(text: str):
    return [{"id": f"s{i}", "title": str(i), "text": text} for i in range(3)]


def test_a_large_window_gets_a_digest_whole():
    digest = "\n\n".join(f"第 {i} 點：{FILLER * 4}" for i in range(110))
    assert 9_000 < len(digest) < 12_000
    router = _Router(272_000)
    essence.synthesize(router, three(digest), QUESTION)
    assert [row["text"] for row in shown_rows(router.requests[0])] == [digest] * 3


def test_a_heading_the_html_reader_made_up_picks_no_section():
    made_up = "\n\n".join(f"## 網頁互動內容 {i}：測驗\n\n{FILLER * 20}" for i in range(30))
    text, shown = essence.select_passage(f"{made_up}\n\n## 附錄\n\n內容要先回答讀者。", "這些書對內容有什麼看法？", 1200)
    assert shown == "parts" and "內容要先回答讀者。" in text
    assert essence.select_passage(made_up, "這些書對測驗有什麼看法？", 1200)[1] == "opening"


@pytest.mark.parametrize("window, chain", [
    (None, ("m1",)), (32_000, ("m1",)), ({"m1": 272_000}, ("m1", "m2")), ({"m1": 272_000, "m2": 32_000}, ("m1", "m2")),
])
def test_a_small_or_unknown_window_keeps_the_small_size(window, chain):
    router = _Router(window, chain=chain)
    essence.synthesize(router, three(book("## 定價\n\n先算成本再定價。")), QUESTION)
    assert all(0 < len(row["text"]) <= 600 for row in shown_rows(router.requests[0]))


@pytest.mark.parametrize("window", [128_000, 272_000, 1_000_000])
@pytest.mark.parametrize("count", [1, 3, 8])
def test_one_call_stays_under_the_ceiling(window, count):
    router = _Router(window)
    sources = [{"id": f"s{i}", "title": "t", "text": book("## 定價\n\n先算成本。") * 3} for i in range(count)]
    essence.synthesize(router, sources, QUESTION)
    sizes = [len(row["text"]) for row in shown_rows(router.requests[0])]
    assert max(sizes) <= essence.SOURCE_CHARS
    assert sum(sizes) <= min(essence.CALL_CHARS, window // 5)


@pytest.mark.parametrize("truncated", [True, False])
@pytest.mark.parametrize("count", [1, 2, 3, 4, 8])
def test_a_large_window_adds_no_call_when_every_answer_fails(count, truncated):
    def spent(window):
        router = _Router(window)
        router.generate_request = lambda request, **_kwargs: (router.requests.append(request), ModelResponse(
            text="" if truncated else "not json", provider="alpha", model="m1", status="ok", truncated=truncated))[1]
        sources = [{"id": f"s{i}", "title": "t", "text": book("## 定價\n\n先算成本。")} for i in range(count)]
        assert essence.synthesize(router, sources, QUESTION)["error"] == "no_logic"
        return len(router.requests)

    assert spent(272_000) == spent(None) <= essence.ESSENCE_MAX_CALLS


@pytest.mark.parametrize("window", [None, 272_000])
def test_the_matching_section_comes_with_its_heading(window):
    """The heading holds the subject word; the paragraph under it does not."""
    router = _Router(window)
    essence.synthesize(router, three(book("## 定價\n\n先算每一單的成本，再看顧客願意付多少。")), QUESTION)
    for row in shown_rows(router.requests[0]):
        assert "## 定價\n\n先算每一單的成本，再看顧客願意付多少。" in row["text"]
        assert row["shown"] == "parts"


def test_the_words_that_ask_for_a_comparison_do_not_pick_a_section():
    decoy = "## 共同的邏輯與分歧\n\n這三篇的共同邏輯有什麼分歧，分歧又有什麼共同邏輯。"
    text, shown = essence.select_passage(book(decoy), QUESTION, 600)
    assert shown == "opening"
    assert "共同邏輯" not in text
    assert essence.subject_tokens("What do these three sources share about pricing?") == {"pricing"}


def test_the_model_is_told_when_no_section_matches():
    router = _Router(272_000)
    essence.synthesize(router, [*three(book("## 定價\n\n先算成本。"))[:2], {"id": "s2", "title": "2", "text": book("## 花園\n\n澆水。")}], QUESTION)
    assert [row["shown"] for row in shown_rows(router.requests[0])] == ["parts", "parts", "opening"]
    assert "opening (no section shares" in router.requests[0].system


@pytest.mark.parametrize("limit", [280, 600, 16_000])
@pytest.mark.parametrize("question, word", [
    ("文章怎麼寫？", "文章"), ("怎麼經營關係？", "關係"), ("關係怎麼維持？", "關係"), ("人生的目的是什麼？", "目的"),
    ("團隊有分歧怎麼辦？", "分歧"), ("收入來源有哪些？", "來源"), ("這三篇對錢有什麼看法？", "錢"), ("愛是什麼？", "愛"),
    ("人該擁有什麼？", "擁有"), ("溝通與立場怎麼兼顧？", "立場"), ("C 怎麼學？", "C"),
    ("談判時怎麼找到共同點？", "共同點"), ("共同立場怎麼建立？", "立場"), ("怎麼看書？", "看書"), ("持有什麼比較好？", "持有"),
    ("What do these three books say about logic?", "logic"),
])
def test_a_subject_word_is_never_dropped(question, word, limit):
    text, shown = essence.select_passage(book(f"## 附記\n\n這裡只提到 {word} 一次。"), question, limit)
    assert (word in text, shown) == (True, "parts")


def test_every_subject_word_is_shown_when_one_section_repeats_the_other():
    text, _shown = essence.select_passage(book("## 甲\n\n" + "維持。" * 80 + "\n\n## 乙\n\n關係要花時間。"), "關係怎麼維持？", 600)
    assert "維持" in text and "關係要花時間" in text


@pytest.mark.parametrize("size", [280, 600, 1500])
def test_a_long_paragraph_is_cut_at_sentence_ends(size):
    sentence = "如果成本還沒算清楚，定價越高的東西就越難賣。"
    for _heading, body in essence._sections("甲" * 7 + "。" + sentence * 200, size):
        assert body.endswith("。") and body.removeprefix("甲" * 7 + "。").startswith("如果")


SEGMENTS = [
    {"id": "segment.0001", "heading": "定價原則", "text": "先算成本，再看顧客。", "page": None},
    {"id": "segment.0002", "heading": "定價原則", "text": "不要跟著對手降價。", "page": 3},
    {"id": "segment.0003", "heading": "傳聞", "text": "據說" + "很多很多" * 400 + "定價越高賣得越好。", "page": None},
]


def ask(tmp_path, quote, body, kind="stated"):
    library = Library("w", root=tmp_path)
    library.page = lambda sid: {"id": sid, "title": sid}
    library.segments = lambda sid: SEGMENTS
    library.list_sources = lambda **_kwargs: [{"id": "s0"}, {"id": "s1"}]
    library.one_per_document = lambda ids: ids
    side = {"position": "先算成本。", "quote": quote}
    reply = json.dumps({
        "logic": [{"text": "先算成本。", "source_ids": ["s0"], "kind": kind, "support": [{"source_id": "s0", "quote": quote}]}],
        "stances": [], "conflicts": [{"about": "定價", "can_both_hold": False, "sides": [{"source_id": "s0", **side}, {"source_id": "s1", **side}]}]})
    router = _Router(272_000, replies=[reply])
    core = SimpleNamespace(workspace_id="w", knowledge=None, library=library, router=router)
    return essence.respond(core, body), router


@pytest.mark.parametrize("quote, segment", [
    ("先算成本，再看顧客。", "segment.0001"),
    ("不要跟著對手降價", "segment.0002"),
    ("先算成本，再看顧客。不要跟著對手降價。", None),
    ("定價原則 先算成本，再看顧客。", None),
    ("定價原則", None),
    ("定價越高賣得越好", None),
])
def test_a_quote_that_no_single_segment_holds_is_no_evidence(tmp_path, monkeypatch, quote, segment):
    claims = []
    monkeypatch.setattr(essence, "write_claims", lambda _library, result: claims.extend(
        label["label"] for label in result["evidence"]))
    result, router = ask(tmp_path, quote, {"region_id": "dom_x"})
    assert "## 定價原則\n\n先算成本" in shown_rows(router.requests[0])[0]["text"]
    check = result["evidence"][0]["checks"][0]
    assert (check["ok"], check.get("segment_id")) == (segment is not None, segment)
    assert claims == [result["evidence"][0]["label"]] == ["SUPPORTED" if segment else "INSUFFICIENT"]
    assert result["conflicts"][0]["status"] == ("CONFLICTED" if segment else "UNCONFIRMED")


def test_an_inferred_sentence_keeps_its_quote_and_its_label(tmp_path):
    result, router = ask(tmp_path, "先算成本", {"source_ids": ["s0", "s1"]}, kind="inferred")
    assert "stated or inferred, give for each cited source a short quote" in router.requests[0].system
    assert result["evidence"][0]["label"] == "INFERRED"
    assert result["evidence"][0]["checks"][0]["segment_id"] == "segment.0001"


@pytest.mark.parametrize("question", ["", "怎麼定價？"])
def test_a_logic_sentence_is_asked_for_without_source_names(tmp_path, question):
    """A region sentence is stored as a claim; a quote from one book cannot support what another book says."""
    _, router = ask(tmp_path, "先算成本", {"source_ids": ["s0", "s1"], "question": question})
    assert "does not name or count sources" in router.requests[0].system
    assert "name in the sentence the sources" not in router.requests[0].system
