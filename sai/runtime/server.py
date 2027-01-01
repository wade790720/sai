"""Local HTTP API for the Sai UI (RUNTIME-002, RUNTIME-003). It never returns an API key."""

from __future__ import annotations

import argparse
import os
import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import IO, Any, cast
from urllib.parse import parse_qs, urlparse

from sai import erase
from sai.knowledge.ingestion.stored import CollectionBusy
from sai.models import call_log, provider_settings, usage
from sai.models.route_health import RouteHealth
from sai.models.routing import ModelRouter
from sai.models.secrets import load_dotenv_once
from sai.paths import get_data_dir
from sai.runtime import retrieval_service
from sai.runtime.core import SaiCore
from sai.runtime.http_transport import _ALLOWED_ORIGINS, RuntimeTransport, _extra_origins, _runtime_ui_origins
from sai.runtime.knowledge_retriever import KnowledgeRetriever
from sai.runtime.personal_context import DEFAULT_WORKSPACE_ID
from sai.runtime.routes import (
    attachments,
    chat,
    claims,
    collections,
    daily,
    gdrive,
    knowledge,
    library,
    personal_context,
    research,
    settings,
    system,
)
from sai.runtime.routes._handler import Body, Handler, Qs, RouteFn
from sai.runtime.routes.collections import _activate_collection, _shelve_activated, finish_withdrawals
from sai.runtime.routes.settings import _model_sweep
from sai.runtime.stream import get_default_publisher
from sai.runtime.ui_static import UiFiles

UI_DIST = (
    Path(os.environ["SAI_UI_DIST"])
    if os.environ.get("SAI_UI_DIST")
    else Path(__file__).resolve().parents[2] / "ui" / "dist"
)

_CORE: SaiCore | None = None
_CORE_LOCK = threading.Lock()

_BOUND_PORT: int | None = None
_ERASE_PROBLEM = ""
_DATA_HOLD: IO[bytes] | None = None  # held for the process's life, so other starts see this runtime
_GDRIVE_OAUTH: Any | None = None


def _gdrive_oauth() -> Any:
    global _GDRIVE_OAUTH
    if _GDRIVE_OAUTH is None:
        from sai.connectors.gdrive import DriveOAuth

        _GDRIVE_OAUTH = DriveOAuth()
    return _GDRIVE_OAUTH


def _gdrive_adapter(core: Any) -> Any:
    from sai.cognition.universe import UniverseRef
    from sai.connectors.gdrive import DriveAdapter, DriveClient

    return DriveAdapter(DriveClient(_gdrive_oauth().access_token), owner=UniverseRef.for_workspace(core.workspace_id))


def _active_workspace_id() -> str:
    """One runtime serves one Workspace (FOUNDATION-CORR-001 §1). SAI_WORKSPACE_ID overrides it for an
    acceptance or demo run."""
    return os.environ.get("SAI_WORKSPACE_ID", "").strip() or DEFAULT_WORKSPACE_ID


def _build_core(prefer_mock: bool) -> SaiCore:
    pub = get_default_publisher(persist=True)
    workspace_id = _active_workspace_id()
    router = ModelRouter(
        settings=provider_settings.ProviderSettingsStore(provider_settings.default_path(), workspace_id=workspace_id),
        usage=usage.UsageLedger(usage.default_path(), workspace_id=workspace_id),
        # RUNTIME-SETTINGS-MODELS-002: route health survives a restart, so the model picker can say
        # which models work.
        health=RouteHealth(path=provider_settings.default_path().with_name("route_health.json")),
        calls=call_log.CallLog(call_log.default_path(), workspace_id=workspace_id),
    )
    core = SaiCore(
        router=router,
        prefer_mock=prefer_mock,
        development_mode=False,
        events=pub,
        persist_events=True,
        persist_outcomes=True,
        persist_conversations=True,
        persist_personal_context=True,
        persist_knowledge=True,
        # WORLD-001E: without it, Domain Signals, Candidates and Placements are lost on every restart.
        persist_world=True,
        # WORLD-001E.2: the cognition job ledger and its recovery state survive a restart.
        persist_cognition_jobs=True,
        persist_read_now=True,
        persist_reflex=True,
        persist_attachments=True,
        persist_research=True,
        persist_narratives=True,
        persist_about_you=True,
        persist_portrait=True,
        workspace_id=_active_workspace_id(),
    )
    # A withdrawal that fails again does not stop the start: every reader leaves out a file with the mark.
    finish_withdrawals(core)
    return core


