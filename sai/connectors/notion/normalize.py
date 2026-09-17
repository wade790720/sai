"""Notion blocks → readable source text.

The goal is semantic ingestion, not a Notion renderer. Sai's retrieval works
on text; what matters is that the text says what the page said, in an order a
person would recognise, with headings intact so segmentation has something to
cut on.

FORMATTING IS NOT MEANING
-------------------------
`plain_text` is the canonical representation. Bold is not Evidence, a
highlight is not a Principle, and a coloured callout is not a claim about
confidence. Inferring epistemic status from styling would manufacture
knowledge out of someone's visual habits.

An unsupported block is preserved as a visible marker rather than dropped:
silently losing content is the failure that makes an import untrustworthy,
and it is invisible precisely when the page matters.
"""

from __future__ import annotations

from typing import Any, Optional

# Blocks that hold their text under a key of the same name as their type, and
# render as a plain line.
_PLAIN_BLOCKS = {
    "paragraph": "{text}",
    "quote": "> {text}",
    "callout": "> {text}",
    "toggle": "{text}",
    "template": "{text}",
}

_HEADINGS = {"heading_1": "#", "heading_2": "##", "heading_3": "###"}

# Types that carry no text of their own and must not be reported as unknown.
_SILENT_BLOCKS = {"table_of_contents", "breadcrumb", "column_list", "column", "synced_block"}


def rich_text_to_plain(rich_text: Any) -> str:
    """Concatenate `plain_text`. Never interprets annotations."""
    if not isinstance(rich_text, list):
        return ""
    parts: list[str] = []
    for span in rich_text:
        if not isinstance(span, dict):
            continue
        text = span.get("plain_text")
        if text is None:
            # Older/newer shapes nest it; fall back rather than lose the words.
            text = ((span.get("text") or {}).get("content")) if isinstance(span.get("text"), dict) else None
        if text:
            parts.append(str(text))
    return "".join(parts)


def rich_text_links(rich_text: Any) -> list[dict[str, str]]:
    """Link provenance, kept as metadata rather than inlined into the text.

    A URL inside the body would be indexed as content and could be retrieved
    as if it were something the page said.
    """
    out: list[dict[str, str]] = []
    if not isinstance(rich_text, list):
        return out
    for span in rich_text:
        if not isinstance(span, dict):
            continue
        href = span.get("href")
        if href:
            out.append({"text": str(span.get("plain_text") or ""), "href": str(href)})
    return out


def page_title(page: dict[str, Any]) -> str:
    """The title property, whatever it is called.

    Notion names the title property freely ("Name", "Title", "名稱"), so it is
    found by its type, not by its key.
    """
    properties = page.get("properties")
    if isinstance(properties, dict):
        for prop in properties.values():
            if isinstance(prop, dict) and prop.get("type") == "title":
                text = rich_text_to_plain(prop.get("title"))
                if text.strip():
                    return text.strip()
    # A page can also carry its title on the object itself in search results.
    for key in ("title", "plain_text"):
        value = page.get(key)
        if isinstance(value, list):
            text = rich_text_to_plain(value)
            if text.strip():
                return text.strip()
        elif isinstance(value, str) and value.strip():
            return value.strip()
    return "Untitled"


def _block_text(block: dict[str, Any]) -> Any:
    body = block.get(block.get("type") or "")
    return body if isinstance(body, dict) else {}


