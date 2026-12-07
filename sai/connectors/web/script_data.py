"""Text a page keeps in JavaScript data, read without running any code.

Some pages hold their content in literals (`var CH=[[1,'title',['item'],'note'],...]`) and
build the page in the browser. `read_scripts` finds array and object literals with one pass
over the code. Each entry of the data becomes one block without a blank line, so an entry
stays one segment. A value that is an expression is left out and its neighbours stay.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Iterator, Optional, Union

MAX_DEPTH = 32
SHORT = 40
#: A literal with less text than this is interface labels, not content: Chinese, Japanese or Korean
#: characters, or sentences in another script (a code library holds a few messages).
MIN_CJK = 16
MIN_SENTENCES = 3
#: A bundled library documents its options in a few sentences: less than this share of its code.
MIN_SENTENCE_SHARE = 0.05
HEADING = "## 網頁互動內容"

_JS_TYPES = frozenset({"", "module", "text/javascript", "application/javascript", "text/ecmascript",
                       "application/ecmascript", "text/babel"})
_SPACE = re.compile(r"(?:\s+|//[^\n]*)+")
_NAME = re.compile(r"[^\W\d][\w$]*|[$#@][\w$]*")
_NUMBER = re.compile(r"0[xXbBoO][\da-fA-F_]+n?|(?:\d[\d_]*\.?[\d_]*|\.\d[\d_]*)(?:[eE][+-]?\d+)?n?")
_PUNCT = re.compile(r"=>|\?\.(?!\d)|\.\.\.|&&|\|\||\?\?|\+\+|--|[\s\S]")
_BODY = {
    "'": re.compile(r"[^'\\\n]*(?:\\[\s\S][^'\\\n]*)*"),
    '"': re.compile(r'[^"\\\n]*(?:\\[\s\S][^"\\\n]*)*'),
    "`": re.compile(r"[^`\\$]*(?:(?:\\[\s\S]|\$(?!\{))[^`\\$]*)*"),
}
_REGEX = re.compile(r"(?:[^/\\\[\n]|\\[^\n]|\[(?:[^\]\\\n]|\\[^\n])*\])+/[a-z]*")
_ESCAPE = re.compile(r"\\(?:u\{([\da-fA-F]{1,6})\}|u([\da-fA-F]{4})|x([\da-fA-F]{2})|(\r\n|[\s\S]))")
_ESCAPED = {"n": "\n", "t": "\t", "r": "\n", "b": "", "f": "", "v": " ", "0": "", "\n": "", "\r\n": "", "\r": ""}
_KEYWORDS = frozenset({"return", "typeof", "case", "in", "of", "new", "delete", "void", "throw", "else", "do",
                       "yield", "await", "default", "instanceof"})
_WORDS: dict[str, Any] = {"true": True, "false": False, "null": None, "undefined": None}
_BEFORE_OBJECT = frozenset({"(", ",", "[", "=", ":", "?", "&&", "||", "??", "...", "return", "default", "yield"})

_CJK = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")
_LETTER = re.compile(r"[^\W_]")
_NOT_PROSE = re.compile(
    r"#[\da-f]{3,8}|(?:rgba?|hsla?|var|url|calc|translate\w*|linear-gradient)\(.*"
    r"|(?:https?:|data:|mailto:|//|\.{0,2}/|[#.][a-z_-])\S*"
    r"|-?[\d.]+(?:px|em|rem|vh|vw|deg|ms)"
    r"|m\s?-?[\d.][mlhvcsqtaz\d\s.,-]*"
    r"|[a-z]-[a-z\d-]+|[a-z\d]+(?:_[a-z\d]+)+", re.I | re.S)
_CODE = re.compile(
    r"=>|\bfunction\b[^.]{0,40}\(|\b(?:const|let|var)\s[\w{\[]|\breturn\b.{0,200};|\bimport\b.{0,200}\bfrom\b"
    r"|\w\(.{0,200}\)\s?[;{]|[\w-]\s?:\s?[^;{}\n]{1,80};|\{ {0,8}\n|/>|&&|\|\||===", re.S)
_ROW_ID = re.compile(r"[A-Za-z]{1,3}\d+[a-z]?")
_ENUM = re.compile(r"[a-z][a-z\d]*")

Scalar = Union[str, int, float, bool, None]


@dataclass
class ScriptText:
    blocks: list[str] = field(default_factory=list)
    unread_chars: int = 0


class _Frame:
    """One open bracket. `kind`: A array literal, O object literal, B code block, P any other, T `${`."""

    __slots__ = ("kind", "start", "in_literal", "depth", "fields", "key", "in_key", "value", "state", "plus")

    def __init__(self, kind: str, start: int, parent: Optional["_Frame"]) -> None:
        self.kind, self.start = kind, start
        literal = parent is not None and parent.kind in "AO"
        self.in_literal = kind != "B" and parent is not None and (literal or parent.in_literal)
        self.depth = parent.depth + 1 if literal and parent is not None else 1
        self.fields: list[tuple[Any, Any]] = []
        self.next_slot()

    def next_slot(self) -> None:
        self.key: Any = len(self.fields)
        self.in_key = self.kind == "O"
        self.value: Any = None
        self.state = "empty"
        self.plus = False

    def put(self, value: Any) -> None:
        if self.kind not in "AO":
            return
        if self.in_key:
            self.key = value if isinstance(value, str) else None
        elif self.state == "empty":
            self.value, self.state = [value] if isinstance(value, str) else value, "value"
        elif self.state == "value" and self.plus and isinstance(value, str):
            self.value.append(value)
            self.plus = False
        else:
            self.state = "code"

    def operator(self, op: str) -> None:
        if self.kind not in "AO" or self.in_key:
            return
        if op == "+" and self.state == "value" and type(self.value) is list and not self.plus:
            self.plus = True
        elif not (self.state == "empty" and op in "+-"):
            self.state = "code"

    def end_slot(self) -> None:
        if self.in_key and self.kind == "O":
            self.next_slot()
            return
        value = self.value if self.state == "value" and not self.plus else None
        self.fields.append((self.key, "".join(value) if type(value) is list else value))
        self.next_slot()


@dataclass
class _Node:
    """A closed literal. An array's keys are its positions."""

    array: bool
    fields: list[tuple[Any, Any]]

    def values(self) -> list[Any]:
        return [v for _k, v in self.fields]


