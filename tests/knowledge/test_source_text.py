from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

from sai.attachments.extract import extract_pdf
from sai.attachments.models import AttachmentLimits
from sai.connectors.web.extract import extract_page, whole_page
from sai.knowledge.ingestion.stored import CollectionBusy
from sai.knowledge.library import Library
from tests.knowledge.test_library_delete import _serve
from tests.knowledge.test_sai683_import_edges import _held_by_another_program
from tests.knowledge.test_source_revisions import PAGES, _drop, _setup, _sid
from tests.test_living_004r1 import WS
from tests.test_runtime_chat_003b import make_pdf

UI = "http://127.0.0.1:5173"


@pytest.fixture
def served(monkeypatch, tmp_path: Path):
    from sai.runtime.core import SaiCore

    core = SaiCore(prefer_mock=True, development_mode=True, workspace_id=WS, persist_knowledge=False)
    core.library, core.collections = _setup(tmp_path)
    httpd, base = _serve(monkeypatch, core)
    yield core, core.collections, base
    httpd.shutdown()


def _text(base: str, source_id: str, headers: dict[str, str] | None = None, part: str = "/text") -> tuple[int, dict]:
    url = f"{base}/v1/library/sources/{urllib.parse.quote(source_id, safe='')}{part}"
    request = urllib.request.Request(url, headers={"Origin": UI} if headers is None else headers)
    try:
        with urllib.request.urlopen(request, timeout=30) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


def _files(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}


@pytest.mark.parametrize(("name", "fmt"), [("d/a.md", "markdown"), ("d/a.txt", "text")])
def test_a_text_upload_comes_back_byte_for_byte(served, tmp_path: Path, name: str, fmt: str):
    # What import normalises for search: line ends, trailing spaces, blank lines, a menu line at the top.
    stored = "\r\n登入\r\n\r\n\r\n\r\n# 標題  \r\n\r\n\t一。   \r\n\r\n\r\n\r\n二 e\u0301。\r\n\r\n".encode()
    _core, service, base = served
    sid = _sid(_drop(service, {name: stored})[name])
    before = _files(tmp_path)
    status, body = _text(base, sid)
    assert (status, body["format"], body["left_out"], body["cut"]) == (200, fmt, 0, False)
    assert body["text"].encode() == stored
    assert _files(tmp_path) == before


def test_a_pdf_gives_the_text_kept_at_import(served, tmp_path: Path):
    _core, service, base = served
    item = _drop(service, {"d/a.pdf": make_pdf(PAGES)})["d/a.pdf"]
    status, body = _text(base, _sid(item))
    stored = (tmp_path / "s" / item["run_id"] / "normalized.txt").read_text(encoding="utf-8")
    assert (status, body["format"], body["text"]) == (200, "pdf", stored)
    assert "staffing and hiring plans" in body["text"]
    assert (body["pages_without_text"], body["kept_at_import"]) == ([], False)


def _html(served, page: str) -> dict:
    _core, service, base = served
    status, body = _text(base, _sid(_drop(service, {"d/a.html": page.encode()})["d/a.html"]))
    assert (status, body["left_out"], body["cut"], body.get("kept_at_import", False)) == (200, 0, False, False)
    return body


def test_an_html_original_keeps_what_import_leaves_out(served, tmp_path: Path):
    main = [f"正文第{n}段，這一段寫在主要區塊裡面，字數夠多。" for n in range(16)]
    after = [f"附錄第{n}條，這一條寫在主要區塊外面，內容也很重要。" for n in range(30)]
    before = ["大標題在頁首", "選單", "是", "重複句。", "重複句。", "收起來的說明"]
    tags = [
        "<header><h1>{}</h1></header>",
        "<nav>{}</nav>",
        "<p>{}</p>",
        "<p>{}</p>",
        "<p>{}</p>",
        "<div hidden>{}</div>",
    ]
    rows = lambda lines: "".join(f"<p>{line}</p>" for line in lines)
    head = "".join(tag.format(text) for tag, text in zip(tags, before, strict=True))
    page = f"{head}<main>{rows(main)}</main><div>{rows(after)}</div><footer>頁尾簽名</footer><script>alert(1)</script>"
    body = _html(served, f"<html><head><title>網頁</title><style>p{{}}</style></head><body>{page}</body></html>")
    assert body["text"].split("\n\n") == ["# 大標題在頁首", *before[1:], *main, *after, "頁尾簽名"]
    assert body["format"] == "markdown"


