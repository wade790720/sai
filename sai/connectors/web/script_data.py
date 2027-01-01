"""Text a page keeps in JavaScript data, read without running any code.

Some pages hold their content in literals (`var CH=[[1,'title',['item'],'note'],...]`) and
build the page in the browser. `read_scripts` finds array and object literals with one pass
over the code. Each entry of the data becomes one block without a blank line, so an entry
stays one segment. A value that is an expression is left out and its neighbours stay.
"""

from __future__ import annotations

import re
from bisect import bisect
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any

MAX_DEPTH = 32
SHORT = 40
#: A literal with less text than this is interface labels, not content: Chinese, Japanese or Korean
#: characters, or sentences in another script (a code library holds a few messages).
MIN_CJK = 16
MIN_SENTENCES = 3
#: A bundled library documents its options in a few sentences: less than this share of its code.
MIN_SENTENCE_SHARE = 0.05
HEADING = "網頁互動內容"
QUIZ = "測驗"
_MADE_UP = re.compile(rf"^((?:#+ )?){HEADING} \d+(?:：(?:{QUIZ}$)?|$)")
#: A field of a record that is only the page or the chapter it comes from. A sentence that starts with one is not.
_PLACE = re.compile(
    r"(?:pp?\.|頁)\s?\d+(?:\s?[–-]\s?\d+)?"
    r"|第\s?[\d一二三四五六七八九十百–-]+\s?[章篇部課節講][^。！？!?，,；;]{0,40}"
    r"|(?:chapter|ch|part)\.?\s?(?:\d+|[ivx]+)\b[^。！？!?；;]{0,60}",
    re.IGNORECASE,
)
#: A line that starts with one of these points at another place and does not say where the record comes from. A word that
#: can also begin a title (參照組, 參考價格, 見習) needs an end, a colon or an opening bracket after it. Only 參考 and
#: 參照 may have a number (1.參考：) and any bracket after them: 見〈桃花源記〉 and See (film) are titles. So is
#: 2 參考(書): a number with no mark after it counts only before a colon.
_ELSEWHERE = re.compile(
    r"\W*(?:請?(?:參[見閱]|[另詳]見|see also\b"
    r"|(?:見|延伸閱讀|see|cf\.?|references?|further reading)\s*(?:$|[:：《「]))"
    r"|(?:註\W+)?(?:(?:(?:[\d一二三四五六七八九十]+[^\w\s])+[\d一二三四五六七八九十]*|[①-⑳])\W*)?"
    r"請?參(?:照|考(?:資料|書目|文獻)?)\s*(?:$|[:：《〈「『【〔［＜（<(\[])"
    r"|[\d一二三四五六七八九十][\d一二三四五六七八九十\W]*請?參(?:照|考(?:資料|書目|文獻)?)\s*[:：])",
    re.IGNORECASE,
)
#: Script text read per page. Hostile code takes up to 9 s per million characters and an import reads a page
#: up to 3 times under the collection lock.
#: shortcut: scripts are read in page order, so a bundle this large hides the data after it; the page then counts
#: as incomplete.
MAX_CODE = 1_000_000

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
    r"|[a-z]-[a-z\d-]+|[a-z\d]+(?:_[a-z\d]+)+",
    re.IGNORECASE | re.DOTALL,
)
_CODE = re.compile(
    r"=>|\bfunction\b[^.]{0,40}\(|\b(?:const|let|var)\s[\w{\[]|\breturn\b.{0,200};|\bimport\b.{0,200}\bfrom\b"
    r"|\w\(.{0,200}\)\s?[;{]|[\w-]\s?:\s?[^;{}\n]{1,80};|\{ {0,8}\n|/>|&&|\|\||===",
    re.DOTALL,
)
_VALUE = re.compile(r"(?!\s*(?:#|p\.|pp\.|頁|第|ch|rule|point))(?=.*\d).{1,20}", re.IGNORECASE)
_NON_LATIN = re.compile(r"[\u0370-\ud7af]+")

