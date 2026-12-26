"""Per-call record of model use, for "what did this turn cost?" (TURN-COST-001).

Every attempt the ModelRouter makes (success, failure, mock) becomes one row in
`<data>/usage/calls.jsonl`: which run and stage asked, which provider and model
answered, whether it worked, how long it took and the tokens the provider
reported. No prompt or answer text is ever stored.

The run and stage come from `call_scope(...)`; nested scopes override the outer
one. The stage name is, in order: an explicit `task_type` passed to the router,
the innermost scope's stage, else the request's capability.

Inside a chat turn (`turn_scope`, `post_turn_scope`) every `call_scope(stage=...)`
is also a span with one `turn_span/1` row. The rows of a run are written together
when its root ends, because each append to the file costs milliseconds. Rows join
by `span_id` and `parent_id` into one tree per run. The root's span id is the run
id, so work after the answer joins it from another thread or after a restart.
`turn_id` names the person's send, which can have a second run when it is
resumed; `run_id` also names runs that are not turns (weekly review, portrait).

`CallLog.rows()`, `for_run()` and `summarize()` see model calls only.

A fault in the tracing itself is logged and costs rows, never the answer (`_guard`).
"""

from __future__ import annotations

import contextvars
import logging
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from functools import partial
from pathlib import Path
from typing import Any
from uuid import uuid4

from sai.jsonl_store import append_jsonl_lines, read_jsonl_safe
from sai.models.usage import normalize_total_tokens, normalize_usage
from sai.vocabulary import DEFAULT_WORKSPACE_ID

SCHEMA = "model_call/1"
SPAN_SCHEMA = "turn_span/1"

ROOT_STAGE = "turn"
POST_TURN_STAGE = "post_turn"
#: The stages up to the answer, which every finished run names; one that did not run gets a `skipped`
#: row. `post_turn` is not here: it has no row while its job still waits.
TURN_STAGES = ("retrieval", "query_rewrite", "rerank", "answer")

TOKEN_FIELDS = ("input_tokens", "output_tokens", "cached_tokens", "total_tokens")


def new_span_id() -> str:
    return f"span_{uuid4().hex[:12]}"


@contextmanager
def _guard() -> Iterator[None]:
    """Every step of the tracing runs in here, and never the traced work, whose exceptions must pass."""
    try:
        yield
    except Exception:
        logging.getLogger(__name__).warning("model call log: a stage was not recorded", exc_info=True)


@dataclass
class Trace:
    """What the spans of one run share."""

    log: CallLog | None
    turn_id: str
    run_id: str
    stages: set[str] = field(default_factory=set)
    #: Rows waiting for the root to end; None once it has, so a stage that ends later writes its own row.
    rows: list[dict[str, Any]] | None = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def add(self, row: dict[str, Any], *, last: bool) -> None:
        with self.lock:
            if self.rows is not None:
                self.rows.append(row)
                if not last:
                    return
            ready, self.rows = self.rows or [row], None
        if self.log is not None:
            self.log.record_spans(ready)


@dataclass
class Span:
    """One timed stage of a chat turn. Its tokens are those of the model calls under it, up to its end."""

    trace: Trace
    stage: str
    parent: Span | None = None
    parent_id: str | None = None
    span_id: str = field(default_factory=new_span_id)
    outcome: str = "ok"
    error_code: str | None = None
    tokens: dict[str, int] = field(default_factory=lambda: dict.fromkeys(TOKEN_FIELDS, 0))

    def child(self, stage: str) -> Span:
        self.trace.stages.add(stage)
        return Span(self.trace, stage, self, self.span_id)

    def add(self, row: dict[str, Any]) -> None:
        span: Span | None = self
        while span is not None:
            for name in TOKEN_FIELDS[:3]:
                span.tokens[name] += int(row.get(name) or 0)
            span.tokens["total_tokens"] += _tokens(row)
            span = span.parent

    def fail(self, error_code: str | None) -> None:
        self.outcome, self.error_code = "failed", error_code

    def ended_with(self, reply: Any) -> None:
        """Take the outcome from a ModelResponse or a SaiResponse."""
        meta = reply.metadata or {}
        if meta.get("stopped"):
            self.outcome = "stopped"
        elif reply.status == "error" or getattr(reply, "error", None):
            self.fail(getattr(reply, "error_code", None) or meta.get("error_code"))

    def end(self, latency_ms: float) -> None:
        row = {
            "schema": SPAN_SCHEMA,
            "at": _now(),
            "run_id": self.trace.run_id,
            "turn_id": self.trace.turn_id,
            "span_id": self.span_id,
            "parent_id": self.parent_id,
            "stage": self.stage,
            "outcome": self.outcome,
            "error_code": self.error_code,
            "latency_ms": round(latency_ms, 1),
            **self.tokens,
        }
        self.trace.add(row, last=self.parent is None)

    def skip(self) -> None:
        self.outcome = "skipped"
        self.end(0.0)


@dataclass(frozen=True)
class CallScope:
    run_id: str | None = None
    stage: str | None = None
    #: The open stage of the chat turn; None outside a turn.
    span: Span | None = None


_SCOPE: contextvars.ContextVar[CallScope] = contextvars.ContextVar("sai_call_scope", default=CallScope())


