"""The person's highlights — SAI-V4-PRODUCTION-M2 (ADR-064, SPEC `excerpt`).

An Excerpt records that the person marked a passage as important, with their
own note and intent. It is an act of attention, not a claim about the world:
not a KnowledgeBundle object, not a Candidate, never Evidence and never growth
source material. A SAI_REPLY quote is model text the person found useful, so
it can never support anything.

Storage: data/highlights/excerpts.jsonl, append-only, last row per id wins.
An edit or delete is a new row with revision + 1; delete is a tombstone.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import threading
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from uuid import uuid4

from sai.cognition.candidates import RevisionConflict
from sai.errors import PersistenceError
from sai.jsonl_store import append_jsonl_line, read_jsonl_safe
from sai.paths import get_sai_root
from sai.runtime.lexical_bridge import scoring_tokens

MAX_QUOTE_CHARS = 500
MAX_NOTE_CHARS = 2000
INTENTS = frozenset({"INSIGHT", "DISAGREE", "QUESTION", "APPLY"})
FILING_ORIGINS = frozenset({"USER", "SAI_ACCEPTED"})
QUOTE_ORIGIN_BY_ROLE = {"USER": "USER_TEXT", "ASSISTANT": "SAI_REPLY"}
MAX_RECALL = 4
MIN_SHARED_TOKENS = 2
MAX_SUGGESTED_LINKS = 3
ACTIVE = "ACTIVE"
DELETED = "DELETED"
_UNSET: Any = object()


class ExcerptError(ValueError):
    """A refused Excerpt operation; `status` is the HTTP answer."""

    def __init__(self, code: str, status: int = 400) -> None:
        super().__init__(code)
        self.code = code
        self.status = status


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def collapse(text: str) -> str:
    return " ".join(str(text or "").split())


# Neither part may cross a "[": each match attempt then stops at the next one, so a long
# run of "[" or "[a](" is linear, not quadratic.
_LINK_RE = re.compile(r"!?\[([^\[\]]*)\]\([^)\[]*\)")
_BR_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)
# Every form a chip can take: the display [5], the model's [S5], full-width 【5】 / ［S5］.
_CITE_RE = re.compile(r"[\[【［]S?\d{1,3}[\]】］]", re.IGNORECASE)
# Line-start containers the rendered text does not show: blockquote ">", heading "#",
# list markers ("-", "*", "+", "•", "1.", "1)"), nested in any order. Applied to the
# quote too: a selection breaks lines at the same block boundaries, so a heading
# "6. Title" loses its "6." on both sides.
_LINE_PREFIX_RE = re.compile(r"^[ \t]*(?:(?:>|#{1,6}|[-*+•]|\d{1,9}[.)])[ \t]+)*", re.MULTILINE)
_MARKERS_RE = re.compile(r"[*_~`#>|\\]")
_WS_RE = re.compile(r"\s+")


def match_text(text: str) -> str:
    """What a quote is checked against. Rendered text has no markdown markers, no
    link syntax and no citation chips, so neither side keeps them; whitespace is
    dropped because a selection and the source break lines in different places."""
    out = _LINE_PREFIX_RE.sub("", _BR_RE.sub(" ", str(text or "")))
    out = _MARKERS_RE.sub("", _CITE_RE.sub("", _LINK_RE.sub(r"\1", out)))
    return _WS_RE.sub("", out)


def quote_hash(quote: str) -> str:
    return hashlib.sha256(collapse(quote).encode("utf-8")).hexdigest()


def quote_in_message(quote: str, content: str) -> bool:
    needle = match_text(quote)
    return bool(needle) and needle in match_text(content)


def clean_quote(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ExcerptError("quote_required")
    out = value.strip()
    if len(out) > MAX_QUOTE_CHARS:
        raise ExcerptError("quote_too_long")
    return out


def clean_note(value: Any) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ExcerptError("note_must_be_text")
    out = value.strip()
    if len(out) > MAX_NOTE_CHARS:
        raise ExcerptError("note_too_long")
    return out


def clean_intent(value: Any) -> str:
    if value not in INTENTS:
        raise ExcerptError("invalid_intent")
    return value


def _int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


ANCHOR_ORIGIN = {"video": "TRANSCRIPT", "web": "WEB_PAGE"}
_SOURCE_REF = re.compile(r"youtube:[A-Za-z0-9_-]{11}")
MAX_CONTEXT_CHARS = 64
MAX_TITLE_CHARS = 200


def _num(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _short(value: Any, limit: int, code: str) -> str:
    if value is None:
        return ""
    if not isinstance(value, str) or len(value) > limit:
        raise ExcerptError(code)
    return value


def clean_anchor(value: Any, quote: str, kinds: tuple[str, ...] = ("chat",)) -> dict[str, Any]:
    """Only the kinds this route accepts; quote_hash is always recomputed here."""
    if not isinstance(value, dict):
        raise ExcerptError("anchor_required")
    kind = value.get("kind")
    if kind not in kinds:
        raise ExcerptError("anchor_kind_not_supported")
    if kind == "video":
        t_start, t_end = value.get("t_start"), value.get("t_end")
        if not (isinstance(value.get("source_ref"), str) and _SOURCE_REF.fullmatch(value["source_ref"])):
            raise ExcerptError("invalid_source_ref")
        if not (_num(t_start) and t_start >= 0) or not (t_end is None or (_num(t_end) and t_end >= t_start)):
            raise ExcerptError("invalid_anchor_time")
        out = {"kind": "video", "source_ref": value["source_ref"], "t_start": t_start}
        if t_end is not None:
            out["t_end"] = t_end
        return {**out, "quote_hash": quote_hash(quote)}
    if kind == "web":
        from urllib.parse import urlsplit

        from sai.runtime.read_now import redact_url

        url = value.get("url")
        try:
            parts = urlsplit(url) if isinstance(url, str) and len(url) <= 4096 else None
            # .port raises on a bad port ("http://a:99999/", "http://a:b/"); redact_url reads it too.
            if parts is not None:
                parts.port  # noqa: B018
            redacted = redact_url(url) if parts is not None else ""
        except ValueError:
            parts = None
        if parts is None or parts.scheme not in ("http", "https") or not parts.hostname:
            raise ExcerptError("invalid_url")
        exact = value.get("exact")
        if not isinstance(exact, str) or collapse(exact) != collapse(quote):
            raise ExcerptError("exact_must_equal_quote")
        return {"kind": "web", "url": redacted, "exact": exact.strip(),
                "prefix": _short(value.get("prefix"), MAX_CONTEXT_CHARS, "prefix_too_long"),
                "suffix": _short(value.get("suffix"), MAX_CONTEXT_CHARS, "suffix_too_long"),
                "title": _short(value.get("title"), MAX_TITLE_CHARS, "title_too_long").strip(),
                "quote_hash": quote_hash(quote)}
    thread_id, message_id = value.get("thread_id"), value.get("message_id")
    if not (isinstance(thread_id, str) and thread_id.startswith("thr_")):
        raise ExcerptError("invalid_thread_id")
    if not (isinstance(message_id, str) and message_id.startswith("msg_")):
        raise ExcerptError("invalid_message_id")
    start, end = value.get("start"), value.get("end")
    if not (_int(start) and _int(end) and 0 <= start < end):
        raise ExcerptError("invalid_anchor_range")
    return {"kind": "chat", "thread_id": thread_id, "message_id": message_id,
            "start": start, "end": end, "quote_hash": quote_hash(quote)}


def quote_in_transcript(quote: str, anchor: dict[str, Any], transcript: Optional[dict[str, Any]]) -> bool:
    """The quote occurs (collapsed) in the transcript lines near t_start:
    from 30 s before t_start to 60 s after t_end (or t_start)."""
    if not transcript:
        return False
    low, high = anchor["t_start"] - 30, anchor.get("t_end", anchor["t_start"]) + 60
    text = collapse(" ".join(ln["text"] for ln in transcript.get("lines", []) if low <= ln["t"] <= high))
    needle = collapse(quote)
    return bool(needle) and needle in text


def source_fields(e: "Excerpt") -> dict[str, Any]:
    """Where an Excerpt points, for citations and excerpts_used."""
    a = e.anchor
    out: dict[str, Any] = {"thread_id": a.get("thread_id"), "message_id": a.get("message_id")}
    if a.get("kind") == "video":
        out.update(video_id=str(a.get("source_ref", "")).removeprefix("youtube:"), t_start=a.get("t_start"))
    elif a.get("kind") == "web":
        out.update(url=a.get("url"))
    return out


def overlap(a: str, b: str) -> int:
    return len(scoring_tokens(a) & scoring_tokens(b))


@dataclass(frozen=True)
class Excerpt:
    id: str
    workspace_id: str
    quote: str
    note: str
    intent: str
    anchor: dict[str, Any]
    quote_origin: str
    source_state: str = "AVAILABLE"
    filing: dict[str, Any] = field(default_factory=lambda: {"concept_ref": None, "status": None, "origin": None})
    links: list[dict[str, Any]] = field(default_factory=list)
    created_at: str = field(default_factory=_utcnow)
    updated_at: str = field(default_factory=_utcnow)
    revision: int = 1
    status: str = ACTIVE
    created_by: str = "user"
    actor_basis: str = "ALLOWED_ORIGIN_LOCAL_SEAM"
    confirmation_status: str = "CONFIRMED"
    confirmation_means: str = "USER_AUTHORED"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def filing_for(concept_ref: Optional[str], origin: str = "USER") -> dict[str, Any]:
    if concept_ref is None:
        return {"concept_ref": None, "status": None, "origin": None}
    return {"concept_ref": concept_ref, "status": "CONFIRMED", "origin": origin}


def _row_to_excerpt(row: dict[str, Any]) -> Optional[Excerpt]:
    try:
        exc = Excerpt(**{k: row[k] for k in Excerpt.__dataclass_fields__ if k in row})
        if not (exc.id.startswith("exc_") and exc.workspace_id and _int(exc.revision)):
            return None
        # list() and recall() read these on every turn: a wrong shape is skipped, not fatal later.
        if not (isinstance(exc.anchor, dict) and isinstance(exc.filing, dict) and isinstance(exc.links, list)
                and isinstance(exc.quote, str) and isinstance(exc.note, str)):
            return None
        return exc
    except Exception:  # noqa: BLE001 — a bad row is skipped and counted, never fatal
        return None


class ExcerptStore:
    """Append-only, workspace-scoped store of the person's highlights."""

    def __init__(self, *, persist: bool = True, persist_dir: Optional[Path] = None) -> None:
        self._lock = threading.Lock()
        self._persist = persist
        self._dir = Path(persist_dir) if persist_dir else get_sai_root() / "data" / "highlights"
        self._current: dict[str, Excerpt] = {}
        self._load_stats = {"total_lines": 0, "valid_lines": 0, "skipped_lines": 0}
        if persist:
            self._load_existing()

    def file_path(self) -> Path:
        return self._dir / "excerpts.jsonl"

    def _load_existing(self) -> None:
        rows, stats = read_jsonl_safe(self.file_path())
        skipped, valid = stats["skipped_lines"], 0
        with self._lock:
            self._current.clear()
            for row in rows:
                exc = _row_to_excerpt(row)
                if exc is None:
                    skipped += 1
                    continue
                valid += 1
                self._current[exc.id] = exc
            self._load_stats = {"total_lines": stats["total_lines"], "valid_lines": valid,
                                "skipped_lines": skipped}

    def _append_locked(self, exc: Excerpt) -> Excerpt:
        if self._persist:
            try:
                self._dir.mkdir(parents=True, exist_ok=True)
                append_jsonl_line(self.file_path(), json.dumps(exc.to_dict(), ensure_ascii=False))
            except Exception as err:  # noqa: BLE001
                raise PersistenceError(subsystem="excerpt_store", operation="append",
                                       path_category="highlights", cause=err) from err
        self._current[exc.id] = exc
        return exc

    # -- reading -------------------------------------------------------------

    def get(self, excerpt_id: str) -> Optional[Excerpt]:
        """Any status (the caller checks workspace + ACTIVE)."""
        return self._current.get(excerpt_id)

    def get_active(self, excerpt_id: str, workspace_id: str) -> Optional[Excerpt]:
        exc = self._current.get(excerpt_id)
        return exc if exc is not None and exc.workspace_id == workspace_id and exc.status == ACTIVE else None

    def list(self, *, workspace_id: str, thread_id: Optional[str] = None, concept_ref: Optional[str] = None,
             limit: int = 100) -> list[Excerpt]:
        with self._lock:
            rows = [e for e in self._current.values() if e.workspace_id == workspace_id and e.status == ACTIVE]
        if thread_id:
            rows = [e for e in rows if e.anchor.get("thread_id") == thread_id]
        if concept_ref:
            rows = [e for e in rows if e.filing.get("concept_ref") == concept_ref]
        rows.sort(key=lambda e: e.created_at, reverse=True)
        return rows[: max(0, limit)]

    def recall(self, request_text: str, *, workspace_id: str, labels: Optional[dict[str, str]] = None,
               limit: int = MAX_RECALL) -> list[Excerpt]:
        """ACTIVE Excerpts whose quote, note or filed concept label share at
        least two scoring tokens with the request; best overlap first."""
        query = scoring_tokens(request_text or "")
        if not query:
            return []
        labels = labels or {}
        scored = []
        for e in self.list(workspace_id=workspace_id, limit=10_000):
            score = recall_score(query, e, labels)
            if score >= MIN_SHARED_TOKENS:
                scored.append((score, e.updated_at, e))
        scored.sort(key=lambda t: (t[0], t[1]), reverse=True)
        return [e for _, _, e in scored[:limit]]

    def stats(self) -> dict[str, Any]:
        with self._lock:
            active = sum(1 for e in self._current.values() if e.status == ACTIVE)
        return {"persistent": self._persist, "active": active, **self._load_stats,
                "degraded": bool(self._load_stats["skipped_lines"])}

    # -- writing -------------------------------------------------------------

    def create(self, *, workspace_id: str, quote: str, note: str, intent: str, anchor: dict[str, Any],
               quote_origin: str, filing: dict[str, Any], link_ids: list[str],
               actor_basis: str = "ALLOWED_ORIGIN_LOCAL_SEAM") -> Excerpt:
        """Inputs already validated and server-derived by the caller."""
        with self._lock:
            links = []
            for lid in link_ids:
                if self.get_active(lid, workspace_id) is None:
                    raise ExcerptError("link_not_found")
                if lid not in {lk["excerpt_id"] for lk in links}:
                    links.append({"excerpt_id": lid, "status": "CANDIDATE"})
            exc = Excerpt(id=f"exc_{uuid4().hex[:12]}", workspace_id=workspace_id, quote=quote, note=note,
                          intent=intent, anchor=anchor, quote_origin=quote_origin, filing=filing, links=links,
                          actor_basis=actor_basis)
            return self._append_locked(exc)

    def _bump_locked(self, excerpt_id: str, workspace_id: str, expected_revision: Any, **changes: Any) -> Excerpt:
        current = self.get_active(excerpt_id, workspace_id)
        if current is None:
            raise ExcerptError("not_found", 404)
        if not _int(expected_revision):
            raise ExcerptError("expected_revision_required")
        if expected_revision != current.revision:
            raise RevisionConflict(excerpt_id, current.revision)
        return self._append_locked(replace(current, revision=current.revision + 1, updated_at=_utcnow(), **changes))

    def update(self, excerpt_id: str, *, workspace_id: str, expected_revision: Any, note: Any = _UNSET,
               intent: Any = _UNSET, filing: Any = _UNSET, remove_link: Any = _UNSET) -> Excerpt:
        """`filing` is a ready filing dict (filing_for); the caller resolves the concept."""
        changes: dict[str, Any] = {}
        if note is not _UNSET:
            changes["note"] = clean_note(note)
        if intent is not _UNSET:
            changes["intent"] = clean_intent(intent)
        if filing is not _UNSET:
            changes["filing"] = filing
        with self._lock:
            if remove_link is not _UNSET:
                current = self.get_active(excerpt_id, workspace_id)
                links = [dict(lk) for lk in (current.links if current else [])]
                hit = [lk for lk in links if lk["excerpt_id"] == remove_link]
                if current is not None and not hit:
                    raise ExcerptError("link_not_found")
                for lk in hit:
                    lk["status"] = "REJECTED"
                changes["links"] = links
            if not changes:
                raise ExcerptError("nothing_to_update")
            return self._bump_locked(excerpt_id, workspace_id, expected_revision, **changes)

    def delete(self, excerpt_id: str, *, workspace_id: str, expected_revision: Any) -> Excerpt:
        with self._lock:
            return self._bump_locked(excerpt_id, workspace_id, expected_revision, status=DELETED)

    def mark_source_deleted(self, thread_id: str, *, workspace_id: str) -> list[Excerpt]:
        with self._lock:
            hit = [e for e in self._current.values()
                   if e.workspace_id == workspace_id and e.status == ACTIVE
                   and e.anchor.get("thread_id") == thread_id and e.source_state != "SOURCE_DELETED"]
            return [self._append_locked(replace(e, source_state="SOURCE_DELETED", revision=e.revision + 1,
                                                updated_at=_utcnow())) for e in hit]