def _char(code: int) -> str:
    return chr(code) if code <= 0x10FFFF else ""


def _unescape(raw: str) -> str:
    if "\\" not in raw:
        text = raw
    else:
        text = _ESCAPE.sub(lambda m: _char(int(m[1] or m[2] or m[3], 16)) if m[4] is None
                           else _ESCAPED.get(m[4], m[4]), raw)
    # \ud83d\ude00 is one character in JavaScript. A lone half cannot be stored as UTF-8.
    return text.encode("utf-16", "surrogatepass").decode("utf-16", "replace")


def _scan(code: str) -> tuple[list[_Node], list[str]]:
    """Every outermost literal in the order it starts, and every string in the code."""
    roots: list[tuple[int, _Node]] = []
    strings: list[str] = []
    stack = [_Frame("B", 0, None)]
    prev = ";"
    pos, size, no_regex_before = 0, len(code), 0

    def template(at: int) -> int:
        nonlocal prev
        m = _BODY["`"].match(code, at)
        end = m.end() if m else at
        strings.append(_unescape(code[at:end]))
        if code.startswith("${", end):
            stack[-1].operator("${")
            stack.append(_Frame("T", end, stack[-1]))
            prev = "("
            return end + 2
        prev = "value"
        return end + 1

    while pos < size:
        space = _SPACE.match(code, pos)
        if space:
            pos = space.end()
            continue
        ch = code[pos]
        top = stack[-1]
        if code.startswith("/*", pos):
            end = code.find("*/", pos + 2)
            pos = size if end < 0 else end + 2
            continue
        if ch in "'\"":
            m = _BODY[ch].match(code, pos + 1)
            end = m.end() if m else pos + 1
            if code.startswith(ch, end):
                text = _unescape(code[pos + 1:end])
                strings.append(text)
                top.put(text)
            else:
                top.operator("unclosed")
            pos, prev = end + 1, "value"
            continue
        if ch == "`":
            before = len(strings)
            pos = template(pos + 1)
            if stack[-1] is top:
                top.put(strings[before])
            continue
        if ch == "/" and prev not in ("value", "name", ")", "]") and pos >= no_regex_before:
            m = _REGEX.match(code, pos + 1)
            if m:
                top.operator("regex")
                pos, prev = m.end(), "value"
                continue
            line = code.find("\n", pos)
            no_regex_before = size if line < 0 else line
        m = _NAME.match(code, pos)
        if m:
            word, pos = m[0], m.end()
            if top.kind == "O" and top.in_key:
                top.put(word)
                prev = "name"
            elif word in _WORDS and prev != ".":
                top.put(_WORDS[word])
                prev = "value"
            else:
                top.operator(word)
                prev = word if word in _KEYWORDS and prev != "." else "name"
            continue
        m = _NUMBER.match(code, pos)
        if m:
            pos, prev = m.end(), "value"
            top.put(_number(m[0], negative=code[m.start() - 1:m.start()] == "-"))
            continue
        m = _PUNCT.match(code, pos)
        op = m[0] if m else ch
        start, pos = pos, pos + len(op)
        if op == "[":
            literal = prev not in ("value", "name", ")", "]", "?.")
            if not literal:
                top.operator(op)
            stack.append(_Frame("A" if literal else "P", start, top))
        elif op == "{":
            if prev not in _BEFORE_OBJECT:
                top.operator(op)
            stack.append(_Frame("O" if prev in _BEFORE_OBJECT else "B", start, top))
        elif op == "(":
            if top.kind == "O" and top.in_key:
                top.in_key = False
            top.operator(op)
            stack.append(_Frame("P", start, top))
        elif op in ")]}":
            if len(stack) > 1:
                stack.pop()
                parent = stack[-1]
                if top.kind == "T":
                    pos = template(pos)
                    continue
                if top.kind in "AO":
                    if top.state != "empty" or top.in_key is False and top.kind == "O":
                        top.end_slot()
                    node = _Node(top.kind == "A", top.fields)
                    if parent.kind in "AO":
                        parent.put(node if top.depth <= MAX_DEPTH else None)
                    elif not top.in_literal:
                        roots.append((top.start, node))
        elif op == "," and top.kind in "AO":
            top.end_slot()
        elif op == ":" and top.kind == "O" and top.in_key:
            top.in_key = False
        elif op == ";" and top.kind == "O":
            # `case 1: {` opens a block, which only its first statement shows.
            top.kind, top.in_literal = "B", False
        else:
            top.operator(op)
        prev = op
    while len(stack) > 1:
        stack.pop()
    return [node for _start, node in sorted(roots, key=lambda r: r[0])], strings