_OPTION_KEYS = frozenset({"o", "opts", "options", "choices"})
_ANSWER_KEYS = frozenset({"a", "ans", "answer", "correct", "right", "ok", "truth", "isTrue", "isCorrect", "tf"})
_JUDGING_KEYS = frozenset({"good", "bad", "right", "wrong", "do", "dont", "true", "false", "myth", "fact", "pros", "cons"})
_NUMBER_KEYS = frozenset({"n", "no", "num", "number", "ch", "chapter", "page", "year", "rank", "step"})
#: A label the page's code writes on every item of a list, and names that say the same without a label.
_MARK = re.compile(r"\W*(迷思|誤區|陷阱|地雷|反例|常見錯誤|錯誤示範|錯誤做法)\W*")
_MARK_HINT = re.compile(r"myth|misconception|迷思|誤區", re.IGNORECASE)
_TAG = re.compile(r"<[^<>]*>")
_EACH = (".forEach", ".map")
_EACH_CALL = re.compile(r"(?<![\w$.])([\w$]{1,40})\.(?:forEach|map)\(")
_EACH_HERE = re.compile(r"\s*\.(?:forEach|map)\(")
_ASSIGNED = re.compile(r"([\w$]{1,40})\s*=\s*$")
#: The page's code strikes one field of a record out and shows another: 'class="bad">'+s[0]+'...class="good">'+s[1].
_JUDGED = re.compile(r"class=[\"'](bad|good)[\"']>$")
_FIELD = re.compile(r"\s*\+\s*([\w$]{1,40})\[(\d{1,2})\]")
_EACH_ITEM = re.compile(r"\(\s*(?:function\s*)?\(?\s*([\w$]{1,40})")
_LIST_ARGUMENT = re.compile(r"function\s+([\w$]{1,40})\(([\w$,\s]{1,100})\)\s*\{\s*([\w$]{1,40})\.(?:forEach|map)$")
#: Functions looked up per script. Each lookup reads the whole script.
MAX_LOOKUPS = 20
DO_NOT_SAY, SAY = "不要這樣說：", "改成："
_CONSTANT = re.compile(r"\b(?:var|let|const)\s+([\w$]{1,40})\s*=\s*(?:'([^'\\\n]{0,200})'|\"([^\"\\\n]{0,200})\")\s*;")
_SET = re.compile(r"(?<![\w$.])([\w$]{1,40})\s*\+?=(?![=>])")
_ROW_ID = re.compile(r"[A-Za-z]{1,3}\d+[a-z]?")
_ENUM = re.compile(r"[a-z][a-z\d]*")

Scalar = str | int | float | bool | None


@dataclass
class ScriptText:
    blocks: list[str] = field(default_factory=list)
    unread_chars: int = 0


class _Frame:
    """One open bracket. `kind`: A array literal, O object literal, B code block, P any other, T `${`."""

    __slots__ = (
        "depth",
        "fields",
        "in_key",
        "in_literal",
        "key",
        "kind",
        "named",
        "plus",
        "start",
        "state",
        "text",
        "value",
    )

    def __init__(self, kind: str, start: int, parent: _Frame | None) -> None:
        self.kind, self.start = kind, start
        literal = parent is not None and parent.kind in "AO"
        self.in_literal: bool = kind != "B" and parent is not None and (literal or parent.in_literal)
        self.depth: int = parent.depth + 1 if literal and parent is not None else 1
        self.fields: list[tuple[Any, Any]] = []
        self.next_slot()

    def next_slot(self) -> None:
        self.key: Any = len(self.fields)
        self.in_key = self.kind == "O"
        self.value: Any = None
        self.state = "empty"
        self.plus = self.text = self.named = False

    def put(self, value: Any) -> None:
        if self.kind not in "AO":
            return
        if self.in_key:
            self.key = value if isinstance(value, str) else None
            return
        self.text = self.text or isinstance(value, str)
        if self.state == "empty":
            self.value, self.state = [value] if isinstance(value, str) else value, "value"
        elif self.state == "value" and self.plus and isinstance(value, str):
            self.value.append(value)
            self.plus = False
        else:
            self.state = "code"

    def name(self, text: str) -> None:
        """A variable: it stands for `text` when it is joined to a string."""
        self.named = True
        if self.state == "empty":
            self.value, self.state = [text], "value"
        elif self.state == "value" and self.plus:
            self.value.append(text)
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
        if type(value) is list:
            value = "".join(value)
            if self.named and not (self.text and _weight(value)):
                value = None
        self.fields.append((self.key, value))
        self.next_slot()


