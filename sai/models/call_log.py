"""Per-call record of model use, for "what did this turn cost?" (TURN-COST-001).

Every attempt the ModelRouter makes (success, failure, mock) becomes one row in
`<data>/usage/calls.jsonl`: which run and stage asked, which provider and model
answered, whether it worked, how long it took and the tokens the provider
reported. No prompt or answer text is ever stored.

The run and stage come from `call_scope(...)`, set where a turn or a post-turn
phase starts; nested scopes override the outer one. The stage name is, in
order: an explicit `task_type` passed to the router, the innermost scope's
stage, else the request's capability.
"""

from __future__ import annotations

import contextvars
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from sai.jsonl_store import append_jsonl_line, read_jsonl_safe
from sai.models.usage import normalize_total_tokens, normalize_usage
from sai.vocabulary import DEFAULT_WORKSPACE_ID

SCHEMA = "model_call/1"


@dataclass(frozen=True)
class CallScope:
    run_id: str | None = None
    stage: str | None = None


_SCOPE: contextvars.ContextVar[CallScope] = contextvars.ContextVar("sai_call_scope", default=CallScope())


@contextmanager
def call_scope(*, run_id: str | None = None, stage: str | None = None) -> Iterator[CallScope]:
    outer = _SCOPE.get()
    scope = replace(outer, **{k: v for k, v in (("run_id", run_id), ("stage", stage)) if v})
    token = _SCOPE.set(scope)
    try:
        yield scope
    finally:
        _SCOPE.reset(token)


def bind_call_scope(*, run_id: str | None = None, stage: str | None = None) -> None:
    """Set the scope for the rest of the current context. Use it inside
    contextvars.copy_context().run(...), so it ends when that run returns."""
    outer = _SCOPE.get()
    _SCOPE.set(replace(outer, **{k: v for k, v in (("run_id", run_id), ("stage", stage)) if v}))


def current_scope() -> CallScope:
    return _SCOPE.get()


def stage_for(task_type: str | None, capability: str | None) -> str:
    if task_type and task_type != "default":
        return task_type
    scope = current_scope()
    if scope.stage:
        return scope.stage
    return (capability or "unknown").lower()


def default_path() -> Path:
    from sai.paths import get_data_dir

    return get_data_dir() / "usage" / "calls.jsonl"


class CallLog:
    """Append-only. `path=None` keeps it in memory."""

    def __init__(self, path: Path | None = None, *, workspace_id: str = DEFAULT_WORKSPACE_ID) -> None:
        self.path = path
        self.workspace_id = workspace_id
        self._rows: list[dict[str, Any]] = []
        if path is not None and Path(path).exists():
            self._rows, _ = read_jsonl_safe(path)

    def record(
        self,
        *,
        provider: str,
        model: str | None,
        ok: bool,
        error_code: str | None,
        latency_ms: float | None,
        usage: dict[str, Any] | None,
        mock: bool,
        task_type: str | None,
        capability: str | None,
    ) -> dict[str, Any]:
        inp, out, cached = normalize_usage(usage)
        row: dict[str, Any] = {
            "schema": SCHEMA,
            "at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "workspace_id": self.workspace_id,
            "run_id": current_scope().run_id,
            "stage": stage_for(task_type, capability),
            "task_type": task_type,
            "capability": capability,
            "provider": provider,
            "model": model,
            "ok": bool(ok),
            "error_code": None if ok else error_code,
            "latency_ms": round(float(latency_ms), 1) if isinstance(latency_ms, (int, float)) else None,
            "mock": bool(mock),
            "usage_reported": bool(usage),
            "input_tokens": inp,
            "output_tokens": out,
            "cached_tokens": cached,
        }
        total = normalize_total_tokens(usage)
        if total is not None:
            row["total_tokens"] = total
        self._rows.append(row)
        if self.path is not None:
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
            append_jsonl_line(Path(self.path), _dumps(row))
        return row

    def rows(self) -> list[dict[str, Any]]:
        return list(self._rows)

    def for_run(self, run_id: str) -> list[dict[str, Any]]:
        return [r for r in self._rows if r.get("run_id") == run_id and r.get("workspace_id") == self.workspace_id]


def _dumps(row: dict[str, Any]) -> str:
    import json

    return json.dumps(row, ensure_ascii=False, separators=(",", ":"))


def _tokens(row: dict[str, Any]) -> int:
    total = row.get("total_tokens")
    if isinstance(total, int):
        return total
    return int(row.get("input_tokens") or 0) + int(row.get("output_tokens") or 0)


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Totals for a set of call rows, overall and per stage."""

    def block(items: list[dict[str, Any]]) -> dict[str, Any]:
        return {
            "calls": len(items),
            "ok": sum(1 for r in items if r.get("ok")),
            "failed": sum(1 for r in items if not r.get("ok")),
            "mock": sum(1 for r in items if r.get("mock")),
            "input_tokens": sum(int(r.get("input_tokens") or 0) for r in items),
            "output_tokens": sum(int(r.get("output_tokens") or 0) for r in items),
            "cached_tokens": sum(int(r.get("cached_tokens") or 0) for r in items),
            "tokens": sum(_tokens(r) for r in items),
            "latency_ms": round(sum(float(r.get("latency_ms") or 0) for r in items), 1),
        }

    stages: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        stages.setdefault(str(r.get("stage") or "unknown"), []).append(r)
    return {**block(rows), "by_stage": {k: block(v) for k, v in sorted(stages.items())}}


__all__ = ["CallLog", "CallScope", "SCHEMA", "bind_call_scope", "call_scope", "current_scope", "default_path", "stage_for", "summarize"]