def _number(raw: str, *, negative: bool) -> Scalar:
    text = raw.replace("_", "").rstrip("n") if raw[:2].lower() != "0x" else raw
    # int() refuses very long digit runs, and no reader needs them.
    if len(text) > 20:
        return None
    try:
        value: Union[int, float] = int(text) if text.isdecimal() and text.isascii() else float(text)
    except ValueError:
        return None
    return -value if negative else value


def _weight(text: str) -> int:
    """How much prose a string holds, in characters. Other scripts count half, and only as a sentence."""
    cjk = len(_CJK.findall(text))
    if cjk >= 2:
        return cjk
    letters = sum(map(str.isalpha, text))
    sentence = len(text.split()) >= 5 or (letters >= 30 and not text.isascii())
    return letters // 2 if sentence and letters >= 0.7 * len(text) else 0


def _flat(text: str) -> str:
    return "".join(_LETTER.findall(text))


class _Writer:
    def __init__(self, strip_markup: Callable[[str], str], names: frozenset[str]) -> None:
        self.strip_markup = strip_markup
        self.names = names
        self.used: list[str] = []

    def text(self, value: Any) -> str:
        if isinstance(value, bool) or value is None or isinstance(value, _Node):
            return ""
        if not isinstance(value, str):
            return f"{value:g}" if isinstance(value, float) else str(value)
        text = value.strip()
        if not _CJK.search(text) and (_NOT_PROSE.fullmatch(text) or _CODE.search(text)):
            return ""
        if "<" in text or "&" in text:
            text = self.strip_markup(text)
        text = "\n".join(line for line in (" ".join(ln.split()) for ln in text.split("\n")) if line)
        return text if _LETTER.search(text) else ""

    def entry(self, node: _Node, skip: frozenset[Any], answer: Any = None) -> list[str]:
        """The lines of one record: its name and short values, then its texts and lists in order."""
        head: list[tuple[Any, str]] = []
        body: list[str] = []
        run: list[str] = []

        def end_run() -> None:
            if run:
                body.append("／".join(run))
                run.clear()

        for key, value in node.fields:
            if key in skip:
                if key == answer and isinstance(value, str):
                    end_run()
                    body.append(f"（網頁標示的答案：{value}）")
                continue
            if isinstance(value, _Node):
                lines = self.items(value, options=answer is not None)
                if lines:
                    end_run()
                    if isinstance(key, str) and _CJK.search(key):
                        body.append(f"{key}：")
                    body += lines
                continue
            text = self.text(value)
            if not text:
                continue
            if isinstance(value, str):
                self.used.append(text)
            if len(text) <= SHORT and "\n" not in text:
                (run if body else head).append(text if body else (value, text))  # type: ignore[arg-type]
            else:
                end_run()
                body += text.split("\n")
        end_run()
        names = [i for i, (value, _t) in enumerate(head) if isinstance(value, str)]
        first = next((i for i in names if not _ENUM.fullmatch(head[i][1])), names[0] if names else None)
        if first is not None:
            head.insert(0, head.pop(first))
        line = "／".join(text for _v, text in head)
        if first is None and line and body:
            return [f"{body[0]}（{line}）", *body[1:]]
        return [line, *body] if line else body

    def items(self, node: _Node, options: bool = False) -> list[str]:
        """A list inside a record, one `- ` item per value. A list of code names is left out, never quiz `options`."""
        values = node.values()
        if not node.array and not _is_map(node):
            return _item(self.entry(node, frozenset()))
        texts = [v for v in values if isinstance(v, (str, _Node))]
        if not texts or (not options and all(isinstance(v, str) and _ENUM.fullmatch(v) for v in texts)
                         and sum(v in self.names for v in texts) * 2 >= len(texts)):
            return []
        skip, answers = _columns(values, self.names)
        out: list[str] = []
        for key, value in node.fields:
            if isinstance(value, _Node):
                inner = self.entry(_answered(value, answers), skip, answers[1] if answers else None) \
                    if value.array or not _is_map(value) else self.items(value)
                if inner and isinstance(key, str) and _CJK.search(key):
                    inner = [f"{key}：{inner[0]}"] if len(inner) == 1 else [f"{key}：", *inner]
                out += _item(inner)
            else:
                text = self.text(value)
                if text:
                    if isinstance(value, str):
                        self.used.append(text)
                    out += _item(text.split("\n"))
        return out

    def root(self, node: _Node) -> tuple[list[tuple[list[str], list[str]]], bool]:
        """(lines, strings) of each entry, and whether the entries are questions with a marked answer."""
        out: list[tuple[list[str], list[str]]] = []
        quiz = False

        def write(lines: Callable[[], list[str]]) -> None:
            self.used = []
            written = lines()
            if written:
                out.append((written, self.used))

        def visit(node: _Node) -> None:
            nonlocal quiz
            values = node.values()
            if not any(isinstance(v, _Node) for v in values):
                write(lambda: self.items(node) if node.array else self.entry(node, frozenset()))
                return
            if any(isinstance(v, str) and self.text(v) for v in values):
                write(lambda: self.entry(node, frozenset()))
                return
            skip, answers = _columns(values, self.names)
            quiz = quiz or answers is not None
            for key, value in node.fields:
                if not isinstance(value, _Node):
                    continue
                named = isinstance(key, str) and bool(_CJK.search(key))
                if not named and not any(isinstance(v, str) and self.text(v) for v in value.values()):
                    visit(value)
                    continue
                write(lambda: ([f"{key}："] if named else [])
                      + self.entry(_answered(value, answers), skip, answers[1] if answers else None))

        visit(node)
        return out, quiz