@dataclass
class _Node:
    """A closed literal. An array's keys are its positions.

    `mark` is the judgment the page's code writes on every item (迷思), "" when only a name in the code hints at one.
    `labels` go before the text of these fields.
    """

    array: bool
    fields: list[tuple[Any, Any]]
    mark: str | None = None
    labels: Mapping[Any, str] = field(default_factory=dict)

    def values(self) -> list[Any]:
        return [v for _k, v in self.fields]


@dataclass(frozen=True)
class _Shape:
    """What the fields of a group of records are. `skip` fields are no text.

    Quiz: `options`, `answer` (None when the page marks none) and the number of the first option.
    `verdict` is the field that says whether the record's statement is true.
    """

    skip: frozenset[Any] = frozenset()
    options: Any = None
    answer: Any = None
    first: int = 0
    verdict: Any = None


def _unescape(raw: str) -> str:
    if "\\" not in raw:
        text = raw
    else:
        text = _ESCAPE.sub(lambda m: chr(min(int(m[1] or m[2] or m[3], 16), 0x10FFFF)) if m[4] is None
                           else _ESCAPED.get(m[4], m[4]), raw)
    # \ud83d\ude00 is one character in JavaScript. A lone half cannot be stored as UTF-8.
    return text.encode("utf-16", "surrogatepass").decode("utf-16", "replace")


def _scan(code: str) -> tuple[list[_Node], list[str]]:
    """Every outermost literal in the order it starts, and every string in the code."""
    roots: list[tuple[int, int, _Node]] = []
    marks: dict[int, str] = {}
    judged: dict[int, set[tuple[str, str, int]]] = {}
    constants = _constants(code)
    strings: list[str] = []
    stack = [_Frame("B", 0, None)]
    prev = ";"
    pos, size, no_regex_before = 0, len(code), 0

    def each_call() -> int | None:
        return next((f.start for f in reversed(stack[-12:]) if f.kind == "P" and code.endswith(_EACH, 0, f.start)), None)

    def found(text: str, after: int) -> None:
        strings.append(text)
        shown = _JUDGED.search(text[-20:])
        item = _FIELD.match(code, after) if shown and prev not in ("?", ":") else None
        if shown and item:
            call = each_call()
            if call is not None:
                judged.setdefault(call, set()).add((shown[1], item[1], int(item[2])))
        if len(text) > 200 or prev in ("?", ":") or not (_MARK_HINT.search(text) or _CJK.search(text)):
            return
        label = _MARK.fullmatch(_TAG.sub("", text))
        if label or _MARK_HINT.search(text):
            call = each_call()
            if call is not None:
                marks[call] = label[1] if label else marks.get(call, "")

    def template(at: int) -> int:
        nonlocal prev
        m = _BODY["`"].match(code, at)
        end = m.end() if m else at
        found(_unescape(code[at:end]), end + 1)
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
                found(text, end + 1)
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
            elif top.kind in "AO" and word not in _KEYWORDS and prev in ("[", ",", ":", "+"):
                top.name(constants.get(word, "…"))
                prev = "name"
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
                        roots.append((top.start, pos, node))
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
    roots.sort(key=lambda r: r[0])
    calls: dict[str, list[int]] = {}
    for m in _EACH_CALL.finditer(code):
        calls.setdefault(m[1], []).append(m.end() - 1)
    pairs = {call: pair for call, shown in judged.items() if (pair := _pair(code, call, shown))}
    passed = _passed_lists(code, pairs)
    named = Counter(m[1] for start, _end, _node in roots if (m := _ASSIGNED.search(code[max(0, start - 60):start])))
    for start, end, node in roots:
        call: int | None = None
        here, name = _EACH_HERE.match(code, end), _ASSIGNED.search(code[max(0, start - 60):start])
        if here:
            call = here.end() - 1
            node.mark = marks.get(call)
        elif name:
            uses = calls.get(name[1], [])
            use = bisect(uses, end)
            call = uses[use] if use < len(uses) else passed.get(name[1]) if named[name[1]] == 1 else None
            node.mark = marks.get(call) if call is not None else None
            if node.mark is None and _MARK_HINT.search(name[1]):
                node.mark = ""
        if call in pairs:
            bad, good = pairs[call]
            for row in node.values():
                if isinstance(row, _Node) and row.array and {bad, good} <= {k for k, v in row.fields if isinstance(v, str)}:
                    row.labels = {bad: DO_NOT_SAY, good: SAY}
    return [node for _start, _end, node in roots], strings