def get_core() -> SaiCore:
    global _CORE
    with _CORE_LOCK:
        if _CORE is None:
            prefer_mock = os.environ.get("SAI_PREFER_MOCK", "0").strip().lower() in {
                "1",
                "true",
                "yes",
            }
            _CORE = _build_core(prefer_mock)
            # WORLD-001E.2: only the live server starts the workers. start() recovers stale
            # RUNNING jobs first, so a job orphaned by the last process is PENDING before the first request.
            _CORE.workers.start()
        return _CORE


class SaiRuntimeHandler(RuntimeTransport):
    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        if (self.headers.get("Origin") or "").startswith("chrome-extension://"):
            self._json(403, {"ok": False, "error": "forbidden_origin"})
            return
        response = UiFiles(UI_DIST).respond(self.path)
        if response is not None:
            self._write_ui(response)
            return
        qs = parse_qs(parsed.query)
        if path.startswith("/v1/connectors/gdrive/"):
            gdrive._gdrive_route(self, "GET", path, qs, {})
            return
        self._dispatch(get_core(), "GET", path, qs, {})

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        if self._reject_untrusted_mutation():
            return
        if path == "/v1/attachments":
            attachments._upload_attachment(self)
            return
        data = self._read_json(path)
        if data is None:
            return
        if path.startswith("/v1/connectors/gdrive/"):
            gdrive._gdrive_route(self, "POST", path, {}, data)
            return
        self._dispatch(get_core(), "POST", path, {}, data)

    def do_PATCH(self) -> None:
        if self._reject_untrusted_mutation():
            return
        path = urlparse(self.path).path
        data = self._read_json(path)
        if data is None:
            return
        self._dispatch(get_core(), "PATCH", path, {}, data)

    def do_PUT(self) -> None:
        path = urlparse(self.path).path
        about_you_put = {
            "/v1/about-you/note": personal_context._about_you_note_put,
            "/v1/about-you/settings": personal_context._about_you_settings_put,
        }.get(path)
        if about_you_put is not None:
            if self._reject_untrusted_mutation():
                return
            data = self._read_json(path)
            if data is not None:
                about_you_put(self, get_core(), data)
            return
        self.send_error(501, f"Unsupported method ({self.command!r})")

    def do_DELETE(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        if self._reject_untrusted_mutation():
            return
        if path.startswith("/v1/connectors/gdrive/"):
            gdrive._gdrive_route(self, "DELETE", path, {}, {})
            return
        if path == "/v1/data/erase":
            global _ERASE_PROBLEM
            erase.cancel(get_data_dir())
            _ERASE_PROBLEM = ""
            self._json(200, {"ok": True, "pending": False})
            return
        self._dispatch(get_core(), "DELETE", path, parse_qs(parsed.query), {})

    def _dispatch(self, core: SaiCore, method: str, path: str, qs: Qs, data: Body) -> None:
        """Hands the request to the module of its first segment after /v1/. Each module keeps the base
        if-order of its routes and ends in the same 404 as an unknown path."""
        route = _ROUTES.get(path.split("/")[2] if path.startswith("/v1/") else "")
        if route is None:
            self._json(404, {"ok": False, "error": "not_found"})
            return
        try:
            route(self, core, method, path, qs, data)
        except CollectionBusy as exc:
            self._json(exc.status, exc.payload())

    def _library_route(self, core: SaiCore, method: str, path: str, data: dict[str, Any] | None = None) -> None:
        library._library_route(self, core, method, path, data)


_ROUTES: dict[str, RouteFn] = {
    "changes": daily.handle,
    "letter": daily.handle,
    "reviews": daily.handle,
    "workspace": daily.handle,
    "attachments": attachments.handle,
    "chat": chat.handle,
    "cognition": chat.handle,
    "conversations": chat.handle,
    "events": chat.handle,
    "runs": chat.handle,
    "turns": chat.handle,
    "hints": chat.handle,
    "claims": claims.handle,
    "essence": claims.handle,
    "collections": collections.handle,
    "about-you": personal_context.handle,
    "context": personal_context.handle,
    "self": personal_context.handle,
    "data": system.handle,
    "runtime": system.handle,
    "status": system.handle,
    "first-run": settings.handle,
    "providers": settings.handle,
    "settings": settings.handle,
    "growth": knowledge.handle,
    "knowledge": knowledge.handle,
    "universe": knowledge.handle,
    "versions": knowledge.handle,
    "world": knowledge.handle,
    "library": library.handle,
    "research": research.handle,
}


def _alias_old_name(core: Any, rename: dict[str, Any] | None) -> str | None:
    """LIBRARY-REORG-001: the Owner accepted a rename, so the old name is a human-supplied alias."""
    from sai.knowledge.source_alias import HUMAN_SUPPLIED, SourceAliasError

    if not rename:
        return None
    try:
        return core.source_aliases.add(
            workspace_id=core.workspace_id,
            source_id=rename["source_id"],
            alias=rename["old_title"],
            actor="owner",
            supplied_by=HUMAN_SUPPLIED,
        ).alias
    except SourceAliasError:
        return None


def _alias_route(h: Handler, core: Any, library: Any, rest: str, data: dict[str, Any] | None) -> None:
    """POST /v1/library/sources/{id}/aliases: the one route where a person adds a name for a source."""
    from sai.knowledge.source_alias import HUMAN_SUPPLIED, SourceAliasError

    source_id = rest[: -len("/aliases")]
    if not source_id or "/" in source_id or "\\" in source_id:
        h._json(404, {"ok": False, "error": "not_found"})
        return
    alias = str((data or {}).get("alias") or "").strip()
    if not alias:
        h._json(400, {"ok": False, "error": "alias_required"})
        return
    # ADR-061: the client does not choose the supplier or the actor.
    known = source_id not in library.withdrawn_ids(core.workspace_id) and (
        library.head(source_id) is not None
        or any(s.id == source_id for s in core.knowledge.list_sources(scope_id=core.workspace_id))
    )
    if not known:
        h._json(404, {"ok": False, "error": "not_found"})
        return
    try:
        row = core.source_aliases.add(
            workspace_id=core.workspace_id,
            source_id=source_id,
            alias=alias,
            actor="user",
            supplied_by=HUMAN_SUPPLIED,
        )
    except SourceAliasError as exc:
        h._json(400, {"ok": False, "error": str(exc)})
        return
    h._json(200, {"ok": True, "alias": {"id": row.alias_id, "alias": row.alias, "source_id": row.source_id}})


def _alias_names(core: Any, source_id: str) -> list[str]:
    return [
        a.alias
        for a in core.source_aliases.list_for_source(
            workspace_id=core.workspace_id,
            source_id=source_id,
        )
    ]


def _knowledge_retriever(core: Any) -> KnowledgeRetriever:
    """The retriever chat turns use, so a search reads the tokens that one already holds."""
    return cast(KnowledgeRetriever, core.assembler.knowledge_retriever)


class _ExclusiveHTTPServer(ThreadingHTTPServer):
    """On Windows, SO_REUSEADDR lets a second process bind the same port and take requests;
    SO_EXCLUSIVEADDRUSE refuses that. POSIX keeps the usual reuse (TIME_WAIT only)."""

    allow_reuse_address = sys.platform != "win32"
    #: The stdlib lets 5 connections wait. Windows resets or refuses the next one, so its request gets no answer.
    request_queue_size = 128

    def server_bind(self) -> None:
        if sys.platform == "win32":
            import socket

            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def _erase_if_requested() -> str:
    """Delete before any store opens. Returns what is in the way, or "".

    Sai starts either way: the desktop app and vite discard this process's output,
    so the waiting page is the only place where the person can read the reason."""
    try:
        if erase.run_pending(get_data_dir()):
            print("All data was deleted, as requested in Settings.")
    except OSError as exc:
        return str(exc.filename or exc)
    return ""


def _open_data(port: int) -> None:
    """Makes this process the one Sai on its data, or ends it (ADR-161)."""
    global _ERASE_PROBLEM, _DATA_HOLD
    data_dir = get_data_dir()
    try:
        with erase.starting(data_dir):
            _DATA_HOLD = erase.hold(data_dir, port)
            _ERASE_PROBLEM = _erase_if_requested()
        return
    except erase.AlreadyOpen as first:
        port = first.port
        why = (
            f"Sai is already running on port {port} with the data in {data_dir}. "
            "Use that one, or close it and start Sai again. If it has no window, restart the computer. "
            f"If that does not help, check that Sai can write to the folder {data_dir.name}.runtimes beside the data."
        )
    except OSError as exc:
        port = 0
        why = f"Sai cannot tell whether another Sai uses the data in {data_dir}. In the way: {exc.filename or exc}"
    erase.say_refused(data_dir, port)
    print(why, file=sys.stderr)
    sys.exit(erase.EXIT_ALREADY_OPEN)


def serve(host: str = "127.0.0.1", port: int = 8787, *, prefer_mock: bool = False) -> None:
    global _CORE, _BOUND_PORT
    _BOUND_PORT = port
    load_dotenv_once()  # .env.local can set SAI_ROOT, which says where the data is
    _open_data(port)
    if _ERASE_PROBLEM:
        print(f"The data was not deleted. In the way: {_ERASE_PROBLEM}")
    _CORE = _build_core(prefer_mock)
    # WORLD-001E.2: serve() builds _CORE itself, so it starts the workers as get_core() does.
    _CORE.workers.start()
    httpd = _ExclusiveHTTPServer((host, port), SaiRuntimeHandler)
    if _CORE.router.config.get("startup_check", True) is not False:
        _model_sweep(_CORE.router).start()
    retrieval = retrieval_service.on_boot(getattr(_CORE.assembler, "hybrid_retriever", None), _CORE.workspace_id)
    lexical = getattr(_CORE.assembler, "knowledge_retriever", None)
    if lexical is not None:  # tokenizing the Library takes seconds: do it now, not inside the first question
        threading.Thread(
            target=lexical._indexed, args=(_CORE.workspace_id,), name="retrieval-warm", daemon=True
        ).start()
    print(f"Sai Core runtime listening on http://{host}:{port}")
    print(f"prefer_mock={prefer_mock}  (set provider via POST /v1/chat body)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
    finally:
        if _CORE is not None:
            _CORE.workers.stop()
        if retrieval is not None:
            retrieval.stop()
        httpd.server_close()


def main(argv: list[str] | None = None) -> int:
    from sai.paths import assert_isolated_root

    assert_isolated_root()  # TEST-ISOLATION-002: before any store is opened
    parser = argparse.ArgumentParser(description="Sai Core local runtime HTTP seam")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument(
        "--mock",
        action="store_true",
        help="Prefer MockProvider first (dev). Default is live-prefer.",
    )
    parser.add_argument(
        "--live-prefer",
        action="store_true",
        help="Prefer cloud providers first (default behavior)",
    )
    args = parser.parse_args(argv)
    prefer_mock = bool(args.mock) and not args.live_prefer
    serve(args.host, args.port, prefer_mock=prefer_mock)
    return 0


# Tests and the desktop shell import these names from server.
__all__ = [
    "_ALLOWED_ORIGINS",
    "SaiRuntimeHandler",
    "_activate_collection",
    "_extra_origins",
    "_runtime_ui_origins",
    "_shelve_activated",
    "get_core",
    "main",
    "serve",
]


if __name__ == "__main__":
    raise SystemExit(main())
