"""Deterministic text normalization for knowledge ingestion (no AI)."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections import Counter
from typing import Any, Optional

from sai.knowledge.ingestion.models import NORMALIZATION_VERSION
from sai.text_fold import fold_script

# Collapse 3+ blank lines to 2 (preserve paragraph separation).
_MULTI_BLANK = re.compile(r"\n{3,}")


def normalize_text(raw: str) -> str:
    """Normalize source text faithfully — no rewrite / summarize / translate."""
    text = unicodedata.normalize("NFC", raw)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\u0000", "")
    # Strip trailing spaces on each line; keep leading indentation.
    lines = [line.rstrip() for line in text.split("\n")]
    text = "\n".join(lines)
    text = _MULTI_BLANK.sub("\n\n", text)
    return text.strip() + ("\n" if text.strip() else "")


def content_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def normalization_meta() -> dict[str, str]:
    return {"normalization_version": NORMALIZATION_VERSION}


# -- boilerplate (INGEST-CLEAN-001) ---------------------------------------------------
#
# Only lines at the very top or bottom of a document (web clip) or of a page (PDF) are
# candidates, and only while every line from the edge inward is one: the first body
# line stops the scan. Nothing in the middle of the text is ever removed.

BOILERPLATE_VERSION = "boilerplate.v1"
#: When more than this share of non-empty lines would go, nothing is removed.
MAX_REMOVED_SHARE = 0.5
_EDGE_LINES = 30  # web clip: at most this many lines from each end
_PDF_EDGE_LINES = 3  # PDF: header/footer lines per page edge
_MAX_CHROME_LEN = 120
_SAMPLES = 10

_PAGE_NUMBER = re.compile(
    r"^(?:(?:page|p\.)\s*)?[-–—]?\s*(\d{1,4})\s*[-–—]?(?:\s*(?:/|／|of)\s*\d{1,4})?$"
    r"|^第\s*(\d{1,4})\s*頁(?:\s*[/／,，]?\s*共\s*\d{1,4}\s*頁)?$",
    re.IGNORECASE,
)
# Words that name site chrome, in English and Chinese. Matched on folded text, so
# 版權所有 and 版权所有 are one rule.
_WEB_CHROME = re.compile(
    fold_script(
        r"skip to (?:main )?content|back to top|all rights reserved|privacy policy|terms of (?:use|service)"
        r"|cookie|subscribe|newsletter|sign in|sign up|log ?in|log ?out|share (?:on|this)|follow us"
        r"|copyright|©|版權所有|隱私權|隱私政策|使用條款|服務條款|回到頂部|返回頂部|跳至主要內容|登入|註冊"
        r"|訂閱|分享到|上一篇|下一篇|相關文章|延伸閱讀|熱門文章|首頁|廣告"
    ),
    re.IGNORECASE,
)
# "Home | Blog | About" or "Home > Blog > Post": short parts between separators.
_NAV_SEP = re.compile(r"\s*(?:\||·|•|›|»|>)\s*")
# A line that is only links: "[Home](/) · [About](/about)".
_LINKS_ONLY = re.compile(r"^(?:[*\-]\s*)?(?:\[[^\]]{0,40}\]\([^)]*\)\s*(?:\||·|•|/)?\s*){2,}$")


def _is_page_number(line: str, max_page: int) -> bool:
    m = _PAGE_NUMBER.match(line.strip())
    if not m:
        return False
    return int(m.group(1) or m.group(2)) <= max_page + 10


def _is_web_chrome(line: str) -> bool:
    text = line.strip()
    if not text or len(text) > _MAX_CHROME_LEN or text.startswith(("#", "|")):
        return False
    if _LINKS_ONLY.match(text):
        return True
    if not text.startswith(">"):
        parts = [p for p in _NAV_SEP.split(text) if p]
        if len(parts) >= 3 and all(len(p) <= 15 for p in parts):
            return True
    # A keyword in a short line: the line is about the site, not the subject.
    return len(text) <= 40 and bool(_WEB_CHROME.search(fold_script(text)))


def _edge_indexes(lines: list[str], is_chrome, limit: int) -> set[int]:
    """Indexes of chrome lines read inward from each end, blank lines skipped, stopping at body."""
    found: set[int] = set()
    for order in (range(len(lines)), range(len(lines) - 1, -1, -1)):
        seen = 0
        for i in order:
            if not lines[i].strip():
                continue
            if seen >= limit or not is_chrome(lines[i]):
                break
            found.add(i)
            seen += 1
    return found


def _running_key(line: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"\d+", "#", line.strip()))


def strip_boilerplate(
    raw: str, pages: Optional[list[list[int]]] = None
) -> tuple[str, Optional[list[list[int]]], dict[str, Any]]:
    """Remove web-clip chrome, or PDF running headers/footers and page numbers.

    Returns (text, pages, report). `pages` ([start, end) per page, PDF only) is
    rebuilt for the new text. The report lists every removed line, so nothing is
    dropped silently; when the removal would be too large, nothing is removed.
    """
    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    report: dict[str, Any] = {"version": BOILERPLATE_VERSION, "removed_lines": 0, "by_reason": {},
                              "samples": [], "removed": [], "skipped": None}
    if pages and text == raw:
        page_lines = [text[a:b].split("\n") for a, b in pages]
        drop = _pdf_drops(page_lines)
    else:
        pages = None
        page_lines = [text.split("\n")]
        drop = {(0, i): "web_chrome" for i in _edge_indexes(page_lines[0], _is_web_chrome, _EDGE_LINES)}
    if not drop:
        return text, pages, report
    total = sum(1 for lines in page_lines for line in lines if line.strip())
    if len(drop) > MAX_REMOVED_SHARE * total:
        report["skipped"] = f"would remove {len(drop)} of {total} lines"
        return text, pages, report
    kept_pages: list[str] = []
    for p, lines in enumerate(page_lines):
        kept = []
        for i, line in enumerate(lines):
            reason = drop.get((p, i))
            if reason is None:
                kept.append(line)
                continue
            report["by_reason"][reason] = report["by_reason"].get(reason, 0) + 1
            report["removed"].append({"page": p + 1 if pages else None, "line": line.strip(), "reason": reason})
        kept_pages.append("\n".join(kept).strip("\n"))
    report["removed_lines"] = len(report["removed"])
    report["samples"] = list(dict.fromkeys(r["line"] for r in report["removed"]))[:_SAMPLES]
    if pages is None:
        return kept_pages[0], None, report
    parts: list[str] = []
    bounds: list[list[int]] = []
    offset = 0
    for page in kept_pages:
        if not page:
            bounds.append([offset, offset])
            continue
        if parts:
            offset += 2
        bounds.append([offset, offset + len(page)])
        parts.append(page)
        offset += len(page)
    return "\n\n".join(parts), bounds, report


def _pdf_drops(page_lines: list[list[str]]) -> dict[tuple[int, int], str]:
    """Running headers/footers (the same edge line, digits ignored, on half the pages or
    more, at least 3) and page numbers at a page edge."""
    text_pages = [lines for lines in page_lines if any(line.strip() for line in lines)]
    max_page = len(page_lines)

    def edges(lines: list[str]) -> list[int]:
        idx = [i for i, line in enumerate(lines) if line.strip()]
        return list(dict.fromkeys(idx[:_PDF_EDGE_LINES] + idx[-_PDF_EDGE_LINES:]))

    counts: Counter[str] = Counter()
    for lines in page_lines:
        counts.update({_running_key(lines[i]) for i in edges(lines)})
    need = max(3, (len(text_pages) + 1) // 2)
    running = {key for key, n in counts.items() if n >= need and len(text_pages) >= 3}

    drop: dict[tuple[int, int], str] = {}
    for p, lines in enumerate(page_lines):
        def chrome(line: str) -> bool:
            return _running_key(line) in running or (max_page >= 2 and _is_page_number(line, max_page))

        for i in _edge_indexes(lines, chrome, _PDF_EDGE_LINES):
            drop[(p, i)] = "page_number" if _is_page_number(lines[i], max_page) else "running_header_footer"
    return drop