@contextmanager
def call_scope(*, run_id: str | None = None, stage: str | None = None) -> Iterator[CallScope]:
    outer = _SCOPE.get()
    scope = replace(outer, run_id=run_id or outer.run_id, stage=stage or outer.stage)
    with _open(scope, partial(outer.span.child, stage) if outer.span and stage else None) as opened:
        yield opened


@contextmanager
def _open(scope: CallScope, start: Callable[[], Span] | None) -> Iterator[CallScope]:
    """Make `scope` current, and time the span that `start` makes until the block ends.

    When `start` fails, the calls of the block join the stage outside it."""
    span: Span | None = None
    if start is not None:
        with _guard():
            span = start()
            scope = replace(scope, span=span)
    token = _SCOPE.set(scope)
    started = time.perf_counter()
    try:
        yield scope
    except BaseException as exc:
        if span is not None:
            with _guard():
                code = getattr(exc, "code", None)
                span.fail(code if isinstance(code, str) else type(exc).__name__)
        raise
    finally:
        _SCOPE.reset(token)
        if span is not None:
            with _guard():
                span.end((time.perf_counter() - started) * 1000)


def _log_of(router: Any) -> CallLog | None:
    calls = getattr(router, "calls", None)
    return calls if isinstance(calls, CallLog) else None


@contextmanager
def turn_scope(router: Any, *, run_id: str, turn_id: str | None = None) -> Iterator[None]:
    """One run of a chat turn, up to its answer. A send without a durable turn id is named by its run."""

    def root() -> Span:
        return Span(Trace(_log_of(router), turn_id or run_id, run_id), ROOT_STAGE, span_id=run_id)

    with _open(CallScope(run_id, ROOT_STAGE), root) as scope:
        try:
            yield
        finally:
            for stage in TURN_STAGES:
                with _guard():
                    if scope.span is not None and stage not in scope.span.trace.stages:
                        scope.span.child(stage).skip()


def _post_turn_span(router: Any, run_id: str, turn_id: str | None) -> Span:
    return Span(Trace(_log_of(router), turn_id or run_id, run_id), POST_TURN_STAGE, parent_id=run_id)


@contextmanager
def post_turn_scope(router: Any, *, run_id: str, turn_id: str | None = None) -> Iterator[None]:
    """The work after the answer of `run_id`, on whatever thread it runs."""
    with _open(CallScope(run_id, POST_TURN_STAGE), partial(_post_turn_span, router, run_id, turn_id)):
        yield


def skip_post_turn(router: Any, *, run_id: str, turn_id: str | None = None) -> None:
    with _guard():
        _post_turn_span(router, run_id, turn_id).skip()


def stage_ended_with(reply: Any) -> None:
    """Say how the open stage ended when a reply, and not an exception, tells it. Nothing outside a turn."""
    span = _SCOPE.get().span
    if span is not None:
        with _guard():
            span.ended_with(reply)


def stage_failed(error_code: str | None) -> None:
    """Say that the open stage failed when nothing raised and there is no reply to read."""
    span = _SCOPE.get().span
    if span is not None:
        with _guard():
            span.fail(error_code)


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
            loaded, _ = read_jsonl_safe(path)
            self._rows = [row for row in loaded if not _is_span(row)]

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
        scope = current_scope()
        row: dict[str, Any] = {
            "schema": SCHEMA,
            "at": _now(),
            "workspace_id": self.workspace_id,
            "run_id": scope.run_id,
            "turn_id": None,
            "span_id": new_span_id(),
            "parent_id": None,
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
        if scope.span is not None:
            with _guard():
                row["turn_id"], row["parent_id"] = scope.span.trace.turn_id, scope.span.span_id
                scope.span.add(row)
        self._rows.append(row)
        self._append([row])
        return row

    def record_spans(self, rows: list[dict[str, Any]]) -> None:
        self._append([{**row, "workspace_id": self.workspace_id} for row in rows])

    def _append(self, rows: list[dict[str, Any]]) -> None:
        if self.path is not None:
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
            append_jsonl_lines(Path(self.path), [_dumps(row) for row in rows])

    def rows(self) -> list[dict[str, Any]]:
        return list(self._rows)

    def for_run(self, run_id: str) -> list[dict[str, Any]]:
        return [r for r in self._rows if r.get("run_id") == run_id and r.get("workspace_id") == self.workspace_id]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _dumps(row: dict[str, Any]) -> str:
    import json

    return json.dumps(row, ensure_ascii=False, separators=(",", ":"))


def _is_span(row: dict[str, Any]) -> bool:
    return str(row.get("schema") or "").startswith("turn_span/")


def _tokens(row: dict[str, Any]) -> int:
    total = row.get("total_tokens")
    if isinstance(total, int):
        return total
    return int(row.get("input_tokens") or 0) + int(row.get("output_tokens") or 0)


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Totals for a set of call rows, overall and per stage. A turn's stage rows are not calls and are left out."""
    rows = [r for r in rows if not _is_span(r)]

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


__all__ = [
    "SCHEMA",
    "SPAN_SCHEMA",
    "CallLog",
    "CallScope",
    "Span",
    "call_scope",
    "current_scope",
    "default_path",
    "post_turn_scope",
    "skip_post_turn",
    "stage_ended_with",
    "stage_failed",
    "stage_for",
    "summarize",
    "turn_scope",
]
