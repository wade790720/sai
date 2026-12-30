"""Stdio MCP tools that read Sai through the runtime's HTTP API.

The process is a client. It never imports retrieval or a knowledge store, and it
never starts the runtime. A down runtime is an error the caller can read.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import TypeAlias
from urllib.parse import quote, urlsplit

import httpx
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations

from sai.jsonl_store import append_jsonl_line
from sai.models.base import tls_context
from sai.models.secrets import scrub_secrets
from sai.paths import get_data_dir
from sai.runtime.safe_source import outward, safe_title

# Loopback only: this server is a local handle, not a remote channel.
_LOOPBACK = frozenset({"127.0.0.1", "localhost"})
_SCOPE = re.compile(r"^(library|personal_context(?::[A-Z][A-Z0-9_]{0,40})?)$")
_CLAIM_STATUS = frozenset({"candidate", "confirmed", "rejected", "retired", "archived"})
_TITLE_KEYS = frozenset({"title", "original_title"})
_READONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)
_AUDIT_V = 1
Json: TypeAlias = None | bool | int | float | str | list["Json"] | dict[str, "Json"]

mcp = FastMCP(
    "sai",
    instructions=(
        "Read-only access to one Sai runtime. Every tool refuses while "
        "Settings 「讓外部工具讀取」 is off. This server does not start the runtime."
    ),
)


@dataclass(frozen=True)
class ToolOutcome:
    """What one tool call did, after redaction. `body` is returned only for ok and upstream."""

    status: str
    message: str
    body: dict[str, Json]


def runtime_url() -> str:
    """SAI_RUNTIME_URL, or the local default. Anything but loopback http is refused."""
    raw = os.environ.get("SAI_RUNTIME_URL", "http://127.0.0.1:8787").strip().rstrip("/")
    parts = urlsplit(raw)
    host = (parts.hostname or "").lower()
    if parts.scheme != "http" or host not in _LOOPBACK or parts.username or parts.password:
        raise ValueError(f"SAI_RUNTIME_URL must be http on loopback, got {raw!r}")
    return raw


def _json(value: object) -> Json:
    """Turn a scrubbed payload into JSON values. Anything else becomes an error object."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, list):
        return [_json(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _json(item) for key, item in value.items()}
    return {"ok": False, "error": "not_object"}


def _titles(value: Json) -> Json:
    """safe_title on title fields. outward() only rewrites URL keys, and a path-like title is the other leak."""
    if isinstance(value, dict):
        titled: dict[str, Json] = {}
        for key, item in value.items():
            titled[key] = safe_title(item) if key in _TITLE_KEYS and isinstance(item, str) else _titles(item)
        return titled
    if isinstance(value, list):
        return [_titles(item) for item in value]
    return value


def prepare(payload: object) -> Json:
    """scrub_secrets, then path-like titles, then source_location_redaction (outward)."""
    return _json(outward(_titles(_json(scrub_secrets(payload)))))


def _audit_path() -> Path:
    return get_data_dir() / "mcp" / "calls.jsonl"


def _text(value: object) -> str:
    return value if isinstance(value, str) else ""


def _summary(arguments: dict[str, str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for key, value in arguments.items():
        text = _text(scrub_secrets(value))
        out[key] = text if len(text) <= 80 else text[:80]
    return out


def _audit(tool: str, arguments: dict[str, str], status: str) -> None:
    path = _audit_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    row = {
        "v": _AUDIT_V,
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "tool": tool,
        "args": _summary(arguments),
        "status": status,
    }
    append_jsonl_line(path, json.dumps(row, ensure_ascii=False))


def _check(name: str, arguments: dict[str, str]) -> str | None:
    if name == "search_knowledge":
        q = arguments.get("q")
        if not isinstance(q, str) or not q.strip() or len(q.strip()) > 500 or any(ord(ch) < 32 for ch in q):
            return "schema. q 必須是 1 到 500 個字，且不能含控制字元。"
        return None
    if name == "get_source":
        source_id = arguments.get("source_id")
        if (
            not isinstance(source_id, str)
            or not source_id.strip()
            or len(source_id) > 200
            or "/" in source_id
            or "\\" in source_id
            or ".." in source_id
        ):
            return "schema. source_id 必須是不含斜線的 1 到 200 個字。"
        return None
    if name == "list_claims":
        scope = arguments.get("scope")
        if not isinstance(scope, str) or not _SCOPE.match(scope):
            return "schema. scope 必須是 library 或 personal_context。"
        status = arguments.get("status")
        if status is not None:
            parts = [part.strip() for part in str(status).split(",") if part.strip()]
            if status != "all" and (not parts or set(parts) - _CLAIM_STATUS):
                return "schema. status 必須是 all，或 candidate、confirmed、rejected、retired、archived。"
        region_id = arguments.get("region_id")
        if region_id is not None and (
            not isinstance(region_id, str)
            or not region_id.strip()
            or len(region_id) > 200
            or "/" in region_id
            or "\\" in region_id
        ):
            return "schema. region_id 必須是不含斜線的 1 到 200 個字。"
        review = arguments.get("review")
        if review is not None and (not isinstance(review, str) or not re.fullmatch(r"[a-z_]{1,40}", review)):
            return "schema. review 必須是 1 到 40 個小寫字母或底線。"
        return None
    return "schema. 未知的工具。"


def _object(value: Json) -> dict[str, Json]:
    return value if isinstance(value, dict) else {"ok": False, "error": "not_object"}


def _get(path: str, query: dict[str, str]) -> tuple[int, dict[str, Json]]:
    try:
        response = httpx.get(
            runtime_url() + path,
            params=query or None,
            timeout=5.0,
            follow_redirects=False,
            trust_env=False,
            verify=tls_context(False),
        )
    except httpx.HTTPError as exc:
        raise ConnectionError(str(exc)) from exc
    try:
        body: object = response.json()
    except ValueError:
        body = {"ok": False, "error": "not_json"}
    return response.status_code, _object(prepare(body))


def _consent() -> str | None:
    """None when the switch is on. A missing or unreadable switch stays off."""
    try:
        status, body = _get("/v1/settings/mcp-read", {})
    except ConnectionError as exc:
        url = os.environ.get("SAI_RUNTIME_URL", "http://127.0.0.1:8787")
        raise ConnectionError(f"runtime_down. Sai 的 runtime 沒有在 {url} 回應（{exc}）。這個工具不會啟動它。") from exc
    except ValueError as exc:
        return f"refused. {exc}"
    if status == 200 and body.get("allowed") is True:
        return None
    if status == 200:
        return "consent_off. 外部讀取是關閉的。到 Sai 的設定打開「讓外部工具讀取」。"
    return "consent_off. 讀不到外部讀取的同意，所以拒絕。"


def _query(name: str, arguments: dict[str, str]) -> tuple[str, dict[str, str]]:
    if name == "search_knowledge":
        return "/v1/knowledge/search", {"q": arguments["q"].strip()}
    if name == "get_source":
        return "/v1/library/sources/" + quote(arguments["source_id"], safe=""), {}
    query = {"scope": arguments["scope"]}
    for key in ("status", "region_id", "review"):
        if arguments.get(key):
            query[key] = arguments[key]
    return "/v1/claims", query


def run_tool(name: str, arguments: dict[str, str]) -> ToolOutcome:
    """Validate, refuse when the switch is off, GET one existing route, redact, audit."""
    problem = _check(name, arguments)
    if problem is not None:
        _audit(name, arguments, "schema")
        return ToolOutcome("schema", problem, {})
    try:
        refused = _consent()
    except ConnectionError as exc:
        _audit(name, arguments, "runtime_down")
        return ToolOutcome("runtime_down", str(exc), {})
    if refused is not None:
        _audit(name, arguments, "refused")
        return ToolOutcome("refused", refused, {})
    path, query = _query(name, arguments)
    try:
        status, body = _get(path, query)
    except ConnectionError as exc:
        url = os.environ.get("SAI_RUNTIME_URL", "http://127.0.0.1:8787")
        _audit(name, arguments, "runtime_down")
        return ToolOutcome(
            "runtime_down",
            f"runtime_down. Sai 的 runtime 沒有在 {url} 回應（{exc}）。這個工具不會啟動它。",
            {},
        )
    except ValueError as exc:
        _audit(name, arguments, "refused")
        return ToolOutcome("refused", f"refused. {exc}", {})
    audit_status = "ok" if status == 200 and body.get("ok") is True else "upstream"
    _audit(name, arguments, audit_status)
    return ToolOutcome(audit_status, "", body)


def _finish(name: str, arguments: dict[str, str]) -> str:
    outcome = run_tool(name, arguments)
    if outcome.status in {"schema", "refused", "runtime_down"}:
        raise ToolError(outcome.message)
    return json.dumps(outcome.body, ensure_ascii=False)


@mcp.tool(annotations=_READONLY, structured_output=False)
def search_knowledge(q: str) -> str:
    """查詢知識。保留來源代號、類型（來源或推論），以及端點帶回的證據等級與是否已確認。不寫入。"""
    return _finish("search_knowledge", {"q": q})


@mcp.tool(annotations=_READONLY, structured_output=False)
def get_source(source_id: str) -> str:
    """讀一份圖書館來源。本地路徑不會出現在網址欄位。不寫入。"""
    return _finish("get_source", {"source_id": source_id})


@mcp.tool(annotations=_READONLY, structured_output=False)
def list_claims(scope: str, status: str | None = None, region_id: str | None = None, review: str | None = None) -> str:
    """列出主張。scope 為 library 或 personal_context。status 是確認狀態，evidence 是出處。不寫入。"""
    arguments: dict[str, str] = {"scope": scope}
    if status is not None:
        arguments["status"] = status
    if region_id is not None:
        arguments["region_id"] = region_id
    if review is not None:
        arguments["review"] = review
    return _finish("list_claims", arguments)


def main() -> int:
    from sai.paths import assert_isolated_root

    assert_isolated_root()
    # stdio only. streamable-http would be a remote channel, which this ticket does not build.
    mcp.run(transport="stdio")
    return 0
