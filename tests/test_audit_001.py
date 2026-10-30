"""AUDIT-001 — turn isolation on the live core.

Three regressions from the 2026-10-30 audit (findings 1, 2, 11). Each test
fails on the pre-fix code for the reason the ticket names. No real model
calls, no real data/, no ports 8787 or 5173.
"""

from __future__ import annotations

import threading
from pathlib import Path

from sai.models.schema import ModelResponse
from sai.runtime.read_now import ReadSource
from sai.runtime.schema import SaiRequest
from tests.test_audit_corr_001 import _build_core, _dirs


def test_assemble_keeps_the_owning_thread_while_read_now_runs(tmp_path: Path) -> None:
    """Finding 1: a fetch in flight must not assemble another thread's history.

    The existing F01 test switches the thread after generate_request, which is
    after the prompt already exists. This one switches inside read_now.read.
    """
    core, _shared = _build_core(_dirs(tmp_path))
    # prefer_mock builds Read-Now disabled, and a disabled service never calls read().
    # The live server leaves it on; this turn has to reach that call.
    core.read_now.enabled = True
    _response_a, thread_a = core.chat(SaiRequest(input="ALPHA-SECRET prior turn"))
    _response_b, thread_b = core.chat(SaiRequest(input="BETA-SECRET prior turn"))

    entered = threading.Event()
    release = threading.Event()
    switched = threading.Event()
    prompts: list[str] = []
    errors: list[BaseException] = []

    def blocking_read(url: str, **_kwargs: object) -> ReadSource:
        entered.set()
        assert release.wait(5), "read_now.read was not released"
        return ReadSource(url=url, kind="web", status="FAILED", host="example.com", failure_code="FETCH_FAILED")

    original_generate = core.router.generate_request

    def capture_generate(request: object, *args: object, **kwargs: object) -> ModelResponse:
        prompts.append(getattr(request, "prompt", ""))
        return original_generate(request, *args, **kwargs)  # type: ignore[arg-type]

    core.read_now.read = blocking_read  # type: ignore[method-assign]
    core.router.generate_request = capture_generate  # type: ignore[method-assign]

    def run_owning_turn() -> None:
        try:
            core.chat(
                SaiRequest(input="讀一下 https://example.com/alpha-page"),
                thread_id=thread_a["id"],
            )
        except BaseException as exc:  # noqa: BLE001 — surface the worker failure
            errors.append(exc)

    def switch_to_other_thread() -> None:
        try:
            core.open_thread(thread_b["id"])
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)
        finally:
            switched.set()

    owner = threading.Thread(target=run_owning_turn, name="audit-001-owner")
    other = threading.Thread(target=switch_to_other_thread, name="audit-001-other")
    owner.start()
    try:
        assert entered.wait(5), "turn never reached read_now.read"
        other.start()
        assert switched.wait(5), "the other thread did not rebind the session"
    finally:
        release.set()
        owner.join(10)
        if other.ident is not None:
            other.join(5)

    assert errors == []
    assert prompts, "the model was never called"
    assert "ALPHA-SECRET" in prompts[0]
    assert "BETA-SECRET" not in prompts[0]


def test_live_core_model_failure_is_an_error_without_a_saved_mock() -> None:
    """Finding 2: a live-core outage must not be stored as a mock answer or a cognition job."""
    import sai.runtime.server as srv

    core = srv._build_core(False)

    def fail_request(*_args: object, **_kwargs: object) -> ModelResponse:
        return ModelResponse(
            text="",
            provider="qwen",
            model="qwen3-max",
            status="error",
            error="provider down",
            error_code="PROVIDER_ERROR",
            metadata={"preferred_provider": "qwen", "final_provider": "qwen"},
        )

    core.router.generate_request = fail_request  # type: ignore[method-assign]
    response, thread = core.chat(SaiRequest(input="what is the weather"), async_cognition=True)
    messages = core.list_thread_messages(thread["id"]) or []
    stored = " ".join(str(m.get("content") or "") for m in messages)

    assert response.status == "error"
    assert "[mock]" not in (response.text or "")
    assert "development fallback" not in (response.text or "")
    assert "[mock]" not in stored
    assert "development fallback" not in stored
    assert core.cognition_jobs.list_pending(workspace_id=core.workspace_id) == []
    assert core.cognition_jobs.list_recent(workspace_id=core.workspace_id) == []


def test_concurrent_get_core_starts_one_worker() -> None:
    """Finding 11: two requests rebuilding the core must not leave a second worker running."""
    import sai.runtime.server as srv

    srv.reset_core()
    entered, release, second_started, second_built = (threading.Event() for _ in range(4))
    builds = {"n": 0}
    tally = threading.Lock()
    results: list[object] = []
    errors: list[BaseException] = []
    original = srv._build_core

    def slow_build(prefer_mock: bool):
        with tally:
            builds["n"] += 1
            n = builds["n"]
        if n == 1:
            entered.set()
            assert release.wait(5), "first get_core build was not released"
        else:
            second_built.set()
        return original(prefer_mock)

    srv._build_core = slow_build  # type: ignore[method-assign]

    def call(second: bool = False) -> None:
        try:
            if second:
                second_started.set()
            results.append(srv.get_core())
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    first = threading.Thread(target=call, name="audit-001-core-a")
    second = threading.Thread(target=call, kwargs={"second": True}, name="audit-001-core-b")
    raced = False
    first.start()
    try:
        assert entered.wait(5), "first get_core never entered _build_core"
        second.start()
        assert second_started.wait(5)
        # The first build is held here. A second build means both passed the
        # unlocked None check. After the lock, the second waits and this stays unset.
        raced = second_built.wait(0.5)
    finally:
        release.set()
        first.join(15)
        if second.ident is not None:
            second.join(15)
        srv._build_core = original  # type: ignore[method-assign]

    workers = [t for t in threading.enumerate() if t.name == "cognition-worker" and t.is_alive()]
    try:
        assert errors == []
        assert not raced, "second get_core built another core while the first was still constructing"
        assert len(results) == 2
        assert results[0] is results[1]
        assert len(workers) == 1
    finally:
        seen: list[object] = []
        for core in results:
            if core not in seen:
                seen.append(core)
                core.cognition_worker.stop()  # type: ignore[attr-defined]
        srv.reset_core()
        for thread in workers:
            if thread.is_alive():
                thread.join(2)
