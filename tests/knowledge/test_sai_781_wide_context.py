"""SAI-781: a model is shown the condition that stands outside the quote's own clause, a quote nobody can find in its
source is no full support, and a 一 that counts nothing is no missing number."""

from __future__ import annotations

import json
import re
import time

import pytest

from sai.knowledge import claim_check, contradictions
from sai.knowledge.claims import ClaimError, ClaimStore, EvidenceRef
from sai.runtime import source_passage, support
from sai.runtime import understand_numbers as numbers
from sai.runtime.source_passage import MAX_AFTER, MAX_BEFORE, headed_markdown, passage
from sai.runtime.support import ENTAILED, NEUTRAL
from tests.knowledge.test_claim_store import OK, _ref, _store
from tests.knowledge.test_claim_store_library import regions
from tests.knowledge.test_claim_support_check import ROUTE, _consent
from tests.knowledge.test_contradictions import _library, _two
from tests.knowledge.test_library_reorg import FakeRouter, _setup

CONDITION = "不過只有切開之後才需要"


@pytest.mark.parametrize(
    "source, quote, shown",
    [
        (f"番茄要冷藏；{CONDITION}。", "番茄要冷藏", CONDITION),
        ("除非同時飲酒，\n這種藥可以減輕疼痛。", "這種藥可以減輕疼痛", "除非同時飲酒"),
        ("# 常見迷思\n\n甲說法。\n\n乙說法。\n\n丙說法。\n\n喝冰水會變胖。", "喝冰水會變胖", "[常見迷思]"),
        ("常見迷思\n\n甲說法很多。\n\n乙說法很多。\n\n丙說法很多。\n\n喝冰水會變胖。", "喝冰水會變胖", "[常見迷思]"),
        ("以下都沒有根據：\n- 甲說法\n- 乙說法\n- 丙說法\n- 喝冰水會變胖", "喝冰水會變胖", "[以下都沒有根據：]"),
        ("以下說法沒有根據。很多人都聽過。喝冰水會變胖。", "喝冰水會變胖", "以下說法沒有根據"),
        ("以下說法沒有根據。\n很多人\n都聽過。喝冰水會變胖。", "喝冰水會變胖", "以下說法沒有根據"),
        ("這種蘑菇可以生吃。不過只限人工栽培的品種。", "這種蘑菇可以生吃。", "不過只限人工栽培"),
        ("Unless the patient is over 65, e.g. Mr. Lee vs. Dr. Wu, the drug helps.", "the drug helps", "over 65"),
        ("Unless taken with\nalcohol, the drug\nhelps; most people agree.", "the drug helps", "Unless taken with"),
    ],
)
def test_a_limit_outside_the_quotes_clause_is_shown(source, quote, shown):
    assert shown in (passage(headed_markdown(source), quote) or "")


def test_another_section_and_a_far_sentence_are_not_shown_and_the_passage_is_bounded():
    source = "# 甲\n\n甲段的條件。\n\n# 乙\n\n第一句話。第二句話。第三句話。番茄要冷藏。下一句話。再下一句。\n\n# 丙\n\n丙段。"
    assert passage(headed_markdown(source), "番茄要冷藏") == "[乙] 第二句話。第三句話。番茄要冷藏。下一句話。"
    assert passage(headed_markdown("甲" * 5000 + "番茄要冷藏" + "乙" * 5000), "番茄要冷藏") == (
        "…" + "甲" * MAX_BEFORE + "番茄要冷藏" + "乙" * MAX_AFTER + "…"
    )
    assert passage(headed_markdown(source), "沒有這一句") is None


WAYS = "\n\n甲說法很多。\n\n乙說法很多。\n\n丙說法很多。\n\n喝冰水會變胖。"
ITEMS = "\n  - 甲說法\n  - 乙說法\n  - 丙說法\n  - 喝冰水會變胖"


