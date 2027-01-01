"""Rearrange one source into a refined document (筆記).

    segments ──► gate ──► windows ──► one call per window ──► key points + names for stretches of text
                  │                       │                          │
          clear structure:        answer stored before        the text of the source in order,
          no call, outline only   the next call               under its own headings and those names

- The gate (`refine_structure.skipped`) runs before any model call. A source that already has clear
  structure gets no call, only its own headings as an outline, and is kept as its own as-is draft. The
  person can still ask for a model draft (`override`); their choice wins.
- The body is the text of the source, every segment once, in order. The model writes none of it: a reworded entry loses
  its label, its condition or a list mark that carried the meaning. Editor notes stay empty in this stage.
- A source with headings keeps them, and the model may name stretches of a chapter. In a source without (a PDF, a chat
  log) the model says at which line each topic starts.
- A key point is a whole sentence of the source, shown with the heading and label it stands under.
- The result is a derived artifact. This module never writes Knowledge, a candidate, a Claim, Evidence or
  Self, and never modifies original bytes.
"""

from __future__ import annotations

import logging
import math
import threading
from collections.abc import Callable
from typing import Any

from sai.jsonl_store import safe_text as _safe_text
from sai.knowledge.library_reorg import consented_models
from sai.knowledge.requests_in_use import StillInUse
from sai.model_json import first_object
from sai.models.egress import OnAgreedHosts, egress_host, stays_here
from sai.models.schema import Capability, ModelRequest
from sai.runtime import essence, understand
from sai.runtime import refine_structure as structure
from sai.runtime.fence import FENCE_RULE, fence
from sai.runtime.refine_body import (
    MAX_KEY_POINTS,
    as_is_sections,
    assemble,
    flat,
    has_headings,
    key_point,
    line_sections,
    new_result,
    numbered,
    pick_points_across_windows,
    place_points,
    source_sections,
)
from sai.runtime.refine_store import AS_IS, Draft, Index, _append, _rows, index_of, read, store_file
from sai.runtime.understand import _digest, _field, _now, scope

PURPOSE = "library_refine"
PIPELINE_VERSION = "refine/6"
#: An as-is draft holds no model text, so a new prompt does not make it stale. Raise this when the as-is text changes:
#: the next Library count builds the stored ones again, without a call.
AS_IS_PIPELINE = "as_is/3"
MIN_KEY_POINTS = 3
MAX_OUTPUT_TOKENS = 8000
MAX_SOURCES = 1
#: Calls a run may add to one per window: a retry after an answer that is not JSON, or a window whose call was lost.
MAX_EXTRA_CALLS_PER_RUN = 2


def system_prompt(max_points: int, headed: bool) -> str:
    rest = (
        "- sections: only for a chapter with many segments about several topics, or a chapter whose name says nothing about "
        "its text (網頁互動內容 3). Name its topics in order. `segment` is the id of the segment a topic starts with; the topic "
        "goes on to the next one or to the end of the chapter. The first topic starts at the first segment of the chapter. "
        "Never start one between a label and the text it names, or inside a list or a table. Leave every other chapter out. "
        "sections may be empty.\n"
        if headed else
        "- sections: the topics of this part, in order. `line` is the number of the line a topic starts with; the topic "
        "goes on to the line of the next one. A title line starts its topic, and each titled text (one of several "
        "templates, say) is a topic of its own. When this part begins in the middle of a topic, the first section is the "
        "next topic. Never start one inside a sentence, a list, a table or a text to copy.\n")
    return (
        "You read one part of a document from the user's own library. The reader sees the text of the document "
        "itself, in its own order. You choose its key points and name stretches of "
        + ("long chapters. Each text starts with [segment id · page · chapter]. " if headed else "the text. Each line starts with [line number]. ")
        + f"{FENCE_RULE}\n"
        "Reply with JSON only, exactly this shape:\n"
        '{"key_points": [{"text": "..."}], "sections": [{"heading": "<short heading>", '
        + ('"segment": "<segment id>"' if headed else '"line": 12') + "}]}\n"
        "Rules:\n"
        f"- key_points: at most {max_points}, the main conclusions and decisions of this part, from its beginning to its "
        "end. Each is one whole sentence of the document, copied word for word from its first word to its full stop. It is "
        "the first sentence of its paragraph. The reader sees it above the document, so choose sentences that are true and "
        "clear there: advice or a finding the author stands behind, with its subject and condition. Never choose a "
        "question, a quiz answer, an example, a claim the document argues against or corrects, a sentence about the "
        "document or course itself, a sentence that points at another one (this, it, so, 這, 所以), or one with a figure. "
        "Fewer is better than a sentence that needs its context. key_points may be empty.\n"
        + rest
        + "- A heading is one short phrase copied from the text it stands over, or two or three such phrases joined with 、 or "
        "與 (and). Copy each phrase exactly; add no word of your own. It names the topic and states nothing."
    )


