"""The Library under /v1/library: tree, sources, originals, refined documents, archive."""

from __future__ import annotations

import json
import os
import re
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlparse

from sai.connectors.web.extract import import_text_as_markdown, whole_page
from sai.errors import PersistenceError
from sai.knowledge.ingestion.damaged_records import damaged_records, remove_damaged
from sai.knowledge.ingestion.intake import PDF_CUT, PDF_EMPTY_PAGES
from sai.knowledge.ingestion.stored import CollectionBusy, CollectionError
from sai.knowledge.library_concepts import grown
from sai.knowledge.library_lineage import imported_at
from sai.knowledge.region_names import kept_regions
from sai.knowledge.same_file import CopiesChanged, possible_copies, same_text_in_use
from sai.models.egress import host_stays_here
from sai.runtime.core import SaiCore
from sai.runtime.http_transport import IMAGE_TYPES
from sai.runtime.routes._handler import Body, Handler, Qs
from sai.runtime.routes.collections import turn_off
from sai.runtime.routes.library_handbook import _library_handbook_route
from sai.runtime.routes.library_jobs import _library_reorg_route

_ORIGINAL_INLINE = {
    ".pdf": "application/pdf",
    **IMAGE_TYPES,
    ".txt": "text/plain; charset=utf-8",
    ".md": "text/plain; charset=utf-8",
    ".markdown": "text/plain; charset=utf-8",
}
PASSAGE_NEIGHBOURS = 2
#: How many missing files a header names, which has a size limit. The list in the ZIP has them all.
MISSING_NAMED = 10
#: The longest Markdown and the most table cells the source page draws (SAI-727, measured in Chromium).
MAX_DRAWN_CHARS = 300_000
MAX_DRAWN_CELLS = 15_000


def _library_original_file(core: Any, source_id: str) -> Any:
    collections = getattr(core, "collections", None)
    library = getattr(core, "library", None)
    if collections is None or library is None:
        return None
    source = library._find_source(source_id)
    if source is None:
        return None
    return collections.original(core.workspace_id, str(getattr(source, "uri", "") or ""))


def _library_original(h: Handler, core: Any, library: Any, source_id: str) -> None:
    """GET /v1/library/sources/{id}/original, for the allowed UI origin only. Anything but a PDF, an
    image or plain text downloads, so no script in an uploaded file runs with the app's origin."""
    if not h._ui_request_allowed():
        h._json(403, {"ok": False, "error": "forbidden_origin"})
        return
    if not source_id or "/" in source_id or "\\" in source_id or library.head(source_id) is None:
        h._json(404, {"ok": False, "error": "not_found"})
        return
    found = _library_original_file(core, source_id)
    if found is None:
        h._json(404, {"ok": False, "error": "original_not_stored"})
        return
    blob, name = found
    ext = os.path.splitext(name)[1].lower()
    ctype = _ORIGINAL_INLINE.get(ext)
    h._bytes(
        200,
        ctype or "application/octet-stream",
        blob.read_bytes(),
        filename=name,
        inline=bool(ctype),
        csp="default-src 'none'; sandbox",
    )


def _library_passage(h: Handler, library: Any, source_id: str, segment_id: str) -> None:
    """GET /v1/library/sources/{id}/passage?segment_id=: that stored segment between its neighbours, as text.
    A source can hold thousands of segments, so the rest is not sent. Source text goes to the allowed UI origin only."""
    if not h._ui_request_allowed():
        h._json(403, {"ok": False, "error": "forbidden_origin"})
        return
    if not library._visible(source_id):
        h._json(404, {"ok": False, "error": "not_found"})
        return
    rows = {str(row["id"]): row for row in (s if isinstance(s, dict) else vars(s) for s in library.segments(source_id))}
    if segment_id not in rows:
        h._json(404, {"ok": False, "error": "segment_not_found"})
        return
    ids = list(rows)
    at = ids.index(segment_id)
    near = ids[max(0, at - PASSAGE_NEIGHBOURS) : at + PASSAGE_NEIGHBOURS + 1]
    segments = [{"id": i, "text": rows[i]["text"], "page": rows[i].get("page")} for i in near]
    h._json(200, {"ok": True, "segments": segments})


