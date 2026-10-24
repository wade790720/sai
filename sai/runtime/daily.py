"""Daily Sync — SAI-V4-PRODUCTION-M4 (ADR-065, SPEC `daily_sync`).

A day's plan helps the person act on what they already know: every item
points at one of their PROJECT items or highlights. The evening review is one
record per local date. No model call anywhere in this module.

Storage: data/daily/plans.jsonl and data/daily/reviews.jsonl, append-only,
last row per (workspace, date) wins; a later save is a new row, revision + 1.
DAILY-RECALL-001: data/daily/recalls.jsonl, one answered recall per
(workspace, date), never rewritten; the answer is also stamped on that day's
review as metadata.recall.
"""

from __future__ import annotations

import json
import re
import threading
from collections import defaultdict
from dataclasses import asdict, dataclass, field, replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Optional
from uuid import uuid4

from sai.cognition.candidates import RevisionConflict
from sai.errors import PersistenceError
from sai.jsonl_store import append_jsonl_line, read_jsonl_safe
from sai.paths import get_sai_root

MAX_ITEMS = 3
#: PROJECT-LIFECYCLE: a project the person has not touched for this long is not drafted from.
PROJECT_ACTIVE_DAYS = 30
MAX_TEXT = 500
MAX_ITEM_TEXT = 200
MAX_SOURCES = 30
MAX_LIST = 10
DRAFT_TEXT = 120
PLAN_STATUSES = frozenset({"DRAFT", "CONFIRMED", "REST"})
SOURCE_KINDS = frozenset({"PROJECT", "EXCERPT"})
MIN_REVIEWS_FOR_INFERENCE = 4
MAX_INFERENCES = 2
#: DAILY-RECALL-001: USED and NOT_USED count as recalled, USED also as used in a decision;
#: NOT_NEEDED deletes the highlight (the existing tombstone delete; there is no archived state).
RECALL_ANSWERS = frozenset({"USED", "NOT_USED", "NOT_NEEDED"})
RECALLED_ANSWERS = frozenset({"USED", "NOT_USED"})
RECALL_GAP_DAYS = 14
WEEKDAYS = ("星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日")
_DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_ITEM_ID_RE = re.compile(r"itm_[0-9a-f]{8}")


class DailyError(ValueError):
    """A refused Daily Sync operation; `status` is the HTTP answer."""

    def __init__(self, code: str, status: int = 400) -> None:
        super().__init__(code)
        self.code = code
        self.status = status


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def parse_date(value: Any) -> date:
    """Strict YYYY-MM-DD that is a real calendar date."""
    if not (isinstance(value, str) and _DATE_RE.fullmatch(value)):
        raise DailyError("invalid_date")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise DailyError("invalid_date") from None


def clean_text(value: Any, code: str, *, required: bool = False, limit: int = MAX_TEXT) -> str:
    if value is None:
        if required:
            raise DailyError(f"{code}_required")
        return ""
    if not isinstance(value, str):
        raise DailyError(f"{code}_must_be_text")
    out = value.strip()
    if required and not out:
        raise DailyError(f"{code}_required")
    if len(out) > limit:
        raise DailyError(f"{code}_too_long")
    return out


