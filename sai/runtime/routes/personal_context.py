"""Personal context, the about-you note and the portrait: /v1/context, /v1/about-you, /v1/self."""

from __future__ import annotations

import posixpath
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from sai.errors import PersistenceError
from sai.knowledge.claims import ClaimError
from sai.knowledge.ingestion.collection import IMAGE_EXT, CollectionError
from sai.knowledge.ingestion.collection_paths import clean_path
from sai.runtime import about_you, limit_marks, self_document, self_portrait
from sai.runtime.core import SaiCore
from sai.runtime.http_transport import IMAGE_TYPES
from sai.runtime.personal_context import (
    _CONFIRMATION_KEYS,
    MARKED_BY_PERSON,
    PersonalContextProvenance,
    body_limit_mark,
)
from sai.runtime.routes._handler import Body, Handler, Qs, _own_id

LIMIT_MARKS = "/v1/context/limit-marks"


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
            trigger = str(data.get("trigger") or "")
            # Only a press has a line on the screen. One that names no hosts agreed to none.
            hosts = (data.get("egress_hosts") or []) if trigger == "button" else None
            result = core.portrait.refresh(trigger, data.get("locale"), hosts)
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


def _style_target(item: Any) -> tuple[str, str] | None:
    """The item's own collection id and image path, or None.

    Only metadata written at import counts. A path that could leave the collection
    is None, and so is anything that is not an image.
    """
    meta = getattr(item, "metadata", None) or {}
    if meta.get("source") != "collection_intake":
        return None
    raw_path, collection_id = meta.get("collection_path"), meta.get("collection_id")
    if not isinstance(raw_path, str) or not isinstance(collection_id, str):
        return None
    if not collection_id.startswith("col_") or "/" in collection_id or "\\" in collection_id:
        return None
    try:
        path = clean_path(raw_path)
    except CollectionError:
        return None
    ext = posixpath.splitext(path)[1].lower()
    if ext not in IMAGE_EXT or ext not in IMAGE_TYPES:
        return None
    return collection_id, path


def _style_file(core: SaiCore, item: Any) -> tuple[str, Path | None, str]:
    """('', blob, filename) for this item's image. 'not_found' or 'image_missing' otherwise.

    The blob is the collection file stored at metadata.collection_path. A caller-supplied
    path or sha never reaches here.
    """
    target = _style_target(item)
    collections = getattr(core, "collections", None)
    if target is None or collections is None:
        return "not_found", None, ""
    collection_id, path = target
    found = collections.original(core.workspace_id, f"collection:{collection_id}/{path}")
    if found is None:
        return "image_missing", None, ""
    blob, name = found
    if posixpath.splitext(name)[1].lower() not in IMAGE_TYPES or not blob.is_file():
        return "image_missing", None, ""
    return "", blob, name


def _send_image(h: Handler, blob: Path, name: str) -> None:
    ext = posixpath.splitext(name)[1].lower()
    try:
        body = blob.read_bytes()
    except OSError:
        h._json(404, {"ok": False, "error": "image_missing"})
        return
    h._bytes(200, IMAGE_TYPES[ext], body, filename=name, inline=True)


def _context_image(h: Handler, core: SaiCore, item_id: str, qs: Qs) -> None:
    """GET /v1/context/{id}/image. The allowed UI origin only, and only that item's image.

    A query, another id, or a path that is not the stored collection_path is refused.
    The bytes go to the page. No model reads them.
    """
    if not h._ui_request_allowed():
        h._json(403, {"ok": False, "error": "forbidden_origin"})
        return
    if qs or not item_id or "/" in item_id or "\\" in item_id or item_id in {".", ".."}:
        h._json(400 if qs else 404, {"ok": False, "error": "rejected" if qs else "not_found"})
        return
    owned = _own_id(core, core.personal_context, item_id)
    item = core.personal_context.get(owned) if owned else None
    if item is None:
        h._json(404, {"ok": False, "error": "not_found"})
        return
    error, blob, name = _style_file(core, item)
    if error or blob is None:
        h._json(404, {"ok": False, "error": error or "not_found"})
        return
    _send_image(h, blob, name)


def _image_item_id(path: str) -> str | None:
    """The id in /v1/context/{id}/image, or None when this request is not that route.

    An empty string means the route matched and the id is not usable.
    """
    prefix, suffix = "/v1/context/", "/image"
    if not (path.startswith(prefix) and path.endswith(suffix) and len(path) > len(prefix) + len(suffix)):
        return None
    item_id = unquote(path[len(prefix) : -len(suffix)])
    if "/" in item_id or "\\" in item_id:
        return ""
    return item_id


def _limit_marks(h: Handler, core: SaiCore, method: str, path: str, data: Body) -> None:
    """GET: what marking the older entries would send (no model call), the marks that wait for the person and the newest
    run. POST: start a run under that consent. GET /{run}: the run. POST /{run}/cancel: stop it."""
    store, rest = core.personal_context, [p for p in path[len(LIMIT_MARKS) :].split("/") if p]
    try:
        if not rest and method == "GET":
            h._json(200, {"ok": True, **limit_marks.state(store, core.router, core.workspace_id)})
        elif not rest:
            h._json(202, {"ok": True, "job": limit_marks.start(store, core.router, core.workspace_id, data)})
        else:
            found = None
            if len(rest) == 1 and method == "GET":
                found = limit_marks.job(store, rest[0])
            elif rest[1:] == ["cancel"] and method == "POST":
                found = limit_marks.cancel(store, rest[0])
            h._json(200 if found else 404, {"ok": True, "job": found} if found else {"ok": False, "error": "not_found"})
    except ClaimError as exc:
        h._json(exc.status, exc.payload())


def _get(h: Handler, core: SaiCore, path: str, qs: Qs, data: Body) -> None:
    if path == LIMIT_MARKS or path.startswith(f"{LIMIT_MARKS}/"):
        _limit_marks(h, core, "GET", path, data)
        return

    image_id = _image_item_id(path)
    if image_id is not None:
        _context_image(h, core, image_id, qs)
        return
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
    if path == LIMIT_MARKS or path.startswith(f"{LIMIT_MARKS}/"):
        _limit_marks(h, core, "POST", path, data)
        return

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
        limit = data.get("body_limit")
        if limit is not None and not isinstance(limit, bool):
            h._json(400, {"ok": False, "error": "body_limit must be true or false"})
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
                body_limit=None if limit is None else body_limit_mark(limit, MARKED_BY_PERSON),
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
                shown = data.get("body_limit_shown")
                if shown is not None and not isinstance(shown, bool):
                    h._json(400, {"ok": False, "error": "body_limit_shown must be true, false or null"})
                    return
                item = core.personal_context.confirm(item_id, limit_shown=shown)
                if item is None:
                    h._json(404, {"ok": False, "error": "not_found"})
                    return
                h._json(200, {"ok": True, "item": item.to_safe_dict()})
                return
            if data.get("body_limit") is not None or list(data) == ["body_limit"]:
                if len(data) > 1 or not isinstance(data["body_limit"], bool | None):
                    h._json(400, {"ok": False, "error": "body_limit is true, false or null and is changed alone"})
                    return
                item = core.personal_context.mark_body_limit(item_id, data["body_limit"], by=MARKED_BY_PERSON)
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
