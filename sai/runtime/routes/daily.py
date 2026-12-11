"""Daily, reviews, letter, changes, workspace and activity routes."""

from __future__ import annotations

from typing import Any

from sai.cognition.candidates import RevisionConflict
from sai.errors import PersistenceError
from sai.runtime.core import SaiCore
from sai.runtime.daily import DailyError
from sai.runtime.routes._handler import Body, Handler, Qs


def _daily(h: Handler, code: int, fn: Any) -> None:
    try:
        result = fn()
    except RevisionConflict as err:
        h._json(409, {"ok": False, "error": "revision_conflict", "current_revision": err.current_revision})
        return
    except DailyError as err:
        h._json(err.status, {"ok": False, "error": err.code})
        return
    except PersistenceError as err:
        h._json(500, {"ok": False, "error": str(err), "durable": False})
        return
    h._json(code, {"ok": True, **result})


def handle(h: Handler, core: SaiCore, method: str, path: str, qs: Qs, data: Body) -> None:
    if method == "GET":
        if path == "/v1/letter/today":
            if not h._ui_request_allowed():
                h._json(403, {"ok": False, "error": "forbidden_origin"})
                return
            offset = h._bounded_int(qs, "tz_offset_minutes", 0, -840, 840)
            if offset is None:
                h._json(400, {"ok": False, "error": "invalid_tz_offset"})
                return
            from sai.runtime import letter

            h._json(
                200,
                {
                    "ok": True,
                    "letter": letter.today_letter(
                        tenant_id=core.workspace_id,
                        offset_minutes=offset,
                        writer=letter.router_writer(core.router),
                        context=letter.confirmed_context(core.personal_context, core.workspace_id),
                        tally=letter.store_tally(core),
                        retry=(qs.get("retry") or [""])[0] == "1",
                    ),
                },
            )
            return

        if path == "/v1/changes":
            from sai.changes import ChangeLogStore

            offset = h._bounded_int(qs, "tz_offset_minutes", 0, -840, 840)
            if offset is None:
                h._json(400, {"ok": False, "error": "invalid_tz_offset"})
                return
            try:
                result = ChangeLogStore().query(
                    since=(qs.get("since") or [""])[0],
                    until=(qs.get("until") or [""])[0],
                    kind=(qs.get("kind") or [""])[0],
                    tenant_id=core.workspace_id,
                    offset_minutes=offset,
                )
            except (ValueError, OverflowError):
                h._json(400, {"ok": False, "error": "invalid_time"})
                return
            h._json(200, {"ok": True, **result})
            return

        if path == "/v1/reviews/weekly":
            from sai.runtime import weekly

            if not h._ui_request_allowed():
                h._json(403, {"ok": False, "error": "forbidden_origin"})
                return
            offset = h._bounded_int(qs, "tz_offset_minutes", 0, -840, 840)
            if offset is None:
                h._json(400, {"ok": False, "error": "invalid_tz_offset"})
                return
            _daily(h, 200, lambda: weekly.weekly_view(core, (qs.get("week") or [""])[0] or None, offset))
            return

        if path.startswith("/v1/reviews/"):
            prefix = "/v1/reviews/"
            review_id = path[len(prefix) :]
            review = core.get_review(review_id)
            if review is None:
                h._json(404, {"ok": False, "error": "not_found"})
            else:
                h._json(200, {"ok": True, "review": review})
            return

        if path == "/v1/daily/reviews":
            limit = h._bounded_int(qs, "limit", 30, 1, 400)
            if limit is None:
                h._json(400, {"ok": False, "error": "invalid_limit"})
                return
            rows = core.daily.list_reviews(core.workspace_id, limit)
            h._json(200, {"ok": True, "count": len(rows), "reviews": [r.to_dict() for r in rows]})
            return

        if path == "/v1/daily/sources":
            _daily(h, 200, core.daily_sources)
            return

        if path.startswith("/v1/daily/") and path.count("/") == 3:
            _daily(h, 200, lambda: core.daily_view(path[len("/v1/daily/") :]))
            return

        if path.startswith("/v1/daily/") and path.endswith("/recall") and path.count("/") == 4:
            offset = h._bounded_int(qs, "tz_offset_minutes", 0, -840, 840)
            if offset is None:
                h._json(400, {"ok": False, "error": "invalid_tz_offset"})
                return
            _daily(h, 200, lambda: core.daily_recall(path[len("/v1/daily/") : -len("/recall")], offset))
            return

        if path == "/v1/workspace/together":
            offset = h._bounded_int(qs, "tz_offset_minutes", 0, -840, 840)
            if offset is None:
                h._json(400, {"ok": False, "error": "invalid_tz_offset"})
                return
            h._json(200, {"ok": True, **core.together(offset)})
            return

        if path == "/v1/activity/year":
            days = h._bounded_int(qs, "days", 371, 1, 400)
            offset = h._bounded_int(qs, "tz_offset_minutes", 0, -840, 840)
            if days is None or offset is None:
                h._json(400, {"ok": False, "error": "invalid_days" if days is None else "invalid_tz_offset"})
                return
            h._json(200, {"ok": True, "days": core.activity_year(days, offset)})
            return

    if method == "POST":
        if path.startswith("/v1/daily/") and path.endswith("/review/case") and path.count("/") == 5:
            _daily(h, 200, lambda: core.daily_review_case(path[len("/v1/daily/") : -len("/review/case")]))
            return

        if path.startswith("/v1/daily/") and path.count("/") == 4:
            day, action = path[len("/v1/daily/") :].split("/")
            if action == "draft":
                _daily(h, 200, lambda: core.daily_draft(day))
                return
            if action == "review":
                _daily(h, 200, lambda: core.save_daily_review(day, data))
                return
            if action == "recall":
                _daily(h, 200, lambda: core.answer_daily_recall(day, data))
                return

        if path == "/v1/letter/answer":
            if not h._ui_request_allowed():
                h._json(403, {"ok": False, "error": "forbidden_origin"})
                return
            from sai.runtime import letter

            try:
                h._json(
                    200,
                    {
                        "ok": True,
                        "letter": letter.answer_question(
                            tenant_id=core.workspace_id,
                            date=str(data.get("date") or ""),
                            index=data.get("index"),
                            text=data.get("text"),
                            context_store=core.personal_context,
                        ),
                    },
                )
            except letter.AnswerError as exc:
                h._json(exc.status, {"ok": False, "error": exc.code})
            except PersistenceError as exc:
                h._json(500, {"ok": False, "error": str(exc), "durable": False})
            return

        if path == "/v1/reviews/weekly":
            from sai.runtime import weekly

            if not h._ui_request_allowed():
                h._json(403, {"ok": False, "error": "forbidden_origin"})
                return
            _daily(
                h,
                200,
                lambda: weekly.write_summary(
                    core, data.get("week") or None, core._tz_offset(data.get("tz_offset_minutes"))
                ),
            )
            return

    if method == "PATCH":
        parts = path.split("/")
        if path.startswith("/v1/daily/") and len(parts) == 6 and parts[4] == "items":
            _daily(h, 200, lambda: core.set_daily_item_done(parts[3], parts[5], data))
            return

    h._json(404, {"ok": False, "error": "not_found"})
