"""What a passage of a handbook may quote, and how it is marked (ADR-135). No server, no model."""

from __future__ import annotations

import time
from typing import Any

import pytest

from sai.runtime import handbook_passages
from sai.runtime.handbook_passages import clean_body, find_quote, join, provenance, split, stated


def test_the_body_splits_into_passages_and_joins_back() -> None:
    body = "# A\nfirst [1]\nsecond line 【4†source】\n\n- one [link](x)\n- two\n\n|a|b|\n|-|-|\n|1|2|\n|3|4|\n\n```\nx[1]\n\ny\n```\nafter"
    parts = split(clean_body(body))
    kinds = ["heading", "text", "list", "list", "table_head", "table", "table", "code", "text"]
    assert [p["kind"] for p in parts] == kinds and [p["block"] for p in parts] == [1, 2, 3, 3, 4, 4, 4, 5, 6]
    assert parts[1]["text"] == "first\nsecond line" and parts[2]["text"] == "- one [link](x)"
    assert parts[4]["text"] == "|a|b|\n|-|-|" and parts[7]["text"] == "```\nx[1]\n\ny\n```"
    assert split(join(parts)) == parts


def test_a_figure_the_source_spells_out_is_the_sources() -> None:
    assert stated("百分之十五，二〇二六年，三萬八千元，兩個月，一百零五") == {"15", "2026", "38000", "2", "105"}


@pytest.mark.parametrize(
    ("text", "covers", "quotes", "marks"),
    [
        ("月租是 38,000 元。", "all", ["月租是 38,000 元，租約三年一簽。"], ["quotes_source"]),
        ("月租是 38,000 元，押 2 個月。", "all", ["月租是 38,000 元，租約三年一簽。"], ["quotes_source", "sai"]),
        ("月租不高。", "part", ["月租是 38,000 元，租約三年一簽。"], ["quotes_source", "sai"]),
        ("月租不高。", "none", ["月租是 38,000 元，租約三年一簽。"], ["sai"]),
        ("月租是三萬八。", "all", ["月租是38000元"], ["sai"]),
        ("兩件事。", "all", ["月租是 38,000 元，租約三年一簽。", "租約是五年一簽的。"], ["quotes_source", "sai"]),
        ("短。", "all", ["月租"], ["sai"]),
    ],
)
def test_how_a_passage_is_marked(text: str, covers: str, quotes: list[str], marks: list[str]) -> None:
    segments: list[dict[str, Any]] = [{"id": "segment.1", "text": "月租是 38,000 元，租約三年一簽。", "page": 2}]
    entry = {"covers": covers, "quotes": [{"source": "S1", "quote": q} for q in quotes]}
    got, checks = provenance({"id": "p1", "kind": "text", "text": text}, entry, {"S1": ("a", segments)}, {})
    assert got["marks"] == marks
    assert all(c["quote"] in segments[0]["text"] and c["page"] == 2 for c in got["citations"])
    assert len(got["citations"]) == sum(c["ok"] for c in checks)


@pytest.mark.parametrize(
    ("held", "quote", "reason"),
    [
        ("月租是 38,000 元。", "8,000 元的月租金額", "not_verbatim"),
        ("先看清楚。38,000 元是店面的月租。", "8,000 元是店面的月租。", "cut_out"),
        ("先降價絕對不是一個好方法。", "是一個好方法。", "cut_out"),
        ("不要比較價格，批評別人的產品。", "批評別人的產品。", "cut_out"),
        ("這不是「一個很好的方法」。", "一個很好的方法", "cut_out"),
        ("「先降價是好方法。」這句話是錯的。", "先降價是好方法。", "cut_out"),
        ("去年是 3.5 倍的成長紀錄。", "5 倍的成長紀錄。", "cut_out"),
        ("三、四個月的押金就夠了。", "四個月的押金就夠了。", "cut_out"),
        ("I think that rents are never high.", "rents are never high.", "cut_out"),
        ("Never pay in cash today, please.", "Never pay in cash today", "cut_out"),
        ("合約從 2026 年起算。", "2026", "quote_length"),
        ("先挑好時間。放低姿態。", "放低姿態。", "quote_length"),
        ("I think that.", "that", "quote_length"),
        ("第一點。先談押金再談月租。第三點。", "先談押金再談月租。", None),
        ("- 先談押金再談月租\n- 最後才簽約", "先談押金再談月租", None),
        ("1. 先談押金再談月租\n2. 最後才簽約", "先談押金再談月租", None),
        ("老闆說完就走。「先談押金再談月租。」\n下一段", "先談押金再談月租。", None),
        ("**先談押金**再談月租。後面還有。", "先談押金**再談月租。", None),
        ("Rents are high. Pay late.", "Rents are high.", None),
        ("| 先談押金再談月租。 | 2 |", "先談押金再談月租。", None),
        # The first place is a fragment, the second is a whole sentence.
        ("不是先談押金再談月租。先談押金再談月租。", "先談押金再談月租。", None),
    ],
)
def test_a_quote_is_whole_sentences_of_the_source(held: str, quote: str, reason: str | None) -> None:
    found, why = find_quote([{"id": "segment.1", "text": held}], quote)
    assert why == reason and (found is None) == (reason is not None)
    assert found is None or found["quote"] in held


