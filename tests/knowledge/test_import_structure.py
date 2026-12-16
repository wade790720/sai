"""Imported pages and files keep their structure: article headers, whole tables, whole code blocks."""

from __future__ import annotations

from sai.connectors.web.extract import extract_page
from sai.knowledge.ingestion.normalize import normalize_text
from sai.knowledge.ingestion.segment import segment_text

ARTICLE = """<html><body>
<header><a href="/">SITE_BANNER</a></header>
<article><header><h1>Steeping green tea</h1><p>By Lin, spring 2026</p></header>
<p>Green tea steeps for two minutes at 75 C, then the leaves come out of the pot.</p>
<p>Hotter water or a longer steep draws out the bitter notes, so a thermometer and a timer pay for themselves
within a week, and the second steep can run a little longer than the first.</p></article>
<footer>FOOTER_TEXT</footer>
</body></html>"""

TABLE = """<html><body><h2>Stock levels</h2>
<table>
  <tr><th>Item</th><th>Units</th></tr>
  <tr><td>Kettle</td><td>120</td></tr>
  <tr><td>Toaster</td><td>45</td></tr>
</table>
<p>Counted on Monday.</p></body></html>"""

CODE_MD = """# Setup

Run the script below.

```python
# load the settings
settings = load()

# start the server
serve(settings)
```

## After
The server listens on port 8080.
"""


def _segments(text: str) -> list[tuple[str | None, str]]:
    return [(s.heading, s.text) for s in segment_text(normalize_text(text), source_ref="t")]


def test_heading_inside_an_article_header_is_kept_and_the_page_header_is_not():
    for document in (True, False):
        text = extract_page(ARTICLE, document=document).text
        assert "Steeping green tea" in text and "By Lin, spring 2026" in text
        assert "SITE_BANNER" not in text and "FOOTER_TEXT" not in text
    assert "# Steeping green tea" in extract_page(ARTICLE, document=True).text.splitlines()


def test_a_table_is_one_paragraph_and_one_segment():
    text = extract_page(TABLE, document=True).text
    assert "| Item | Units |\n| --- | --- |\n| Kettle | 120 |\n| Toaster | 45 |" in text
    assert _segments(text) == [
        ("Stock levels", "| Item | Units |\n| --- | --- |\n| Kettle | 120 |\n| Toaster | 45 |"),
        ("Stock levels", "Counted on Monday."),
    ]


def test_a_code_fence_is_one_segment_and_its_comments_are_no_headings():
    code = "```python\n# load the settings\nsettings = load()\n\n# start the server\nserve(settings)\n```"
    assert _segments(CODE_MD) == [
        ("Setup", "Run the script below."),
        ("Setup", code),
        ("After", "The server listens on port 8080."),
    ]


def test_an_unclosed_fence_runs_to_the_end_of_the_text():
    assert _segments("Intro.\n\n~~~\n# not a heading\n\nstill code\n") == [
        (None, "Intro."),
        (None, "~~~\n# not a heading\n\nstill code"),
    ]


def test_an_inline_triple_backtick_span_opens_no_code_block():
    text = "# A\n\n```x``` is inline code.\n\n# B\n\nBody B.\n\n# C\n\nBody C.\n"
    assert _segments(text) == [("A", "```x``` is inline code."), ("B", "Body B."), ("C", "Body C.")]


def test_a_longer_fence_is_not_closed_by_a_shorter_inner_one():
    block = "````md\n```py\n# comment\n```\n````"
    assert _segments(f"# A\n\n{block}\n\n# B\n\nx\n") == [("A", block), ("B", "x")]