def block_to_lines(block: dict[str, Any], *, depth: int = 0, ordinal: int = 1) -> list[str]:
    """One block → zero or more lines of text. Children are handled by the caller."""
    btype = str(block.get("type") or "")
    body = _block_text(block)
    text = rich_text_to_plain(body.get("rich_text"))
    indent = "  " * depth

    if btype in _HEADINGS:
        # Headings are not indented: they are what segmentation cuts on, and a
        # nested heading is still a heading.
        return [f"{_HEADINGS[btype]} {text}".rstrip()] if text else []

    if btype == "bulleted_list_item":
        return [f"{indent}- {text}"] if text else []

    if btype == "numbered_list_item":
        return [f"{indent}{ordinal}. {text}"] if text else []

    if btype == "to_do":
        mark = "x" if body.get("checked") else " "
        return [f"{indent}- [{mark}] {text}"]

    if btype == "code":
        language = str(body.get("language") or "")
        fence = f"{indent}```{language}".rstrip()
        lines = [fence]
        lines.extend(f"{indent}{line}" for line in text.splitlines() or [""])
        lines.append(f"{indent}```")
        return lines

    if btype == "divider":
        return [f"{indent}---"]

    if btype == "child_page":
        # A reference, not the content. Importing it would be the surprise
        # recursive workspace crawl §4 forbids.
        title = str(body.get("title") or "Untitled")
        return [f"{indent}- [child page] {title}"]

    if btype == "child_database":
        title = str(body.get("title") or "Untitled")
        return [f"{indent}- [child database] {title}"]

    if btype in ("bookmark", "embed", "link_preview"):
        url = str(body.get("url") or "")
        caption = rich_text_to_plain(body.get("caption"))
        label = caption or url
        return [f"{indent}- [link] {label}".rstrip()] if label else []

    if btype in ("image", "video", "file", "pdf", "audio"):
        caption = rich_text_to_plain(body.get("caption"))
        return [f"{indent}[{btype}] {caption}".rstrip()]

    if btype == "equation":
        expression = str(body.get("expression") or "")
        return [f"{indent}{expression}"] if expression else []

    if btype in _PLAIN_BLOCKS:
        if not text:
            return []
        template = _PLAIN_BLOCKS[btype]
        if btype == "callout":
            icon = (body.get("icon") or {}).get("emoji") if isinstance(body.get("icon"), dict) else None
            prefix = f"{icon} " if icon else ""
            return [f"{indent}> {prefix}{text}"]
        return [indent + template.format(text=text)]

    if btype == "table_row":
        # Only reachable if a row arrives detached from its table. Render the
        # cells rather than report the block as unsupported — the words are
        # still the page's content.
        cells = body.get("cells")
        if isinstance(cells, list) and cells:
            return [f"{indent}| " + " | ".join(cell_to_text(c) for c in cells) + " |"]
        return []

    if btype in _SILENT_BLOCKS:
        return []

    # Unsupported, but present. Say so rather than drop it.
    if text:
        return [f"{indent}{text}"]
    return [f"{indent}[unsupported block: {btype}]"] if btype else []


def cell_to_text(cell: Any) -> str:
    """One table cell.

    A pipe inside a cell would end the column early and shift every value
    after it into the wrong header, so it is escaped. A newline would end the
    row entirely, so it becomes a space — the alternative is a `<br>`, and
    literal `<br>` in Sai's own text is a bug we have already fixed once.
    """
    text = rich_text_to_plain(cell)
    return text.replace("\\", "\\\\").replace("|", "\\|").replace("\n", " ").strip()


def table_to_lines(table: dict[str, Any], *, depth: int = 0) -> list[str]:
    """A Notion table → a GitHub-flavoured Markdown table.

    The rows arrive as `table_row` children fetched by the adapter, each with
    a `cells` list of rich_text arrays.

    Width is the WIDEST row, not the first row and not `table_width`. A
    malformed export where one row carries an extra cell is real, and the
    markdown convention of ignoring surplus cells would drop content silently
    — which is the one thing an importer must never do.
    """
    body = table.get("table") if isinstance(table.get("table"), dict) else {}
    rows_raw = [
        b
        for b in (table.get("_children") or [])
        if isinstance(b, dict) and b.get("type") == "table_row"
    ]
    rows: list[list[str]] = []
    for row in rows_raw:
        row_body = row.get("table_row") if isinstance(row.get("table_row"), dict) else {}
        cells = row_body.get("cells")
        rows.append([cell_to_text(c) for c in cells] if isinstance(cells, list) else [])

    rows = [r for r in rows if r or any(rows)]
    if not rows:
        return []

    width = max((len(r) for r in rows), default=0)
    if width == 0:
        return []
    padded = [r + [""] * (width - len(r)) for r in rows]

    indent = "  " * depth
    out: list[str] = []

    def render(cells: list[str]) -> str:
        return f"{indent}| " + " | ".join(cells) + " |"

    if body.get("has_column_header"):
        header, data = padded[0], padded[1:]
    else:
        # Markdown requires a delimiter row, and there is no header here. An
        # empty one keeps every row as data; promoting row 1 would assert a
        # structure Notion explicitly says the table does not have.
        header, data = [""] * width, padded

    out.append(render(header))
    out.append(render(["---"] * width))
    out.extend(render(r) for r in data)
    return out


