"""SAI-585: a model call made while a request waits gives up at its deadline (sai/runtime/sync_call.py)."""

from __future__ import annotations

import threading
from contextlib import contextmanager
from typing import Any

import pytest

from sai.models.call_log import call_scope, current_scope
from sai.models.schema import ModelResponse
from sai.runtime import sync_call

#: Long enough that a passing run never reaches it, short enough that a hang fails fast.
HANG_S = 5.0


class StuckRouter:
    """A provider that never answers until the test lets it go."""

    def __init__(self) -> None:
        self.release = threading.Event()
        self.kwargs: list[dict[str, Any]] = []

    def generate_request(self, request, **kw):
        self.kwargs.append(kw)
        self.release.wait()
        return ModelResponse(text="太晚的回答。", provider="fake", model="m", status="ok")


@contextmanager
def stuck_model(monkeypatch):
    """A stuck router and a 0.2 s deadline; the router is let go when the block ends."""
    monkeypatch.setattr(sync_call, "SYNC_DEADLINE_S", 0.2)
    router = StuckRouter()
    try:
        yield router
    finally:
        router.release.set()


def returns_in_time(fn):
    """Run fn on a thread; fail if it is still waiting after HANG_S."""
    out: list = []
    worker = threading.Thread(target=lambda: out.append(fn()), daemon=True)
    worker.start()
    worker.join(HANG_S)
    assert not worker.is_alive(), f"still waiting after {HANG_S}s with a {sync_call.SYNC_DEADLINE_S}s deadline"
    return out[0]


def test_a_stuck_call_ends_at_the_deadline_as_a_timeout(monkeypatch):
    with stuck_model(monkeypatch) as stuck:
        resp = returns_in_time(lambda: sync_call.call_within(lambda d: stuck.generate_request(None, deadline_s=d)))
    assert (resp.status, resp.error_code) == ("error", "TIMEOUT")
    assert stuck.kwargs == [{"deadline_s": 0.2}]


def test_an_answer_and_an_error_pass_through_and_the_scope_reaches_the_call():
    seen: list[tuple[float, str | None]] = []

    def answer(d):
        seen.append((d, current_scope().stage))
        return ModelResponse(text="ok", provider="fake", model="m")

    with call_scope(stage="weekly_review"):
        assert sync_call.call_within(answer).text == "ok"
    assert seen == [(sync_call.SYNC_DEADLINE_S, "weekly_review")]
    with pytest.raises(RuntimeError, match="down"):
        sync_call.call_within(lambda d: (_ for _ in ()).throw(RuntimeError("down")))


def test_the_abandoned_call_runs_on_a_daemon_thread():
    seen: list[bool] = []
    sync_call.call_within(
        lambda d: (
            seen.append(threading.current_thread().daemon)
            or ModelResponse(text="ok", provider="f", model="m", status="ok")
        )
    )
    assert seen == [True]
