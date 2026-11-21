"""Minimal local HTTP seam for Sai Core UI (RUNTIME-002 / RUNTIME-003).

Browser → local Sai backend → SaiCore → ModelRouter
Events: GET /v1/events  GET /v1/events?run_id=…  GET /v1/runs/{id}/summary

Never exposes API keys. Stdlib only (no FastAPI dependency).
"""

from __future__ import annotations

import argparse
import email.errors
import gzip
import json
import logging
import os
import re
import secrets
import sys
import threading
import time
from pathlib import Path
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from urllib.parse import quote, unquote

from sai.attachments import AttachmentError
from sai.models.model_catalog import ModelCatalog
from sai.runtime import about_you, data_compat, domain_names, http_input, retrieval_service, self_document, self_portrait, turns
from sai.runtime.ui_static import UiFiles, UiResponse
from typing import Any, Optional
from urllib.parse import parse_qs, urlparse

from sai.errors import AmbiguousReferenceError, PersistenceError
from sai.knowledge.ingestion.quality import is_low_quality
from sai.knowledge.models import KnowledgeScope, KnowledgeScopeKind
from sai.knowledge.workspace_store import (
    WorkspaceKnowledgeError,
    archive_promoted_bundle,
    promote_bundle,
    safe_scope_dir,
)
from sai.models import call_log, provider_settings, usage
from sai.models.provider_keys import control_view, enabled_forced_by, list_key_status, remove_keys, save_keys
from sai.models.route_health import RouteHealth
from sai.models.routing import ModelRouter
from sai.models.secrets import scrub_secrets
from sai.cognition.candidates import RevisionConflict
from sai.cognition.growth_engine import GrowthOutcome
from sai.runtime.capture import EXTENSION_ORIGIN, CaptureError
from sai.runtime.core import SaiCore, research_summary
from sai.runtime.excerpts import ExcerptError
from sai.runtime.daily import DailyError
from sai.runtime.skills import SkillError
from sai.runtime.read_now import youtube_transcript_setting
from sai.runtime.world_reset import WorldResetError
from sai.runtime.knowledge_retriever import KnowledgeRetriever
from sai.runtime.personal_context import _CONFIRMATION_KEYS, DEFAULT_WORKSPACE_ID, PersonalContextProvenance
from sai.runtime.safe_source import outward, safe_url
from sai.runtime.schema import SaiRequest, SelectedContext
from sai.runtime.stream import get_default_publisher

UI_DIST = Path(os.environ["SAI_UI_DIST"]) if os.environ.get("SAI_UI_DIST") else Path(__file__).resolve().parents[2] / "ui" / "dist"

_CORE: Optional[SaiCore] = None
_CORE_LOCK = threading.Lock()
_HEADER_BLOCK_DEFECTS = (email.errors.MissingHeaderBodySeparatorDefect, email.errors.FirstHeaderLineIsContinuationDefect)
_RAW_FIELD_NAME = re.compile(rb"[!#$%&'*+\-.^_`|~0-9A-Za-z]+")
_BARE_CR = re.compile(rb"\r(?!\n)")


class _LineTap:
    """Records the header lines the stdlib reads (http.client.parse_headers
    only calls readline), so the raw block can be checked after parsing."""

    def __init__(self, fp: Any) -> None:
        self.fp = fp
        self.lines: list[bytes] = []

    def readline(self, *args: Any) -> bytes:
        line = self.fp.readline(*args)
        self.lines.append(line)
        return line

    def __getattr__(self, name: str) -> Any:
        return getattr(self.fp, name)


def _raw_header_block_ok(request_line: bytes, lines: list[bytes]) -> bool:
    """No NUL, no bare CR; every field line is token ':' value (obs-fold
    continuation lines, which start with SP/HTAB, keep the stdlib handling)."""
    for raw in [request_line, *lines]:
        if b"\0" in raw or _BARE_CR.search(raw):
            return False
    for raw in lines:
        if raw in (b"\r\n", b"\n", b"") or raw[:1] in (b" ", b"\t"):
            continue
        name, sep, _ = raw.partition(b":")
        if not sep or not _RAW_FIELD_NAME.fullmatch(name):
            return False
    return True


_HEADER_TOKEN = re.compile(r"[!#$%&'*+\-.^_`|~0-9A-Za-z]+")  # RFC 9110 field-name token
_BOUND_PORT: Optional[int] = None
_GDRIVE_OAUTH: Optional[Any] = None  # LIVING-002B: one DriveOAuth per process, built on first use


def _gdrive_oauth() -> Any:
    global _GDRIVE_OAUTH
    if _GDRIVE_OAUTH is None:
        from sai.connectors.gdrive import DriveOAuth

        _GDRIVE_OAUTH = DriveOAuth()
    return _GDRIVE_OAUTH


def _gdrive_adapter(core: Any) -> Any:
    """Tests replace this with an adapter over a fake Drive client."""
    from sai.cognition.universe import UniverseRef
    from sai.connectors.gdrive import DriveAdapter, DriveClient

    return DriveAdapter(DriveClient(_gdrive_oauth().access_token), owner=UniverseRef.for_workspace(core.workspace_id))


def _active_workspace_id() -> str:
    """Which Workspace this runtime process serves — one runtime, one active
    Workspace (FOUNDATION-CORR-001 §1 convention). Override for a dedicated
    acceptance/demo run without touching workspace.local-default; defaults
    unchanged for ordinary local use."""
    return os.environ.get("SAI_WORKSPACE_ID", "").strip() or DEFAULT_WORKSPACE_ID

# Localhost-only trust model (FOUNDATION-CORR-001 §18): this server binds to
# 127.0.0.1 by default and is meant only for a local UI dev server talking to
# it from the browser. No accounts/auth — that boundary is enforced by never
# binding beyond loopback, not by CORS. CORS here only controls which *browser
# page origins* may read responses; it is not an authentication mechanism.
def _extra_origins(raw: str) -> frozenset[str]:
    """SAI_ALLOWED_ORIGINS: comma-separated page origins (scheme://host[:port])
    added to the defaults, for a UI served from another origin. Anything that is
    not a bare http(s) origin is dropped. The Host check below is separate."""
    out: set[str] = set()
    for item in raw.split(","):
        origin = item.strip().rstrip("/").lower()
        p = urlparse(origin)
        if p.scheme in ("http", "https") and p.netloc and "@" not in p.netloc and not (p.path or p.query or p.fragment):
            out.add(origin)
    return frozenset(out)


_ALLOWED_ORIGINS = frozenset({"http://localhost:5173", "http://127.0.0.1:5173"}) | _extra_origins(
    os.environ.get("SAI_ALLOWED_ORIGINS", "")
)
# SEC-HTTP-HOST-001: the only Host names this runtime answers to (bare, or
# with the runtime's own port). Anything else is a DNS-rebinding name.
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "[::1]"})
# uri-host [":" port] (RFC 3986 §3.2.2, RFC 9112 §3.2). An empty port is refused.
_AUTHORITY = re.compile(
    r"(?:\[[0-9A-Za-z:._~!$&'()*+,;=-]+\]|(?:[A-Za-z0-9._~!$&'()*+,;=-]|%[0-9A-Fa-f]{2})*)(?::[0-9]+)?"
)


def _runtime_ui_origins(port: int) -> frozenset[str]:
    suffix = "" if port == 80 else f":{port}"
    return frozenset(f"http://{host}{suffix}" for host in _LOOPBACK_HOSTS)


def _first_run_view(core: Any) -> dict[str, Any]:
    """The first-run flow is needed only for a Workspace that never finished it and holds nothing yet."""
    tenant = core.workspace_id
    done = core.router.settings.first_run_done(tenant)
    empty = (not core.library.list_sources() and not core.personal_context.has_any(tenant)
             and not core.list_threads(limit=1))
    return {"ok": True, "tenant_id": tenant, "done": done, "empty": empty, "needed": empty and not done}


def _read_now_view(core: SaiCore) -> dict[str, Any]:
    on, source = youtube_transcript_setting(core.router.settings)
    return {"ok": True, "youtube_model_transcript": on, "source": source,
            "active": bool(core.read_now.model_transcript)}


def _build_core(prefer_mock: bool) -> SaiCore:
    """The one place the live runtime's core is built. `serve()` and the
    post-key-save rebuild used to each carry a copy, and the copies drifted:
    provider settings were wired into one and not the other."""
    pub = get_default_publisher(persist=True)
    # The live runtime is the one router that reads and writes the
    # person's provider settings and usage ledger; every other router
    # (tests, CLI) keeps them in memory.
    workspace_id = _active_workspace_id()
    router = ModelRouter(
        settings=provider_settings.ProviderSettingsStore(provider_settings.default_path(), workspace_id=workspace_id),
        usage=usage.UsageLedger(usage.default_path(), workspace_id=workspace_id),
        # RUNTIME-SETTINGS-MODELS-002: what each model last did survives a
        # restart, so the model picker can say which ones work.
        health=RouteHealth(path=provider_settings.default_path().with_name("route_health.json")),
        calls=call_log.CallLog(call_log.default_path(), workspace_id=workspace_id),
    )
    return SaiCore(
        router=router,
        prefer_mock=prefer_mock,
        development_mode=False,
        events=pub,
        persist_events=True,
        persist_memory=True,
        persist_outcomes=True,
        persist_reviews=True,
        persist_proposals=True,
        persist_conversations=True,
        persist_personal_context=True,
        persist_knowledge=True,
        # WORLD-001E: found missing during heavy-use readiness testing —
        # without this, Domain Signals/Candidates/Placements lived only in
        # this process's memory and were silently destroyed on every
        # restart, even though world.enabled=true implies they should
        # survive like every other Personal World store does.
        persist_world=True,
        # WORLD-001E.2: same class of gap as persist_world above, caught
        # before it shipped this time — without this, the cognition job
        # ledger would exist only in memory and every job's phase-level
        # recovery state (the whole point of this ticket) would vanish on
        # every restart.
        persist_cognition_jobs=True,
        # RUNTIME-CHAT-002: provenance of every link read (data/connectors/read_now/).
        persist_read_now=True,
        persist_reflex=True,
        # RUNTIME-CHAT-003A: data/attachments/ (gitignored).
        persist_attachments=True,
        persist_research=True,
        persist_excerpts=True,
        persist_capture=True,
        persist_daily=True,
        persist_skills=True,
        persist_narratives=True,
        persist_about_you=True,
        persist_portrait=True,
        workspace_id=_active_workspace_id(),
    )


_MODEL_CATALOG = ModelCatalog()


def _about_you_view(core: Any) -> dict[str, Any]:
    version = core.about_you.latest_version(core.workspace_id)
    return {"tenant_id": core.workspace_id, "note": version.view() if version else None,
            "reading_enabled": core.about_you.reading_enabled(core.workspace_id),
            "portrait_enabled": bool(core.about_you.setting(core.workspace_id, about_you.PORTRAIT_ENABLED)),
            "max_chars": about_you.MAX_CHARS}


def _config_models(name: str) -> list[str]:
    from sai.paths import load_models_config

    return list(((load_models_config().get("providers") or {}).get(name) or {}).get("known_models") or [])


def _model_sweep(router: Any) -> Any:
    """The router's background model check; it lists the same models the picker shows."""
    sweep = getattr(router, "model_sweep", None)
    if sweep is None:
        from sai.models.model_sweep import ModelSweep

        sweep = router.model_sweep = ModelSweep(
            router, lambda name, p: _MODEL_CATALOG.view(name, p, _config_models(name))["models"]
        )
    return sweep
_MODEL_ONLY_PROVENANCE = frozenset({PersonalContextProvenance.EXPLICIT_USER_STATEMENT.value,
                                    PersonalContextProvenance.FUTURE_INFERENCE_PROPOSAL.value})


def get_core() -> SaiCore:
    global _CORE
    with _CORE_LOCK:
        if _CORE is None:
            # Prefer real providers. The live core does not fall back to mock;
            # that rescue stays on the CLI (development_mode=True there).
            prefer_mock = os.environ.get("SAI_PREFER_MOCK", "0").strip().lower() in {
                "1",
                "true",
                "yes",
            }
            _CORE = _build_core(prefer_mock)
            # WORLD-001E.2: the live server is the ONLY caller that ever starts
            # a CognitionWorker — a SaiCore built anywhere else (tests, CLI)
            # never does, by design (see CognitionWorker's own docstring). This
            # also runs the worker's crash-recovery pass (stale RUNNING -> PENDING)
            # synchronously, before this function returns, so any job orphaned
            # by a previous process is already visible as PENDING by the time
            # the first request after a restart is served.
            _CORE.cognition_worker.start()
        return _CORE


def _store_state(stats: dict[str, Any], *, count_key: str) -> dict[str, Any]:
    """One store's health from the stats it already reports. `OFF` = not
    persisting, `DEGRADED` = it skipped lines or failed writes."""
    persistent = bool(stats.get("persistent", True))
    state = "OFF" if not persistent else ("DEGRADED" if stats.get("degraded") else "OK")
    return {"state": state, "count": int(stats.get(count_key) or 0)}


def _own_id(core: SaiCore, store: Any, record_id: str) -> str:
    """CORE-WORKSPACE-READ-ISOLATION-001: a foreign-workspace id is handled
    exactly like an id that does not exist ("" never does)."""
    record = store.get(record_id)
    return record_id if record is not None and record.workspace_id == core.workspace_id else ""


def _system_view(core: SaiCore) -> dict[str, Any]:
    """What the 3D board shows about the processes and stores behind Sai.

    Assembled from stats the runtime already keeps - it starts no work, so a
    poll every few seconds costs a handful of dict reads.
    """
    from datetime import datetime, timezone

    from sai.runtime.heartbeat import read_loop_status

    st = core.safe_status()
    ident = dict(st.get("runtime_identity") or {})
    started = ident.get("started_at")
    uptime = None
    try:
        uptime = round((datetime.now(timezone.utc) - datetime.fromisoformat(str(started))).total_seconds())
    except (TypeError, ValueError):
        pass

    hist = dict(st.get("runtime_history") or {})
    events_state = "DEGRADED" if hist.get("degraded") or hist.get("history_persistence_degraded") else "OK"
    stores = [
        {"id": "conversations", **_store_state(st.get("conversations") or {}, count_key="messages")},
        {"id": "memory", **_store_state(st.get("memory_store") or {}, count_key="records")},
        {"id": "personal", **_store_state(st.get("personal_context") or {}, count_key="active_items")},
        {"id": "knowledge", **_store_state(st.get("workspace_knowledge") or {}, count_key="bundles")},
        {"id": "events", "state": events_state, "count": int(hist.get("runs_indexed") or 0)},
    ]

    growth = core.growth
    candidates = 0
    last_growth = None
    try:
        candidates = len(growth.list_candidates())
        recent = growth.recent_events(1)
        last_growth = (recent[0].get("recorded_at") if recent else None)
    except Exception:  # noqa: BLE001 - a store hiccup must not blank the board
        pass
    stores.append(
        {
            "id": "candidates",
            "state": "OK" if growth.enabled else "OFF",
            "count": candidates,
        }
    )

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "runtime": {
            "state": "UP",
            "pid": ident.get("pid"),
            "started_at": started,
            "uptime_s": uptime,
            "port": _BOUND_PORT,
            "git_commit": ident.get("git_commit"),
        },
        "loop": read_loop_status(),
        "stores": stores,
        "growth": {"enabled": bool(growth.enabled), "last_event_at": last_growth},
    }


def reset_core() -> None:
    """Drop SaiCore so the next request rebuilds ModelRouter with fresh secrets.

    WORLD-001E.2: stop the outgoing core's CognitionWorker first — its
    background thread holds a reference to THIS core object specifically
    (core.growth/core.world/core.domain_formation), so an orphaned worker
    left running against a core that get_core() no longer returns would
    keep processing jobs through stores the rest of the process has
    already moved on from. In-flight job state is untouched: stopping the
    worker just pauses polling, it never marks anything FAILED, and the
    next get_core() call starts a fresh worker whose own recovery pass
    picks up any job the old worker left RUNNING.
    """
    global _CORE
    if _CORE is not None:
        _CORE.cognition_worker.stop()
    _CORE = None