def test_an_html_original_keeps_code_numbers_and_every_table_cell(served):
    code = "def f(a_b):\n    if a_b:\n        return 1"
    page = (
        "<p>1. 照\n  寫 a*b* &lt;i&gt;</p><p># 不是標題</p>"
        f"<pre>\n{code}\n</pre><ol start=3><li><p>第一步</p><li>第二步<ul><li>細項</li></ul></ol>"
        "<table><tr><th>欄</th></tr><tr><td>甲|乙</td><td>5</td></tr></table>"
        "<table><tr><td>丙</td><td>6</td></tr></table>"
    )
    assert _html(served, page)["text"].split("\n\n") == [
        r"1\. 照 寫 a\*b\* \<i\>",
        r"\# 不是標題",
        f"```\n{code}\n```",
        r"3\. 第一步",
        r"4\. 第二步",
        "- 細項",
        "| 欄 |  |\n| --- | --- |\n| 甲\\|乙 | 5 |",
        "|  |  |\n| --- | --- |\n| 丙 | 6 |",
    ]


def test_an_html_original_shows_the_text_its_scripts_hold(served):
    quote = "這一句話只寫在程式的資料裡面，畫面要跑過程式才看得到。"
    page = f"<p>開頭</p><script>const DATA = [['第一章', '{quote}'], ['第二章', '{quote[::-1]}']];</script>"
    text = _html(served, page)["text"]
    assert text.startswith("開頭\n\n") and quote in text


def test_an_original_too_big_to_draw_comes_as_plain_text_with_every_word(served):
    """A drawn table fills every row to its header's width, so 58 KB of these cells is four million (SAI-727)."""
    wide = f"<tr>{'<td>x</td>' * 2000}</tr>" + "<tr><td>y</td></tr>" * 2000
    code = "def f(a_b):\n    return r'\\*'"
    body = _html(served, f"<p>甲 a*b。</p><pre>{code}</pre><table>{wide}</table><p>結尾</p>")
    assert (body["format"], body["too_big_to_draw"]) == ("text", "table")
    blocks = body["text"].split("\n\n")
    assert blocks[:2] + blocks[3:] == ["甲 a*b。", f"```\n{code}\n```", "結尾"]
    assert blocks[2].split("\n") == ["|" + " x |" * 2000, *["| y |"] * 2000]


CODE = "".join(f'    "item_{n}": ["a_b", "c_{n}", "d"], "tag": "<x>",\n' for n in range(700))
IN_STEP = "".join(f"    {line}\n" for line in f"```json\n{CODE}```".splitlines())
CHAPTER = "## 一節\n\n" + ("一段普通的文字，字數夠多。" * 10 + "**重點**在此。\n\n") * 1100

PICTURE = "data:image/png;base64," + "iVBORw0KGgo+/A==" * 11_000


def _table(columns: int, rows: int) -> str:
    return "|" + " 甲 |" * columns + "\n|" + " --- |" * columns + "\n" + "| 1 |\n" * (rows - 1) + "\n"


