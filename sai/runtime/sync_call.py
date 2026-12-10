"""A model call made while an HTTP request waits gets a deadline, so a stuck provider cannot hold the request."""

from __future__ import annotations

import contextvars
import queue
import threading
from collections.abc import Callable

from sai.models.schema import ModelResponse, ProviderErrorCode

#: The slowest answer in data/usage/calls.jsonl up to 2026-12-10 took 47 s (codex); codex itself waits up to 180 s.
SYNC_DEADLINE_S = 60.0


def call_within(call: Callable[[float], ModelResponse]) -> ModelResponse:
    """Run `call(deadline_s)` and return a TIMEOUT error once the deadline passes.

    The router gets the same deadline, so it cuts the provider call short; the thread wait
    also covers a provider that ignores its timeout. A late answer goes to no one."""
    deadline_s = SYNC_DEADLINE_S
    done: queue.Queue[ModelResponse | BaseException] = queue.Queue(maxsize=1)
    ctx = contextvars.copy_context()

    def work() -> None:
        try:
            done.put(ctx.run(call, deadline_s))
        except BaseException as exc:  # handed to the waiting thread
            done.put(exc)

    # A daemon thread: an abandoned stuck call must not hold up interpreter exit.
    threading.Thread(target=work, name="sync-model-call", daemon=True).start()
    try:
        value = done.get(timeout=deadline_s)
    except queue.Empty:
        return ModelResponse(
            text="",
            provider="",
            model="",
            status="error",
            error=f"no answer within the {deadline_s:.0f}s deadline",
            error_code=ProviderErrorCode.TIMEOUT.value,
            metadata={"deadline_exceeded": True, "deadline_s": deadline_s},
        )
    if isinstance(value, BaseException):
        raise value
    return value