def clean_list(value: Any, code: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise DailyError(f"{code}_must_be_list")
    if len(value) > MAX_LIST:
        raise DailyError(f"{code}_too_many")
    return [clean_text(v, code, required=True) for v in value]


def clean_plan_items(raw: Any, status: Any, resolve: Callable[[str, str], Any],
                     stored: Iterable[dict[str, Any]] = ()) -> list[dict[str, Any]]:
    """Items as the person sent them (drafted, edited or added). Each source must
    resolve to a real item of this workspace (`resolve` returns it or None; the
    item's ref becomes the resolved item's id, so an edited project follows);
    `why` is derived here from that source, never taken from the client.
    An item equal to the `stored` item of the same id (kind, ref, text) is kept
    as stored when its source is gone: a deleted source does not lock the plan."""
    if status not in PLAN_STATUSES:
        raise DailyError("invalid_status")
    if not isinstance(raw, list):
        raise DailyError("items_must_be_list")
    if len(raw) > MAX_ITEMS:
        raise DailyError("too_many_items")
    if status == "REST" and raw:
        raise DailyError("rest_day_has_no_items")
    if status == "CONFIRMED" and not raw:
        raise DailyError("items_required")
    before = {i["id"]: i for i in stored}
    out: list[dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            raise DailyError("item_must_be_object")
        source = item.get("source")
        if not isinstance(source, dict) or source.get("kind") not in SOURCE_KINDS or not isinstance(source.get("ref"), str):
            raise DailyError("invalid_source")
        text = clean_text(item.get("text"), "text", required=True, limit=MAX_ITEM_TEXT)
        item_id = item.get("id")
        if not (isinstance(item_id, str) and _ITEM_ID_RE.fullmatch(item_id)) or item_id in {i["id"] for i in out}:
            item_id = f"itm_{uuid4().hex[:8]}"
        found = resolve(source["kind"], source["ref"])
        if found is not None:
            out.append({"id": item_id, "text": text, "source": {"kind": source["kind"], "ref": found.id},
                        "why": why_for(source["kind"], found), "done": False})
            continue
        old = before.get(item_id)
        if old is None or (old["source"].get("kind"), old["source"].get("ref"), old["text"]) != (
                source["kind"], source["ref"], text):
            raise DailyError("source_not_found")
        out.append({"id": item_id, "text": text, "source": dict(old["source"]), "why": old.get("why", ""),
                    "done": False})
    return out


def clean_review(data: dict[str, Any]) -> dict[str, Any]:
    energy = data.get("energy")
    if not (_int(energy) and 1 <= energy <= 5):
        raise DailyError("invalid_energy")
    return {"done": clean_list(data.get("done"), "done"), "deferred": clean_list(data.get("deferred"), "deferred"),
            "blocked": clean_text(data.get("blocked"), "blocked"), "learned": clean_text(data.get("learned"), "learned"),
            "energy": energy}


@dataclass(frozen=True)
class Plan:
    id: str
    workspace_id: str
    date: str
    items: list[dict[str, Any]]
    status: str
    revision: int = 1
    created_at: str = field(default_factory=_utcnow)
    updated_at: str = field(default_factory=_utcnow)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class Review:
    id: str
    workspace_id: str
    date: str
    done: list[str]
    deferred: list[str]
    blocked: str
    learned: str
    energy: int
    outcome_id: Optional[str] = None
    #: DAILY-RECALL-001: {"recall": {"recall_id", "answer"}} once that day's recall is answered.
    metadata: dict[str, Any] = field(default_factory=dict)
    revision: int = 1
    created_at: str = field(default_factory=_utcnow)
    updated_at: str = field(default_factory=_utcnow)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _valid_date(value: Any) -> bool:
    try:
        parse_date(value)
        return True
    except DailyError:
        return False


def _plan_ok(p: Plan) -> bool:
    return (p.id.startswith("pln_") and p.status in PLAN_STATUSES and isinstance(p.items, list)
            and len(p.items) <= MAX_ITEMS
            and all(isinstance(i, dict) and isinstance(i.get("id"), str) and isinstance(i.get("text"), str)
                    and isinstance(i.get("source"), dict) and isinstance(i.get("done"), bool) for i in p.items))


def _review_ok(r: Review) -> bool:
    return (r.id.startswith("drv_") and _int(r.energy) and 1 <= r.energy <= 5
            and isinstance(r.done, list) and isinstance(r.deferred, list)
            and isinstance(r.blocked, str) and isinstance(r.learned, str) and isinstance(r.metadata, dict))


def _recall_ok(row: Any) -> bool:
    return (isinstance(row, dict) and isinstance(row.get("workspace_id"), str) and bool(row["workspace_id"])
            and _valid_date(row.get("date")) and isinstance(row.get("recall_id"), str)
            and row["recall_id"].startswith("exc_") and row.get("answer") in RECALL_ANSWERS)


def _row_to(cls: Any, check: Callable[[Any], bool], row: dict[str, Any]) -> Any:
    try:
        rec = cls(**{k: row[k] for k in cls.__dataclass_fields__ if k in row})
        if not (isinstance(rec.id, str) and isinstance(rec.workspace_id, str) and rec.workspace_id
                and _valid_date(rec.date) and _int(rec.revision) and check(rec)):
            return None
        return rec
    except Exception:  # noqa: BLE001 — a bad row is skipped and counted, never fatal
        return None


class DailyStore:
    """Append-only, workspace-scoped plans and reviews, one of each per local date."""

    def __init__(self, *, persist: bool = True, persist_dir: Optional[Path] = None) -> None:
        # Re-entrant: save_review records the Outcome while it holds the lock.
        self._lock = threading.RLock()
        self._persist = persist
        self._dir = Path(persist_dir) if persist_dir else get_sai_root() / "data" / "daily"
        self._plans: dict[tuple[str, str], Plan] = {}
        self._reviews: dict[tuple[str, str], Review] = {}
        self._recalls: dict[tuple[str, str], dict[str, Any]] = {}
        self._load_stats: dict[str, Any] = {"total_lines": 0, "valid_lines": 0, "skipped_lines": 0}
        if persist:
            self._load_existing()

    def file_path(self, name: str) -> Path:
        return self._dir / f"{name}.jsonl"

    def _load_existing(self) -> None:
        total = valid = skipped = 0
        with self._lock:
            for name, cls, check, target in (("plans", Plan, _plan_ok, self._plans),
                                             ("reviews", Review, _review_ok, self._reviews)):
                rows, stats = read_jsonl_safe(self.file_path(name))
                total += stats["total_lines"]
                skipped += stats["skipped_lines"]
                for row in rows:
                    rec = _row_to(cls, check, row)
                    if rec is None:
                        skipped += 1
                        continue
                    valid += 1
                    target[(rec.workspace_id, rec.date)] = rec
            rows, stats = read_jsonl_safe(self.file_path("recalls"))
            total += stats["total_lines"]
            skipped += stats["skipped_lines"]
            for row in rows:
                if not _recall_ok(row):
                    skipped += 1
                    continue
                valid += 1
                self._recalls.setdefault((row["workspace_id"], row["date"]), row)  # the first answer stands
            self._load_stats = {"total_lines": total, "valid_lines": valid, "skipped_lines": skipped}

    def _append_locked(self, name: str, rec: Any) -> Any:
        if self._persist:
            try:
                self._dir.mkdir(parents=True, exist_ok=True)
                append_jsonl_line(self.file_path(name), json.dumps(rec.to_dict(), ensure_ascii=False))
            except Exception as err:  # noqa: BLE001
                raise PersistenceError(subsystem="daily_store", operation="append",
                                       path_category="daily", cause=err) from err
        (self._plans if name == "plans" else self._reviews)[(rec.workspace_id, rec.date)] = rec
        return rec

    @staticmethod
    def _check_revision(current: Any, expected: Any, key: str) -> None:
        if not _int(expected):
            raise DailyError("expected_revision_required")
        have = current.revision if current is not None else 0
        if expected != have:
            raise RevisionConflict(key, have)

    # -- reading -------------------------------------------------------------

    def get_plan(self, workspace_id: str, day: str) -> Optional[Plan]:
        return self._plans.get((workspace_id, day))

    def get_review(self, workspace_id: str, day: str) -> Optional[Review]:
        return self._reviews.get((workspace_id, day))

    def list_plans(self, workspace_id: str) -> list[Plan]:
        with self._lock:
            return [p for (ws, _), p in self._plans.items() if ws == workspace_id]

    def list_reviews(self, workspace_id: str, limit: int = 10_000) -> list[Review]:
        """Newest date first."""
        with self._lock:
            rows = [r for (ws, _), r in self._reviews.items() if ws == workspace_id]
        rows.sort(key=lambda r: r.date, reverse=True)
        return rows[: max(0, limit)]

    def get_recall(self, workspace_id: str, day: str) -> Optional[dict[str, Any]]:
        return self._recalls.get((workspace_id, day))

    def list_recalls(self, workspace_id: str) -> list[dict[str, Any]]:
        with self._lock:
            return [r for (ws, _), r in self._recalls.items() if ws == workspace_id]

    def stats(self) -> dict[str, Any]:
        return {"persistent": self._persist, "plans": len(self._plans), "reviews": len(self._reviews),
                **self._load_stats, "degraded": bool(self._load_stats["skipped_lines"])}

    # -- writing -------------------------------------------------------------

    def save_plan(self, workspace_id: str, day: str, *, items: list[dict[str, Any]], status: str,
                  expected_revision: Any) -> Plan:
        """`items` already cleaned (clean_plan_items); an item that keeps its id keeps its done flag."""
        with self._lock:
            current = self.get_plan(workspace_id, day)
            self._check_revision(current, expected_revision, day)
            done = {i["id"]: i["done"] for i in current.items} if current else {}
            items = [{**i, "done": done.get(i["id"], False)} for i in items]
            if current is None:
                rec = Plan(id=f"pln_{uuid4().hex[:12]}", workspace_id=workspace_id, date=day, items=items,
                           status=status)
            else:
                rec = replace(current, items=items, status=status, revision=current.revision + 1,
                              updated_at=_utcnow())
            return self._append_locked("plans", rec)

    def set_item_done(self, workspace_id: str, day: str, item_id: str, *, done: Any,
                      expected_revision: Any) -> Plan:
        if not isinstance(done, bool):
            raise DailyError("done_must_be_boolean")
        with self._lock:
            current = self.get_plan(workspace_id, day)
            if current is None:
                raise DailyError("not_found", 404)
            self._check_revision(current, expected_revision, day)
            if item_id not in {i["id"] for i in current.items}:
                raise DailyError("item_not_found", 404)
            items = [{**i, "done": done} if i["id"] == item_id else i for i in current.items]
            return self._append_locked("plans", replace(current, items=items, revision=current.revision + 1,
                                                        updated_at=_utcnow()))

    def save_review(self, workspace_id: str, day: str, fields: dict[str, Any], *, expected_revision: Any,
                    record_learned: Callable[[str, str], str]) -> Review:
        """`fields` already cleaned (clean_review). A new or changed learned
        sentence is recorded through `record_learned(review_id, sentence)`,
        which returns the Outcome id. expected_revision is optional here: the
        SPEC review body does not list it; when sent, a stale one answers 409."""
        with self._lock:
            current = self.get_review(workspace_id, day)
            if expected_revision is not None:
                self._check_revision(current, expected_revision, day)
            review_id = current.id if current else f"drv_{uuid4().hex[:12]}"
            outcome_id = current.outcome_id if current else None
            needs_outcome = bool(fields["learned"]) and (
                current is None or outcome_id is None or fields["learned"] != current.learned)
            if current is None:
                recall = self.get_recall(workspace_id, day)
                rec = Review(id=review_id, workspace_id=workspace_id, date=day, outcome_id=outcome_id, **fields,
                             metadata={"recall": _recall_meta(recall)} if recall else {})
            else:
                rec = replace(current, **fields, outcome_id=outcome_id, revision=current.revision + 1,
                              updated_at=_utcnow())
            # The review is saved first: if the Outcome write fails, the review is on disk and a
            # retry records the Outcome once, instead of an orphan Outcome per attempt.
            if needs_outcome:
                rec = self._append_locked("reviews", replace(rec, outcome_id=None))
                try:
                    rec = replace(rec, outcome_id=record_learned(review_id, fields["learned"]))
                except Exception:
                    # Roll memory back so the retry's expected_revision still matches; its row
                    # (same revision) comes later in the file and wins.
                    key = (workspace_id, day)
                    if current is None:
                        self._reviews.pop(key, None)
                    else:
                        self._reviews[key] = current
                    raise
            return self._append_locked("reviews", rec)

    def save_recall(self, workspace_id: str, day: str, recall_id: str, answer: str) -> Optional[Review]:
        """DAILY-RECALL-001: one answer per day, never replaced. Stamps that day's
        review (a new revision) when there is one; a review saved later copies it."""
        if answer not in RECALL_ANSWERS:
            raise DailyError("invalid_answer")
        with self._lock:
            key = (workspace_id, day)
            if key in self._recalls:
                raise DailyError("recall_already_answered", 409)
            row = {"workspace_id": workspace_id, "date": day, "recall_id": recall_id, "answer": answer,
                   "at": _utcnow()}
            if self._persist:
                try:
                    self._dir.mkdir(parents=True, exist_ok=True)
                    append_jsonl_line(self.file_path("recalls"), json.dumps(row, ensure_ascii=False))
                except Exception as err:  # noqa: BLE001
                    raise PersistenceError(subsystem="daily_store", operation="append",
                                           path_category="daily", cause=err) from err
            self._recalls[key] = row
            review = self.get_review(workspace_id, day)
            if review is None:
                return None
            return self._append_locked("reviews", replace(
                review, metadata={**review.metadata, "recall": _recall_meta(row)}, revision=review.revision + 1,
                updated_at=_utcnow()))


def _recall_meta(row: dict[str, Any]) -> dict[str, Any]:
    return {"recall_id": row["recall_id"], "answer": row["answer"]}


# -- deterministic derivations (no model call) --------------------------------


def pick_recall(highlights: Iterable[Any], *, day: date, last_recalled: dict[str, str], plan_refs: set[str],
                link_texts: list[str], offset_minutes: int = 0) -> Optional[Any]:
    """DAILY-RECALL-001: the one highlight the evening review asks about, or None.

    Eligible: ACTIVE (the caller passes only those) and neither recalled nor
    created within RECALL_GAP_DAYS of `day`. All dates are the person's LOCAL
    dates (`offset_minutes` = local minus UTC; `last_recalled`: id -> local
    YYYY-MM-DD). Order: linked (a source of today's plan, or sharing two scoring
    tokens with one of `link_texts`: today's plan items and the projects active
    in the last 30 days), then unfiled, then the rest; within a tier the longest
    since recalled."""
    from sai.runtime.excerpts import MIN_SHARED_TOKENS, overlap

    cutoff = (day - timedelta(days=RECALL_GAP_DAYS)).isoformat()
    best = None
    for e in highlights:
        created = local_date(str(e.created_at), offset_minutes)
        last = max(created.isoformat() if created else "", last_recalled.get(e.id, ""))
        if last > cutoff:
            continue
        text = f"{e.quote} {e.note}"
        if e.id in plan_refs or any(overlap(text, p) >= MIN_SHARED_TOKENS for p in link_texts):
            tier = 0
        elif not e.filing.get("concept_ref"):
            tier = 1
        else:
            tier = 2
        key = (tier, last, e.id)
        if best is None or key < best[0]:
            best = (key, e)
    return best[1] if best else None


def _clip(text: str, n: int) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[: n - 1] + "…"


def why_for(kind: str, src: Any) -> str:
    """The one-line why of an item, from its source alone."""
    if kind == "PROJECT":
        return _clip(f"來自你的專案「{src.title or src.content}」", DRAFT_TEXT)
    if getattr(src, "intent", None) == "APPLY":
        return _clip(f"你標記要應用的重點「{src.quote}」", DRAFT_TEXT)
    return _clip(f"來自你的重點「{src.quote}」", DRAFT_TEXT)


def active_projects(projects: Iterable[Any], *, now: str, days: int = PROJECT_ACTIVE_DAYS, limit: int = MAX_ITEMS) -> list[Any]:
    """PROJECT-LIFECYCLE: the newest `limit` projects updated within `days` of `now` (ISO timestamps)."""
    cutoff = (datetime.fromisoformat(now.replace("Z", "+00:00")) - timedelta(days=days)).isoformat()
    fresh = [p for p in projects if str(p.updated_at or "") >= cutoff]
    fresh.sort(key=lambda p: (p.updated_at, p.id), reverse=True)
    return fresh[:limit]


def draft_items(projects: Iterable[Any], highlights: Iterable[Any]) -> list[dict[str, Any]]:
    """Eligible PROJECT items and APPLY highlights (the caller filters), newest first, at most 3."""
    scored = [((p.updated_at, p.id), {"text": _clip(p.title or p.content, DRAFT_TEXT),
                                      "source": {"kind": "PROJECT", "ref": p.id}, "why": why_for("PROJECT", p)})
              for p in projects]
    scored += [((e.created_at, e.id), {"text": _clip(e.note or e.quote, DRAFT_TEXT),
                                       "source": {"kind": "EXCERPT", "ref": e.id}, "why": why_for("EXCERPT", e)})
               for e in highlights]
    scored.sort(key=lambda t: t[0], reverse=True)
    return [item for _, item in scored[:MAX_ITEMS]]


def pickable_sources(projects: Iterable[Any], highlights: Iterable[Any]) -> list[dict[str, Any]]:
    """What the person may point an item at: every eligible project, then the
    newest ACTIVE highlights (any intent), at most MAX_SOURCES in all."""
    rows = [{"kind": "PROJECT", "ref": p.id, "label": _clip(p.title or p.content, DRAFT_TEXT)}
            for p in sorted(projects, key=lambda p: (p.updated_at, p.id), reverse=True)]
    rows += [{"kind": "EXCERPT", "ref": e.id, "label": _clip(e.quote, DRAFT_TEXT),
              "note": _clip(e.note, DRAFT_TEXT)} for e in highlights]
    return rows[:MAX_SOURCES]


def observations(reviews: list[Review], plans: dict[str, Plan]) -> list[dict[str, Any]]:
    """At most two counted observations once there are at least 4 reviews."""
    if len(reviews) < MIN_REVIEWS_FOR_INFERENCE:
        return []
    out: list[dict[str, Any]] = []
    paired = [(r, plans[r.date]) for r in reviews if r.date in plans and plans[r.date].status == "CONFIRMED"]
    if paired:
        planned = sum(len(p.items) for _, p in paired)
        finished = sum(1 for _, p in paired for i in p.items if i.get("done"))
        out.append({"inference_key": "daily.plan_follow_through", "title": "計畫與完成",
                    "content": f"在 {len(paired)} 個有計畫也有回顧的日子裡，你排了 {planned} 件事，完成了 {finished} 件。",
                    "sources": sorted(r.id for r, _ in paired),
                    "counts": {"days": len(paired), "planned": planned, "finished": finished}})
    by_day: dict[int, list[Review]] = defaultdict(list)
    for r in reviews:
        by_day[parse_date(r.date).weekday()].append(r)
    if len(by_day) >= 2:
        avg = {d: sum(r.energy for r in rs) / len(rs) for d, rs in by_day.items()}
        best = min(avg, key=lambda d: (-avg[d], d))  # ties: the earlier weekday
        overall = sum(r.energy for r in reviews) / len(reviews)
        out.append({"inference_key": "daily.energy_by_weekday", "title": "精力最高的日子",
                    "content": (f"你在{WEEKDAYS[best]}的精力平均最高（{avg[best]:.1f} 分，{len(by_day[best])} 次回顧；"
                                f"全部 {len(reviews)} 次回顧平均 {overall:.1f} 分）。"),
                    "sources": sorted(r.id for r in by_day[best]),
                    "counts": {"weekday": best, "reviews_on_weekday": len(by_day[best]),
                               "average_energy": round(avg[best], 2), "reviews_total": len(reviews),
                               "overall_average_energy": round(overall, 2)}})
    return out[:MAX_INFERENCES]


def local_date(timestamp: str, offset_minutes: int) -> Optional[date]:
    try:
        ts = datetime.fromisoformat(timestamp)
    except (TypeError, ValueError):
        return None
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return (ts.astimezone(timezone.utc) + timedelta(minutes=offset_minutes)).date()


def activity(*, today: date, days: int, offset_minutes: int, plans: Iterable[Plan], reviews: Iterable[Review],
             capture_times: Iterable[str]) -> list[dict[str, Any]]:
    """One row per local date, oldest first, ending today."""
    start = today - timedelta(days=days - 1)
    rows = {(start + timedelta(n)).isoformat(): {"date": (start + timedelta(n)).isoformat(), "captures": 0,
                                                 "plan_confirmed": False, "reviewed": False, "rest": False}
            for n in range(days)}
    for ts in capture_times:
        d = local_date(ts, offset_minutes)
        if d is not None and d.isoformat() in rows:
            rows[d.isoformat()]["captures"] += 1
    for p in plans:
        if p.date in rows:
            rows[p.date]["plan_confirmed"] = p.status == "CONFIRMED"
            rows[p.date]["rest"] = p.status == "REST"
    for r in reviews:
        if r.date in rows:
            rows[r.date]["reviewed"] = True
    return list(rows.values())