def _is_map(node: _Node) -> bool:
    return not node.array and all(isinstance(v, _Node) or v is None for v in node.values())


def _item(lines: list[str]) -> list[str]:
    return [("- " if i == 0 else "  ") + line for i, line in enumerate(lines)]


def _walk(roots: Iterable[_Node]) -> Iterator[_Node]:
    todo = list(roots)
    while todo:
        node = todo.pop()
        yield node
        todo += [v for v in node.values() if isinstance(v, _Node)]


def _code_names(roots: list[_Node], page_ids: Iterable[str]) -> frozenset[str]:
    """Lower-case words the page's code uses as names.

    A word that only stands in a record can be content (a word list). It is a name when it is also
    an object key, an element id (`pin` for `i-pin`), or when a list of nothing but such words points at records.
    """
    names = {name for page_id in page_ids for name in (page_id, page_id.rpartition("-")[2])}
    firsts: set[str] = set()
    lists: list[list[str]] = []
    for node in _walk(roots):
        names.update(k for k, _v in node.fields if isinstance(k, str))
        rows = [v for v in node.values() if isinstance(v, _Node) and v.array and v.fields]
        firsts.update(r.fields[0][1] for r in rows if len(r.fields) > 2 and isinstance(r.fields[0][1], str))
        options = _quiz([dict(r.fields) for r in rows]) if rows else None
        for row in rows:
            lists += [[v for v in value.values()] for key, value in row.fields
                      if isinstance(value, _Node) and value.array and value.fields
                      and (options is None or key != options[0])
                      and all(isinstance(v, str) and _ENUM.fullmatch(v) for v in value.values())]
    for words in lists:
        if firsts.issuperset(words):
            names.update(words)
    return frozenset(n for n in names if _ENUM.fullmatch(n))


