"""SAI-355: a region larger than one catalogue is read in batches of eight, then joined into one result."""

from __future__ import annotations

import logging
from typing import Any

from sai.models.provider_chain import Refusals
from sai.models.schema import Capability, ModelRequest
from sai.runtime.essence import (
    ESSENCE_MAX_CALLS,
    ESSENCE_MAX_TOKENS,
    MAX_SOURCES,
    RUN_MAX_CALLS,
    SUMMARY_FORM,
    _call_essence,
    _empty,
    _unread,
    language_rule,
    summary_of,
    switch_rows,
    synthesize,
)
from sai.runtime.fence import FENCE_RULE, fence

_log = logging.getLogger(__name__)


def _merge(parts: list[dict[str, Any]]) -> dict[str, Any]:
    logic: list[dict[str, Any]] = []
    evidence_rows: list[dict[str, Any]] = []
    stances: list[dict[str, str]] = []
    seen: set[str] = set()
    conflicts: list[dict[str, Any]] = []
    summaries: list[str] = []
    used: list[str] = []
    switches: list[dict[str, Any]] = []
    dropped = logic_dropped = conflicts_dropped = 0
    for part in parts:
        logic.extend(part.get("logic") or [])
        evidence_rows.extend(part.get("evidence") or [])
        for stance in part.get("stances") or []:
            sid = str(stance.get("source_id") or "")
            if sid and sid not in seen:
                seen.add(sid)
                stances.append(stance)
        conflicts.extend(part.get("conflicts") or [])
        summary = str(part.get("summary") or "").strip()
        if summary:
            summaries.append(summary)
        for sid in part.get("used") or []:
            if sid not in used:
                used.append(sid)
        switches.extend(part.get("model_switches") or [])
        dropped += int(part.get("dropped") or 0)
        logic_dropped += int(part.get("logic_dropped") or 0)
        conflicts_dropped += int(part.get("conflicts_dropped") or 0)
    return {
        "ok": True,
        "error": None,
        "summary": "\n\n".join(summaries),
        "logic": logic,
        "stances": stances,
        "dropped": dropped,
        "logic_dropped": logic_dropped,
        "used": used,
        "evidence": evidence_rows,
        "conflicts": conflicts,
        "conflicts_dropped": conflicts_dropped,
        "model_switches": switches,
    }


def _one_per_model(switches: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One row for each model that wrote a part; a row about fewer sources wins."""
    out: dict[str, dict[str, Any]] = {}
    for row in switches:
        if row["to"] not in out or row.get("fewer_sources"):
            out[row["to"]] = row
    return list(out.values())


MERGE_SYSTEM = (
    "You join partial summaries of one set of the user's sources into one summary. "
    'Reply with JSON only, exactly this shape: {"summary": "<the joined summary>"}. '
    "Say each point once, in 3 to 6 full sentences in 2 or 3 short paragraphs, and claim nothing the parts do not say. "
    "No lists, bullets, numbering, arrows or headings. " + SUMMARY_FORM + FENCE_RULE
)


def merge_summaries(
    router: Any,
    summaries: list[str],
    language: str | None,
    *,
    provider: str | None,
    models: list[str] | None,
    refusals: Refusals,
) -> tuple[str, list[dict[str, Any]]]:
    """One call that turns the batches' summaries into one, and its model switches. Empty when the call fails;
    the caller then joins them."""
    request = ModelRequest(
        prompt="PARTS:\n" + fence("PARTS", "\n\n---\n\n".join(summaries)),
        system=MERGE_SYSTEM + language_rule(language),
        capability=Capability.FAST.value,
        temperature=0,
        max_tokens=ESSENCE_MAX_TOKENS,
        metadata={"purpose": "essence"},
    )
    try:
        response = _call_essence(router, request, provider=provider, models=models, refusals=refusals)
    except Exception:
        _log.warning("essence: the summary join call failed; the batch summaries stay", exc_info=True)
        return "", []
    if getattr(response, "status", "ok") != "ok":
        return "", []
    return summary_of(getattr(response, "text", "") or ""), switch_rows(router, response, refusals)


def read_in_batches(
    router: Any,
    sources: list[dict[str, Any]],
    question: str = "",
    language: str | None = None,
    *,
    region_name: str = "",
) -> dict[str, Any]:
    """Every source enters one batch of at most eight. Stop at RUN_MAX_CALLS and list what was not read.

    A failed batch leaves that batch and every later source unread. Finished batches stay,
    so the caller gets a partial result instead of nothing.
    """
    groups = [sources[i : i + MAX_SOURCES] for i in range(0, len(sources), MAX_SOURCES)]
    remaining = RUN_MAX_CALLS
    provider: str | None = None
    models: list[str] | None = None
    refusals: Refusals = {}
    done: list[dict[str, Any]] = []
    unread: list[dict[str, str]] = []
    stopped = "failed"
    for index, group in enumerate(groups):
        if remaining < 1:
            unread.extend(_unread(src, "call_limit") for later in groups[index:] for src in later)
            break
        out = synthesize(
            router,
            group,
            question,
            language,
            region_name=region_name,
            provider=provider,
            models=models,
            call_cap=min(ESSENCE_MAX_CALLS, remaining),
            refusals=refusals,
        )
        remaining = max(0, remaining - int(out.get("calls") or 0))
        if provider is None and out.get("provider"):
            provider = str(out["provider"])
            models = list(out.get("models") or []) or None
        if not out.get("ok"):
            stopped = str(out.get("error") or "failed")
            unread.extend(_unread(src, "failed") for later in groups[index:] for src in later)
            break
        used = set(out.get("used") or [])
        for src in group:
            if str(src.get("id") or "") not in used:
                unread.append(_unread(src, "not_sent"))
        done.append(out)
    calls = RUN_MAX_CALLS - remaining
    chars_read = sum(int(part.get("chars_read") or 0) for part in done)
    if not done:
        result = _empty(stopped, [])
        result.update(calls=calls, chars_read=0, unread=unread, partial=True, truncated=True)
        return result
    merged = _merge(done)
    parts = [str(part.get("summary") or "").strip() for part in done if str(part.get("summary") or "").strip()]
    if len(parts) > 1 and remaining >= 1:
        joined, switches = merge_summaries(router, parts, language, provider=provider, models=models, refusals=refusals)
        remaining -= 1
        calls = RUN_MAX_CALLS - remaining
        if joined:
            merged["summary"] = joined
            merged["model_switches"] += switches
    merged["model_switches"] = _one_per_model(merged["model_switches"])
    merged["calls"] = calls
    merged["chars_read"] = chars_read
    merged["unread"] = unread
    merged["partial"] = bool(unread)
    merged["truncated"] = bool(unread) or any(part.get("truncated") for part in done)
    return merged