def _constants(code: str) -> dict[str, str]:
    """Names that the code sets once, to a short string."""
    sets = Counter(m[1] for m in _SET.finditer(code))
    return {m[1]: f" {text} " if "<" in text else text for m in _CONSTANT.finditer(code)
            if sets[m[1]] == 1 and (text := m[2] or m[3] or "")}


def _pair(code: str, call: int, shown: set[tuple[str, str, int]]) -> tuple[int, int] | None:
    """(struck out, shown instead): the two fields of the item that this forEach or map draws as bad and good."""
    item = _EACH_ITEM.match(code, call)
    fields = {kind: at for kind, name, at in shown if item and name == item[1]}
    if len(shown) != 2 or len(fields) != 2 or fields["bad"] == fields["good"]:
        return None
    return fields["bad"], fields["good"]


def _passed_lists(code: str, calls: Iterable[int]) -> dict[str, int]:
    """Lists given by name to a function that starts with one of these calls: draw(box, LIST)."""
    out: dict[str, int] = {}
    for call in list(calls)[:MAX_LOOKUPS]:
        m = _LIST_ARGUMENT.search(code[max(0, call - 250):call])
        params = [p.strip() for p in m[2].split(",")] if m else []
        if m and m[3] in params:
            before = r"(?:(?:[^(),]|\([^()]{0,80}\)){1,80},){%d}" % params.index(m[3])
            for use in re.finditer(rf"(?<![\w$.]){re.escape(m[1])}\({before}\s*([\w$]{{1,40}})\s*[,)]", code):
                out[use[1]] = call
    return out