@pytest.mark.parametrize(
    ("stored", "why"),
    [
        pytest.param(CHAPTER, "", id="chapter"),
        pytest.param(f"# 安裝\n\n1. 建立設定檔：\n\n{IN_STEP}\n2. 重新啟動。\n", "", id="code-in-a-numbered-step"),
        pytest.param(f"- ```bash\n  npm run x\n  ```\n\n## 輸出\n\n```\n{CODE}```\n", "", id="code-after-a-bullet"),
        pytest.param(f"範例：\n\n{CODE}\n## 說明\n", "", id="indented-code"),
        pytest.param("見 https://example.com/a 。\n\n" * 3000, "", id="links"),
        pytest.param("長" * 300_000, "", id="at-the-length-limit"),
        pytest.param("長" * 300_001, "length", id="over-the-length-limit"),
        pytest.param(f"# A\n\n![a]({PICTURE})\n\n## B\n\n![b]({PICTURE})\n", "", id="pictures-in-the-text"),
        pytest.param(
            f"# A\n\n![][a]\n\n## B\n\n![][b]\n\n[a]: <{PICTURE}>\n\n[b]: <{PICTURE}>\n", "", id="pictures-at-the-end"
        ),
        pytest.param(f"![a]({PICTURE})\n\n" + "長" * 300_001, "length", id="long-text-and-a-picture"),
        pytest.param(_table(50, 300), "", id="at-the-cell-limit"),
        pytest.param(_table(50, 301), "table", id="over-the-cell-limit"),
        pytest.param(_table(300, 301), "table", id="300-by-300"),
        pytest.param(_table(5, 100) * 31, "table", id="many-tables"),
        pytest.param(_table(300, 60).replace("\n", "\r"), "table", id="old-line-ends"),
        pytest.param(_table(300, 30).rstrip("\n") + "\n|-|\n" + "| 1 |\n" * 30, "table", id="rule-inside-a-table"),
    ],
)
def test_a_markdown_upload_is_plain_only_when_very_long_or_with_very_many_cells(served, stored: str, why: str):
    _core, service, base = served
    body = _text(base, _sid(_drop(service, {"d/a.md": stored.encode()})["d/a.md"]))[1]
    assert (body["format"], body["too_big_to_draw"]) == ("text" if why else "markdown", why)
    assert body["text"] == stored


def test_an_html_original_never_nests_and_never_leaves_a_mark_open(served):
    """The Markdown parser is slow on deep nesting and on many open marks, so the converter writes neither (SAI-727)."""
    marks = "&gt;" * 500 + "- " * 500 + "甲* " * 500 + "```"
    page = (
        f"<p>{marks}</p>{'<ul><li>甲' * 300}{'</ul>' * 300}{'<blockquote>' * 300}乙{'</blockquote>' * 300}<pre>``` 丙* "
    )
    blocks = _html(served, page)["text"].split("\n\n")
    assert blocks[0] == "\\>" * 500 + "\\- " * 500 + "甲\\* " * 500 + "\\`\\`\\`"
    assert blocks[1:] == [*["- 甲"] * 300, "> 乙", "````\n``` 丙*\n````"]


def test_a_pdf_names_its_pages_without_text(served):
    _core, service, base = served
    sid = _sid(_drop(service, {"d/mixed.pdf": make_pdf([PAGES[0], "", "", PAGES[1]])})["d/mixed.pdf"])
    assert _text(base, sid)[1]["pages_without_text"] == [2, 3]


@pytest.mark.parametrize("name", ["d/a.txt", "d/a.md", "d/a.html"])
def test_the_answer_says_when_the_stored_file_is_gone(served, name: str):
    core, service, base = served
    sid = _sid(_drop(service, {name: "<p>第一段 a*b。</p>\n".encode()})[name])
    assert _text(base, sid)[1]["kept_at_import"] is False
    service.original(core.workspace_id, core.library._find_source(sid).uri)[0].unlink()
    status, body = _text(base, sid)
    assert (status, body["kept_at_import"]) == (200, True)
    assert "第一段" in body["text"]


def test_the_answer_says_which_lines_import_left_out_and_when_a_pdf_was_cut(served, monkeypatch, tmp_path: Path):
    _core, service, base = served
    pages = [f"Quarterly report\n{page}\n{n}" for n, page in enumerate(PAGES, 1)]
    item = _drop(service, {"d/r.pdf": make_pdf(pages)})["d/r.pdf"]
    (tmp_path / "s" / item["run_id"] / "boilerplate.json").write_text('{"removed_lines": 3}', encoding="utf-8")
    whole = _text(base, _sid(item))[1]
    assert (whole["cut"], whole["left_out"]) == (False, 3)

    monkeypatch.setattr(
        "sai.attachments.extract.extract_pdf",
        lambda path, sha: extract_pdf(path, sha, AttachmentLimits(extract_max_chars=40)),
    )
    cut = _text(base, _sid(_drop(service, {"d/long.pdf": make_pdf([*PAGES, "One more page."])})["d/long.pdf"]))[1]
    assert cut["cut"] is True


