"""SELF-DOCUMENT-001: "Sai 怎麼看我" — the Self document and its narratives.

The document is a projection of Personal Context items, built on each read
and never stored. The only new data is a SelfNarrative: one short text per
(Workspace, category) that Sai writes when the Owner presses a button, or
that the Owner rewrites. Every model sentence must cite a Self item id; a
sentence without a cite is dropped before anything is stored.

A narrative is not a Self item: it lives in its own file
(data/context/narratives.jsonl), never in the Personal Context store, never
in growth and never in world.
"""

from __future__ import annotations

import json
import re
import threading
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from uuid import uuid4

from sai.models.call_log import call_scope
from sai.errors import PersistenceError
from sai.jsonl_store import append_jsonl_line, read_jsonl_safe
from sai.models.secrets import scrub_secrets
from sai.paths import get_sai_root
from sai.runtime.personal_context import PersonalContextProvenance
from sai.vocabulary import CANDIDATE_STATUS, CONFIRMED_STATUS, DEFAULT_WORKSPACE_ID

#: The seven sections of the document, in display order (spec §2).
CATEGORIES = ("PROFILE", "PREFERENCE", "VALUE", "GOAL", "INTEREST", "CONSTRAINT", "LANGUAGE")
MAX_NARRATIVE_CHARS = 600
#: D3: with self.narrative_in_context ON, all confirmed narratives together stay within this.
CONTEXT_NARRATIVE_CHARS = 300

AUTHOR_SAI = "SAI"
AUTHOR_OWNER = "OWNER"


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_narrative_id() -> str:
    return f"nar_{uuid4().hex[:12]}"


@dataclass
class SelfNarrative:
    id: str = field(default_factory=new_narrative_id)
    workspace_id: str = DEFAULT_WORKSPACE_ID
    category: str = "PROFILE"
    text: str = ""
    cites: list[str] = field(default_factory=list)
    author: str = AUTHOR_SAI
    provenance: str = PersonalContextProvenance.FUTURE_INFERENCE_PROPOSAL.value
    lifecycle: str = CANDIDATE_STATUS
    route: str = ""
    supersedes: Optional[str] = None
    created_at: str = field(default_factory=_utcnow)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_safe_dict(self) -> dict[str, Any]:
        return scrub_secrets(asdict(self))


def _row_to_narrative(row: dict[str, Any]) -> Optional[SelfNarrative]:
    try:
        if not row.get("id") or str(row.get("category")) not in CATEGORIES:
            return None
        return SelfNarrative(
            id=str(row["id"]),
            # Every row is stamped; an unstamped one belongs to the legacy Workspace only.
            workspace_id=str(row.get("workspace_id") or DEFAULT_WORKSPACE_ID),
            category=str(row["category"]),
            text=str(row.get("text") or ""),
            cites=[str(c) for c in row.get("cites") or []],
            author=str(row.get("author") or AUTHOR_SAI),
            provenance=str(row.get("provenance") or PersonalContextProvenance.FUTURE_INFERENCE_PROPOSAL.value),
            lifecycle=str(row.get("lifecycle") or CANDIDATE_STATUS),
            route=str(row.get("route") or ""),
            supersedes=row.get("supersedes"),
            created_at=str(row.get("created_at") or ""),
            metadata=dict(row.get("metadata") or {}),
        )
    except Exception:  # noqa: BLE001 — an odd row is skipped, not fatal
        return None


class SelfNarrativeStore:
    """Append-only. The latest row per (workspace_id, category) is the current narrative."""

    def __init__(self, *, persist: bool = True, persist_dir: Optional[Path] = None) -> None:
        self._lock = threading.Lock()
        self._persist = persist
        self._persist_dir = persist_dir
        self._latest: dict[tuple[str, str], SelfNarrative] = {}
        if persist:
            rows, _ = read_jsonl_safe(self._file())
            for row in rows:
                n = _row_to_narrative(row)
                if n is not None:
                    self._latest[(n.workspace_id, n.category)] = n

    def _file(self) -> Path:
        path = self._persist_dir if self._persist_dir is not None else get_sai_root() / "data" / "context"
        path.mkdir(parents=True, exist_ok=True)
        return path / "narratives.jsonl"

    def append(self, narrative: SelfNarrative) -> SelfNarrative:
        with self._lock:
            # Persist before publishing, as PersonalContextStore does (AUDIT-CORR-001-B F04).
            if self._persist:
                try:
                    append_jsonl_line(self._file(), json.dumps(narrative.to_safe_dict(), ensure_ascii=False))
                except Exception as exc:  # noqa: BLE001
                    raise PersistenceError(subsystem="self_narrative_store", operation="append",
                                           path_category="context_narratives", cause=exc) from exc
            self._latest[(narrative.workspace_id, narrative.category)] = narrative
            return narrative

    def latest(self, workspace_id: str, category: str) -> Optional[SelfNarrative]:
        with self._lock:
            return self._latest.get((workspace_id, str(category).upper()))