#: The table of review round 2: each quote is cut out of its sentence.
CUT_OUT = [
    ("千萬不要做這三件事：一開始就降價；批評別人的產品；催對方簽約。", "批評別人的產品"),
    ("Never use pressure, e.g. threaten to walk out of the room.", "threaten to walk out of the room."),
    ("It is false that U.S. rents fall every single winter.", "rents fall every single winter."),
    ("It is false that U.S. Rents fall every single winter.", "Rents fall every single winter."),
    ("I would never... cut the price at the first meeting.", "cut the price at the first meeting."),
    ("先降價是一個好方法......才怪。", "先降價是一個好方法"),
    ("| 先降價是好方法 | 錯 |", "先降價是好方法"),
    ("先降價是好方法\t錯", "先降價是好方法"),
    ("因為先降價絕對不\n是一個好方法，後面會很難。", "是一個好方法，後面會很難。"),
    (
        "我不認為，先降價\n是一個好方法，所以後面會很難再把價錢調回來，要小心。",
        "是一個好方法，所以後面會很難再把價錢調回來，要小心。",
    ),
    ("迷思 1. 先降價是一個好方法", "先降價是一個好方法"),
    ("Do not believe Dr. Lee when he talks of rents.", "Lee when he talks of rents."),
    # Review round 3: a line that only wraps and looks like an item, and the point of a common abbreviation.
    ("> 我絕對不認為\n> 先降價是一個好方法。", "先降價是一個好方法。"),
    (
        "店面的月租要先談好，因為我絕對不認為\n**先降價**是一個好方法，後面會很難再調回來。",
        "**先降價**是一個好方法，後面會很難再調回來。",
    ),
    ("今年的店面月租，絕對不會漲到去年的\n3.5 倍以上，大家可以放心。", "3.5 倍以上，大家可以放心。"),
    ("冰箱的溫度絕對不可以降到\n-5 度以下，不然東西會壞。", "-5 度以下，不然東西會壞。"),
    ("房東說過，除了一月，絕對不會在\n二、三月調漲店面的月租。", "二、三月調漲店面的月租。"),
    ("It is not true that Lee et al. (2019) found that rents fall.", "(2019) found that rents fall."),
    ("It is not true that Acme Inc. Lawyers always win in court.", "Lawyers always win in court."),
    ("Never sign before Jan. Twenty days of notice are enough.", "Twenty days of notice are enough."),
    ("Always sign first with Acme Gmbh., said nobody who read the lease.", "Always sign first with Acme Gmbh."),
    ("我絕對不認為\n（如附圖）\n先降價是一個好方法。", "先降價是一個好方法。"),
    # Review round 4: a wrapped line that starts with a number sign or a hashtag is no item and no heading.
    ("今年的店面月租我絕對不認為會是\n#1 的店面才是好方法。", "#1 的店面才是好方法。"),
    ("今年的店面月租我絕對不認為會是\n#先降價 是一個好方法。", "先降價 是一個好方法。"),
    ("#1 的店面我絕對不認為會是\n一個很好的方法。", "一個很好的方法。"),
]


@pytest.mark.parametrize(("held", "quote"), CUT_OUT)
def test_a_mark_inside_a_sentence_does_not_end_it(held: str, quote: str) -> None:
    assert find_quote([{"id": "s", "text": held}], quote) == (None, "cut_out")
    whole, _why = find_quote([{"id": "s", "text": held}], held)
    assert whole and whole["quote"] == held, "the whole sentence can be quoted"