def test_a_deleted_or_unknown_source_and_another_site_get_nothing(served, tmp_path: Path):
    core, service, base = served
    sid = _sid(_drop(service, {"d/a.txt": "一。\n".encode()})["d/a.txt"])
    assert _text(base, "source.nope") == (404, {"ok": False, "error": "not_found"})
    assert _text(base, sid, {})[0] == 403
    assert _text(base, sid, {"Origin": "http://evil.example"})[0] == 403
    core.library.delete(sid)
    assert _text(base, sid) == (404, {"ok": False, "error": "not_found"})
    other = _sid(_drop(service, {"d/b.txt": "二。\n".encode()})["d/b.txt"])
    core.library = Library("workspace.other", root=tmp_path / "other", staging_root=tmp_path / "s")
    assert _text(base, other) == (404, {"ok": False, "error": "not_found"})


@pytest.mark.parametrize(
    ("page", "shown"),
    [
        pytest.param(
            '<p>見<a href="https://example.com/a_b?x=1&amp;y=2">說明</a>和<a href="ch2.html">第二章</a>。</p>',
            r"見說明 (<https://example.com/a_b?x=1&y=2>)和第二章 (ch2\.html)。",
            id="after-the-words",
        ),
        pytest.param('<a href="https://example.com/">https://example.com/</a>', "<https://example.com/>", id="once"),
        pytest.param('<a href="mailto:a@example.com">a@example.com</a>', r"a\@example\.com", id="mail-once"),
        pytest.param(
            '<a href="#s1">第一節</a><a name="s1">錨</a><a href="javascript:go()">鈕</a><a href="data:text/plain,x">檔</a>',
            "第一節錨鈕檔",
            id="no-address-outside-the-page",
        ),
        pytest.param('<a href="b.html"><h3>題</h3><p>內文</p></a>', "### 題\n\n內文\n\n(b\\.html)", id="around-blocks"),
        pytest.param("<a href=1.html>一<a href=2.html>二", r"一 (1\.html)二 (2\.html)", id="never-closed"),
        pytest.param(
            '<table><tr><th>欄</th></tr><tr><td><a href="https://x.test/a|b">甲</a></td></tr></table>',
            "| 欄 |\n| --- |\n| 甲 (https\\:\\/\\/x\\.test\\/a\\|b) |",
            id="in-a-table",
        ),
        pytest.param(
            "<table><tr><td><a href=1.html>甲<td>乙<tr><td><a href=2.html>丙</table><p>後</p>",
            "|  |  |\n| --- | --- |\n| 甲 (1\\.html) | 乙 |\n| 丙 (2\\.html) |\n\n後",
            id="never-closed-in-a-table",
        ),
        pytest.param(
            "<a href=1.html><table><tr><td>甲<td>乙</table></a>",
            "|  |  |\n| --- | --- |\n| 甲 | 乙 |\n\n(1\\.html)",
            id="around-a-table",
        ),
        pytest.param(
            '<pre>x = <a href="str.html">str</a>(1)</pre><p>後</p>',
            "```\nx = str(1)\n```\n\nstr (str\\.html)\n\n後",
            id="below-the-code",
        ),
    ],
)
def test_an_html_original_shows_the_address_of_a_link(served, page: str, shown: str):
    assert _html(served, page)["text"] == shown


@pytest.mark.parametrize(
    "picture",
    [
        '<img srcset="a.png 1x, b.png 2x" alt="圖一">',
        '<img src="data:image/gif;base64,R0lGOD" srcset=" a.png 1x" alt="圖一">',
        '<picture><source srcset="a.png 400w, b.png"><source srcset="c.webp"><img alt="圖一"></picture>',
        '<img srcset="data:image/png;base64,AA,A= 1x, a.png 2x" alt="圖一">',
        '<img srcset="data:image/png;base64,AAA, a.png" alt="圖一">',
        '<picture><source srcset="data:image/png;base64,AAA 1x"><source srcset="a.png"><img alt="圖一"></picture>',
    ],
)
def test_an_html_original_names_a_picture_that_has_only_a_srcset(served, picture: str):
    page = f'<p>前{picture}後</p><p><img src="d.png" srcset="e.png 2x"><img alt="無"></p>'
    assert _html(served, page)["text"].replace("\\", "") == "前 [圖：圖一](a.png) 後\n\n[圖：](d.png) [圖：無]"