@pytest.mark.parametrize(
    "source, names",
    [
        (f"# 常見迷思\n\n## 飲食{WAYS}", "[常見迷思 › 飲食] "),
        (f"# 手冊\n\n## 常見迷思\n\n甲。\n\n## 飲食{WAYS}", "[手冊 › 飲食] "),
        (f"# 手冊\n\n## 迷思\n\n```sh\n# 飲食\nrun\n```\n\n### 飲食{WAYS}", "[手冊 › 迷思 › 飲食] "),
        (f"**常見迷思**{WAYS}", "[常見迷思] "),
        (f"**常見迷思**\n\n甲。\n\n**飲食**{WAYS}", "[飲食] "),
        (f"常見迷思：{WAYS}", "[常見迷思：] "),
        (f"# 手冊\n\n常見迷思{WAYS}", "[手冊 › 常見迷思] "),
        (f"- 以下只限冬天{ITEMS}", "[以下只限冬天] "),
        (f"以下都是錯的。\n\n- 飲食{ITEMS}", "[以下都是錯的。 › 飲食] "),
        (f"有四種說法。以下都是錯的。{ITEMS}", "[以下都是錯的。] "),
        (f"以下是重點：\n\n- 甲\n- 乙{WAYS}", ""),
        (
            "天氣很好。\n\n- 甲\n- 乙\n\n以下是錯的：\n1. 甲說法\n   很長\n2. 乙說法\n3. 丙說法\n4. 丁說法\n5. 喝冰水會變胖",
            "[以下是錯的：] ",
        ),
        ("常見錯誤，不要這樣做：\n\n```sh\n# install\n\nrun\n\nrun. run. run.\n# 喝冰水會變胖\n```", ""),
    ],
)
def test_the_headings_and_the_lines_a_quote_stands_under_are_named(source, names):
    shown = passage(headed_markdown(source), "喝冰水會變胖") or ""
    assert re.findall(r"\A\[.*?\] ", shown) == ([names] if names else [])


TOOLS = "\n- 甲甲\n- 乙乙\n- 丙丙\n- 丁丁\n- 工具要上油"


@pytest.mark.parametrize(
    "source, names",
    [
        (f"除非室溫高於三十度，\n否則要做到以下幾點：{TOOLS}", "[除非室溫高於三十度， 否則要做到以下幾點：] "),
        (f"天氣很好。除非下雨，\n而且風很大，\n否則：{TOOLS}", "[除非下雨， 而且風很大， 否則：] "),
        (f"天氣很好。\n注意事項如下：{TOOLS}", "[注意事項如下：] "),
        ("- 除非下雨，\n  否則要：" + TOOLS.replace("\n", "\n  "), "[除非下雨， 否則要：] "),
        ("- 只限冬天。\n  說明很長。\n  步驟如下：" + TOOLS.replace("\n", "\n  "), "[只限冬天。 步驟如下：] "),
        (f"大家都這樣說，\n天氣很好。除非下雨，\n否則：{TOOLS}", "[除非下雨， 否則：] "),
        (f"開門以前：\n- 甲甲\n以下是錯的：{TOOLS}", "[以下是錯的：] "),
        (f"- 不要讓人進來\n  除非事先預約過\n每天都要做：{TOOLS}", "[每天都要做：] "),
        (f"開門以前：\n- 檢查窗戶，\n  再把燈打開\n以下只有下雨天才要做{TOOLS}", "[以下只有下雨天才要做] "),
        (f"{'說明很長。' * 420}以下只在整修時要做：{TOOLS}", "[以下只在整修時要做：] "),
        (f"開門以前：\n- 檢查窗戶\n  再把燈打開。\n以下只有下雨天才要做{TOOLS}", "[以下只有下雨天才要做] "),
        (
            f"天氣很好。\n  除非室溫高於三十度，\n否則要做到以下幾點：{TOOLS}",
            "[除非室溫高於三十度， 否則要做到以下幾點：] ",
        ),
        ("以下只適用於兒童：\n" + f"- {'說明很長' * 40}\n" * 14 + TOOLS[1:], ""),
    ],
)
def test_the_whole_sentence_above_a_list_is_named(source, names):
    shown = passage(headed_markdown(source), "工具要上油") or ""
    assert re.findall(r"\A\[.*?\] ", shown) == ([names] if names else [])


def test_a_long_sentence_above_a_list_keeps_both_ends():
    lead = f"除非下雨，{'說明很長' * 40}，\n否則只有晴天要做："
    shown = passage(headed_markdown(lead + TOOLS), "工具要上油") or ""
    name = shown[: shown.index("]")]
    assert name.startswith("[除非下雨，") and name.endswith("否則只有晴天要做：") and "…" in name
    assert len(name) <= source_passage.MAX_HEADING + 1


