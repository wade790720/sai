from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
import yaml

from sai.connectors.web.extract import extract_page
from sai.knowledge.ingestion import IngestionError, IngestionRequest, IngestionRunStatus, run_ingestion
from sai.knowledge.models import KnowledgeScope, KnowledgeScopeKind
from tests.test_runtime_chat_003b import make_pdf, scanned_pdf

DEST = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id="workspace.local-default")

HTML = """<!doctype html><html lang="zh-Hant"><head><title>Flash sale notes</title>
<style>.x { color: red }</style><script>var secret = "SCRIPT_TEXT";</script></head>
<body>
<nav><a href="/">NAV_LINK home</a></nav>
<h1>Flash sale playbook</h1>
<p>This page explains how the team runs a flash sale from planning to review, step by step.</p>
<h2>Stock levels</h2>
<table>
  <tr><th>Item</th><th>Units</th></tr>
  <tr><td>Kettle</td><td><p>120</p></td></tr>
  <tr><td>Toaster</td><td>45</td></tr>
</table>
<h3>Checklist</h3>
<ul><li>Confirm prices</li><li>Brief the support team</li></ul>
<p>Before launch: <img src="img/banner.jpg" alt="活動橫幅"></p>
<figure><img src="../shared/chart.png" alt="Sales chart"><figcaption>Last year</figcaption></figure>
<img src="data:image/png;base64,AAAA" alt="inline">
<footer>FOOTER_TEXT</footer>
</body></html>
"""


def _req(path: Path, run_id: str) -> IngestionRequest:
    return IngestionRequest(source_path=str(path), requested_destination_scope=DEST, run_id=run_id)


def test_document_mode_keeps_structure_and_drops_chrome():
    page = extract_page(HTML, document=True)
    text = page.text
    assert "# Flash sale playbook" in text.splitlines()
    assert "## Stock levels" in text.splitlines()
    assert "### Checklist" in text.splitlines()
    assert "| Item | Units |\n| --- | --- |\n| Kettle | 120 |\n| Toaster | 45 |" in text
    assert "- Confirm prices" in text and "- Brief the support team" in text
    assert "[圖：活動橫幅](img/banner.jpg)" in text
    assert "[圖：Sales chart](../shared/chart.png)" in text
    assert "[圖：inline]" in text and "base64" not in text
    for gone in ("SCRIPT_TEXT", "color: red", "NAV_LINK", "FOOTER_TEXT"):
        assert gone not in text
    assert page.images == [{"src": "img/banner.jpg", "alt": "活動橫幅"}, {"src": "../shared/chart.png", "alt": "Sales chart"}]


def test_web_mode_unchanged_by_document_option():
    page = extract_page(HTML)
    assert "## Flash sale playbook" in page.text
    assert "[圖：" not in page.text and page.images == []


def test_html_source_is_staged_not_active(tmp_path: Path):
    src = tmp_path / "notes.html"
    src.write_text(HTML, encoding="utf-8")
    run = run_ingestion(_req(src, "html-001"), staging_root=tmp_path / "staging")
    assert run.status == IngestionRunStatus.STAGED
    assert run.staging_scope.kind == KnowledgeScopeKind.STAGING
    assert run.source is not None and run.artifact_dir is not None
    assert run.source.source_type.value == "HTML"
    assert [i["src"] for i in run.source.images] == ["img/banner.jpg", "../shared/chart.png"]
    art = Path(run.artifact_dir)
    normalized = (art / "normalized.txt").read_text(encoding="utf-8")
    assert "| Kettle | 120 |" in normalized and "SCRIPT_TEXT" not in normalized
    bundle = yaml.safe_load((art / "staged_bundle.yaml").read_text(encoding="utf-8"))
    assert bundle["scope"]["kind"] == "staging"
    assert bundle["sources"][0]["metadata"]["images"] == run.source.images
    assert json.loads((art / "source.json").read_text(encoding="utf-8"))["images"] == run.source.images


def test_text_pdf_is_staged(tmp_path: Path):
    src = tmp_path / "report.pdf"
    src.write_bytes(make_pdf(["Quarterly report. Revenue grew in every region.",
                              "Page two covers staffing and hiring plans."]))
    run = run_ingestion(_req(src, "pdf-001"), staging_root=tmp_path / "staging")
    assert run.status == IngestionRunStatus.STAGED
    assert run.source is not None and run.artifact_dir is not None
    assert run.source.source_type.value == "PDF"
    normalized = Path(run.artifact_dir, "normalized.txt").read_text(encoding="utf-8")
    assert "Revenue grew in every region" in normalized and "staffing and hiring" in normalized


def test_scanned_pdf_is_unreadable_and_not_staged(tmp_path: Path):
    src = tmp_path / "scan.pdf"
    src.write_bytes(scanned_pdf())
    staging = tmp_path / "staging"
    with pytest.raises(IngestionError) as info:
        run_ingestion(_req(src, "scan-001"), staging_root=staging)
    assert info.value.code == "pdf_no_text_layer"
    assert str(info.value) == "掃描檔，需要 OCR"
    assert not (staging / "scan-001").exists()


