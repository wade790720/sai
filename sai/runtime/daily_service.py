"""Daily Sync plans, reviews and recall, and the activity year.

SaiCore forwards to this service (SAI-274). It reads core state through `self.core` at call
time, so a test that swaps a core attribute or `core.handle` still takes effect.
"""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING, Any, cast

from sai.errors import PersistenceError
from sai.runtime import daily as daily_mod
from sai.runtime import learning
from sai.runtime.conversation import MessageRole
from sai.runtime.events import RuntimeEventType
from sai.runtime.outcome import ORIGIN_DAILY_REVIEW, OutcomeRecord, OutcomeType
from sai.runtime.schema import _utcnow

if TYPE_CHECKING:
    from sai.runtime.core import SaiCore
    from sai.runtime.personal_context import PersonalContextItem


#: ADR-065: serialises check-then-create of Daily Sync observations.
_INFERENCE_LOCK = threading.Lock()

#: ADR-068 N4: serialises check-then-create of a review's Case.
_REVIEW_CASE_LOCK = threading.Lock()


class DailyService:
    def __init__(self, core: SaiCore) -> None:
        self.core = core

    def _daily_projects(self) -> list[Any]:
        return [
            i
            for i in self.core.personal_context.list_by_category(
                "PROJECT", workspace_id=self.core.workspace_id, limit=10_000
            )
            if i.origin == "DECLARED" or (i.lifecycle == "CONFIRMED" and not i.needs_reconfirmation)
        ]

    def _daily_source(self, kind: str, ref: str) -> Any:
        if kind == "PROJECT":
            succ = {
                i.supersedes: i.id
                for i in self.core.personal_context.list_by_category(
                    "PROJECT", workspace_id=self.core.workspace_id, active_only=False, limit=10**9
                )
                if i.supersedes
            }
            seen = {ref}
            while ref in succ and succ[ref] not in seen:
                ref = succ[ref]
                seen.add(ref)
            return next((p for p in self._daily_projects() if p.id == ref), None)
        return self.core.excerpts.get_active(ref, self.core.workspace_id)

    def daily_sources(self) -> dict[str, Any]:
        """Sources a person may pick for a plan item; writes nothing."""
        return {
            "sources": daily_mod.pickable_sources(
                self._daily_projects(),
                self.core.excerpts.list(workspace_id=self.core.workspace_id, limit=daily_mod.MAX_SOURCES),
            )
        }

    def daily_view(self, day: str) -> dict[str, Any]:
        daily_mod.parse_date(day)
        plan, review = (
            self.core.daily.get_plan(self.core.workspace_id, day),
            self.core.daily.get_review(self.core.workspace_id, day),
        )
        return {"plan": plan.to_dict() if plan else None, "review": review.to_dict() if review else None}

    def daily_draft(self, day: str) -> dict[str, Any]:
        """Deterministic proposal; writes nothing."""
        daily_mod.parse_date(day)
        apply = [
            e for e in self.core.excerpts.list(workspace_id=self.core.workspace_id, limit=10_000) if e.intent == "APPLY"
        ]
        items = daily_mod.draft_items(daily_mod.active_projects(self._daily_projects(), now=_utcnow()), apply)
        return {"plan": {"items": items}} if items else {"plan": None, "reason": "NO_SOURCES"}

    def save_daily_plan(self, day: str, data: dict[str, Any]) -> dict[str, Any]:
        daily_mod.parse_date(day)
        status = data.get("status")
        stored = self.core.daily.get_plan(self.core.workspace_id, day)
        items = daily_mod.clean_plan_items(
            data.get("items") if "items" in data else [], status, self._daily_source, stored.items if stored else ()
        )
        plan = self.core.daily.save_plan(
            self.core.workspace_id,
            day,
            items=items,
            status=cast(str, status),
            expected_revision=data.get("expected_revision"),
        )
        if plan.status == "CONFIRMED" and (stored is None or stored.status != "CONFIRMED"):
            self.core.note_event(plan.id, RuntimeEventType.DAILY_PLAN_CONFIRMED)
        return {"plan": plan.to_dict()}

    def set_daily_item_done(self, day: str, item_id: str, data: dict[str, Any]) -> dict[str, Any]:
        daily_mod.parse_date(day)
        plan = self.core.daily.set_item_done(
            self.core.workspace_id, day, item_id, done=data.get("done"), expected_revision=data.get("expected_revision")
        )
        return {"plan": plan.to_dict()}

    def record_review_outcome(self, review_id: str, learned: str) -> OutcomeRecord:
        """ADR-065: a review's learned sentence as a REFLECTION Outcome. No run,
        so no run ownership check and never run-based learning."""
        return self.core.outcomes.append(
            OutcomeRecord(
                run_id="",
                workspace_id=self.core.workspace_id,
                outcome_type=OutcomeType.REFLECTION.value,
                result=learned,
                user_confirmed=True,
                origin=ORIGIN_DAILY_REVIEW,
                review_id=review_id,
            )
        )

    def save_daily_review(self, day: str, data: dict[str, Any]) -> dict[str, Any]:
        daily_mod.parse_date(day)
        fields = daily_mod.clean_review(data)
        review = self.core.daily.save_review(
            self.core.workspace_id,
            day,
            fields,
            expected_revision=data.get("expected_revision"),
            record_learned=lambda rid, text: self.record_review_outcome(rid, text).id,
        )
        if review.revision == 1:
            self.core.note_event(review.id, RuntimeEventType.DAILY_REVIEW_SAVED)
        try:
            inferences, pending = self._recompute_daily_inferences(), False
        except PersistenceError:
            inferences, pending = [], True
        return {"review": review.to_dict(), "inferences": inferences, "inferences_pending": pending}

    def _recompute_daily_inferences(self) -> list[dict[str, Any]]:
        ws, pc = self.core.workspace_id, self.core.personal_context
        plans = {p.date: p for p in self.core.daily.list_plans(ws)}
        out = []
        for obs in daily_mod.observations(self.core.daily.list_reviews(ws), plans):
            meta = {
                "inference_key": obs["inference_key"],
                "sources": obs["sources"],
                "counts": obs["counts"],
                "inferred_by": "daily_sync",
            }
            item: PersonalContextItem | None
            with _INFERENCE_LOCK:
                versions = pc.with_inference_key(ws, obs["inference_key"])
                if not versions:
                    item = pc.create(
                        category="PROFILE",
                        title=obs["title"],
                        content=obs["content"],
                        origin="INFERRED",
                        provenance="future_inference_proposal",
                        workspace_id=ws,
                        metadata=meta,
                    )
                elif len(versions) == 1 and (versions[0].content, versions[0].metadata) == (obs["content"], meta):
                    live = versions[0].status == "active" and versions[0].lifecycle != "REJECTED"
                    item = versions[0] if live else None
                elif len(versions) == 1:
                    item = pc.refresh_candidate(versions[0].id, content=obs["content"], metadata=meta)
                else:
                    item = None
            if item is not None:
                out.append(item.to_safe_dict())
        return out

    def activity_year(self, days: int, offset_minutes: int) -> list[dict[str, Any]]:
        """Derived from stored timestamps; offset_minutes is local time minus UTC (Taipei = 480)."""
        from datetime import datetime as _dt
        from datetime import timedelta as _td
        from datetime import timezone as _tz

        today = (_dt.now(_tz.utc) + _td(minutes=offset_minutes)).date()
        return daily_mod.activity(
            today=today,
            days=days,
            offset_minutes=offset_minutes,
            plans=self.core.daily.list_plans(self.core.workspace_id),
            reviews=self.core.daily.list_reviews(self.core.workspace_id),
            capture_times=[
                e.created_at for e in self.core.excerpts.list(workspace_id=self.core.workspace_id, limit=100_000)
            ],
        )

    def together(self, offset_minutes: int) -> dict[str, Any]:
        """The local date of the earliest real record (conversation, source or personal context) and today's.

        `since` is None while the Workspace holds none, so the UI shows no span rather than a made-up one."""
        from datetime import datetime as _dt
        from datetime import timedelta as _td
        from datetime import timezone as _tz

        from sai.knowledge.claims import _pc_chains

        threads = self.core.list_threads(limit=1_000_000)
        items = [
            chain[0].created_at
            for chain in _pc_chains(self.core.personal_context, self.core.workspace_id).values()
            if chain[-1].status == "active"
        ]
        stamps = [t["created_at"] for t in threads] + items + [self.core.library.earliest_shelved_at()]
        days = [d for d in (daily_mod.local_date(str(s), offset_minutes) for s in stamps if s) if d]
        today = (_dt.now(_tz.utc) + _td(minutes=offset_minutes)).date()
        return {
            "since": min(days).isoformat() if days else None,
            "today": today.isoformat(),
            "conversations": len(threads),
        }

    def daily_review_case(self, day: str) -> dict[str, Any]:
        """N4: the person turns that day's review into one CASE. Idempotent per review revision."""
        daily_mod.parse_date(day)
        review = self.core.daily.get_review(self.core.workspace_id, day)
        if review is None:
            raise daily_mod.DailyError("review_not_found", 404)
        if not (review.learned or review.blocked or review.done):
            raise daily_mod.DailyError("review_has_no_content")
        with _REVIEW_CASE_LOCK:
            case = learning.review_case(self.core.memory, review)
            if case is not None:
                return {"case": case.to_safe_dict(), "created": False, "pattern_id": None}
            made = learning.generate_case_from_review(review=review, memory=self.core.memory)
        return {"case": made["case"].to_safe_dict(), "created": True, "pattern_id": made["pattern_id"]}

    def _highlight_recalls(self, active: Any, offset_minutes: int = 0) -> tuple[dict[str, str], set[str]]:
        """Recall history: {highlight id -> last LOCAL date (YYYY-MM-DD, `offset_minutes` =
        local minus UTC) it was recalled}
        and the ids used in a decision. Recalled = in an answer's excerpts_used (M6b) or
        answered USED / NOT_USED in an evening review (DAILY-RECALL-001); used in a decision =
        recalled in a run whose latest outcome is ACCEPTED, or answered USED."""
        last: dict[str, str] = {}
        decided: set[str] = set()

        def seen(i: str, day: str) -> None:
            last[i] = max(last.get(i, ""), day)

        for m in self.core.conversations.all_messages(self.core.workspace_id):
            if str(m.role).upper() != MessageRole.ASSISTANT.value:
                continue
            ids = cast(
                "set[str]",
                {u.get("excerpt_id") for u in (m.metadata or {}).get("excerpts_used") or [] if isinstance(u, dict)}
                & set(active),
            )
            if not ids:
                continue
            at = daily_mod.local_date(str(m.created_at), offset_minutes)
            for i in ids:
                seen(i, at.isoformat() if at else "")
            latest = (
                self.core.outcomes.get_latest_for_run(m.run_id, workspace_id=self.core.workspace_id)
                if m.run_id
                else None
            )
            if latest is not None and latest.outcome_type == "ACCEPTED":
                decided |= ids
        for r in self.core.daily.list_recalls(self.core.workspace_id):
            if r["recall_id"] in active and r["answer"] in daily_mod.RECALLED_ANSWERS:
                seen(r["recall_id"], r["date"])
                if r["answer"] == "USED":
                    decided.add(r["recall_id"])
        return last, decided

    def _recall_candidate(self, day: str, offset_minutes: int) -> Any:
        highlights = self.core.excerpts.list(workspace_id=self.core.workspace_id, limit=1_000_000)
        last, _ = self._highlight_recalls({e.id for e in highlights}, offset_minutes)
        plan = self.core.daily.get_plan(self.core.workspace_id, day)
        items = plan.items if plan else []
        refs = {i["source"].get("ref") for i in items if i["source"].get("kind") == "EXCERPT"}
        projects = daily_mod.active_projects(self._daily_projects(), now=_utcnow(), limit=10_000)
        texts = [i["text"] for i in items] + [f"{p.title} {p.content}" for p in projects]
        return daily_mod.pick_recall(
            highlights,
            day=daily_mod.parse_date(day),
            last_recalled=last,
            plan_refs=refs,
            link_texts=texts,
            offset_minutes=offset_minutes,
        )

    @staticmethod
    def _tz_offset(value: Any) -> int:
        if value is None:
            return 0
        if not (isinstance(value, int) and not isinstance(value, bool) and -840 <= value <= 840):
            raise daily_mod.DailyError("invalid_tz_offset")
        return value

    def daily_recall(self, day: str, offset_minutes: Any = 0) -> dict[str, Any]:
        """DAILY-RECALL-001: that day's one highlight to ask about, or null once the day was answered.
        `day` and every date compared with it are the person's local dates."""
        daily_mod.parse_date(day)
        offset_minutes = self._tz_offset(offset_minutes)
        if self.core.daily.get_recall(self.core.workspace_id, day) is not None:
            return {"recall": None}
        exc = self._recall_candidate(day, offset_minutes)
        if exc is None:
            return {"recall": None}
        a = exc.anchor
        if a.get("kind") == "web":
            from urllib.parse import urlsplit

            label = a.get("title") or urlsplit(str(a.get("url") or "")).hostname
        elif a.get("kind") == "chat":
            thread = self.core._visible_thread(str(a.get("thread_id")))
            label = thread.title if thread is not None else None
        else:
            label = None
        return {
            "recall": {
                "recall_id": exc.id,
                "quote": exc.quote,
                "note": exc.note,
                "created_at": exc.created_at,
                "source": {"kind": a.get("kind"), "label": label or None},
            }
        }

    def answer_daily_recall(self, day: str, data: dict[str, Any]) -> dict[str, Any]:
        """DAILY-RECALL-001: USED / NOT_USED / NOT_NEEDED. NOT_NEEDED deletes the highlight first
        (the existing tombstone; no archived state), so a failed delete records nothing and can be retried."""
        daily_mod.parse_date(day)
        offset_minutes = self._tz_offset(data.get("tz_offset_minutes"))
        answer = data.get("answer")
        if answer not in daily_mod.RECALL_ANSWERS:
            raise daily_mod.DailyError("invalid_answer")
        if self.core.daily.get_recall(self.core.workspace_id, day) is not None:
            raise daily_mod.DailyError("recall_already_answered", 409)
        exc = self._recall_candidate(day, offset_minutes)
        if exc is None:
            raise daily_mod.DailyError("no_recall", 404)
        if data.get("recall_id") not in (None, exc.id):
            raise daily_mod.DailyError("recall_changed", 409)
        if answer == "NOT_NEEDED":
            self.core.excerpts.delete(exc.id, workspace_id=self.core.workspace_id, expected_revision=exc.revision)
        review = self.core.daily.save_recall(self.core.workspace_id, day, exc.id, answer)
        return {"recall": {"recall_id": exc.id, "answer": answer}, "review": review.to_dict() if review else None}
