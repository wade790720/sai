"""Smallest deterministic cross-language bridge for lexical selectors
(FOUNDATION-CORR-001 §14).

A small alias table for category names and a few structural nouns. No
translation, embeddings or model call, and no personal content.
"""

from __future__ import annotations

import re
from functools import lru_cache

from sai.text_fold import fold_script

GENERIC_ALIASES: dict[str, list[str]] = {
    "goal": ["目標"],
    "constraint": ["限制"],
    "project": ["專案", "項目"],
    "knowledge": ["知識"],
    "design": ["設計"],
    "ui": ["介面", "界面"],
    "mvp": ["MVP"],
}

CATEGORY_HINTS: dict[str, list[str]] = {
    "GOAL": ["目標", "goal"],
    "CONSTRAINT": ["限制", "constraint"],
    "PROJECT": ["專案", "項目", "project"],
    "LANGUAGE": ["語言", "language"],
}

_KNOWLEDGE_SEEKING_PATTERN = r"專案知識|知識庫|project\s*knowledge|workspace\s*knowledge|根據.*(知識|資料)"


# Korean is absent: Hangul is written with spaces between words, so
# whole-word tokens already work for it.
_SPACELESS = "぀-ヿ一-鿿㐀-䶿"
_SPACELESS_SCRIPT = re.compile(f"[{_SPACELESS}]")
_RUN_RE = re.compile(f"[{_SPACELESS}]+|[^{_SPACELESS}]+")
_WORD_RE = re.compile(r"[\w一-鿿]+")


def is_spaceless(ch: str) -> bool:
    """True for a character of a script written without spaces between words."""
    return bool(_SPACELESS_SCRIPT.match(ch))


def words(text: str) -> list[str]:
    """The runs of word characters in `text`, in order."""
    return _WORD_RE.findall(text)


def _split_runs(word: str) -> list[tuple[str, bool]]:
    return [(run, is_spaceless(run[0])) for run in _RUN_RE.findall(word)]


def spaceless_runs(text: str) -> list[str]:
    """Each stretch of spaceless script inside the words of `text`, in order."""
    return [run for word in words(text) for run, spaceless in _split_runs(word) if spaceless]


_QUESTION_PARTICLES = tuple(sorted({fold_script(p) for p in ("要不要", "怎麼", "什麼", "如何")}, key=len, reverse=True))
_PARTICLE_RE = re.compile("|".join(_QUESTION_PARTICLES))


def straddle_bigrams(text: str) -> set[str]:
    out: set[str] = set()
    folded = fold_script(text or "")
    # Most text holds no question particle, and then no bigram straddles one.
    if not _PARTICLE_RE.search(folded):
        return out
    for word in words(folded):
        for run, spaceless in _split_runs(word):
            if not spaceless or len(run) < 3:
                continue
            edges: set[int] = set()
            i = 0
            while i < len(run):
                hit = next((p for p in _QUESTION_PARTICLES if run.startswith(p, i)), "")
                if not hit:
                    i += 1
                    continue
                edges.add(i)
                edges.add(i + len(hit))
                i += len(hit)
            if not edges:
                continue
            for j in range(len(run) - 1):
                if any(j < edge < j + 2 for edge in edges):
                    out.add(run[j : j + 2])
    return out


def tokenize(text: str) -> set[str]:
    """Lexical tokens for the selectors (REALUSE-CORR-003).

    Spaceless scripts become overlapping character bigrams, since splitting on
    word boundaries made a Chinese sentence one token. "現金流" yields 現金 and
    金流, so it matches 現金流優先 with no segmenter or dictionary. Other
    scripts give whole words, lowercased.
    """
    out: set[str] = set()
    for word in words(fold_script(text)):
        if word.isascii():  # the common case, without the slower split
            out.add(word.lower())
            continue
        for run, spaceless in _split_runs(word):
            if not spaceless:
                out.add(run.lower())
            elif len(run) == 1:
                out.add(run)
            else:
                out.update(run[i : i + 2] for i in range(len(run) - 1))
    return out


#: LIVING-004R: English function words, dropped for scoring only. Words that
#: double as names or terms (go, it, us, no, can, will) are left out, so
#: "Go concurrency" and "IT security" still match.
EN_STOPWORDS = frozenset(
    "a an the of on in at to for from by with and or but is are was were be been being "
    "this that these those what which who whom how why when where do does did as into "
    "about than then so if i you he she we they my your our their me him her them its".split()
)