def _number(raw: str, *, negative: bool) -> Scalar:
    text = raw.replace("_", "").rstrip("n") if raw[:2].lower() != "0x" else raw
    # int() refuses very long digit runs, and no reader needs them.
    if len(text) > 20:
        return None
    try:
        value: int | float = int(text) if text.isdecimal() and text.isascii() else float(text)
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
    def __init__(self, strip_markup: Callable[[str], str], names: frozenset[str], labels: Mapping[str, str]) -> None:
        self.strip_markup = strip_markup
        self.names = names
        self.labels = labels
        self.used: list[str] = []

    def label(self, node: _Node, key: Any) -> str:
        """What a reader would call this key of an object, "" when it is only a name in the code.

        A button's words count only when every key of the object has a button: `post` can name two things.
        """
        if node.array or not isinstance(key, str):
            return ""
        if _CJK.search(key):
            return key
        if key in self.labels and len(node.fields) <= 12 and all(k in self.labels for k, _v in node.fields):
            return self.labels[key]
        return key if key.lower() in _JUDGING_KEYS else ""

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

    def entry(self, node: _Node, shape: _Shape) -> list[str]:
        """The lines of one record: its name and short values, then its texts and lists in order."""
        row = dict(node.fields)
        head: list[tuple[Any, str]] = []
        body: list[str] = []
        run: list[str] = []

        def end_run() -> None:
            if run:
                body.append("／".join(run))
                run.clear()

        for key, value in node.fields:
            if key in shape.skip:
                continue
            if isinstance(value, _Node):
                options = shape.options is not None and key == shape.options
                lines = self.items(value, options=options)
                if lines:
                    end_run()
                    label = self.label(node, key)
                    if label:
                        body.append(f"{label}：")
                    body += lines
                    if options and shape.verdict is None:
                        chosen = _chosen(value, row.get(shape.answer), shape.first)
                        body.append(f"（網頁標示的答案：{'、'.join(chosen)}）" if chosen else "（網頁沒有標示答案）")
                continue
            text = self.text(value)
            if not text:
                continue
            if isinstance(value, str):
                self.used.append(text)
                if isinstance(key, str) and key.lower() in _JUDGING_KEYS:
                    text = f"{key}：{text}"
                text = node.labels.get(key, "") + text
            elif isinstance(key, str) and not _CJK.search(key) and key.lower() not in _NUMBER_KEYS:
                continue
            if len(text) <= SHORT and "\n" not in text:
                if body:
                    run.append(text)
                else:
                    head.append((value, text))
            else:
                end_run()
                body += text.split("\n")
        end_run()
        names = [i for i, (value, _t) in enumerate(head) if isinstance(value, str)]
        first = next((i for i in names if not _ENUM.fullmatch(head[i][1])), names[0] if names else None)
        if first is not None:
            head.insert(0, head.pop(first))
        verdict = row.get(shape.verdict)
        if verdict is not None:
            mark = "（網頁標示：是）" if verdict else "（網頁標示：否）"
            if first is not None:
                head[0] = (head[0][0], head[0][1] + mark)
            elif body:
                body[0] += mark
        line = "／".join(text for _v, text in head)
        if first is None and line and body:
            body[0] = f"{body[0]}（{line}）"
        elif line:
            body.insert(0, line)
        return body

    def items(self, node: _Node, options: bool = False) -> list[str]:
        """A list inside a record, one `- ` item per value. A list of code names is left out, never quiz `options`."""
        values = node.values()
        if not node.array and not _is_map(node):
            return _item(self.entry(node, _shape([node], self.names)))
        texts = [v for v in values if isinstance(v, (str, _Node))]
        if not texts or (not options and all(isinstance(v, str) and _ENUM.fullmatch(v) for v in texts)
                         and sum(v in self.names for v in texts) * 2 >= len(texts)):
            return []
        shape = _shape(values, self.names)
        out: list[str] = []
        for key, value in node.fields:
            if isinstance(value, _Node):
                inner = self.entry(value, shape) if value.array or not _is_map(value) else self.items(value)
                label = self.label(node, key)
                if inner and label:
                    inner = [f"{label}：{inner[0]}"] if len(inner) == 1 else [f"{label}：", *inner]
                out += _item(inner)
            else:
                text = self.text(value)
                if text:
                    if isinstance(value, str):
                        self.used.append(text)
                    out += _item(text.split("\n"))
        return out

    def root(self, node: _Node) -> tuple[list[tuple[list[str], list[str]]], bool]:
        """(lines, strings) of each entry, and whether the entries are a quiz."""
        out: list[tuple[list[str], list[str]]] = []
        quiz = False
        if node.mark == "" and not any(isinstance(v, _Node) for v in node.values()):
            return out, quiz

        def write(lines: Callable[[], list[str]], label: str) -> None:
            self.used = []
            written = lines()
            if written:
                if label and written[0].startswith("- "):
                    written = [f"{label}：", *written]
                elif label:
                    written = [f"{label}：{written[0]}", *written[1:]]
                out.append((written, self.used))

        def visit(node: _Node, label: str) -> None:
            nonlocal quiz
            values = node.values()
            lone = not any(isinstance(v, _Node) for v in values)
            if lone and node.array:
                write(lambda: self.items(node), label)
                return
            if lone or any(isinstance(v, str) and self.text(v) for v in values):
                shape = _shape([node], self.names)
                quiz = quiz or shape.options is not None
                write(lambda: self.entry(node, shape), label)
                return
            shape = _shape(values, self.names)
            quiz = quiz or shape.options is not None
            for key, value in node.fields:
                if not isinstance(value, _Node):
                    continue
                named = isinstance(key, str) and bool(_CJK.search(key))
                inner = label if named else self.label(node, key) or label
                if not named and not any(isinstance(v, str) and self.text(v) for v in value.values()):
                    visit(value, inner)
                    continue
                write(lambda: ([f"{key}："] if named else []) + self.entry(value, shape), inner)

        visit(node, node.mark or "")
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
    an object key, an element id (`pin` for `i-pin`), or when a list of nothing but such words points at
    records or is the same in two records.
    """
    names = {name for page_id in page_ids for name in (page_id, page_id.rpartition("-")[2])}
    firsts: set[str] = set()
    lists: list[list[str]] = []
    for node in _walk(roots):
        names.update(k for k, _v in node.fields if isinstance(k, str))
        rows = [v for v in node.values() if isinstance(v, _Node) and v.array and v.fields]
        firsts.update(r.fields[0][1] for r in rows if len(r.fields) > 2 and isinstance(r.fields[0][1], str))
        quiz = _quiz([dict(r.fields) for r in rows]) if rows else None
        for row in rows:
            lists += [[v for v in value.values()] for key, value in row.fields
                      if isinstance(value, _Node) and value.array and value.fields
                      and (quiz is None or key != quiz[0])
                      and all(isinstance(v, str) and _ENUM.fullmatch(v) for v in value.values())]
    often = Counter(map(tuple, lists))
    for words in lists:
        if firsts.issuperset(words) or often[tuple(words)] > 1:
            names.update(words)
    return frozenset(n for n in names if _ENUM.fullmatch(n))


def _shape(values: Iterable[Any], names: frozenset[str]) -> _Shape:
    """What the same field of every record shows.

    A field that is 0 or 1 in every record is a switch for the page's code, unless it marks an answer. A field of
    repeated lower-case words, or of words in `names`, is a key.
    """
    rows = [dict(v.fields) for v in values if isinstance(v, _Node)]
    if not rows:
        return _Shape()
    quiz = _quiz(rows)
    verdict = _verdict(rows) if quiz is None or quiz[1] is None else None
    options, answer, first = quiz or (None, None, 0)
    skip = {k for k in (answer, verdict) if k is not None}
    skip |= _chart_numbers({k: [r[k] for r in rows if r.get(k) is not None] for k in list(rows[0])[:16]})
    if len(rows) > 1:
        columns: dict[Any, list[Any]] = {}
        for row in rows:
            for key, value in row.items():
                if value is not None:
                    columns.setdefault(key, []).append(value)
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
    return _Shape(frozenset(skip), options, answer, first, verdict)


def _chart_numbers(columns: dict[Any, list[Any]]) -> set[Any]:
    """Array fields with numbers for a drawing or a calculator.

    Three in a row, or any beside a field that shows the value in words (30, '不到 1/3'). One or two other
    numbers stay: they are mostly chapters.
    """
    numbers = {k for k, cells in columns.items() if type(k) is int and k > 0
               and cells and all(type(c) in (int, float) for c in cells)}
    beside = [columns.get(k + 1) or [0] for k in numbers]
    if any(all(isinstance(c, str) and len(c) <= 20 for c in cells)
           and sum(bool(_VALUE.fullmatch(c)) for c in cells) * 2 >= len(cells) for cells in beside):
        return numbers
    return {k for k in numbers if any(numbers.issuperset(range(k - i, k - i + 3)) for i in range(3))}


def _is_choices(value: Any) -> bool:
    return isinstance(value, _Node) and value.array and 2 <= len(value.fields) <= 12 \
        and all(isinstance(v, str) for v in value.values())


def _chosen(options: _Node, answer: Any, first: int) -> list[str]:
    """The options an answer points at: a number, a letter, an option's text, or a list of these."""
    values = options.values()
    out: list[str] = []
    for cell in answer.values()[:12] if isinstance(answer, _Node) else [answer]:
        if isinstance(cell, str):
            at = values.index(cell) if cell in values else ord(cell.lower()) - 97 if re.fullmatch("[A-La-l]", cell) else -1
        else:
            at = cell - first if type(cell) is int else -1
        if not 0 <= at < len(values):
            return []
        out.append(values[at])
    return out


