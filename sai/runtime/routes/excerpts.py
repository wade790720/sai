"""Highlights under /v1/highlights."""

from __future__ import annotations

from typing import Any, cast

from sai.cognition.candidates import RevisionConflict
from sai.errors import PersistenceError
from sai.runtime.core import SaiCore
from sai.runtime.excerpts import ExcerptError
from sai.runtime.routes._handler import Body, Handler, Qs


def _excerpt_write(h: Handler, code: int, fn: Any) -> None:
    core = h.srv.get_core()
    try:
        exc = fn()
    except RevisionConflict as err:
        h._json(409, {"ok": False, "error": "revision_conflict", "current_revision": err.current_revision})
        return
    except ExcerptError as err:
        h._json(err.status, {"ok": False, "error": err.code})
        return
    except PersistenceError as err:
        h._json(500, {"ok": False, "error": str(err), "durable": False})
        return
    h._json(code, {"ok": True, "excerpt": core.excerpt_view(exc)})


def handle(h: Handler, core: SaiCore, method: str, path: str, qs: Qs, data: Body) -> None:
    if method == "GET" and path == "/v1/highlights":
        raw = (qs.get("limit") or ["100"])[0]
        if not (raw.isascii() and raw.isdecimal()) or not 1 <= int(raw) <= 500:
            h._json(400, {"ok": False, "error": "invalid_limit"})
            return
        rows = core.excerpts.list(
            workspace_id=core.workspace_id,
            thread_id=(cast("list[str | None] | None", qs.get("thread_id")) or [None])[0],
            concept_ref=(cast("list[str | None] | None", qs.get("concept_ref")) or [None])[0],
            limit=int(raw),
        )
        labels = core.growth.known_concepts()
        h._json(200, {"ok": True, "count": len(rows), "items": [core.excerpt_view(e, labels) for e in rows]})
        return

    if method == "POST":
        if path == "/v1/highlights/suggest":
            try:
                h._json(200, {"ok": True, **core.suggest_excerpt(data)})
            except ExcerptError as err:
                h._json(err.status, {"ok": False, "error": err.code})
            return

        if path == "/v1/highlights":
            _excerpt_write(h, 201, lambda: core.create_excerpt(data))
            return

    if method == "PATCH" and path.startswith("/v1/highlights/"):
        _excerpt_write(h, 200, lambda: core.update_excerpt(path[len("/v1/highlights/") :], data))
        return

    if method == "DELETE" and path.startswith("/v1/highlights/"):
        raw = (qs.get("expected_revision") or [""])[0]
        _excerpt_write(
            h,
            200,
            lambda: core.excerpts.delete(
                path[len("/v1/highlights/") :],
                workspace_id=core.workspace_id,
                expected_revision=int(raw) if raw.isascii() and raw.isdecimal() else None,
            ),
        )
        return

    h._json(404, {"ok": False, "error": "not_found"})
