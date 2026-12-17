"""ESSENCE-SYNTHESIS-001. One reading of a region's sources, eight at a time.

Each model call sees at most eight passages. A longer list is split into
batches, and the batch results are joined without another model call, so the
join cannot add text the batches did not already take from the sources.
"""

from __future__ import annotations

import json
import logging
import math
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from sai.connectors.web.script_data import page_heading
from sai.jsonl_store import append_jsonl_line
from sai.runtime.versions import add_version
from sai.models.schema import DEFAULT_MAX_OUTPUT_TOKENS, Capability, ModelRequest
from sai.runtime.fence import FENCE_RULE, fence
from sai.runtime.lexical_bridge import scoring_tokens, tokenize
from sai.runtime.zh_tw_style import ZH_TW_PROSE_STYLE
from sai.text_fold import fold_script

_log = logging.getLogger(__name__)

MAX_SOURCES = 8
PASSAGE_CHARS = 1200
#: A chain that reports LARGE_WINDOW tokens gets at most CALL_CHARS of source text a call, SOURCE_CHARS a source.
LARGE_WINDOW = 128_000
WINDOW_SHARE = 5
CALL_CHARS = 48_000
SOURCE_CHARS = 16_000
SECTION_CHARS = 1500
#: Reasoning models (e.g. groq openai/gpt-oss-*) can spend the whole budget on
#: hidden tokens and return empty visible text at 2000; 4096 is enough for one
#: source, and one retry doubles it when the first answer was truncated empty.
ESSENCE_MAX_TOKENS = DEFAULT_MAX_OUTPUT_TOKENS
ESSENCE_RETRY_MAX_TOKENS = DEFAULT_MAX_OUTPUT_TOKENS * 2

ESSENCE_SYSTEM = (
    "You read a small catalogue of the user's own sources and say what they share. "
    "Reply with JSON only, exactly this shape, keys in this order: "
    '{"stances": [{"source_id": "<catalogue id>", "position": "<that source\'s stance, one sentence>"}], '
    '"logic": [{"support": [{"source_id": "<catalogue id>", "quote": "<words copied exactly from that source\'s text>"}], '
    '"source_ids": ["<catalogue id>"], "text": "<one sentence>", "kind": "stated | inferred"}], '
    '"conflicts": [{"about": "<the one part of the QUESTION both sides answer>", "sides": [{"source_id": "<id>", '
    '"quote": "<exact words>", "position": "<its answer>"}, {"source_id": "<another id>", "quote": "<exact words>", '
    '"position": "<its answer>"}], "same_case": "<one person, one decision: what each quote tells them>", '
    '"can_both_hold": true | false}], '
    '"summary": "<the main points as connected prose, 3 to 5 full sentences>"}. '
    "Every logic sentence needs at least one catalogue id. kind is stated when the sources say it, inferred when it is "
    "your own interpretation. For every sentence, stated or inferred, give for each cited source a short quote copied "
    "word for word from one paragraph of that source's text, never from a ## heading, and put every figure the "
    "sentence states in the quote. "
    "summary tells a reader what the sources are about and why it matters, as a short story in 3 to 5 full sentences: "
    "no lists, bullets, numbering, arrows or headings. "
    f"At most {MAX_SOURCES} stances. Use only source ids from the catalogue. "
    "A stance is what the source itself argues. An example, a counterexample, a view it quotes to reject, a "
    "character's line, a quiz or a page instruction is not its stance. "
    "Each catalogue row has shown: whole, parts (the sections nearest the question) or opening (no section shares "
    "the question's words). Lines that start with ## are the source's own headings. "
    "With no QUESTION, or only a fenced region name, every source counts as on the subject. Otherwise a source that "
    "says nothing on the QUESTION gets a stance that says so; leave it out of logic, and never stretch "
    "it to fit. When it is not shown whole, say only that the shown text does not cover it. "
    "The first logic sentence is the one reason, rule or piece of advice that sources share on the QUESTION, specific "
    "enough that it would be false of another book. Choose the quotes first, then write only what each quote says by "
    "itself, with the other quotes covered, about the same subject. A sentence that fits only because it is general "
    "(plan ahead, arrange the conditions, judge by the situation) is a theme, not shared logic, and neither is a link "
    "that only you draw between two quotes. "
    "When one source does not say it, leave that source out of source_ids; "
    "two sources that say one thing are better than three under a theme. "
    "A logic text holds one point and never joins one source's point to another's with and or or. It states the point "
    "itself and does not name or count sources or authors: source_ids shows the reader who holds it. "
    "Only when no two say one thing, say that, with kind inferred. "
    "When two sources give different answers to the QUESTION, or one rejects what the other advises, put it in "
    "conflicts with exactly two sides and a quote for each. First look for these: opposite advice, opposite "
    "explanations, another thing to weigh first, a limit that the other tells the reader to go past. "
    "Then test each pair on same_case. Both quotes must speak of that same decision, for the same kind of person and "
    "situation; a general value (be honest, be sincere) does not answer a question about one technique. "
    "can_both_hold is true when the person can do or believe both: another topic, emphasis, step, case or audience. "
    "Such a pair is no conflict, and neither the logic nor the summary presents it as one. "
    "An empty list is a good answer when nothing passes. "
    "The summary claims nothing beyond the logic, stances and conflicts, and says all only of what every source says. "
    "A sentence or a stance without a catalogue id is useless. "
    + FENCE_RULE
)