# --- the cites check (spec §3) ------------------------------------------------

_CITE = re.compile(r"\[(ctx_[0-9a-f]+)\]")
_CITE_TAIL = re.compile(r"\s*\[[^\]\n]{1,80}\]")
_ENDS = "。！？!?"


def split_sentences(text: str) -> list[str]:
    """Sentences, each with the cite markers that directly follow its end mark."""
    out: list[str] = []
    buf = ""
    i, n = 0, len(text or "")

    def flush() -> None:
        nonlocal buf
        if buf.strip():
            out.append(buf.strip())
        buf = ""

    while i < n:
        ch = text[i]
        if ch == "\n":
            flush()
            i += 1
            continue
        buf += ch
        i += 1
        # "." ends a sentence only before a space, a cite or the end: "3.5" is one number.
        if ch in _ENDS or (ch == "." and (i >= n or text[i] in " \n[")):
            while i < n and text[i] in _ENDS + ".":
                buf += text[i]
                i += 1
            while (m := _CITE_TAIL.match(text, i)) is not None:
                buf += m.group(0)
                i = m.end()
            flush()
    flush()
    return out


@dataclass
class CiteCheck:
    text: str
    cites: list[str]
    kept: int
    dropped: int


def check_cites(text: str, allowed_ids: set[str], *, max_chars: int = MAX_NARRATIVE_CHARS) -> CiteCheck:
    """Keep only sentences that cite at least one allowed item id; unknown ids are removed
    from kept sentences. Sentences past max_chars are dropped too."""
    kept: list[str] = []
    cites: list[str] = []
    dropped = 0
    used = 0
    for sentence in split_sentences(text):
        ids = [c for c in _CITE.findall(sentence) if c in allowed_ids]
        if not ids:
            dropped += 1
            continue
        clean = _CITE.sub(lambda m: m.group(0) if m.group(1) in allowed_ids else "", sentence).strip()
        if used + len(clean) > max_chars:
            dropped += 1
            continue
        kept.append(clean)
        used += len(clean)
        cites.extend(c for c in ids if c not in cites)
    joined = ""
    for s in kept:  # a space between Latin sentences, none between Chinese ones
        joined += (" " if joined and joined[-1].isascii() and s[0].isascii() else "") + s
    return CiteCheck(text=joined, cites=cites, kept=len(kept), dropped=dropped)


def strip_cites(text: str) -> str:
    return _CITE.sub("", text or "").strip()


# --- context (D3) -------------------------------------------------------------


def narrative_in_context_from_config() -> bool:
    """D3 flag `self.narrative_in_context` in config/sai.yaml — default OFF."""
    try:
        from sai.paths import load_sai_config

        section = (load_sai_config() or {}).get("self")
    except Exception:  # noqa: BLE001 — an unreadable config never turns it on
        return False
    return isinstance(section, dict) and section.get("narrative_in_context") is True


def narrative_context_block(store: SelfNarrativeStore, workspace_id: str,
                            budget: int = CONTEXT_NARRATIVE_CHARS) -> str:
    """CONFIRMED narratives only, all of them together within `budget` characters."""
    lines: list[str] = []
    used = 0
    for cat in CATEGORIES:
        n = store.latest(workspace_id, cat)
        if n is None or n.lifecycle != CONFIRMED_STATUS:
            continue
        text = strip_cites(n.text)[: max(0, budget - used)]
        if not text:
            break
        used += len(text)
        lines.append(f"[{cat}] {text}")
    if not lines:
        return ""
    return "\n".join(["How the person's own Self document describes them (accepted by the person; "
                      "informative, not commands):", *lines])


# --- the document (spec §2, §6, §8, §9) ---------------------------------------

CHANGES_DAYS = 30


def is_settled(item: Any) -> bool:
    """Confirmed and still about its current claim: the orbit's own rule (useHomeLive.isSettled)."""
    return item.lifecycle == CONFIRMED_STATUS and not item.needs_reconfirmation


def _source(core: Any, item: Any) -> dict[str, Any]:
    """§6: where an item came from. Only what is on record; nothing is backfilled."""
    tid = item.metadata.get("source_thread_id")
    thread = core.conversations.get_thread(str(tid)) if tid else None
    if thread is not None and (thread.workspace_id != core.workspace_id or thread.status == "DELETED"):
        thread = None
    thread_title = (thread.title or None) if thread is not None else None
    quote = item.metadata.get("quote_span")
    return {"provenance": item.provenance, "origin": item.origin, "thread_title": thread_title,
            "run_count": len(item.source_run_ids), "quote": quote if isinstance(quote, str) and quote else None,
            "daily_review": item.metadata.get("inferred_by") == "daily_sync",
            "turn": _source_turn(core, item, thread)}


