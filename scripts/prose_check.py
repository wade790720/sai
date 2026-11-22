"""Prose check: the mechanical part of the writing rules (AGENTS.md rule 7).

Reads only prose: Python comments and docstrings, JS/TS/CSS comments,
Markdown outside code, tables and quotes, YAML comments, the string values
of docs/source and ui/src/locales. Code and other string literals are never
read, so an em dash as an empty-value marker ('—') is fine.

    python scripts/prose_check.py                 # whole repository (CI)
    python scripts/prose_check.py --diff main     # lines changed since main
    python scripts/prose_check.py --files a.py    # these files, every line
    python scripts/prose_check.py --hook          # Claude Code PostToolUse

A line that must keep a flagged character carries `unslop: ignore` in a
comment. Exit 1 (2 for --hook) when anything is found.
"""
from __future__ import annotations

import argparse
import ast
import io
import json
import re
import subprocess
import sys
import tokenize
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Machine-written or quoted text: generated reports, model drafts and
# answers kept as evidence, test fixtures, data, the append-only log,
# retired docs and third-party notices.
EXCLUDE = re.compile(
    r"(^|/)(node_modules|fixtures|drafts|__screenshots__)/|^data/|^docs/legacy/|^docs/source/archive/"
    r"|^docs/source/LOG\.jsonl$|^ui/src/generated/|LICENSE|NOTICE"
    r"|^docs/reports/.*(lib-ideal-001-baseline|v1-5-acceptance-prep)\.md$|^docs/reports/chat-retrieval-eval/"
    r"|^docs/reports/2026-11-12-sai-392-cross-region-links\.md$"
    r"|^\.claude/skills/(?!unslop/)"
)
CODE_EXT = {".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".css", ".md", ".yaml", ".yml", ".json"}
JSON_PROSE = re.compile(r"^(docs/source/|ui/src/locales/)")
YAML_VALUES = re.compile(r"^docs/source/")

CJK = "぀-ヿ㐀-鿿"  # kana and ideographs, not CJK punctuation
WORDCH = rf"[A-Za-z0-9{CJK}`)\]」』）]"
# A dash between words is a sentence connector. A lone dash next to
# punctuation or a bracket ("| — |", "「—」", "'—'") is a symbol and passes.
DASH_PROSE = re.compile(rf"(?<={WORDCH})[ \t]?—[ \t]?(?=[A-Za-z0-9{CJK}`(\[「『（\"'*])|(?<={WORDCH})[ \t]+—[ \t]*$|——")
# A curly quote used as a quote mark. Two side by side, or one in a character
# class, name the characters themselves and pass.
CURLY = re.compile("(?<![“”‘’\\[])[“”‘’](?![“”‘’\\]])")
EN_WORDS = (
    "additionally|crucial|delve[sd]?|delving|enduring|fostering|garner(?:s|ed)?|interplay|intricate|pivotal"
    "|underscores|underscored|tapestry|testament|vibrant|seamless(?:ly)?"
    "|utili[sz](?:e|es|ed|ing)|leverag(?:e|es|ed|ing)|facilitat(?:e|es|ed|ing)|numerous"
)
VOCAB = re.compile(rf"\b({EN_WORDS})\b|\b(serves as|stands as|boasts|in order to|due to the fact that"
                   r"|it is important to note|in the event that|not just\b[^.\n]{0,40}\bbut)\b"
                   r"|(至關重要|深入探討|賦能|助力|無縫|全方位|一站式|毋庸置疑|值得注意的是|總而言之|綜上所述)", re.I)
BOLD_LABEL = re.compile(r"^\s*(?:[-*]|\d+\.)?\s*\*\*([^*\n]{1,40}?)(?:\*\*[:：]|[:：]\*\*)\s*(?=\S)(?!\*\*)(.*)$")
# "**Date:** 2026-11-22" is a field with a value, not a header before prose
FIELDS = {"標題", "狀態", "日期", "分支", "執行者", "作者", "工單", "Notion", "Owner", "Title", "Status", "Date",
          "Branch", "Ticket", "Author", "Project root", "Project path"}
TITLE_CASE = re.compile(r"^#{1,6}\s+(?:[A-Z][a-z]+\s+){2,}[A-Z][a-z]+\s*$")
EMOJI = re.compile("^\\s*(#{1,6}|[-*]|\\d+\\.)\\s.*[\U0001F300-\U0001FAFF✅❌⭐✨❗]")
IGNORE = "unslop: ignore"


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    col: int
    rule: str
    message: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line}:{self.col}  unslop/{self.rule}  {self.message}"