def _quiz(rows: list[dict[Any, Any]]) -> tuple[Any, Any, int] | None:
    """(options, answer, number of the first option) of records that ask something. Answer None: not marked."""
    keys = [k for k in list(rows[0])[:16] if k is not None]
    asked = sum(any(isinstance(v, str) and re.search(r"[?？]", v) for v in r.values()) for r in rows) * 2 >= len(rows)
    for i, options in [(i, k) for i, k in enumerate(keys) if _is_choices(rows[0][k])][:4]:
        lists: list[Any] = [r.get(options) for r in rows]
        if not all(map(_is_choices, lists)):
            continue
        same_size = len(rows) > 1 and len({len(o.fields) for o in lists}) == 1
        beside = keys[i + 1:i + 2]
        for answer in [*beside, *(k for k in keys if k in _ANSWER_KEYS), *keys[:i], *keys[i + 2:]]:
            pairs = [(o, r[answer]) for o, r in zip(lists, rows) if r.get(answer) is not None]
            last = any(type(a) is int and a == len(o.fields) for o, a in pairs)
            if (len(pairs) * 2 < len(rows) or last and any(type(a) is int and a == 0 for _o, a in pairs)
                    or not all(_chosen(o, a, int(last)) for o, a in pairs)):
                continue
            if asked or options in _OPTION_KEYS or answer in _ANSWER_KEYS or (
                    same_size and answer in beside and all(type(a) is int for _o, a in pairs)
                    and [a for _o, a in pairs] != list(range(1, len(pairs) + 1))):
                return options, answer, int(last)
        if options in _OPTION_KEYS or asked and i and all(
                isinstance(r.get(keys[i - 1]), str) and re.search(r"[?？]\W*$", r[keys[i - 1]]) for r in rows) \
                and all(len(v) <= SHORT and "。" not in v for o in lists for v in o.values()):
            return options, None, 0
    return None


