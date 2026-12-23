"""Handbooks (ADR-135) under /v1/library/handbook. Source text goes to the allowed UI origin only."""

from __future__ import annotations

from typing import Any
from urllib.parse import unquote

from sai.runtime import handbook
from sai.runtime.routes._handler import Body, Handler, Qs

_STATUS = {
    "consent_mismatch": 409,
    "standing_off": 409,
    "standing_stopped": 409,
    "standing_uncovered": 409,
    "region_not_found": 404,
    "source_not_found": 404,
    "question_not_found": 404,
    "not_found": 404,
}


def _library_handbook_route(h: Handler, core: Any, method: str, path: str, qs: Qs, data: Body) -> None:
    """GET ""            what a target has: the plan of a run, the handbook, its versions, the last job
    POST ""           start a run, or go on with a stopped one (202)
    GET jobs/{id}     progress
    GET {id}          one stored version
    POST {id}/answers the person's answers to its questions
    """
    if not h._ui_request_allowed():
        h._json(403, {"ok": False, "error": "forbidden_origin"})
        return
    parts = [unquote(part) for part in path.removeprefix("/v1/library/handbook").strip("/").split("/") if part]
    result: dict[str, Any] | None = None
    done = 200
    if not parts:
        reorg = core.library_reorg
        reorg.router = core.router
        if method == "GET":
            body = {k: (qs.get(k) or [""])[0] for k in ("region_id", "source_ids", "language", "subject")}
            result = handbook.overview(core, reorg.route(), body)
        elif method == "POST":
            result, done = handbook.start(core, reorg.route(), data), 202
    elif method == "GET" and len(parts) == 2 and parts[0] == "jobs":
        job = handbook.get_job(core.library, parts[1])
        result = {"ok": True, "job": job} if job else {"ok": False, "error": "not_found"}
    elif method == "GET" and len(parts) == 1:
        found = handbook.by_id(core, parts[0])
        result = {"ok": True, "handbook": found} if found else {"ok": False, "error": "not_found"}
    elif method == "POST" and len(parts) == 2 and parts[1] == "answers":
        result = handbook.reply(core, parts[0], data.get("answers"))
    if result is None:
        result = {"ok": False, "error": "not_found"}
    h._json(done if result["ok"] else _STATUS.get(str(result["error"]), 400), result)