def test_broken_pdf_reports_a_code(tmp_path: Path):
    src = tmp_path / "broken.pdf"
    src.write_text("%PDF-1.4 fake", encoding="utf-8")
    with pytest.raises(IngestionError) as info:
        run_ingestion(_req(src, "broken-001"), staging_root=tmp_path / "staging")
    assert info.value.code == "pdf_invalid"


def test_document_mode_reads_template_content_and_its_images():
    html = ("<html><body><main><article><h3>Card</h3><template><h4>Detail</h4><ul><li>Step one</li></ul>"
            '<img src="img/p0_01.jpg" alt="first step"></template></article></main></body></html>')
    page = extract_page(html, document=True)
    assert "- Step one" in page.text and "[圖：first step](img/p0_01.jpg)" in page.text
    assert page.images == [{"src": "img/p0_01.jpg", "alt": "first step"}]
    assert "Step one" not in extract_page(html).text


LONG_BODY = "<p>" + "這一段是前一節的內文。" * 4 + "</p>"


@pytest.mark.parametrize("html", [
    "<section><p>第 2 章</p><h2>烘焙</h2><p>內文。</p></section>",
    "<section><div><span>第 2 章</span><h2>烘焙</h2></div><p>內文。</p></section>",
    "<div><p>第 2 章</p><h2>烘焙</h2><p>內文。</p></div>",
    "<div><div>7</div><div>第 2 章</div><h2>烘焙</h2><p>內文。</p></div>",
    "<section><p>第 2 章</p><h2></h2><h2>烘焙</h2><p>內文。</p></section>",
    "<ul><li><article><p>第 2 章</p><h2>烘焙</h2><p>內文。</p></article></li></ul>",
    "<div><p><br/>第 2 章</p><h2>烘焙</h2><p>內文。</p></div>",
])
def test_a_label_above_a_heading_in_its_container_follows_the_heading(html: str):
    text = extract_page(f"<body><h2>備料</h2>{LONG_BODY}{html}</body>", document=True).text
    assert text.split("\n\n")[2:] == ["## 烘焙", "第 2 章", "內文。"]


@pytest.mark.parametrize("html", [
    "<p>短短一行</p><h2>烘焙</h2>",
    "<div><p>一句話的結尾。</p><h2>烘焙</h2></div>",
    "<div><ul><li>最後一項</li></ul><h2>烘焙</h2></div>",
    f"<div>{LONG_BODY}<h2>烘焙</h2></div>",
    "<h2>費用</h2><div><p>每月 300 元</p><h2>烘焙</h2></div>",
    "<section><p>短短一行</p></section><h2>烘焙</h2>",
    "<div><ul><li><p>麵粉</p></li><li><p>砂糖</p></li></ul><h2>烘焙</h2></div>",
    "<section><blockquote><p>引言一句</p></blockquote><h2>烘焙</h2></section>",
    "<section><pre>npm install foo</pre><h2>烘焙</h2></section>",
    "<section><dl><dt>名稱<dd><p>麵粉</p></dl><h2>烘焙</h2></section>",
    "<h1>費用</h1><section><p>每月 300 元</p><h2>烘焙</h2></section>",
    "<div>總計 500 元<h2>烘焙</h2></div>",
])
def test_other_text_above_a_heading_stays_where_it_is(html: str):
    text = extract_page(f"<body><h2>備料</h2>{LONG_BODY}{html}</body>", document=True).text
    assert text.endswith("## 烘焙")


def test_a_card_under_a_higher_heading_keeps_its_label_and_a_div_with_two_headings_is_no_card():
    card = "<div><p>第 13 章</p><h3>烘焙</h3><p>內文。</p></div>"
    two = "<div><p>更新日期 2026-01-01</p><h3>安裝</h3><p>步驟。</p><div><h3>設定</h3></div><p>結束。</p></div>"
    text = extract_page(f"<body><h2>備料</h2>{LONG_BODY}{card}{two}{card}</body>", document=True).text
    kept = ["### 烘焙", "第 13 章", "內文。"]
    assert text.split("\n\n")[2:] == [*kept, "更新日期 2026-01-01", "### 安裝", "步驟。", "### 設定", "結束。", *kept]


@pytest.mark.parametrize("html, document", [
    ("<div>" * 20000 + "</b>" * 20000, False),
    ("<div>" * 20000 + "</section>" * 20000, True),
    ("<div>" * 20000 + "<p>x1</p>" + "<h2></h2>" * 20000, True),
], ids=["web page", "end tags", "headings"])
def test_many_unclosed_tags_parse_in_linear_time(html: str, document: bool):
    started = time.process_time()
    extract_page(html, document=document)
    assert time.process_time() - started < 5
