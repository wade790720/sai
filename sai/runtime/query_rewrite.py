"""Search-time query rewrite for cross-language retrieval (KNOWLEDGE-XLANG-QUERY-001, ADR-071).

The caller (ContextAssembler.assemble) uses this only after a first lexical
retrieval came back empty. KnowledgeRetriever itself stays deterministic and
never calls a model. The rewrite is discovery, not support: it is never
stored, never Evidence, never an alias, and never enters request_text.
"""

from __future__ import annotations

import re
from typing import Any, Iterable

from sai.models.call_log import call_scope, stage_ended_with
from sai.models.schema import Capability, ModelRequest
from sai.runtime.lexical_bridge import _SPACELESS_SCRIPT, _WORD_RE, scoring_tokens

MAX_TERMS = 8
MAX_TERM_CHARS = 40

REWRITE_SYSTEM = (
    "You help a lexical search engine. The user's question and the documents use different "
    "scripts. Reply with up to 8 search keywords in the documents' language (for example the "
    "original English title of a translated book), one per line. Keywords only: no sentences, "
    "no numbering, no explanation."
)

#: The answer waits for the terms, so the whole model chain is bounded. Without them the answer has no source,
#: so a slow model still gets the usual provider timeout (60 s).
REWRITE_DEADLINE_S = 60.0


def dominant_script(texts: Iterable[str]) -> str | None:
    """'cjk' or 'latin' by character count; None when there are no letters or a tie."""
    cjk = latin = 0
    for text in texts:
        for ch in text or "":
            if _SPACELESS_SCRIPT.match(ch):
                cjk += 1
            elif ch.isascii() and ch.isalpha():
                latin += 1
    if cjk == latin:
        return None
    return "cjk" if cjk > latin else "latin"


def corpus_titles(bundles: Iterable[Any]) -> list[str]:
    """C2: titles of the activated bundles (bundle and Source titles), never segment text."""
    out: list[str] = []
    for b in bundles:
        out.append(getattr(b, "title", None) or "")
        out.extend(getattr(s, "title", "") or "" for s in getattr(b, "sources", []) or [])
    return out


def precondition_holds(question: str, bundles: list[Any]) -> bool:
    """C2: activated Knowledge exists AND the question's script differs from the corpus script."""
    if not bundles:
        return False
    q, c = dominant_script([question]), dominant_script(corpus_titles(bundles))
    return q is not None and c is not None and q != c


def bound_terms(text: str) -> list[str]:
    """C6: at most MAX_TERMS terms of at most MAX_TERM_CHARS; each term is kept
    as its words only, and a term with no scoring token is dropped."""
    out: list[str] = []
    for raw in re.split(r"[\n;，、；]+", text or ""):
        term = " ".join(_WORD_RE.findall(raw))
        if not term or len(term) > MAX_TERM_CHARS or not scoring_tokens(term) or term in out:
            continue
        out.append(term)
        if len(out) == MAX_TERMS:
            break
    return out


class QueryRewriter:
    """Asks the model router for expansion terms."""

    def __init__(self, router: Any, *, privacy_requirement: str = "balanced") -> None:
        self.router = router
        self.privacy_requirement = privacy_requirement

    def local_only(self) -> bool:
        allow = self.router.privacy_allowed(self.privacy_requirement)
        local = self.router.privacy_allowed("local_only")
        return allow is not None and local is not None and allow <= local

    def rewrite(self, question: str) -> list[str]:
        """C5: the only input is the question itself, no Knowledge, no Personal Context."""
        if self.local_only():
            return []
        with call_scope(stage="query_rewrite"):
            resp = self.router.generate_request(
                ModelRequest(
                    prompt=question,
                    system=REWRITE_SYSTEM,
                    capability=Capability.FAST.value,
                    max_tokens=120,
                    temperature=0,
                ),
                privacy_requirement=self.privacy_requirement,
                deadline_s=REWRITE_DEADLINE_S,
            )
            stage_ended_with(resp)
        if resp.status != "ok" or resp.mock:
            return []
        return bound_terms(resp.text)