def test_a_line_in_brackets_has_ended() -> None:
    held = [{"id": "s", "text": "- 附上小禮物\n（答案：附上（一份）小禮物）\n名字加上感謝的事，源於呼名效果。"}]
    for words in ("名字加上感謝的事，源於呼名效果。", "（答案：附上（一份）小禮物）"):
        found, why = find_quote(held, words)
        assert found and found["quote"] == words, why


def test_a_much_shorter_line_counts_as_ended() -> None:
    """The guess ADR-135 point 3 names: a title keeps the quote under it, and a sentence can be cut at such a line."""
    for line in ("談押金", "我絕對不認為"):
        found, _why = find_quote([{"id": "s", "text": f"{line}\n先降價是一個好方法這種話可以隨便相信。"}],
                                 "先降價是一個好方法這種話可以隨便相信。")  # fmt: skip
        assert found


@pytest.mark.parametrize(
    ("held", "quote"),
    [
        ("I never believed (as shown in fig.\n5) that rents fall in winter.", "that rents fall in winter."),
        ("房東說過，除了一月，絕對不會在\n2、三月調漲店面的月租。", "2、三月調漲店面的月租。"),
        ("今年的店面月租我絕對不認為會是\n# 先降價 是一個好方法。", "先降價 是一個好方法。"),
    ],
)
def test_a_wrapped_line_that_looks_like_an_item_counts_as_a_new_start(held: str, quote: str) -> None:
    """The known limit of ADR-135 point 3: no rule on the shape of a line removes it."""
    found, _why = find_quote([{"id": "s", "text": held}], quote)
    assert found and found["quote"] == quote


def test_a_heading_still_ends_what_stands_above_it() -> None:
    found, why = find_quote([{"id": "s", "text": "# 標題很長很長的一行字\n先談押金再談月租。"}], "先談押金再談月租。")
    assert found and found["lead_in"] == "標題很長很長的一行字", why


@pytest.mark.parametrize(
    ("held", "quote", "seen"),
    [
        ("先談押金再談月租。 ![圖](a.png)", "先談押金再談月租。", "先談押金再談月租。"),
        ("先談押金再談月租 ![圖](a.png)", "先談押金再談月租", "先談押金再談月租"),
        ("「先談押金再談月租。」 ![圖](a.png)", "先談押金再談月租。", "先談押金再談月租。"),
        ("先談押金再談月租。 ...後來又改了", "先談押金再談月租。", "先談押金再談月租。"),
        ("**先談押金再談月租。** ...後來又改了", "**先談押金再談月租。**", "**先談押金再談月租。**"),
        ("「先談押金再談月租。」？", "先談押金再談月租。", "「先談押金再談月租。」？"),
        ("月租可以降到 38,000 元!?", "月租可以降到 38,000 元!", "月租可以降到 38,000 元!?"),
        ("月租可以降到 38,000 元\n\n？", "月租可以降到 38,000 元", "月租可以降到 38,000 元\n\n？"),
        ("先談押金再談月租\n\n...後來又改了", "先談押金再談月租", "先談押金再談月租"),
    ],
)
def test_a_sentence_takes_its_own_end_mark_and_no_other(held: str, quote: str, seen: str) -> None:
    found, why = find_quote([{"id": "s", "text": held}], quote)
    assert found and found["quote"] == seen, why


@pytest.mark.parametrize("space", [" ", "\u3000", "\u2009", "\u00a0", " **"])
def test_a_space_before_the_end_mark_does_not_drop_it(space: str) -> None:
    for held, quote in (("月租可以降到 38,000 元", "月租可以降到 38,000 元"), ("「先降價是好方法」", "先降價是好方法")):
        found, why = find_quote([{"id": "s", "text": f"{held}{space}？再等等。"}], quote)
        assert found and found["quote"] == f"{held}{space}？", why


NEVER = "千萬不要做這三件事："