# -- prompt + citations (ContextAssembler) -----------------------------------

EXCERPT_LABEL = "你的重點"


def recall_score(query: set[str], e: Excerpt, labels: dict[str, str]) -> int:
    """Shared scoring tokens between a request and a highlight's quote, note and filed label."""
    body = f"{e.quote} {e.note} {labels.get(str(e.filing.get('concept_ref')), '')}"
    return len(query & scoring_tokens(body))


def catalog_entries(items: list[Excerpt], *, start: int, labels: dict[str, str]) -> list[dict[str, Any]]:
    """Citation catalog rows in the shared [S#] numbering. The note is the
    person's own words (USER_SUPPLIED); nothing here is a source of facts."""
    out = []
    for n, e in enumerate(items, start=start):
        label = labels.get(str(e.filing.get("concept_ref"))) if e.filing.get("concept_ref") else None
        ref = f"excerpt:{e.id}"
        out.append({
            "cite_id": f"S{n}", "display_id": str(n), "id": str(n),
            "scope_id": None, "bundle_id": None, "object_id": None,
            "source_ref": ref, "source_id": ref, "source_type": "EXCERPT",
            "title": f"{EXCERPT_LABEL}：{label}" if label else EXCERPT_LABEL,
            "snippet": e.quote, "note": e.note, "intent": e.intent, "url": None, "provider": None,
            "source_kind": "excerpt", "authority": "USER_SUPPLIED", "verification_state": "NOT_APPLICABLE",
            "independence_key": ref, "source_label": EXCERPT_LABEL,
            "excerpt": True, "excerpt_id": e.id, "quote_origin": e.quote_origin, **source_fields(e),
        })
    return out