class SaiRuntimeHandler(BaseHTTPRequestHandler):
    server_version = "SaiRuntime/0.1"
    # RUNTIME-NET-001 / ADR-052: HTTP/1.1 + Content-Length keep-alive is the
    # supported loopback contract on Windows. Keep-alive is allowed ONLY when
    # this request's body boundary is known and fully consumed — otherwise
    # unread body bytes are parsed as the next request (request smuggling).
    protocol_version = "HTTP/1.1"
    # Idle wait for the next request on a keep-alive socket (and for the first
    # request line). Prevents orphaned worker threads when a peer goes quiet.
    timeout = 30
    _DRAIN_MAX_BYTES = 64 * 1024
    _DRAIN_DEADLINE_S = 0.2
    # SEC-HTTP-OVERSIZE-DELIVERY-001: bounded lingering close. ON by default since
    # Owner decision 3 (ADR-052 amendment 2026-10-19); SAI_HTTP_LINGERING_CLOSE=0 turns it off.
    # On: after a closing response, discard what the peer still sends until
    # its EOF or a cap, so the stdlib's shutdown(SHUT_WR)+close() finds an
    # empty receive buffer and Windows does not RST away the 413/501 reply.
    # The drain runs BEFORE our FIN: a loopback filter on this host aborts
    # the flow on our FIN while the client is still mid-sendall.
    # Owner decision 3: default ON after the 40-run TCP, resource, close and smuggling gates passed
    # (TASK02 verification round 3). Any value other than "1" (e.g. "0") turns it off.
    LINGER_ON_REFUSAL = os.environ.get("SAI_HTTP_LINGERING_CLOSE", "1") == "1"
    _LINGER_MAX_BYTES = 1024 * 1024  # 4x json_body_bytes: a blasted oversize JSON body fits
    _LINGER_DEADLINE_S = 2.0
    _LINGER_IDLE_S = 0.5  # per recv: a silent peer releases the thread here, not at the deadline

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A003
        return

    def _ui_origin_allowed(self, origin: str | None) -> bool:
        if origin is None:
            return False
        if origin in _ALLOWED_ORIGINS:
            return True
        authority = self.headers.get("Host", "").lower()
        port = self.server.server_address[1]
        if port == 80 and authority.endswith(":80"):
            authority = authority[:-3]
        return origin == f"http://{authority}" and origin in _runtime_ui_origins(port)

    def _ui_request_allowed(self) -> bool:
        origin = self.headers.get("Origin")
        if origin is not None:
            return self._ui_origin_allowed(origin)
        return self.command == "GET" and self.headers.get("Sec-Fetch-Site") == "same-origin"

    def _write_ui(self, response: UiResponse, *, head_only: bool = False) -> None:
        self.send_response(response.status)
        self.send_header("Content-Type", response.content_type)
        self.send_header("Content-Length", str(len(response.body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self._send_connection_header()
        self.end_headers()
        if not head_only:
            self.wfile.write(response.body)
        self._finish_response_lifecycle()

    def _cors(self) -> None:
        origin = self.headers.get("Origin")
        # Reject arbitrary Origin by default — only echo back an explicitly
        # allowed local UI origin. A request with no Origin header (curl,
        # server-to-server) is unaffected either way; CORS is enforced by
        # browsers, not by this server refusing the request itself.
        # M5: the paired extension only on /v1/capture/*, only after the capture check passed.
        capture_ok = self.__dict__.pop("_capture_cors", False)
        if self._ui_origin_allowed(origin) or (origin and self._capture_cors_ok(origin, capture_ok)):
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, PATCH, DELETE, OPTIONS")
        # X-Sai-Filename: the upload's display name (RUNTIME-CHAT-003A). Being
        # a non-safelisted header, it also forces a CORS preflight.
        self.send_header("Access-Control-Allow-Headers",
                         "Content-Type, X-Sai-Filename, X-Sai-Capture-Token, X-Sai-Collection, X-Sai-Path, X-Sai-Source")

    def _capture_cors_ok(self, origin: str, capture_ok: bool) -> bool:
        """A preflight has no token: it may pass for the paired origin (or, for
        pair/complete, any well-formed extension origin). A real response
        passes only when the capture route set the flag."""
        path = urlparse(self.path).path
        if not path.startswith("/v1/capture/"):
            return False
        if self.command != "OPTIONS":
            return capture_ok
        if path == "/v1/capture/pair/complete":
            return bool(EXTENSION_ORIGIN.fullmatch(origin))
        core = get_core()
        pair = core.capture.pairing(core.workspace_id)
        return pair is not None and origin == pair["extension_origin"]

    def log_error(self, format: str, *args: Any) -> None:  # noqa: A003
        return

    def handle_one_request(self) -> None:
        """Serve one request; keep the socket only after a safe body boundary.

        RUNTIME-NET-001: on this Windows loopback, HTTP/1.0 close-per-request
        races as WinError 10054. Keep-alive with Content-Length is the supported
        path — but ONLY when this request's body was fully consumed (or there
        was no body). Refusing before/during a body read and then keeping the
        socket open lets unread bytes become the next request (smuggling /
        CSRF bypass of the F11 Origin guard).

        Empty raw_requestline (client EOF / idle timeout) must terminate —
        restoring keep-alive there busy-loops the worker (003E).
        """
        # Clear so a prior keep-alive request line cannot mask EOF/timeout.
        self.raw_requestline = b""
        self._force_close = False
        self._body_fully_consumed = False
        self._response_started = False
        try:
            super().handle_one_request()
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            self.close_connection = True
            return
        except Exception:  # noqa: BLE001 — SAI-487: a route bug answers 500, never a dropped socket
            logging.getLogger(__name__).exception(
                "unhandled error in %s %s", getattr(self, "command", "?"), urlparse(getattr(self, "path", "")).path
            )
            # Handler state is unknown (body may be unread): answer once if nothing went out yet, then close.
            self._force_close = True
            self.close_connection = True
            # Headers still buffered never reached the socket (send_response before end_headers).
            if getattr(self, "_headers_buffer", None) or not self._response_started:
                try:
                    self._send_internal_error()
                except Exception:  # noqa: BLE001 — the socket is gone; the log line above is the record
                    pass
            return

        # Peer closed (FIN / SHUT_WR) or idle TimeoutError inside the base
        # handler left raw_requestline empty — terminate this connection.
        if not self.raw_requestline:
            self.close_connection = True
            return

        if not self._want_keepalive():
            self.close_connection = True
            return

        if self.protocol_version >= "HTTP/1.1":
            self.close_connection = False

    def _send_internal_error(self) -> None:
        """The SAI-487 500, built from request headers only: route state, _cors included, may be what raised."""
        self._headers_buffer = []  # drop a buffered, unsent status line so exactly one goes out
        body = json.dumps({"ok": False, "error": "internal_error"}).encode("utf-8")
        self.send_response(500)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        origin = self.headers.get("Origin")
        if self._ui_origin_allowed(origin):
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.send_header("Content-Length", str(len(body)))
        self._send_connection_header()
        self.end_headers()
        self.wfile.write(body)
        self._finish_response_lifecycle()

    def handle_expect_100(self) -> bool:
        # RC2 review D2: the stdlib calls this inside parse_request, before the
        # header-block and Host checks. Send no 100 Continue for a request those
        # checks will refuse; parse_request then sends the final error.
        tap_lines = getattr(self.rfile, "lines", None)
        header_bad = (
            any(isinstance(d, _HEADER_BLOCK_DEFECTS) for d in self.headers.defects)
            or not all(_HEADER_TOKEN.fullmatch(k) for k in self.headers.keys())
            or (tap_lines is not None and not _raw_header_block_ok(self.raw_requestline, tap_lines))
        )
        if header_bad or self._host_refusal() is not None:
            return True
        return super().handle_expect_100()

    def _host_refusal(self) -> Optional[tuple[int, str]]:
        """(status, reason) when Host or the request target must be refused."""
        # The stdlib parser joins a continuation line into the value, keeping its CRLF.
        if any("\n" in value for value in self.headers.values()):
            return 400, "Obsolete line folding"
        hosts = self.headers.get_all("Host") or []
        if len(hosts) > 1 or (not hosts and self.request_version >= "HTTP/1.1"):
            return 400, "Missing or duplicate Host"
        authorities = [host.strip(" \t") for host in hosts]
        # RFC 9112 §3.2.2: an absolute-form target's authority is authoritative,
        # so it must pass the same allow-list (Host is checked too). Only
        # origin-form ("/...") and asterisk-form ("*") are served otherwise.
        if not self.path.startswith("/") and self.path != "*":
            try:
                target = urlparse(self.path)
            except ValueError:
                return 400, "Invalid request target"
            if target.scheme not in ("http", "https") or not target.netloc or "@" in target.netloc:
                return 400, "Invalid request target"
            authorities.append(target.netloc)
        if not all(_AUTHORITY.fullmatch(authority) for authority in authorities):
            return 400, "Invalid Host"
        if not all(self._host_allowed(authority) for authority in authorities):
            return 421, "Misdirected Request"
        return None

    def _host_allowed(self, value: str) -> bool:
        host = value.strip().lower()
        if host in _LOOPBACK_HOSTS:
            return True
        port = getattr(self.server, "server_address", (None, None))[1]
        return port is not None and host in {f"{name}:{port}" for name in _LOOPBACK_HOSTS}

    def _client_wants_close(self) -> bool:
        try:
            return (self.headers.get("Connection") or "").lower() == "close"
        except Exception:
            return False

    def _body_boundary_safe(self) -> bool:
        """True only when nothing remains unread for this request's body.

        Keep-alive requires either no body (no Content-Length / length 0, and
        no Transfer-Encoding) or a valid Content-Length whose bytes were all
        read into the application. Invalid / duplicate / conflicting length
        headers and any Transfer-Encoding are unsafe.
        """
        if getattr(self, "_body_fully_consumed", False):
            return True
        try:
            headers = self.headers
        except Exception:
            return False
        if headers.get("Transfer-Encoding"):
            return False
        values = headers.get_all("Content-Length") if hasattr(headers, "get_all") else None
        if values is not None and len(values) > 1:
            return False
        raw = headers.get("Content-Length")
        if raw is None:
            return True
        stripped = raw.strip()
        if stripped == "":
            return False
        if not http_input._ascii_digits(stripped):
            return False
        return int(stripped) == 0

    def _want_keepalive(self) -> bool:
        if getattr(self, "_force_close", False):
            return False
        if self._client_wants_close():
            return False
        return self._body_boundary_safe()

    def parse_request(self) -> bool:
        # Request-smuggling guard. The stdlib email parser stops at a malformed
        # header line (e.g. "X-Bad : y") and drops every later header,
        # Content-Length included; it silently drops an empty name (": y"); and
        # it splits a line at a bare CR, so "X-A: a\rContent-Length: 9" injects a
        # header. So the raw bytes are checked: NUL or a bare CR anywhere in the
        # request line or header block, or a field line whose name is not an
        # RFC 9110 token (empty included) -> 400 + close, before dispatch.
        tap = _LineTap(self.rfile)
        self.rfile = tap
        try:
            if not super().parse_request():
                return False
        finally:
            self.rfile = tap.fp
        # Only header-structure defects: a multipart Content-Type with no body
        # also records (harmless) multipart defects.
        broken = any(isinstance(d, _HEADER_BLOCK_DEFECTS) for d in self.headers.defects)
        if broken or not _raw_header_block_ok(self.raw_requestline, tap.lines) or not all(
            _HEADER_TOKEN.fullmatch(k) for k in self.headers.keys()
        ):
            self.send_error(400, "Bad header block")
            return False
        # SEC-HTTP-HOST-001: refuse a bad Host / request target before any dispatch.
        refusal = self._host_refusal()
        if refusal is not None:
            self.send_error(*refusal)
            return False
        return True

    def send_response_only(self, code: int, message: Optional[str] = None) -> None:
        self._response_started = True  # a reply went out: the lingering close may follow
        super().send_response_only(code, message)

    def send_error(self, code: int, message: Optional[str] = None, explain: Optional[str] = None) -> None:
        # A request line the stdlib could not parse leaves request_version at
        # HTTP/0.9, and the error then goes out with no status line or framing.
        # Always answer as a framed HTTP/1.1 response (status, Content-Length).
        if self.request_version == "HTTP/0.9":
            self.request_version = "HTTP/1.1"
        super().send_error(code, message, explain)

    def send_header(self, keyword: str, value: str) -> None:
        # SEC-HTTP-CONNECTION-CLOSE-001: a response that says Connection: close
        # (stdlib send_error: 400/414/431/501/505) ends the connection —
        # handle_one_request must not reopen it from a body-less boundary or
        # from the previous request's stale headers. Any comma-separated token
        # equal to "close" (optional SP/HTAB, any case) latches; nothing later
        # in this request clears the latch.
        super().send_header(keyword, value)
        if keyword.lower() == "connection" and any(
            token.strip(" \t").lower() == "close" for token in str(value).split(",")
        ):
            self._force_close = True

    def _send_connection_header(self) -> None:
        if self._want_keepalive():
            self.send_header("Connection", "keep-alive")
        else:
            self.send_header("Connection", "close")
            self.close_connection = True

    def _drain_unread_body(self) -> None:
        """Discard a bounded amount of leftover request bytes. Never parse them.

        Softens Windows RST races when we must close with unread data still in
        the socket buffer after an early refusal. Correctness (no smuggling)
        wins over delivering the error body.
        """
        try:
            sock = self.connection
            previous = sock.gettimeout()
        except Exception:
            return
        try:
            sock.settimeout(self._DRAIN_DEADLINE_S)
            deadline = time.monotonic() + self._DRAIN_DEADLINE_S
            total = 0
            while total < self._DRAIN_MAX_BYTES and time.monotonic() < deadline:
                chunk = self.rfile.read1(min(65536, self._DRAIN_MAX_BYTES - total))
                if not chunk:
                    break
                total += len(chunk)
        except Exception:
            pass
        finally:
            try:
                sock.settimeout(previous)
            except Exception:
                pass

    def finish(self) -> None:
        super().finish()  # response flushed; rfile/wfile closed, socket still open
        # Only after a response we sent on a connection we decided to close.
        # Peer EOF / idle timeout (before or inside the headers) sent nothing:
        # nothing to deliver, nothing to drain.
        if (self.LINGER_ON_REFUSAL and self.raw_requestline and getattr(self, "_response_started", False)
                and not self._want_keepalive()):
            self._linger_close()

    def _linger_close(self) -> int:
        """Read-and-discard from the raw socket until peer EOF, _LINGER_MAX_BYTES,
        _LINGER_DEADLINE_S in total or _LINGER_IDLE_S without a byte. rfile is
        already closed, so the bytes cannot reach the request parser. Returns
        the byte count."""
        total = 0
        try:
            sock = self.connection
            deadline = time.monotonic() + self._LINGER_DEADLINE_S
            while total < self._LINGER_MAX_BYTES:
                left = deadline - time.monotonic()
                if left <= 0:
                    break
                sock.settimeout(min(left, self._LINGER_IDLE_S))
                chunk = sock.recv(min(65536, self._LINGER_MAX_BYTES - total))
                if not chunk:
                    break
                total += len(chunk)
        except Exception:
            pass
        return total

    def _finish_response_lifecycle(self) -> None:
        """After writing a response: drain+close when keep-alive is not safe."""
        if self._want_keepalive():
            return
        self._drain_unread_body()
        self.close_connection = True

    def _mark_body_consumed(self) -> None:
        self._body_fully_consumed = True

    def _accepts_gzip(self) -> bool:
        for part in self.headers.get("Accept-Encoding", "").lower().split(","):
            name, _, params = part.partition(";")
            if name.strip() == "gzip":
                q = params.strip().removeprefix("q=")
                try:
                    return not q or float(q) > 0
                except ValueError:
                    return False
        return False

    def _settings_not_saved(self, exc: OSError) -> None:
        # SAI-485: a refused or failed providers.json write answers with a reason, never a dropped connection.
        reason = "unreadable_file_not_kept" if isinstance(exc, provider_settings.UnreadableNotKept) else "write_failed"
        self._json(500, {"ok": False, "error": "settings_not_saved", "reason": reason})

    def _json(self, code: int, payload: dict[str, Any], *, scrub: bool = True, gzip_ok: bool = False) -> None:
        # SEC-SOURCE-PATH-001: the one outward boundary — any url/uri that is
        # not an http(s) link (a local path, file:, javascript:…) leaves as null,
        # including records stored before the catalog stopped carrying paths.
        # scrub=False only for the one response that hands out a capture token (M5).
        body = json.dumps(outward(scrub_secrets(payload) if scrub else payload), ensure_ascii=False,
                          default=str).encode("utf-8")
        compressed = gzip_ok and self._accepts_gzip()
        if compressed:
            body = gzip.compress(body, compresslevel=6, mtime=0)
        try:
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            if gzip_ok:
                self.send_header("Vary", "Accept-Encoding")
            if compressed:
                self.send_header("Content-Encoding", "gzip")
            self._cors()
            self.send_header("Content-Length", str(len(body)))
            self._send_connection_header()
            self.end_headers()
            self.wfile.write(body)
            self._finish_response_lifecycle()
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            # The caller hung up before we finished writing. Nothing to
            # recover and nothing to report — just stop using this socket.
            self._force_close = True
            self.close_connection = True

    #: Seconds between keep-alive comments on a job stream; under the socket timeout, so a gone page frees its thread.
    JOB_STREAM_PING_S = 15.0

    def _job_stream(self, core: Any) -> None:
        """SAI-474: GET /v1/events?stream=jobs pushes each background-job ending as a server-sent event. The browser
        reconnects by itself; every (re)connect first sends the latest endings, and the page drops the ids it has."""
        import queue

        box: "queue.Queue[dict[str, Any]]" = queue.Queue()
        stop = core.watch_jobs(box.put)  # before the replay, so an ending in between is sent twice, never lost
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self._cors()
            self.send_header("Connection", "close")
            self.end_headers()
            batch = core.job_events()
            while True:
                for event in batch:
                    data = json.dumps(outward(scrub_secrets(event)), ensure_ascii=False, default=str)
                    self.wfile.write(f"id: {event['event_id']}\nevent: job\ndata: {data}\n\n".encode("utf-8"))
                if not batch:
                    self.wfile.write(b": ping\n\n")
                self.wfile.flush()
                try:
                    batch = [box.get(timeout=self.JOB_STREAM_PING_S)]
                except queue.Empty:
                    batch = []
        except OSError:
            pass  # the page went away
        finally:
            stop()
            self._force_close = True
            self.close_connection = True

    # SEC-RUNTIME-INPUT-001: every request body is read here, through the
    # bounded reader, after the origin/content-type guard. Routes that need a
    # body say so; routes that carry little (import metadata) get less room.
    _BODY_REQUIRED = frozenset(
        {"/v1/chat", "/chat", "/v1/knowledge/import", "/knowledge/import", "/v1/context", "/context",
         "/v1/providers/keys", "/providers/keys", "/v1/settings/read-now", "/v1/settings/reflex", "/v1/research/cancel",
         "/v1/providers/chain",
         "/v1/settings/research-search", "/v1/highlights", "/v1/highlights/suggest", "/v1/sources/read",
         "/v1/capture/pair/complete", "/v1/capture/highlight",
         "/v1/skills", "/v1/skills/import", "/v1/skills/draft", "/v1/about-you/note", "/v1/about-you/settings"}
    )
    #: ADR-068: a 2 MB skill package arrives base64-encoded inside JSON.
    _SKILL_IMPORT_BODY_BYTES = 3 * 1024 * 1024
    _SMALL_BODY = frozenset({"/v1/knowledge/import", "/knowledge/import"})

    def _read_json(self, path: str) -> Optional[dict[str, Any]]:
        """The parsed JSON object, or None when an error response was sent."""
        limits = http_input.LIMITS
        try:
            body = http_input.read_body(
                self.rfile,
                self.headers,
                self.connection,
                max_bytes=(limits.import_body_bytes if path in self._SMALL_BODY
                           else self._SKILL_IMPORT_BODY_BYTES if path == "/v1/skills/import"
                           else limits.json_body_bytes),
                deadline_s=limits.body_read_timeout_s,
                required=path in self._BODY_REQUIRED,
            )
            self._mark_body_consumed()
            return http_input.parse_json_object(body)
        except http_input.BodyError as exc:
            self._reject_body(exc)
            return None

    def _library_original(self, core: Any, library: Any, source_id: str) -> None:
        """GET /v1/library/sources/{id}/original: the uploaded file itself.

        Only for the allowed UI origin, like attachment previews. A PDF, an image or
        plain text opens inline; anything else (HTML too) is a download, so no script
        in an uploaded file runs with the app's origin. Never cached.
        """
        if not self._ui_request_allowed():
            self._json(403, {"ok": False, "error": "forbidden_origin"})
            return
        if not source_id or "/" in source_id or "\\" in source_id or library.page(source_id) is None:
            self._json(404, {"ok": False, "error": "not_found"})
            return
        found = _library_original_file(core, source_id)
        if found is None:
            self._json(404, {"ok": False, "error": "original_not_stored"})
            return
        blob, name = found
        ext = os.path.splitext(name)[1].lower()
        ctype = _ORIGINAL_INLINE.get(ext)
        disposition = "inline" if ctype else "attachment"
        body = blob.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype or "application/octet-stream")
        self.send_header("Content-Disposition", f"{disposition}; filename*=UTF-8''{quote(name)}")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "private, no-store")
        self.send_header("Content-Security-Policy", "default-src 'none'; sandbox")
        self._cors()
        self.send_header("Access-Control-Expose-Headers", "Content-Disposition")
        self.send_header("Content-Length", str(len(body)))
        self._send_connection_header()
        self.end_headers()
        self.wfile.write(body)
        self._finish_response_lifecycle()

    def _library_archive_zip(self, export: Any) -> None:
        """GET /v1/library/archive.zip. Same names as the folder. This Workspace only."""
        if not self._ui_request_allowed():
            self._json(403, {"ok": False, "error": "forbidden_origin"})
            return
        body = export.zip_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "application/zip")
        self.send_header("Content-Disposition", "attachment; filename*=UTF-8''Sai-archive.zip")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "private, no-store")
        self._cors()
        self.send_header("Access-Control-Expose-Headers", "Content-Disposition")
        self.send_header("Content-Length", str(len(body)))
        self._send_connection_header()
        self.end_headers()
        self.wfile.write(body)
        self._finish_response_lifecycle()

    def _attachment_preview(self, core: Any, attachment_id: str) -> None:
        """RUNTIME-CHAT-003D: a small thumbnail of an IMAGE attachment — the
        003C sanitizer's pixel-only re-encode (no EXIF/GPS/ICC), never the
        uploaded bytes. Only for the allowed UI origin (a page elsewhere
        cannot embed it: an <img> carries no Origin), only in scope, never
        cached by the browser."""
        if not self._ui_request_allowed():
            self._json(403, {"ok": False, "error": "forbidden_origin"})
            return
        try:
            rec = core.attachments.resolve(attachment_id, core.workspace_id)
        except AttachmentError as exc:
            self._json(exc.status, exc.payload())
            return
        if not core.attachments.is_image(rec):
            self._json(415, {"ok": False, "error": "preview_not_available", "message": "only images have a preview"})
            return
        from sai.attachments.vision import sanitize

        try:
            image, _ = sanitize(core.attachments.store.blob_path(rec.sha256), rec.kind,
                                {"max_side_px": 480, "max_pixels": 480 * 480, "max_payload_bytes": 400_000})
        except ValueError:
            self._json(422, {"ok": False, "error": "image_unreadable"})
            return
        self.send_response(200)
        self.send_header("Content-Type", image.mime)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "private, no-store")
        self.send_header("Content-Security-Policy", "default-src 'none'")
        self._cors()
        self.send_header("Content-Length", str(len(image.data)))
        self._send_connection_header()
        self.end_headers()
        self.wfile.write(image.data)
        self._finish_response_lifecycle()

    def _upload_attachment(self) -> None:
        """POST /v1/attachments — raw bytes, application/octet-stream, the
        display name in X-Sai-Filename (percent-encoded UTF-8). Origin and
        content-type were already checked; nothing is read before the declared
        length is. The response carries an attachment_id, never a path."""
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if ctype != "application/octet-stream":
            self._json(415, {"ok": False, "error": "upload_content_type_required",
                             "message": "upload the raw file as application/octet-stream"})
            return
        core = get_core()
        if self.headers.get("X-Sai-Collection"):
            self._upload_collection_file(core)
            return
        limits = core.attachments.limits
        try:
            filename = unquote(self.headers.get("X-Sai-Filename") or "", errors="strict")
        except UnicodeDecodeError:
            filename = ""

        def stream(sink):
            n = http_input.stream_body(
                self.rfile, self.headers, self.connection, max_bytes=limits.upload_bytes,
                deadline_s=limits.upload_deadline_s, required=True, sink=sink,
            )
            self._mark_body_consumed()
            return n

        try:
            declared = http_input.declared_length(self.headers)
            if declared is None or self.headers.get("Transfer-Encoding"):
                stream(lambda _chunk: None)  # raises the precise 411/400, reads nothing
            rec = core.attachments.upload(stream, declared_length=declared or 0, filename=filename,
                                          workspace_id=core.workspace_id)
        except http_input.BodyError as exc:
            if exc.code == "body_too_large":
                self._json(
                    413,
                    AttachmentError(
                        413,
                        "attachment_too_large",
                        "the file is larger than any accepted type",
                        limit=limits.upload_bytes,
                    ).payload(),
                )
                return
            self._reject_body(exc)
            return
        except AttachmentError as exc:
            # After a full stream the body is consumed (stream() marks it).
            # Before any byte (e.g. storage full on declared length) it is not —
            # _want_keepalive decides from _body_fully_consumed.
            self._json(exc.status, exc.payload())
            return
        self._json(201, {"ok": True, "attachment": core.attachments.receipt(rec)})

    def _upload_collection_file(self, core: Any) -> None:
        """INTAKE-COLLECTION-001: one file of a collection, through the same
        bounded upload reader. X-Sai-Path is the file's path inside the
        collection (percent-encoded UTF-8): a label kept with the bytes,
        never a path Sai opens."""
        from sai.knowledge.ingestion.collection import ZIP_BYTES, CollectionError

        limits = core.attachments.limits
        try:
            rel = unquote(self.headers.get("X-Sai-Path") or self.headers.get("X-Sai-Filename") or "", errors="strict")
        except UnicodeDecodeError:
            rel = ""

        def stream(sink):
            n = http_input.stream_body(
                self.rfile, self.headers, self.connection, max_bytes=ZIP_BYTES,
                deadline_s=limits.upload_deadline_s * 5, required=True, sink=sink,
            )
            self._mark_body_consumed()
            return n

        try:
            declared = http_input.declared_length(self.headers)
            if declared is None or self.headers.get("Transfer-Encoding"):
                stream(lambda _chunk: None)  # raises the precise 411/400, reads nothing
            result = core.collections.add_file(self.headers.get("X-Sai-Collection", ""), core.workspace_id, rel, stream,
                                              source=self.headers.get("X-Sai-Source", ""))
        except http_input.BodyError as exc:
            if exc.code == "body_too_large":
                self._json(413, {"ok": False, "error": "file_too_large", "message": "the file is too large"})
                return
            self._reject_body(exc)
            return
        except CollectionError as exc:
            self._json(exc.status, exc.payload())
            return
        self._json(201, {"ok": True, "collection_file": result})

    def _claims_route(self, core: Any, method: str, path: str, data: Optional[dict[str, Any]] = None) -> None:
        """ADR-112: the claim store. A read names its scope; a write carries the version the client saw.
        Personal Context claims (ctx_ ids, scope personal_context) are read-time views of that store."""
        from sai.knowledge import claims as claim_mod

        qs = parse_qs(urlparse(self.path).query)
        parts = [p for p in path.split("/") if p]  # ['v1', 'claims', id, action]
        zero = {"skipped_lines": 0, "duplicate_ops": 0, "invalid_ops": 0}
        try:
            if len(parts) in (3, 4, 5, 6) and parts[2] in ("support-check", "contradiction-check"):
                kind = "support" if parts[2] == "support-check" else "contradictions"
                self._claims_support_check(core, method, (qs.get("region_id") or [""])[0].strip(), data or {}, kind,
                                           parts[3:])
                return
            if method == "GET" and len(parts) == 2:
                region_id = (qs.get("region_id") or [""])[0].strip()
                scope = (qs.get("scope") or [""])[0].strip()
                raw_status = (qs.get("status") or [""])[0].strip()
                review = (qs.get("review") or [""])[0].strip() or None
                if not region_id and not scope:
                    raise claim_mod.ClaimError("scope_required", 400)
                every = {claim_mod.CANDIDATE, claim_mod.CONFIRMED, claim_mod.REJECTED, claim_mod.RETIRED, claim_mod.ARCHIVED}
                statuses = every if raw_status == "all" else (
                    {s.strip() for s in raw_status.split(",") if s.strip()} if raw_status else {claim_mod.CANDIDATE, claim_mod.CONFIRMED})
                if statuses - every:
                    raise claim_mod.ClaimError("bad_status", 400)
                head, colon, category = scope.partition(":")
                if head == claim_mod.PERSONAL_SCOPE:
                    from sai.runtime.personal_context import PersonalContextCategory

                    if colon and category.upper() not in {c.value for c in PersonalContextCategory}:
                        raise claim_mod.ClaimError("bad_scope", 400)
                    rows = claim_mod.personal_context_claims(core.personal_context, core.workspace_id, category or None)
                    rows = [c for c in rows if c.status in statuses and (review is None or c.review == review)]
                    integrity = zero
                elif scope and scope != "library":
                    raise claim_mod.ClaimError("bad_scope", 400)
                else:
                    rows, integrity = claim_mod.ClaimStore.for_library(core.library).read(
                        region_id=region_id or None, status=statuses, review=review)
                self._claims_integrity(integrity)
                self._json(200, {"ok": True, "claims": [c.model_dump(mode="json") for c in rows], "count": len(rows),
                                 "integrity": integrity})
                return
            if method == "GET" and len(parts) == 3:
                if parts[2].startswith("ctx_"):
                    claim = claim_mod.personal_context_get(core.personal_context, core.workspace_id, parts[2])
                    versions, integrity = [], zero
                else:
                    claim, rows, integrity = claim_mod.ClaimStore.for_library(core.library).get(parts[2])
                    versions = [v.model_dump(mode="json") for v in rows]
                self._claims_integrity(integrity)
                self._json(200, {"ok": True, "claim": claim.model_dump(mode="json"), "versions": versions,
                                 "integrity": integrity})
                return
            if method == "POST" and len(parts) == 4:
                body = data or {}
                extra = sorted(set(body) - {"version", "text"})
                if extra:
                    raise claim_mod.ClaimError("field_not_allowed", 400, fields=extra)
                version = body.get("version")
                if not isinstance(version, int) or isinstance(version, bool):
                    raise claim_mod.ClaimError("version_required", 400)
                if parts[2].startswith("ctx_"):
                    claim = claim_mod.personal_context_act(core.personal_context, core.workspace_id, parts[2], parts[3],
                                                           version, body.get("text"))
                else:
                    claim = claim_mod.ClaimStore.for_library(core.library).act(parts[2], parts[3], version,
                                                                               body.get("text"))
                self._json(200, {"ok": True, "claim": claim.model_dump(mode="json")})
                return
            self._json(404, {"ok": False, "error": "not_found"})
        except claim_mod.ClaimError as exc:
            self._json(exc.status, exc.payload())
        except PersistenceError as exc:
            self._json(500, {"ok": False, "error": str(exc), "durable": False})

    def _claims_support_check(self, core: Any, method: str, region_id: str, body: dict[str, Any], kind: str,
                              rest: list[str] = ()) -> None:
        """GET: what a semantic or contradiction check of this region would send (no model call), the last finished
        check and a running job. POST: run it under that consent. POST .../jobs: the same run as a job, 202;
        GET .../jobs/{id}: its status; POST .../jobs/{id}/cancel: stop it before its next call."""
        from sai.knowledge import claim_check
        from sai.knowledge.claims import ClaimStore

        store = ClaimStore.for_library(core.library)
        reorg = getattr(core, "library_reorg", None)
        if reorg is not None:
            reorg.router = getattr(core, "router", None)
        route = reorg.route() if reorg is not None else (None, None)  # the engine answering now, as understand uses
        router = getattr(reorg, "router", None)
        if list(rest) == ["jobs"] and method == "POST":
            self._json(202, {"ok": True, "job": claim_check.start(store, router, route, body, kind)})
        elif len(rest) == 2 and rest[0] == "jobs" and method == "GET":
            found = claim_check.job(store, rest[1])
            if found is None or found["kind"] != kind:
                self._json(404, {"ok": False, "error": "not_found"})
            else:
                self._json(200, {"ok": True, "job": found})
        elif len(rest) == 3 and rest[0] == "jobs" and rest[2] == "cancel" and method == "POST":
            found = claim_check.job(store, rest[1])
            if found is None or found["kind"] != kind:
                self._json(404, {"ok": False, "error": "not_found"})
            else:
                self._json(200, {"ok": True, "job": claim_check.cancel(store, rest[1])})
        elif rest:
            self._json(404, {"ok": False, "error": "not_found"})
        elif method == "GET":
            self._json(200, {"ok": True, "preview": claim_check.preview(store, router, route, region_id, kind),
                             "last": claim_check.last(store, region_id, kind) if region_id else None,
                             "job": claim_check.running(store, region_id, kind)})
        else:
            self._json(200, claim_check.run(store, router, route, body, kind))

    @staticmethod
    def _claims_integrity(integrity: dict[str, int]) -> None:
        if any(integrity.values()):
            logging.getLogger(__name__).warning("claim store integrity: %s", integrity)

    def _library_route(self, core: Any, method: str, path: str, data: Optional[dict[str, Any]] = None) -> None:
        """KNOWLEDGE-LIBRARY-001. This Workspace only; another Workspace's id is not found."""
        library = getattr(core, "library", None)
        if library is None:
            self._json(404, {"ok": False, "error": "not_found"})
            return
        export = getattr(library, "archive_export", None)
        if path in ("/v1/library/archive", "/v1/library/archive.zip"):
            if export is None:
                self._json(404, {"ok": False, "error": "not_found"})
                return
            if method == "GET" and path == "/v1/library/archive.zip":
                self._library_archive_zip(export)
                return
            if method == "GET" and path == "/v1/library/archive":
                self._json(200, {"ok": True, **export.status()})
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
                    self._json(400, {"ok": False, "error": "path"})
                    return
                self._json(200, {"ok": True, **status})
                return
            self._json(405, {"ok": False, "error": "method"})
            return
        if method == "GET" and path == "/v1/library":
            tree = library.tree()
            from sai.runtime import refine as refine_mod

            refine_mod.add_region_counts(library, tree["groups"])
            self._json(200, {"ok": True, **tree})
            return
        if path == "/v1/library/refined/as-is":
            # 「不需提煉」 for one source or a whole region: no model call, so no consent.
            from sai.runtime import refine as refine_mod

            ids = (data or {}).get("source_ids")
            if method != "POST":
                self._json(405, {"ok": False, "error": "method"})
                return
            if not isinstance(ids, list) or not ids or not all(isinstance(i, str) for i in ids):
                self._json(400, {"ok": False, "error": "source_ids"})
                return
            self._json(200, refine_mod.mark_many(library, [i for i in ids if library._visible(i)]))
            return
        if path.startswith("/v1/library/refined/") and method == "DELETE":
            from sai.runtime import refine as refine_mod

            refined_id = unquote(path[len("/v1/library/refined/"):]).strip("/")
            result = refine_mod.delete(library, refined_id) if refined_id and "/" not in refined_id else {"ok": False, "error": "not_found"}
            self._json(200 if result.get("ok") else 404, result)
            return
        if path.startswith("/v1/library/refined/"):
            from sai.runtime import refine as refine_mod

            refined_id = unquote(path[len("/v1/library/refined/"):]).strip("/")
            if method != "GET" or not refined_id or "/" in refined_id or "\\" in refined_id:
                self._json(404 if method == "GET" else 405, {"ok": False, "error": "not_found" if method == "GET" else "method"})
                return
            found = refine_mod.by_id(library, refined_id)
            refined_source = str(((found or {}).get("sources") or [{}])[0].get("id") or (found or {}).get("source_id") or "")
            if found is None or not library._visible(refined_source):  # a deleted source's refined document is gone
                self._json(404, {"ok": False, "error": "not_found"})
                return
            self._json(200, {"ok": True, "refined": found})
            return
        if path.startswith(("/v1/library/reorganize", "/v1/library/proposals", "/v1/library/grants",
                            "/v1/library/jobs", "/v1/library/activate-growth", "/v1/library/retrieval")):
            self._library_reorg_route(core, method, path, data or {})
            return
        qs = parse_qs(urlparse(self.path).query)
        if method == "GET" and path == "/v1/library/sources":
            # LIB-IDEAL-005: Library own search (cross-lang via QueryRewriter); not Runtime retrieval.
            from sai.knowledge.library_search import search_sources

            region_id = (qs.get("region_id") or [""])[0]
            q = (qs.get("q") or [""])[0]
            rewriter = getattr(getattr(core, "assembler", None), "query_rewriter", None)
            found = search_sources(library, region_id=region_id, q=q, rewriter=rewriter)
            items = found.sources
            want_active = (qs.get("active") or [""])[0].strip().lower()
            if want_active in ("1", "true", "yes", "active"):
                items = [row for row in items if row.get("active")]
            elif want_active in ("0", "false", "shelf", "inactive"):
                items = [row for row in items if not row.get("active")]
            from sai.runtime import refine as refine_mod

            flags = refine_mod.source_flags(library, [str(row.get("id") or "") for row in items])
            for row in items:
                row["refined"] = flags.get(str(row.get("id") or ""))
            self._json(200, {
                "ok": True,
                "count": len(items),
                "sources": items,
                "search": found.as_meta(),
            })
            return
        prefix = "/v1/library/sources/"
        if not path.startswith(prefix):
            self._json(404, {"ok": False, "error": "not_found"})
            return
        rest = unquote(path[len(prefix):])
        if rest.endswith("/delete"):
            # GET is the impact preview; POST with {"confirm": true} withdraws the whole document.
            source_id = rest[: -len("/delete")].strip("/")
            if not source_id or "/" in source_id or "\\" in source_id:
                self._json(404, {"ok": False, "error": "not_found"})
                return
            if method == "POST" and (data or {}).get("confirm") is not True:
                self._json(400, {"ok": False, "error": "confirm_required"})
                return
            try:
                result = library.delete(source_id) if method == "POST" else library.delete_impact(source_id)
            except PersistenceError as exc:
                self._json(500, {"ok": False, "error": str(exc), "durable": False})
                return
            if result is None:
                self._json(404, {"ok": False, "error": "not_found"})
                return
            if method == "POST" and not result["already_deleted"] and not result.get("deleted"):
                self._json(500, {"ok": False, "error": "nothing_deleted"})  # never report a delete that wrote nothing
                return
            self._json(200, {"ok": True, **result})
            return
        if method == "POST" and rest.endswith("/region"):
            source_id = rest[: -len("/region")].strip("/")
            if not source_id or "/" in source_id or "\\" in source_id:
                self._json(404, {"ok": False, "error": "not_found"})
                return
            try:
                moved = library.move_to_region(source_id, str((data or {}).get("region_id") or "").strip())
            except ValueError as exc:  # region_not_found, regions_unavailable
                self._json(404 if str(exc) == "region_not_found" else 400, {"ok": False, "error": str(exc)})
                return
            except PersistenceError as exc:
                self._json(500, {"ok": False, "error": str(exc), "durable": False})
                return
            if moved is None:
                self._json(404, {"ok": False, "error": "not_found"})
                return
            self._json(200, {"ok": True, **moved})
            return
        if method == "POST" and rest.endswith("/title"):
            source_id = rest[: -len("/title")].strip("/")
            if not source_id or "/" in source_id or "\\" in source_id:
                self._json(404, {"ok": False, "error": "not_found"})
                return
            try:
                result = library.rename(source_id, str((data or {}).get("title") or ""))
            except ValueError as exc:
                self._json(400, {"ok": False, "error": str(exc)})
                return
            if result is None:
                self._json(404, {"ok": False, "error": "not_found"})
                return
            # The old name stays findable, the same as an accepted rename proposal.
            old = result["old_title"]
            alias = _alias_old_name(core, {"source_id": source_id, "old_title": old}) if old else None
            self._json(200, {"ok": True, "shelf": result["shelf"], "alias": alias})
            return
        if method == "POST" and rest.endswith("/aliases"):
            from sai.knowledge.source_alias import HUMAN_SUPPLIED, SourceAliasError

            source_id = rest[: -len("/aliases")].strip("/")
            if not source_id or "/" in source_id or "\\" in source_id:
                self._json(404, {"ok": False, "error": "not_found"})
                return
            alias = str((data or {}).get("alias") or "").strip()
            if not alias:
                self._json(400, {"ok": False, "error": "alias_required"})
                return
            # The source must already be in this workspace. The client does not
            # choose the supplier or the actor (ADR-061).
            known = source_id not in library.withdrawn_ids(core.workspace_id) and (
                library.page(source_id) is not None
                or any(s.id == source_id for s in core.knowledge.list_sources(scope_id=core.workspace_id)))
            if not known:
                self._json(404, {"ok": False, "error": "not_found"})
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
                self._json(400, {"ok": False, "error": str(exc)})
                return
            self._json(200, {"ok": True, "alias": {"id": row.alias_id, "alias": row.alias, "source_id": row.source_id}})
            return
        if rest.endswith("/understand"):
            # LIB-IDEAL-003: GET is the saved result and the preview; POST runs under a consent (ADR-081).
            from sai.runtime import understand

            source_id = rest[: -len("/understand")].strip("/")
            reorg = getattr(core, "library_reorg", None)
            if not source_id or "/" in source_id or "\\" in source_id or library.page(source_id) is None or reorg is None:
                self._json(404, {"ok": False, "error": "not_found"})
                return
            reorg.router = getattr(core, "router", None)
            route = reorg.route()  # the engine actually answering now, as the organize preview names it
            if method == "GET":
                self._json(200, {"ok": True, "preview": understand.preview(library, route, source_id),
                                 "result": understand.saved(library, source_id)})
                return
            result = understand.respond(library, reorg.router, route, source_id, data or {})
            status = {"consent_required": 400, "consent_mismatch": 409, "already_running": 409}.get(str(result.get("error")), 200)
            self._json(status, result)
            return
        if rest.endswith("/refine"):
            from sai.runtime import refine as refine_mod

            source_id = rest[: -len("/refine")].strip("/")
            reorg = getattr(core, "library_reorg", None)
            if not source_id or "/" in source_id or "\\" in source_id or library.page(source_id) is None or reorg is None:
                self._json(404, {"ok": False, "error": "not_found"})
                return
            reorg.router = getattr(core, "router", None)
            route = reorg.route()
            if method == "GET":
                self._json(200, {
                    "ok": True,
                    "preview": refine_mod.preview(library, reorg.router, route, source_id),
                    "result": refine_mod.saved(library, source_id),
                })
                return
            if method != "POST":
                self._json(405, {"ok": False, "error": "method"})
                return
            opened = {"view": "src", "id": source_id}
            try:
                result = refine_mod.respond(library, reorg.router, route, source_id, data or {})
            except Exception:
                core.note_job("refine", False, source_id, opened)
                raise
            if result.get("status") in ("SUCCEEDED", "PARTIAL", "FAILED"):  # a model draft ran; a refusal or a skip did not
                core.note_job("refine", result["status"] != "FAILED", source_id, opened)
            status = {"consent_required": 400, "consent_mismatch": 409, "already_running": 409,
                      "no_model": 400, "no_text": 400, "not_found": 404}.get(str(result.get("error")), 200)
            self._json(status, result)
            return
        if method == "GET" and rest.endswith("/original"):
            self._library_original(core, library, rest[: -len("/original")].strip("/"))
            return
        if method == "GET" and "/" not in rest:
            detail = library.page(rest)
            if detail is None:
                self._json(404, {"ok": False, "error": "not_found"})
                return
            stored = _library_original_file(core, rest)
            detail["original"]["file"] = stored is not None
            # inline: a PDF, an image or text opens in a tab; anything else downloads.
            ext = os.path.splitext(stored[1])[1].lower() if stored is not None else ""
            detail["original"]["inline"] = ext in _ORIGINAL_INLINE
            detail["original"]["markdown"] = ext in {".md", ".markdown"}
            detail["aliases"] = [
                a.alias for a in core.source_aliases.list_for_source(
                    workspace_id=core.workspace_id, source_id=rest,
                )
            ]
            self._json(200, {"ok": True, "source": detail})
            return
        self._json(404, {"ok": False, "error": "not_found"})

    def _library_jobs_route(self, core: Any, method: str, path: str, data: dict[str, Any]) -> None:
        """LIBRARY-JOBS-001. Only these Owner routes create or revoke a grant. ReorgError goes to the caller."""
        jobs = core.library_jobs
        parts = path.strip("/").split("/")  # v1 library (grants|jobs) [id] [action]
        kind, ident, action = parts[2], (parts[3] if len(parts) > 3 else ""), (parts[4] if len(parts) > 4 else "")
        if len(parts) > 5:
            self._json(404, {"ok": False, "error": "not_found"})
            return

        def public(job: dict[str, Any]) -> dict[str, Any]:
            # The model's raw answer stays on disk; the screen needs state, phases and reasons.
            return {k: v for k, v in job.items() if k != "checkpoint"}

        if kind == "retrieval":
            if method == "GET" and not ident:
                self._json(200, {"ok": True, **jobs.retrieval_preview()})
            else:
                self._json(404, {"ok": False, "error": "not_found"})
        elif kind == "grants":
            if method == "POST" and not ident:
                def number(key: str, cast: Any) -> Any:
                    value = data.get(key)
                    return None if value is None else cast(value)

                try:
                    options = {k: v for k, v in {
                        "max_calls": number("max_calls", int), "max_tokens": number("max_tokens", int),
                        "ttl_hours": number("ttl_hours", float), "max_cost_usd": number("max_cost_usd", float),
                        "price_per_mtok_usd": number("price_per_mtok_usd", float),
                    }.items() if v is not None}
                except (TypeError, ValueError):
                    self._json(400, {"ok": False, "error": "bad_number"})
                    return
                grant = jobs.grant(consent=data.get("consent"), **options)
                if grant["purpose"] == "library_retrieval":
                    # The first build embeds the whole library; chat turns do not wait for it. Sai's own
                    # server starts now if it is not running, and the build waits until it answers.
                    def first_build() -> None:
                        if getattr(jobs.retrieval, "service", None) is not None:
                            jobs.retrieval.service.ready()
                        jobs.retrieval.build(core.workspace_id)

                    threading.Thread(target=first_build, daemon=True).start()
                self._json(201, {"ok": True, "grant": grant})
            elif method == "POST" and ident and action == "revoke":
                self._json(200, {"ok": True, "grant": jobs.revoke(ident)})
            elif method == "GET" and ident and not action:
                grant = jobs.get_grant(ident)
                self._json(200 if grant else 404, {"ok": bool(grant), "grant": grant} if grant else
                           {"ok": False, "error": "not_found"})
            else:
                self._json(404, {"ok": False, "error": "not_found"})
            return
        if method == "POST" and not ident:
            job = jobs.create(str(data.get("grant_id") or ""))
            jobs.start()
            self._json(201, {"ok": True, "job": public(job)})
        elif method == "GET" and not ident:
            jobs.start()  # resumes PENDING jobs, for example after a restart
            self._json(200, {"ok": True, "jobs": [public(j) for j in jobs.list()]})
        elif method == "GET" and ident and not action:
            job = jobs.get(ident)
            if job is None:
                self._json(404, {"ok": False, "error": "not_found"})
            else:
                self._json(200, {"ok": True, "job": public(job)})
        elif method == "POST" and ident and action == "cancel":
            self._json(200, {"ok": True, "job": public(jobs.cancel(ident))})
        elif method == "POST" and ident and action == "retry":
            grant_id = data.get("grant_id")
            job = jobs.retry(ident, grant_id=str(grant_id) if grant_id else None)
            jobs.start()
            self._json(200, {"ok": True, "job": public(job)})
        else:
            self._json(404, {"ok": False, "error": "not_found"})

    def _library_reorg_route(self, core: Any, method: str, path: str, data: dict[str, Any]) -> None:
        """LIBRARY-REORG-001. Sai suggests placements; only these Owner calls write a region or a placement."""
        from sai.knowledge.library_reorg import ReorgError

        reorg = getattr(core, "library_reorg", None)
        if reorg is None:
            self._json(404, {"ok": False, "error": "not_found"})
            return
        try:
            reorg.router = getattr(core, "router", None)
            if method == "GET" and path == "/v1/library/reorganize/preview":
                self._json(200, reorg.preview())
            elif path.startswith(("/v1/library/grants", "/v1/library/jobs", "/v1/library/retrieval")):
                self._library_jobs_route(core, method, path, data)
            elif method == "POST" and path == "/v1/library/activate-growth/preview":
                # LIB-ACTIVATE-GROWTH-GRANT-001: what growing from these staged runs would send. Sends nothing.
                from sai.knowledge import activate_growth

                run_ids = data.get("run_ids")
                if not isinstance(run_ids, list) or not run_ids or not all(isinstance(r, str) for r in run_ids):
                    raise ReorgError("run_ids_required")
                if not all(core.staging_run_visible(r) for r in run_ids):
                    raise ReorgError("staging_run_not_found")  # another Workspace's run looks like a missing one
                sources = activate_growth.staged_sources(run_ids, staging_root=core.library.staging_root)
                self._json(200, activate_growth.preview(router=getattr(core, "router", None), sources=sources))
            elif method == "POST" and path == "/v1/library/reorganize/ask-again":
                self._json(200, {"ok": True, **reorg.ask_again(str(data.get("source_id") or ""))})
            elif method == "GET" and path == "/v1/library/proposals":
                rows = reorg.pending()
                self._json(200, {"ok": True, "count": len(rows), "proposals": rows})
            elif method == "POST" and path == "/v1/library/proposals/accept-all":
                result = reorg.accept_all()
                result["aliases"] = [a for a in (_alias_old_name(core, r) for r in result.pop("renames")) if a]
                self._json(200, {"ok": True, **result})
            elif method == "POST" and path.endswith("/accept"):
                pid = path[len("/v1/library/proposals/"):-len("/accept")]
                result = reorg.accept(pid)
                result["alias"] = _alias_old_name(core, result.pop("rename"))
                self._json(200, {"ok": True, **result})
            elif method == "POST" and path.endswith("/reject"):
                pid = path[len("/v1/library/proposals/"):-len("/reject")]
                self._json(200, {"ok": True, "proposal": reorg.reject(pid)})
            else:
                self._json(404, {"ok": False, "error": "not_found"})
        except ReorgError as exc:
            self._json(exc.status, {"ok": False, "error": exc.code})

    def _domain_report_route(self, core: Any, method: str, path: str, data: dict[str, Any]) -> None:
        """DOMAIN-REPORT-P0-001. Preview and reading only; a report starts through
        POST /v1/library/grants (purpose domain_report) and POST /v1/library/jobs."""
        from sai.knowledge.library_reorg import ReorgError

        reports = getattr(core, "domain_reports", None)
        if reports is None:
            self._json(404, {"ok": False, "error": "not_found"})
            return
        parts = path[len("/v1/domain-reports"):].strip("/").split("/")
        qs = parse_qs(urlparse(self.path).query)
        try:
            if method == "POST" and parts == ["preview"]:
                self._json(200, {"ok": True, "preview": reports.preview(str(data.get("domain_id") or ""),
                                                                        str(data.get("question") or ""))})
            elif method == "GET" and parts == [""]:
                domain_id = (qs.get("domain_id") or [""])[0] or None
                listed = [{k: v for k, v in r.items() if k not in ("markdown", "claims", "sources", "hypotheses",
                                                                   "library")} for r in reports.reports(domain_id)]
                self._json(200, {"ok": True, "reports": listed})
            elif method == "GET" and len(parts) == 3 and parts[0] == "jobs" and parts[2] == "artifacts":
                if core.library_jobs.get(parts[1]) is None:
                    raise ReorgError("not_found", 404)
                self._json(200, {"ok": True, "artifacts": reports.artifacts(parts[1])})
            elif method == "GET" and len(parts) == 1:
                report = reports.report(parts[0])
                if report is None:
                    raise ReorgError("not_found", 404)
                self._json(200, {"ok": True, "report": report})
            else:
                self._json(404, {"ok": False, "error": "not_found"})
        except ReorgError as exc:
            self._json(exc.status, {"ok": False, "error": exc.code})

    def _collection_route(self, core: Any, method: str, path: str, data: dict[str, Any]) -> None:
        """INTAKE-COLLECTION-001. Upload and inventory never activate.
        release (INTAKE-ONEFLOW-001) activates Knowledge through the same
        activate path. activate itself still requires a confirmed split."""
        from sai.knowledge.ingestion.collection import CollectionError

        parts = path[len("/v1/collections"):].strip("/").split("/")
        try:
            if method == "GET" and len(parts) == 1 and parts[0]:
                self._json(200, {"ok": True, "collection": core.collections.get(parts[0], core.workspace_id)})
            elif method != "POST":
                self._json(404, {"ok": False, "error": "not_found"})
            elif parts == [""]:
                self._json(201, {"ok": True, "collection": core.collections.create(
                    core.workspace_id, str(data.get("name") or ""), loose_is_new=data.get("loose_is_new") is True)})
            elif len(parts) == 2 and parts[1] == "inventory":
                self._json(200, {"ok": True, "collection": core.collections.inventory(parts[0], core.workspace_id)})
            elif len(parts) == 2 and parts[1] == "confirm":
                routes = data.get("routes") if isinstance(data.get("routes"), dict) else {}
                normalized = {str(k): str(v) for k, v in routes.items()}
                leaving = core.collections.runs_leaving_for_personal(parts[0], core.workspace_id, normalized)
                view = core.collections.confirm(parts[0], core.workspace_id, normalized, core.personal_context)
                library = getattr(core, "library", None)
                if library is not None:
                    for run_id in leaving:
                        library.withdraw(f"source.ingest.{run_id}", reason="reclassified_personal")
                # The shelf row is not the knowledge. Park the promoted bundle
                # the same way promote parks a generation, so retrieval cannot
                # cite a file the Owner just marked Personal.
                if leaving:
                    scope = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=core.workspace_id)
                    for run_id in leaving:
                        archive_promoted_bundle(
                            run_id, destination_scope=scope, workspace_root=core.knowledge.root
                        )
                    core.knowledge.reload()
                self._json(200, {"ok": True, "collection": view})
            elif len(parts) == 2 and parts[1] == "release":
                current = core.collections.get(parts[0], core.workspace_id)
                if current["status"] == "OPEN":
                    core.collections.inventory(parts[0], core.workspace_id)
                targets = core.collections.knowledge_targets(parts[0], core.workspace_id)
                # LIB-ACTIVATE-GROWTH-GRANT-001: growth runs only under a grant the Owner names; none, no growth.
                self._json(200, {"ok": True, **_imported(core, parts[0], targets, data.get("grant_id"))})
            elif len(parts) == 2 and parts[1] == "activate":
                folder = data.get("folder")
                targets = core.collections.activation_targets(parts[0], core.workspace_id,
                                                              None if folder is None else str(folder))
                self._json(200, {"ok": True, **_imported(core, parts[0], targets, data.get("grant_id"))})
            else:
                self._json(404, {"ok": False, "error": "not_found"})
        except CollectionError as exc:
            self._json(exc.status, exc.payload())

    def _excerpt_write(self, code: int, fn: Any) -> None:
        """SAI-V4-PRODUCTION-M2: one error mapping for every highlight write."""
        core = get_core()
        try:
            exc = fn()
        except RevisionConflict as err:
            self._json(409, {"ok": False, "error": "revision_conflict", "current_revision": err.current_revision})
            return
        except ExcerptError as err:
            self._json(err.status, {"ok": False, "error": err.code})
            return
        except PersistenceError as err:
            self._json(500, {"ok": False, "error": str(err), "durable": False})
            return
        self._json(code, {"ok": True, "excerpt": core.excerpt_view(exc)})

    def _daily(self, code: int, fn: Any) -> None:
        """SAI-V4-PRODUCTION-M4: one error mapping for every Daily Sync route."""
        try:
            result = fn()
        except RevisionConflict as err:
            self._json(409, {"ok": False, "error": "revision_conflict", "current_revision": err.current_revision})
            return
        except DailyError as err:
            self._json(err.status, {"ok": False, "error": err.code})
            return
        except PersistenceError as err:
            self._json(500, {"ok": False, "error": str(err), "durable": False})
            return
        self._json(code, {"ok": True, **result})

    def _about_you_note_put(self, core: Any, data: dict[str, Any]) -> None:
        """ADR-119: save the note; a stale base answers 409."""
        def save() -> dict[str, Any]:
            version, written = core.about_you.save(core.workspace_id, data.get("markdown"), data.get("base_version_id"))
            return {"written": written, "note": version.view() if version else None}
        self._about_you_write(save)

    def _about_you_settings_put(self, core: Any, data: dict[str, Any]) -> None:
        """ADR-119: chat reading of the note; ADR-120: Sai writing 「Sai 認識的你」. Each key sent is set."""
        def change() -> dict[str, Any]:
            keys = [k for k in (about_you.READING_ENABLED, about_you.PORTRAIT_ENABLED) if k in data]
            if not keys:
                raise about_you.NoteError(400, "setting_invalid")
            for key in keys:
                core.about_you.set_setting(core.workspace_id, key, data.get(key))
            return _about_you_view(core)
        self._about_you_write(change)

    def _portrait_post(self, core: Any, path: str, data: dict[str, Any]) -> None:
        """ADR-120: 立即更新 or the first open (202 while Sai writes), and the person's edits of one section."""
        rest = path[len("/v1/self/portrait/"):].split("/")
        tenant = core.workspace_id
        try:
            if rest == ["refresh"]:
                result = core.portrait.refresh(str(data.get("trigger") or ""), data.get("locale"))
                self._json(202 if result["started"] else 200, {"ok": True, **result})
                return
            if len(rest) == 2 and rest[0] == "sections":
                version = self_portrait.edit_section(core.portrait.store, tenant, rest[1], data)
            elif len(rest) == 3 and rest[0] == "sections" and rest[2] == "proposal":
                version = self_portrait.answer_proposal(core, tenant, rest[1], data)
            else:
                self._json(404, {"ok": False, "error": "not_found"})
                return
            self._json(200, {"ok": True, "portrait": self_portrait.view(core, tenant, version)})
        except self_portrait.PortraitError as exc:
            self._json(exc.status, exc.payload())
        except PersistenceError as exc:
            self._json(500, {"ok": False, "error": str(exc), "durable": False})

    def _about_you_write(self, fn: Any) -> None:
        try:
            self._json(200, {"ok": True, **fn()})
        except about_you.NoteError as exc:
            self._json(exc.status, exc.payload())
        except PersistenceError as exc:
            self._json(500, {"ok": False, "error": str(exc), "durable": False})

    def _skill(self, code: int, fn: Any) -> None:
        """SAI-V4-PRODUCTION-M6b: one error mapping for every Skill route."""
        try:
            result = fn()
        except SkillError as err:
            self._json(err.status, {"ok": False, "error": err.code})
            return
        except PersistenceError as err:
            self._json(500, {"ok": False, "error": str(err), "durable": False})
            return
        self._json(code, {"ok": True, **result})

    def _skill_get(self, core: Any, path: str) -> None:
        """GET /v1/skills/{id}[/export|/trial]."""
        rest = path[len("/v1/skills/"):]
        skill_id, _, action = rest.partition("/")
        if action == "export":
            try:
                sk = core.skills.get(skill_id, core.workspace_id)
                from sai.runtime.skills import export_zip

                body = export_zip(sk.name, core.skills.files(skill_id, core.workspace_id))
            except SkillError as err:
                self._json(err.status, {"ok": False, "error": err.code})
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/zip")
            self.send_header("Content-Disposition", f'attachment; filename="{sk.name}.zip"')
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "private, no-store")
            self._cors()
            self.send_header("Content-Length", str(len(body)))
            self._send_connection_header()
            self.end_headers()
            self.wfile.write(body)
            self._finish_response_lifecycle()
            return
        if action == "trial":
            self._skill(200, lambda: {"skill_id": skill_id, "cases": core.skill_trial(skill_id)})
            return
        if action:
            self._json(404, {"ok": False, "error": "not_found"})
            return
        self._skill(200, lambda: {"skill": core.skills.get(skill_id, core.workspace_id).view()})

    @staticmethod
    def _bounded_int(qs: dict[str, list[str]], name: str, default: int, low: int, high: int) -> Optional[int]:
        raw = (qs.get(name) or [str(default)])[0]
        sign, digits = (-1, raw[1:]) if raw.startswith("-") else (1, raw)
        if not (digits.isascii() and digits.isdecimal()) or not low <= sign * int(digits) <= high:
            return None
        return sign * int(digits)

    def _reject_body(self, exc: "http_input.BodyError") -> None:
        # Any body-reader failure that left unread bytes (or never started a
        # declared body) must close — keep-alive is decided centrally.
        self._json(exc.status, exc.payload())

    # --- AUDIT-CORR-001 F11: local mutation boundary ----------------------
    #
    # Threat model is unchanged: local, single-user, loopback. The gap was
    # that CORS response headers only stop a foreign page from READING a
    # reply — the mutation still happened. A `text/plain` POST is a CORS
    # "simple request", so any site the user visited could silently rewrite
    # Personal Context. This is not auth; it is an origin boundary.
    _SIMPLE_CONTENT_TYPES = ("text/plain", "application/x-www-form-urlencoded", "multipart/form-data")

    def _gdrive_route(self, method: str, path: str, qs: dict[str, list[str]], data: dict[str, Any]) -> None:
        """LIVING-002B (ADR-072): Google Drive connect / pick / import / disconnect.
        An import stages only; Knowledge waits for the person's Activate."""
        from sai.connectors.gdrive import DriveError
        from sai.knowledge.ingestion.pipeline import IngestionError

        oauth = _gdrive_oauth()
        core = get_core()
        sub = path[len("/v1/connectors/gdrive/"):]
        try:
            if method == "GET" and sub == "status":
                adapter = _gdrive_adapter(core)
                active_dir = safe_scope_dir(core.knowledge.root, core.workspace_id)
                imports = [{**r, "active": (active_dir / f"bundle.workspace.{r['run_id']}.yaml").is_file()}
                           for r in adapter.imports() if r.get("run_id")]
                self._json(200, {"ok": True, **oauth.status(), "imports": imports})
            elif method == "GET" and sub == "callback":
                self._gdrive_callback(oauth, qs)
            elif method == "POST" and sub == "connect":
                port = self.server.server_address[1]
                url = oauth.begin(f"http://127.0.0.1:{port}/v1/connectors/gdrive/callback")
                self._json(200, {"ok": True, "auth_url": url})
            elif method == "POST" and sub == "picker":
                # Hands the browser a short-lived access token, so the UI origin only.
                if not self._ui_request_allowed():
                    self._json(403, {"ok": False, "error": "forbidden_origin"})
                    return
                self._json(200, {"ok": True, **oauth.picker_session()}, scrub=False)
            elif method == "POST" and sub == "import":
                summary = _gdrive_adapter(core).import_file(str(data.get("file_id") or ""))
                self._json(200, {"ok": True, "import": summary})
            elif method == "DELETE" and sub == "connection":
                self._json(200, {"ok": True, **oauth.disconnect()})
            else:
                self._json(404, {"ok": False, "error": "not_found"})
        except DriveError as exc:
            self._json(exc.status, exc.to_dict())
        except IngestionError as exc:
            self._json(400, {"ok": False, "error": "ingestion_failed", "message": str(exc)})

    def _gdrive_callback(self, oauth: Any, qs: dict[str, list[str]]) -> None:
        """Google's redirect lands here in the person's browser: a plain page, never a token."""
        from sai.connectors.gdrive import DriveError

        state = (qs.get("state") or [""])[0]
        code = (qs.get("code") or [""])[0]
        if (qs.get("error") or [""])[0] or not code:
            ok, line = False, "Google Drive 沒有連線（已取消或被拒絕）。"
        else:
            try:
                oauth.complete(state, code)
                ok, line = True, "Google Drive 已連線。可以關閉此分頁，回到 Sai。"
            except DriveError as exc:
                ok, line = False, f"Google Drive 連線失敗：{exc.code}。請回 Sai 重新按「連線」。"
        body = (f"<!doctype html><meta charset=utf-8><title>Sai</title>"
                f"<p style='font:16px system-ui;margin:3em auto;max-width:32em'>{line}</p>").encode("utf-8")
        try:
            self.send_response(200 if ok else 400)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self._send_connection_header()
            self.end_headers()
            self.wfile.write(body)
            self._finish_response_lifecycle()
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            self._force_close = True
            self.close_connection = True

    def _reject_untrusted_mutation(self) -> bool:
        """True (and the response already sent) when this write must not run."""
        origin = self.headers.get("Origin")
        if origin is not None and not self._ui_origin_allowed(origin):
            self._json(403, {"ok": False, "error": "forbidden_origin"})
            return True

        # A browser can only send these content types cross-origin without a
        # preflight, so a mutation arriving as one is either a forged
        # cross-site write or a malformed client. The Sai UI always sends
        # application/json.
        content_type = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if content_type in self._SIMPLE_CONTENT_TYPES:
            self._json(403, {"ok": False, "error": "unsupported_content_type"})
            return True
        return False

    def _capture_route(self, method: str, path: str) -> None:
        """SAI-V4-PRODUCTION-M5 (ADR-067): every /v1/capture/* request.
        Extension routes need X-Sai-Capture-Token plus the paired Origin;
        Settings routes need an allowed UI origin. The token opens nothing else."""
        core = get_core()
        store, ws = core.capture, core.workspace_id
        origin, token = self.headers.get("Origin"), self.headers.get("X-Sai-Capture-Token")
        content_type = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if method != "GET" and content_type in self._SIMPLE_CONTENT_TYPES:
            self._json(403, {"ok": False, "error": "unsupported_content_type"})
            return

        if path == "/v1/capture/hello" and method == "GET":
            # No token goes out here: the runtime proves it holds this pairing before the extension sends one.
            # CAPTURE-HELLO-ORIGIN-001: Chrome background GETs often omit Origin. Absent Origin still
            # proves with the Workspace's unique pairing; a present but non-matching Origin is refused.
            challenge = (parse_qs(urlparse(self.path).query).get("challenge") or [None])[0]
            if origin is not None and not EXTENSION_ORIGIN.fullmatch(origin):
                self._json(403, {"ok": False, "error": "forbidden_origin"})
                return
            try:
                proof = store.hello_proof(ws, origin, challenge)
            except CaptureError as err:
                self._json(err.status, {"ok": False, "error": err.code})
                return
            if proof is None:
                self._json(401, {"ok": False, "error": "not_paired"})
                return
            self._capture_cors = True
            self._json(200, {"ok": True, "proof": proof})
            return

        if path == "/v1/capture/pair/complete" and method == "POST":
            if not (origin and EXTENSION_ORIGIN.fullmatch(origin)):
                self._json(403, {"ok": False, "error": "forbidden_origin"})
                return
            data = self._read_json(path)
            if data is None:
                return
            self._capture_cors = True  # read by the next _json -> _cors
            if data.get("extension_origin") != origin:
                self._json(403, {"ok": False, "error": "origin_mismatch"})
                return
            try:
                new_token = store.complete(ws, data.get("code"), origin)
            except CaptureError as err:
                self._json(err.status, {"ok": False, "error": err.code})
                return
            except PersistenceError as err:
                self._json(500, {"ok": False, "error": str(err), "durable": False})
                return
            self._json(201, {"ok": True, "token": new_token, "workspace_label": ws}, scrub=False)
            return

        if path == "/v1/capture/highlight" or (
                path == "/v1/capture/status" and token is not None):
            refused = store.check(ws, token, origin)
            if refused is not None:
                self._json(refused[0], {"ok": False, "error": refused[1]})
                return
            if path == "/v1/capture/status" and method == "GET":
                self._capture_cors = True
                self._json(200, {"ok": True, "paired": True, "workspace_label": ws})
                return
            if method != "POST" or path == "/v1/capture/status":
                self._json(404, {"ok": False, "error": "not_found"})
                return
            data = self._read_json(path)
            if data is None:
                return
            self._capture_cors = True
            self._excerpt_write(201, lambda: core.create_excerpt(data, via_capture=True))
            return

        if not self._ui_request_allowed():
            self._json(403, {"ok": False, "error": "forbidden_origin"})
            return
        if path == "/v1/capture/pair" and method == "POST":
            if self._read_json(path) is None:
                return
            self._json(201, {"ok": True, **store.new_code(ws)})
            return
        if path == "/v1/capture/pair" and method == "DELETE":
            try:
                revoked = store.revoke(ws)
            except PersistenceError as err:
                self._json(500, {"ok": False, "error": str(err), "durable": False})
                return
            self._json(200, {"ok": True, "revoked": revoked})
            return
        if path == "/v1/capture/status" and method == "GET":
            pair = store.pairing(ws)
            extra = {"extension_origin": pair["extension_origin"], "paired_at": pair["created_at"]} if pair else {}
            self._json(200, {"ok": True, "paired": pair is not None, **extra})
            return
        self._json(404, {"ok": False, "error": "not_found"})

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(204)
        self._cors()
        self._send_connection_header()
        self.end_headers()
        self._finish_response_lifecycle()

    def do_HEAD(self) -> None:  # noqa: N802
        response = UiFiles(UI_DIST).respond(self.path)
        if response is None:
            self.send_error(501, "Unsupported method ('HEAD')")
            return
        self._write_ui(response, head_only=True)

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        if path.startswith("/v1/capture/"):
            self._capture_route("GET", path)
            return
        if (self.headers.get("Origin") or "").startswith("chrome-extension://"):
            # M5: an extension reads only /v1/capture/*, never the person's other data.
            self._json(403, {"ok": False, "error": "forbidden_origin"})
            return
        response = UiFiles(UI_DIST).respond(self.path)
        if response is not None:
            self._write_ui(response)
            return
        qs = parse_qs(parsed.query)
        if path.startswith("/v1/connectors/gdrive/"):
            self._gdrive_route("GET", path, qs, {})
            return
        core = get_core()

        if path.startswith("/v1/collections/"):
            self._collection_route(core, "GET", path, {})
            return

        if path == "/v1/essence":
            from sai.runtime.essence import saved

            qs = parse_qs(urlparse(self.path).query)
            found = saved(core, {"region_id": (qs.get("region_id") or [""])[0], "topic": (qs.get("topic") or [""])[0],
                                 "source_ids": (qs.get("source_ids") or [""])[0],
                                 "language": (qs.get("language") or [""])[0]})
            self._json(200, {"ok": True, "essence": found})
            return

        if path == "/v1/claims" or path.startswith("/v1/claims/"):
            self._claims_route(core, "GET", path)
            return

        if path == "/v1/library" or path.startswith("/v1/library/"):
            self._library_route(core, "GET", path)
            return

        if path == "/v1/domain-reports" or path.startswith("/v1/domain-reports/"):
            self._domain_report_route(core, "GET", path, {})
            return

        if path.startswith("/v1/attachments/") and path.endswith("/preview"):
            self._attachment_preview(core, path[len("/v1/attachments/"):-len("/preview")])
            return

        if path.startswith("/v1/turns/"):
            # RUNTIME-DURABILITY-001: where one logical send stands — the
            # authoritative answer to "did my message arrive?". Unknown, foreign
            # or malformed keys are all simply not found.
            key = path[len("/v1/turns/"):]
            thread = (qs.get("thread_id") or [None])[0]
            status = core.turn_status(key, thread) if turns.valid_client_turn_id(key) else None
            if status is None:
                self._json(404, {"ok": False, "error": "turn_not_found"})
            else:
                self._json(200, {"ok": True, "turn": status})
            return

        if path.startswith("/v1/attachments/"):
            # Metadata only: bytes are never served back in 003A.
            try:
                rec = core.attachments.resolve(path[len("/v1/attachments/"):], core.workspace_id)
            except AttachmentError as exc:
                self._json(exc.status, exc.payload())
                return
            # RUNTIME-CHAT-003B: plus where extraction stands (PENDING until first use).
            self._json(200, {"ok": True, "attachment": core.attachments.receipt(rec)})
            return

        if path in ("/v1/status", "/status", "/health"):
            status = core.safe_status()
            status["runtime_identity"] = {**status.get("runtime_identity", {}), "port": _BOUND_PORT}
            self._json(200, {"ok": True, **status})
            return

        if path in ("/v1/providers/keys", "/providers/keys"):
            # Status only — never includes raw secrets
            self._json(200, {"ok": True, "providers": list_key_status()})
            return

        if path == "/v1/providers":
            self._json(200, {"ok": True, **scrub_secrets(control_view(core.router))})
            return

        if path == "/v1/settings/reflex":
            self._json(200, {"ok": True, **core.reflex.status()})
            return

        if path == "/v1/settings/read-now":
            self._json(200, _read_now_view(core))
            return
        if path == "/v1/first-run":
            self._json(200, _first_run_view(core))
            return
        if path == "/v1/settings/research-search":
            self._json(200, {"ok": True, **core.search_status()})
            return
        if path == "/v1/settings/data-skips":
            self._json(200, {"ok": True, "skipped": data_compat.skipped(core), "kept": data_compat.kept(core)})
            return

        # LIVING-004B: read-only Research history (states, refs, short quotes — no page text).
        if path == "/v1/research":
            try:
                limit = max(1, min(int((qs.get("limit") or ["20"])[0]), 100))
            except ValueError:
                limit = 20
            runs = core.research.store.list(workspace_id=core.workspace_id, limit=limit)
            self._json(200, {"ok": True, "runs": [scrub_secrets(research_summary(r)) for r in runs]})
            return
        if path.startswith("/v1/research/"):
            rec = core.research.store.get(path[len("/v1/research/"):])
            if rec is None or rec.get("workspace_id") != core.workspace_id:
                self._json(404, {"ok": False, "error": "research_run_not_found"})
                return
            self._json(200, {"ok": True, "run": scrub_secrets(rec)})
            return

        if path.startswith("/v1/providers/") and path.endswith("/models"):
            # RUNTIME-SETTINGS-GROQ-001: the model picker, from the provider's
            # own /models (cached), or the config list when that fails.
            name = path[len("/v1/providers/") : -len("/models")]
            provider = core.router.providers.get(name)
            if provider is None or name == "mock":
                self._json(404, {"ok": False, "error": "unknown_provider"})
                return
            view = _MODEL_CATALOG.view(name, provider, _config_models(name), refresh=(qs.get("refresh") or ["0"])[0] == "1")
            self._json(200, {"ok": True, **view})
            return

        if path == "/v1/system":
            self._json(200, {"ok": True, **_system_view(core)})
            return

        if path in ("/v1/events", "/events") and qs.get("stream") == ["jobs"]:
            self._job_stream(core)
            return

        if path in ("/v1/events", "/events"):
            limit = self._bounded_int(qs, "limit", 100, 1, 500)
            if limit is None:
                self._json(400, {"ok": False, "error": "invalid_limit"})
                return
            run_id = (qs.get("run_id") or [None])[0]
            if run_id:
                events = core.get_events_for_run(run_id)
            else:
                events = core.recent_events(limit)
            self._json(
                200,
                {
                    "ok": True,
                    "count": len(events),
                    "events": events,
                },
            )
            return

        if path.startswith("/v1/runs/") and path.endswith("/summary"):
            run_id = path[len("/v1/runs/") : -len("/summary")]
            self._json(200, {"ok": True, "summary": core.run_summary(run_id)})
            return

        if path.startswith("/v1/runs/") and path.endswith("/outcome"):
            run_id = path[len("/v1/runs/") : -len("/outcome")]
            outcome = core.get_outcome(run_id)
            if outcome is None:
                self._json(404, {"ok": False, "error": "not_found"})
            else:
                self._json(200, {"ok": True, "outcome": outcome})
            return

        if path == "/v1/letter/today":
            if not self._ui_request_allowed():
                self._json(403, {"ok": False, "error": "forbidden_origin"})
                return
            offset = self._bounded_int(qs, "tz_offset_minutes", 0, -840, 840)
            if offset is None:
                self._json(400, {"ok": False, "error": "invalid_tz_offset"})
                return
            from sai.runtime import letter

            self._json(200, {"ok": True, "letter": letter.today_letter(
                tenant_id=core.workspace_id, offset_minutes=offset, writer=letter.router_writer(core.router),
                context=letter.confirmed_context(core.personal_context, core.workspace_id),
                tally=letter.store_tally(core), retry=(qs.get("retry") or [""])[0] == "1")})
            return

        if path == "/v1/changes":
            from sai.changes import ChangeLogStore

            offset = self._bounded_int(qs, "tz_offset_minutes", 0, -840, 840)
            if offset is None:
                self._json(400, {"ok": False, "error": "invalid_tz_offset"})
                return
            try:
                result = ChangeLogStore().query(
                    since=(qs.get("since") or [""])[0], until=(qs.get("until") or [""])[0],
                    kind=(qs.get("kind") or [""])[0], tenant_id=core.workspace_id, offset_minutes=offset)
            except (ValueError, OverflowError):
                self._json(400, {"ok": False, "error": "invalid_time"})
                return
            self._json(200, {"ok": True, **result})
            return

        if path in ("/v1/outcomes", "/outcomes"):
            limit = self._bounded_int(qs, "limit", 20, 1, 500)
            if limit is None:
                self._json(400, {"ok": False, "error": "invalid_limit"})
                return
            items = core.list_outcomes(limit)
            self._json(200, {"ok": True, "count": len(items), "outcomes": items})
            return

        if path in ("/v1/conversations", "/conversations"):
            limit = self._bounded_int(qs, "limit", 50, 1, 500)
            if limit is None:
                self._json(400, {"ok": False, "error": "invalid_limit"})
                return
            status = (qs.get("status") or [None])[0]
            threads = core.list_threads(status=status, limit=limit)
            self._json(200, {"ok": True, "count": len(threads), "threads": threads})
            return

        if path.startswith("/v1/conversations/") and path.endswith("/messages"):
            thread_id = path[len("/v1/conversations/") : -len("/messages")]
            if (qs.get("limit") or [None])[0] is None:
                message_limit = None
            else:
                message_limit = self._bounded_int(qs, "limit", 1, 1, 500)
                if message_limit is None:
                    self._json(400, {"ok": False, "error": "invalid_limit"})
                    return
            messages = core.list_thread_messages(thread_id, limit=message_limit)
            if messages is None:
                self._json(404, {"ok": False, "error": "not_found"})
            else:
                self._json(200, {"ok": True, "count": len(messages), "messages": messages})
            return

        if path.startswith("/v1/conversations/"):
            thread_id = path[len("/v1/conversations/") :]
            detail = core.get_thread(thread_id)
            if detail is None:
                self._json(404, {"ok": False, "error": "not_found"})
            else:
                self._json(200, {"ok": True, "thread": detail})
            return

        if path in ("/v1/home", "/home"):
            self._json(200, {"ok": True, "home": core.cognitive_home_state()})
            return

        if path == "/v1/reviews/weekly":
            from sai.runtime import weekly

            if not self._ui_request_allowed():
                self._json(403, {"ok": False, "error": "forbidden_origin"})
                return
            offset = self._bounded_int(qs, "tz_offset_minutes", 0, -840, 840)
            if offset is None:
                self._json(400, {"ok": False, "error": "invalid_tz_offset"})
                return
            self._daily(200, lambda: weekly.weekly_view(core, (qs.get("week") or [""])[0] or None, offset))
            return

        if path.startswith("/v1/reviews/") or path.startswith("/reviews/"):
            prefix = "/v1/reviews/" if path.startswith("/v1/reviews/") else "/reviews/"
            review_id = path[len(prefix):]
            review = core.get_review(review_id)
            if review is None:
                self._json(404, {"ok": False, "error": "not_found"})
            else:
                self._json(200, {"ok": True, "review": review})
            return

        if path in ("/v1/proposals", "/proposals"):
            limit = self._bounded_int(qs, "limit", 20, 1, 500)
            if limit is None:
                self._json(400, {"ok": False, "error": "invalid_limit"})
                return
            status = (qs.get("status") or [None])[0]
            items = core.list_proposals(status=status, limit=limit)
            self._json(200, {"ok": True, "count": len(items), "proposals": items})
            return

        if path.startswith("/v1/proposals/") or path.startswith("/proposals/"):
            prefix = "/v1/proposals/" if path.startswith("/v1/proposals/") else "/proposals/"
            proposal_id = path[len(prefix):]
            proposal = core.get_proposal(proposal_id)
            if proposal is None:
                self._json(404, {"ok": False, "error": "not_found"})
            else:
                self._json(200, {"ok": True, "proposal": proposal})
            return

        if path in ("/v1/runs", "/runs"):
            limit = self._bounded_int(qs, "limit", 20, 1, 500)
            if limit is None:
                self._json(400, {"ok": False, "error": "invalid_limit"})
                return
            runs = core.list_runs(limit)
            self._json(200, {"ok": True, "count": len(runs), "runs": runs})
            return

        if path in ("/v1/context", "/context"):
            category = (qs.get("category") or [None])[0]
            if category:
                items = core.personal_context.list_by_category(category, workspace_id=core.workspace_id)
            else:
                items = core.personal_context.list_active(workspace_id=core.workspace_id)
            self._json(
                200,
                {"ok": True, "count": len(items), "items": [i.to_safe_dict() for i in items]},
            )
            return

        if path == "/v1/about-you":
            self._json(200, {"ok": True, **_about_you_view(core)})
            return

        if path == "/v1/self/portrait":
            # ADR-120: the article as the person sees it, whether a write is running, and the last run.
            self._json(200, {"ok": True, **core.portrait.state()})
            return

        if path == "/v1/self/document":
            # SELF-DOCUMENT-001: built on each read, this runtime's Workspace only.
            self._json(200, {"ok": True, "document": self_document.build_document(core)})
            return

        # --- Personal World (WORLD-001A) -----------------------------------
        #
        # Read-only debug surface: the current Self items (active, any
        # lifecycle — including CANDIDATE inferences that select_relevant_context
        # never puts in front of a model) and recent Domain signals, so a
        # future UI/test can inspect provenance/lifecycle without reading
        # data/context or data/world JSONL by hand.

        if path in ("/v1/world", "/world"):
            self_items = core.personal_context.list_active(workspace_id=core.workspace_id)
            signals = core.world.domain_signals.list_recent(workspace_id=core.workspace_id)
            domains = core.domain_candidates.list_active(workspace_id=core.workspace_id)
            resolver = core.key_resolver()  # one per request
            self._json(
                200,
                {
                    "ok": True,
                    "enabled": core.world.enabled,
                    "self_items": [i.to_safe_dict() for i in self_items],
                    "domain_signals": [s.to_safe_dict() for s in signals],
                    "domain_candidates": [d.to_safe_dict(resolver) for d in domains],
                },
            )
            return

        if path in ("/v1/world/domain-signals", "/world/domain-signals"):
            signals = core.world.domain_signals.list_recent(workspace_id=core.workspace_id)
            self._json(
                200,
                {"ok": True, "count": len(signals), "signals": [s.to_safe_dict() for s in signals]},
            )
            return

        # WORLD-001B — DomainCandidates: PROVISIONAL, never a Galaxy, never
        # auto-confirmed. ?all=1 includes REJECTED rows for audit.
        if path in ("/v1/world/domains", "/world/domains"):
            include_all = (qs.get("all") or ["0"])[0] == "1"
            domains = (
                core.domain_candidates.list_all(workspace_id=core.workspace_id)
                if include_all
                else core.domain_candidates.list_active(workspace_id=core.workspace_id)
            )
            resolver = core.key_resolver()  # one per request
            self._json(
                200,
                {"ok": True, "count": len(domains), "domains": [d.to_safe_dict(resolver) for d in domains]},
            )
            return

        if path.startswith("/v1/world/domains/") or path.startswith("/world/domains/"):
            prefix = "/v1/world/domains/" if path.startswith("/v1/world/domains/") else "/world/domains/"
            domain_id = path[len(prefix):]
            domain = core.domain_candidates.get(domain_id)
            if domain is None or domain.workspace_id != core.workspace_id:
                self._json(404, {"ok": False, "error": "not_found"})
            else:
                self._json(200, {"ok": True, "domain": domain.to_safe_dict(core.key_resolver())})
            return

        # WORLD-001C — the one read a future UI should use instead of
        # fishing across /v1/context, /v1/world/domains and /v1/universe
        # separately: Self + Domains + Knowledge + Placements, already
        # cross-referenced and REJECTED-filtered.
        if path in ("/v1/world/graph", "/world/graph"):
            from sai.runtime.versions import ensure_today_snapshot

            ensure_today_snapshot(core)
            self._json(200, {"ok": True, "graph": core.world_graph.build()})
            return

        if path in ("/v1/world/links", "/v1/world/unknowns"):
            from sai.runtime import world_links

            if path.endswith("links"):
                self._json(200, {"ok": True, "links": world_links.links(core)})
            else:
                self._json(200, {"ok": True, "unknowns": world_links.unknowns(core)})
            return

        if path == "/v1/world/districts":
            if not self._ui_request_allowed():
                self._json(403, {"ok": False, "error": "forbidden_origin"})
                return
            offset = self._bounded_int(qs, "tz_offset_minutes", 0, -840, 840)
            if offset is None:
                self._json(400, {"ok": False, "error": "invalid_tz_offset"})
                return
            from sai.runtime import district

            self._json(200, {"ok": True, "districts": district.districts(core, offset)})
            return

        if path == "/v1/world/history":
            if not self._ui_request_allowed():
                self._json(403, {"ok": False, "error": "forbidden_origin"})
                return
            from sai.runtime.versions import ensure_today_snapshot, history

            ensure_today_snapshot(core)
            since = (parse_qs(urlparse(self.path).query).get("since") or [""])[0]
            # One snapshot per day repeats most of the day before, so gzip shrinks it about 100x.
            self._json(200, {"ok": True, "snapshots": history(core, since)}, gzip_ok=True)
            return

        if path.startswith("/v1/versions/"):
            from urllib.parse import unquote

            from sai.runtime.versions import list_versions

            subject_id = unquote(path[len("/v1/versions/"):])
            language = (parse_qs(urlparse(self.path).query).get("language") or [""])[0]
            self._json(200, {"ok": True, "subject_id": subject_id,
                             "versions": list_versions(core, subject_id, language)})
            return

        # WORLD-001E: heavy-use observability. Every count/list below already
        # exists across /v1/world, /v1/world/placements and /v1/status
        # separately — this is that same data in one read-only call, for
        # debugging real usage without stitching four requests together by
        # hand. It does NOT add new persistence: a per-turn SKIP decision
        # (routing chose not to write anything) still isn't retrievable after
        # the fact, since nothing about a skip is ever written anywhere —
        # only the immediate /v1/chat response for that turn carries it.
        if path in ("/v1/world/debug", "/world/debug"):
            self_items = core.personal_context.list_active(workspace_id=core.workspace_id)
            signals = core.world.domain_signals.list_recent(workspace_id=core.workspace_id)
            domains_active = core.domain_candidates.list_active(workspace_id=core.workspace_id)
            domains_all = core.domain_candidates.list_all(workspace_id=core.workspace_id)
            placements = core.domain_placements.list_all(workspace_id=core.workspace_id)
            last_run = core.last_run.to_safe_dict() if core.last_run else None
            # WORLD-001E.2 — recent post-turn cognition jobs. This is the
            # thing that closes the "current-state only" gap WORLD-001E's
            # own report flagged: a turn's world/domain_formation/growth
            # metadata used to be visible ONLY in that turn's own
            # synchronous /v1/chat response; now the job itself is the
            # durable, inspectable record of what happened on that turn,
            # queryable well after the fact.
            recent_jobs = core.cognition_jobs.list_recent(workspace_id=core.workspace_id, limit=10)
            self._json(
                200,
                {
                    "ok": True,
                    "enabled": core.world.enabled,
                    "counts": {
                        "self_items_active": len(self_items),
                        "self_items_by_category": dict(Counter(i.category for i in self_items)),
                        "self_items_by_origin": dict(Counter(i.origin for i in self_items)),
                        "domain_signals": len(signals),
                        "domain_candidates_active": len(domains_active),
                        "domain_candidates_by_lifecycle": dict(Counter(d.lifecycle for d in domains_all)),
                        "domain_placements": len(placements),
                        "cognition_jobs": dict(Counter(j.status for j in core.cognition_jobs.list_recent(workspace_id=core.workspace_id, limit=200))),
                    },
                    "recent_domain_signals": [s.to_safe_dict() for s in signals[:10]],
                    "recent_cognition_jobs": [j.to_summary_dict() for j in recent_jobs],
                    "last_run": (
                        {
                            "run_id": last_run.get("run_id"),
                            "status": last_run.get("status"),
                            "selected_provider": last_run.get("selected_provider"),
                            "selected_model": last_run.get("selected_model"),
                            "degraded": last_run.get("degraded"),
                            "warnings": last_run.get("warnings"),
                            "errors": last_run.get("errors"),
                        }
                        if last_run
                        else None
                    ),
                },
            )
            return

        # WORLD-001E.1 — read-only list of this workspace's reset/restore
        # snapshots (dev/debug surface; a polished Restore UI is optional
        # for v0.1). Never exposes a raw filesystem path — snapshot_id is
        # an opaque identifier, resolved back to a path only internally by
        # PersonalWorldResetService.
        if path in ("/v1/world/reset/snapshots", "/world/reset/snapshots"):
            limit = self._bounded_int(qs, "limit", 20, 1, 500)
            if limit is None:
                self._json(400, {"ok": False, "error": "invalid_limit"})
                return
            snapshots = core.world_reset.list_snapshots(limit=limit)
            self._json(200, {"ok": True, "count": len(snapshots), "snapshots": snapshots})
            return

        # WORLD-001E.2 — read-only post-turn cognition job inspection. A UI
        # polls GET /v1/cognition/jobs/{id} using the job_id every /v1/chat
        # response already carries; the bounded list is the observability
        # surface for "what has cognition been doing lately" GET /v1/world/debug
        # also summarizes. to_summary_dict() never includes user_text/
        # assistant_text — this stays a status/diagnostic view, not a
        # transcript export.
        if path.startswith("/v1/cognition/jobs/") or path.startswith("/cognition/jobs/"):
            prefix = "/v1/cognition/jobs/" if path.startswith("/v1/cognition/jobs/") else "/cognition/jobs/"
            job_id = path[len(prefix):]
            job = core.cognition_jobs.get(job_id)
            if job is None or job.workspace_id != core.workspace_id:
                self._json(404, {"ok": False, "error": "not_found"})
            else:
                self._json(200, {"ok": True, "job": job.to_summary_dict()})
            return

        if path in ("/v1/cognition/jobs", "/cognition/jobs"):
            # WORLD-UI-003: ?run_id= finds one turn's job without scanning a
            # recent window — Home's runtime circuit replays an older turn
            # (or rebuilds after a reload) from run_id, which every message
            # already carries.
            run_id = (qs.get("run_id") or [None])[0]
            if run_id:
                job = core.cognition_jobs.get_for_run(str(run_id), workspace_id=core.workspace_id)
                jobs = [job] if job is not None else []
                self._json(200, {"ok": True, "count": len(jobs), "jobs": [j.to_summary_dict() for j in jobs]})
                return
            limit = self._bounded_int(qs, "limit", 20, 1, 500)
            if limit is None:
                self._json(400, {"ok": False, "error": "invalid_limit"})
                return
            jobs = core.cognition_jobs.list_recent(workspace_id=core.workspace_id, limit=limit)
            self._json(200, {"ok": True, "count": len(jobs), "jobs": [j.to_summary_dict() for j in jobs]})
            return

        # --- Live Knowledge Growth (LIVING-003) ----------------------------

        if path in ("/v1/universe", "/universe"):
            universe = core.growth.universe()
            self._json(
                200,
                {
                    "ok": True,
                    "universe": {
                        "id": universe.id,
                        "title": universe.title,
                        "owner_id": universe.owner_id,
                        "workspace_id": universe.workspace_id,
                    },
                    "growth_enabled": core.growth.enabled,
                    "growth": {"enabled": core.growth.enabled,
                               "conversation_enabled": core.growth.conversation_enabled},
                    "totals": core.growth.totals(),
                    "candidates": core.growth.list_knowledge_nodes(limit=200),
                },
            )
            return

        if path == "/v1/memory":
            kind = (qs.get("kind") or [None])[0]
            limit = self._bounded_int(qs, "limit", 50, 1, 200)
            if kind is not None and kind not in ("CASE", "PATTERN", "PROCEDURE"):
                self._json(400, {"ok": False, "error": "invalid_kind"})
                return
            if limit is None:
                self._json(400, {"ok": False, "error": "invalid_limit"})
                return
            items = core.memory_list(kind=kind, status=(qs.get("status") or [None])[0], limit=limit)
            self._json(200, {"ok": True, "count": len(items), "items": items})
            return

        if path == "/v1/metrics/north-star":
            self._json(200, {"ok": True, **core.north_star()})
            return

        if path == "/v1/skills":
            rows = core.skills.list(core.workspace_id)
            self._json(200, {"ok": True, "count": len(rows), "skills": [s.summary() for s in rows]})
            return

        if path.startswith("/v1/skills/"):
            self._skill_get(core, path)
            return

        if path == "/v1/daily/reviews":
            limit = self._bounded_int(qs, "limit", 30, 1, 400)
            if limit is None:
                self._json(400, {"ok": False, "error": "invalid_limit"})
                return
            rows = core.daily.list_reviews(core.workspace_id, limit)
            self._json(200, {"ok": True, "count": len(rows), "reviews": [r.to_dict() for r in rows]})
            return

        if path == "/v1/daily/sources":
            self._daily(200, core.daily_sources)
            return

        if path.startswith("/v1/daily/") and path.count("/") == 3:
            self._daily(200, lambda: core.daily_view(path[len("/v1/daily/"):]))
            return

        if path.startswith("/v1/daily/") and path.endswith("/recall") and path.count("/") == 4:
            offset = self._bounded_int(qs, "tz_offset_minutes", 0, -840, 840)
            if offset is None:
                self._json(400, {"ok": False, "error": "invalid_tz_offset"})
                return
            self._daily(200, lambda: core.daily_recall(path[len("/v1/daily/"):-len("/recall")], offset))
            return

        if path == "/v1/workspace/together":
            offset = self._bounded_int(qs, "tz_offset_minutes", 0, -840, 840)
            if offset is None:
                self._json(400, {"ok": False, "error": "invalid_tz_offset"})
                return
            self._json(200, {"ok": True, **core.together(offset)})
            return

        if path == "/v1/activity/year":
            days = self._bounded_int(qs, "days", 371, 1, 400)
            offset = self._bounded_int(qs, "tz_offset_minutes", 0, -840, 840)
            if days is None or offset is None:
                self._json(400, {"ok": False, "error": "invalid_days" if days is None else "invalid_tz_offset"})
                return
            self._json(200, {"ok": True, "days": core.activity_year(days, offset)})
            return

        if path == "/v1/highlights":
            raw = (qs.get("limit") or ["100"])[0]
            if not (raw.isascii() and raw.isdecimal()) or not 1 <= int(raw) <= 500:
                self._json(400, {"ok": False, "error": "invalid_limit"})
                return
            rows = core.excerpts.list(workspace_id=core.workspace_id, thread_id=(qs.get("thread_id") or [None])[0],
                                      concept_ref=(qs.get("concept_ref") or [None])[0], limit=int(raw))
            labels = core.growth.known_concepts()
            self._json(200, {"ok": True, "count": len(rows), "items": [core.excerpt_view(e, labels) for e in rows]})
            return

        if path in ("/v1/growth", "/growth"):
            limit = self._bounded_int(qs, "limit", 20, 1, 500)
            if limit is None:
                self._json(400, {"ok": False, "error": "invalid_limit"})
                return
            self._json(
                200,
                {
                    "ok": True,
                    "enabled": core.growth.enabled,
                    "conversation_enabled": core.growth.conversation_enabled,
                    "totals": core.growth.totals(),
                    "events": core.growth.recent_events(limit=limit),
                },
            )
            return

        if path in ("/v1/growth/candidates", "/growth/candidates"):
            limit = self._bounded_int(qs, "limit", 200, 1, 500)
            if limit is None:
                self._json(400, {"ok": False, "error": "invalid_limit"})
                return
            self._json(
                200,
                {
                    "ok": True,
                    "candidates": core.growth.list_candidates(
                        status=(qs.get("status") or [None])[0],
                        kind=(qs.get("kind") or [None])[0],
                        limit=limit,
                    ),
                },
            )
            return

        if path.startswith("/v1/growth/candidates/"):
            candidate_id = path[len("/v1/growth/candidates/") :]
            candidate = core.growth.get_candidate(candidate_id)
            if candidate is None:
                self._json(404, {"ok": False, "error": "candidate_not_found"})
                return
            self._json(200, {"ok": True, "candidate": candidate})
            return

        if path in ("/v1/knowledge/search", "/knowledge/search"):
            q = (qs.get("q") or [""])[0]
            retriever = KnowledgeRetriever(core.knowledge, aliases=core.source_aliases)
            retriever.withdrawn = core.library.withdrawn_refs
            try:
                items = retriever.retrieve(request_text=q, workspace_id=core.workspace_id)
            except AmbiguousReferenceError as exc:
                self._json(400, {"ok": False, "error": str(exc)})
                return
            self._json(
                200,
                {
                    "ok": True,
                    "count": len(items),
                    "items": [
                        {
                            "scope_id": i.scope_id,
                            "bundle_id": i.bundle_id,
                            "object_id": i.object_id,
                            "source_id": i.source_id,
                            "type": i.type,
                            "title": i.title,
                            "excerpt": i.excerpt,
                            "score": i.score,
                        }
                        for i in items
                    ],
                },
            )
            return

        if path in ("/v1/knowledge", "/knowledge"):
            gone = core.library.withdrawn_ids(core.workspace_id)  # a deleted source is not listed
            sources = [s for s in core.knowledge.list_sources(scope_id=core.workspace_id) if s.id not in gone]
            self._json(
                200,
                {
                    "ok": True,
                    "count": len(sources),
                    "sources": [
                        {
                            "id": s.id,
                            "title": s.title,
                            "source_kind": s.source_kind.value,
                            # Where this came from. Stored at ingestion and
                            # exposed here so "show me the original" is one
                            # click rather than a trip through the YAML —
                            # which is the whole reason imported knowledge
                            # keeps a uri (REALUSE-CORR-003).
                            "uri": s.uri,
                            # SEC-SOURCE-PATH-001: the uri itself goes out only
                            # as a web link; a local file is named as one.
                            "location": ("WEB" if safe_url(s.uri) else "LOCAL_FILE") if s.uri else None,
                            "segment_count": len(core.knowledge.get_segments(s.id, scope_id=core.workspace_id)),
                        }
                        for s in sources
                    ],
                },
            )
            return

        self._json(404, {"ok": False, "error": "not_found"})

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path.startswith("/v1/capture/"):
            self._capture_route("POST", path)
            return
        if self._reject_untrusted_mutation():
            return
        if path in ("/v1/attachments", "/attachments"):
            self._upload_attachment()
            return
        data = self._read_json(path)
        if data is None:
            return
        if path.startswith("/v1/connectors/gdrive/"):
            self._gdrive_route("POST", path, {}, data)
            return
        core = get_core()

        if path == "/v1/collections" or path.startswith("/v1/collections/"):
            self._collection_route(core, "POST", path, data)
            return

        if path.startswith("/v1/claims/"):
            self._claims_route(core, "POST", path, data)
            return

        if path.startswith("/v1/library/"):
            self._library_route(core, "POST", path, data)
            return

        if path.startswith("/v1/domain-reports/"):
            self._domain_report_route(core, "POST", path, data)
            return

        if path == "/v1/sources/read":
            url = str(data.get("url") or "").strip()
            if not url.lower().startswith(("http://", "https://")):
                self._json(400, {"ok": False, "error": "url must be an http(s) link"})
                return
            try:
                self._json(200, {"ok": True, "source": core.read_source(url)})
            except ValueError as exc:
                self._json(400, {"ok": False, "error": str(exc)})
            return

        if path == "/v1/highlights/suggest":
            try:
                self._json(200, {"ok": True, **core.suggest_excerpt(data)})
            except ExcerptError as err:
                self._json(err.status, {"ok": False, "error": err.code})
            return

        if path == "/v1/highlights":
            self._excerpt_write(201, lambda: core.create_excerpt(data))
            return

        if path.startswith("/v1/daily/") and path.endswith("/review/case") and path.count("/") == 5:
            self._daily(200, lambda: core.daily_review_case(path[len("/v1/daily/"):-len("/review/case")]))
            return

        if path == "/v1/skills/import":
            self._skill(201, lambda: {"skill": core.skill_import(data).view()})
            return

        if path == "/v1/skills/draft":
            self._skill(200, lambda: core.skill_draft(data.get("pattern_id")))
            return

        if path == "/v1/skills":
            self._skill(201, lambda: {"skill": core.skill_create(data).view()})
            return

        if path.startswith("/v1/skills/") and path.endswith("/install") and path.count("/") == 4:
            skill_id = path[len("/v1/skills/"):-len("/install")]
            self._skill(200, lambda: {"skill": core.skills.set_status(
                skill_id, core.workspace_id, "ENABLED", install=True).view()})
            return

        if path.startswith("/v1/daily/") and path.count("/") == 4:
            day, action = path[len("/v1/daily/"):].split("/")
            if action == "draft":
                self._daily(200, lambda: core.daily_draft(day))
                return
            if action == "review":
                self._daily(200, lambda: core.save_daily_review(day, data))
                return
            if action == "recall":
                self._daily(200, lambda: core.answer_daily_recall(day, data))
                return

        if path == "/v1/runtime/shutdown":
            # Only the Vite plugin that spawned this process may stop it
            # (RUNTIME-SHUTDOWN-DEV-ONLY-001). A missing or wrong token looks
            # like any other unknown route. The token never leaves the env /
            # the restart header; it is not logged or returned.
            expected = (os.environ.get("SAI_SHUTDOWN_TOKEN") or "").strip()
            got = (self.headers.get("X-Sai-Shutdown-Token") or "").strip()
            if (
                not expected
                or not got
                or len(expected) != len(got)
                or not secrets.compare_digest(expected, got)
            ):
                self._json(404, {"ok": False, "error": "not_found"})
                return
            self._json(200, {"ok": True, "shutting_down": True})
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return

        if path == "/v1/settings/reflex":
            # ADR-073: the Reflex shadow switch. Off by default; the key stays in the environment.
            try:
                core.router.settings.update_reflex(**{k: data[k] for k in provider_settings.REFLEX_SWITCHES if k in data})
            except ValueError as exc:
                self._json(400, {"ok": False, "error": str(exc)})
                return
            except OSError as exc:
                self._settings_not_saved(exc)
                return
            self._json(200, {"ok": True, **core.reflex.status()})
            return

        if path == "/v1/first-run":
            try:
                core.router.settings.mark_first_run_done(core.workspace_id)
            except OSError as exc:
                self._settings_not_saved(exc)
                return
            self._json(200, _first_run_view(core))
            return

        if path == "/v1/settings/read-now":
            # RUNTIME-SETTINGS-003: the YouTube auto-transcript toggle. Saved
            # with the other preferences and applied to the live service; it
            # never touches credentials or provider routes.
            try:
                core.router.settings.update_read_now(youtube_model_transcript=data.get("youtube_model_transcript"))
            except ValueError as exc:
                self._json(400, {"ok": False, "error": str(exc)})
                return
            except OSError as exc:
                self._settings_not_saved(exc)
                return
            core.read_now.model_transcript = youtube_transcript_setting(core.router.settings)[0]
            self._json(200, _read_now_view(core))
            return

        if path == "/v1/providers/chain":
            # MODEL-CHAIN-SETTINGS-001: the Owner's provider order and who may be fallback.
            router = core.router
            try:
                router.settings.update_chain(order=data.get("order"), fallback=data.get("fallback") or {})
            except ValueError as exc:
                self._json(400, {"ok": False, "error": str(exc)})
                return
            except OSError as exc:
                self._settings_not_saved(exc)
                return
            self._json(200, {"ok": True, **scrub_secrets(control_view(router))})
            return

        if path == "/v1/providers/check-all":
            # Each time the UI opens: start one background round, answer at once.
            started = _model_sweep(core.router).start()
            self._json(200, {"ok": True, "started": started, **scrub_secrets(control_view(core.router))})
            return

        if path.startswith("/v1/providers/") and path.rsplit("/", 1)[-1] in ("settings", "check", "login", "logout"):
            # RUNTIME-SETTINGS-002: change a route or test it, live — the
            # next request uses the new model with no restart.
            name, action = path[len("/v1/providers/") :].rsplit("/", 1)
            router = core.router
            if name not in router.providers or name == "mock":
                self._json(404, {"ok": False, "error": "unknown_provider"})
                return
            if action in ("login", "logout"):
                provider = router.providers[name]
                if not hasattr(provider, "start_login"):
                    self._json(404, {"ok": False, "error": "unsupported"})
                    return
                started = provider.start_login() if action == "login" else provider.logout()
                router._availability_cache.pop(name, None)
                extra = {"login": started} if action == "login" else {}
                self._json(200, {"ok": True, **extra, **scrub_secrets(control_view(router))})
                return
            raw_model = data.get("model")
            model = str(raw_model).strip() if raw_model else None
            check = None
            if action == "settings":
                enabled = data.get("enabled")
                forced_by = enabled_forced_by(router, name)
                if enabled is not None and forced_by:
                    self._json(409, {"ok": False, "error": f"controlled by {forced_by}"})
                    return
                if enabled is not None and not isinstance(enabled, bool):
                    self._json(400, {"ok": False, "error": "enabled must be a JSON boolean"})  # "false" must not enable
                    return
                try:
                    router.settings.update(
                        name, model="" if raw_model == "" else model, enabled=None if enabled is None else bool(enabled)
                    )
                except (ValueError, KeyError, TypeError) as exc:
                    self._json(400, {"ok": False, "error": str(exc)})
                    return
                except OSError as exc:
                    self._settings_not_saved(exc)
                    return
                router.apply_settings()
                # A settings change rechecks the route it changed — not every
                # model of the provider: switching away from an exhausted
                # qwen-plus must leave qwen-plus blocked.
                router.health.clear(name, router.providers[name].model)
                router._availability_cache.pop(name, None)
                # check: false (Home's model switch) saves only; it never spends a request.
                verify = data.get("check", True) is not False
                if model and verify:
                    check = router.check_route(name, model)
                elif model:
                    router.health.mark_unverified(name, model)
            else:
                verify = True
                check = router.check_route(name, model)
            extra = {} if verify else {"verified": False}
            self._json(
                200, {"ok": True, **extra, **scrub_secrets({"check": check, **control_view(router)})}
            )
            return

        if path in ("/v1/conversations", "/conversations"):
            try:
                thread = core.new_thread(title=str(data.get("title") or ""))
            except PersistenceError as exc:
                self._json(500, {"ok": False, "error": str(exc), "durable": False})
                return
            self._json(200, {"ok": True, "thread": thread})
            return

        if path.startswith("/v1/conversations/") and path.endswith("/open"):
            thread_id = path[len("/v1/conversations/") : -len("/open")]
            detail = core.open_thread(thread_id)
            if detail is None:
                self._json(404, {"ok": False, "error": "not_found"})
            else:
                self._json(200, {"ok": True, "thread": detail})
            return

        if path in ("/v1/chat", "/chat"):
            selected = None
            sc = data.get("selected_context")
            if isinstance(sc, dict) and sc.get("type") and sc.get("id") and sc.get("label"):
                selected = SelectedContext(
                    type=str(sc["type"]),
                    id=str(sc["id"]),
                    label=str(sc["label"]),
                    summary=sc.get("summary"),
                    metadata=dict(sc.get("metadata") or {}),
                )
            text = str(data.get("input") or data.get("message") or "")
            # Product contract: refused, never truncated (SEC-RUNTIME-INPUT-001).
            try:
                http_input.check_chat_input(text)
            except http_input.BodyError as exc:
                self._json(exc.status, exc.payload())
                return
            # RUNTIME-CHAT-003A: attachments are resolved (scope, state, count,
            # total size) before any model work; only their summaries travel on.
            attachments = []
            if data.get("attachment_ids") is not None:
                try:
                    attachments = core.attachments.resolve_for_message(data.get("attachment_ids"), core.workspace_id)
                except AttachmentError as exc:
                    self._json(exc.status, exc.payload())
                    return
            # LIVING-004B: internal "_" keys and the research switch are the
            # runtime's, never the client's free-form metadata.
            client_md = {k: v for k, v in dict(data.get("metadata") or {}).items()
                         if not str(k).startswith("_") and k not in ("research_mode", "search_consent")}
            if "research_reinclude" in client_md:
                client_md["research_reinclude"] = [
                    {"research_run_id": str(r["research_run_id"])[:64], "content_hash": str(r["content_hash"])[:128]}
                    for r in (client_md["research_reinclude"] if isinstance(client_md["research_reinclude"], list) else [])
                    if isinstance(r, dict) and isinstance(r.get("research_run_id"), str)
                    and isinstance(r.get("content_hash"), str)
                ][:8]
            if "research_references" in client_md:
                refs = client_md["research_references"]
                client_md["research_references"] = [str(r)[:64] for r in (refs if isinstance(refs, list) else [])
                                                    if isinstance(r, str)][:8]
            req = SaiRequest(
                input=text,
                capability=data.get("capability"),
                selected_context=selected,
                metadata=client_md,
                locale=data.get("locale"),
            )
            # I3: the one-shot UI Research switch, for this send only.
            if data.get("research_mode") is True:
                req.metadata["_research_mode"] = True
            # LIVING-004C: the per-run web-search grant — top-level only, typed, never inferred.
            grant = data.get("search_consent")
            if isinstance(grant, dict):
                req.metadata["_search_consent"] = {
                    "granted": grant.get("granted") is True,
                    "provider": str(grant.get("provider") or "")[:40],
                    "egress_host": str(grant.get("egress_host") or "")[:120],
                    "max_searches": grant.get("max_searches") if isinstance(grant.get("max_searches"), int)
                    and not isinstance(grant.get("max_searches"), bool) else None,
                }
            # Top-level provider field is a convenience for UI (maps into metadata)
            if data.get("provider") and "provider" not in req.metadata:
                req.metadata["provider"] = str(data["provider"])
            if attachments:
                req.metadata["attachments"] = [a.summary() for a in attachments]
            # RUNTIME-CHAT-003D: the image-egress routes the person approved
            # for this message (enforced in core; anything else stays unsent).
            consent = data.get("vision_consent")
            if isinstance(consent, list):
                req.metadata["vision_consent"] = [
                    {k: str(c.get(k) or "")[:200] for k in ("provider", "model", "egress_host")}
                    for c in consent[:4] if isinstance(c, dict)
                ]
            thread_id = data.get("thread_id")
            thread_payload = None
            # RUNTIME-DURABILITY-001: one key per intentional send, reused on retry.
            client_turn_id = data.get("client_turn_id")
            if client_turn_id is not None and not turns.valid_client_turn_id(client_turn_id):
                self._json(400, {"ok": False, "error": "invalid_client_turn_id",
                                 "message": "client_turn_id must be 8-64 characters of A-Z a-z 0-9 _ -"})
                return
            try:
                # WORLD-001E.2: the answer returns as soon as it exists —
                # Growth/Personal World/Domain formation run as a durable
                # background job instead of inline here (see ADR). resp
                # carries metadata.cognition={job_id, status} in place of
                # the old synchronous metadata.growth/.world/.domain_formation.
                resp, thread_payload = core.chat(
                    req, thread_id=str(thread_id) if thread_id else None, async_cognition=True,
                    client_turn_id=client_turn_id, attachment_records=attachments or None,
                )
            except KeyError:
                self._json(404, {"ok": False, "error": "thread_not_found"})
                return
            except turns.TurnConflict as exc:
                self._json(exc.status, exc.payload())
                return
            except PersistenceError as exc:
                self._json(500, {"ok": False, "error": str(exc), "durable": False})
                return
            turn = resp.metadata.get("turn")
            replayed = bool(turn and turn.get("replayed"))
            self._json(
                200,
                {
                    "thread": thread_payload,
                    "ok": resp.status != "error",
                    "response": resp.to_safe_dict(),
                    "run_summary": core.run_summary(resp.run_id),
                    # A replayed turn ran nothing now: its old events are not
                    # handed back as if they had just happened.
                    "events": [] if replayed else core.get_events_for_run(resp.run_id),
                    "turn": turn,
                },
            )
            return

        if path == "/v1/letter/answer":
            if not self._ui_request_allowed():
                self._json(403, {"ok": False, "error": "forbidden_origin"})
                return
            from sai.runtime import letter

            try:
                self._json(200, {"ok": True, "letter": letter.answer_question(
                    tenant_id=core.workspace_id, date=str(data.get("date") or ""), index=data.get("index"),
                    text=data.get("text"), context_store=core.personal_context)})
            except letter.AnswerError as exc:
                self._json(exc.status, {"ok": False, "error": exc.code})
            except PersistenceError as exc:
                self._json(500, {"ok": False, "error": str(exc), "durable": False})
            return

        if path in ("/v1/context", "/context"):
            # SAI-RESET-001: the Workspace is this runtime's own, never a client
            # choice (same contract as the WORLD-001E.1 reset routes). A body
            # naming another Workspace is refused, not redirected.
            if str(data.get("workspace_id") or core.workspace_id) != core.workspace_id:
                self._json(400, {"ok": False, "error": "workspace_id does not match this runtime's active workspace"})
                return
            if data.get("metadata") is not None and not isinstance(data.get("metadata"), dict):
                self._json(400, {"ok": False, "error": "metadata must be an object"})
                return
            # Owner decision 2: model-only provenances are written by the world
            # router, never by a client — a hand-entered row cannot pose as one.
            if str(data.get("provenance") or "manual") in _MODEL_ONLY_PROVENANCE:
                self._json(400, {"ok": False, "error": "provenance is reserved for model-extracted items"})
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
                # Durable write actually failed — must not report 200/201 as
                # if it succeeded (FOUNDATION-CORR-001 §11).
                self._json(500, {"ok": False, "error": str(exc), "durable": False})
                return
            self._json(200, {"ok": True, "item": item.to_safe_dict()})
            return

        if path.startswith("/v1/self/portrait/"):
            self._portrait_post(core, path, data)
            return

        if path.startswith("/v1/self/narrative/"):
            # SELF-DOCUMENT-001: /{category}/generate (the Owner pressed 更新) or /{category} (rewrite or confirm).
            rest = path[len("/v1/self/narrative/"):].split("/")
            try:
                if len(rest) == 2 and rest[1] == "generate":
                    narrative, dropped = self_document.generate_narrative(core, rest[0],
                                                                          overwrite=data.get("overwrite") is True)
                    self._json(200, {"ok": True, "narrative": narrative.to_safe_dict(), "dropped_sentences": dropped})
                elif len(rest) == 1:
                    self._json(200, {"ok": True,
                                     "narrative": self_document.owner_update_narrative(core, rest[0], data).to_safe_dict()})
                else:
                    self._json(404, {"ok": False, "error": "not_found"})
            except self_document.NarrativeError as exc:
                self._json(exc.status, exc.payload())
            except PersistenceError as exc:
                self._json(500, {"ok": False, "error": str(exc), "durable": False})
            return

        parts = path.split("/")  # ['', 'v1', 'context', id, 'correct']
        if path.startswith("/v1/context/") and len(parts) == 5 and parts[4] == "correct":
            # SELF-DOCUMENT-001 §5: a correction is a new DECLARED item that supersedes the old one.
            content = data.get("content")
            title = data.get("title")
            if not isinstance(content, str) or not content.strip() or (title is not None and not isinstance(title, str)):
                self._json(400, {"ok": False, "error": "content must be a non-empty string"})
                return
            try:
                item = core.personal_context.correct(_own_id(core, core.personal_context, parts[3]),
                                                     content=content.strip(), title=title.strip() if title else None)
            except KeyError:
                self._json(404, {"ok": False, "error": "not_found"})
                return
            except PersistenceError as exc:
                self._json(500, {"ok": False, "error": str(exc), "durable": False})
                return
            self._json(200, {"ok": True, "item": item.to_safe_dict()})
            return

        # Confirm / reject are HUMAN decisions. They live on the service the
        # HTTP layer calls for a person, never on CognitivePlane — the model
        # cannot confirm its own proposal (LIVING-003 §21).
        if path == "/v1/settings/research-search":
            # LIVING-004C: Workspace permission only (bool). Search also needs config,
            # a server-side key and a per-run consent; this never touches credentials.
            # ADR-066: {standing_consent: true|false} is the person's standing receipt.
            if "standing_consent" in data and "workspace_allowed" not in data:
                try:
                    why, view = core.set_standing_consent(data.get("standing_consent"))
                except OSError as exc:
                    self._settings_not_saved(exc)
                    return
                if why is not None:
                    status = 400 if why == "STANDING_CONSENT_NOT_BOOLEAN" else 409
                    self._json(status, {"ok": False, "error": why, **view})
                    return
                self._json(200, {"ok": True, **view})
                return
            try:
                core.router.settings.update_research_search(workspace_id=core.workspace_id,
                                                            allowed=data.get("workspace_allowed"))
            except (ValueError, AttributeError) as exc:
                self._json(400, {"ok": False, "error": str(exc)})
                return
            except OSError as exc:
                self._settings_not_saved(exc)
                return
            self._json(200, {"ok": True, **core.search_status()})
            return

        if path.startswith("/v1/research/") and path.endswith(("/preview", "/propose")) and "/claims/" in path:
            # LIVING-004D: /preview is read-only; /propose (OQ-028) saves ONE CLAIM
            # Knowledge Candidate for the person's explicit click, idempotently.
            parts = path.split("/")  # ['', 'v1', 'research', id, 'claims', n, 'preview'|'propose']
            try:
                idx = int(parts[5]) if len(parts) == 7 and parts[4] == "claims" else -1
            except ValueError:
                idx = -1
            rid = parts[3] if len(parts) == 7 else ""
            wording = data.get("wording") if isinstance(data.get("wording"), str) else None
            if parts[-1] == "propose":
                try:
                    out = core.research_claim_propose(rid, idx, wording=wording)
                except ValueError as exc:
                    self._json(409, {"ok": False, "error": "research_claim_not_eligible", "reason": str(exc)})
                    return
                if out is None:
                    self._json(404, {"ok": False, "error": "research_claim_not_found"})
                    return
                self._json(200, {"ok": True, **scrub_secrets(out)})
                return
            preview = core.research_claim_preview(rid, idx, wording=wording)
            if preview is None:
                self._json(404, {"ok": False, "error": "research_claim_not_found"})
                return
            self._json(200, {"ok": True, "preview": scrub_secrets(preview)})
            return

        if path == "/v1/research/cancel":
            # LIVING-004B: cooperative, idempotent; a finished run is returned unchanged.
            rec = core.research_cancel(client_turn_id=str(data.get("client_turn_id") or "") or None,
                                       research_run_id=str(data.get("research_run_id") or "") or None)
            if rec is None:
                self._json(404, {"ok": False, "error": "research_run_not_found"})
                return
            self._json(200, {"ok": True, "run": scrub_secrets(research_summary(rec))})
            return

        if path in ("/v1/growth/candidates", "/growth/candidates"):
            # KNOWLEDGE-FILE-PICKER: a person names a new concept and, optionally, the domain it belongs to.
            if str(data.get("kind") or "CONCEPT").upper() != "CONCEPT":
                self._json(400, {"ok": False, "error": "only kind CONCEPT can be created here"})
                return
            domain_ref = str(data.get("domain_ref") or "").strip()
            domain = core.domain_candidates.get(domain_ref) if domain_ref else None
            if domain_ref and (domain is None or domain.workspace_id != core.workspace_id or domain.lifecycle == "REJECTED"):
                self._json(404, {"ok": False, "error": "domain_ref not found or not active"})
                return
            try:
                out = core.growth.propose_concept(str(data.get("canonical_name") or ""))
            except ValueError as exc:
                self._json(400, {"ok": False, "error": str(exc)})
                return
            if domain is not None:
                core.domain_placements.attach(workspace_id=core.workspace_id, knowledge_ref=out["candidate"]["id"],
                                              domain_ref=domain_ref, reason="named in the file-under picker")
            self._json(200 if out["existing"] else 201, {"ok": True, **out})
            return

        if path.startswith("/v1/growth/candidates/") and path.endswith("/confirm"):
            candidate_id = path[len("/v1/growth/candidates/") : -len("/confirm")]
            try:
                expected = data.get("expected_revision")
                if expected is not None and (isinstance(expected, bool) or not isinstance(expected, int)):
                    raise ValueError("expected_revision must be an integer")
                record = core.growth.confirm(candidate_id, by=str(data.get("by") or "user"),
                                             expected_revision=expected)
            except KeyError:
                self._json(404, {"ok": False, "error": "candidate_not_found"})
                return
            except RevisionConflict as exc:
                self._json(409, {"ok": False, "error": "revision_conflict",
                                 "current_revision": exc.current_revision})
                return
            except ValueError as exc:
                self._json(400, {"ok": False, "error": str(exc)})
                return
            self._json(200, {"ok": True, "candidate": record})
            return

        if path.startswith("/v1/growth/candidates/") and path.endswith("/revise"):
            # KNOWLEDGE-GOV-001: Edit Before Confirm — the person's rewording of
            # an undecided candidate, checked against the version they saw.
            candidate_id = path[len("/v1/growth/candidates/") : -len("/revise")]
            try:
                record = core.growth.revise(
                    candidate_id,
                    fields=data.get("fields"),
                    expected_revision=data.get("expected_revision"),
                    by=str(data.get("by") or "user"),
                )
            except KeyError:
                self._json(404, {"ok": False, "error": "candidate_not_found"})
                return
            except RevisionConflict as exc:
                self._json(409, {"ok": False, "error": "revision_conflict",
                                 "current_revision": exc.current_revision})
                return
            except ValueError as exc:
                self._json(400, {"ok": False, "error": str(exc)})
                return
            changed = bool(record.pop("changed", False))
            self._json(200, {"ok": True, "candidate": record, "changed": changed})
            return

        if path.startswith("/v1/growth/candidates/") and path.endswith("/reject"):
            candidate_id = path[len("/v1/growth/candidates/") : -len("/reject")]
            try:
                record = core.growth.reject(
                    candidate_id,
                    by=str(data.get("by") or "user"),
                    reason=str(data.get("reason") or ""),
                )
            except KeyError:
                self._json(404, {"ok": False, "error": "candidate_not_found"})
                return
            except ValueError as exc:
                self._json(400, {"ok": False, "error": str(exc)})
                return
            self._json(200, {"ok": True, "candidate": record})
            return

        if path == "/v1/essence":
            from sai.runtime.essence import respond

            result = respond(core, data or {})
            status = 400 if result.get("error") in ("target_required", "topic_retired") else 200
            self._json(status, result)
            return

        if path == "/v1/knowledge/merge":
            keep = str(data.get("keep") or "").strip()
            drop = data.get("drop")
            if (
                not keep
                or not isinstance(drop, list)
                or not drop
                or not all(isinstance(item, str) and item.strip() for item in drop)
            ):
                self._json(400, {"ok": False, "error": "keep_and_drop_required"})
                return
            drop_ids = [item.strip() for item in drop]
            try:
                if core.growth.candidates.get(keep) is not None:
                    result = core.growth.candidates.merge(
                        keep,
                        drop_ids,
                        placements=core.domain_placements,
                        workspace_id=core.workspace_id,
                    )
                else:
                    result = core.knowledge.merge_concepts(
                        scope_id=core.workspace_id,
                        keep=keep,
                        drop=drop_ids,
                        placements=core.domain_placements,
                    )
            except KeyError:
                self._json(404, {"ok": False, "error": "not_found"})
                return
            except (ValueError, WorkspaceKnowledgeError) as exc:
                self._json(400, {"ok": False, "error": str(exc)})
                return
            self._json(200, {"ok": True, **result})
            return

        if path in ("/v1/knowledge/import", "/knowledge/import"):
            # RUNTIME-CHAT-003A: an HTTP client can no longer name a file on
            # this machine for Sai to read. Files arrive as uploads
            # (POST /v1/attachments); local-path ingestion stays with the
            # trusted CLI (scripts/ingest_knowledge.py) and the connectors.
            self._json(403, {"ok": False, "error": "local_path_import_not_allowed",
                             "message": "Sai does not read local file paths sent over HTTP; upload the file "
                                        "or use the local CLI"})
            return

        if path.startswith("/v1/knowledge/") and path.endswith("/activate"):
            run_id = path[len("/v1/knowledge/") : -len("/activate")]
            dest = data.get("destination_scope")
            if isinstance(dest, dict) and dest.get("kind") and dest.get("id"):
                try:
                    scope = KnowledgeScope(kind=KnowledgeScopeKind(str(dest["kind"])), id=str(dest["id"]))
                except ValueError:
                    self._json(400, {"ok": False, "error": "invalid_destination_scope"})
                    return
                if scope.kind == KnowledgeScopeKind.WORKSPACE and scope.id != core.workspace_id:
                    self._json(400, {"ok": False, "error": "workspace_id does not match this runtime's active workspace"})
                    return
            else:
                scope = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=core.workspace_id)
            if not core.staging_run_visible(run_id):
                # OQ-030: another Workspace's staging run answers exactly like a missing one.
                self._json(400, {"ok": False, "error": f"staging run not found: {run_id}"})
                return
            try:
                bundle = promote_bundle(
                    run_id, destination_scope=scope, workspace_root=core.knowledge.root
                )
            except WorkspaceKnowledgeError as exc:
                self._json(400, {"ok": False, "error": str(exc)})
                return
            core.knowledge.reload()  # same process can retrieve it immediately, no restart required

            # LIVING-003 §29: activation is the governance gate. A connector
            # import stages; a HUMAN activates; only then may Sai grow from
            # it. Growth failing here is a footnote — the activation already
            # succeeded and must not be reported as failed.
            # LIB-ACTIVATE-GROWTH-GRANT-001: and only under an Owner grant (grant_id); without one it skips.
            growth = _grow_from_activated_bundle(core, run_id, bundle, grant_id=data.get("grant_id"))
            _shelve_activated(core, bundle)

            self._json(
                200,
                {
                    "ok": True,
                    "bundle_id": bundle.id,
                    "scope": bundle.scope.model_dump(mode="json"),
                    "sources": [{"id": s.id, "title": s.title} for s in bundle.sources],
                    "growth": growth,
                },
            )
            return

        if path.startswith("/v1/runs/") and path.endswith("/outcome"):
            run_id = path[len("/v1/runs/") : -len("/outcome")]
            try:
                result = core.record_outcome(
                    run_id,
                    outcome_type=str(data.get("outcome_type") or "SUCCESS"),
                    feedback=str(data.get("feedback") or ""),
                    result=data.get("result"),
                    rating=data.get("rating"),
                    user_confirmed=data.get("user_confirmed") is True,
                    metadata=dict(data.get("metadata") or {}),
                )
            except PermissionError:  # a foreign run: no owner names leave the process
                self._json(404, {"ok": False, "error": "not_found"})
                return
            except PersistenceError as exc:
                self._json(500, {"ok": False, "error": str(exc), "durable": False})
                return
            self._json(200, {"ok": True, **result})
            return

        if path == "/v1/reviews/weekly":
            from sai.runtime import weekly

            if not self._ui_request_allowed():
                self._json(403, {"ok": False, "error": "forbidden_origin"})
                return
            self._daily(200, lambda: weekly.write_summary(
                core, data.get("week") or None, core._tz_offset(data.get("tz_offset_minutes"))))
            return

        if path in ("/v1/reviews", "/reviews"):
            try:
                result = core.run_self_review(
                    source_run_ids=list(data.get("source_run_ids") or []),
                    outcome_ids=list(data.get("outcome_ids") or []),
                )
            except PermissionError:  # a foreign run/outcome: no owner names leave the process
                self._json(404, {"ok": False, "error": "not_found"})
                return
            except ValueError as exc:
                self._json(400, {"ok": False, "error": str(exc)})
                return
            except PersistenceError as exc:
                self._json(500, {"ok": False, "error": str(exc), "durable": False})
                return
            self._json(200, {"ok": True, **result})
            return

        if path in ("/v1/memory/procedure", "/memory/procedure"):
            try:
                item = core.create_procedure_candidate(
                    title=str(data.get("title") or ""),
                    content=str(data.get("content") or ""),
                    evidence_case_ids=list(data.get("evidence_case_ids") or []),
                    metadata=dict(data.get("metadata") or {}),
                )
            except (ValueError, KeyError) as exc:
                self._json(400, {"ok": False, "error": str(exc)})
                return
            except PersistenceError as exc:
                self._json(500, {"ok": False, "error": str(exc), "durable": False})
                return
            self._json(200, {"ok": True, "item": item})
            return

        if path in ("/v1/session/clear", "/session/clear"):
            core.clear_session()
            self._json(200, {"ok": True, "conversation_turns": 0})
            return

        # WORLD-001D — manual placement (attach). Human action only: both
        # ends must already exist and be currently active/non-rejected in
        # this workspace before a placement is written — no raw attach onto
        # a dangling or rejected id.
        # ADR-074: 3 plain names from the model, Jev's verdict. Saves nothing;
        # the person confirms one with PATCH {display_name}. Off unless switched on.
        if path.startswith("/v1/world/domains/") and path.endswith("/name-suggestions"):
            domain_id = _own_id(core, core.domain_candidates, path[len("/v1/world/domains/"):-len("/name-suggestions")])
            domain = core.domain_candidates.get(domain_id) if domain_id else None
            if domain is None or domain.lifecycle == "REJECTED":
                self._json(404, {"ok": False, "error": "not_found"})
                return
            if not core.reflex.switched_on("domain_names"):
                self._json(403, {"ok": False, "error": "domain_names is off in Settings"})
                return
            refs = [pl.knowledge_ref for pl in core.domain_placements.list_all(workspace_id=core.workspace_id)
                    if pl.domain_ref == domain.id and pl.lifecycle != "REJECTED"]
            titles = [c.title for c in (core.growth.candidates.get(r) for r in refs) if c is not None]
            try:
                out = domain_names.suggest(router=core.router, reflex=core.reflex, domain=domain, titles=titles)
            except Exception as exc:  # noqa: BLE001 — a model failure is a reply, not a crash
                self._json(502, {"ok": False, "error": f"{type(exc).__name__}"})
                return
            self._json(200, {"ok": True, "domain_id": domain.id, **out})
            return

        if path in ("/v1/world/placements", "/world/placements"):
            knowledge_ref = str(data.get("knowledge_ref") or "").strip()
            domain_ref = str(data.get("domain_ref") or "").strip()
            if not knowledge_ref or not domain_ref:
                self._json(400, {"ok": False, "error": "knowledge_ref and domain_ref are required"})
                return
            domain = core.domain_candidates.get(domain_ref)
            if domain is None or domain.workspace_id != core.workspace_id or domain.lifecycle == "REJECTED":
                self._json(404, {"ok": False, "error": "domain_ref not found or not active"})
                return
            knowledge = core.growth.get_candidate(knowledge_ref)
            if knowledge is None:
                self._json(404, {"ok": False, "error": "knowledge_ref not found"})
                return
            if knowledge.get("status") == "REJECTED":
                self._json(404, {"ok": False, "error": "knowledge_ref is rejected"})
                return
            try:
                placement = core.domain_placements.attach(
                    workspace_id=core.workspace_id,
                    knowledge_ref=knowledge_ref,
                    domain_ref=domain_ref,
                    reason=str(data.get("reason") or ""),
                )
            except PersistenceError as exc:
                self._json(500, {"ok": False, "error": str(exc), "durable": False})
                return
            self._json(200, {"ok": True, "placement": placement.to_safe_dict(core.key_resolver())})
            return

        # WORLD-001E.1 — Safe Personal World Reset & Recovery. Governed
        # backend actions only: the UI never deletes/rewrites these files
        # directly. Every route below is owner/workspace/universe-scoped —
        # an explicit workspace_id that does not match this runtime's own
        # core.workspace_id is refused (cross-workspace reset blocked),
        # never silently redirected to "the caller must have meant this
        # one." No model ever calls these; a human action only.
        if path in ("/v1/world/reset/preview", "/world/reset/preview"):
            requested_workspace = str(data.get("workspace_id") or core.workspace_id)
            if requested_workspace != core.workspace_id:
                self._json(400, {"ok": False, "error": "workspace_id does not match this runtime's active workspace"})
                return
            try:
                preview = core.world_reset.preview()
            except WorldResetError as exc:
                self._json(409, {"ok": False, "error": str(exc)})
                return
            self._json(200, {"ok": True, "preview": preview.to_dict()})
            return

        if path in ("/v1/world/reset", "/world/reset"):
            requested_workspace = str(data.get("workspace_id") or core.workspace_id)
            if requested_workspace != core.workspace_id:
                self._json(400, {"ok": False, "error": "workspace_id does not match this runtime's active workspace"})
                return
            confirm = str(data.get("confirm") or "")
            actor = str(data.get("actor") or "user")
            try:
                result = core.world_reset.reset(actor=actor, confirm=confirm)
            except WorldResetError as exc:
                self._json(400, {"ok": False, "error": str(exc)})
                return
            self._json(200, {"ok": True, **result.to_dict()})
            return

        if path in ("/v1/world/reset/restore", "/world/reset/restore"):
            requested_workspace = str(data.get("workspace_id") or core.workspace_id)
            if requested_workspace != core.workspace_id:
                self._json(400, {"ok": False, "error": "workspace_id does not match this runtime's active workspace"})
                return
            snapshot_id = str(data.get("snapshot_id") or "").strip()
            if not snapshot_id:
                self._json(400, {"ok": False, "error": "snapshot_id is required"})
                return
            actor = str(data.get("actor") or "user")
            try:
                result = core.world_reset.restore(snapshot_id=snapshot_id, actor=actor)
            except WorldResetError as exc:
                self._json(400, {"ok": False, "error": str(exc)})
                return
            self._json(200, {"ok": True, **result.to_dict()})
            return

        # WORLD-001E.2 — manual retry, only ever for a job already FAILED
        # (attempts exhausted) — never a way to re-run a SUCCEEDED job or
        # jump a PENDING one. Requeues to PENDING; the worker's own poll
        # loop picks it up and resumes from whichever phase was not yet
        # PHASE_SUCCEEDED, same as automatic recovery.
        if path.startswith("/v1/cognition/jobs/") and path.endswith("/retry"):
            prefix = "/v1/cognition/jobs/"
            job_id = path[len(prefix):-len("/retry")]
            job = core.cognition_jobs.get(job_id)
            if job is None or job.workspace_id != core.workspace_id:
                self._json(404, {"ok": False, "error": "not_found"})
                return
            if job.status != "FAILED":
                self._json(400, {"ok": False, "error": f"only a FAILED job can be retried (current status: {job.status})"})
                return
            requeued = core.cognition_jobs.requeue_pending(job_id, reset_attempts=True)
            self._json(200, {"ok": True, "job": requeued.to_summary_dict()})
            return

        if path in ("/v1/providers/keys", "/providers/keys"):
            # Accept { openai, anthropic, kimi, groq } or env-name keys.
            # A newline in a value is a second env line; reject it before reload.
            # {"remove": ["tavily"]} drops a key; everything else is a key to save.
            remove = data.get("remove") or []
            if not isinstance(remove, list):
                self._json(400, {"ok": False, "error": "remove_must_be_list"})
                return
            try:
                removed = remove_keys(remove)
                result = save_keys({str(k): str(v) for k, v in data.items() if v is not None and k != "remove"})
                result["removed"] = removed
            except ValueError as exc:
                self._json(400, {"ok": False, "error": str(exc)})
                return
            reset_core()
            # Confirm reload without leaking secrets
            refreshed = get_core().safe_status()
            self._json(
                200,
                {
                    **result,
                    "runtime_reloaded": True,
                    "prefer_mock": refreshed.get("prefer_mock"),
                },
            )
            return

        self._json(404, {"ok": False, "error": "not_found"})

    def do_PATCH(self) -> None:  # noqa: N802
        if self._reject_untrusted_mutation():
            return
        path = urlparse(self.path).path
        data = self._read_json(path)
        if data is None:
            return
        core = get_core()

        if path.startswith("/v1/highlights/"):
            self._excerpt_write(200, lambda: core.update_excerpt(path[len("/v1/highlights/"):], data))
            return

        if path.startswith("/v1/skills/") and path.count("/") == 3:
            enabled = data.get("enabled")
            if not isinstance(enabled, bool):
                self._json(400, {"ok": False, "error": "enabled_must_be_boolean"})
                return
            self._skill(200, lambda: {"skill": core.skills.set_status(
                path[len("/v1/skills/"):], core.workspace_id, "ENABLED" if enabled else "DISABLED").view()})
            return

        parts = path.split("/")  # /v1/daily/{date}/items/{item_id}
        if path.startswith("/v1/daily/") and len(parts) == 6 and parts[4] == "items":
            self._daily(200, lambda: core.set_daily_item_done(parts[3], parts[5], data))
            return

        if path.startswith("/v1/context/") or path.startswith("/context/"):
            prefix = "/v1/context/" if path.startswith("/v1/context/") else "/context/"
            item_id = _own_id(core, core.personal_context, path[len(prefix):])
            try:
                # WORLD-001A/D: {"reject": true} / {"confirm": true} are
                # governance (a human judged this Self item), distinct from
                # an edit — never routed through update_supersede.
                if data.get("reject") is True:  # JSON true only: "false" is not a decision
                    item = core.personal_context.reject(item_id, reason=str(data.get("reason") or ""))
                    if item is None:
                        self._json(404, {"ok": False, "error": "not_found"})
                        return
                    self._json(200, {"ok": True, "item": item.to_safe_dict()})
                    return
                if data.get("confirm") is True:
                    item = core.personal_context.confirm(item_id)
                    if item is None:
                        self._json(404, {"ok": False, "error": "not_found"})
                        return
                    self._json(200, {"ok": True, "item": item.to_safe_dict()})
                    return
                if all(data.get(k) is None for k in ("title", "content", "category", "metadata")):
                    # a decision flag that is not JSON true must not fall through to an empty edit (new id)
                    self._json(400, {"ok": False, "error": "nothing to edit"})
                    return
                if data.get("metadata") is not None and not isinstance(data.get("metadata"), dict):
                    self._json(400, {"ok": False, "error": "metadata must be an object"})  # before anything is archived
                    return
                item = core.personal_context.update_supersede(
                    item_id,
                    title=data.get("title"),
                    content=data.get("content"),
                    category=data.get("category"),
                    metadata=data.get("metadata"),
                )
                self._json(200, {"ok": True, "item": item.to_safe_dict()})
            except KeyError:
                self._json(404, {"ok": False, "error": "not_found"})
            except PersistenceError as exc:
                self._json(500, {"ok": False, "error": str(exc), "durable": False})
            return

        if path.startswith("/v1/world/domains/") or path.startswith("/world/domains/"):
            prefix = "/v1/world/domains/" if path.startswith("/v1/world/domains/") else "/world/domains/"
            domain_id = _own_id(core, core.domain_candidates, path[len(prefix):])
            # WORLD-001D: confirm/rename join WORLD-001B's reject. Exactly
            # one action per call — no combined/implicit patching.
            if data.get("reject") is True:
                domain = core.domain_candidates.reject(domain_id, reason=str(data.get("reason") or ""))
            elif data.get("confirm") is True:
                domain = core.domain_candidates.confirm(domain_id)
            elif data.get("rename"):
                try:
                    domain = core.domain_candidates.rename(domain_id, new_label=str(data.get("rename")))
                except ValueError as exc:
                    self._json(409, {"ok": False, "error": str(exc)})
                    return
            elif "display_name" in data:
                # ADR-074: the person confirms a plain name; label and placements stay.
                try:
                    domain = core.domain_candidates.set_display_name(domain_id, name=data.get("display_name"))
                except ValueError as exc:
                    self._json(400, {"ok": False, "error": str(exc)})
                    return
            elif "automation" in data:
                try:
                    domain = core.domain_candidates.set_automation(domain_id, level=str(data.get("automation")))
                except ValueError as exc:
                    self._json(400, {"ok": False, "error": str(exc)})
                    return
            else:
                self._json(400, {"ok": False, "error": "expected one of {reject: true}, {confirm: true}, {rename: '...'}, "
                                                       "{display_name: '...' | null}, {automation: 'suggest' | 'tell' | 'do'}"})
                return
            if domain is None:
                self._json(404, {"ok": False, "error": "not_found"})
            else:
                self._json(200, {"ok": True, "domain": domain.to_safe_dict(core.key_resolver())})
            return

        # WORLD-001D — placement detach. Hides it from the active graph
        # (world_graph.py's REJECTED filter), never deletes the Knowledge or
        # Domain, never erases the row's own observation history.
        if path.startswith("/v1/world/placements/") or path.startswith("/world/placements/"):
            prefix = "/v1/world/placements/" if path.startswith("/v1/world/placements/") else "/world/placements/"
            placement_id = _own_id(core, core.domain_placements, path[len(prefix):])
            if data.get("detach") is not True:
                self._json(400, {"ok": False, "error": "only {detach: true} is supported"})
                return
            placement = core.domain_placements.detach(placement_id, reason=str(data.get("reason") or ""))
            if placement is None:
                self._json(404, {"ok": False, "error": "not_found"})
            else:
                self._json(200, {"ok": True, "placement": placement.to_safe_dict(core.key_resolver())})
            return

        if path.startswith("/v1/memory/") or path.startswith("/memory/"):
            prefix = "/v1/memory/" if path.startswith("/v1/memory/") else "/memory/"
            item_id = path[len(prefix):]
            try:
                item = core.confirm_memory(item_id, str(data.get("status") or ""))
                self._json(200, {"ok": True, "item": item})
            except (KeyError, PermissionError):  # foreign reads as missing
                self._json(404, {"ok": False, "error": "not_found"})
            except ValueError as exc:
                self._json(400, {"ok": False, "error": str(exc)})
            return

        if path.startswith("/v1/conversations/") or path.startswith("/conversations/"):
            prefix = "/v1/conversations/" if path.startswith("/v1/conversations/") else "/conversations/"
            thread_id = path[len(prefix):]
            try:
                thread = core.update_thread(
                    thread_id,
                    title=data.get("title"),
                    status=str(data["status"]).upper() if data.get("status") else None,
                )
                self._json(200, {"ok": True, "thread": thread})
            except KeyError:
                self._json(404, {"ok": False, "error": "not_found"})
            except ValueError as exc:
                self._json(400, {"ok": False, "error": str(exc)})
            except PersistenceError as exc:
                self._json(500, {"ok": False, "error": str(exc), "durable": False})
            return

        if path.startswith("/v1/proposals/") or path.startswith("/proposals/"):
            prefix = "/v1/proposals/" if path.startswith("/v1/proposals/") else "/proposals/"
            proposal_id = path[len(prefix):]
            try:
                item = core.update_proposal_status(proposal_id, str(data.get("status") or ""))
                self._json(200, {"ok": True, "item": item})
            except (KeyError, PermissionError):  # foreign reads as missing
                self._json(404, {"ok": False, "error": "not_found"})
            except ValueError as exc:
                self._json(400, {"ok": False, "error": str(exc)})
            return

        self._json(404, {"ok": False, "error": "not_found"})

    def do_PUT(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        about_you_put = {"/v1/about-you/note": self._about_you_note_put,
                         "/v1/about-you/settings": self._about_you_settings_put}.get(path)
        if about_you_put is not None:
            if self._reject_untrusted_mutation():
                return
            data = self._read_json(path)
            if data is not None:
                about_you_put(get_core(), data)
            return
        if not (path.startswith("/v1/daily/") and path.count("/") == 3):
            # Only the Daily Sync plan takes PUT; anywhere else stays the stdlib 501, body unread, connection closed.
            self.send_error(501, f"Unsupported method ({self.command!r})")
            return
        if self._reject_untrusted_mutation():
            return
        data = self._read_json(path)
        if data is None:
            return
        core = get_core()
        self._daily(200, lambda: core.save_daily_plan(path[len("/v1/daily/"):], data))

    def do_DELETE(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        if path.startswith("/v1/capture/"):
            self._capture_route("DELETE", path)
            return
        if self._reject_untrusted_mutation():
            return
        if path.startswith("/v1/connectors/gdrive/"):
            self._gdrive_route("DELETE", path, {}, {})
            return
        core = get_core()

        if path.startswith("/v1/library/refined/"):
            self._library_route(core, "DELETE", path)
            return

        if path.startswith("/v1/highlights/"):
            raw = (parse_qs(parsed.query).get("expected_revision") or [""])[0]
            self._excerpt_write(200, lambda: core.excerpts.delete(
                path[len("/v1/highlights/"):], workspace_id=core.workspace_id,
                expected_revision=int(raw) if raw.isascii() and raw.isdecimal() else None))
            return

        if path.startswith("/v1/skills/") and path.count("/") == 3:
            self._skill(200, lambda: {"skill": core.skills.set_status(
                path[len("/v1/skills/"):], core.workspace_id, "DELETED").summary()})
            return

        if path.startswith("/v1/attachments/"):
            try:
                rec = core.attachments.remove(path[len("/v1/attachments/"):], core.workspace_id)
            except AttachmentError as exc:
                self._json(exc.status, exc.payload())
                return
            self._json(200, {"ok": True, "attachment": rec.summary()})
            return

        if path.startswith("/v1/context/") or path.startswith("/context/"):
            prefix = "/v1/context/" if path.startswith("/v1/context/") else "/context/"
            item_id = _own_id(core, core.personal_context, path[len(prefix):])
            try:
                item = core.personal_context.deactivate(item_id)
            except PersistenceError as exc:
                self._json(500, {"ok": False, "error": str(exc), "durable": False})
                return
            if item is None:
                self._json(404, {"ok": False, "error": "not_found"})
            else:
                self._json(200, {"ok": True, "item": item.to_safe_dict()})
            return

        if path.startswith("/v1/conversations/") or path.startswith("/conversations/"):
            prefix = "/v1/conversations/" if path.startswith("/v1/conversations/") else "/conversations/"
            thread_id = path[len(prefix):]
            try:
                self._json(200, {"ok": True, "thread": core.delete_thread(thread_id)})
            except KeyError:
                self._json(404, {"ok": False, "error": "not_found"})
            except PersistenceError as exc:
                self._json(500, {"ok": False, "error": str(exc), "durable": False})
            return

        self._json(404, {"ok": False, "error": "not_found"})



#: What the original route shows inline. Everything else downloads.
_ORIGINAL_INLINE = {
    ".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".gif": "image/gif", ".webp": "image/webp", ".txt": "text/plain; charset=utf-8",
    ".md": "text/plain; charset=utf-8", ".markdown": "text/plain; charset=utf-8",
}


def _alias_old_name(core: Any, rename: Optional[dict[str, Any]]) -> Optional[str]:
    """LIBRARY-REORG-001: the Owner accepted a rename, so the old name is a human-supplied alias."""
    from sai.knowledge.source_alias import HUMAN_SUPPLIED, SourceAliasError

    if not rename:
        return None
    try:
        return core.source_aliases.add(workspace_id=core.workspace_id, source_id=rename["source_id"],
                                       alias=rename["old_title"], actor="owner", supplied_by=HUMAN_SUPPLIED).alias
    except SourceAliasError:
        return None  # the name is already an active alias in this Workspace: it stays findable


def _library_original_file(core: Any, source_id: str) -> Any:
    """(blob path, file name) of a source's stored upload in this workspace, or None.

    The shelf lists a file before promotion. The staged bundle carries the same
    collection uri, so the original is the upload either way.
    """
    collections = getattr(core, "collections", None)
    library = getattr(core, "library", None)
    if collections is None or library is None:
        return None
    source = library._find_source(source_id)
    if source is None:
        return None
    return collections.original(core.workspace_id, str(getattr(source, "uri", "") or ""))


def _grow_from_activated_bundle(core: Any, run_id: str, bundle: Any, grant_id: Any = None) -> dict[str, Any]:
    """Run a growth pass over a bundle a human just activated.

    LIB-ACTIVATE-GROWTH-GRANT-001 (ADR-087): a library call. `grant_id` names an Owner grant of purpose
    library_activate_growth that covers this run. No grant_id: growth skips (grant_missing). A grant_id
    that is unknown, of another purpose, revoked, expired, not covering this run or out of calls: growth
    skips with that reason. The activation already succeeded either way, and nothing is sent without a grant.

    Reads the staged segments rather than the Source metadata, because the
    segments are the words. `source_ref` comes from the envelope provenance
    the connector recorded, which is `provider:external_id` — the INDEPENDENCE
    boundary, so two transcript variants of one video can never be counted as
    two agreeing sources.

    Returns a report; never raises. An activation that succeeded stays
    succeeded even when extraction falls over.
    """
    from sai.knowledge.independence import source_independence_key

    try:
        grant = None
        if grant_id not in (None, ""):
            jobs = getattr(core, "library_jobs", None)
            grant, reason = jobs.activate_growth_grant(str(grant_id), run_id, charge=True) if jobs is not None \
                else (None, "grant_not_found")
            if grant is None:
                return GrowthOutcome(ok=True, ran=False, no_change_reason=reason).to_dict()
        scope_id = bundle.scope.id
        segments = core.knowledge.get_segments_for_bundle(bundle.id, scope_id=scope_id)
        text = "\n\n".join(seg.text for seg in segments if getattr(seg, "text", "").strip())
        source = bundle.sources[0] if bundle.sources else None
        metadata = getattr(source, "metadata", None) or {}
        envelope = dict(metadata.get("source_envelope") or {})
        outcome = core.growth.from_activated_source(
            run_id=run_id,
            text=text,
            # LIB-IDEAL-004: one document (all its versions and copies) is one key.
            source_ref=source_independence_key(metadata, getattr(source, "id", None)),
            title=getattr(source, "title", None),
            authority=(getattr(source, "metadata", None) or {}).get("transcript_authority"),
            source_origin=envelope.get("provider"),
            grant=grant,
        )
        return outcome.to_dict()
    except Exception as exc:  # noqa: BLE001 — activation already succeeded
        return {"ok": False, "ran": False, "error": f"{type(exc).__name__}: {exc}"}


def _shelve_activated(core: Any, bundle: Any) -> None:
    """A promoted source the library does not know yet gets its row.

    The activation already succeeded. A write that fails is logged and does not change that answer.
    """
    library = getattr(core, "library", None)
    if library is None or bundle is None:
        return
    try:
        library.on_promoted(bundle)
    except Exception:
        import logging

        logging.getLogger(__name__).exception("library record after promote failed")


def _activate_collection(core: Any, collection_id: str, targets: list[dict[str, Any]],
                         grant_id: Any = None) -> dict[str, Any]:
    """Activate the chosen staged runs of a collection, then grow from each,
    as POST /v1/knowledge/{run_id}/activate does for one run. The one `grant_id` is checked
    per run (LIB-ACTIVATE-GROWTH-GRANT-001): a run it does not cover skips growth with a reason."""
    scope = KnowledgeScope(kind=KnowledgeScopeKind.WORKSPACE, id=core.workspace_id)
    bundles, failed = [], []
    # INGEST-CLEAN-001: garbled text is not activated in bulk. The Owner can still
    # activate one run on purpose (POST /v1/knowledge/{run_id}/activate).
    held = [{"path": i["path"], "run_id": i["run_id"], "reason": "low_text_quality",
             "flags": (i.get("text_quality") or {}).get("flags", [])}
            for i in targets if is_low_quality(i.get("text_quality"))]
    targets = [i for i in targets if not is_low_quality(i.get("text_quality"))]
    for item in targets:
        try:
            bundles.append((item["run_id"], promote_bundle(item["run_id"], destination_scope=scope,
                                                           workspace_root=core.knowledge.root)))
        except WorkspaceKnowledgeError as exc:
            failed.append({"path": item["path"], "error": str(exc)})
    core.knowledge.reload()  # once, before growth reads the segments
    grown = []
    for run_id, bundle in bundles:
        growth = _grow_from_activated_bundle(core, run_id, bundle, grant_id=grant_id)
        _shelve_activated(core, bundle)
        grown.append({"run_id": run_id, "ok": bool(growth.get("ok")), "ran": bool(growth.get("ran")),
                      "created": len(growth.get("created_ids") or []),
                      "no_change_reason": growth.get("no_change_reason")})
    collection = core.collections.mark_activated(collection_id, core.workspace_id, [r for r, _ in bundles])
    return {"collection": collection, "activated": [r for r, _ in bundles], "failed": failed, "growth": grown,
            "held": held}


def _imported(core: Any, collection_id: str, targets: Any, grant_id: Any) -> dict[str, Any]:
    """SAI-474: shelving an import (and its growth) is a background job the orb reports when it ends.
    With nothing to shelve no job ran, so nothing is reported. This covers first run, whose import is
    an Instagram export: its posts all go to Personal Context and leave no Knowledge to shelve."""
    from sai.knowledge.ingestion.collection import CollectionError

    if not targets:
        return _activate_collection(core, collection_id, targets, grant_id=grant_id)
    try:
        out = _activate_collection(core, collection_id, targets, grant_id=grant_id)
    except CollectionError:
        raise  # refused before any work: nothing ended
    except Exception:
        core.note_job("import", False, collection_id, {"view": "lib"})
        raise
    core.note_job("import", not out["failed"], collection_id, {"view": "lib"})
    return out


class _ExclusiveHTTPServer(ThreadingHTTPServer):
    """On Windows, SO_REUSEADDR lets a second process bind the same port and take requests;
    SO_EXCLUSIVEADDRUSE refuses that. POSIX keeps the usual reuse (TIME_WAIT only)."""

    allow_reuse_address = sys.platform != "win32"

    def server_bind(self) -> None:
        if sys.platform == "win32":
            import socket

            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def serve(host: str = "127.0.0.1", port: int = 8787, *, prefer_mock: bool = False) -> None:
    global _CORE, _BOUND_PORT
    _BOUND_PORT = port
    _CORE = _build_core(prefer_mock)
    # WORLD-001E.2: runs the crash-recovery pass (any job left RUNNING by a
    # previous process becomes PENDING again) before this process accepts
    # its first request, then starts polling. See get_core()'s matching
    # comment — this is the OTHER core-construction path (serve() builds
    # _CORE directly rather than through get_core()).
    _CORE.cognition_worker.start()
    httpd = _ExclusiveHTTPServer((host, port), SaiRuntimeHandler)
    if _CORE.router.config.get("startup_check", True) is not False:
        # Background, after the port is bound: startup never waits on a model call.
        _model_sweep(_CORE.router).start()
    retrieval = retrieval_service.on_boot(getattr(_CORE.assembler, "hybrid_retriever", None))
    print(f"Sai Core runtime listening on http://{host}:{port}")
    print(f"prefer_mock={prefer_mock}  (set provider via POST /v1/chat body)")
    print(
        "Endpoints: GET /v1/status  GET|POST /v1/providers/keys  GET /v1/events  "
        "GET /v1/runs  GET /v1/runs/{id}/summary  POST /v1/chat  "
        "GET|POST /v1/context  PATCH|DELETE /v1/context/{id}  "
        "GET /v1/knowledge  GET /v1/knowledge/search  POST /v1/knowledge/import  "
        "GET|POST /v1/growth/candidates  POST /v1/sources/read  "
        "POST /v1/knowledge/{run_id}/activate  "
        "GET|POST /v1/runs/{run_id}/outcome  GET /v1/outcomes  GET /v1/changes  "
        "PATCH /v1/memory/{id}  POST /v1/memory/procedure  "
        "POST /v1/reviews  GET /v1/reviews/{id}  GET|POST /v1/reviews/weekly  "
        "GET /v1/proposals  GET /v1/proposals/{id}  PATCH /v1/proposals/{id}  "
        "GET|POST /v1/conversations  GET|PATCH /v1/conversations/{id}  "
        "GET /v1/conversations/{id}/messages  POST /v1/conversations/{id}/open  "
        "DELETE /v1/conversations/{id}  GET /v1/home  "
        "GET /v1/world  GET /v1/world/domain-signals  "
        "GET /v1/world/domains  GET /v1/world/domains/{id}  PATCH /v1/world/domains/{id}  "
        "POST /v1/world/domains/{id}/name-suggestions  "
        "GET /v1/world/graph  GET /v1/world/districts  POST /v1/world/placements  PATCH /v1/world/placements/{id}  "
        "POST /v1/world/reset/preview  POST /v1/world/reset  POST /v1/world/reset/restore  "
        "GET /v1/world/reset/snapshots  "
        "GET /v1/cognition/jobs  GET /v1/cognition/jobs/{id}  POST /v1/cognition/jobs/{id}/retry  "
        "GET|PUT /v1/daily/{date}  GET /v1/daily/sources  POST /v1/daily/{date}/draft|review  "
        "PATCH /v1/daily/{date}/items/{id}  GET /v1/daily/reviews  GET /v1/activity/year  "
        "POST /v1/daily/{date}/review/case  GET|POST /v1/daily/{date}/recall  GET /v1/memory  GET /v1/metrics/north-star  "
        "GET /v1/skills[/{id}[/export|/trial]]  POST /v1/skills[/import|/draft|/{id}/install]  "
        "PATCH|DELETE /v1/skills/{id}"
    )
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
    finally:
        if _CORE is not None:
            _CORE.cognition_worker.stop()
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
    # Default: live providers; --mock forces mock preference
    prefer_mock = bool(args.mock) and not args.live_prefer
    serve(args.host, args.port, prefer_mock=prefer_mock)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
