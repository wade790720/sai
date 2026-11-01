"""Smallest deterministic cross-language bridge for lexical selectors
(FOUNDATION-CORR-001 §14).

NOT general translation. NOT embeddings. NOT a model call. A tiny, generic,
documented alias table for a small canonical vocabulary the selectors
already reason about (category names, a few structural nouns). No personal
content is ever hardcoded here — only category/concept words.
"""

from __future__ import annotations

import re
from functools import lru_cache

from sai.text_fold import fold_script



# Bidirectional generic vocabulary — deliberately small. Add here only if a
# term is a structural/category concept, never a specific user's content.
GENERIC_ALIASES: dict[str, list[str]] = {
    "goal": ["目標"],
    "constraint": ["限制"],
    "project": ["專案", "項目"],
    "knowledge": ["知識"],
    "design": ["設計"],
    "ui": ["介面", "界面"],
    "mvp": ["MVP"],
}

# Category-level routing (option A): if the request names a category concept
# in either language, that category gets a relevance boost regardless of
# whether the item's own content happens to share a token with the request.
CATEGORY_HINTS: dict[str, list[str]] = {
    "GOAL": ["目標", "goal"],
    "CONSTRAINT": ["限制", "constraint"],
    "PROJECT": ["專案", "項目", "project"],
    "LANGUAGE": ["語言", "language"],
}

# Explicit "the user is asking about workspace knowledge in general" signal —
# used only as a small bounded fallback when normal lexical scoring finds
# nothing (see KnowledgeRetriever). Generic phrasing only.
_KNOWLEDGE_SEEKING_PATTERN = r"專案知識|知識庫|project\s*knowledge|workspace\s*knowledge|根據.*(知識|資料)"


# Scripts that are written without spaces between words. Korean is
# deliberately absent: Hangul is space-separated, so whole-word tokens are
# already correct for it.
_SPACELESS_SCRIPT = re.compile(r"[぀-ヿ一-鿿㐀-䶿]")
_WORD_RE = re.compile(r"[\w一-鿿]+")


def _split_runs(word: str) -> list[tuple[str, bool]]:
    """Break a word into alternating spaceless-script and other runs.

    "ROI分析" has to yield "roi" AND the Chinese part separately, or a mixed
    term loses whichever half is not dominant.
    """
    runs: list[tuple[str, bool]] = []
    for ch in word:
        cjk = bool(_SPACELESS_SCRIPT.match(ch))
        if runs and runs[-1][1] == cjk:
            runs[-1] = (runs[-1][0] + ch, cjk)
        else:
            runs.append((ch, cjk))
    return runs


# Question words. A bigram that takes one character from the word and one from
# the words beside it is not a term ("怎麼定價" must not yield 么定).
_QUESTION_PARTICLES = ("要不要", "怎麼", "什麼", "如何")


def straddle_bigrams(text: str) -> set[str]:
    """CJK bigrams that cross a question-word boundary. Scoring only."""
    particles = tuple(sorted({fold_script(p) for p in _QUESTION_PARTICLES}, key=len, reverse=True))
    out: set[str] = set()
    for word in _WORD_RE.findall(fold_script(text or "")):
        for run, is_spaceless in _split_runs(word):
            if not is_spaceless or len(run) < 3:
                continue
            edges: set[int] = set()
            i = 0
            while i < len(run):
                hit = next((p for p in particles if run.startswith(p, i)), "")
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
    """Lexical tokens for the selectors, in any of the languages Sai is used in.

    REALUSE-CORR-003. Splitting on word boundaries is correct for languages
    that put spaces between words and useless for those that do not: a Chinese
    sentence became a single token, so a query could only ever match a
    document by being character-identical to a run of it. Knowledge, Learned
    Experience and Personal Context were all equally unable to select anything
    written in Chinese.

    Spaceless scripts are therefore indexed as overlapping character bigrams —
    the standard approach when no segmenter is available, and one that needs no
    dictionary, no model and no new dependency. "現金流" yields 現金 and 金流,
    so it matches a document containing 現金流優先 without either side having
    to guess where the word boundaries are.

    Everything else keeps exactly the behaviour it had: whole words, lowercased.
    """
    out: set[str] = set()
    for word in _WORD_RE.findall(fold_script(text)):
        for run, is_spaceless in _split_runs(word):
            if not is_spaceless:
                out.add(run.lower())
            elif len(run) == 1:
                out.add(run)
            else:
                out.update(run[i : i + 2] for i in range(len(run) - 1))
    return out


#: LIVING-004R: English function words that say nothing about a topic. Scoring
#: only — stored text, quotes, identifiers and what the user sees keep them.
#: Deliberately small: words that double as names or terms (go, it, us, no,
#: can, will) are NOT here, so "Go concurrency" or "IT security" still match.
EN_STOPWORDS = frozenset(
    "a an the of on in at to for from by with and or but is are was were be been being "
    "this that these those what which who whom how why when where do does did as into "
    "about than then so if i you he she we they my your our their me him her them its".split()
)


def scoring_tokens(text: str) -> set[str]:
    """`tokenize` minus English stopwords — for relevance scores only."""
    return tokenize(text) - EN_STOPWORDS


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
    """Shared core tokens when every token of the smaller side is shared and at least two are; else 0.

    One shared word is never enough: when in doubt, two labels stay apart.
    """
    shared = left & right
    small = left if len(left) <= len(right) else right
    return len(shared) if len(shared) >= 2 and small <= shared else 0


def expand_tokens(tokens: set[str], text: str) -> set[str]:
    """Add canonical aliases for any generic vocabulary word present in text."""
    expanded = set(tokens)
    folded = fold_script(text)
    for en, zh_list in GENERIC_ALIASES.items():
        hit = en in tokens or any(fold_script(z) in folded for z in zh_list)
        if hit:
            expanded.add(en)
            expanded.update(fold_script(z).lower() for z in zh_list)
    return expanded


def detect_category_hints(request_text: str) -> set[str]:
    """Which PersonalContext categories does this request explicitly name,
    in either language? Category-level routing, not content matching."""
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