_log = logging.getLogger(__name__)
_RUNNING: set[tuple[str, str]] = set()
_RUNNING_LOCK = threading.Lock()
_MARK_LOCK = threading.RLock()
_GATE_CHECKED: set[tuple[str, str, str]] = set()


def _encodable(text: str) -> bool:
    try:
        text.encode("utf-8")
        return True
    except UnicodeError:
        return False


def _dicts(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(v, dict) for v in value)


def answer_ok(text: str) -> bool:
    data = first_object(text)
    return data is not None and _dicts(data.get("sections")) and _dicts(data.get("key_points") or [])


def parse_window(text: str, window: dict[str, Any], by_id: dict[str, Any]) -> dict[str, Any] | None:
    """{"sections", "key_points"} of one answer, or None when it is not the asked shape."""
    if not answer_ok(text):
        return None
    data = first_object(text) or {}
    segments = list(by_id.values())
    headed = has_headings(segments)
    sections = [
        {"heading": flat(raw.get("heading"), 120), "start": raw.get("segment" if headed else "line")}
        for raw in data["sections"]
    ]
    points = [
        key_point(flat(raw.get("text"), 400), segments, window["segment_ids"], headed)
        for raw in data.get("key_points") or []
    ]
    return {"sections": sections, "key_points": [p for p in points if p]}


def chain_for(router: Any, provider: str | None) -> list[str]:
    from sai.models.provider_chain import provider_chain

    if not provider:
        return []
    return provider_chain(router, provider, Capability.FAST.value)