def scoring_tokens(text: str) -> set[str]:
    """`tokenize` minus English stopwords, for relevance scores only."""
    return tokenize(text) - EN_STOPWORDS


#: LIVING-004R.2: Chinese function words and bigrams, dropped for
#: scoring only. Without them "我們的預算" matched any text with 我們 or 們的.
_CJK_FUNCTION_TOKENS = frozenset(
    fold_script(
        "什麼 為什 麼樣 怎麼 怎樣 哪裡 哪個 哪些 這個 那個 這些 那些 這樣 那樣 這是 那是 "
        "我們 你們 他們 她們 們的 我的 你的 他的 她的 的是 是不 不是 是什 可以 應該 一下 一個 一些 "
        "已經 還是 或是 就是 但是 因為 所以 如果 然後 還有 以及 有沒 沒有 是否 是多 多少 嗎 呢 吧 啊 "
        "的 了 是 在 和 與 也 都 就 而 及 或 我 你 他 她 它"
    ).split()
)


def content_tokens(text: str) -> set[str]:
    """`scoring_tokens` minus Chinese function words and the bigrams that straddle one."""
    return scoring_tokens(text) - _CJK_FUNCTION_TOKENS - straddle_bigrams(text)


#: LIB-GROWTH-DOMAIN-CAP-001: head words that name a kind of work or note, not a subject.
#: Two shelves that share only one of these (機器學習 / 語言學習) are different subjects.
GENERIC_HEAD_WORDS = frozenset(
    "學習 管理 入門 基礎 概念 技巧 筆記 方法 原則 規則 指南 介紹 心得 整理 設定 限制 計畫 計劃 策略 流程 "
    "技術 應用 實務 實作 研究 分析 理論 知識 資料 其他 主題 練習 教學 課程 重點 總結 摘要 "
    "learning management basics basic intro introduction overview notes note tips guide method methods "
    "rule rules principle principles protocol protocols technique techniques strategy strategies process "
    "plan planning practice theory analysis study fundamentals concept concepts topic topics other misc "
    "tutorial course summary".split()
)
_GENERIC_LATIN = re.compile(
    r"\b(?:" + "|".join(sorted((w for w in GENERIC_HEAD_WORDS if w.isascii()), key=len, reverse=True)) + r")\b",
    re.IGNORECASE,
)
_GENERIC_CJK = sorted({fold_script(w) for w in GENERIC_HEAD_WORDS if not w.isascii()}, key=len, reverse=True)


def core_tokens(text: str) -> set[str]:
    """The tokens that name a subject: generic head words removed first, then no lone characters or digits."""
    stripped = _GENERIC_LATIN.sub(" ", fold_script(text))
    for word in _GENERIC_CJK:
        stripped = stripped.replace(word, " ")
    return {t for t in scoring_tokens(stripped) if len(t) > 1 and not t.isdigit()}


def core_overlap(left: set[str], right: set[str]) -> int:
    """Shared core tokens when every token of the smaller side is shared and at least two are; else 0."""
    shared = left & right
    small = left if len(left) <= len(right) else right
    return len(shared) if len(shared) >= 2 and small <= shared else 0


def expand_tokens(tokens: set[str], text: str) -> set[str]:
    expanded = set(tokens)
    folded = fold_script(text)
    for en, zh_list in GENERIC_ALIASES.items():
        hit = en in tokens or any(fold_script(z) in folded for z in zh_list)
        if hit:
            expanded.add(en)
            expanded.update(fold_script(z).lower() for z in zh_list)
    return expanded


def detect_category_hints(request_text: str) -> set[str]:
    """The PersonalContext categories the request names, in either language."""
    text = fold_script(request_text)
    lowered = text.lower()
    hints: set[str] = set()
    for category, words in CATEGORY_HINTS.items():
        for w in words:
            if (w.isascii() and w.lower() in lowered) or (not w.isascii() and fold_script(w) in text):
                hints.add(category)
                break
    return hints


@lru_cache(maxsize=1)
def _knowledge_seeking_re() -> re.Pattern[str]:
    return re.compile(fold_script(_KNOWLEDGE_SEEKING_PATTERN), re.IGNORECASE)


def has_knowledge_seeking_intent(request_text: str) -> bool:
    return bool(_knowledge_seeking_re().search(fold_script(request_text)))