@pytest.mark.parametrize(
    ("text", "lead_in"),
    [
        (f"{NEVER}\n1. 一開始就降價。\n   這樣會沒有退路。\n2. 批評別人的產品。", NEVER),
        (f"{NEVER}\n1. 一開始就降價。\n這樣會沒有退路。\n2. 批評別人的產品。", NEVER),
        (f"{NEVER}\n\n1. 一開始就降價。\n\n這樣會沒有退路。\n\n2. 批評別人的產品。", NEVER),
        (f"{NEVER}\n- 一開始就降價。\n   這樣會有兩個問題：\n- 批評別人的產品。", NEVER),
        (f"{NEVER}\n- 一開始就降價：\n- 批評別人的產品。", NEVER),
        (f"　　{NEVER}\n1. 一開始就降價。\n2. 批評別人的產品。", NEVER),
        # The items above a nested one introduce it too.
        (f"{NEVER}\n- 談判時\n  - 一開始就降價。\n  - 批評別人的產品。", f"{NEVER}\n- 談判時"),
        # A neutral line under a heading does not hide it.
        ("# 千萬不要做的事\n\n下面三件：\n\n- 一開始就降價。\n- 批評別人的產品。", "千萬不要做的事\n下面三件："),
        ("# 千萬不要做的事\n\n下面這件：\n批評別人的產品。", "千萬不要做的事\n下面這件："),
        # A second list has its own title.
        ("應該做：\n1. 先談押金。\n2. 再談月租。\n不要做：\n1. 一開始就降價。\n2. 批評別人的產品。", "不要做："),
        ("應該做的事\n- 先談押金。\n\n不要做的事\n- 批評別人的產品。", "不要做的事"),
        # A paragraph after a blank line has ended the list above it.
        (f"{NEVER}\n- 一開始就降價。\n\n接著談別的事情。\n這些也要避開\n- 批評別人的產品。", "這些也要避開"),
        # Between bullets the code cannot tell: the line above the first item is given as well.
        (f"{NEVER}\n- 一開始就降價。\n這樣會沒有退路。\n- 批評別人的產品。", f"{NEVER}\n這樣會沒有退路。"),
        ("我絕對不同意下面這些做法，\n包括：\n- 批評別人的產品。", "我絕對不同意下面這些做法，\n包括："),
    ],
)
def test_the_lead_in_is_what_introduces_the_list(text: str, lead_in: str) -> None:
    found, why = find_quote([{"id": "s", "text": text}], "批評別人的產品。")
    assert found and found["lead_in"] == lead_in, why


def test_a_table_is_served_with_its_first_row_and_what_stands_above_it() -> None:
    text = "# 千萬不要做的事\n\n| 做法 | 次數 |\n|---|---|\n| 批評別人的產品 | 2 |"
    found, _why = find_quote([{"id": "s", "text": text}], "| 批評別人的產品 | 2 |")
    assert found and found["lead_in"] == "千萬不要做的事\n| 做法 | 次數 |"


def test_a_heading_of_spaces_introduces_nothing() -> None:
    found, why = find_quote([{"id": "s", "text": "# \u3000\n先談押金再談月租。"}], "先談押金再談月租。")
    assert found and found["lead_in"] is None, why


def test_the_lead_in_of_a_long_list_is_found_in_time() -> None:
    held = [{"id": "s", "text": f"{NEVER}\n- 甲乙丙丁\n" + "這是一行普通的字\n" * 8_000 + "- 批評別人的產品。"}]
    began = time.perf_counter()
    found, why = find_quote(held, "批評別人的產品。")
    assert time.perf_counter() - began < 2
    assert found and found["lead_in"] == f"{NEVER}\n這是一行普通的字", why


def test_the_lead_in_has_a_limit_and_keeps_the_outermost_lines() -> None:
    levels = "".join(f"{' ' * n}- 第 {n} 層{'字' * 500}\n" for n in range(200))
    held = [{"id": "s", "text": f"# 談判\n{NEVER}\n{levels}{' ' * 200}- 批評別人的產品。"}]
    found, why = find_quote(held, "批評別人的產品。")
    assert found and found["lead_in"].startswith(f"談判\n{NEVER}\n"), why
    assert found["lead_in"].count("\n") == 9 and len(found["lead_in"]) < 4_100


def test_the_context_of_a_long_text_stops_at_its_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []
    real = handbook_passages._goes_on

    def noted(text: str, at: int) -> bool:
        calls.append(at)
        return real(text, at)

    monkeypatch.setattr(handbook_passages, "_goes_on", noted)
    line = "這是逐字稿的一行沒有句點的話，\n"
    held = [{"id": "s", "text": line * 5_000 + "這裡結束。先談押金再談月租。"}]
    found, _why = find_quote(held, "先談押金再談月租。")
    assert found and len(found["context"]) < 500 and len(calls) < 100