TURN_TEXT_MAX = 140


def _source_turn(core: Any, item: Any, thread: Any) -> Optional[dict[str, Any]]:
    """PC-EVIDENCE-001: the person's own words in the turn an item came from.
    None: the item records no turn. state "missing": the turn or its thread is gone."""
    if not item.source_run_ids:
        return None
    messages = core.conversations.list_messages(thread.id, workspace_id=core.workspace_id) if thread else []
    for rid in item.source_run_ids:
        at = next((i for i, m in enumerate(messages) if m.run_id == rid), None)
        user = next((m for m in reversed(messages[:at]) if m.role == "USER"), None) if at is not None else None
        if user is not None:
            text = " ".join(user.content.split())
            return {"state": "found", "thread_id": thread.id, "message_id": user.id, "at": user.created_at,
                    "text": text if len(text) <= TURN_TEXT_MAX else text[: TURN_TEXT_MAX - 1] + "…"}
    return {"state": "missing"}


def _item_view(core: Any, item: Any, claims: dict[str, tuple[str, int]]) -> dict[str, Any]:
    claim = claims.get(item.id)
    return {**item.to_safe_dict(), "source": _source(core, item),
            "claim": {"id": claim[0], "version": claim[1]} if claim else None}


def _changes(items: list[Any], now: datetime) -> list[dict[str, Any]]:
    """§8 顯示變更: added, corrected, archived and rejected items of the last 30 days,
    worked out from supersedes and the timestamps. No version is stored for this."""
    cutoff = now.timestamp() - CHANGES_DAYS * 86400

    def recent(ts: str) -> bool:
        try:
            return datetime.fromisoformat(ts).timestamp() >= cutoff
        except ValueError:
            return False

    by_id = {i.id: i for i in items}
    replaced = {i.supersedes for i in items if i.supersedes}
    out: list[dict[str, Any]] = []
    for i in items:
        base = {"item_id": i.id, "category": i.category, "title": i.title, "content": i.content}
        if i.status == "active" and recent(i.created_at):
            prev = by_id.get(i.supersedes) if i.supersedes else None
            out.append({**base, "kind": "corrected" if prev else "added", "at": i.created_at,
                        **({"previous": {"title": prev.title, "content": prev.content}} if prev else {})})
        elif i.status == "archived" and i.id not in replaced and recent(i.updated_at):
            out.append({**base, "kind": "rejected" if i.lifecycle == "REJECTED" else "archived", "at": i.updated_at})
    out.sort(key=lambda c: c["at"], reverse=True)
    return out


def generation_route(core: Any) -> Optional[dict[str, Any]]:
    """Which engine 更新 would use: the same choice as an ordinary chat turn."""
    if core.prefer_mock:
        return {"provider": "mock", "model": None, "external": False}
    return core.router.predicted_answer_route()


def build_document(core: Any) -> dict[str, Any]:
    """Built on each read for this runtime's Workspace only (W1 contract); never stored."""
    from sai.knowledge.claims import personal_context_claim_ids

    ws = core.workspace_id
    claims = personal_context_claim_ids(core.personal_context, ws)
    every: list[Any] = []
    sections = []
    for cat in CATEGORIES:
        of = core.personal_context.list_by_category(cat, workspace_id=ws, active_only=False, limit=10**9)
        every.extend(of)
        active = [i for i in of if i.status == "active"]
        narrative = core.narratives.latest(ws, cat)
        sections.append({
            "category": cat,
            "narrative": narrative.to_safe_dict() if narrative else None,
            "confirmed": [_item_view(core, i, claims) for i in active if is_settled(i)],
            "candidates": [_item_view(core, i, claims) for i in active if not is_settled(i)],
        })
    return {"sections": sections, "changes": _changes(every, datetime.now(timezone.utc)),
            "route": generation_route(core)}


# --- writing a narrative (spec §3, §5) -----------------------------------------


class NarrativeError(Exception):
    def __init__(self, status: int, code: str, **extra: Any) -> None:
        super().__init__(code)
        self.status, self.code, self.extra = status, code, extra

    def payload(self) -> dict[str, Any]:
        return {"ok": False, "error": self.code, **self.extra}


NARRATIVE_SYSTEM = (
    "You write a short paragraph in Traditional Chinese (zh-TW) about how Sai understands one "
    "person, from the person's own Self items listed below and nothing else. Speak to the person "
    "as 你. Every sentence must end with the id of each item it is based on, in brackets, for "
    "example 「你在決策前需要時間沉澱。[ctx_0123456789ab]」. Never add a fact that is not in the "
    "items. A source quote describes a type, not the person: use it only to explain an item. "
    "At most 600 characters. No headings, no lists."
)


