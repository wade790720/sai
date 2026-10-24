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


# --- the document (spec §2, §6, §8, §9) ---------------------------------------

CHANGES_DAYS = 30


def is_settled(item: Any) -> bool:
    """Confirmed and still about its current claim: the orbit's own rule (useHomeLive.isSettled)."""
    return item.lifecycle == CONFIRMED_STATUS and not item.needs_reconfirmation


def _source(core: Any, item: Any) -> dict[str, Any]:
    """§6: where an item came from. Only what is on record; nothing is backfilled."""
    thread_title = None
    tid = item.metadata.get("source_thread_id")
    thread = core.conversations.get_thread(str(tid)) if tid else None
    if thread is not None and thread.workspace_id == core.workspace_id and thread.status != "DELETED":
        thread_title = thread.title or None
    quote = item.metadata.get("quote_span")
    return {"provenance": item.provenance, "origin": item.origin, "thread_title": thread_title,
            "run_count": len(item.source_run_ids), "quote": quote if isinstance(quote, str) and quote else None}


def _item_view(core: Any, item: Any) -> dict[str, Any]:
    return {**item.to_safe_dict(), "source": _source(core, item)}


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
    ws = core.workspace_id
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
            "confirmed": [_item_view(core, i) for i in active if is_settled(i)],
            "candidates": [_item_view(core, i) for i in active if not is_settled(i)],
        })
    return {"sections": sections, "changes": _changes(every, datetime.now(timezone.utc)),
            "route": generation_route(core)}