def check_text(path: str, line: int, col: int, text: str, markdown: bool = False) -> list[Finding]:
    """Findings for one line of prose. `col` is where `text` starts (1-based)."""
    if IGNORE in text:
        return []
    out = []

    def add(m, rule, msg):
        out.append(Finding(path, line, col + m.start(), rule, msg))

    for m in DASH_PROSE.finditer(text):
        add(m, "13", "em dash between words; use a period or a comma")
    for m in CURLY.finditer(text):
        add(m, "19", "curly quote; use a straight quote (「」 in Chinese)")
    for m in VOCAB.finditer(text):
        add(m, "7", f"'{m[0]}' reads as filler; say the plain thing")
    if markdown:
        m = BOLD_LABEL.match(text)
        rest = m[2].strip() if m else ""
        if m and m[1].strip() not in FIELDS and (len(rest) > 25 or re.search(r"[。.!?！？]$", rest)):
            add(m, "16", "bold label and colon before prose; end the label with a period")
        if TITLE_CASE.match(text):
            out.append(Finding(path, line, col, "17", "Title Case heading; use sentence case"))
        if EMOJI.match(text):
            out.append(Finding(path, line, col, "18", "decorative emoji in a heading or list item"))
    return out


# --- extraction: (line, col, text, markdown) for every prose line --------------------

def _python(src: str):
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return
    doc_rows = {n.lineno for n in ast.walk(tree)
                if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str)}
    for tok in tokenize.generate_tokens(io.StringIO(src).readline):
        if tok.type == tokenize.COMMENT or (tok.type == tokenize.STRING and tok.start[0] in doc_rows):
            for i, part in enumerate(tok.string.split("\n")):
                yield tok.start[0] + i, (tok.start[1] if i == 0 else 0) + 1, part, False


def js_comments(src: str):
    """(offset, text) of every comment, from a small lexer that knows strings,
    template literals and regex literals well enough to not mistake them."""
    i, n, out = 0, len(src), []
    depth = []  # template-literal brace depths
    prev = ""   # last significant character, for regex vs division
    regex_after = set("(,=:[!&|?{};+-*%<>~^") | {""}
    keywords = ("return", "typeof", "case", "in", "of", "delete", "void", "throw", "new", "else", "yield", "await")
    while i < n:
        c = src[i]
        if c == "/" and src.startswith("//", i):
            j = src.find("\n", i)
            j = n if j < 0 else j
            out.append((i, src[i:j])); i = j; continue
        if c == "/" and src.startswith("/*", i):
            j = src.find("*/", i + 2)
            j = n if j < 0 else j + 2
            out.append((i, src[i:j])); i = j; continue
        if c in "'\"":
            j = i + 1
            while j < n and src[j] != c and src[j] != "\n":
                j += 2 if src[j] == "\\" else 1
            i = j + 1; prev = "a"; continue
        if c == "`" or (c == "}" and depth and depth[-1] == 0):
            if c == "}":
                depth.pop()
            j = i + 1
            while j < n and src[j] != "`":
                if src[j] == "\\":
                    j += 2; continue
                if src.startswith("${", j):
                    break
                j += 1
            if j < n and src[j] == "`":
                i = j + 1; prev = "a"; continue
            depth.append(0); i = j + 2; prev = "{"; continue
        if c == "/":
            word = re.search(r"([A-Za-z_$][\w$]*)\s*$", src[max(0, i - 20):i])
            if prev in regex_after or (word and word[1] in keywords):
                j, cls = i + 1, False
                while j < n and src[j] != "\n":
                    if src[j] == "\\":
                        j += 2; continue
                    if src[j] == "[":
                        cls = True
                    elif src[j] == "]":
                        cls = False
                    elif src[j] == "/" and not cls:
                        break
                    j += 1
                i = j + 1; prev = "a"; continue
        if c == "{" and depth:
            depth[-1] += 1
        elif c == "}" and depth:
            depth[-1] -= 1
        if not c.isspace():
            prev = c if not (c.isalnum() or c in "_$") else "a"
            if c in ")]":
                prev = "a"
        i += 1
    return out


def _offset_rows(src: str):
    starts, pos = [], 0
    for line in src.split("\n"):
        starts.append(pos); pos += len(line) + 1
    return starts


def _ranges(src: str, ranges):
    starts = _offset_rows(src)
    import bisect
    for off, text in ranges:
        row = bisect.bisect_right(starts, off)
        for k, part in enumerate(text.split("\n")):
            yield row + k, (off - starts[row - 1] if k == 0 else 0) + 1, part, False