TICKET = "門票每張十元。"


def test_a_sentence_broken_over_lines_is_no_heading_and_a_short_line_above_long_ones_is():
    broken = "有人謠傳館長下個月就要離職了\n這件事還沒有得到任何人的證實。"
    rest = "花園全年都開放給大家參觀。\n\n咖啡廳每天中午供應午餐。\n\n今天的天氣一直都很好。\n\n"
    assert (passage(headed_markdown(f"{broken}\n\n{rest}{TICKET}"), TICKET) or "").startswith("咖啡廳")
    assert (passage(headed_markdown(f"[11]\n\n{rest}{TICKET}"), TICKET) or "").startswith("咖啡廳")
    titled = f"未經證實\n有人說館長下個月就要離職，還有很多別的事。\n\n{rest}{TICKET}"
    assert (passage(headed_markdown(titled), TICKET) or "").startswith("[未經證實] 咖啡廳")


def test_a_code_block_counts_as_one_sentence_and_its_comment_is_no_heading():
    code = "```sh\n# install\nrun. twice.\n\nagain.\n```"
    source = headed_markdown(f"# 常見錯誤\n\n以下做法不要用。\n\n{code}\n\n重開機會清掉設定。")
    assert passage(source, "重開機會清掉設定") == f"[常見錯誤] 以下做法不要用。\n\n{code}\n\n重開機會清掉設定。"
    assert (passage(source, "run. twice") or "").startswith("[常見錯誤] 以下做法不要用。")


@pytest.mark.parametrize(
    "source, shown",
    [
        ("# 常見迷思\n\n據說番茄要冷藏。\n\n# 保存方法\n\n番茄要冷藏。", "[保存方法] 番茄要冷藏。"),
        ("# 保存\n\n番茄要冷藏。\n\n# 規定\n\n只有夏天時，番茄要冷藏。", "[規定] 只有夏天時，番茄要冷藏。"),
    ],
)
def test_the_cited_place_is_shown_and_not_the_first_one(source, shown):
    assert passage(headed_markdown(source), "番茄要冷藏", "segment.0002") == shown
    assert passage(headed_markdown(source), "番茄要冷藏") != shown
    assert passage(headed_markdown(source), "番茄要冷藏", "segment.0009") == passage(
        headed_markdown(source), "番茄要冷藏"
    )


def _imported(tmp_path, markdown: str, quote: str) -> tuple[ClaimStore, str]:
    """A Markdown file imported through the Library, with one claim that cites `quote` where `locate` finds it."""
    library, _service, ids, _view = _setup(tmp_path, {"drop/a.md": markdown.encode()})
    ((sid, rid),) = [(sid, regions(library, "飲食")[0]) for sid in ids.values()]
    library.move_to_region(sid, rid)
    store = ClaimStore.for_library(library)
    place = library.locate(sid, quote)
    ref = EvidenceRef(source_id=sid, quote=quote, independence_key=sid, origin="essence", context=quote,
                      segment_id=place["segment_id"])  # fmt: skip
    store.propose(quote, [ref], [OK])
    return store, rid


def _sent(store: ClaimStore, region_id: str) -> str:
    router = FakeRouter(_reader)
    claim_check.run(store, router, ROUTE, {"region_id": region_id,
                                           "consent": _consent(claim_check.preview(store, router, ROUTE, region_id))})  # fmt: skip
    return router.requests[-1].prompt


def test_the_headings_of_an_imported_file_reach_the_model(tmp_path):
    store, region = _imported(tmp_path, f"# 常見迷思\n\n## 飲食{WAYS}", "喝冰水會變胖")
    assert "context: [常見迷思 › 飲食] 乙說法很多。" in _sent(store, region)


def test_the_place_the_evidence_cites_reaches_the_model(tmp_path):
    markdown = "# 常見迷思\n\n據說番茄要冷藏。\n\n# 保存方法\n\n番茄要冷藏。"
    store, region = _imported(tmp_path, markdown, "番茄要冷藏")
    assert "context: [保存方法] 番茄要冷藏。\n" in _sent(store, region)