def _staged_json(library: Any, source_id: str, name: str) -> dict[str, Any]:
    path = library._staged.file(source_id, name)
    if path is None:
        return {}
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def _too_big_to_draw(markdown: str) -> str:
    """Why the source page shows this Markdown as plain text: "length", "table" or "" for drawn.
    A drawn table fills every row to its header's width, so a small file can hold millions of cells."""
    if len(re.sub(r"data:image/[^\s)>]+", "", markdown)) > MAX_DRAWN_CHARS:  # a picture's data is not text to read
        return "length"
    cells = columns = 0
    for line in re.split(r"\r\n?|\n", markdown):
        if not line.strip(" \t>"):
            columns = 0
        elif "|" in line and "-" in line and not line.strip(" \t>:|-"):
            columns = max(columns, len(re.findall("-+", line)))  # as many as the header above has
        cells += columns
    return "table" if cells > MAX_DRAWN_CELLS else ""


def _library_text(h: Handler, core: Any, library: Any, source_id: str) -> None:
    """GET /v1/library/sources/{id}/text: the original as text, for the allowed UI origin only; it writes nothing.
    A text, Markdown or HTML upload comes from its stored bytes, HTML as Markdown; `kept_at_import` says those bytes
    are gone and this is what import kept, `hidden_text` says some of the HTML is text the page does not show, and
    `too_big_to_draw` says why Markdown or HTML comes as plain text instead.
    A PDF is always the text kept at import: `left_out` counts the header, footer, page number and menu lines import
    dropped, `cut` says it passed the reader's limit, and `pages_without_text` lists the pages nothing was read from
    (import records 50 at most)."""
    if not h._ui_request_allowed():
        h._json(403, {"ok": False, "error": "forbidden_origin"})
        return
    source = library._find_source(source_id) if library._visible(source_id) else None
    if source is None:
        h._json(404, {"ok": False, "error": "not_found"})
        return
    kind = str((getattr(source, "metadata", None) or {}).get("source_type") or "TEXT")
    html, from_bytes = kind == "HTML", kind in ("TEXT", "MARKDOWN", "HTML")
    body = {
        "ok": True,
        "format": "markdown" if html else kind.lower(),
        "left_out": 0,
        "cut": False,
        "pages_without_text": [],
        "kept_at_import": False,
        "hidden_text": False,
        "too_big_to_draw": "",
    }

    def answer(text: str, plain: str) -> None:
        if body["format"] == "markdown" and (why := _too_big_to_draw(text)):
            body.update(format="text", too_big_to_draw=why)
            text = plain
        h._json(200, {**body, "text": text})

    found = _library_original_file(core, source_id) if from_bytes else None
    if found is not None:
        stored = found[0].read_bytes().decode("utf-8")
        plain = stored
        if html:
            stored, plain, body["hidden_text"] = whole_page(stored)
        answer(stored, plain)
        return
    path = library._staged.file(source_id, "normalized.txt")
    text = path.read_text(encoding="utf-8") if path is not None else library._text(source_id)
    warnings = [str(w) for w in _staged_json(library, source_id, "manifest.json").get("warnings") or []]
    body["left_out"] = int(_staged_json(library, source_id, "boilerplate.json").get("removed_lines") or 0)
    body["cut"] = any(w.startswith(PDF_CUT) for w in warnings)
    empty = next((w for w in warnings if PDF_EMPTY_PAGES in w), "")  # a scan's says "scanned" before it
    body["pages_without_text"] = [int(n) for n in re.findall(r"\d+", empty)]
    body["kept_at_import"] = from_bytes
    answer(import_text_as_markdown(text) if html else text, text)


def _library_archive_zip(h: Handler, export: Any) -> None:
    if not h._ui_request_allowed():
        h._json(403, {"ok": False, "error": "forbidden_origin"})
        return
    data, missing = export.zip_bytes()
    told = {
        "count": len(missing),
        "files": [name for name, _record in missing[:MISSING_NAMED]],
        "records": sorted({record for _name, record in missing if record})[:MISSING_NAMED],
        "originals": sum(not record for _name, record in missing),
    }
    h._bytes(
        200,
        "application/zip",
        data,
        filename="Sai-archive-incomplete.zip" if missing else "Sai-archive.zip",
        csp="default-src 'none'; sandbox",
        headers={"X-Sai-Missing": quote(json.dumps(told, ensure_ascii=False))} if missing else None,
    )


def _damaged_records(h: Handler, core: SaiCore, library: Any, method: str, data: Body) -> None:
    """GET names them. POST {file, confirm: true} removes one with its documents."""
    if method == "POST":
        if data.get("confirm") is not True:
            h._json(400, {"ok": False, "error": "confirm_required"})
            return
        try:
            if not remove_damaged(core.collections, library, str(data.get("file") or "")):
                h._json(404, {"ok": False, "error": "not_found"})
                return
        except CollectionError as exc:
            h._json(exc.status, exc.payload())
            return
    elif method != "GET":
        h._json(405, {"ok": False, "error": "method"})
        return
    h._json(200, {"ok": True, "records": damaged_records(core.collections, library)})


