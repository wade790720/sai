from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

from sai.attachments.extract import extract_pdf
from sai.attachments.models import AttachmentLimits
from sai.knowledge.library import Library
from tests.knowledge.test_library_delete import _serve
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


def _text(base: str, source_id: str, headers: dict[str, str] | None = None) -> tuple[int, dict]:
    url = f"{base}/v1/library/sources/{urllib.parse.quote(source_id, safe='')}/text"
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