def test_a_section_that_starts_within_one_sentence_stays_out(tmp_path):
    markdown = "# 保存\n\n番茄要冷藏。\n\n# 舊規定\n\n以上都不對。\n\n# 其他\n\n天氣很好。"
    store, region = _imported(tmp_path, markdown, "番茄要冷藏")
    assert "context: [保存] 番茄要冷藏。\n" in _sent(store, region)


def test_a_long_indented_list_does_not_hold_the_check_up(tmp_path):
    items = "".join(f"    - 第 {n} 項工具要擦乾淨\n" for n in range(40))
    markdown = f"# 工具\n\n每週要做的事：\n{items}\n收納時要注意：\n- 刀具要收在乾燥的地方\n"
    store, region = _imported(tmp_path, markdown, "刀具要收在乾燥的地方")
    began = time.perf_counter()
    ((shown,),) = [row["citations"] for row in store.to_check(region)]
    assert time.perf_counter() - began < 1 and "\n\n收納時要注意：\n- 刀具" in shown["context"]


@pytest.mark.parametrize(
    "part",
    ["    - 工具\n", "- a\n", "\n", "  \n", " ", "。", ". ", "甲", "甲乙\n\n", "要做的事：\n\n", "**甲乙**\n\n", "**", "# a\n## b\n",
     "```\n# a\n\n```\n\n", "# a" + " " * 5000 + "b\n"],
)  # fmt: skip
def test_no_text_makes_a_passage_slow(part):
    text = (part * (300_000 // len(part)))[:300_000] + "\n\n收納時要注意：\n    - 刀具要收在乾燥的地方\n"
    source = headed_markdown(text)
    began = time.perf_counter()
    assert "刀具要收在乾燥的地方" in (passage(source, "刀具要收在乾燥的地方") or "")
    assert time.perf_counter() - began < 1  # about 0.1 s here; a pattern that backtracks takes minutes


def test_no_text_of_a_source_stays_in_memory_after_the_check(tmp_path):
    store, region = _imported(tmp_path, f"# 常見迷思{WAYS}", "喝冰水會變胖")
    store.to_check(region)
    assert source_passage._PLACES
    assert all(type(key) is bytes and len(key) == 20 for key in source_passage._PLACES)
    assert all(place is None or all(type(at) is int for at in place) for place in source_passage._PLACES.values())


def _reader(request) -> str:
    """A model that says ENTAILED unless the row shows it a condition."""
    rows = re.findall(r"^(\S+)\n  claim: .*\n  quote: .*(\n  context: .*)?$", request.prompt, re.MULTILINE)
    return json.dumps({"labels": [{"id": i, "label": NEUTRAL if CONDITION in seen else ENTAILED} for i, seen in rows]})


def _run(store: ClaimStore, region_id: str) -> tuple[dict, dict]:
    router = FakeRouter(_reader)
    view = claim_check.preview(store, router, ROUTE, region_id)
    return view, claim_check.run(store, router, ROUTE, {"region_id": region_id, "consent": _consent(view)})["check"]


@pytest.mark.parametrize("stored", ["番茄要冷藏", None])
def test_the_region_check_sends_the_condition_for_new_and_stored_rows_and_rewrites_none(tmp_path, stored):
    library, ids = _library(tmp_path, f"番茄要冷藏；{CONDITION}。", "吐司要放涼再切。")
    store = ClaimStore.for_library(library)
    ref = EvidenceRef(source_id=ids[0], quote="番茄要冷藏", independence_key=ids[0], context=stored, origin="essence")
    made = store.propose("番茄要冷藏", [ref], [OK])
    before = store.file.read_text(encoding="utf-8")
    view, check = _run(store, made.region_ids[0])
    seen = store.get(made.id)[0]
    assert [r["outcome"] for r in check["results"]] == ["unclear"]
    assert (seen.support_count, seen.support[0].support_label) == (0, NEUTRAL)
    assert store.file.read_text(encoding="utf-8").startswith(before) and seen.support[0].ref.context == stored
    assert view["tokens_est"] > len(support.SUPPORT_SYSTEM) + support.MODEL_OUTPUT_TOKENS + len(CONDITION)


def test_entailed_is_no_full_support_when_the_quote_is_not_in_its_source(tmp_path):
    library, ids = _library(tmp_path, "吐司要放涼再切。", "番茄要洗。")
    store = ClaimStore.for_library(library)
    ref = EvidenceRef(source_id=ids[0], quote="番茄要冷藏", independence_key=ids[0], origin="essence")
    made = store.propose("番茄要冷藏", [ref], [OK])
    _view, check = _run(store, made.region_ids[0])
    seen = store.get(made.id)[0]
    assert [r["outcome"] for r in check["results"]] == ["not_supported"]
    assert (seen.support_count, seen.mismatch_count, seen.support[0].set_by) == (0, 1, "source")
    assert store.to_check(made.region_ids[0]) == []


def test_a_stored_sentence_stands_in_when_the_source_no_longer_holds_the_quote(tmp_path):
    store = _store(tmp_path)
    made = store.propose("番茄要冷藏", [_ref("s1", "番茄要冷藏", context=f"番茄要冷藏，{CONDITION}")], [OK])
    (row,) = store.to_check("dom_a")
    assert CONDITION in row["citations"][0]["context"]
    assert store.set_support(made.support[0].id, ENTAILED, "p/m", support.SUPPORT_VERSION).support_count == 1


def test_an_old_full_support_without_a_sentence_is_asked_again_and_not_rewritten(tmp_path, monkeypatch):
    store = _store(tmp_path)
    made = store.propose("番茄要冷藏", [_ref("s1", "番茄要冷藏", context=None)], [OK])
    with monkeypatch.context() as old:
        old.setattr(support, "placed", lambda checks, _ref, _context: checks)
        store.set_support(made.support[0].id, ENTAILED, "p/m", "support/8")
    before = store.file.read_text(encoding="utf-8")
    seen = store.get(made.id)[0]
    assert (seen.support_count, seen.quote_only_count, seen.support[0].model_label) == (0, 1, None)
    assert len(store.to_check("dom_a")) == 1 and store.file.read_text(encoding="utf-8") == before


def test_a_research_quote_keeps_the_models_answer(tmp_path):
    store = _store(tmp_path)
    made = store.propose("番茄要冷藏", [_ref("s1", "番茄要冷藏", context=None, origin="research")], [OK])
    assert store.set_support(made.support[0].id, ENTAILED, "p/m", support.SUPPORT_VERSION).support_count == 1


def test_a_price_in_words_and_another_in_digits_are_asked_about(tmp_path):
    _lib, store, _ids, x, _y = _two(tmp_path, a="票價一百二十元。", b="票價 150 元。")
    assert len(contradictions.to_ask(store, x.region_ids[0])) == 2


HABIT = "早睡是一種好習慣。"


@pytest.mark.parametrize(
    "claim, source",
    [
        *(
            (HABIT, f"{since}大家都說早睡是好習慣。")
            for since in (
                "幾十年來",
                "十幾年來",
                "十多年來",
                "幾週以來",
                "幾個星期以來",
                "這幾小時",
                "幾個小時內",
                "幾分鐘內",
                "幾世紀以來",
                "幾代以來",
                "數百小時後",
            )
        ),
        *(
            (HABIT, f"{who}說早睡是好習慣。")
            for who in ("幾位專家", "幾名學者", "幾百位醫師", "三十餘位醫師", "幾經討論，大家")
        ),
        ("他一直住在台中。", "他始終住在台中的 3 號公寓。"),
        ("他一定會來。", "他肯定會來，還有 5 個人也會來。"),
        ("他吃了一些水果。", "他吃了少許水果，花了 50 元。"),
        ("兩位專家的看法一致。", "兩位專家的看法相同，共 3 點。"),
        ("他每週一定要運動。", "他每週都非運動不可。"),
        ("他每天跑一些路。", "他每天跑 5 公里。"),
        ("票價一直是 80 元。", "票價始終是 80 元。"),
        (HABIT, "幾個小時後他說早睡是好習慣。"),
    ],
)
def test_a_word_a_time_or_people_leave_no_number_missing(claim, source):
    assert numbers.missing(claim, source) == []


@pytest.mark.parametrize(
    "claim, source",
    [
        ("他買了一種月餅。", "他買了幾個月餅。"),
        ("他看到一種月台。", "他看到幾個月台。"),
        ("畫裡有一種天使。", "畫裡有幾個天使。"),
        ("他買了一件衣服。", "他買了五個衣服。"),
        ("他買了一件衣服。", "他買了幾十件衣服。"),
        ("他試了一種方法。", "幾位專家試了幾個方法。"),
        ("他試了一種方法。", "十幾位專家試了十個方法。"),
        ("方案一直到五月才通過。", "方案二直到五月才通過。"),
        ("週一定期打掃。", "每月定期打掃。"),
        ("票價一直是 300 元。", "票價是 200 元。"),
        ("方案一定於五月實施。", "方案 2 定於五月實施。"),
        ("方案一定於五月實施。", "方案\u30002 定於五月實施。"),
        ("方案一定於五月實施。", "方案乙定於五月實施。"),
        ("方案一定於五月實施。", "方案 B 定於五月實施。"),
        ("方案一定於五月實施。", "方案定於五月實施。"),
        ("方案一直到五月才通過。", "方案二在五月通過。"),
        ("路線一直達機場。", "第三條路線直達機場。"),
        ("選項一致命錯誤。", "第二個選項致命錯誤。"),
        ("第一致詞人是他。", "首位致詞人是他。"),
        ("表一些許錯誤。", "表二些許錯誤。"),
        ("他買了一種季刊。", "他買了幾個季刊。"),
        ("他設計了一種週邊。", "他設計了幾個週邊。"),
        ("他買了一種月刊。", "他買了幾個月刊。"),
        ("他買了一種週刊。", "他買了幾週刊。"),
        ("他買了一件年貨。", "他買了十幾年貨。"),
        ("他養一種夜鶯。", "他養幾夜鶯。"),
    ],
)
def test_a_count_of_things_and_a_label_are_still_compared(claim, source):
    assert numbers.missing(claim, source)


def _old_support(tmp_path, version="support/8", origin="essence", source=f"番茄要冷藏；{CONDITION}。"):
    """A claim that a model called full support when it saw only the quote's own clause."""
    library, ids = _library(tmp_path, source, "吐司要放涼再切。")
    store = ClaimStore.for_library(library)
    ref = EvidenceRef(
        source_id=ids[0], quote="番茄要冷藏", independence_key=ids[0], context="番茄要冷藏", origin=origin
    )
    made = store.propose("番茄要冷藏", [ref], [OK])
    return store, store.set_support(made.support[0].id, ENTAILED, "p/m", version)


@pytest.mark.parametrize("origin", ["essence", "research"])
def test_an_old_full_support_is_asked_again_once_and_counts_until_the_answer(tmp_path, origin):
    store, claim = _old_support(tmp_path, origin=origin)
    region = claim.region_ids[0]
    before = store.file.read_text(encoding="utf-8")
    (row,) = store.to_check(region)
    assert row["again"] and store.get(claim.id)[0].support_count == 1
    assert store.file.read_text(encoding="utf-8") == before
    view, check = _run(store, region)
    assert (view["evidence"], view["asked_again"], check["not_checked"]) == (1, 1, 0)
    assert store.to_check(region) == []


def test_the_new_answer_replaces_the_old_full_support(tmp_path):
    store, claim = _old_support(tmp_path)
    _view, check = _run(store, claim.region_ids[0])
    seen = store.get(claim.id)[0]
    assert [r["outcome"] for r in check["results"]] == ["unclear"]
    assert (seen.support_count, seen.support[0].support_label) == (0, NEUTRAL)


def test_a_check_that_fails_keeps_the_old_full_support_and_asks_again_next_time(tmp_path):
    store, claim = _old_support(tmp_path)
    router = FakeRouter(lambda _request: "")
    view = claim_check.preview(store, router, ROUTE, claim.region_ids[0])
    body = {"region_id": claim.region_ids[0], "consent": _consent(view)}
    with pytest.raises(ClaimError, match="model_failed"):
        claim_check.run(store, router, ROUTE, body)
    assert store.get(claim.id)[0].support_count == 1 and len(store.to_check(claim.region_ids[0])) == 1


@pytest.mark.parametrize("version", ["support/9", "support/10", "odd"])
def test_a_full_support_that_saw_the_text_around_the_quote_is_not_asked_again(tmp_path, version):
    store, claim = _old_support(tmp_path, version, source="番茄要冷藏。")
    assert claim.support_count == 1 and store.to_check(claim.region_ids[0]) == []