def _markdown(src: str):
    fence = False
    for row, line in enumerate(src.split("\n"), 1):
        st = line.lstrip()
        if st.startswith("```"):
            fence = not fence; continue
        if fence or st.startswith(("|", ">", "<!--")):
            continue
        text = re.sub(r"`[^`\n]*`", lambda m: "`" + " " * (len(m[0]) - 2) + "`", line)  # inline code
        yield row, 1, text, True


def _yaml(src: str, values: bool):
    for row, line in enumerate(src.split("\n"), 1):
        if values:
            yield row, 1, line, False
        else:
            m = re.search(r"(^|\s)#.*$", line)
            if m:
                yield row, m.start() + 1, m[0], False


def _json(src: str):
    for row, line in enumerate(src.split("\n"), 1):
        for m in re.finditer(r'"(?:[^"\\\n]|\\.)*"', line):
            yield row, m.start() + 1, m[0], False


def prose_lines(rel: str, src: str):
    ext = Path(rel).suffix
    if ext == ".py":
        yield from _python(src)
    elif ext in {".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"}:
        yield from _ranges(src, js_comments(src))
    elif ext == ".css":
        yield from _ranges(src, [(m.start(), m[0]) for m in re.finditer(r"/\*[\s\S]*?\*/", src)])
    elif ext == ".md":
        yield from _markdown(src)
    elif ext in {".yaml", ".yml"}:
        yield from _yaml(src, bool(YAML_VALUES.match(rel)))
    elif ext == ".json" and JSON_PROSE.match(rel):
        yield from _json(src)


def check_file(rel: str, src: str, only_rows: set[int] | None = None) -> list[Finding]:
    if IGNORE in src.split("\n", 1)[0]:
        return []
    found = []
    for row, col, text, md in prose_lines(rel, src):
        if only_rows is None or row in only_rows:
            found += check_text(rel, row, col, text, markdown=md)
    return found


# --- which files and lines ---------------------------------------------------------

def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8").stdout


def tracked_files() -> list[str]:
    files = _git("ls-files").split("\n") + _git("ls-files", "--others", "--exclude-standard").split("\n")
    return sorted({f for f in files if f and Path(f).suffix in CODE_EXT and not EXCLUDE.search(f)})


def changed_rows(base: str, paths: list[str] | None = None) -> dict[str, set[int] | None]:
    """Rows added since `base` (working tree included); untracked files: every row."""
    diff = _git("diff", "--unified=0", "--no-color", base, "--", *(paths or []))
    rows: dict[str, set[int] | None] = {}
    current = None
    for line in diff.split("\n"):
        if line.startswith("+++ "):
            current = line[6:] if line.startswith("+++ b/") else None
            if current:
                rows.setdefault(current, set())
        elif line.startswith("@@") and current:
            m = re.search(r"\+(\d+)(?:,(\d+))?", line)
            start, count = int(m[1]), int(m[2] or 1)
            rows[current].update(range(start, start + count))
    for f in _git("ls-files", "--others", "--exclude-standard", "--", *(paths or [])).split("\n"):
        if f:
            rows[f] = None
    return rows


def run(targets: dict[str, set[int] | None]) -> list[Finding]:
    found = []
    for rel, only in sorted(targets.items()):
        rel = rel.replace("\\", "/")
        if Path(rel).suffix not in CODE_EXT or EXCLUDE.search(rel):
            continue
        p = ROOT / rel
        if not p.is_file():
            continue
        found += check_file(rel, p.read_text(encoding="utf-8", errors="replace"), only)
    return found


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--diff", metavar="BASE", help="only lines changed since BASE")
    ap.add_argument("--files", nargs="+", help="check these files, every line")
    ap.add_argument("--hook", action="store_true", help="read a Claude Code PostToolUse event on stdin")
    args = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")  # file names and words may be Chinese

    if args.hook:
        try:
            event = json.load(sys.stdin)
        except ValueError:
            return 0
        path = (event.get("tool_input") or {}).get("file_path") or ""
        try:
            rel = Path(path).resolve().relative_to(ROOT).as_posix()
        except ValueError:
            return 0  # outside this repository
        tracked = bool(_git("ls-files", "--", rel).strip())
        found = run(changed_rows("HEAD", [rel]) if tracked else {rel: None})
        if found:
            print("Writing rules (AGENTS.md rule 7, .claude/skills/unslop) flag lines you just wrote:", file=sys.stderr)
            print("\n".join(map(str, found)), file=sys.stderr)
            return 2
        return 0

    if args.files:
        targets = {f: None for f in args.files}
    elif args.diff:
        targets = changed_rows(args.diff)
    else:
        targets = {f: None for f in tracked_files()}
    found = run(targets)
    for f in found:
        print(f)
    if found:
        print(f"\n{len(found)} finding(s). Fix the line, or add `{IGNORE}` in a comment when the character is the point.")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
