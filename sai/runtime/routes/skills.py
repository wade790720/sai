"""Skills under /v1/skills."""

from __future__ import annotations

from typing import Any

from sai.errors import PersistenceError
from sai.runtime.core import SaiCore
from sai.runtime.routes._handler import Body, Handler, Qs
from sai.runtime.skills import SkillError


def _skill(h: Handler, code: int, fn: Any) -> None:
    try:
        result = fn()
    except SkillError as err:
        h._json(err.status, {"ok": False, "error": err.code})
        return
    except PersistenceError as err:
        h._json(500, {"ok": False, "error": str(err), "durable": False})
        return
    h._json(code, {"ok": True, **result})


def _skill_get(h: Handler, core: Any, path: str) -> None:
    """GET /v1/skills/{id}[/export|/trial]."""
    rest = path[len("/v1/skills/") :]
    skill_id, _, action = rest.partition("/")
    if action == "export":
        try:
            sk = core.skills.get(skill_id, core.workspace_id)
            from sai.runtime.skills import export_zip

            body = export_zip(sk.name, core.skills.files(skill_id, core.workspace_id))
        except SkillError as err:
            h._json(err.status, {"ok": False, "error": err.code})
            return
        h.send_response(200)
        h.send_header("Content-Type", "application/zip")
        h.send_header("Content-Disposition", f'attachment; filename="{sk.name}.zip"')
        h.send_header("X-Content-Type-Options", "nosniff")
        h.send_header("Cache-Control", "private, no-store")
        h._cors()
        h.send_header("Content-Length", str(len(body)))
        h._send_connection_header()
        h.end_headers()
        h.wfile.write(body)
        h._finish_response_lifecycle()
        return
    if action == "trial":
        _skill(h, 200, lambda: {"skill_id": skill_id, "cases": core.skill_trial(skill_id)})
        return
    if action:
        h._json(404, {"ok": False, "error": "not_found"})
        return
    _skill(h, 200, lambda: {"skill": core.skills.get(skill_id, core.workspace_id).view()})


def handle(h: Handler, core: SaiCore, method: str, path: str, qs: Qs, data: Body) -> None:
    if method == "GET":
        if path == "/v1/skills":
            rows = core.skills.list(core.workspace_id)
            h._json(200, {"ok": True, "count": len(rows), "skills": [s.summary() for s in rows]})
            return

        if path.startswith("/v1/skills/"):
            _skill_get(h, core, path)
            return

    if method == "POST":
        if path == "/v1/skills/import":
            _skill(h, 201, lambda: {"skill": core.skill_import(data).view()})
            return

        if path == "/v1/skills/draft":
            _skill(h, 200, lambda: core.skill_draft(data.get("pattern_id")))
            return

        if path == "/v1/skills":
            _skill(h, 201, lambda: {"skill": core.skill_create(data).view()})
            return

        if path.startswith("/v1/skills/") and path.endswith("/install") and path.count("/") == 4:
            skill_id = path[len("/v1/skills/") : -len("/install")]
            _skill(
                h,
                200,
                lambda: {"skill": core.skills.set_status(skill_id, core.workspace_id, "ENABLED", install=True).view()},
            )
            return

    if method == "PATCH" and path.startswith("/v1/skills/") and path.count("/") == 3:
        enabled = data.get("enabled")
        if not isinstance(enabled, bool):
            h._json(400, {"ok": False, "error": "enabled_must_be_boolean"})
            return
        _skill(
            h,
            200,
            lambda: {
                "skill": core.skills.set_status(
                    path[len("/v1/skills/") :], core.workspace_id, "ENABLED" if enabled else "DISABLED"
                ).view()
            },
        )
        return

    if method == "DELETE" and path.startswith("/v1/skills/") and path.count("/") == 3:
        _skill(
            h,
            200,
            lambda: {
                "skill": core.skills.set_status(path[len("/v1/skills/") :], core.workspace_id, "DELETED").summary()
            },
        )
        return

    h._json(404, {"ok": False, "error": "not_found"})