def blocks_to_text(blocks: list[dict[str, Any]], *, depth: int = 0) -> str:
    """Render a block tree. Each block may carry `_children` from the fetcher."""
    lines: list[str] = []
    ordinal = 1
    previous_type: Optional[str] = None

    for block in blocks:
        if not isinstance(block, dict):
            continue
        btype = str(block.get("type") or "")

        if btype == "table":
            # Rendered from its own rows, so the generic child walk below is
            # skipped — otherwise every row would also appear a second time
            # as loose text underneath the table.
            rendered = table_to_lines(block, depth=depth)
            if rendered:
                if lines:
                    lines.append("")
                lines.extend(rendered)
                lines.append("")
            previous_type = btype
            continue

        if btype == "numbered_list_item":
            ordinal = ordinal + 1 if previous_type == "numbered_list_item" else 1
        else:
            ordinal = 1

        rendered = block_to_lines(block, depth=depth, ordinal=ordinal)
        if rendered:
            # A heading starts a new visual block; so does anything after one.
            if btype in _HEADINGS and lines:
                lines.append("")
            lines.extend(rendered)
            if btype in _HEADINGS or btype == "code":
                lines.append("")

        children = block.get("_children")
        if isinstance(children, list) and children:
            nested = blocks_to_text(children, depth=depth + 1)
            if nested.strip():
                lines.append(nested)

        previous_type = btype

    return _collapse_blank_lines("\n".join(lines))


def page_to_markdown(page: dict[str, Any], blocks: list[dict[str, Any]]) -> str:
    """Title as an H1, then the body. The H1 gives the segmenter a first cut
    and gives a retrieved excerpt something to identify itself with."""
    title = page_title(page)
    body = blocks_to_text(blocks)
    return f"# {title}\n\n{body}".rstrip() + "\n"


def collect_unsupported(blocks: list[dict[str, Any]]) -> list[str]:
    """Block types rendered as `[unsupported block: …]`, for the import report."""
    found: set[str] = set()

    def walk(items: list[dict[str, Any]]) -> None:
        for block in items:
            if not isinstance(block, dict):
                continue
            btype = str(block.get("type") or "")
            if btype and not _is_supported(btype):
                found.add(btype)
            children = block.get("_children")
            if isinstance(children, list):
                walk(children)

    walk(blocks)
    return sorted(found)


_SUPPORTED_TYPES = (
    set(_PLAIN_BLOCKS)
    | set(_HEADINGS)
    | _SILENT_BLOCKS
    | {
        "bulleted_list_item",
        "numbered_list_item",
        "to_do",
        "code",
        "divider",
        "child_page",
        "child_database",
        "bookmark",
        "embed",
        "link_preview",
        "image",
        "video",
        "file",
        "pdf",
        "audio",
        "equation",
        "table",
        "table_row",
    }
)


def _is_supported(block_type: str) -> bool:
    return block_type in _SUPPORTED_TYPES


def _collapse_blank_lines(text: str) -> str:
    out: list[str] = []
    blank = 0
    for line in text.splitlines():
        if line.strip():
            blank = 0
            out.append(line.rstrip())
        else:
            blank += 1
            if blank <= 1:
                out.append("")
    return "\n".join(out).strip()