def _columns(values: Iterable[Any], names: frozenset[str]) -> tuple[frozenset[Any], Optional[tuple[Any, Any, int]]]:
    """What the same field of every record shows: (fields that are no text, quiz fields).

    A field that is 0 or 1 in every record is a switch for the page's code. A field of repeated
    lower-case words, or of words in `names`, is a key. Quiz fields are (options, answer, number of the first option).
    """
    rows = [dict(v.fields) for v in values if isinstance(v, _Node)]
    if len(rows) < 2:
        return frozenset(), None
    columns: dict[Any, list[Any]] = {}
    for row in rows:
        for key, value in row.items():
            if value is not None:
                columns.setdefault(key, []).append(value)
    skip = set()
    for key, cells in columns.items():
        if all(isinstance(c, (bool, int)) and c in (0, 1) for c in cells):
            skip.add(key)
        elif all(isinstance(c, str) for c in cells) and len(cells) > 1:
            distinct = len(set(cells))
            if all(_ENUM.fullmatch(c) for c in cells if c) and (
                    distinct <= len(cells) / 2 or sum(c in names for c in cells) > len(cells) / 2):
                skip.add(key)
            elif key in (0, "id") and distinct == len(cells) and all(_ROW_ID.fullmatch(c) for c in cells):
                skip.add(key)
    answers = _quiz(rows)
    if answers:
        skip.add(answers[1])
    return frozenset(skip), answers