@pytest.mark.parametrize("more", [{"page": True}, {}])
def test_a_sentence_that_a_page_or_a_subtitle_cuts_is_not_whole(more: dict[str, Any]) -> None:
    words = ["先看這一頁。因為先降價絕對不", "是一個好方法，後面會很難。最後才談押金的事。"]
    held = [{"id": f"s{n}", "text": text, **({"page": n} if more else {})} for n, text in enumerate(words, 1)]
    for piece in ("是一個好方法，後面會很難。", "因為先降價絕對不"):
        assert find_quote(held, piece) == (None, "cut_out")
    found, _why = find_quote(held, "最後才談押金的事。")
    assert found and found["segment_id"] == "s2"
    # A page break needs no look at the widths: a short last line may go on as well.
    held[0]["text"], held[1]["text"] = "絕對不", "是一個好方法，後面會很難再把價錢調回來。"
    assert (find_quote(held, held[1]["text"])[1] == "cut_out") is bool(more)


@pytest.mark.parametrize(
    ("segments", "quote", "seen", "context", "lead_in"),
    [
        (["先問一句。月租可以降到 38,000 元？再等。"], "月租可以降到 38,000 元", "月租可以降到 38,000 元？",
         "先問一句。月租可以降到 38,000 元？再等。", None),
        (["他問「月租可以降嗎」？", "「月租可以再降一點嗎」？"], "月租可以再降一點嗎", "「月租可以再降一點嗎」？",
         "「月租可以再降一點嗎」？", None),
        (["千萬不要做這三件事：\n- 一開始就降價\n- 批評別人的產品\n- 催對方簽約"], "批評別人的產品", "批評別人的產品",
         "- 批評別人的產品", "千萬不要做這三件事："),
        (["千萬不要做這三件事：", "- 一開始就降價", "- 批評別人的產品"], "批評別人的產品", "批評別人的產品",
         "- 批評別人的產品", "千萬不要做這三件事："),
        (["千萬不要做的事。\n1. 一開始就降價。\n2. 批評別人的產品。"], "批評別人的產品。", "批評別人的產品。",
         "2. 批評別人的產品。", "千萬不要做的事。"),
        (["Never use pressure, e.g. threaten to walk out of the room."],
         "Never use pressure, e.g. threaten to walk out of the room", *["Never use pressure, e.g. threaten to walk out of the room."] * 2, None),
        (["| 不要做 | 次數 |\n|---|---|\n| 批評別人的產品 | 2 |"], "| 批評別人的產品 | 2 |", "| 批評別人的產品 | 2 |",
         "| 批評別人的產品 | 2 |", "| 不要做 | 次數 |"),
        (["先降價是一個好方法。這句話是錯的。"], "先降價是一個好方法。", "先降價是一個好方法。",
         "先降價是一個好方法。這句話是錯的。", None),
        (["做法如下：\n- 先談押金。", "結論是月租不高。"], "結論是月租不高。", "結論是月租不高。", "結論是月租不高。", None),
    ],
)  # fmt: skip
def test_a_quote_is_served_with_what_a_reader_needs(
    segments: list[str], quote: str, seen: str, context: str, lead_in: str | None
) -> None:
    found, why = find_quote([{"id": str(n), "text": text} for n, text in enumerate(segments)], quote)
    assert found, why
    assert (found["quote"], found["context"], found["lead_in"]) == (seen, context, lead_in)


def test_a_heading_introduces_what_stands_under_it() -> None:
    held = [{"id": "s1", "text": "先談押金再談月租。", "heading": "做法"},
            {"id": "s2", "text": "- 批評別人的產品", "heading": "千萬不要做的事"}]  # fmt: skip
    found, _why = find_quote(held, "批評別人的產品")
    assert found and found["lead_in"] == "千萬不要做的事"