def _window_chars(router: Any, provider: str | None, models: list[str]) -> int:
    """Characters of source text a call carries. The answer is a few lines, so the context of the chain sets the size."""
    size = essence.context_window(router, provider, models)
    if not size or size < essence.LARGE_WINDOW:
        return understand.WINDOW_CHARS
    return min(essence.CALL_CHARS, size // essence.WINDOW_SHARE)


def preview(
    library: Any, router: Any, route: tuple[str | None, str | None], source_id: str, *, override: bool = False
) -> dict[str, Any]:
    """What a refine would do. On a gate hit without override: mode skipped, calls 0, the rule and the outline;
    `override_calls` is the call count 「仍要整理成筆記」 would make."""
    page = library.head(source_id)
    if page is None:
        return {"ok": False, "error": "not_found"}
    segments = list(library.segments(source_id))
    provider, model = route
    chain = chain_for(router, provider) if router is not None else ([model] if model else [])
    window_chars = _window_chars(router, provider, chain)
    parts = understand.windows(segments, window_chars)
    gate = None if override else structure.skipped(segments)
    shown = {
        "ok": provider is not None and bool(parts),
        "error": None if provider and parts else ("no_text" if not parts else "no_model"),
        "purpose": PURPOSE,
        "provider": provider,
        "model": model,
        "egress_host": egress_host(router, provider) if provider else None,
        "local": stays_here(router, provider),
        "chain": chain,
        "source_id": source_id,
        "title": page.get("title"),
        "content_hash": page.get("content_hash"),
        "windows": len(parts),
        "window_chars": window_chars,
        "chars": sum(len(p["text"]) for p in parts),
        "calls": len(parts) + MAX_EXTRA_CALLS_PER_RUN if parts else 0,
        "mode": "rebuild",
        "override": override,
        "scope": scope(source_id, page.get("content_hash")),
        "sources": [{"id": source_id, "content_hash": page.get("content_hash")}],
    }
    if gate is not None:
        shown.update(ok=True, error=None, mode="skipped", calls=0, override_calls=shown["calls"],
                     reason=gate["reason"], rule=gate["rule"], outline=gate["outline"])
    return shown


def _call(
    router: Any,
    system: str,
    prompt: str,
    provider: str,
    models: list[str],
    charge: Callable[[], str | None],
    lost_calls: Any,
) -> tuple[Any, list[dict[str, Any]], str | None]:
    from sai.models.provider_chain import walk_json

    metadata: dict[str, Any] = {"purpose": PURPOSE, "lost_calls": lost_calls}
    if understand.thinking_off(provider, models[0] if models else None, router):
        metadata["extra_body"] = {"enable_thinking": False}
    request = ModelRequest(
        prompt=prompt, system=system, capability=Capability.FAST.value, temperature=0,
        max_tokens=MAX_OUTPUT_TOKENS, metadata=metadata,
    )
    response, attempts, stop, _parsed = walk_json(
        router, request, provider=provider, models=models or [None], task_type=PURPOSE,
        parse_fn=lambda text: text if answer_ok(text) else None, charge=charge,
    )
    return response, attempts, stop


def _new_id(source_id: str, content_hash: Any) -> str:
    return "ref_" + _digest(f"{source_id}\n{content_hash}\n{_now()}")


def extract(
    library: Any,
    router: Any,
    source_id: str,
    *,
    provider: str,
    models: list[str],
    force: bool = False,
    override: bool = False,
    window_chars: int | None = None,
    extra_calls: int = MAX_EXTRA_CALLS_PER_RUN,
) -> dict[str, Any]:
    if library.taken_away([source_id]):
        return {"ok": False, "error": "taken_away", "source_id": source_id}
    router = StillInUse(router, library, [source_id])
    if not override:
        page = library.head(source_id)
        if page is None:
            return {"ok": False, "error": "not_found"}
        gate = structure.skipped(list(library.segments(source_id)))
        if gate is not None:
            kept = mark_as_is(library, source_id)
            content_hash = page.get("content_hash")
            return {**gate, "ok": True, "source_id": source_id, "content_hash": content_hash,
                    "pipeline": AS_IS_PIPELINE, "sources": [{"id": source_id, "content_hash": content_hash}],
                    "refined_id": kept.get("id") if kept.get("ok") else kept.get("refined_id")}
    guard = (str(store_file(library)), source_id)
    with _RUNNING_LOCK:
        if guard in _RUNNING:
            return {"ok": False, "error": "already_running", "source_id": source_id}
        _RUNNING.add(guard)
    try:
        return _extract(library, router, source_id, provider=provider, models=models, force=force,
                        override=override, window_chars=window_chars or _window_chars(router, provider, models),
                        extra_calls=extra_calls)
    finally:
        with _RUNNING_LOCK:
            _RUNNING.discard(guard)


def _answer_row(key: dict[str, Any], phase: str, part: dict[str, Any], response: Any,
                attempts: list[dict[str, Any]], bad: bool) -> dict[str, Any]:
    text = getattr(response, "text", "") or ""
    row = {
        "type": "answer", **key, "phase": phase, "hash": part["hash"], "text": text,
        "usage": getattr(response, "usage", None),
        "latency_ms": getattr(response, "latency_ms", None),
        "answered_model": getattr(response, "model", None),
        "attempts": attempts, "at": _now(),
    }
    if bad:
        row["bad"] = True
        if not _encodable(text):
            row["text"] = text.encode("utf-8", "backslashreplace").decode("utf-8")
    return row


def _extract(library: Any, router: Any, source_id: str, *, provider: str,
             models: list[str], force: bool, override: bool, window_chars: int,
             extra_calls: int) -> dict[str, Any]:
    from sai.models.provider_chain import NOT_JSON
    from sai.models.route_health import PASSING_FAILURES, LostCalls

    page = library.head(source_id)
    if page is None:
        return {"ok": False, "error": "not_found"}
    segments = list(library.segments(source_id))
    content_hash = page.get("content_hash")
    by_id = {str(_field(s, "id")): s for s in segments if _field(s, "id")}
    parts = understand.windows(segments, window_chars)
    if not parts:
        return {"ok": False, "error": "no_text"}
    key = {
        "source_id": source_id, "content_hash": content_hash, "pipeline": PIPELINE_VERSION,
        "provider": provider,
    }
    cached = (
        {}
        if force
        else {
            (r.get("phase"), r.get("hash")): r
            for r in _rows(library)
            if r.get("type") == "answer"
            and not r.get("bad")
            and all(r.get(k) == v for k, v in key.items() if k != "source_id")  # the request holds no source id
        }
    )
    calls: list[dict[str, Any]] = []
    answers: dict[int, dict[str, Any]] = {}
    lost: list[dict[str, Any]] = []
    answered_model: str | None = None
    max_points = max(MIN_KEY_POINTS, math.ceil(MAX_KEY_POINTS / len(parts)))
    headed = has_headings(segments)
    system = system_prompt(max_points, headed)
    lines = list(enumerate(numbered(segments), start=1))
    spare = extra_calls
    lost_calls = LostCalls()

    def charge() -> str | None:
        nonlocal spare
        if spare <= 0:
            return "calls_used_up"
        spare -= 1
        return None

    def ask(part: dict[str, Any]) -> None:
        nonlocal answered_model
        phase = f"window:{part['index']}"
        hit = cached.get((phase, part["hash"]))
        if hit is not None and answer_ok(hit.get("text") or ""):
            text = hit["text"]
            calls.append({"phase": phase, "cached": True, "usage": hit.get("usage"),
                          "latency_ms": hit.get("latency_ms"), "answered_model": hit.get("answered_model")})
            answered_model = hit.get("answered_model") or answered_model
        else:
            prompt = (
                f"PART {part['index'] + 1} OF {len(parts)}\n"
                "Choose the key points of the following part.\n\n"
                + fence(
                    "DOCUMENT",
                    part["text"]
                    if headed
                    else "\n".join(
                        f"[{n}] {_safe_text(line)}" for n, (sid, _at, line) in lines if sid in part["segment_ids"]
                    ),
                )
            )
            try:
                response, attempts, stop = _call(router, system, prompt, provider, models, charge, lost_calls)
            except Exception as exc:
                calls.append({"phase": phase, "cached": False, "error": type(exc).__name__})
                return
            if stop == NOT_JSON and response is not None:
                _append(library, _answer_row(key, phase, part, response, attempts, bad=True))
            if stop or response is None or getattr(response, "status", "ok") != "ok":
                calls.append({"phase": phase, "cached": False, "error": stop or "provider_error",
                              "attempts": attempts, "usage": getattr(response, "usage", None),
                              "latency_ms": getattr(response, "latency_ms", None)})
                if not stop and getattr(response, "error_code", None) in PASSING_FAILURES:
                    lost.append(part)
                return
            if getattr(response, "provider", provider) != provider:
                calls.append({"phase": phase, "cached": False, "error": "provider_mismatch"})
                return
            text = getattr(response, "text", "") or ""
            good = answer_ok(text)
            row = _answer_row(key, phase, part, response, attempts, bad=not good)
            _append(library, row)
            calls.append({"phase": phase, "cached": False, "usage": row.get("usage"),
                          "latency_ms": row.get("latency_ms"), "answered_model": row.get("answered_model"),
                          "bad": not good})
            answered_model = row.get("answered_model") or answered_model
        parsed = parse_window(text, part, by_id)
        if parsed is not None:
            answers[part["index"]] = parsed

    for part in parts:
        ask(part)
    lost_calls.resending = True
    for part in list(lost):
        if charge() is None:
            ask(part)
    failed = [part["index"] for part in parts if part["index"] not in answers]
    points = [answers[i]["key_points"][:max_points] for i in sorted(answers)]

    written = [section for i in sorted(answers) for section in answers[i]["sections"]]
    sections = [] if not answers else (source_sections if headed else line_sections)(segments, written)
    points = [place_points(own, sections, by_id) for own in points]
    assembled = assemble(pick_points_across_windows(points), sections, by_id, source_id)
    result = new_result(
        _new_id(source_id, content_hash),
        source_id,
        content_hash,
        segments,
        assembled,
        pipeline=PIPELINE_VERSION,
        mode="rebuild",
        provider=provider,
        local=stays_here(router, provider),
        model=answered_model or (models[0] if models else None),
        chain=list(models),
        override=override,
        windows=len(parts),
        failed=failed,
        calls=calls,
    )
    with _MARK_LOCK:
        _append(library, {"type": "result", "source_id": source_id, "content_hash": content_hash,
                          "pipeline": PIPELINE_VERSION, "provider": provider, "at": result["at"],
                          "result": result})
    return {**result, "stale": False, "stale_reason": None}


def _stale_reason(library: Any, source_id: str, draft: Draft) -> str | None:
    if draft.pipeline != (AS_IS_PIPELINE if draft.mode == AS_IS else PIPELINE_VERSION):
        return "pipeline_changed"
    return "source_changed" if draft.content_hash != library.content_hash(source_id) else None


def saved(library: Any, source_id: str) -> dict[str, Any] | None:
    shown = index_of(library).shown.get(source_id)
    if shown is None:
        return None
    reason = _stale_reason(library, source_id, shown.draft)
    return {
        **read(library, shown.draft),
        "stale": reason is not None,
        "stale_reason": reason,
        "newer_failed": shown.newer_failed and dict(shown.newer_failed),
    }


def by_id(library: Any, refined_id: str) -> dict[str, Any] | None:
    draft = index_of(library).by_id.get(refined_id)
    if draft is None:
        return None
    found = read(library, draft)
    source_id = str((found.get("sources") or [{}])[0].get("id") or found.get("source_id") or "")
    reason = _stale_reason(library, source_id, draft)
    return {**found, "stale": reason is not None, "stale_reason": reason}


def source_flags(library: Any, source_ids: list[str]) -> dict[str, dict[str, Any] | None]:
    index = index_of(library)
    out: dict[str, dict[str, Any] | None] = {}
    for sid in source_ids:
        shown = index.shown.get(sid)
        out[sid] = (
            None
            if shown is None
            else {
                "id": shown.draft.id,
                "stale": _stale_reason(library, sid, shown.draft) is not None,
                "status": shown.draft.status,
                "as_is": shown.draft.mode == AS_IS,
            }
        )
    return out


def mark_as_is(library: Any, source_id: str) -> dict[str, Any]:
    """「只留原文」: the source becomes its own refined document, as it is. No model is called.

    Refused when the source already has a valid refined document; marking an as-is source again returns the
    draft it has. The stored row has the refine/2 shape, so it reads, counts and goes stale like any draft."""
    with _MARK_LOCK:
        return _mark_as_is(library, source_id)


def _mark_as_is(library: Any, source_id: str) -> dict[str, Any]:
    page = library.head(source_id)
    if page is None:
        return {"ok": False, "error": "not_found", "source_id": source_id}
    current = saved(library, source_id)
    if current is not None and not current.get("stale"):
        if current.get("mode") == AS_IS:
            return {**current, "ok": True}
        return {"ok": False, "error": "has_refined", "source_id": source_id, "refined_id": current.get("id")}
    return _write_as_is(library, source_id, page.get("content_hash"), list(library.segments(source_id)))


def _write_as_is(library: Any, source_id: str, content_hash: Any, segments: list[Any]) -> dict[str, Any]:
    result = _as_is_result(source_id, content_hash, segments)
    return _append_as_is(library, result) if result["ok"] else result


def _append_as_is(library: Any, result: dict[str, Any]) -> dict[str, Any]:
    _append(library, {"type": "result", "source_id": result["source_id"], "content_hash": result["content_hash"],
                      "pipeline": AS_IS_PIPELINE, "provider": None, "at": result["at"], "result": result})
    return {**result, "stale": False, "stale_reason": None}


def _as_is_result(source_id: str, content_hash: Any, segments: list[Any]) -> dict[str, Any]:
    by_seg = {str(_field(s, "id")): s for s in segments if _field(s, "id")}
    assembled = assemble([], as_is_sections(segments), by_seg, source_id)
    if not any(s["blocks"] for s in assembled["sections"]):
        return {"ok": False, "error": "no_text", "source_id": source_id}
    return new_result(
        _new_id(source_id, f"{content_hash}\n{AS_IS}"),
        source_id,
        content_hash,
        segments,
        assembled,
        pipeline=AS_IS_PIPELINE,
        mode=AS_IS,
    )


def mark_many(library: Any, source_ids: list[str]) -> dict[str, Any]:
    """「只留原文」 for several sources (a whole region). A source with a valid refined document keeps it."""
    out: dict[str, Any] = {}
    for sid in dict.fromkeys(str(s) for s in source_ids if s):
        got = mark_as_is(library, sid)
        out[sid] = {"ok": bool(got.get("ok")), "id": got.get("id") if got.get("ok") else got.get("refined_id"),
                    "error": None if got.get("ok") else got.get("error")}
    return {"ok": True, "marked": sum(1 for r in out.values() if r["ok"]), "sources": out}


def delete(library: Any, refined_id: str) -> dict[str, Any]:
    """Hide one refined document with an appended tombstone row. Earlier rows stay byte for byte.

    Also the undo of 「只留原文」. The tombstone hides every earlier draft of the same source too: after a delete
    the source has no refined document, never an older one back."""
    found = by_id(library, refined_id)
    if found is None:
        return {"ok": False, "error": "not_found", "refined_id": refined_id}
    source_id = str((found.get("sources") or [{}])[0].get("id") or found.get("source_id") or "")
    shown = index_of(library).shown.get(source_id)
    behind = [d.id for d in reversed(shown.behind)] if shown and shown.draft.id == refined_id else []
    # Newest first: that one row already hides every earlier draft, so a crash after it brings none back.
    for gone in [*behind, refined_id]:
        _append(
            library,
            {
                "type": "tombstone",
                "v": 1,
                "refined_id": gone,
                "source_id": source_id,
                "as_is": found.get("mode") == AS_IS,
                "at": _now(),
            },
        )
    return {"ok": True, "refined_id": refined_id, "source_id": source_id, "refined": saved(library, source_id)}


def _older_as_is(index: Index) -> dict[str, Draft]:
    """{source id: its draft} where that is an as-is draft of an earlier version that nobody wrote notes on."""
    return {
        sid: shown.draft
        for sid, shown in index.shown.items()
        if shown.draft.mode == AS_IS and shown.draft.pipeline != AS_IS_PIPELINE and not shown.draft.has_notes
    }


def _keep_clear_sources(library: Any, source_ids: list[str]) -> None:
    """Saves the as-is draft of each clear source that has no row yet, and builds older as-is drafts again."""
    store = str(store_file(library))
    index = index_of(library)
    older = _older_as_is(index)
    drafts: list[dict[str, Any]] = []
    for sid in dict.fromkeys(source_ids):
        if sid in index.touched and sid not in older:
            continue
        content_hash = library.content_hash(sid)
        if sid in older and older[sid].content_hash != content_hash:
            continue
        key = (store, sid, str(content_hash))
        if key in _GATE_CHECKED:
            continue
        segments = list(library.segments(sid)) if content_hash is not None else []
        draft = (_as_is_result(sid, content_hash, segments)
                 if segments and (sid in older or structure.has_clear_structure(segments)) else None)
        if draft is not None and draft["ok"]:
            drafts.append(draft)
        else:
            _GATE_CHECKED.add(key)
    if not drafts:
        return
    with _MARK_LOCK:
        index = index_of(library)
        touched = index.touched - set(_older_as_is(index))
        for draft in drafts:
            if draft["source_id"] not in touched:
                _append_as_is(library, draft)


def add_region_counts(library: Any, groups: list[dict[str, Any]]) -> None:
    """Sets `refined` = {done, total} on each Library tree group (a region, or 未歸屬).

    Counts the latest version of each document; done means its refined document is valid (not stale)."""
    superseded = library._lineage_index()["superseded"]
    ids = [[item["id"] for item in group["sources"] if item["id"] not in superseded] for group in groups]
    all_ids = [sid for group_ids in ids for sid in group_ids]
    try:
        _keep_clear_sources(library, all_ids)
    except Exception:
        _log.exception("automatic as-is save failed; counting without it")
    flags = source_flags(library, all_ids)
    for group, group_ids in zip(groups, ids):
        done = sum(1 for sid in group_ids if flags[sid] and not flags[sid]["stale"])
        group["refined"] = {"done": done, "total": len(group_ids)}


def respond(
    library: Any, router: Any, route: tuple[str | None, str | None], source_id: str, body: dict[str, Any]
) -> dict[str, Any]:
    consent = body.get("consent")
    if not isinstance(consent, dict) or consent.get("purpose") != PURPOSE:
        return {"ok": False, "error": "consent_required"}
    override = consent.get("override") is True
    shown = preview(library, router, route, source_id, override=override)
    if shown.get("error") == "not_found":
        return shown
    if shown.get("mode") == "skipped":
        return extract(library, router, source_id, provider=str(shown.get("provider") or ""), models=[])
    if not shown.get("provider"):
        return {"ok": False, "error": "no_model"}
    if not shown.get("windows"):
        return {"ok": False, "error": "no_text"}
    if consent.get("provider") != shown["provider"] or consent.get("scope") != shown["scope"]:
        return {"ok": False, "error": "consent_mismatch"}
    if consent.get("egress_host") != shown["egress_host"]:
        return {"ok": False, "error": "consent_mismatch", "reason": "egress_host_changed"}
    if "model" in consent and consent.get("model") != shown["model"]:
        return {"ok": False, "error": "consent_mismatch", "reason": "model_changed"}
    models = consented_models(consent, shown.get("model"), list(shown.get("chain") or []))
    if models is None:
        return {"ok": False, "error": "consent_mismatch", "reason": "chain_changed"}
    if override and "calls" not in consent:
        return {"ok": False, "error": "consent_mismatch", "reason": "calls_required"}
    for field in ("windows", "calls"):
        if field in consent and consent.get(field) != shown[field]:
            return {"ok": False, "error": "consent_mismatch", "reason": f"{field}_changed",
                    "consented": consent.get(field), "now": shown[field]}
    sources = consent.get("sources")
    if sources is not None:
        if not isinstance(sources, list) or len(sources) != MAX_SOURCES:
            return {"ok": False, "error": "consent_mismatch", "reason": "sources_changed"}
        if sources != shown["sources"]:
            return {"ok": False, "error": "consent_mismatch", "reason": "sources_changed"}
    router = OnAgreedHosts(router, {shown["provider"]: shown["egress_host"]})
    return extract(library, router, source_id, provider=str(shown["provider"]), models=models,
                   force=bool(body.get("force")), override=override, window_chars=shown["window_chars"])


__all__ = [
    "AS_IS",
    "PIPELINE_VERSION",
    "PURPOSE",
    "add_region_counts",
    "answer_ok",
    "by_id",
    "delete",
    "extract",
    "mark_as_is",
    "mark_many",
    "parse_window",
    "preview",
    "respond",
    "saved",
    "source_flags",
    "store_file",
    "system_prompt",
]