@pytest.mark.parametrize(
    ("attrs", "marks"),
    [
        ("", "1 2 3 4"),
        ('type="a"', "a b c d"),
        ('type="A" start="26"', "Z AA AB AC"),
        ('type="i" start="3"', "iii iv v vi"),
        ('type="I" start="1998"', "MCMXCVIII MCMXCIX MM MMI"),
        ('type="a" start="0"', "0 a b c"),
        ("reversed", "4 3 2 1"),
        ('reversed type="i"', "iv iii ii i"),
        ('reversed start="10"', "10 9 8 7"),
    ],
)
def test_a_numbered_list_keeps_the_marks_of_the_page(served, attrs: str, marks: str):
    page = f"<ol {attrs}><li>項<li>項<ul><li>細</ul><li><p>項</p><li>項</ol><p>完</p>"
    lines = _html(served, page)["text"].split("\n\n")
    assert [line for line in lines if line != "- 細"] == [*[f"{m}\\. 項" for m in marks.split()], "完"]


def test_a_list_item_with_its_own_number_or_type_keeps_it(served):
    page = "<ol reversed><li>一<li value=9>二<li type=a>三</ol><table><tr><td><ol reversed><li>甲<li>乙</ol></td></tr></table>"
    text = _html(served, page)["text"]
    assert text.startswith("3\\. 一\n\n9\\. 二\n\nh\\. 三\n\n") and "2\\. 甲 1\\. 乙" in text


@pytest.mark.parametrize(
    ("page", "hidden"),
    [
        ("<p>甲</p>", False),
        ("<div hidden>乙</div>", True),
        ('<p style="color:red; DISPLAY : none">乙</p>', True),
        ("<template><p>乙</p></template>", True),
        ("<dialog>乙</dialog>", True),
        ("<dialog open>乙</dialog>", False),
        ("<div hidden> <script>const a = '乙';</script></div>乙", False),
        ("<div hidden><div></div></div>乙", False),
        ("<p hidden><p>乙</p>", False),
        ("<p hidden><div>乙</div>", False),
        ("<ul><li hidden><li>乙</ul>", False),
        ('<span aria-hidden="true">乙</span><input hidden>乙', False),
        ('<p style="--display:none">乙</p>', False),
        ("<pre hidden>乙</pre>", True),
        # End tags left out: the parent ends the hidden element.
        ("<ul><li hidden></ul><p>乙</p>", False),
        ("<table><tr style='display:none'><td></table><p>乙</p>", False),
        ("<table><tr><td style='display:none'></table><p>乙</p>", False),
        ("<table><tr hidden><td><tr><td>乙</table>", False),
        ("<table><tbody hidden><tr><td><tbody><tr><td>乙</table>", False),
        ("<select><option hidden></select><p>乙</p>", False),
        ("<select><option hidden><option>乙</select>", False),
        ("<dl><dt hidden><dd>乙</dl>", False),
        ("<dl><dd hidden><dt>乙</dl>", False),
        ("<div><p hidden></div>乙", False),
        ("<div><p hidden><span></div>乙", False),
        ("<p hidden><hr>乙", False),
        ("<ul><li hidden>乙</ul>", True),
        ("<table><tr><td hidden>乙</table>", True),
        # What is opened inside does not end it.
        ("<li hidden><ul><li>乙</li></ul></li>", True),
        ("<ul><li hidden><ul><li></ul>乙</ul>", True),
        ("<table><tr hidden><td><table><tr><td>乙</td></tr></table></td></tr></table>", True),
        ("<table><tr><td hidden><table><tr><td></td></tr></table>乙</table>", True),
        ("<dl><dt hidden><dl><dd>乙</dl></dl>", True),
        ("<p hidden><button>乙</button></p>", True),
        ("<p hidden><select><option>乙</select></p>", True),
        ("<p hidden><button><div></div></button>乙</p>", True),
        ("<p hidden>一<br>乙</p>", True),
        # An end tag that ends nothing, or not across a block or a cell.
        ("<div hidden></b></p></section>乙</div>", True),
        ("<b><div hidden></b>乙</div>", True),
        ("<div><table><tr><td hidden></div>乙</table></div>", True),
        ("<template><table><tr><td></template>乙", False),
    ],
)
def test_only_an_html_original_with_hidden_text_says_so(served, page: str, hidden: bool):
    assert _html(served, f"<p>前面的一段。</p>{page}")["hidden_text"] is hidden


