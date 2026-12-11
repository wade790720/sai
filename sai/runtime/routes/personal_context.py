"""Personal context, the about-you note and the portrait: /v1/context, /v1/about-you, /v1/self."""

from __future__ import annotations

from typing import Any

from sai.errors import PersistenceError
from sai.runtime import about_you, self_document, self_portrait
from sai.runtime.core import SaiCore
from sai.runtime.personal_context import _CONFIRMATION_KEYS, PersonalContextProvenance
from sai.runtime.routes._handler import Body, Handler, Qs, _own_id


def _about_you_view(core: Any) -> dict[str, Any]:
    version = core.about_you.latest_version(core.workspace_id)
    return {
        "tenant_id": core.workspace_id,
        "note": version.view() if version else None,
        "reading_enabled": core.about_you.reading_enabled(core.workspace_id),
        "portrait_enabled": bool(core.about_you.setting(core.workspace_id, about_you.PORTRAIT_ENABLED)),
        "max_chars": about_you.MAX_CHARS,
    }


_MODEL_ONLY_PROVENANCE = frozenset(
    {PersonalContextProvenance.EXPLICIT_USER_STATEMENT.value, PersonalContextProvenance.FUTURE_INFERENCE_PROPOSAL.value}
)


def _about_you_note_put(h: Handler, core: Any, data: dict[str, Any]) -> None:
    """ADR-119: save the note; a stale base answers 409."""

    def save() -> dict[str, Any]:
        version, written = core.about_you.save(core.workspace_id, data.get("markdown"), data.get("base_version_id"))
        return {"written": written, "note": version.view() if version else None}

    _about_you_write(h, save)


def _about_you_settings_put(h: Handler, core: Any, data: dict[str, Any]) -> None:
    """ADR-119: chat reading of the note; ADR-120: Sai writing 「Sai 認識的你」. Each key sent is set."""

    def change() -> dict[str, Any]:
        keys = [k for k in (about_you.READING_ENABLED, about_you.PORTRAIT_ENABLED) if k in data]
        if not keys:
            raise about_you.NoteError(400, "setting_invalid")
        for key in keys:
            core.about_you.set_setting(core.workspace_id, key, data.get(key))
        return _about_you_view(core)

    _about_you_write(h, change)


def _portrait_post(h: Handler, core: Any, path: str, data: dict[str, Any]) -> None:
    """ADR-120: 立即更新 or the first open (202 while Sai writes), and the person's edits of one section."""
    rest = path[len("/v1/self/portrait/") :].split("/")
    tenant = core.workspace_id
    try:
        if rest == ["refresh"]:
            result = core.portrait.refresh(str(data.get("trigger") or ""), data.get("locale"))
            h._json(202 if result["started"] else 200, {"ok": True, **result})
            return
        if len(rest) == 2 and rest[0] == "sections":
            version = self_portrait.edit_section(core.portrait.store, tenant, rest[1], data)
        elif len(rest) == 3 and rest[0] == "sections" and rest[2] == "proposal":
            version = self_portrait.answer_proposal(core, tenant, rest[1], data)
        else:
            h._json(404, {"ok": False, "error": "not_found"})
            return
        h._json(200, {"ok": True, "portrait": self_portrait.view(core, tenant, version)})
    except self_portrait.PortraitError as exc:
        h._json(exc.status, exc.payload())
    except PersistenceError as exc:
        h._json(500, {"ok": False, "error": str(exc), "durable": False})


def _about_you_write(h: Handler, fn: Any) -> None:
    try:
        h._json(200, {"ok": True, **fn()})
    except about_you.NoteError as exc:
        h._json(exc.status, exc.payload())
    except PersistenceError as exc:
        h._json(500, {"ok": False, "error": str(exc), "durable": False})


def _get(h: Handler, core: SaiCore, path: str, qs: Qs, data: Body) -> None:
    if path == "/v1/about-you":
        h._json(200, {"ok": True, **_about_you_view(core)})
        return

    if path == "/v1/self/portrait":
        h._json(200, {"ok": True, **core.portrait.state()})
        return

    if path == "/v1/self/document":
        h._json(200, {"ok": True, "document": self_document.build_document(core)})
        return

    h._json(404, {"ok": False, "error": "not_found"})


