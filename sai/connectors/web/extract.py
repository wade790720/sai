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
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from html.parser import HTMLParser
from math import inf
from typing import Any, NamedTuple

from sai.connectors.web.script_data import ScriptText, read_scripts

MAX_TEXT_CHARS = 60_000

_ALWAYS_SKIP = frozenset(
    {"script", "style", "noscript", "iframe", "svg", "template", "canvas", "object", "embed", "math"}
)
_LAYOUT_SKIP = frozenset({"nav", "header", "footer", "aside", "form", "button", "select", "dialog", "menu"})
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
_NOT_A_LABEL = re.compile(r"#{1,6} |- |> |\||\[圖|.*[。．.!！?？;；:：,，、…]$", re.DOTALL)
_HEADINGS = frozenset({"h1", "h2", "h3", "h4", "h5", "h6"})
_WS = re.compile(r"[ \t\r\f\v 　]+")


@dataclass
class ExtractedPage:
    text: str
    title: str | None = None
    site_name: str | None = None
    description: str | None = None
    byline: str | None = None
    language: str | None = None
    canonical_url: str | None = None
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
        self.row: list[bool] | None = None
        self.table_rows = 0
        self.skip_stack: list[str] = []
        self.skip_places: list[int] = []
        self.skipping: Counter[str] = Counter()
        self.open_tags = _OpenTags()
        self.main_depth = 0
        self.main_tag: str | None = None
        self.in_title = False
        self.title = ""
        self.meta: dict[str, str] = {}
        self.lang: str | None = None
        self.canonical: str | None = None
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

    def _skip(self, tag: str) -> None:
        self.skip_stack.append(tag)
        self.skip_places.append(self.open_tags.place(tag))
        self.skipping[tag] += 1

    def _end_skip(self) -> str:
        self.skip_places.pop()
        closed = self.skip_stack.pop()
        self.skipping[closed] -= 1
        return closed

    def _leave_drawings(self) -> None:
        """A tag that ends a drawing ends everything that was left open in it."""
        while self.skip_places and self.skip_places[-1] >= self.open_tags.drawing_end:
            self._end_skip()

    def set_cdata_mode(self, elem: str, **kw: Any) -> None:
        # In a drawing a browser reads tags inside <style>, <iframe> and the like too.
        if not self.open_tags.in_drawing():
            super().set_cdata_mode(elem, **kw)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """In HTML the slash of <script /> means nothing: up to </script> is code. Only a drawing closes it at once.
        The same goes for <noscript /> and <iframe />."""
        self.handle_starttag(tag, attrs)
        if self.open_tags.in_drawing() or tag not in ("script", "noscript", "iframe"):
            self.handle_endtag(tag)
        elif tag == "script":
            self.set_cdata_mode(tag)
            if "src" in dict(attrs):
                # A browser runs the file src names and never the code between the tags.
                self.scripts[-1] = ("src", [])

    def _hides(self, tag: str, attrs: list[tuple[str, str | None]]) -> bool:
        """Whether a browser does not draw this element at first. Only the whole page asks."""
        return False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.open_tags.start(tag, attrs, self._hides(tag, attrs))
        self._leave_drawings()
        if tag in ("noscript", "iframe"):
            # A browser that runs scripts reads no tags in here: the first </noscript> ends it, whatever is open.
            self.set_cdata_mode(tag)
        self._start(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        was_skipped = bool(self.skipping[tag])
        while self.skipping[tag] and self._end_skip() != tag:
            pass
        self.open_tags.end(tag)
        self._leave_drawings()
        if tag == "title":
            self.in_title = False
        elif not (was_skipped or self.skip_stack):
            self._end(tag)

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

    def _start(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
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
                self._skip(tag)
            return
        hidden = "hidden" in a or a.get("aria-hidden", "").lower() == "true"
        role = a.get("role", "").lower()
        # A header inside the article or main element is the article's own title block, not the site's banner.
        layout = tag in self.skip and not (tag == "header" and self.main_depth)
        if tag not in _VOID and (layout or hidden or role in ("navigation", "banner", "contentinfo")):
            self._flush()
            self._skip(tag)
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

    def _end(self, tag: str) -> None:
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


def _script_text(parser: _Parser, html: str, page_blocks: list[str]) -> ScriptText:
    scripts = ((kind, "".join(code)) for kind, code in parser.scripts)
    return read_scripts(scripts, page_blocks, parser.ids, _plain, dict(_KEY_BUTTON.findall(html)))


#: Their content is no text on the page and has no tags. Everything else is part of the original, menus and hidden
#: parts too.
_NO_TAGS_INSIDE = frozenset({"script", "style", "noscript", "iframe"})
#: Start a line of their own, besides _BLOCK. The import reader skips or joins them.
_OWN_LINE = frozenset(
    {
        "nav",
        "header",
        "footer",
        "aside",
        "form",
        "button",
        "select",
        "option",
        "dialog",
        "menu",
        "caption",
        "summary",
        "details",
        "legend",
        "fieldset",
        "text",
    }
)
_HTML_SPACE = re.compile(r"[ \t\n\r\f]+")
_MARKDOWN = re.compile(r"[!-/:-@\[-`{-~]")
#: An address Markdown can draw as a link that shows itself.
_AUTOLINK = re.compile(r"(?:https?:|mailto:)[^\s<>|\\\x00-\x1f]+", re.IGNORECASE)
#: What a browser takes off both ends of an address: the control characters and the space.
_URL_EDGE = "".join(map(chr, range(33)))
#: A place in the page itself, code or the data of a file: not where a link leads.
_NO_ADDRESS = re.compile(r"#|javascript:|data:", re.IGNORECASE)
_NOT_DRAWN = re.compile(r"(?:^|;)\s*display\s*:\s*none", re.IGNORECASE)
_LISTS = ("ul", "ol", "menu", "dl", "table")
_CELLS = ("td", "th", "caption")
_ROWS = ("tr", *_CELLS)
_ROW_GROUPS = ("tbody", "thead", "tfoot")
#: Elements a start tag ends when their end tag is left out, unless one of the second group was opened inside them.
_ENDED_BY = {
    "li": (("li",), _LISTS),
    "dt": (("dt", "dd"), _LISTS),
    "dd": (("dt", "dd"), _LISTS),
    "option": (("option",), _LISTS),
    "optgroup": (("option", "optgroup"), _LISTS),
    "td": (_CELLS, ("table",)),
    "th": (_CELLS, ("table",)),
    "tr": (_ROWS, ("table",)),
    **dict.fromkeys(_ROW_GROUPS, ((*_ROW_GROUPS, *_ROWS), ("table",))),
}
#: _OpenTags writes this before the name of an element in a drawing or a formula, so that the <td> of an <svg> is no cell.
_DRAWS = {"svg": ":", "math": "="}
#: Elements of a drawing or a formula that hold HTML again.
_HTML_IN_DRAWING = (":foreignobject", ":desc", ":title", "=mi", "=mo", "=mn", "=ms", "=mtext")
#: A start tag with one of these names ends the drawing it stands in (HTML standard, "in foreign content").
_ENDS_DRAWING = _HEADINGS | {
    "b", "big", "blockquote", "body", "br", "center", "code", "dd", "div", "dl", "dt", "em", "embed", "head", "hr",
    "i", "img", "li", "listing", "menu", "meta", "nobr", "ol", "p", "pre", "ruby", "s", "small", "span", "strong",
    "strike", "sub", "sup", "table", "tt", "u", "ul", "var",
}  # fmt: skip
#: End tags that leave a drawing inside them open.
_LEAVES_DRAWING_OPEN = frozenset({"html", "head", "body", "form"})
#: An end tag does not reach out of one of these, except the tags in _REACHES.
_CLOSED_OFF = ("table", *_CELLS, "object", "template", *_HTML_IN_DRAWING)
_REACHES = {"template": (), **dict.fromkeys(("table", *_ROW_GROUPS, *_ROWS), ("table",))}
_ENDS_P = (_BLOCK | _OWN_LINE) - {"br", *_ROWS, "button", "select", "option", "legend", "text"}
#: The end tag of a word, such as </b>, does not end these.
_NOT_IN_A_LINE = _BLOCK | _OWN_LINE | {*_ROW_GROUPS, "object", "template", *_HTML_IN_DRAWING}
_ROMAN = (
    (1000, "m"), (900, "cm"), (500, "d"), (400, "cd"), (100, "c"), (90, "xc"), (50, "l"), (40, "xl"), (10, "x"),
    (9, "ix"), (5, "v"), (4, "iv"), (1, "i"),
)  # fmt: skip


@dataclass
class _Numbered:
    """An open <ol>. A reversed one without a start counts down from its number of items, known when it ends."""

    type: str
    step: int
    next: int
    from_end: bool
    items: int = 0


@dataclass
class _Link:
    address: str
    blocks_before: int
    buf_before: int
    in_row: bool


class _OpenTags:
    """The elements that are open, by the rules of HTML for end tags that are left out, whether one of them is hidden,
    and where the last tag that ended a drawing left the stack. Each element is closed once and each search is a look at
    the last place of a tag, so it stays linear."""

    def __init__(self) -> None:
        self.stack: list[str] = []
        self.places: defaultdict[str, list[int]] = defaultdict(list)
        self.blocks: list[int] = []
        self.hidden: int | None = None
        #: Where each run of drawing elements starts.
        self.drawings: list[int] = []
        self.drawing_end: float = inf

    def in_drawing(self) -> bool:
        return bool(self.stack) and self.stack[-1][0] in ":=" and self.stack[-1] not in _HTML_IN_DRAWING

    def place(self, tag: str) -> int:
        """Where the element that was just opened stands. The text of a <script> is no element here."""
        return len(self.stack) - (bool(self.stack) and self.stack[-1].lstrip(":=") == tag)

    def _last(self, tags: Iterable[str]) -> int:
        return max((self.places[tag][-1] for tag in tags if self.places[tag]), default=-1)

    def _close(self, place: int) -> None:
        while len(self.stack) > place:
            tag = self.stack.pop()
            self.places[tag].pop()
            if tag[0] in ":=":
                self.drawing_end = place
        while self.drawings and self.drawings[-1] >= place:
            self.drawings.pop()
        while self.blocks and self.blocks[-1] >= place:
            self.blocks.pop()
        if self.hidden is not None and self.hidden >= place:
            self.hidden = None

    def _end_all(self, tags: tuple[str, ...], unless_inside: tuple[str, ...]) -> None:
        outer = self._last(unless_inside)
        self._close(min((p for tag in tags if (p := self._last((tag,))) > outer), default=len(self.stack)))

    def _leave_drawing(self) -> None:
        """Back to the HTML around the drawing, or to the HTML in it."""
        self._close(max(self.drawings[-1], self._last(_HTML_IN_DRAWING) + 1))

    def start(self, tag: str, attrs: list[tuple[str, str | None]], hides: bool) -> None:
        self.drawing_end = inf
        if self.in_drawing():
            if tag in _ENDS_DRAWING or (tag == "font" and {"color", "face", "size"} & dict(attrs).keys()):
                self._leave_drawing()
            else:
                self._push(self.stack[-1][0] + tag, hides)
                return
        if tag in _NO_TAGS_INSIDE or tag == "head":
            return
        if tag in _ENDED_BY:
            self._end_all(*_ENDED_BY[tag])
        if tag in _ENDS_P:
            self._end_all(("p",), (*_CLOSED_OFF, "button"))
        if tag in _DRAWS:
            self.drawings.append(len(self.stack))
            tag = _DRAWS[tag] + tag
        if tag not in _VOID:
            self._push(tag, hides)

    def _push(self, tag: str, hides: bool) -> None:
        if hides and self.hidden is None:
            self.hidden = len(self.stack)
        if tag in _NOT_IN_A_LINE:
            self.blocks.append(len(self.stack))
        self.places[tag].append(len(self.stack))
        self.stack.append(tag)

    def end(self, tag: str) -> None:
        self.drawing_end = inf
        if tag == "svg" and self.places[":svg"]:
            # Stricter than a browser, which ignores </svg> while HTML is open in the drawing and loses what follows.
            self._close(self.places[":svg"][-1])
            return
        if self.drawings and self.stack[-1][0] in ":=":
            place = self._last((self.stack[-1][0] + tag,))
            if place >= self.drawings[-1]:
                self._close(place)
                return
            if tag in ("p", "br"):
                self._leave_drawing()
        if self.drawings and tag in _LEAVES_DRAWING_OPEN:
            return
        if tag not in _NOT_IN_A_LINE:
            outer = self.blocks[-1] if self.blocks else -1
        else:
            outer = self._last(_REACHES.get(tag, _CLOSED_OFF))
        place = self._last((tag,))
        if place >= max(outer, 0):
            self._close(place)


class _WholePage(_Parser):
    """Every text of the page in its own order, as Markdown. The author's punctuation is escaped, so only the
    marks written here are formatting."""

    def __init__(self) -> None:
        super().__init__(_NO_TAGS_INSIDE, True)
        self.in_pre = False
        self.lists: list[_Numbered | None] = []
        self.numbers: list[tuple[int, _Numbered | None, str]] = []
        self.link: _Link | None = None
        self.links_in_code: list[str] = []
        self.picture = ""
        self.hidden_text = False

    def _take_labels(self, level: int) -> None:
        """A line above a heading stays above it."""

    def _flush(self) -> None:
        text = "".join(self.buf)
        self.buf = []
        if self.in_pre:
            text = text.removeprefix("\n").rstrip()
            if text:
                if self.prefix.endswith("\\. "):
                    self.blocks.append((self.prefix.rstrip(), False))
                fence = "`" * max(3, 1 + max(map(len, re.findall("`+", text)), default=0))
                text, self.prefix = f"{fence}\n{text}\n{fence}", ""
        else:
            text = _HTML_SPACE.sub(" ", text).strip(" ")
        if text.strip():
            self.blocks.append((self.prefix + text, False))
            self.prefix = ""
        self.blocks += [(link, False) for link in self.links_in_code]
        self.links_in_code = []

    def _end_link(self) -> None:
        """Writes where a link leads after its words, or in their place when they are the address. Code stays as it
        is, so its links follow it."""
        link, self.link = self.link, None
        if link is None:
            return
        same_block = len(self.blocks) == link.blocks_before
        words = _HTML_SPACE.sub(" ", "".join(self.buf[link.buf_before :]) if same_block else "").strip()
        if self.in_pre:
            words = _escape(words)
        shown = f"<{link.address}>" if _AUTOLINK.fullmatch(link.address) else _escape(link.address)
        if self.in_pre:
            self.links_in_code.append(f"{words} ({shown})".lstrip())
        elif words == _escape(link.address):
            self.buf[link.buf_before :] = [shown]
        elif words != _escape(link.address.removeprefix("mailto:")):
            self.buf.append(f" ({shown})")

    def _number_item(self, ol: _Numbered, attrs: list[tuple[str, str | None]]) -> str:
        """The mark of a list item, as a place in self.numbers: the first number of a reversed list comes last."""
        ol.items += 1
        own = _number(attrs, "value")
        if own is not None:
            ol.next, ol.from_end = own, False
        self.numbers.append((ol.next, ol if ol.from_end else None, dict(attrs).get("type") or ol.type))
        ol.next += ol.step
        return f"\0{len(self.numbers) - 1}\0\\. "

    def numbered(self, text: str) -> str:
        def mark(found: re.Match[str]) -> str:
            number, counted, kind = self.numbers[int(found[1])]
            return _list_mark(number + (counted.items if counted else 0), kind)

        return re.sub("\0([0-9]+)\0", mark, text)

    def _hides(self, tag: str, attrs: list[tuple[str, str | None]]) -> bool:
        """Hidden, display:none on the tag itself, a template or a closed dialog. What a style sheet or a script hides
        cannot be told from here."""
        a = dict(attrs)
        hides = "hidden" in a or tag == "template" or (tag == "dialog" and "open" not in a)
        return hides or bool(_NOT_DRAWN.search(a.get("style") or ""))

    def _own_line(self, tag: str) -> None:
        if self.in_pre:
            if tag == "br" or (self.buf and not self.buf[-1].endswith("\n")):
                self.buf.append("\n")
        elif self.row is not None:
            self.buf.append(" ")
        else:
            self._flush()

    def _start(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attrs = [(k, v) for k, v in attrs if k not in ("hidden", "aria-hidden", "role")]
        if self.skip_stack:
            super()._start(tag, attrs)
            return
        if tag == "source":
            self.picture = self.picture or _first_picture(attrs)
        elif tag == "img" and (dict(attrs).get("src") or "data:").strip().startswith("data:"):
            attrs = [*attrs, ("src", _first_picture(attrs) or self.picture)]
        elif tag == "a" or (tag in ("td", "th", "tr") and self.link and self.link.in_row):
            self._end_link()
        if tag in _OWN_LINE or (self.in_pre and tag in _BLOCK):
            self._own_line(tag)
        if self.in_pre and tag in _BLOCK:
            return
        if tag == "pre" and self.row is not None:
            self._end_row()
        at = len(self.buf)
        super()._start(tag, attrs)
        if tag == "img" and not self.in_pre:
            self.buf[at:] = [_escape(t) for t in self.buf[at:]]
        elif tag == "a":
            address = re.sub(r"[\t\n\r]", "", (dict(attrs).get("href") or "").strip(_URL_EDGE)).strip()
            if address and not _NO_ADDRESS.match(address):
                self.link = _Link(address, len(self.blocks), len(self.buf), self.row is not None)
        elif tag == "pre":
            self.in_pre = True
        elif tag in ("ul", "ol", "menu"):
            a, start = dict(attrs), _number(attrs, "start")
            back = "reversed" in a
            first = (0 if back else 1) if start is None else start
            ol = _Numbered(a.get("type") or "", -1 if back else 1, first, back and start is None)
            self.lists.append(ol if tag == "ol" else None)
        elif tag == "li" and self.lists and (numbered := self.lists[-1]):
            mark = self._number_item(numbered, attrs)
            if self.row is None:
                self.prefix = mark
            else:
                self.buf.append(mark)

    def _end(self, tag: str) -> None:
        if tag == "a" or (tag in ("td", "th", "tr", "table") and self.link and self.link.in_row):
            self._end_link()
        if self.in_pre and tag in _BLOCK and tag != "pre":
            self._own_line(tag)
            return
        super()._end(tag)
        if tag == "pre":
            self.in_pre = False
        elif tag == "picture":
            self.picture = ""
        elif tag in _OWN_LINE:
            self._own_line(tag)
        if tag in ("ul", "ol", "menu") and self.lists:
            self.lists.pop()
        if tag in _HEADINGS or tag in ("li", "blockquote"):
            self.prefix = ""

    def handle_data(self, data: str) -> None:
        if not (self.skip_stack or self.in_title):
            self.hidden_text |= self.open_tags.hidden is not None and bool(data.strip())
            if not self.in_pre:
                data = _escape(_HTML_SPACE.sub(" ", data))
        super().handle_data(data)

    def close(self) -> None:
        HTMLParser.close(self)
        self._end_link()
        super().close()


def _number(attrs: list[tuple[str, str | None]], name: str) -> int | None:
    value = dict(attrs).get(name) or ""
    return int(value) if re.fullmatch(r"-?[0-9]{1,9}", value) else None


def _list_mark(number: int, kind: str) -> str:
    """What a browser draws for this number in a list of this type; a number the type cannot write stays a number."""
    word = ""
    if kind in ("a", "A") and number > 0:
        while number:
            number, letter = divmod(number - 1, 26)
            word = chr(ord("a") + letter) + word
    elif kind in ("i", "I") and 0 < number < 4000:
        for value, letters in _ROMAN:
            word += letters * (number // value)
            number %= value
    else:
        return str(number)
    return word.upper() if kind.isupper() else word


def _first_picture(attrs: list[tuple[str, str | None]]) -> str:
    """The first address in srcset, "a.png 1x, b.png 2x", that is not the data of a picture itself."""
    found = re.finditer(r"([^\s,]\S*)(?:(?<=,)|[^,]*)", dict(attrs).get("srcset") or "")
    return next((one[1].rstrip(",") for one in found if not one[1].startswith("data:")), "")


def _escape(text: str) -> str:
    return _MARKDOWN.sub(r"\\\g<0>", text)


def _with_header(table: str) -> str:
    """Markdown needs a header row and drops the cells of any row wider than it."""
    rows = [row for row in table.split("\n") if not re.fullmatch(r"\|(?: --- \|)+", row)]
    cells = [len(re.findall(r"(?<!\\)\|", row)) - 1 for row in rows]
    if len(rows) == len(table.split("\n")):
        rows, cells = ["|", *rows], [0, *cells]
    head = rows[0] + "  |" * (max(cells) - cells[0])
    return "\n".join([head, "|" + " --- |" * max(cells), *rows[1:]])


def import_text_as_markdown(text: str) -> str:
    """Text the import reader wrote: only its line marks and table rows are formatting, and each line stays a line."""
    lines = []
    for line in text.split("\n"):
        if re.fullmatch(r"\|(?: --- \|)+", line):
            lines.append(line)
            continue
        mark = "".join(re.findall(r"^(?:#{1,6} |- |> )", line))
        rest = _escape(line[len(mark) :])
        lines.append(mark + (rest.replace("\\|", "|") if line.startswith("|") else rest))
    return "  \n".join(lines)


def whole_page(html: str) -> tuple[str, str, bool]:
    """The text of an HTML file for a person to read as the original (SAI-727), as Markdown and as plain text, and
    whether some of it is text the page does not show. Raises when the page cannot be parsed to its end, so a part
    never passes for the whole."""
    html = html.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n").replace("\0", "")
    parser = _WholePage()
    parser.feed(html)
    parser.close()
    blocks = [parser.numbered(t) for t, _ in parser.blocks]
    # A < without a backslash is written here, around the address of a link.
    marks = re.compile(r"\\([!-/:-@\[-`{-~])|<([^<>]+)>")
    plain = [t if t.startswith("```") else marks.sub(lambda m: m[1] or m[2], t) for t in blocks]
    scripts = _script_text(parser, html, plain).blocks
    markdown = [_with_header(t) if t.startswith("|") else t for t in blocks]
    drawn = "\n\n".join([*markdown, *map(import_text_as_markdown, scripts)])
    return drawn, "\n\n".join([*plain, *scripts]), parser.hidden_text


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
        found = _script_text(parser, html, [t for t, _ in parser.blocks])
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


__all__ = ["MAX_TEXT_CHARS", "ExtractedPage", "extract_page", "import_text_as_markdown", "whole_page"]