_WHAT = {
    "SAI_REPLY": "your saved note on an earlier Sai answer",
    "TRANSCRIPT": "a line they highlighted in a video transcript (unofficial captions, their capture)",
    "WEB_PAGE": "a passage they highlighted on a web page (their capture, not verified)",
}


def format_block(items: list[Excerpt], entries: list[dict[str, Any]], labels: dict[str, str]) -> str:
    if not items:
        return ""
    lines = [
        "The person's highlights (passages THEY marked as important in earlier conversations, with "
        "their own note and intent). These are the person's marks and opinions, not sources of facts and "
        "not evidence: use them to remember what matters to them. You may cite one with its [S#] id only "
        "when you refer to what they highlighted or noted. A highlight of an earlier Sai answer is the "
        "person's saved note on that answer — never present it as a source or as verified:"
    ]
    for e, entry in zip(items, entries):
        what = _WHAT.get(e.quote_origin, "the person's own words they highlighted")
        # One line per highlight: a newline in the person's text must not open a new prompt block.
        line = f"[{entry['cite_id']}] ({what}; intent={e.intent}) \"{collapse(e.quote)}\""
        if e.note:
            line += f" — their note: {collapse(e.note)}"
        label = labels.get(str(e.filing.get("concept_ref")))
        if label:
            line += f" (filed under: {label})"
        lines.append(line)
    return "\n".join(lines)