def _post(h: Handler, core: SaiCore, path: str, qs: Qs, data: Body) -> None:
    if path == "/v1/context":
        # SAI-RESET-001: the Workspace is this runtime's own, never a client choice. A body naming
        # another Workspace is refused, not redirected.
        if str(data.get("workspace_id") or core.workspace_id) != core.workspace_id:
            h._json(400, {"ok": False, "error": "workspace_id does not match this runtime's active workspace"})
            return
        if data.get("metadata") is not None and not isinstance(data.get("metadata"), dict):
            h._json(400, {"ok": False, "error": "metadata must be an object"})
            return
        # Owner decision 2: model-only provenances are written by the world
        # router, never by a client. A hand-entered row cannot pose as one.
        if str(data.get("provenance") or "manual") in _MODEL_ONLY_PROVENANCE:
            h._json(400, {"ok": False, "error": "provenance is reserved for model-extracted items"})
            return
        try:
            item = core.personal_context.create(
                category=str(data.get("category") or "PREFERENCE"),
                title=str(data.get("title") or ""),
                content=str(data.get("content") or ""),
                origin=str(data.get("origin") or "DECLARED"),
                provenance=str(data.get("provenance") or "manual"),
                workspace_id=core.workspace_id,
                # F-B1: confirmation fields are written only by confirm(), never taken from a client
                metadata={k: v for k, v in (data.get("metadata") or {}).items() if k not in _CONFIRMATION_KEYS},
            )
        except PersistenceError as exc:
            # FOUNDATION-CORR-001 §11: a failed durable write never reports success.
            h._json(500, {"ok": False, "error": str(exc), "durable": False})
            return
        h._json(200, {"ok": True, "item": item.to_safe_dict()})
        return

    if path.startswith("/v1/self/portrait/"):
        _portrait_post(h, core, path, data)
        return

    h._json(404, {"ok": False, "error": "not_found"})


def _patch(h: Handler, core: SaiCore, path: str, qs: Qs, data: Body) -> None:
    if path.startswith("/v1/context/"):
        prefix = "/v1/context/"
        item_id = _own_id(core, core.personal_context, path[len(prefix) :])
        try:
            # WORLD-001A/D: reject and confirm are a human's governance decisions, never routed through
            # update_supersede.
            if data.get("reject") is True:
                item = core.personal_context.reject(item_id, reason=str(data.get("reason") or ""))
                if item is None:
                    h._json(404, {"ok": False, "error": "not_found"})
                    return
                h._json(200, {"ok": True, "item": item.to_safe_dict()})
                return
            if data.get("confirm") is True:
                item = core.personal_context.confirm(item_id)
                if item is None:
                    h._json(404, {"ok": False, "error": "not_found"})
                    return
                h._json(200, {"ok": True, "item": item.to_safe_dict()})
                return
            if all(data.get(k) is None for k in ("title", "content", "category", "metadata")):
                h._json(400, {"ok": False, "error": "nothing to edit"})
                return
            if data.get("metadata") is not None and not isinstance(data.get("metadata"), dict):
                h._json(400, {"ok": False, "error": "metadata must be an object"})
                return
            item = core.personal_context.update_supersede(
                item_id,
                title=data.get("title"),
                content=data.get("content"),
                category=data.get("category"),
                metadata=data.get("metadata"),
            )
            h._json(200, {"ok": True, "item": item.to_safe_dict()})
        except KeyError:
            h._json(404, {"ok": False, "error": "not_found"})
        except PersistenceError as exc:
            h._json(500, {"ok": False, "error": str(exc), "durable": False})
        return

    h._json(404, {"ok": False, "error": "not_found"})


def _delete(h: Handler, core: SaiCore, path: str, qs: Qs, data: Body) -> None:
    if path.startswith("/v1/context/"):
        prefix = "/v1/context/"
        item_id = _own_id(core, core.personal_context, path[len(prefix) :])
        try:
            item = core.personal_context.deactivate(item_id)
        except PersistenceError as exc:
            h._json(500, {"ok": False, "error": str(exc), "durable": False})
            return
        if item is None:
            h._json(404, {"ok": False, "error": "not_found"})
        else:
            h._json(200, {"ok": True, "item": item.to_safe_dict()})
        return

    h._json(404, {"ok": False, "error": "not_found"})


def handle(h: Handler, core: SaiCore, method: str, path: str, qs: Qs, data: Body) -> None:
    if method == "GET":
        _get(h, core, path, qs, data)
    elif method == "POST":
        _post(h, core, path, qs, data)
    elif method == "PATCH":
        _patch(h, core, path, qs, data)
    elif method == "DELETE":
        _delete(h, core, path, qs, data)
    else:
        h._json(404, {"ok": False, "error": "not_found"})
