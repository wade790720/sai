"""Library search with cross-language expansion (LIB-IDEAL-005).

Expands Library's own `list_sources` path. Reuses ADR-071 QueryRewriter for
synonym / cross-language expansion; does not change ContextAssembler or
KnowledgeRetriever. No embeddings. Scope stays the Library's workspace shelves
(activated vs shelf rows; withdrawn hidden).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from sai.runtime.lexical_bridge import scoring_tokens


@dataclass
class LibrarySearchResult:
    sources: list[dict[str, Any]]
    q: str = ""
    terms: list[str] = field(default_factory=list)
    fallback: str = "none"
    rewritten: bool = False

    def as_meta(self) -> dict[str, Any]:
        return {
            "q": self.q,
            "terms": list(self.terms),
            "fallback": self.fallback,
            "rewritten": self.rewritten,
        }


def _union_by_id(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: dict[str, dict[str, Any]] = {}
    for row in rows:
        sid = row.get("id")
        if isinstance(sid, str) and sid not in seen:
            seen[sid] = row
    return list(seen.values())


def _shelf_order(library: Any, domain: str, topic: str) -> dict[str, int]:
    return {item["id"]: i for i, item in enumerate(library.list_sources(domain=domain, topic=topic, q=""))}


def _sort_sources(rows: list[dict[str, Any]], order: dict[str, int]) -> list[dict[str, Any]]:
    """Keep the shelf order from list_sources. A hit from a later pass stays in that order."""
    return sorted(rows, key=lambda item: (order.get(str(item.get("id") or ""), 10**9), str(item.get("id") or "")))


def _token_hits(library: Any, *, domain: str, topic: str, tokens: set[str]) -> list[dict[str, Any]]:
    """OR-match: any content token of the query appears in title/alias/text."""
    if not tokens:
        return []
    found: list[dict[str, Any]] = []
    for item in library.list_sources(domain=domain, topic=topic, q=""):
        blob = " ".join(
            [
                item.get("title") or "",
                item.get("original_title") or "",
                library._text(item["id"]),
            ]
        )
        if tokens & scoring_tokens(blob):
            found.append(item)
    return found


def search_sources(
    library: Any,
    *,
    domain: str = "",
    topic: str = "",
    q: str = "",
    rewriter: Optional[Any] = None,
) -> LibrarySearchResult:
    """Search shelves. Direct → QueryRewriter terms → token OR → empty.

    Library shelves are often mixed-script. ADR-071's chat precondition (dominant
    corpus script) would skip rewrite when Latin titles outnumber CJK, so Library
    always asks the rewriter after a direct miss when one is wired. Token OR runs
    after rewrite so a same-script distractor cannot hide a cross-language hit.
    """
    query = (q or "").strip()
    if not query:
        rows = library.list_sources(domain=domain, topic=topic, q="")
        return LibrarySearchResult(sources=rows, q="", fallback="none")

    direct = library.list_sources(domain=domain, topic=topic, q=query)
    if direct:
        return LibrarySearchResult(sources=direct, q=query, fallback="direct")

    terms: list[str] = []
    if rewriter is not None:
        # Always expand after a direct miss. Chat ADR-071 gates on dominant corpus
        # script; mixed Library shelves would skip CJK↔Latin when Latin titles win.
        terms = list(rewriter.rewrite(query) or [])

    if terms:
        expanded: list[dict[str, Any]] = []
        for term in terms:
            expanded.extend(library.list_sources(domain=domain, topic=topic, q=term))
            term_tokens = {t for t in scoring_tokens(term) if len(t) > 1}
            expanded.extend(_token_hits(library, domain=domain, topic=topic, tokens=term_tokens))
        if expanded:
            return LibrarySearchResult(
                sources=_sort_sources(_union_by_id(expanded), _shelf_order(library, domain, topic)),
                q=query,
                terms=terms,
                fallback="query_rewrite",
                rewritten=True,
            )

    tokens = {t for t in scoring_tokens(query) if len(t) > 1}
    token_rows = _token_hits(library, domain=domain, topic=topic, tokens=tokens)
    if token_rows:
        return LibrarySearchResult(
            sources=_sort_sources(token_rows, _shelf_order(library, domain, topic)),
            q=query,
            fallback="token_match",
        )

    if terms:
        return LibrarySearchResult(
            sources=[], q=query, terms=terms, fallback="query_rewrite", rewritten=True,
        )
    return LibrarySearchResult(sources=[], q=query, fallback="none")


__all__ = ["LibrarySearchResult", "search_sources"]
