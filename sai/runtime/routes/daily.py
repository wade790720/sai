"""Weekly review, letter, changes, workspace and activity routes."""

from __future__ import annotations

from functools import partial
from typing import Any

from sai.errors import PersistenceError
from sai.knowledge.personal_only import personal_only
from sai.knowledge.requests_in_use import changes_in_use
from sai.runtime.core import SaiCore
from sai.runtime.local_dates import LocalDateError, tz_offset
from sai.runtime.routes._handler import Body, Handler, Qs


def _reply(h: Handler, code: int, fn: Any) -> None:
    try:
        result = fn()
    except LocalDateError as err:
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
                        readable=partial(changes_in_use, core.library),
                        shown=personal_only(core.library).changes,
                    ),
                },
            )
            return

        if path == "/v1/changes":
            from sai.changes import ChangeLogStore, count_kinds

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
            changes = personal_only(core.library).changes(result["changes"])
            h._json(200, {"ok": True, **result, "changes": changes, "counts": count_kinds(changes)})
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
            _reply(h, 200, lambda: weekly.weekly_view(core, (qs.get("week") or [""])[0] or None, offset))
            return

        if path == "/v1/workspace/together":
            offset = h._bounded_int(qs, "tz_offset_minutes", 0, -840, 840)
            if offset is None:
                h._json(400, {"ok": False, "error": "invalid_tz_offset"})
                return
            h._json(200, {"ok": True, **core.together(offset)})
            return

    if method == "POST":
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
                            shown=personal_only(core.library).changes,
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
            _reply(
                h,
                200,
                lambda: weekly.write_summary(core, data.get("week") or None, tz_offset(data.get("tz_offset_minutes"))),
            )
            return

    h._json(404, {"ok": False, "error": "not_found"})
