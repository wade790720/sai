"""Instagram "Download your information" archive -> post text for a collection.

Covered: the JSON export (`posts_N.json`, `archived_posts.json`) and the HTML
export (`posts_N.html`), under `your_instagram_activity/media/` (2024+) or
`content/` (older). Not covered: stories, reels, comments, messages, likes,
followers. Media files are never read; a post keeps only the export path of its
first media file as its link, because the export carries no public permalink.

The archive is untrusted. Nothing is extracted to disk: members are matched by
name and read in memory under byte caps that do not trust the zip header.
"""

from __future__ import annotations

import json
import posixpath
import re
import zipfile
from datetime import datetime, timezone
from html.parser import HTMLParser
from typing import Any, Optional

MB = 1024 * 1024
MEMBER_BYTES = 8 * MB
HTML_BYTES = 2 * MB  # html.parser is super-linear on hostile input
TOTAL_BYTES = 100 * MB
MAX_MEMBERS = 200_000
MAX_POSTS = 50_000
MAX_CAPTION_CHARS = 20_000

_POSTS = re.compile(r"(?:^|/)(?:your_instagram_activity/media|content|media)/(posts_\d+|archived_posts)\.(json|html)$")
_HTML_DATE = "%b %d, %Y %I:%M %p"


class InstagramImportError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def fix_mojibake(text: str) -> str:
    """Instagram's JSON writes UTF-8 bytes as latin-1 \\u00XX escapes (é as Ã©).
    Re-decode only when every char fits latin-1 and the bytes are valid UTF-8,
    so text that was already correct is left alone."""
    if text.isascii():
        return text
    try:
        return text.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return text


def _clean(text: Any) -> str:
    if not isinstance(text, str):
        return ""
    text = "".join(ch for ch in fix_mojibake(text) if ch in "\n\t" or ch >= " " and ch != "\x7f")
    return text.strip()[:MAX_CAPTION_CHARS]


def _iso(ts: Any) -> Optional[str]:
    if isinstance(ts, bool) or not isinstance(ts, (int, float)):
        return None
    try:
        return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    except (OverflowError, OSError, ValueError):
        return None


def _post(caption: Any, ts: Any, media_uri: Any, origin: str) -> dict[str, Any]:
    return {"text": _clean(caption), "time": _iso(ts), "link": _clean(media_uri) or None, "origin": origin}


def _json_posts(raw: Any, origin: str) -> list[dict[str, Any]]:
    if isinstance(raw, dict):  # archived_posts.json wraps the list in one key
        raw = next((v for v in raw.values() if isinstance(v, list)), [])
    if not isinstance(raw, list):
        raise InstagramImportError(400, "instagram_json_invalid", f"{origin} is not a list of posts")
    if len(raw) > MAX_POSTS:
        raise InstagramImportError(413, "instagram_too_many_posts", f"an import holds at most {MAX_POSTS} posts")
    posts = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        media = [m for m in entry.get("media") or [] if isinstance(m, dict)]
        first = media[0] if media else {}
        # A one-photo post keeps its caption on the media; a multi-photo post, on the post.
        caption = entry.get("title") or first.get("title")
        if not _clean(caption):
            continue
        ts = entry.get("creation_timestamp") or first.get("creation_timestamp")
        posts.append(_post(caption, ts, first.get("uri"), origin))
    return posts


