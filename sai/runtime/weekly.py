"""Weekly review: one local week of what really changed, answered and was observed.

The numbers come only from the change log (sai/changes.py); no model is involved. The summary is a model's text in which every
sentence cites at least one piece of evidence of that week; a sentence without a valid cite is
dropped before anything is stored. A week is Monday to Sunday of the person's local calendar
(`offset_minutes` = local minus UTC).

Summaries live in data/reviews/weekly.jsonl, append-only, newest row per (tenant, week) wins.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from sai.changes import (
    CONCEPT_REJECTED,
    DOMAIN_REJECTED,
    PERSONAL_CONTEXT_CHANGED,
    SOURCE_PLACED,
    ChangeLogStore,
    count_kinds,
)
from sai.cognition.candidates import CandidateKind
from sai.cognition.universe import UniverseRef
from sai.jsonl_store import append_jsonl_line, read_jsonl_safe
from sai.knowledge.personal_only import PersonalOnly, personal_only
from sai.knowledge.primary_region import region_one_tap_rejectable
from sai.knowledge.requests_in_use import changes_in_use
from sai.models.call_log import call_scope
from sai.models.secrets import scrub_secrets
from sai.paths import get_data_dir
from sai.runtime.fence import FENCE_RULE, fence
from sai.runtime.local_dates import LocalDateError, local_date, parse_date
from sai.runtime.self_document import split_sentences
from sai.runtime.sync_call import call_within
from sai.runtime.zh_tw_style import ZH_TW_PROSE_STYLE
from sai.vocabulary import CANDIDATE_STATUS, REJECTED_STATUS

_log = logging.getLogger(__name__)

SCHEMA_VERSION = 1
MAX_EVIDENCE = 40
MAX_SUMMARY_CHARS = 600
_CITE = re.compile(r"\[(E\d+)\]")
_LOCK = threading.Lock()
_DIGITS = re.compile(r"\d+")

SYSTEM = (
    (
        "You write a short weekly review for one person, in Traditional Chinese (Taiwan), plain and short. "
        "Use only the numbered evidence. Write counts as digits, never as Chinese numerals. Write 2 to 5 sentences. End every sentence with its evidence ids "
        "in square brackets, like [E1][E4]. Never state a fact that is not in the evidence. No advice, no praise."
    )
    + f" {FENCE_RULE}\n"
    + ZH_TW_PROSE_STYLE
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def monday_of(week: str | None, offset_minutes: int) -> date:
    """The Monday of the local week that holds `week` (YYYY-MM-DD); default is the current local week."""
    if week:
        day = parse_date(week)
    else:
        day = (_now() + timedelta(minutes=offset_minutes)).date()
    monday = day - timedelta(days=day.weekday())
    try:
        monday + timedelta(days=6)
    except OverflowError:
        raise LocalDateError("invalid_date") from None
    return monday


class WeeklyStore:
    def __init__(self, path: Path | None = None) -> None:
        self._path = path

    @property
    def path(self) -> Path:
        return self._path if self._path is not None else get_data_dir() / "reviews" / "weekly.jsonl"

    def latest(self, tenant_id: str, week: str) -> dict[str, Any] | None:
        rows, _ = read_jsonl_safe(self.path)
        mine = [r for r in rows if r.get("tenant_id") == tenant_id and r.get("week") == week
                and isinstance(r.get("sentences"), list)]
        return mine[-1] if mine else None

    def append(self, row: dict[str, Any]) -> dict[str, Any]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        append_jsonl_line(self.path, json.dumps(scrub_secrets(row), ensure_ascii=False))
        return row


def _evidence(
    core: Any, monday: date, offset_minutes: int, personal: PersonalOnly
) -> tuple[dict[str, Any], list[dict[str, Any]], set[str]]:
    """Numbers, evidence, and the ids of the changes whose words are not shown any more."""
    sunday = monday + timedelta(days=6)
    first, last = monday.isoformat(), sunday.isoformat()
    ws = core.workspace_id
    try:
        log = ChangeLogStore().query(since=first, until=last, tenant_id=ws, offset_minutes=offset_minutes)
    except (ValueError, OverflowError):
        raise LocalDateError("invalid_date") from None
    later = ChangeLogStore().query(since=first, tenant_id=ws, offset_minutes=offset_minutes)["changes"]
    rejected = {c.get("subject_id") for c in later if c["kind"] in (CONCEPT_REJECTED, DOMAIN_REJECTED)}
    evidence: list[dict[str, Any]] = []
    changes = personal.changes(log["changes"])
    unsaid = {str(r.get("id")) for r in log["changes"]} - {str(r.get("id")) for r in changes if not r.get("personal")}
    for row in changes:
        if row["kind"] == PERSONAL_CONTEXT_CHANGED:
            text = "改過個人脈絡"
        elif row.get("subject_id") in rejected:
            text = "退回了一項提案"
        else:
            text = str(row.get("summary") or row["kind"])
        given = row.get("refs")
        refs = given if isinstance(given, list) else []
        evidence.append(
            {
                "id": str(row.get("id")),
                "kind": "change",
                "at": str(row["at"]),
                "text": text,
                "change_kind": str(row["kind"]),
                "subject_kind": str(row.get("subject_kind") or ""),
                "subject_id": str(row.get("subject_id") or ""),
                "refs": [str(r) for r in refs],
                **({"personal": True} if row.get("personal") else {}),
            }
        )
    numbers = {"changes": len(changes), "changes_by_kind": count_kinds(changes), "empty": not changes}
    return numbers, evidence, unsaid


def _in_week(stamp: str, first: str, last: str, offset_minutes: int) -> bool:
    day = local_date(stamp, offset_minutes)
    return day is not None and first <= day.isoformat() <= last


def _learned(core: Any, monday: date, offset_minutes: int, personal: PersonalOnly) -> list[dict[str, Any]]:
    """Candidate concepts, links and regions Sai grew in this local week, still undecided."""
    sunday = monday + timedelta(days=6)
    first, last = monday.isoformat(), sunday.isoformat()
    ws = core.workspace_id
    owner = UniverseRef.for_workspace(ws)
    rows: list[dict[str, Any]] = []
    titles: dict[str, str] = {}
    concepts = core.growth.candidates.list(owner=owner, kind=CandidateKind.CONCEPT, limit=100_000)
    for concept in personal.candidates(concepts):
        titles[concept.id] = concept.title
        payload_id = str((concept.payload or {}).get("id") or "")
        if payload_id:
            titles[payload_id] = concept.title
    knowledge = getattr(core, "knowledge", None) or getattr(core.growth, "knowledge", None)
    if knowledge is not None:
        for bundle in knowledge.list_bundles(scope_id=ws):
            for item in bundle.concepts:
                titles.setdefault(item.id, item.canonical_name)
    for c in personal.candidates(core.growth.candidates.list(owner=owner, status=CANDIDATE_STATUS, limit=100_000)):
        if c.kind not in (CandidateKind.CONCEPT, CandidateKind.RELATION):
            continue
        if (c.metadata or {}).get("merged_into"):
            continue
        if not _in_week(c.created_at, first, last, offset_minutes):
            continue
        title = c.title
        if c.kind is CandidateKind.RELATION:
            pay = c.payload or {}
            left = titles.get(str(pay.get("source_ref") or ""), str(pay.get("source_ref") or ""))
            right = titles.get(str(pay.get("target_ref") or ""), str(pay.get("target_ref") or ""))
            title = f"{left} → {right}" if left or right else title
        rows.append(
            {
                "id": c.id,
                "kind": "concept" if c.kind is CandidateKind.CONCEPT else "link",
                "title": title,
                "revision": int((c.metadata or {}).get("revision") or 0),
                "rejectable": True,
            }
        )
    live = [p for p in core.domain_placements.list_all(workspace_id=ws, limit=10**7) if p.lifecycle != REJECTED_STATUS]
    for d in core.domain_candidates.list_active(workspace_id=ws, limit=10_000):
        if d.lifecycle != CANDIDATE_STATUS:
            continue
        if not _in_week(d.created_at, first, last, offset_minutes):
            continue
        rows.append(
            {
                "id": d.id,
                "kind": "region",
                "title": " ".join(str(d.display_name or d.label or "").split()) or d.id,
                "revision": 0,
                "rejectable": region_one_tap_rejectable(d, live),
            }
        )
    return rows


def _placed(core: Any, monday: date, offset_minutes: int) -> list[dict[str, Any]]:
    """Sources Sai placed from 未歸屬 into an existing region in this local week and still there (the person did not
    move them elsewhere). 移出 detaches."""
    sunday = monday + timedelta(days=6)
    ws = core.workspace_id
    rows = ChangeLogStore().query(
        since=monday.isoformat(),
        until=sunday.isoformat(),
        tenant_id=ws,
        kind=SOURCE_PLACED,
        offset_minutes=offset_minutes,
    )["changes"]
    library = core.library
    index = library.region_index()
    names = index.names
    out: list[dict[str, Any]] = []
    for row in rows:
        refs = row.get("refs") if isinstance(row.get("refs"), list) else []
        placement = core.domain_placements.get(str(refs[0])) if refs else None
        if placement is None or placement.lifecycle == REJECTED_STATUS or placement.domain_ref not in names:
            continue
        sid = str(row.get("subject_id") or "")
        if not library._visible(sid) or index.primary.get(sid) != placement.domain_ref:
            continue
        out.append(
            {
                "source_id": sid,
                "title": library.display_title(sid),
                "region_id": placement.domain_ref,
                "region_name": names[placement.domain_ref],
                "placement_id": placement.id,
            }
        )
    return out


def _digest(evidence: list[dict[str, Any]]) -> str:
    return hashlib.sha1("\n".join(f"{e['id']}\t{e['text']}" for e in evidence).encode()).hexdigest()[:16]


def latest_ended_week(core: Any, offset_minutes: int, personal: PersonalOnly) -> str | None:
    """Monday of the newest finished local week that holds a record, or None. One pass over the change log.

    A week is empty exactly when `numbers.empty` is true, so the dates of changes decide it.
    """
    this_monday = monday_of(None, offset_minutes)
    ws = core.workspace_id
    days: list[date] = []
    changes = ChangeLogStore().query(until=(this_monday - timedelta(days=1)).isoformat(), tenant_id=ws,
                                     offset_minutes=offset_minutes)["changes"]
    days += [d for d in (local_date(str(c["at"]), offset_minutes) for c in personal.changes(changes)) if d]
    ended = [d for d in days if d < this_monday]
    return monday_of(max(ended).isoformat(), 0).isoformat() if ended else None


def weekly_view(
    core: Any, week: str | None, offset_minutes: int = 0, *, store: WeeklyStore | None = None
) -> dict[str, Any]:
    """Numbers, evidence and the stored summary of one week. Never calls a model."""
    monday = monday_of(week, offset_minutes)
    personal = personal_only(core.library)
    numbers, evidence, unsaid = _evidence(core, monday, offset_minutes, personal)
    learned = _learned(core, monday, offset_minutes, personal)
    placed = _placed(core, monday, offset_minutes)
    new_regions = core.library_reorg.new_region_groups()
    if learned or placed or new_regions:
        numbers = {**numbers, "empty": False}
    saved = (store or WeeklyStore()).latest(core.workspace_id, monday.isoformat())
    summary = None
    sentences = [s for s in saved["sentences"] if unsaid.isdisjoint(s["cites"])] if saved is not None else []
    if saved is not None and sentences:
        summary = {
            "sentences": sentences,
            "at": saved.get("at"),
            "route": saved.get("route"),
            "stale": saved.get("digest") != _digest(evidence),
        }
    cited = {c for s in sentences for c in s["cites"]}
    shown = {e["id"] for e in evidence[-MAX_EVIDENCE:]} | cited
    return {
        "week": {"start": monday.isoformat(), "end": (monday + timedelta(days=6)).isoformat()},
        "numbers": numbers,
        "summary": summary,
        "latest_ended_week": latest_ended_week(core, offset_minutes, personal),
        "evidence": [e for e in evidence if e["id"] in shown],
        "learned": learned,
        "placed": placed,
        "new_regions": new_regions,
    }


def _flat(value: Any):
    if isinstance(value, dict):
        for v in value.values():
            yield from _flat(v)
    elif isinstance(value, int) and not isinstance(value, bool):
        yield value


def _prompt(keyed: list[tuple[str, dict[str, str]]]) -> str:
    return "Evidence of the week:\n" + "\n".join(f"[{k}]\n{fence(k, e['text'])}" for k, e in keyed)


def write_summary(
    core: Any, week: str | None, offset_minutes: int = 0, *, store: WeeklyStore | None = None
) -> dict[str, Any]:
    """Run only when the person asks. One model call per set of evidence: the same set returns the stored summary."""
    with _LOCK:
        return _write_summary(core, week, offset_minutes, store or WeeklyStore())


def _write_summary(core: Any, week: str | None, offset_minutes: int, store: WeeklyStore) -> dict[str, Any]:
    from sai.models.schema import Capability, ModelRequest

    monday = monday_of(week, offset_minutes)
    numbers, evidence, _unsaid = _evidence(core, monday, offset_minutes, personal_only(core.library))
    if numbers["empty"] or not evidence:
        raise LocalDateError("week_empty", 409)
    saved = store.latest(core.workspace_id, monday.isoformat())
    if saved is not None and saved.get("digest") == _digest(evidence):
        return weekly_view(core, week, offset_minutes, store=store)
    readable = changes_in_use(core.library, evidence)
    if not readable:
        raise LocalDateError("week_empty", 409)
    keyed = [(f"E{n}", e) for n, e in enumerate(readable[-MAX_EVIDENCE:], 1)]
    run_id = f"weekly_{uuid4().hex[:12]}"
    try:
        with call_scope(run_id=run_id, stage="weekly_review"):
            resp = call_within(
                lambda deadline_s: core.router.generate_request(
                    ModelRequest(
                        prompt=_prompt(keyed),
                        system=SYSTEM,
                        capability=Capability.GENERAL.value,
                        temperature=0.2,
                        max_tokens=700,
                        metadata={"sai_run_id": run_id, "task": "weekly_review"},
                    ),
                    provider="mock" if core.prefer_mock else None,
                    allow_fallback=core.allow_fallback,
                    deadline_s=deadline_s,
                )
            )
    except Exception:
        _log.exception("weekly summary failed: %s", monday)
        raise LocalDateError("model_failed", 502)
    if resp.status != "ok":
        _log.warning("weekly summary model status %s: %s", resp.status, resp.error_code)
        raise LocalDateError("model_failed", 502)
    if resp.mock:
        raise LocalDateError("no_model_available", 503)
    by_key = {k: e["id"] for k, e in keyed}
    texts = {e["id"]: e["text"] for _, e in keyed}
    known = {str(v) for v in _flat(numbers)}
    sentences: list[dict[str, Any]] = []
    used = dropped = 0
    for raw in split_sentences(resp.text or ""):
        cites = list(dict.fromkeys(by_key[k] for k in _CITE.findall(raw) if k in by_key))
        text = _CITE.sub("", raw).strip()
        shown = known.union(*(_DIGITS.findall(texts[c]) for c in cites))
        if not cites or not text or used + len(text) > MAX_SUMMARY_CHARS or not set(_DIGITS.findall(text)) <= shown:
            dropped += 1
            continue
        used += len(text)
        sentences.append({"text": text, "cites": cites})
    if not sentences:
        _log.warning("weekly summary had no sentence with a valid cite (%d dropped)", dropped)
        raise LocalDateError("no_usable_summary", 422)
    store.append({"version": SCHEMA_VERSION, "tenant_id": core.workspace_id, "week": monday.isoformat(),
                  "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "digest": _digest(evidence),
                  "route": f"{resp.provider}/{resp.model}", "dropped": dropped, "sentences": sentences})
    return weekly_view(core, week, offset_minutes, store=store)