_JSON_OBJECT = re.compile(r"\{.*\}", re.S)

LANGUAGES = {"zh-TW": "Traditional Chinese as used in Taiwan", "en": "English"}


def language_rule(language: str | None) -> str:
    """One prompt sentence that fixes the language of every text and position."""
    code = str(language or "").strip()
    name = LANGUAGES.get(code)
    if name:
        rule = f" Write every text and position in {name}, whatever language the sources use."
    else:
        rule = " Write every text and position in the language of the QUESTION; with no question, in the language most of the catalogue uses."
    return rule if code == "en" else f"{rule} {ZH_TW_PROSE_STYLE}"


#: Phrases that only ask. A noun that can be a subject (文章, 關係, 邏輯) is here only inside such a phrase.
_FRAME = re.compile(fold_script(
    r"[這那](?:些|[一二兩三四五六七八幾\d]*[篇份本])(?:文章|來源|書)?(?:對(?=.有什麼))?"
    r"|(?:有什麼|有何|有哪些)(?:共同|共通)的?(?:邏輯|觀點|看法|主張|立場|點|之處)(?:[和與跟及、](?:分歧|不同|差異))?"
    r"|(?:共同|共通)的?(?:(?:邏輯|觀點|看法|主張|立場|點|之處)[和與跟及、](?:分歧|不同|差異)|邏輯)"
    r"|(?:有什麼|有何|有哪些)(?:分歧|不同|差異|看法|觀點|立場|主張)"
    r"|分歧(?=是什麼|在哪)|怎麼|為什麼|(?:是|(?<![擁所佔持含具享])有)?(?:什麼|哪些)|如何|為何|在?哪裡|有沒有|是不是|該不該|要不要|還是|的時候|(?<![目標])的"
    r"|\bthese(?: two| three| \d+)? (?:sources|articles|books)(?: (?:share|say|think|agree|disagree|differ)\b)?"
    r"|\bin common\b|\bcommon logic\b|\bdo they (?:agree|disagree|differ)\b|\b(?:have|has|should|there)\b|['’](?:s|t|re|ve|ll|d)\b"), re.I)
_HEADING_LINE = re.compile(r"#{1,6}\s+\S")
_SENTENCE_END = re.compile(r"[。！？；!?;\n][」』”’）)]*|\.\s")


def subject_tokens(query: str) -> set[str]:
    """The question's words without the phrases that only ask. A lone Chinese character counts when nothing else is left."""
    tokens = scoring_tokens(_FRAME.sub(" ", fold_script(query or "")))
    return {token for token in tokens if len(token) > 1 or token.isascii()} or tokens


def _shared(wanted: set[str], text: str) -> set[str]:
    """A lone character (愛) is looked up in the text: tokenize gives pairs, so it would match nothing."""
    found = wanted & tokenize(text)
    single = {token for token in wanted if len(token) == 1 and not token.isascii()}
    return found | {token for token in single if token in fold_script(text)}


def _cut(text: str, room: int) -> int:
    """Where to cut a text longer than `room`: after its last sentence end, so a condition stays with its sentence."""
    return max((m.end() for m in _SENTENCE_END.finditer(text, 0, room)), default=room)


