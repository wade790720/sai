"""What a route module sees of the request handler, so it type-checks without importing server."""

from __future__ import annotations

from collections.abc import Callable
from email.message import Message
from io import BufferedIOBase
from socketserver import BaseServer
from types import ModuleType
from typing import Any, Protocol

from sai.runtime import http_input
from sai.runtime.core import SaiCore

Qs = dict[str, list[str]]
Body = dict[str, Any]


class Handler(Protocol):
    path: str
    command: str
    request_version: str
    headers: Message[str, str]
    rfile: BufferedIOBase
    wfile: BufferedIOBase
    connection: Any
    server: BaseServer
    close_connection: bool
    _force_close: bool
    _SIMPLE_CONTENT_TYPES: tuple[str, ...]

    @property
    def srv(self) -> ModuleType: ...

    def send_response(self, code: int, message: str | None = None) -> None: ...

    def send_header(self, keyword: str, value: str) -> None: ...

    def end_headers(self) -> None: ...

    def _json(self, code: int, payload: dict[str, Any], *, scrub: bool = True) -> None: ...

    def _bytes(
        self,
        status: int,
        content_type: str,
        body: bytes,
        *,
        filename: str | None = None,
        inline: bool = False,
        csp: str = "default-src 'none'",
        cache: str = "private, no-store",
        cors: bool = True,
        headers: dict[str, str] | None = None,
    ) -> None: ...

    def _read_json(self, path: str) -> dict[str, Any] | None: ...

    def _reject_body(self, exc: http_input.BodyError) -> None: ...

    def _mark_body_consumed(self) -> None: ...

    def _cors(self) -> None: ...

    def _send_connection_header(self) -> None: ...

    def _finish_response_lifecycle(self) -> None: ...

    def _ui_request_allowed(self) -> bool: ...

    def _settings_not_saved(self, exc: OSError) -> None: ...

    def _bounded_int(self, qs: Qs, name: str, default: int, low: int, high: int) -> int | None: ...

    def _library_route(self, core: SaiCore, method: str, path: str, data: dict[str, Any] | None = None) -> None: ...


RouteFn = Callable[[Handler, SaiCore, str, str, Qs, Body], None]


def _own_id(core: SaiCore, store: Any, record_id: str) -> str:
    """CORE-WORKSPACE-READ-ISOLATION-001: a foreign-workspace id reads as a missing one ("")."""
    record = store.get(record_id)
    return record_id if record is not None and record.workspace_id == core.workspace_id else ""