class _HtmlPosts(HTMLParser):
    """Each post is one div holding an h2 (caption), media links and a `_a6-o` date div."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.posts: list[dict[str, Any]] = []
        self._field: Optional[str] = None
        self._buf: list[str] = []
        self._cur: dict[str, Any] = {}

    def _flush(self) -> None:
        if self._cur:
            if len(self.posts) >= MAX_POSTS:
                raise InstagramImportError(413, "instagram_too_many_posts", f"an import holds at most {MAX_POSTS} posts")
            self.posts.append(self._cur)
        self._cur = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        cls = dict(attrs).get("class") or ""
        if tag == "h2":
            self._flush()
            self._field, self._buf = "caption", []
        elif tag == "div" and "_a6-o" in cls.split():
            self._field, self._buf = "time", []
        elif tag in ("img", "a", "video"):
            src = dict(attrs).get("src") or dict(attrs).get("href")
            if src and self._cur is not None and "link" not in self._cur and not src.startswith(("http:", "https:", "#")):
                self._cur["link"] = src

    def handle_data(self, data: str) -> None:
        if self._field:
            self._buf.append(data)

    def handle_endtag(self, tag: str) -> None:
        if self._field == "caption" and tag == "h2" or self._field == "time" and tag == "div":
            self._cur[self._field] = "".join(self._buf).strip()
            self._field = None

    def close(self) -> None:
        super().close()
        self._flush()


def _html_posts(data: bytes, origin: str) -> list[dict[str, Any]]:
    parser = _HtmlPosts()
    parser.feed(data.decode("utf-8", errors="replace"))
    parser.close()
    posts = []
    for row in parser.posts:
        stamp = row.get("time") or ""
        try:
            when: Optional[str] = datetime.strptime(stamp, _HTML_DATE).strftime("%Y-%m-%d %H:%M")
        except ValueError:
            when = stamp[:60] or None  # a localized date is kept as written, not guessed
        posts.append({"text": _clean(row.get("caption")), "time": when, "link": _clean(row.get("link")) or None,
                      "origin": origin})
    return posts


def _read_member(archive: zipfile.ZipFile, info: zipfile.ZipInfo, budget: int, cap: int) -> bytes:
    if info.flag_bits & 0x1:
        raise InstagramImportError(400, "archive_encrypted", "the zip is password protected")
    limit = min(cap, budget)
    with archive.open(info) as fh:
        data = fh.read(limit + 1)  # the header's size is not trusted
    if len(data) > limit:
        raise InstagramImportError(413, "archive_too_large", "a posts file in the zip is larger than Sai accepts")
    return data


def parse_export(blob: Any) -> list[dict[str, Any]]:
    """Posts of an Instagram export zip (path or file object), oldest first when dated.

    Raises InstagramImportError with a code the caller can show."""
    try:
        archive = zipfile.ZipFile(blob)
    except (zipfile.BadZipFile, OSError):
        raise InstagramImportError(400, "archive_invalid", "the file is not a readable zip") from None
    posts: list[dict[str, Any]] = []
    spent = 0
    with archive:
        infos = archive.infolist()
        if len(infos) > MAX_MEMBERS:
            raise InstagramImportError(413, "archive_too_many_files", "the zip holds more files than Sai accepts")
        for info in infos:
            name = info.filename.replace("\\", "/")
            found = None if info.is_dir() else _POSTS.search(posixpath.normpath(name))
            if not found:
                continue
            try:
                origin = _clean(name)
                data = _read_member(archive, info, TOTAL_BYTES - spent,
                                    MEMBER_BYTES if found.group(2) == "json" else HTML_BYTES)
                spent += len(data)
                if found.group(2) == "json":
                    try:
                        raw = json.loads(data.decode("utf-8"))
                    except (UnicodeDecodeError, ValueError):
                        raise InstagramImportError(400, "instagram_json_invalid", f"{name} is not valid JSON") from None
                    posts += _json_posts(raw, origin)
                else:
                    posts += _html_posts(data, origin)
            except (zipfile.BadZipFile, OSError, EOFError, RuntimeError, NotImplementedError):
                raise InstagramImportError(400, "archive_invalid", f"{name} cannot be read from the zip") from None
            if len(posts) > MAX_POSTS:
                raise InstagramImportError(413, "instagram_too_many_posts", f"an import holds at most {MAX_POSTS} posts")
    posts = [p for p in posts if p["text"]]
    if not posts:
        raise InstagramImportError(
            400, "not_instagram_export",
            "no Instagram posts found; export your data from Instagram as JSON or HTML and choose Posts")
    return sorted(posts, key=lambda p: p["time"] or "~")


def to_documents(posts: list[dict[str, Any]]) -> dict[str, bytes]:
    """One Markdown document per month, so a staged source stays a readable size and each
    post keeps its time, origin file and media path."""
    months: dict[str, list[str]] = {}
    for p in posts:
        month = (p["time"] or "")[:7] if re.match(r"\d{4}-\d{2}", p["time"] or "") else "undated"
        lines = [f"## {p['time'] or 'undated'}", "", p["text"], "", f"來源：Instagram 匯出檔 {p['origin']}"]
        if p["link"]:
            lines.append(f"媒體路徑：{p['link']}")
        months.setdefault(month, []).append("\n".join(lines))
    return {f"instagram-{m}.md": (f"# Instagram 貼文 {m}\n\n" + "\n\n".join(rows) + "\n").encode("utf-8")
            for m, rows in sorted(months.items())}


__all__ = ["InstagramImportError", "fix_mojibake", "parse_export", "to_documents"]