def test_a_text_original_has_no_hidden_text(served):
    _core, service, base = served
    assert _text(base, _sid(_drop(service, {"d/a.md": b"<div hidden>a</div>"})["d/a.md"]))[1]["hidden_text"] is False


@pytest.mark.parametrize(
    "script", ["<script src=x />", "<script/>", "<svg><path/></svg><script src=x />", "<div><script src=x /></div>"]
)
def test_text_after_a_self_closed_script_stays_out_as_in_a_browser(script: str):
    quote = "這一句話只寫在沒有關上的程式標籤後面，瀏覽器不會顯示它。"
    page = f"<p>前面的一段。</p>{script}<p>{quote}</p>const a = ['{quote}'];"
    for rest, shown in (("", False), ("</script><p>最後</p>", True)):
        for text in (extract_page(page + rest, document=True).text, *whole_page(page + rest)[:2]):
            assert "前面的一段。" in text and ("最後" in text) is shown
            assert quote not in text or script == "<script/>", text


def test_text_in_a_script_with_a_file_is_still_imported():
    code = "const a = [{t: '這一句完整的話寫在程式裡。'}, {t: '這裡是另一句完整的話。'}];"
    page = f"<p>前面的一段。</p><script src=x>{code}</script>"
    with_code, without = (extract_page(p, document=True) for p in (page, page.replace("src=x", "src=x /")))
    assert "這一句完整的話寫在程式裡。" in with_code.text and "這一句" not in without.text
    assert "這一句完整的話寫在程式裡。" in whole_page(page)[1]


@pytest.mark.parametrize("open_drawing", ["<noscript><svg></noscript>", "<noscript><svg><svg></svg></noscript>"])
def test_a_drawing_left_open_in_a_noscript_ends_with_it(open_drawing: str):
    quote = "這一句話只寫在沒有關上的程式標籤後面，瀏覽器不會顯示它。"
    page = (
        f"<p>前面的一段。</p>{open_drawing}<p>中間的一段。</p><script src=x /><p>{quote}</p></script><p>最後一段。</p>"
    )
    for text in (extract_page(page, document=True).text, *whole_page(page)[:2]):
        assert "中間的一段。" in text and "最後一段。" in text and quote not in text, text


def test_a_drawing_left_open_in_a_noscript_does_not_end_the_drawing_around_it():
    page = "<svg><noscript><svg></noscript><script href=x /><text>圖說</text></svg><p>後面</p>"
    assert whole_page(page)[1] == "圖說\n\n後面"


def test_a_noscript_left_open_in_a_drawing_ends_with_the_drawing():
    page = "<svg><noscript><text>圖說</text></svg><p>後面的一段。</p>"
    assert extract_page(page, document=True).text == extract_page(page).text == "後面的一段。"


def test_a_drawing_closed_in_a_noscript_does_not_close_the_drawing_around_it():
    page = "<svg><noscript><svg></svg></noscript><script href=x /><text>圖說</text></svg><p>後面</p>"
    assert whole_page(page)[1] == "圖說\n\n後面"


@pytest.mark.parametrize(
    "hidden",
    [
        "<noscript><script src=x /></noscript>",
        "<noscript><noscript>不</noscript>",
        "<noscript><script>不</noscript>",
        "<noscript><!-- 不</noscript>",
        "<noscript><textarea>不</noscript>",
        "<noscript/>不</noscript>",
        "<div hidden><noscript><script src=x /></noscript></div>",
    ],
)
def test_the_text_after_a_noscript_is_kept_whatever_the_noscript_leaves_open(hidden: str):
    page = f"<p>前面的一段。</p>{hidden}<p>後面的一段。</p>"
    for text in (extract_page(page, document=True).text, extract_page(page).text, whole_page(page)[1]):
        assert text == "前面的一段。\n\n後面的一段。"


