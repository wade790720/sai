"""Readable text from one HTML page (RUNTIME-CHAT-002), stdlib only.

A whole DOM wastes a model's context and invites it to summarize the menu,
so this keeps the article and drops layout, scripts and hidden nodes.

document=True (local HTML files for Knowledge intake) reads <template>, keeps
heading levels ('#'..'######'), a table as one block of pipe rows, a short label above a heading
in the heading's own container after that heading, and images as
'[圖：alt](src)', each listed on ExtractedPage.images as {src, alt}. Text kept in
JavaScript data follows the page text (script_data.py); no code runs.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import NamedTuple, Optional

from sai.connectors.web.script_data import read_scripts

MAX_TEXT_CHARS = 60_000

_ALWAYS_SKIP = frozenset({"script", "style", "noscript", "svg", "template", "canvas", "object", "embed", "math"})
_LAYOUT_SKIP = frozenset({"nav", "header", "footer", "aside", "form", "button", "select", "iframe", "dialog", "menu"})
_VOID = frozenset({"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"})
_BLOCK = frozenset(
    {
        "p", "div", "section", "article", "main", "li", "ul", "ol", "br", "tr", "table", "blockquote", "pre",
        "figcaption", "figure", "dd", "dt", "dl", "hr", "address", "h1", "h2", "h3", "h4", "h5", "h6", "td", "th",
    }
)
#: A heading names the whole of these, so a label before it belongs to it. A div may also hold body text.
_NAMED_BY_HEADING = frozenset({"section", "article", "header"})
_BODY_TEXT = frozenset({"ul", "ol", "li", "dl", "dt", "dd", "blockquote", "pre"})
_CONTAINERS = _NAMED_BY_HEADING | _BODY_TEXT | {"div", "main"}
MAX_LABEL_CHARS = 40
_NOT_A_LABEL = re.compile(r"#{1,6} |- |> |\||\[圖|.*[。．.!！?？;；:：,，、…]$", re.S)
_HEADINGS = frozenset({"h1", "h2", "h3", "h4", "h5", "h6"})
_WS = re.compile(r"[ \t\r\f\v 　]+")


@dataclass
class ExtractedPage:
    text: str
    title: Optional[str] = None
    site_name: Optional[str] = None
    description: Optional[str] = None
    byline: Optional[str] = None
    language: Optional[str] = None
    canonical_url: Optional[str] = None
    total_chars: int = 0
    truncated: bool = False
    method: str = "html"
    warnings: list[str] = field(default_factory=list)
    images: list[dict[str, str]] = field(default_factory=list)
    #: Characters of prose left in scripts (document=True).
    unread_chars: int = 0


@dataclass
class _Container:
    tag: str
    blocks_before: int
    starts_with_named_container: bool
    has_text_without_element: bool = False


class _MovedLabels(NamedTuple):
    heading_index: int
    count: int
    heading_level: int
    open_containers: int


class _Parser(HTMLParser):
    def __init__(self, skip: frozenset[str], document: bool = False) -> None:
        super().__init__(convert_charrefs=True)
        self.skip = skip
        self.document = document
        self.images: list[dict[str, str]] = []
        self.scripts: list[tuple[str, list[str]]] = []
        self.ids: list[str] = []
        self.row: Optional[list[bool]] = None
        self.table_rows = 0
        self.skip_stack: list[str] = []
        self.main_depth = 0
        self.main_tag: Optional[str] = None
        self.in_title = False
        self.title = ""
        self.meta: dict[str, str] = {}
        self.lang: Optional[str] = None
        self.canonical: Optional[str] = None
        self.blocks: list[tuple[str, bool]] = []
        self.buf: list[str] = []
        self.prefix = ""
        self.has_article = False
        self.has_main = False
        self.containers: list[_Container] = []
        self.open_containers: Counter[str] = Counter()
        self.inline_depth = 0
        self.body_end = 0
        self.heading_level = 0
        self.moved_in_open_divs: list[_MovedLabels] = []
        self.labels: list[tuple[str, bool]] = []
        self.labels_in_div = 0

    def _open_container(self, tag: str) -> None:
        start = len(self.blocks)
        outer = self.containers[-1] if self.containers else None
        named = tag in _NAMED_BY_HEADING or (
            outer is not None and outer.blocks_before == start and outer.starts_with_named_container)
        self.containers.append(_Container(tag, start, named))
        self.open_containers[tag] += 1
        self.inline_depth = 0

    def _close_container(self, tag: str) -> None:
        while self.open_containers[tag]:
            closed = self.containers.pop()
            self.open_containers[closed.tag] -= 1
            if closed.tag in _BODY_TEXT and len(self.blocks) > closed.blocks_before:
                self.body_end = len(self.blocks)
            if closed.tag == tag:
                break
        while self.moved_in_open_divs and self.moved_in_open_divs[-1].open_containers > len(self.containers):
            self.moved_in_open_divs.pop()
        self.inline_depth = 0

    def _return_labels(self, level: int) -> None:
        """A div with a second heading of the same or a higher level is no card: its first line is body text."""
        while self.moved_in_open_divs and self.moved_in_open_divs[-1].heading_level >= level:
            moved = self.moved_in_open_divs.pop()
            span = slice(moved.heading_index, moved.heading_index + 1 + moved.count)
            heading, *labels = self.blocks[span]
            self.blocks[span] = [*labels, heading]

    def _take_labels(self, level: int) -> None:
        """Holds back one or two short lines that open the heading's own container (第 3 章 above its title), so they
        follow the heading instead of ending the section before it."""
        if not self.containers:
            return
        own = self.containers[-1]
        start = own.blocks_before
        if own.tag in _BODY_TEXT or self.body_end > start or not 1 <= len(self.blocks) - start <= 2:
            return
        lines = self.blocks[start:]
        if any(len(t) > MAX_LABEL_CHARS or _NOT_A_LABEL.match(t) for t, _ in lines):
            return
        above = re.match(r"(#{1,6}) ", self.blocks[start - 1][0]) if start else None
        if own.starts_with_named_container:
            belongs = above is None or len(above[1]) >= level
        else:
            belongs = start > 0 and above is None and not own.has_text_without_element
        if belongs:
            self.labels = lines
            self.labels_in_div = 0 if own.starts_with_named_container else len(self.containers)
            del self.blocks[start:]

    def _flush(self) -> None:
        text = _WS.sub(" ", "".join(self.buf)).strip()
        self.buf = []
        if text:
            self.blocks.append((self.prefix + text, self.main_depth > 0))
            if self.labels and self.labels_in_div:
                self.moved_in_open_divs.append(
                    _MovedLabels(len(self.blocks) - 1, len(self.labels), self.heading_level, self.labels_in_div))
        self.blocks += self.labels
        self.labels = []
        self.prefix = ""

    def _end_row(self) -> None:
        cells, self.row = self.row, None
        text = _WS.sub(" ", "".join(self.buf)).strip()
        self.buf = []
        if not text:
            return
        row = f"| {text} |"
        if self.table_rows == 0 and cells and all(cells):
            row += "\n|" + " --- |" * len(cells)
        if self.table_rows and self.blocks and self.blocks[-1][0].startswith("|"):
            self.blocks[-1] = (self.blocks[-1][0] + "\n" + row, self.blocks[-1][1])
        else:
            self.blocks.append((row, self.main_depth > 0))
        self.table_rows += 1

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "html" and a.get("lang"):
            self.lang = a["lang"].strip()[:16]
        if tag == "meta":
            key = (a.get("property") or a.get("name") or "").lower()
            if key and a.get("content"):
                self.meta.setdefault(key, a["content"].strip())
            return
        if tag == "link" and "canonical" in a.get("rel", "").lower() and a.get("href"):
            self.canonical = a["href"].strip()
            return
        if tag == "title" and not self.skip_stack:
            self.in_title = True
            return
        if a.get("id"):
            self.ids.append(a["id"])
        if tag == "script":
            self.scripts.append((a.get("type", ""), []))
        if self.skip_stack:
            if tag not in _VOID:
                self.skip_stack.append(tag)
            return
        hidden = "hidden" in a or a.get("aria-hidden", "").lower() == "true"
        role = a.get("role", "").lower()
        # A header inside the article or main element is the article's own title block, not the site's banner.
        layout = tag in self.skip and not (tag == "header" and self.main_depth)
        if tag not in _VOID and (layout or hidden or role in ("navigation", "banner", "contentinfo")):
            self._flush()
            self.skip_stack.append(tag)
            return
        if self.document:
            if tag == "img":
                src, alt = a.get("src", "").strip(), _WS.sub(" ", a.get("alt", "")).strip()
                if src.startswith("data:"):
                    src = ""
                if src:
                    self.images.append({"src": src, "alt": alt})
                self.buf.append(f" [圖：{alt}]({src}) " if src else f" [圖：{alt}] ")
                return
            if tag == "table":
                self.table_rows = 0
            if tag == "tr":
                if self.row is not None:
                    self._end_row()
                self._flush()
                self.row = []
                return
            if tag in ("td", "th") and self.row is not None:
                if self.row:
                    self.buf.append(" | ")
                self.row.append(tag == "th")
                return
            if self.row is not None and tag in _BLOCK and tag != "table":
                self.buf.append(" ")
                return
        if tag in _BLOCK:
            if self.row is not None:
                self._end_row()
            self._flush()
        if self.document and tag in _CONTAINERS:
            self._open_container(tag)
        elif tag not in _VOID:
            self.inline_depth += 1
        if tag in _HEADINGS:
            if self.document:
                self.heading_level = int(tag[1])
                self._return_labels(self.heading_level)
                self._take_labels(self.heading_level)
            self.prefix = "#" * int(tag[1]) + " " if self.document else "## "
        elif tag == "li":
            self.prefix = "- "
        elif tag == "blockquote":
            self.prefix = "> "
        if tag == "article" or tag == "main" or role == "main":
            self.has_article |= tag == "article"
            self.has_main |= tag != "article"
            if self.main_depth == 0:
                self.main_tag = tag
            if tag == self.main_tag:
                self.main_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self.in_title = False
            return
        if self.skip_stack:
            if tag in self.skip_stack:
                while self.skip_stack and self.skip_stack.pop() != tag:
                    pass
            return
        if self.row is not None and tag in _BLOCK:
            if tag in ("tr", "table"):
                self._end_row()
            return
        if tag in _BLOCK:
            self._flush()
        if tag in _CONTAINERS:
            self._close_container(tag)
        elif tag not in _VOID:
            self.inline_depth = max(0, self.inline_depth - 1)
        if tag == self.main_tag and self.main_depth > 0:
            self.main_depth -= 1

    def handle_data(self, data: str) -> None:
        if self.in_title:
            self.title += data
            return
        if self.skip_stack:
            if self.document and self.skip_stack[-1] == "script":
                self.scripts[-1][1].append(data)
            return
        if self.containers and not self.inline_depth and data.strip():
            self.containers[-1].has_text_without_element = True
        self.buf.append(data)

    def close(self) -> None:
        super().close()
        if self.row is not None:
            self._end_row()
        self._flush()


def _parse(html: str, skip: frozenset[str], document: bool = False) -> _Parser:
    parser = _Parser(skip, document)
    try:
        parser.feed(html)
        parser.close()
    except Exception:
        parser._flush()
    return parser


def _join(blocks: list[str]) -> str:
    out: list[str] = []
    for text in blocks:
        if len(text) < 2 or (out and out[-1] == text):
            continue
        out.append(text)
    return "\n\n".join(out)


#: A button that shows one key of the page's data: <button data-plan="bad">地雷格局</button>.
_KEY_BUTTON = re.compile(r"""<button\b[^<>]{0,200}?\sdata-[a-z-]{1,30}=["']?([A-Za-z]\w{0,30})["']?[^<>]{0,200}>\W{0,9}([^<>]{1,20})</button""")


def _plain(fragment: str) -> str:
    # No tag ends after the last ">". HTMLParser takes quadratic time on many tags that never end.
    cut = fragment.rfind(">") + 1
    closed = fragment[:cut] + fragment[cut:].replace("<", "&lt;")
    return "\n".join(text for text, _ in _parse(closed, _ALWAYS_SKIP, True).blocks)


def extract_page(
    html: str, *, content_type: str = "text/html", max_chars: int = MAX_TEXT_CHARS, document: bool = False
) -> ExtractedPage:
    """Extract readable text from HTML, plain text or Markdown. Never raises."""
    if content_type in ("text/plain", "text/markdown", "text/x-markdown"):
        text = (html or "").replace("\r\n", "\n").strip()
        first = next((ln.strip("# ").strip() for ln in text.splitlines() if ln.strip()), "")
        return _bounded(
            ExtractedPage(text=text, title=first[:160] or None, method="text"),
            max_chars,
        )

    always = _ALWAYS_SKIP - {"template"} if document else _ALWAYS_SKIP
    parser = _parse(html or "", always | _LAYOUT_SKIP, document)
    method = "html"
    if sum(len(t) for t, _ in parser.blocks) < 200:
        fallback = _parse(html or "", always, document)
        if sum(len(t) for t, _ in fallback.blocks) > sum(len(t) for t, _ in parser.blocks):
            fallback.title = fallback.title or parser.title
            parser, method = fallback, "html-fallback"

    all_text = _join([t for t, _ in parser.blocks])
    main_text = _join([t for t, inside in parser.blocks if inside])
    if main_text and len(main_text) >= 300 and len(main_text) >= 0.25 * len(all_text):
        text = main_text
        method = f"{method}+{'article' if parser.has_article else 'main'}"
    else:
        text = all_text

    unread = 0
    if document:
        found = read_scripts(((kind, "".join(code)) for kind, code in parser.scripts),
                             [t for t, _ in parser.blocks], parser.ids, _plain, dict(_KEY_BUTTON.findall(html)))
        text = "\n\n".join(filter(None, [text, *found.blocks]))
        unread = found.unread_chars

    meta = parser.meta
    title = next(filter(None, (" ".join((t or "").split()) for t in (meta.get("og:title"), parser.title, meta.get("twitter:title")))), "")
    page = ExtractedPage(
        text=text,
        title=title[:300] or None,
        site_name=meta.get("og:site_name") or None,
        description=(meta.get("og:description") or meta.get("description") or None),
        byline=meta.get("author") or meta.get("article:author") or None,
        language=parser.lang,
        canonical_url=parser.canonical,
        method=method,
        images=parser.images,
        unread_chars=unread,
    )
    if not text:
        page.warnings.append("no readable text found in the page")
    return _bounded(page, max_chars)


def _bounded(page: ExtractedPage, max_chars: int) -> ExtractedPage:
    page.total_chars = len(page.text)
    if page.total_chars > max_chars:
        cut = page.text.rfind("\n\n", 0, max_chars)
        page.text = page.text[: cut if cut > max_chars // 2 else max_chars]
        page.truncated = True
    return page


__all__ = ["ExtractedPage", "MAX_TEXT_CHARS", "extract_page"]