def _verdict(rows: list[dict[Any, Any]]) -> Any:
    """The field that says whether each record's statement is true: a boolean, or 0 and 1 between a statement and its
    explanation."""
    plain = not any(isinstance(v, _Node) for r in rows for v in r.values())
    if not all(any(isinstance(v, str) and _weight(v) for v in r.values()) for r in rows):
        return None
    for key in list(rows[0])[:16]:
        cells = [r.get(key) for r in rows]
        if key is None or not all(type(c) in (bool, int) and c in (0, 1) for c in cells):
            continue
        if key in _ANSWER_KEYS or plain and (all(type(c) is bool for c in cells) or (
                key == 1 and len(set(cells)) == 2
                and all(len(r) == 3 and isinstance(r.get(2), str) and _weight(r[2]) > 5 for r in rows))):
            return key
    return None


def page_heading(heading: str) -> str:
    """The part of a heading that the page wrote: "" for `網頁互動內容 3：測驗`, 迷思 for `網頁互動內容 3：迷思`.

    The rest is the reader's own words, which must not match a question.
    """
    return _MADE_UP.sub(r"\1", heading, count=1) if HEADING in heading else heading


def record_places(records: Iterable[str]) -> list[str]:
    """The chapter and page fields that every one of these script records states, in the order of the first."""
    return _shared([_stated(record.split("\n")) for record in records])