@pytest.mark.parametrize(
    "page",
    [
        "<p>前面</p><svg><path d=M0/><p>後面</p>",
        "<p>前面</p><svg><g><text>圖說</text><div>後面</div>",
        "<p>前面</p><div><svg><g></div>後面",
        "<p>前面</p><b><svg></b>後面",
        "<p>前面</p><svg><font color=red>後面</font>",
        "<p>前面</p><math><mi>x</math><p>後面</p>",
        "<p>前面</p><math><mrow><p>後面</p>",
        "<p>前面</p><table><tr><td><svg><td>圖</td></table><p>後面</p>",
        "<p>前面</p><svg><style>.a{}<p>後面</p>",
        "<p>前面</p><form><svg></form><iframe/><p>後面</p>",
    ],
)
def test_the_text_after_a_drawing_left_open_is_kept_as_in_a_browser(page: str):
    for text in (extract_page(page, document=True).text, extract_page(page).text, whole_page(page)[1]):
        assert text.startswith("前面") and text.endswith("後面"), text


@pytest.mark.parametrize(
    "page",
    [
        "<p>前面</p><svg><section>圖說</section>",
        "<p>前面</p><svg><foreignObject><p>圖說</p>",
        "<p>前面</p><svg></body>圖說",
    ],
)
def test_a_drawing_left_open_goes_on_where_a_browser_draws_on(page: str):
    for text in (extract_page(page, document=True).text, extract_page(page).text):
        assert text == "前面"


@pytest.mark.parametrize("frame", ["<iframe src=x>", "<iframe/>", "<iframe><!-- ", "<div><iframe></div>"])
def test_the_text_in_an_iframe_is_not_imported(frame: str):
    page = f"<p>前面</p>{frame}<p>瀏覽器不顯示的字</p>"
    for read in (
        lambda p: extract_page(p, document=True).text,
        lambda p: extract_page(p).text,
        lambda p: whole_page(p)[1],
    ):
        assert read(page) == "前面"
        assert read(f"{page}</iframe><p>後面</p>") == "前面\n\n後面"


@pytest.mark.parametrize(
    "drawing",
    [
        "<svg><noscript>",
        "<svg><g><noscript><path/></g>",
        "<div><svg><noscript></div>",
        "<svg><iframe>",
        "<math><noscript>",
    ],
)
def test_a_noscript_left_open_in_a_drawing_hides_nothing_after_the_drawing(drawing: str):
    page = f"<p>前面</p>{drawing}<p>中間</p><p>後面</p>"
    for text in (extract_page(page, document=True).text, extract_page(page).text, whole_page(page)[1]):
        assert text == "前面\n\n中間\n\n後面"


@pytest.mark.parametrize("before", ["\x01", " \x01\t", "\x1f \x0b", "&#9;\x02"])
def test_a_link_to_code_behind_control_characters_shows_no_address(before: str):
    page = f'<p><a href="{before}javascript:go()">鈕</a><a href="{before}https://example.com/">站</a></p>'
    assert whole_page(page)[:2] == ("鈕站 (<https://example.com/>)", "鈕站 (https://example.com/)")


def test_the_plain_text_of_an_original_has_its_addresses_without_angle_brackets():
    page = (
        '<p>見<a href="https://example.com/a_b">說明</a>，寫信到<a href="mailto:a@example.com">信箱</a>。a &lt;b&gt; c</p>'
        '<pre>x = <a href="https://example.com/s">str</a> &lt;y&gt;</pre>'
    )
    plain = "見說明 (https://example.com/a_b)，寫信到信箱 (mailto:a@example.com)。a <b> c"
    assert whole_page(page)[1] == f"{plain}\n\n```\nx = str <y>\n```\n\nstr (https://example.com/s)"


def test_a_self_closed_script_in_a_drawing_ends_at_once():
    page = "<svg><script href=x /><text>圖說</text></svg><p>後面</p>"
    assert whole_page(page)[1] == "圖說\n\n後面"
    assert extract_page(page, document=True).text == "後面"