def _ticked(data: Body | None) -> list[str]:
    """`same` in the body of a delete or a 停用: the PDFs from Google Drive that the person says are the same file."""
    same = (data or {}).get("same") or []
    if not isinstance(same, list):
        raise CopiesChanged
    return [str(sid) for sid in same]


def _library_route(h: Handler, core: Any, method: str, path: str, data: dict[str, Any] | None = None) -> None:
    """KNOWLEDGE-LIBRARY-001. This Workspace only; another Workspace's id is not found."""
    library = getattr(core, "library", None)
    if library is None:
        h._json(404, {"ok": False, "error": "not_found"})
        return
    export = getattr(library, "archive_export", None)
    if path in ("/v1/library/archive", "/v1/library/archive.zip"):
        if export is None:
            h._json(404, {"ok": False, "error": "not_found"})
            return
        if method == "GET" and path == "/v1/library/archive.zip":
            _library_archive_zip(h, export)
            return
        if method == "GET" and path == "/v1/library/archive":
            h._json(200, {"ok": True, **export.status()})
            return
        if method == "POST" and path == "/v1/library/archive":
            body = data or {}
            enabled = body.get("enabled")
            folder = body.get("path") if "path" in body else None
            try:
                status = export.update(
                    enabled=None if enabled is None else bool(enabled),
                    path=None if folder is None else str(folder),
                )
            except ValueError:
                h._json(400, {"ok": False, "error": "path"})
                return
            h._json(200, {"ok": True, **status})
            return
        h._json(405, {"ok": False, "error": "method"})
        return
    if path == "/v1/library/damaged-records":
        _damaged_records(h, core, library, method, data or {})
        return
    if method == "GET" and path == "/v1/library":
        tree = library.tree()
        from sai.runtime import refine as refine_mod

        refine_mod.add_region_counts(library, tree["groups"])
        unnamed = kept_regions(library)
        for group in tree["groups"]:
            if group["region_id"] is not None:
                group["name_from_personal"] = group["region_id"] in unnamed
        unread = library.unread(library.workspace_id).ids
        h._json(200, {"ok": True, **tree, "unread_files": [f"{cid}.json" for cid in unread]})
        return
    if path == "/v1/library/refined/as-is":
        from sai.runtime import refine as refine_mod

        ids = (data or {}).get("source_ids")
        if method != "POST":
            h._json(405, {"ok": False, "error": "method"})
            return
        if not isinstance(ids, list) or not ids or not all(isinstance(i, str) for i in ids):
            h._json(400, {"ok": False, "error": "source_ids"})
            return
        h._json(200, refine_mod.mark_many(library, [i for i in ids if library._visible(i)]))
        return
    if path.startswith("/v1/library/refined/") and method == "DELETE":
        from sai.runtime import refine as refine_mod

        refined_id = unquote(path[len("/v1/library/refined/") :]).strip("/")
        result = (
            refine_mod.delete(library, refined_id)
            if refined_id and "/" not in refined_id
            else {"ok": False, "error": "not_found"}
        )
        h._json(200 if result.get("ok") else 404, result)
        return
    if path.startswith("/v1/library/refined/"):
        from sai.runtime import refine as refine_mod

        refined_id = unquote(path[len("/v1/library/refined/") :]).strip("/")
        if method != "GET" or not refined_id or "/" in refined_id or "\\" in refined_id:
            h._json(
                404 if method == "GET" else 405, {"ok": False, "error": "not_found" if method == "GET" else "method"}
            )
            return
        found = refine_mod.by_id(library, refined_id)
        refined_source = str(
            ((found or {}).get("sources") or [{}])[0].get("id") or (found or {}).get("source_id") or ""
        )
        if found is None or not library._visible(refined_source):
            h._json(404, {"ok": False, "error": "not_found"})
            return
        concepts, _others = grown(library, refined_source, library._find_source(refined_source))
        h._json(200, {"ok": True, "refined": {**found, "concepts": concepts}})
        return
    if path.startswith(
        (
            "/v1/library/reorganize",
            "/v1/library/proposals",
            "/v1/library/grants",
            "/v1/library/jobs",
            "/v1/library/auto-growth",
            "/v1/library/retrieval",
        )
    ):
        _library_reorg_route(h, core, method, path, data or {})
        return
    qs = parse_qs(urlparse(h.path).query)
    if path == "/v1/library/handbook" or path.startswith("/v1/library/handbook/"):
        _library_handbook_route(h, core, method, path, qs, data or {})
        return
    if method == "GET" and path == "/v1/library/sources":
        # LIB-IDEAL-005: the Library's own search, cross-language through QueryRewriter, not Runtime retrieval.
        from sai.knowledge.library_search import search_sources

        region_id = (qs.get("region_id") or [""])[0]
        q = (qs.get("q") or [""])[0]
        # A query can call a paid model through QueryRewriter, so another site may not ask one.
        if q.strip() and not h._ui_request_allowed():
            h._json(403, {"ok": False, "error": "forbidden_origin"})
            return
        rewriter = getattr(getattr(core, "assembler", None), "query_rewriter", None)
        search = search_sources(library, region_id=region_id, q=q, rewriter=rewriter)
        items = search.sources
        want_active = (qs.get("active") or [""])[0].strip().lower()
        if want_active in ("1", "true", "yes", "active"):
            items = [row for row in items if row.get("active")]
        elif want_active in ("0", "false", "shelf", "inactive"):
            items = [row for row in items if not row.get("active")]
        from sai.runtime import refine as refine_mod

        flags = refine_mod.source_flags(library, [str(row.get("id") or "") for row in items])
        for row in items:
            row["refined"] = flags.get(str(row.get("id") or ""))
        h._json(
            200,
            {
                "ok": True,
                "count": len(items),
                "sources": items,
                "search": search.as_meta(),
            },
        )
        return
    prefix = "/v1/library/sources/"
    if not path.startswith(prefix):
        h._json(404, {"ok": False, "error": "not_found"})
        return
    rest = unquote(path[len(prefix) :])
    if rest.endswith("/delete"):
        source_id = rest[: -len("/delete")]
        if not source_id or "/" in source_id or "\\" in source_id:
            h._json(404, {"ok": False, "error": "not_found"})
            return
        if method == "POST" and (data or {}).get("confirm") is not True:
            h._json(400, {"ok": False, "error": "confirm_required"})
            return
        try:
            result = library.delete(source_id, _ticked(data)) if method == "POST" else library.delete_impact(source_id)
        except CopiesChanged:
            h._json(409, {"ok": False, "error": "copies_changed"})
            return
        except CollectionBusy as exc:
            h._json(exc.status, exc.payload())
            return
        except PersistenceError as exc:
            h._json(500, {"ok": False, "error": str(exc), "durable": False})
            return
        if result is None:
            h._json(404, {"ok": False, "error": "not_found"})
            return
        if method == "POST" and not result["already_deleted"] and not result.get("deleted"):
            h._json(500, {"ok": False, "error": "nothing_deleted"})
            return
        h._json(200, {"ok": True, **result})
        return
    if method == "POST" and rest.endswith("/deactivate"):
        source_id = rest[: -len("/deactivate")]
        if library.head(source_id) is None:
            h._json(404, {"ok": False, "error": "not_found"})
            return
        try:
            turn_off(core, source_id, _ticked(data))
        except CopiesChanged:
            h._json(409, {"ok": False, "error": "copies_changed"})
            return
        h._json(200, {"ok": True, "source_id": source_id, "off": True})
        return
    if method == "POST" and rest.endswith("/region"):
        source_id = rest[: -len("/region")]
        if not source_id or "/" in source_id or "\\" in source_id:
            h._json(404, {"ok": False, "error": "not_found"})
            return
        try:
            moved = library.move_to_region(source_id, str((data or {}).get("region_id") or "").strip())
        except ValueError as exc:
            h._json(404 if str(exc) == "region_not_found" else 400, {"ok": False, "error": str(exc)})
            return
        except PersistenceError as exc:
            h._json(500, {"ok": False, "error": str(exc), "durable": False})
            return
        if moved is None:
            h._json(404, {"ok": False, "error": "not_found"})
            return
        h._json(200, {"ok": True, **moved})
        return
    if method == "POST" and rest.endswith("/title"):
        source_id = rest[: -len("/title")]
        if not source_id or "/" in source_id or "\\" in source_id:
            h._json(404, {"ok": False, "error": "not_found"})
            return
        try:
            result = library.rename(source_id, str((data or {}).get("title") or ""))
        except ValueError as exc:
            h._json(400, {"ok": False, "error": str(exc)})
            return
        if result is None:
            h._json(404, {"ok": False, "error": "not_found"})
            return
        old = result["old_title"]
        alias = h.srv._alias_old_name(core, {"source_id": source_id, "old_title": old}) if old else None
        h._json(200, {"ok": True, "shelf": result["shelf"], "alias": alias})
        return
    if method == "POST" and rest.endswith("/aliases"):
        h.srv._alias_route(h, core, library, rest, data)
        return
    if rest.endswith("/refine"):
        from sai.runtime import refine as refine_mod

        source_id = rest[: -len("/refine")]
        reorg = getattr(core, "library_reorg", None)
        if not source_id or "/" in source_id or "\\" in source_id or library.head(source_id) is None or reorg is None:
            h._json(404, {"ok": False, "error": "not_found"})
            return
        reorg.router = getattr(core, "router", None)
        route = reorg.route()
        if method == "GET":
            h._json(
                200,
                {
                    "ok": True,
                    "preview": refine_mod.preview(library, reorg.router, route, source_id),
                    "result": refine_mod.saved(library, source_id),
                },
            )
            return
        if method != "POST":
            h._json(405, {"ok": False, "error": "method"})
            return
        opened = {"view": "src", "id": source_id}
        try:
            body = data or {}
            if body.get("standing") is True:
                from sai.runtime import standing_runs

                result = standing_runs.refine(
                    core.auto_growth, source_id, force=bool(body.get("force")), override=body.get("override") is True
                )
            else:
                result = refine_mod.respond(library, reorg.router, route, source_id, body)
        except Exception:
            core.note_job("refine", False, source_id, opened)
            raise
        if result.get("status") in ("SUCCEEDED", "PARTIAL", "FAILED"):
            core.note_job("refine", result["status"] != "FAILED", source_id, opened)
        status = {
            "consent_required": 400,
            "consent_mismatch": 409,
            "already_running": 409,
            "standing_off": 409,
            "standing_stopped": 409,
            "standing_uncovered": 409,
            "taken_away": 409,
            "no_model": 400,
            "no_text": 400,
            "not_found": 404,
        }.get(str(result.get("error")), 200)
        h._json(status, result)
        return
    if method == "GET" and rest.endswith("/original"):
        _library_original(h, core, library, rest[: -len("/original")])
        return
    if method == "GET" and rest.endswith("/text"):
        _library_text(h, core, library, rest[: -len("/text")])
        return
    if method == "GET" and rest.endswith("/passage"):
        segment_id = (qs.get("segment_id") or [""])[0]
        _library_passage(h, library, rest[: -len("/passage")], segment_id)
        return
    if method == "GET" and "/" not in rest:
        detail = library.page(rest)
        if detail is None:
            h._json(404, {"ok": False, "error": "not_found"})
            return
        try:
            stored = _library_original_file(core, rest)
            name = stored[1] if stored is not None else ""
        except CollectionBusy:  # the page opens, and the original can be asked for again
            name = str(library._find_source(rest).uri)
        detail["original"]["file"] = bool(name)
        ext = os.path.splitext(name)[1].lower()
        detail["original"]["markdown"] = ext in {".md", ".markdown"}
        off = library.off_ids()
        detail["maybe_copies"] = [
            {
                "id": sid,
                "title": library.display_title(sid),
                "off": sid in off,
                "imported_at": imported_at(library._find_source(sid), library._current(sid)),
            }
            for sid in possible_copies(library, rest)
        ]
        detail["same_text"] = [
            {
                "id": sid,
                "title": library.display_title(sid),
                "imported_at": imported_at(library._find_source(sid), library._current(sid)),
            }
            for sid in same_text_in_use(library, rest)
        ]
        detail["aliases"] = h.srv._alias_names(core, rest)
        detail["auto_growth"] = core.auto_growth.source_view(rest)
        # An image source's text, its route and the model's description, which the page shows apart (ADR-048).
        ocr = (getattr(library._find_source(rest), "metadata", None) or {}).get("ocr")
        detail["ocr"] = (
            {
                **ocr,
                "local": host_stays_here(ocr.get("provider"), ocr.get("egress_host")),
                "text": library._text(rest).strip(),
            }
            if isinstance(ocr, dict)
            else None
        )
        h._json(200, {"ok": True, "source": detail})
        return
    h._json(404, {"ok": False, "error": "not_found"})


def handle(h: Handler, core: SaiCore, method: str, path: str, qs: Qs, data: Body) -> None:
    if method == "GET" and (path == "/v1/library" or path.startswith("/v1/library/")):
        h._library_route(core, "GET", path)
        return

    if method == "POST" and path.startswith("/v1/library/"):
        h._library_route(core, "POST", path, data)
        return

    if method == "DELETE" and path.startswith("/v1/library/refined/"):
        h._library_route(core, "DELETE", path)
        return

    h._json(404, {"ok": False, "error": "not_found"})