def test_a_line_that_only_wraps_is_no_end_of_a_sentence() -> None:
    text = "店面的月租要先談好，因為先降價絕對不\n是一個好方法，後面會很難再調回來。"
    pdf = [{"id": "segment.1", "text": text, "page": 3}]
    assert find_quote(pdf, "是一個好方法，後面會很難再調回來。") == (None, "cut_out")
    found, _why = find_quote(pdf, text.replace("\n", ""))
    assert found and (found["page"], found["quote"], found["context"]) == (3, text, text), "with the stored line break"
    wide = "a landlord who asks for the whole year up front is a risk, so you should never\npay the rent in cash today."
    assert find_quote([{"id": "s", "text": wide}], "pay the rent in cash today.") == (None, "cut_out")


@pytest.mark.parametrize(
    ("text", "held", "marks"),
    [
        ("押金是三個月。", "押金是兩個月的租金。", ["quotes_source", "sai"]),
        ("押金是兩個月。", "押金是兩個月的租金。", ["quotes_source"]),
        ("押金是 2 個月。", "押金是兩個月的租金。", ["quotes_source"]),
        ("押金是三萬九。", "押金是 38,000 元整。", ["quotes_source", "sai"]),
        ("押金是三萬八千元。", "押金是 38,000 元整。", ["quotes_source"]),
        ("有百分之三十的店面談成。", "有 40% 的店面談成了。", ["quotes_source", "sai"]),
        ("有百分之四十的店面談成。", "有 40% 的店面談成了。", ["quotes_source"]),
        ("一起談，先問一個問題，萬一不行再說。", "大家可以坐下來慢慢談。", ["quotes_source"]),
        ("9.5 倍成長。", "這是 5 倍成長的紀錄。", ["quotes_source", "sai"]),
        ("3.5 倍成長。", "這是 3.5 倍成長的紀錄。", ["quotes_source"]),
        ("月租是 38,000 元。", "據說月租是 38,000 元。", ["quotes_source", "sai"]),
        ("據說月租是 38,000 元。", "據說月租是 38,000 元。", ["quotes_source"]),
        ("月租可以降到 38,000 元。", "月租可以降到 38,000 元嗎？", ["quotes_source", "sai"]),
        ("月租會降價。", "如果房東急著出租，月租會降價。", ["quotes_source", "sai"]),
        ("押金是 1 個月。", "押金一定要先談清楚再簽約。", ["quotes_source", "sai"]),
        ("押金要 10 萬元。", "房東十分在意押金。", ["quotes_source", "sai"]),
        ("押金是 10000000 元。", "千萬不要先付押金。", ["quotes_source", "sai"]),
        ("押金是 1 個月。", "押金是一個月的租金。", ["quotes_source"]),
        ("押金要十萬元。", "押金大約要十萬元。", ["quotes_source"]),
        ("押金是 5 個月。", "押金是談判的第五個重點。", ["quotes_source", "sai"]),
        ("押金是 5 個月。", "押金是談判的第 5 個重點。", ["quotes_source", "sai"]),
        ("押金是第 5 個重點。", "押金是談判的第五個重點。", ["quotes_source"]),
    ],
)
def test_a_figure_or_a_rumour_the_quote_does_not_back_is_marked(text: str, held: str, marks: list[str]) -> None:
    entry = {"covers": "all", "quotes": [{"source": "S1", "quote": held}]}
    row = {"id": "p1", "kind": "text", "text": text}
    got, _checks = provenance(row, entry, {"S1": ("a", [{"id": "segment.1", "text": held}])}, {})
    assert got["marks"] == marks and got["citations"][0]["quote"] == held


def test_a_quote_counts_only_for_the_source_it_names() -> None:
    sources = {
        "S1": ("a", [{"id": "segment.1", "text": "月租三年一簽就好。"}]),
        "S2": ("b", [{"id": "segment.1", "text": "押金是兩個月的租金。"}]),
    }
    entry = {"covers": "all", "quotes": [{"source": "S1", "quote": "押金是兩個月的租金。"}]}
    row = {"id": "p1", "kind": "text", "text": "押金是兩個月。"}
    got, checks = provenance(row, entry, sources, {})
    assert got["marks"] == ["sai"] and got["citations"] == [] and checks[0]["reason"] == "not_verbatim"


def test_inline_code_keeps_its_brackets() -> None:
    assert clean_body("用 `items[0]` 取第一個，`m[1, 2]` 取一格 [1]。") == "用 `items[0]` 取第一個，`m[1, 2]` 取一格。"
    assert clean_body("``a`b[0]`` 完 [2]") == "``a`b[0]`` 完"
