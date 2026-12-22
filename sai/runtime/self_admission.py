"""When a Self item the person stated may start ADMITTED (ADR-134 point 9).

ADMITTED sits between CANDIDATE and CONFIRMED. It is never written as
CONFIRMED and never lives in sai.vocabulary, which Knowledge Candidates share.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from typing import Any

from sai.vocabulary import CONFIRMED_STATUS

#: Self-only. Not a Knowledge Candidate status.
ADMITTED_STATUS = "ADMITTED"

#: Item metadata: the sentence_key of each sentence a model called sensitive. Older rows have none.
SENSITIVE_KEYS = "sensitive_sentences"

ADMIT_CATEGORIES = frozenset({"LANGUAGE", "PREFERENCE", "PROJECT", "GOAL", "INTEREST"})

_SENTENCE_END = frozenset("。！？!?")
_QUOTE_OPEN = {"「": "」", "『": "』", "“": "”", "‘": "’", '"': '"', "'": "'"}
_QUOTE_CLOSE = frozenset(_QUOTE_OPEN.values())

_LANGUAGE = (
    r"(?:一點|一些|流利的?)?(?:中文|[國華台臺客粵英日韓法德俄泰]語|[英日韓法德俄泰]文|閩南語|客家話|廣東話|普通話"
    r"|(?:西班牙|葡萄牙|義大利|阿拉伯|越南|印尼)[文語])"
)
_ACTION = (
    r"(?:在?[今明]年|年底|下[週周個]月?)?"
    r"(?:學|去|做|成為|當(?!然)|[存買寫讀養練減考開換跑]|每[天週周個年月]|改善|培養|建立|設計|準備|開始)"
)
#: ADR-134 point 9: a sentence is admitted only when it opens like this. Any other opening stays a guess.
_OPENING = re.compile(
    rf"""我(?:
    (?:比較|最近?|很|真的|都|也|更|常常?|平[常時]|通常|每天|現在|目前|一[直向]|從小|主要|其實|還是|非常|特別|不太?){{0,3}}
    (?:喜歡(?!的)|討厭|偏好|習慣|熱愛|愛[吃喝看聽玩讀寫]|對.{{1,12}}興趣
      |(?:想要?|打算|計[畫劃]|希望){_ACTION}|希望(?:你|能|回答)|正?在(?:做|寫|學|開發|準備)|負責
      |(?:在家|[跟和]家人)?(?:會[說講]?|[說講]){_LANGUAGE}(?:[和跟]{_LANGUAGE})*$)
    |的?(?:目標|興趣|母語|專案|計[畫劃]|偏好|習慣|打算)(?:主要|目前)?是)""",
    re.VERBOSE,
)
#: A question, a condition, a doubt or another speaker, anywhere in the sentence.
_TAKEN_BACK = re.compile(
    r"嗎|呢|嘛|(?<![酒網])吧|[吼齁]$|怎|何|[是與]否|什麼|啥|哪|誰|多少"
    r"|如果|假(?![日期])|倘|(?<![主重])要是|萬一|的話|若(?!干)|一旦"
    r"|可能|也許|或許|或者|大概|好像|似乎|應該|不一定|未定|確定|考慮|估計|懷疑|還沒|不知|再想|還是(?!喜歡)|猜(?!燈?謎)"
    rf"|覺得|認為|大家|別人|人家|(?<![小傳演])說(?!明|故事|{_LANGUAGE})|[說講笑嫌叫]我"
    r"|(\w{1,2})[不沒]\1|才怪|騙|算了|開玩笑|沒$|了$"
)
#: Another subject after the opening: 我喜歡喝茶是我媽說的, 我負責業務的先生很忙.
_SECOND_SUBJECT = re.compile(r"(?<!要)是|的\w{3,}$")
#: One short clause only: words after a mark, or a space between two Chinese characters, start a second one.
_SECOND_CLAUSE = re.compile(r"[^\w\s]\s*\w|[\u3400-\u9fff]\s+[\u3400-\u9fff]")
_MAX_REST = 15


def shapes_answers(item: Any) -> bool:
    """Active CONFIRMED (still holding) or ADMITTED. Guesses stay out."""
    if getattr(item, "status", "") != "active":
        return False
    life = getattr(item, "lifecycle", "")
    if life == ADMITTED_STATUS:
        return True
    return life == CONFIRMED_STATUS and not getattr(item, "needs_reconfirmation", False)


def statement_was_rejected(store: Any, *, workspace_id: str, content: str) -> bool:
    needle = _fold(content)
    if not needle:
        return False
    for item in store.list_all(workspace_id=workspace_id):
        if item.lifecycle == "REJECTED" and _fold(item.content) == needle:
            return True
    return False


def sentence_key(content: str) -> str:
    """Names a sentence without holding its words."""
    return hashlib.sha256(_fold(content).encode("utf-8")).hexdigest()


def was_called_sensitive(store: Any, *, workspace_id: str, content: str) -> bool:
    """A model said so once. A later `false` for the same sentence does not undo it."""
    key = sentence_key(content)
    return any(key in (item.metadata.get(SENSITIVE_KEYS) or ()) for item in store.list_all(workspace_id=workspace_id))


def _fold(text: str) -> str:
    folded = unicodedata.normalize("NFKC", text or "").casefold()
    return "".join(ch for ch in folded if unicodedata.category(ch)[0] not in ("Z", "P", "S", "C"))


def _blocked_mask(text: str) -> list[bool]:
    """True where the character sits in quotes, a fenced block, or a > line."""
    n = len(text)
    blocked = [False] * n
    i = 0
    while i < n:
        if text.startswith("```", i):
            end = text.find("```", i + 3)
            stop = n if end < 0 else end + 3
            for j in range(i, stop):
                blocked[j] = True
            i = stop
            continue
        i += 1
    line_start = 0
    for i, ch in enumerate(text + "\n"):
        if ch == "\n" or i == n:
            line = text[line_start:i]
            if line.lstrip().startswith(">") or line.lstrip().startswith("＞"):
                for j in range(line_start, min(i, n)):
                    blocked[j] = True
            line_start = i + 1
    stack: list[str] = []
    for i, ch in enumerate(text):
        if blocked[i]:
            continue
        if stack and ch == stack[-1]:
            blocked[i] = True
            stack.pop()
            continue
        closer = _QUOTE_OPEN.get(ch)
        if closer is not None:
            blocked[i] = True
            stack.append(closer)
            continue
        if stack or ch in _QUOTE_CLOSE:
            blocked[i] = True
    return blocked


def _sentences(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    start = 0
    for i, ch in enumerate(text):
        if ch in _SENTENCE_END or ch == "\n":
            end = i if ch == "\n" else i + 1
            if text[start:end].strip():
                spans.append((start, end))
            start = i + 1
    if start < len(text) and text[start:].strip():
        spans.append((start, len(text)))
    return spans


def _is_question_mark(ch: str) -> bool:
    """Every form Unicode has (﹖ ⁇ ⁉ ؟ ❓ ‽), by name, so none has to be listed."""
    name = unicodedata.name(ch, "")
    return "QUESTION" in name or "INTERROBANG" in name


def _states_self(sentence: str) -> bool:
    """The person says it outright about themselves: the opening is a listed one and nothing takes it back."""
    if not sentence.startswith("我") or any(map(_is_question_mark, sentence)):
        return False
    words = _fold(sentence)
    try:
        # Big5 has no Simplified forms, so a sentence typed in Simplified stays a guess and needs no second word list.
        re.sub(r"[^\u3400-\u9fff]", "", words).encode("big5")
    except UnicodeEncodeError:
        return False
    opening = _OPENING.match(words)
    if opening is None or len(words) - opening.end() > _MAX_REST or _SECOND_CLAUSE.search(sentence):
        return False
    return not (_TAKEN_BACK.search(words) or _SECOND_SUBJECT.search(words, opening.end()))


def _question_follows(text: str, end: int) -> bool:
    # _sentences keeps 。！! on the span, so a following ？ or ? is the next span. Only a letter or a number
    # starts a new clause; leftover marks, spaces and invisible characters do not.
    for ch in text[end:]:
        if _is_question_mark(ch):
            return True
        if unicodedata.category(ch)[0] in ("L", "N"):
            return False
    return False


def whole_sentence_quote(user_text: str, content: str) -> str | None:
    """The person's whole typed sentence when `content` is that sentence, else None."""
    raw = str(user_text or "")
    needle = _fold(content)
    blocked = _blocked_mask(raw)
    for start, end in _sentences(raw):
        piece = raw[start:end]
        if any(blocked[j] for j in range(start, end)):
            continue
        body = piece.strip()
        if not _states_self(body) or _question_follows(raw, end):
            continue
        if _fold(body) != needle:
            continue
        return body
    return None


def may_admit(
    *,
    category: str,
    user_text: str,
    content: str,
    declared: bool,
    sensitive: bool,
    rejected_before: bool,
) -> bool:
    if not declared or sensitive or rejected_before:
        return False
    if str(category or "").upper() not in ADMIT_CATEGORIES:
        return False
    return whole_sentence_quote(user_text, content) is not None
