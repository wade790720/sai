"""Smallest deterministic cross-language bridge for lexical selectors
(FOUNDATION-CORR-001 §14).

NOT general translation. NOT embeddings. NOT a model call. A tiny, generic,
documented alias table for a small canonical vocabulary the selectors
already reason about (category names, a few structural nouns). No personal
content is ever hardcoded here — only category/concept words.
"""

from __future__ import annotations

import re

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
_KNOWLEDGE_SEEKING_RE = re.compile(
    r"專案知識|知識庫|project\s*knowledge|workspace\s*knowledge|根據.*(知識|資料)",
    re.IGNORECASE,
)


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
    for word in _WORD_RE.findall(text or ""):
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


def expand_tokens(tokens: set[str], text: str) -> set[str]:
    """Add canonical aliases for any generic vocabulary word present in text."""
    expanded = set(tokens)
    for en, zh_list in GENERIC_ALIASES.items():
        hit = en in tokens or any(z in text for z in zh_list)
        if hit:
            expanded.add(en)
            expanded.update(z.lower() for z in zh_list)
    return expanded


def detect_category_hints(request_text: str) -> set[str]:
    """Which PersonalContext categories does this request explicitly name,
    in either language? Category-level routing, not content matching."""
    text = request_text or ""
    lowered = text.lower()
    hints: set[str] = set()
    for category, words in CATEGORY_HINTS.items():
        for w in words:
            if (w.isascii() and w.lower() in lowered) or (not w.isascii() and w in text):
                hints.add(category)
                break
    return hints


def has_knowledge_seeking_intent(request_text: str) -> bool:
    return bool(_KNOWLEDGE_SEEKING_RE.search(request_text or ""))