DEEP = 20_000


@pytest.mark.parametrize(
    "page",
    [
        pytest.param("<noscript>" * DEEP + "</noscript>" * DEEP, id="noscript"),
        pytest.param("<noscript>" * DEEP + "</p>" * DEEP, id="noscript-and-other-end-tags"),
        pytest.param("<svg>" + "<g>" * DEEP + "</i>" * DEEP + "</svg>", id="drawing"),
        pytest.param("<a href=b.html>甲" * DEEP, id="links"),
        pytest.param("<ol reversed><li>甲" * DEEP + "</ol>" * DEEP, id="reversed-lists"),
        pytest.param("<div hidden>" * DEEP + "</div>" * DEEP, id="hidden"),
        pytest.param("<li hidden><ul><li>甲" * DEEP + "</b></li>" * DEEP, id="hidden-items"),
        pytest.param("<p hidden>甲" * DEEP + "<b hidden><td>" * DEEP + "</p>" * DEEP, id="hidden-paragraphs"),
        pytest.param("<img srcset='" + "," * DEEP + "'>" + "<picture><source srcset='a 1x'>" * DEEP, id="srcset"),
        pytest.param("<script src=x />" * DEEP, id="scripts"),
        pytest.param("<svg><p>" * DEEP + "</p>" * DEEP, id="drawings-left-open"),
        pytest.param("<svg><foreignObject><div>" * DEEP + "</g>" * DEEP + "</svg>" * DEEP, id="html-in-drawings"),
    ],
)
def test_twenty_thousand_nested_tags_are_read_in_linear_time(page: str):
    for read in (lambda html: extract_page(html, document=True), whole_page):
        spent = []
        for _ in range(3):  # the best of three: other work on the machine can slow one
            start = time.process_time()
            read(page)
            spent.append(time.process_time() - start)
        assert min(spent) <= 3  # an idle machine needs under 1; closing tags one by one took 7 to 51


@pytest.mark.parametrize("part", ["", "/text", "/original", "/passage?segment_id=s", "/delete", "/refine"])
@pytest.mark.parametrize("bad", ["a\0b", "a" * 5000, "字" * 200])
def test_an_id_no_file_can_have_is_not_found(served, part: str, bad: str):
    assert _text(served[2], f"source.ingest.{bad}", part=part) == (404, {"ok": False, "error": "not_found"})


@pytest.mark.parametrize("part", ["", "/text", "/original", "/passage?segment_id=s", "/delete", "/refine"])
@pytest.mark.parametrize("slash", ["{}/", "/{}"])
def test_an_id_with_a_slash_at_its_end_is_not_that_source(served, part: str, slash: str):
    _core, service, base = served
    sid = _sid(_drop(service, {"d/a.txt": "一。\n".encode()})["d/a.txt"])
    assert _text(base, slash.format(sid), part=part) == (404, {"ok": False, "error": "not_found"})


def test_a_held_import_record_is_busy_and_not_a_missing_original(served, monkeypatch):
    core, service, base = served
    item = _drop(service, {"d/a.md": "# 一\n".encode()})["d/a.md"]
    sid = _sid(item)
    uri = core.library._find_source(sid).uri
    record = service._state_path(uri.removeprefix("collection:").partition("/")[0])
    service._parsed.clear()
    with monkeypatch.context() as held:
        _held_by_another_program(held, record)
        answers = [_text(base, sid, part=part) for part in ("/text", "/original")]
        page = _text(base, sid, part="")[1]["source"]
        with pytest.raises(CollectionBusy):
            service.original(core.workspace_id, uri)
    assert [(status, body["error"]) for status, body in answers] == [(503, "collection_busy")] * 2
    assert (page["original"]["file"], page["original"]["markdown"]) == (True, True)
    assert _text(base, sid)[1]["text"] == "# 一\n"


def test_a_source_page_carries_no_field_for_pictures_no_screen_shows(served):
    _core, service, base = served
    sid = _sid(_drop(service, {"d/a.html": b"<p>a</p><img src=b.png>"})["d/a.html"])
    assert "figures" not in _text(base, sid, part="")[1]["source"]
