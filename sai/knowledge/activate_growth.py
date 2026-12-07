"""LIB-ACTIVATE-GROWTH-GRANT-001 (ADR-087). Growth on source activation is a library call.

An Owner activates a staged source; Sai may then read it once to propose Knowledge. That read is
a model call, so it runs only under an Owner grant of its own purpose, `library_activate_growth`.

Why not the reorg purpose: `library_reorg` scopes sources already on a shelf, by id. At activation
time the source is not shelved yet, and the text a model would read is whatever staging holds, so
this scope is built from staging run ids plus each run's content_hash. If staging changes, the
hash changes, the scope changes, and the grant no longer covers it.

This module only gathers and describes. It sends nothing. The grant itself is made by
LibraryJobs.grant (same Owner route as every other library grant) and checked per run by
LibraryJobs.activate_growth_grant.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Optional

from sai.knowledge.library_reorg import ReorgError

#: The only purpose this consent covers. Not library_reorg: that one scopes shelved sources.
PURPOSE = "library_activate_growth"
MAX_RUNS = 500
#: Default token budget per staged source (Owner 2026-10-31): the grant default is count x this.
TOKENS_PER_SOURCE = 30_000
#: How the ChatGPT subscription names its model when the Owner picks none. A grant that lists it names a model;
#: a grant with an empty chain names none and grows nothing.
PLAN_DEFAULT = ""
#: Characters the prompt adds around the source text: instructions and existing context.
PROMPT_ALLOWANCE = 4000


def scope(sources: list[dict[str, Any]]) -> str:
    """Names the exact source versions a consent covers: staging run id and content hash."""
    lines = sorted(f"{s['id']}\t{s['content_hash']}" for s in sources)
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()[:16]


def _safe_run_id(run_id: Any) -> bool:
    return isinstance(run_id, str) and bool(run_id) and run_id not in (".", "..") \
        and not any(c in run_id for c in "/\\:")


def staged_sources(run_ids: list[str], *, staging_root: Optional[Any] = None) -> list[dict[str, Any]]:
    """[{id: run_id, content_hash}] for these staging runs, sorted by id, from each manifest.json.

    A run with no manifest or no content_hash cannot be covered by a grant: staging_run_not_found.
    """
    if staging_root is None:
        from sai.knowledge.ingestion.pipeline import default_staging_root

        staging_root = default_staging_root()
    ids = sorted(set(run_ids))
    if len(ids) > MAX_RUNS:
        raise ReorgError("too_many_sources", 400)
    out = []
    for run_id in ids:
        if not _safe_run_id(run_id):
            raise ReorgError("staging_run_not_found", 400)
        try:
            manifest = json.loads((Path(staging_root) / run_id / "manifest.json").read_text(encoding="utf-8"))
            content_hash = manifest.get("content_hash")
        except (OSError, ValueError, AttributeError):
            content_hash = None
        if not content_hash:
            raise ReorgError("staging_run_not_found", 400)
        out.append({"id": run_id, "content_hash": str(content_hash)})
    return out


def estimate_run_tokens(run_id: str, *, staging_root: Optional[Any] = None, fallback: int = 0) -> int:
    """An upper bound of the tokens one growth call for this staged run may use.

    The same idea as library_jobs.estimate_tokens: one token per character in, plus the whole
    answer allowance. Growth reads at most MAX_INPUT_CHARS of the run's normalized.txt, and the
    prompt adds instructions and existing context (PROMPT_ALLOWANCE). When the text cannot be
    read, `fallback` (a per-call slice of the grant's token cap) stands in.
    """
    from sai.cognition.growth_engine import EXTRACTION_MAX_OUTPUT_TOKENS, MAX_INPUT_CHARS

    if staging_root is None:
        from sai.knowledge.ingestion.pipeline import default_staging_root

        staging_root = default_staging_root()
    try:
        chars = len((Path(staging_root) / run_id / "normalized.txt").read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return max(int(fallback), 1)
    return min(chars, MAX_INPUT_CHARS) + PROMPT_ALLOWANCE + EXTRACTION_MAX_OUTPUT_TOKENS


def route(router: Any) -> tuple[Optional[str], Optional[str], list[str]]:
    """(provider, model, chain) of the engine actually answering now, for KNOWLEDGE_EXTRACTION.

    The chain is [PLAN_DEFAULT] for a provider that answers with the plan's default model."""
    from sai.models.provider_chain import answer_route, provider_chain
    from sai.models.schema import Capability

    capability = Capability.KNOWLEDGE_EXTRACTION.value
    provider, model = answer_route(router, task_type=PURPOSE, capability=capability)
    chain = provider_chain(router, provider, capability)
    if not chain and getattr((getattr(router, "providers", None) or {}).get(provider), "model", None) == PLAN_DEFAULT:
        chain = [PLAN_DEFAULT]
    return provider, model, chain


def preview(*, router: Any, sources: list[dict[str, Any]]) -> dict[str, Any]:
    """What growing from these staged sources would send, and to which provider. Sends nothing.

    The consent covers this provider and any model of this chain (ADR-087). One growth pass is
    one request per source, so the budget is one call per source. max_tokens defaults to
    count × TOKENS_PER_SOURCE (Owner 2026-10-31); the Owner may lower it. Sai has no price
    table, so money is shown as free_quota until the Owner states a price on the grant.
    """
    provider, model, chain = route(router)
    ordered = sorted(sources, key=lambda s: s["id"])
    ids = [s["id"] for s in ordered]
    count = len(ids)
    ok = provider is not None and bool(chain)
    return {"ok": ok, "error": None if ok else "no_model", "purpose": PURPOSE, "provider": provider,
            "model": model, "chain": chain, "sources": ordered, "run_ids": ids, "source_ids": ids,
            "count": count, "max_calls": count, "max_tokens": count * TOKENS_PER_SOURCE,
            "tokens_per_source": TOKENS_PER_SOURCE, "calls_per_source": 1,
            "money": "free_quota", "max_cost_usd": None, "price_per_mtok_usd": None,
            "scope": scope(ordered)}


__all__ = ["PURPOSE", "TOKENS_PER_SOURCE", "estimate_run_tokens", "preview", "route", "scope",
           "staged_sources"]