def _quiz(rows: list[dict[Any, Any]]) -> Optional[tuple[Any, Any, int]]:
    keys = list(rows[0])
    for options, answer in zip(keys, keys[1:]):
        pairs = [(r.get(options), r.get(answer)) for r in rows]
        if not all(isinstance(o, _Node) and o.array and len(o.fields) > 1
                   and all(isinstance(v, str) for v in o.values())
                   and type(a) is int and 0 <= a <= len(o.fields) for o, a in pairs):
            continue
        asked = sum(any(isinstance(v, str) and re.search(r"[?？]", v) for v in r.values()) for r in rows)
        zero = any(a == 0 for _o, a in pairs)
        last = any(a == len(o.fields) for o, a in pairs)
        if asked * 2 >= len(rows) and not (zero and last):
            return options, answer, 1 if last else 0
    return None


def _answered(node: _Node, answers: Optional[tuple[Any, Any, int]]) -> _Node:
    """The record with its answer number replaced by that option's text: a reader would count from 1."""
    if answers is None:
        return node
    options, answer, first = answers
    row = dict(node.fields)
    chosen = row[options].values()[row[answer] - first]
    return _Node(node.array, [(k, chosen if k == answer else v) for k, v in node.fields])


def _pieces(texts: Iterable[str]) -> Iterator[str]:
    for text in texts:
        for line in text.split("\n"):
            yield _flat(line)


def read_scripts(scripts: Iterable[tuple[str, str]], page_blocks: Iterable[str], page_ids: Iterable[str],
                 strip_markup: Callable[[str], str]) -> ScriptText:
    """Blocks for the data in these (type, code) scripts. Text already in `page_blocks` is not repeated.

    A JSON script is mostly a framework's copy of the page, with settings no reader sees. It adds no block,
    but its text counts as unread when the page does not show it. Search metadata (ld+json) is ignored.
    """
    result = ScriptText()
    seen = set(_pieces(page_blocks))
    strings: list[str] = []
    groups = 0
    for kind, code in scripts:
        mime = kind.split(";")[0].strip().lower()
        if mime not in _JS_TYPES and mime != "application/json":
            continue
        roots, found = _scan(code)
        strings += found
        if mime not in _JS_TYPES:
            continue
        names = _code_names(roots, page_ids)
        written = [_Writer(strip_markup, names).root(root) for root in roots]
        weights = [[_weight(text) for _lines, used in entries for text in used] for entries, _quiz in written]
        cjk = [sum(_weight(t) for _lines, used in entries for t in used if _CJK.search(t)) >= MIN_CJK
               for entries, _quiz in written]
        sentences = [sum(w > 0 for w in row) >= MIN_SENTENCES for row in weights]
        other = 2 * sum(sum(row) for row, is_cjk, ok in zip(weights, cjk, sentences) if ok and not is_cjk)
        for (entries, quiz), is_cjk, ok in zip(written, cjk, sentences):
            if not is_cjk and not (ok and other >= MIN_SENTENCE_SHARE * len(code)):
                continue
            blocks = []
            for lines, used in entries:
                parts = [p for p in _pieces(used) if p]
                if any(p not in seen for p in parts):
                    blocks.append("\n".join(lines))
                    seen.update(parts)
            if blocks:
                groups += 1
                result.blocks += [f"{HEADING} {groups}" + ("：測驗" if quiz else ""), *blocks]
    for text in dict.fromkeys(strings):
        if _weight(text) >= 4 and (_CJK.search(text) or not _CODE.search(text)):
            plain = strip_markup(text) if "<" in text else text
            if _flat(text) not in seen and any(p not in seen for p in _pieces([plain])):
                result.unread_chars += _weight(plain)
    return result


__all__ = ["ScriptText", "read_scripts"]