def _sections(text: str, size: int) -> list[tuple[str, str]]:
    """(heading, body) pieces of at most `size` characters, heading included. A long section is cut
    between paragraphs where it can be, and every piece keeps the heading."""
    blank_lines = bool(re.search(r"\n\s*\n", text))
    out: list[tuple[str, str]] = []
    heading = ""
    paragraphs: list[str] = []

    def flush() -> None:
        room = max(1, size - len(heading) - 2)
        body = ""
        for part in re.split(r"\n\s*\n" if blank_lines else r"\n", "\n".join(paragraphs)):
            part = part.strip()
            if body and len(body) + 2 + len(part) > room:
                out.append((heading, body))
                body = ""
            while len(part) > room:
                at = _cut(part, room)
                out.append((heading, part[:at].strip()))
                part = part[at:].strip()
            body = f"{body}\n\n{part}" if body and part else body or part
        if body or (heading and not paragraphs):
            out.append((heading, body))

    for line in text.splitlines():
        if _HEADING_LINE.match(line):
            flush()
            heading, paragraphs = line.strip()[:min(200, size // 2)], []
        else:
            paragraphs.append(line)
    flush()
    return out


def select_passage(text: str, query: str = "", limit: int = PASSAGE_CHARS) -> tuple[str, str]:
    """(passage of at most `limit` characters, shown): whole, parts or opening.

    A text that fits is sent whole. Otherwise the sections that share the question's subject words
    come first: enough to show each of those words, then the best matches, then their neighbours.
    """
    raw = (text or "").strip()
    if len(raw) <= limit:
        return raw, "whole"
    wanted = subject_tokens(query)
    pieces = _sections(raw, min(SECTION_CHARS, limit // 2))
    heads = [_shared(wanted, page_heading(heading)) for heading, _body in pieces]
    hits = [head | _shared(wanted, body) for head, (_heading, body) in zip(heads, pieces)]
    weight = {token: math.log(1 + len(pieces) / sum(token in hit for hit in hits)) for token in set().union(*hits)}
    scores = [sum(weight[t] for t in hit) + sum(weight[t] for t in head) for hit, head in zip(hits, heads)]
    matched = [index for index, score in enumerate(scores) if score]
    if not matched:
        at = _cut(raw, limit)
        return raw[:at if at > limit // 2 else limit].strip(), "opening"
    order: list[int] = []
    unseen = set(weight)
    while unseen:
        order.append(max(range(len(pieces)), key=lambda i: (sum(weight[t] for t in hits[i] & unseen), scores[i], -i)))
        unseen -= hits[order[-1]]
    order += sorted(set(range(len(pieces))) - set(order), key=lambda i: (-scores[i], min(abs(i - m) for m in matched), i))
    chosen: list[int] = []
    used = 0
    for index in order:
        heading, body = pieces[index]
        cost = len(heading) + len(body) + 4
        if chosen and used + cost > limit:
            continue
        chosen.append(index)
        used += cost
    lines: list[str] = []
    last = ""
    for index in sorted(chosen):
        heading, body = pieces[index]
        if heading != last:
            lines.append(heading)
            last = heading
        lines.append(body)
    return "\n\n".join(line for line in lines if line), "parts"


def passage_limit(count: int) -> int:
    """Per-source chars so a multi-source catalogue still fits common 8k TPM routes."""
    n = max(1, min(int(count or 1), MAX_SOURCES))
    if n <= 2:
        return PASSAGE_CHARS
    if n <= 3:
        return 600
    return max(280, min(PASSAGE_CHARS, 2000 // n))


ESSENCE_MAX_CALLS = 3
RUN_MAX_CALLS = 30


def call_ceiling(count: int) -> int:
    """Most calls one extraction of `count` sources can make. The consent screen shows this."""
    n = max(0, int(count or 0))
    if n <= 0:
        return 0
    batches = (n + MAX_SOURCES - 1) // MAX_SOURCES
    return min(RUN_MAX_CALLS, batches * ESSENCE_MAX_CALLS)


def window_limit(count: int, context_window: Optional[int]) -> Optional[int]:
    """Characters per source for a model that takes `context_window` tokens. None: small or unknown."""
    if not context_window or context_window < LARGE_WINDOW:
        return None
    return min(SOURCE_CHARS, min(CALL_CHARS, int(context_window) // WINDOW_SHARE) // max(1, min(count, MAX_SOURCES)))


def context_window(router: Any, provider: Optional[str], models: list[str]) -> Optional[int]:
    """The smallest window in the chain, since any of its models may answer. None when one is unknown."""
    engine = (getattr(router, "providers", None) or {}).get(provider) if provider else None
    lookup = getattr(engine, "context_window", None)
    if not callable(lookup):
        return None
    sizes = [lookup(model) for model in models or [getattr(engine, "model", None) or ""]]
    return min(sizes) if all(sizes) else None


def pack_attempts(
    sources: list[dict[str, Any]], context_window: Optional[int] = None,
) -> list[tuple[list[dict[str, Any]], int, tuple[int, ...]]]:
    """(subset, passage_chars, output_token_budgets) from generous to tight.

    Same provider only (ADR-087 / LIBRARY-ESSENCE-PROVIDER-BIND-001). When a
    low-TPM route refuses the full set, later packs send fewer or shorter
    passages on that same provider. Worst case stays within ESSENCE_MAX_CALLS.
    """
    rows = sources[:MAX_SOURCES]
    n = len(rows)
    if n <= 2:
        packs = [(rows, PASSAGE_CHARS, (ESSENCE_MAX_TOKENS, ESSENCE_RETRY_MAX_TOKENS))]
    elif n <= 3:
        packs = [(rows, 600, (3072, ESSENCE_MAX_TOKENS))]
    else:
        packs = [
            (rows, passage_limit(n), (2048,)),
            (rows[:3], 600, (3072,)),
            (rows[:2], PASSAGE_CHARS, (ESSENCE_MAX_TOKENS,)),
        ]
    large = window_limit(n, context_window)
    if large:
        packs[0] = (rows, large, packs[0][2])
    return packs


def catalogue(sources: list[dict[str, Any]], query: str = "", *, limit: int = PASSAGE_CHARS) -> list[dict[str, str]]:
    """At most eight passages, each at most `limit` characters. Order is the caller's."""
    rows: list[dict[str, str]] = []
    seen: set[str] = set()
    for source in sources:
        sid = str(source.get("id") or "").strip()
        if not sid or sid in seen:
            continue
        seen.add(sid)
        text, shown = select_passage(str(source.get("text") or ""), query, limit=limit)
        rows.append({"id": sid, "title": str(source.get("title") or sid)[:200], "shown": shown, "text": text})
        if len(rows) == MAX_SOURCES:
            break
    return rows


def parse(
    text: str, ids: set[str]
) -> Optional[tuple[list[dict[str, Any]], list[dict[str, str]], int, int]]:
    """(logic sentences, stances, stance drops, logic drops) or None.

    A logic sentence with no catalogue id is dropped. If none remain, this is
    not a result. A stance with no catalogue id, a repeat, or an empty
    position is dropped.
    """
    match = _JSON_OBJECT.search(text or "")
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    logic_in = data.get("logic")
    stances_in = data.get("stances")
    if not isinstance(logic_in, list) or not isinstance(stances_in, list):
        return None
    logic: list[dict[str, Any]] = []
    logic_dropped = 0
    for row in logic_in:
        sentence = str(row.get("text") or "").strip() if isinstance(row, dict) else ""
        raw_ids = row.get("source_ids") if isinstance(row, dict) else None
        cited: list[str] = []
        if isinstance(raw_ids, list):
            for sid in raw_ids:
                token = str(sid or "").strip()
                if token in ids and token not in cited:
                    cited.append(token)
        if not sentence or not cited:
            logic_dropped += 1
            continue
        logic.append({"text": sentence[:400], "source_ids": cited, "_raw": row})
    if not logic:
        return None
    kept: list[dict[str, str]] = []
    dropped = 0
    for row in stances_in:
        sid = str(row.get("source_id") or "").strip() if isinstance(row, dict) else ""
        position = str(row.get("position") or "").strip() if isinstance(row, dict) else ""
        if sid not in ids or not position or any(item["source_id"] == sid for item in kept):
            dropped += 1
            continue
        kept.append({"source_id": sid, "position": position[:400]})
        if len(kept) == MAX_SOURCES:
            break
    return logic, kept, dropped, logic_dropped


MAX_SUMMARY = 800


def summary_of(text: str) -> str:
    """The narrative summary as one paragraph. Empty when the model gave none."""
    match = _JSON_OBJECT.search(text or "")
    try:
        data = json.loads(match.group(0)) if match else {}
    except ValueError:
        return ""
    raw = data.get("summary") if isinstance(data, dict) else None
    if isinstance(raw, dict):  # GLM nests the last key: {"summary": {"summary": "..."}}
        raw = raw.get("summary")
    return " ".join(str(raw).split())[:MAX_SUMMARY] if isinstance(raw, str) else ""


def _empty(error: str, used: list[str]) -> dict[str, Any]:
    return {
        "ok": False, "error": error, "logic": [], "stances": [],
        "dropped": 0, "logic_dropped": 0, "used": used,
    }


def _call_essence(
    router: Any,
    request: ModelRequest,
    *,
    provider: Optional[str] = None,
    models: Optional[list[str]] = None,
) -> Any:
    """A bound `provider` walks its own chain only (ADR-087); unbound, library_call follows the Settings order (ADR-132)."""
    from sai.models.provider_chain import library_call, provider_chain, used_up, walk

    if not hasattr(router, "active_answer_route"):
        return router.generate_request(request, task_type="essence")
    if provider:
        chain = list(models or provider_chain(router, provider, request.capability))
        response, attempts, _stop = walk(
            router, request, provider=provider, models=chain, task_type="essence",
        )
        meta = dict(getattr(response, "metadata", None) or {})
        meta["chain_attempts"] = attempts
        if used_up(response, attempts):
            meta["chain_used_up"] = True
        response.metadata = meta
        return response
    return library_call(router, request, task_type="essence")


def _truncated_empty(response: Any) -> bool:
    text = (getattr(response, "text", None) or "").strip()
    return (not text) and bool(getattr(response, "truncated", False) or getattr(response, "finish_reason", None) == "length")


def _stamp(result: dict[str, Any], *, calls: int, chars_read: int,
           provider: Optional[str], models: Optional[list[str]]) -> dict[str, Any]:
    result["calls"] = calls
    result["chars_read"] = chars_read
    if provider:
        result["provider"] = provider
    if models:
        result["models"] = list(models)
    return result


def synthesize(
    router: Any,
    sources: list[dict[str, Any]],
    question: str = "",
    language: str | None = None,
    *,
    provider: Optional[str] = None,
    models: Optional[list[str]] = None,
    call_cap: Optional[int] = None,
    region_name: str = "",
) -> dict[str, Any]:
    """One batch. Bound model calls; shrink the catalogue on the same provider when TPM is tight.

    LIBRARY-ESSENCE-PROVIDER-BIND-001: the provider that answers the unbound first library_call
    (ADR-132; packs are sized for the likely lead) is fixed for every later pack and truncate retry; its chain failing returns rate_limited /
    no_model. `provider` continues a previous batch on that same provider. `call_cap` is the calls this batch may still spend.
    `region_name` stands in for an empty question; it may come from a document, so it is fenced.
    """
    from sai.models.provider_chain import CHAIN_USED_UP, answer_route, provider_chain
    from sai.models.schema import ProviderErrorCode

    cap = ESSENCE_MAX_CALLS if call_cap is None else max(0, min(ESSENCE_MAX_CALLS, int(call_cap)))
    if not sources:
        return _stamp(_empty("no_sources", []), calls=0, chars_read=0, provider=provider, models=models)
    system = ESSENCE_SYSTEM + language_rule(language)
    asked = question or (fence("REGION", region_name) if region_name else "")
    last_error = "no_model"
    used: list[str] = []
    response: Any = None
    rows: list[dict[str, str]] = []
    parsed = None
    offered = min(len(sources), MAX_SOURCES)
    bound_provider = provider
    bound_models = list(models or [])
    calls = 0

    def finish(result: dict[str, Any], *, chars_read: int = 0) -> dict[str, Any]:
        return _stamp(result, calls=calls, chars_read=chars_read, provider=bound_provider, models=bound_models)

    try:
        lead, lead_models = bound_provider, bound_models
        if lead is None and hasattr(router, "active_answer_route"):
            lead = answer_route(router, task_type="essence", capability=Capability.FAST.value)[0]
            lead_models = provider_chain(router, lead, Capability.FAST.value)
        packs = pack_attempts(sources, context_window(router, lead, lead_models))
    except Exception:
        return finish(_empty("no_model", used))
    for subset, limit, budgets in packs:
        rows = catalogue(subset, question or region_name, limit=limit)
        used = [row["id"] for row in rows]
        if not rows:
            return finish(_empty("no_sources", []))
        prompt = f"QUESTION:\n{asked}\n\nCATALOGUE:\n" + fence("CATALOGUE", "\n".join(
            json.dumps(row, ensure_ascii=False) for row in rows
        ))
        pack_refused = False
        for index, budget in enumerate(budgets):
            if calls >= cap:
                return finish(_empty("failed", used))
            request = ModelRequest(
                prompt=prompt, system=system, capability=Capability.FAST.value,
                temperature=0, max_tokens=budget, metadata={"purpose": "essence"},
            )
            try:
                response = _call_essence(
                    router, request, provider=bound_provider, models=bound_models or None,
                )
            except Exception:
                return finish(_empty("no_model", used))
            calls += 1
            if bound_provider is None:
                name = getattr(response, "provider", None)
                if name:
                    bound_provider = str(name)
                    bound_models = provider_chain(router, bound_provider, request.capability)
            if getattr(response, "status", "ok") != "ok":
                if (getattr(response, "metadata", None) or {}).get("chain_used_up"):
                    return finish(_empty(CHAIN_USED_UP, used))
                code = getattr(response, "error_code", None)
                if code in {
                    ProviderErrorCode.RATE_LIMITED.value,
                    ProviderErrorCode.TIMEOUT.value,
                }:
                    err = "rate_limited" if code == ProviderErrorCode.RATE_LIMITED.value else "no_model"
                    return finish(_empty(err, used))
                return finish(_empty("no_model", used))
            parsed = parse(getattr(response, "text", "") or "", {row["id"] for row in rows})
            if parsed is not None:
                logic, stances, dropped, logic_dropped = parsed
                materials = materials_for(rows)
                labels = [evidence(item.pop("_raw"), item, materials) for item in logic]
                conflicts, conflicts_dropped = check_conflicts(getattr(response, "text", "") or "", materials)
                return finish({
                    "ok": True, "error": None,
                    "summary": summary_of(getattr(response, "text", "") or ""),
                    "logic": logic, "stances": stances,
                    "dropped": dropped, "logic_dropped": logic_dropped, "used": used,
                    "evidence": labels, "conflicts": conflicts, "conflicts_dropped": conflicts_dropped,
                    "truncated": len(used) < offered,
                }, chars_read=sum(len(row.get("text") or "") for row in rows))
            last_error = "no_logic"
            if index + 1 < len(budgets) and _truncated_empty(response) and calls < cap:
                continue
            pack_refused = True
            break
        if not pack_refused:
            break

    return finish(_empty(last_error, used))


def _unread(source: dict[str, Any], reason: str) -> dict[str, str]:
    sid = str(source.get("id") or "")
    return {"id": sid, "title": str(source.get("title") or sid), "reason": reason}


def _merge(parts: list[dict[str, Any]]) -> dict[str, Any]:
    logic: list[dict[str, Any]] = []
    evidence_rows: list[dict[str, Any]] = []
    stances: list[dict[str, str]] = []
    seen: set[str] = set()
    conflicts: list[dict[str, Any]] = []
    summaries: list[str] = []
    used: list[str] = []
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
        dropped += int(part.get("dropped") or 0)
        logic_dropped += int(part.get("logic_dropped") or 0)
        conflicts_dropped += int(part.get("conflicts_dropped") or 0)
    return {
        "ok": True, "error": None,
        "summary": "\n\n".join(summaries),
        "logic": logic, "stances": stances,
        "dropped": dropped, "logic_dropped": logic_dropped, "used": used,
        "evidence": evidence_rows, "conflicts": conflicts, "conflicts_dropped": conflicts_dropped,
    }


def read_in_batches(router: Any, sources: list[dict[str, Any]], question: str = "", language: str | None = None,
                    *, region_name: str = "") -> dict[str, Any]:
    """Every source enters one batch of at most eight. Stop at RUN_MAX_CALLS and list what was not read.

    A failed batch leaves that batch and every later source unread. Finished batches stay,
    so the caller gets a partial result instead of nothing.
    """
    groups = [sources[i:i + MAX_SOURCES] for i in range(0, len(sources), MAX_SOURCES)]
    remaining = RUN_MAX_CALLS
    provider: Optional[str] = None
    models: Optional[list[str]] = None
    done: list[dict[str, Any]] = []
    unread: list[dict[str, str]] = []
    stopped = "failed"
    for index, group in enumerate(groups):
        if remaining < 1:
            unread.extend(_unread(src, "call_limit") for later in groups[index:] for src in later)
            break
        out = synthesize(
            router, group, question, language, region_name=region_name,
            provider=provider, models=models, call_cap=min(ESSENCE_MAX_CALLS, remaining),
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
    merged["calls"] = calls
    merged["chars_read"] = chars_read
    merged["unread"] = unread
    merged["partial"] = bool(unread)
    merged["truncated"] = bool(unread) or any(part.get("truncated") for part in done)
    return merged


SUPPORTED, INFERRED, INSUFFICIENT = "SUPPORTED", "INFERRED", "INSUFFICIENT"
CONFLICTED, CONFLICT_UNCONFIRMED = "CONFLICTED", "UNCONFIRMED"
#: LIBRARY-EVIDENCE-001: SUPPORTED means each cited quote passed grounding.check_support on the
#: shown passage. It is not entailment or an external fact check.
LABEL_BASIS = "quote_in_shown_passage"


def materials_for(rows: list[dict[str, str]]) -> list[Any]:
    """The catalogue passages as grounding materials: exactly the text the model was shown."""
    from sai.cognition.grounding import SourceMaterial

    return [
        SourceMaterial(id=row["id"], ref=row["id"], title=row.get("title") or row["id"],
                       authority="USER_SUPPLIED", kind="workspace", text=row.get("text") or "")
        for row in rows
    ]


#: A figure inside a source's own title (《創業的100道習題》) is a name, not a claim.
_BOOK_TITLE = re.compile(r"《([^》]*[^\W\d][^》]*)》")


def _check(claim: str, source_id: str, quote: Any, materials: list[Any]) -> dict[str, Any]:
    from sai.cognition.grounding import MAX_QUOTE_CHARS, check_support, normalize

    text = str(quote or "").strip()
    if not text:
        return {"source_id": source_id, "quote": None, "ok": False, "reason": "no supporting quote given"}
    titles = [normalize(m.title) for m in materials]
    claim = _BOOK_TITLE.sub(lambda m: "" if any(normalize(m[1]) in title for title in titles) else m[0], claim)
    found, why = check_support(claim, source_id, text, materials)
    return {"source_id": source_id, "quote": text[:MAX_QUOTE_CHARS], "ok": found is not None, "reason": why}


def _label(kind: str, checks: list[dict[str, Any]]) -> str:
    if kind == "inferred":
        return INFERRED
    return SUPPORTED if checks and all(check["ok"] for check in checks) else INSUFFICIENT


def _conflict_status(sides: list[dict[str, Any]]) -> str:
    return CONFLICTED if all(side["ok"] for side in sides) else CONFLICT_UNCONFIRMED


def evidence(raw: Any, item: dict[str, Any], materials: list[Any]) -> dict[str, Any]:
    """The label of one logic sentence, with every check and its reason.

    inferred stays INFERRED even when a quote passes: a quote does not turn an
    interpretation into a statement. A stated sentence is SUPPORTED only when every
    cited source passes; otherwise INSUFFICIENT, with each failing reason kept.
    """
    raw = raw if isinstance(raw, dict) else {}
    kind = "inferred" if str(raw.get("kind") or "").strip().lower() == "inferred" else "stated"
    quotes: dict[str, Any] = {}
    for entry in raw.get("support") if isinstance(raw.get("support"), list) else []:
        if isinstance(entry, dict):
            sid = str(entry.get("source_id") or "").strip()
            if sid and sid not in quotes:
                quotes[sid] = entry.get("quote")
    checks = [_check(item["text"], sid, quotes.get(sid), materials) for sid in item["source_ids"]]
    return {"label": _label(kind, checks), "kind": kind, "basis": LABEL_BASIS, "checks": checks}


def check_conflicts(text: str, materials: list[Any]) -> tuple[list[dict[str, Any]], int]:
    """Declared conflicts, each side checked on its own source.

    CONFLICTED only when both sides pass; a declared conflict that does not is
    UNCONFIRMED (待確認). Both claims, both quotes and both results are kept.
    """
    match = _JSON_OBJECT.search(text or "")
    try:
        data = json.loads(match.group(0)) if match else {}
    except ValueError:
        data = {}
    raw = data.get("conflicts") if isinstance(data, dict) else None
    ids = {m.id for m in materials}
    kept: list[dict[str, Any]] = []
    dropped = 0
    for row in raw if isinstance(raw, list) else []:
        sides_in = row.get("sides") if isinstance(row, dict) else None
        sides: list[dict[str, Any]] = []
        for side in sides_in if isinstance(sides_in, list) else []:
            sid = str(side.get("source_id") or "").strip() if isinstance(side, dict) else ""
            position = str(side.get("position") or "").strip() if isinstance(side, dict) else ""
            if sid in ids and position and all(s["source_id"] != sid for s in sides):
                sides.append({"position": position[:400], **_check(position, sid, side.get("quote"), materials)})
        if len(sides) != 2 or str(row.get("can_both_hold")).lower() != "false":
            dropped += 1
            continue
        kept.append({"about": str(row.get("about") or "").strip()[:200], "status": _conflict_status(sides),
                     "basis": LABEL_BASIS, "sides": sides})
        if len(kept) == MAX_SOURCES:
            break
    return kept, dropped


def locate_quotes(library: Any, result: dict[str, Any]) -> None:
    """LIB-IDEAL-002: a passing quote gets the segment (and PDF page) of its source that holds it. A quote that
    no single segment holds (two paragraphs, a heading) opens nowhere: it fails, and its label is worked out again.

    The locator names that source id's own segments, so it stays true after a re-import:
    a revision is another source id, and this one is never rewritten.
    """
    checks = [check for ev in result.get("evidence") or [] for check in ev.get("checks") or []]
    checks += [side for conflict in result.get("conflicts") or [] for side in conflict.get("sides") or []]
    for check in checks:
        if check.get("ok") and check.get("quote"):
            try:
                found = library.locate(check["source_id"], check["quote"])
            except Exception:
                found = None
            check.update(found or {"ok": False, "reason": "the quote is not in one segment of the source"})
    for ev in result.get("evidence") or []:
        ev["label"] = _label(ev["kind"], ev["checks"])
    for conflict in result.get("conflicts") or []:
        conflict["status"] = _conflict_status(conflict["sides"])


def _field(segment: Any, name: str) -> Any:
    return segment.get(name) if isinstance(segment, dict) else getattr(segment, name, None)


def _full_text(core: Any, source_id: str) -> Optional[str]:
    """The source's segments with their headings, which Library._text leaves out. None when it could not be read."""
    library = getattr(core, "library", None)
    knowledge = getattr(core, "knowledge", None)
    try:
        if hasattr(library, "segments"):
            segments = library.segments(source_id)
        else:
            segments = knowledge.get_segments(source_id, scope_id=core.workspace_id) if knowledge is not None else []
        parts: list[str] = []
        last = None
        for seg in segments:
            heading, text = _field(seg, "heading"), str(_field(seg, "text") or "").strip()
            if heading and heading != last:
                parts.append(f"## {heading}")
            last = heading
            if text and text != heading:
                parts.append(text)
        return "\n\n".join(parts) or (library._text(source_id) if hasattr(library, "_text") else "") or ""
    except Exception as exc:
        _log.warning("source text for %s not read (%s)", source_id, type(exc).__name__)
        return None


def region_members(library: Any, region_id: str) -> list[str]:
    """The sources a region target reads: those whose primary region it is (the Library's own list)."""
    return [str(item["id"]) for item in library.list_sources(region_id=region_id)]


def respond(core: Any, body: dict[str, Any]) -> dict[str, Any]:
    """POST /v1/essence. This workspace only. source_ids wins over region_id. A retired `topic` is no target."""
    library = getattr(core, "library", None)
    raw_ids = body.get("source_ids")
    region_id = str(body.get("region_id") or "").strip()
    question = str(body.get("question") or "").strip()
    has_ids = isinstance(raw_ids, list) and any(str(item or "").strip() for item in raw_ids)
    if not has_ids and not region_id:
        return _empty("topic_retired" if str(body.get("topic") or "").strip() else "target_required", [])
    if raw_ids is not None and not isinstance(raw_ids, list):
        return _empty("target_required", [])

    wanted: list[str] = []
    if isinstance(raw_ids, list) and raw_ids:
        for item in raw_ids:
            sid = str(item or "").strip()
            if sid:
                wanted.append(sid)
    elif library is not None and region_id:
        wanted.extend(region_members(library, region_id))
    if hasattr(library, "one_per_document"):
        # LIB-IDEAL-002: two versions or two copies of one document are one input, never a conflict.
        wanted = library.one_per_document(wanted)

    name = library.region_index().names.get(region_id, "") if library is not None and region_id and not has_ids else ""
    sources: list[dict[str, Any]] = []
    not_read: list[dict[str, str]] = []
    for sid in wanted:
        if library is None or library.page(sid) is None:
            continue
        page = library.page(sid)
        full = _full_text(core, sid)
        source = {"id": sid, "title": str(page.get("title") or sid)}
        if full is None:
            not_read.append(_unread(source, "not_read"))
            continue
        sources.append({**source, "text": full, "chars_total": len(full)})
    router = getattr(core, "router", None)
    if len(sources) <= MAX_SOURCES:
        result = synthesize(router, sources, question, body.get("language"), region_name=name)
        result["truncated"] = bool(result.get("truncated")) or len([sid for sid in wanted if sid]) > MAX_SOURCES
        result.setdefault("unread", [])
        result.setdefault("partial", False)
    else:
        result = read_in_batches(router, sources, question, body.get("language"), region_name=name)
    result["chars_total"] = sum(int(src.get("chars_total") or 0) for src in sources)
    result.setdefault("chars_read", 0)
    result.setdefault("unread", [])
    result.setdefault("calls", 0)
    if not_read:
        result["unread"] = not_read + list(result["unread"])
        result["partial"] = True
    if result.get("ok") and library is not None:
        locate_quotes(library, result)
    if result.get("ok"):
        deps = dependencies(core, body)
        prev = _quietly(saved, core, body) if not question else None
        result["at"] = _save(core, target_key(body), body.get("language"), result,
                             question=question, deps=deps)
        result["question"] = question
        result["stale"] = False
        if not question:
            why = "first" if prev is None else (prev.get("stale_reason") or "regenerated")
            _quietly(add_version, core, target_key(body), str(result.get("summary") or ""), why,
                     list(result.get("used") or []), str(body.get("language") or ""))
            if library is not None and str(target_key(body) or "").startswith("region:"):
                _quietly(write_claims, library, result)
    return result


def write_claims(library: Any, result: dict[str, Any]) -> int:
    """ADR-112 §9: every stated, SUPPORTED sentence of a region essence is proposed as a claim, each passing
    quote as evidence. Returns how many proposals were made. An answer to a question never reaches here."""
    from sai.knowledge.claims import ClaimStore, EvidenceRef
    from sai.knowledge.independence import source_independence_key
    from sai.runtime.support import sentence_around

    store = ClaimStore.for_library(library)
    made = 0
    for item, label in zip(result.get("logic") or [], result.get("evidence") or []):
        if label.get("label") != SUPPORTED or label.get("kind") != "stated":
            continue
        refs, checks = [], []
        for check in label.get("checks") or []:
            if not check.get("ok") or not check.get("quote"):
                continue
            sid = str(check["source_id"])
            source = library._find_source(sid)
            page = library.page(sid) or {}
            quote = str(check["quote"])
            refs.append(EvidenceRef(
                source_id=sid, segment_id=check.get("segment_id"), quote=quote,
                independence_key=str(source_independence_key(getattr(source, "metadata", None), sid,
                                                              root=library.document_root(sid)) or sid),
                source_rev=page.get("content_hash"), context=sentence_around(library._text(sid), quote), origin="essence"))
            checks.append({"label": SUPPORTED, "basis": LABEL_BASIS, "checks": [dict(check)]})
        if not refs:
            continue
        try:
            if store.propose(str(item.get("text") or ""), refs, checks) is not None:
                made += 1
        except Exception:
            _log.warning("claim proposal failed; the next sentence is still proposed", exc_info=True)
    if made:
        from sai.knowledge.contradictions import record_local

        _quietly(record_local, library)
    return made


def _quietly(fn: Any, *args: Any) -> Any:
    try:
        return fn(*args)
    except Exception:
        _log.warning("%s failed; the answer is kept", getattr(fn, "__name__", "step"), exc_info=True)
        return None


_SAVE_LOCK = threading.Lock()
_KEPT = (
    "summary", "logic", "stances", "used", "dropped", "logic_dropped", "truncated",
    "evidence", "conflicts", "conflicts_dropped",
    "chars_read", "chars_total", "unread", "partial", "calls",
)


def target_key(body: dict[str, Any]) -> Optional[str]:
    """`sources:<sorted ids>`, else `region:<dom_id>`; source ids win, as in respond.

    `topic:<name>` is a retired key (before SAI-383). It is only read back, as history.
    """
    raw_ids = body.get("source_ids")
    if isinstance(raw_ids, str):
        raw_ids = raw_ids.split(",")
    ids = sorted({str(item or "").strip() for item in raw_ids or [] if str(item or "").strip()}) if isinstance(raw_ids, list) else []
    if ids:
        return "sources:" + ",".join(ids)
    region_id = str(body.get("region_id") or "").strip()
    if region_id:
        return f"region:{region_id}"
    topic = str(body.get("topic") or "").strip()
    return f"topic:{topic}" if topic else None


def _file(core: Any) -> Optional[Path]:
    shelves = getattr(getattr(core, "library", None), "file", None)
    return Path(shelves).parent / "essence.jsonl" if shelves else None


PIPELINE_VERSION = "essence/5"


def dependencies(core: Any, body: dict[str, Any]) -> dict[str, Any]:
    """What a saved essence was made from: the region's members and each source's content hash."""
    library = getattr(core, "library", None)
    if library is None:
        return {}
    key = target_key(body) or ""
    if key.startswith("topic:"):
        return {}
    if key.startswith("region:"):
        ids = sorted(region_members(library, key[len("region:"):]))
    else:
        ids = key[len("sources:"):].split(",") if key else []
    hashes = {}
    for sid in ids:
        page = library.page(sid) if sid else None
        hashes[sid] = (page or {}).get("content_hash") or ("present" if page else None)
    return {"members": ids, "hashes": hashes, "pipeline": PIPELINE_VERSION}


def stale_reason(core: Any, key: str, saved_deps: Any) -> Optional[str]:
    """None when the saved result still matches its sources; else why not."""
    if key.startswith("topic:"):
        return "topic_retired"
    if not isinstance(saved_deps, dict) or not saved_deps:
        return "unknown_sources"  # WS-E: a row saved before WS-E recorded no deps
    if saved_deps.get("pipeline") != PIPELINE_VERSION:
        return "pipeline_changed"
    body = ({"source_ids": key[len("sources:"):].split(",")} if key.startswith("sources:")
            else {"region_id": key[len("region:"):]})
    now = dependencies(core, body)
    if now.get("members") != saved_deps.get("members"):
        return "membership_changed"
    if now.get("hashes") != saved_deps.get("hashes"):
        return "source_changed"
    return None


def _save(core: Any, key: Optional[str], language: Any, result: dict[str, Any], *,
          question: str = "", deps: Optional[dict[str, Any]] = None) -> Optional[str]:
    path = _file(core)
    if path is None or key is None:
        return None
    at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    row = {"key": key, "language": str(language or ""), "question": question, "deps": deps or {},
           "at": at, "result": {k: result.get(k) for k in _KEPT}}
    try:
        with _SAVE_LOCK:
            path.parent.mkdir(parents=True, exist_ok=True)
            append_jsonl_line(path, json.dumps(row, ensure_ascii=False))
    except OSError:
        return None
    return at


def saved(core: Any, query: dict[str, Any]) -> Optional[dict[str, Any]]:
    """The latest saved result for this target, or None. Reads only this workspace's file.

    With a language, only a result in that language comes back. The result names
    its question and says whether it is stale (WS-E), so it is never silently reused.
    """
    key = target_key(query)
    language = str(query.get("language") or "").strip()
    path = _file(core)
    if key is None or path is None or not path.is_file():
        return None
    latest = None
    with _SAVE_LOCK:
        lines = path.read_text(encoding="utf-8").splitlines()
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("key") == key and isinstance(row.get("result"), dict):
            if language and str(row.get("language") or "") != language:
                continue
            latest = row
    if latest is None:
        return None
    reason = stale_reason(core, key, latest.get("deps"))
    return {"ok": True, "error": None, "at": latest.get("at"), **latest["result"],
            "language": latest.get("language") or None, "question": latest.get("question") or "",
            "stale": reason is not None, "stale_reason": reason}