def _stated(lines: list[str]) -> list[str]:
    """The place of one record: on its first line, else on the only other line of its own that has one, else the place
    that all its list items share."""
    first, *rest = [(line.startswith("- "), _place_fields(line)) for line in lines]
    own = [places for item, places in rest if places and not item]
    return first[1] or (own[0] if len(own) == 1 else [] if own else _shared([places for item, places in rest if item]))


def _place_fields(line: str) -> list[str]:
    # A passage cut to fit the prompt ends with this mark, and the cut may be inside a chapter's name or a page number.
    fields = [field.strip() for field in line.split("／") if not field.endswith("[truncated]")]
    return [] if any(map(_ELSEWHERE.match, fields)) else [field for field in fields if _PLACE.fullmatch(field)]


def _shared(stated: list[list[str]]) -> list[str]:
    return [f for f in stated[0] if all(f in other for other in stated)] if stated else []


def _pieces(texts: Iterable[str]) -> Iterator[str]:
    for text in texts:
        for line in text.split("\n"):
            yield _flat(line)


def read_scripts(scripts: Iterable[tuple[str, str]], page_blocks: Iterable[str], page_ids: Iterable[str],
                 strip_markup: Callable[[str], str], labels: Mapping[str, str]) -> ScriptText:
    """Blocks for the data in these (type, code) scripts. Text already in `page_blocks` is not repeated.
    `labels` are the words a button shows for a key of the data.

    A JSON script is mostly a framework's copy of the page, with settings no reader sees. It adds no block,
    but its text counts as unread when the page does not show it. Search metadata (ld+json) is ignored.
    """
    result = ScriptText()
    seen = set(_pieces(page_blocks))
    strings: list[str] = []
    groups = 0
    left = MAX_CODE
    for kind, code in scripts:
        mime = kind.split(";")[0].strip().lower()
        if mime not in _JS_TYPES and mime != "application/json":
            continue
        result.unread_chars += sum(map(len, _NON_LATIN.findall(code[left:]))) if len(code) > left else 0
        code = code[:left]
        left -= len(code)
        roots, found = _scan(code)
        strings += found
        if mime not in _JS_TYPES:
            continue
        names = _code_names(roots, page_ids)
        written = [_Writer(strip_markup, names, labels).root(root) for root in roots]
        weights = [[_weight(text) for _lines, used in entries for text in used] for entries, _quiz in written]
        cjk = [sum(_weight(t) for _lines, used in entries for t in used if _CJK.search(t)) >= MIN_CJK
               for entries, _quiz in written]
        sentences = [sum(w > 0 for w in row) >= MIN_SENTENCES for row in weights]
        other = 2 * sum(sum(row) for row, is_cjk, ok in zip(weights, cjk, sentences) if ok and not is_cjk)
        for node, (entries, quiz), is_cjk, ok in zip(roots, written, cjk, sentences):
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
                about = QUIZ if quiz else node.mark
                result.blocks += [f"## {HEADING} {groups}" + (f"：{about}" if about else ""), *blocks]
    for text in dict.fromkeys(strings):
        if _weight(text) >= 4 and (_CJK.search(text) or not _CODE.search(text)):
            plain = strip_markup(text) if "<" in text else text
            if _flat(plain) not in seen and any(p and p not in seen for p in _pieces([plain])):
                result.unread_chars += _weight(plain)
    return result


__all__ = ["ScriptText", "page_heading", "read_scripts", "record_places"]