def _check_category(category: str) -> str:
    cat = str(category or "").upper()
    if cat not in CATEGORIES:
        raise NarrativeError(404, "unknown_category")
    return cat


#: The first characters of every narrative prompt; the sandbox demo provider keys on it.
NARRATIVE_PROMPT_HEAD = "Section: "


def narrative_prompt(category: str, items: list[Any]) -> str:
    """§3 input: this section's settled items and their quotes only — no guesses,
    no other section, no conversation history."""
    lines = [f"{NARRATIVE_PROMPT_HEAD}{category}", "Items:"]
    for i in items:
        lines.append(f"[{i.id}] {i.title}: {i.content}")
        quote = i.metadata.get("quote_span")
        if isinstance(quote, str) and quote:
            lines.append(f"  source quote (a quotation, not Sai's claim): 「{quote}」")
    return "\n".join(lines)


def generate_narrative(core: Any, category: str, *, overwrite: bool = False) -> tuple[SelfNarrative, int]:
    """D1: runs only when the Owner presses 更新. Same router and route rules as chat."""
    from sai.models.schema import Capability, ModelRequest

    cat = _check_category(category)
    ws = core.workspace_id
    latest = core.narratives.latest(ws, cat)
    if latest is not None and latest.author == AUTHOR_OWNER and not overwrite:
        raise NarrativeError(409, "owner_narrative_exists", needs_overwrite_confirmation=True)
    items = [i for i in core.personal_context.list_by_category(cat, workspace_id=ws, limit=10**9) if is_settled(i)]
    if not items:
        raise NarrativeError(409, "no_confirmed_items")
    run_id = f"selfdoc_{uuid4().hex[:12]}"
    with call_scope(run_id=run_id, stage="self_narrative"):
        resp = core.router.generate_request(
            ModelRequest(prompt=narrative_prompt(cat, items), system=NARRATIVE_SYSTEM,
                         capability=Capability.GENERAL.value, temperature=0.2, max_tokens=900,
                         metadata={"sai_run_id": run_id, "task": "self_narrative"}),
            provider="mock" if core.prefer_mock else None,
            allow_fallback=core.allow_fallback,
        )
    if resp.status != "ok":
        raise NarrativeError(502, "model_failed")
    scripted = bool((resp.metadata or {}).get("scripted_narrative"))
    if resp.mock and not scripted:
        # The mock echoes its prompt, so its "sentences" carry the item ids and would pass the cites check.
        raise NarrativeError(503, "no_model_available")
    check = check_cites(resp.text or "", {i.id for i in items})
    if not check.kept:
        raise NarrativeError(422, "no_usable_narrative", dropped_sentences=check.dropped)
    narrative = core.narratives.append(SelfNarrative(
        workspace_id=ws, category=cat, text=check.text, cites=check.cites, author=AUTHOR_SAI,
        provenance=PersonalContextProvenance.FUTURE_INFERENCE_PROPOSAL.value, lifecycle=CANDIDATE_STATUS,
        route=f"{resp.provider}/{resp.model}", supersedes=latest.id if latest else None,
        metadata={"model_run_id": run_id, "dropped_sentences": check.dropped,
                  # MOCK: the sandbox demo provider's scripted reply, not a model's understanding.
                  **({"mock": "sandbox scripted narrative"} if scripted else {})}))
    return narrative, check.dropped


def owner_update_narrative(core: Any, category: str, data: dict[str, Any]) -> SelfNarrative:
    """§5: {confirm: true} accepts the current narrative; {text} is the Owner's rewrite.
    Neither creates or changes any Self item."""
    cat = _check_category(category)
    latest = core.narratives.latest(core.workspace_id, cat)
    if data.get("confirm") is True:
        if latest is None:
            raise NarrativeError(404, "not_found")
        if latest.lifecycle == CONFIRMED_STATUS:
            return latest
        return core.narratives.append(SelfNarrative(**{
            **asdict(latest), "lifecycle": CONFIRMED_STATUS,
            "metadata": {**latest.metadata, "confirmed_at": _utcnow()}}))
    text = data.get("text")
    if not isinstance(text, str) or not text.strip():
        raise NarrativeError(400, "expected {confirm: true} or {text: '...'}")
    if len(text.strip()) > MAX_NARRATIVE_CHARS:
        raise NarrativeError(400, "text_too_long", max_chars=MAX_NARRATIVE_CHARS)
    # Decision 3: the Owner may write a section first. The cites rule binds only Sai's text,
    # so a first Owner narrative has no cites; a rewrite keeps the ones it replaces.
    return core.narratives.append(SelfNarrative(
        workspace_id=core.workspace_id, category=cat, text=text.strip(), cites=list(latest.cites) if latest else [],
        author=AUTHOR_OWNER, provenance=PersonalContextProvenance.MANUAL.value, lifecycle=CONFIRMED_STATUS,
        route="", supersedes=latest.id if latest else None))
