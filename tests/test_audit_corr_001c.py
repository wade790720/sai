"""AUDIT-CORR-001-C — F01, the new_thread() seam.

AUDIT-CORR-001 fixed thread ownership for `open_thread()` and its regression
test (test_audit_corr_001.py::test_f01_late_completion_cannot_contaminate_
another_thread) covers that seam. It does not cover the OTHER way a user
leaves a conversation: pressing "+", which is `SaiCore.new_thread()` and
`POST /v1/conversations`.

That seam stayed broken. new_thread() called `self.session.clear()` — mutating
whichever session object was bound at the time, i.e. the PREVIOUS thread's —
and then set active_thread_id to the new thread without registering a session
for it. The next _sync_session_to_thread(N) early-returned (active_thread_id
was already N), so self.session still pointed at thread A's session. A request
still in flight on A then finalized into that object, and the new
conversation's first prompt was assembled from it.

Both seams must stay covered. These tests are written to FAIL against the
pre-fix code.

Temp directories, isolated SAI_ROOT and a fake provider only — nothing here
may touch real Sai user data or call a paid provider.
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from sai.paths import get_sai_root
from sai.runtime.schema import SaiRequest

from tests.test_audit_corr_001 import _build_core, _dirs

# Distinctive enough that an accidental substring match is impossible.
ALPHA_FIRST = "ALPHA_PRIVATE_SENTINEL passport X1234567"
ALPHA_SECOND = "ALPHA_INFLIGHT_SENTINEL reactor coolant temperature"
NOVEMBER_FIRST = "NOVEMBER_SENTINEL what is the capital of France"
ALPHA_MARKERS = ("ALPHA_PRIVATE_SENTINEL", "ALPHA_INFLIGHT_SENTINEL",
                 "passport", "X1234567", "reactor coolant")


# =====================================================================
# 1. In-process: the production new_thread() path
# =====================================================================


def test_f01_new_thread_during_an_in_flight_request_starts_an_empty_session(
    tmp_path: Path,
) -> None:
    """Contract: model context is owned by a thread.

    Counterexample: while thread A's request is in flight the user presses
    "+". A completes and finalizes into the session object new_thread() just
    cleared and left bound, so the brand-new conversation's first prompt
    carries A's turns.
    """
    core, _ = _build_core(_dirs(tmp_path))

    prompts: list[str] = []
    original = core.router.generate_request
    hook: dict[str, Any] = {"fn": None}

    def recording(request, **kwargs):
        prompts.append(request.prompt or "")
        response = original(request, **kwargs)
        # Fire AFTER the provider returns but BEFORE _finalize appends —
        # that is exactly where the user's "+" press lands.
        fn = hook.pop("fn", None)
        hook["fn"] = None
        if fn is not None:
            fn()
        return response

    core.router.generate_request = recording  # type: ignore[method-assign]
    try:
        _, thread_a = core.chat(SaiRequest(input=ALPHA_FIRST))

        created: dict[str, Any] = {}
        hook["fn"] = lambda: created.update(n=core.new_thread())
        core.chat(SaiRequest(input=ALPHA_SECOND), thread_id=thread_a["id"])

        thread_n = created["n"]["id"]
        assert thread_n != thread_a["id"]
        assert core.active_thread_id == thread_n, "the user is now in the new conversation"

        # The new conversation must start empty, before it is ever used.
        session_n = core._sessions.get(thread_n)
        assert session_n is not None, "new_thread must register a session for its own thread"
        assert session_n.turn_count() == 0, (
            "a brand-new conversation cannot already have turns: "
            f"{[t.text for t in session_n.recent(limit=50)]}"
        )
        assert core.session is session_n, "the new thread's own session must be the bound one"

        # A's session must survive intact — new_thread may not destroy it.
        session_a = core._sessions.get(thread_a["id"])
        assert session_a is not None and session_a is not session_n
        a_text = " ".join(t.text for t in session_a.recent(limit=50))
        assert "ALPHA_PRIVATE_SENTINEL" in a_text
        assert "ALPHA_INFLIGHT_SENTINEL" in a_text, "A's late completion belongs to A"

        # Now the user actually types in the new conversation.
        prompts.clear()
        response_n, _ = core.chat(SaiRequest(input=NOVEMBER_FIRST), thread_id=thread_n)
        n_prompt = prompts[-1]

        leaked = [m for m in ALPHA_MARKERS if m in n_prompt]
        assert not leaked, f"thread A content reached the new conversation's prompt: {leaked}"
        assert "NOVEMBER_SENTINEL" in n_prompt

        # The first turn of a new conversation assembles no prior turns.
        assembled = [
            e for e in core.events.get_events_for_run(response_n.run_id)
            if (e.get("event_type") if isinstance(e, dict) else e.event_type)
            == "core.context.assembled"
        ]
        assert assembled, "expected a context-assembled event"
        meta = (assembled[0].get("safe_metadata") if isinstance(assembled[0], dict)
                else assembled[0].safe_metadata) or {}
        assert meta.get("recent_turn_count") == 0, (
            f"new conversation assembled {meta.get('recent_turn_count')} prior turns"
        )

        # Transcripts stay separated on disk.
        a_messages = core.list_thread_messages(thread_a["id"]) or []
        n_messages = core.list_thread_messages(thread_n) or []
        assert any("ALPHA_INFLIGHT_SENTINEL" in m["content"] for m in a_messages)
        assert all("ALPHA" not in m["content"] for m in n_messages)
        assert any("NOVEMBER_SENTINEL" in m["content"] for m in n_messages)
    finally:
        core.router.generate_request = original  # type: ignore[method-assign]


def test_f01_new_thread_does_not_clear_the_previous_thread_session(tmp_path: Path) -> None:
    """The narrow mechanism, isolated: "+" must not reach into another
    thread's session object at all, in flight or not."""
    core, _ = _build_core(_dirs(tmp_path))

    _, thread_a = core.chat(SaiRequest(input=ALPHA_FIRST))
    session_a = core._sessions[thread_a["id"]]
    turns_before = session_a.turn_count()
    assert turns_before > 0

    thread_n = core.new_thread()

    assert session_a.turn_count() == turns_before, "A's session was cleared by '+'"
    assert core.session is not session_a, "the new thread reused A's session object"
    assert core._sessions[thread_n["id"]].turn_count() == 0


def test_f01_reopening_the_previous_thread_still_restores_its_context(tmp_path: Path) -> None:
    """The fix must not break the ordinary path: going back to A rebuilds A."""
    core, _ = _build_core(_dirs(tmp_path))

    _, thread_a = core.chat(SaiRequest(input=ALPHA_FIRST))
    thread_n = core.new_thread()
    core.chat(SaiRequest(input=NOVEMBER_FIRST), thread_id=thread_n["id"])

    core.open_thread(thread_a["id"])
    a_text = " ".join(t.text for t in core.session.recent(limit=50))
    assert "ALPHA_PRIVATE_SENTINEL" in a_text
    assert "NOVEMBER_SENTINEL" not in a_text


# =====================================================================
# 2. Over real HTTP: POST /v1/conversations is how this is reachable
# =====================================================================

_SERVER_BOOT = '''
import os, time
from sai.models.schema import ModelResponse
from sai.runtime import server as srv
import sai.models.routing as routing

LOG = os.environ["SAI_TEST_PROMPT_LOG"]
DELAY = float(os.environ["SAI_TEST_DELAY"])


class DelayedMock:
    name, model = "mock", "delayed-mock"
    capabilities = {"general", "fast", "coding"}

    # Routing checks eligibility before calling anything (AUDIT-CORR-001-D
    # F09), so a provider double has to answer the availability contract too.
    def available(self):
        return True

    def configured(self):
        return True

    def generate_request(self, request, **kw):
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write("=====PROMPT=====\\n")
            fh.write((getattr(request, "prompt", "") or "") + "\\n")
        time.sleep(DELAY)
        return ModelResponse(text="[delayed mock] done", provider="mock",
                             model="delayed-mock", status="ok")

    def generate(self, prompt, **kw):
        return self.generate_request(None)


_init = routing.ModelRouter.__init__


def _patched(self, *a, **kw):
    _init(self, *a, **kw)
    self.providers["mock"] = DelayedMock()


routing.ModelRouter.__init__ = _patched
srv.serve(port=int(os.environ["SAI_TEST_PORT"]), prefer_mock=True)
'''


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _call(base: str, method: str, path: str, body=None, timeout: float = 30):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(base + path, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    req.add_header("Origin", "http://localhost:5173")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        return e.code, {"raw": e.read().decode("utf-8", "replace")}
    except Exception as e:  # noqa: BLE001
        return None, {"transport_error": repr(e)}


def test_f01_new_thread_over_http_does_not_leak_into_the_new_conversation(
    tmp_path: Path,
) -> None:
    """The defect is reachable through POST /v1/conversations, so it is
    verified there too — a helper-only test would not have caught it."""
    project_root = get_sai_root()
    root = tmp_path / "sai_root"
    root.mkdir()
    shutil.copytree(project_root / "config", root / "config")

    boot = tmp_path / "boot_server.py"
    boot.write_text(_SERVER_BOOT, encoding="utf-8")

    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    prompt_log = tmp_path / "prompts.txt"
    delay = 1.5

    env = dict(os.environ)
    env.update({
        "SAI_ROOT": str(root),
        "SAI_PREFER_MOCK": "1",
        "SAI_TEST_PORT": str(port),
        "SAI_TEST_PROMPT_LOG": str(prompt_log),
        "SAI_TEST_DELAY": str(delay),
        "PYTHONPATH": str(project_root),
        "PYTHONIOENCODING": "utf-8",
    })

    proc = subprocess.Popen(
        [sys.executable, str(boot)], cwd=str(project_root), env=env,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    try:
        for _ in range(80):
            if _call(base, "GET", "/v1/status")[0] == 200:
                break
            time.sleep(0.25)
        else:
            proc.terminate()
            pytest.fail(f"runtime server did not start: {proc.stdout.read() if proc.stdout else ''}")

        status, chat_a = _call(base, "POST", "/v1/chat",
                               {"input": ALPHA_FIRST, "provider": "mock"})
        assert status == 200, chat_a
        thread_a = ((chat_a.get("thread") or {}) or {}).get("id")
        assert thread_a

        # Second A turn goes in flight on its own connection.
        holder: dict[str, Any] = {}

        def in_flight() -> None:
            holder["r"] = _call(base, "POST", "/v1/chat",
                                {"input": ALPHA_SECOND, "thread_id": thread_a,
                                 "provider": "mock"})

        worker = threading.Thread(target=in_flight)
        worker.start()
        time.sleep(delay / 3)  # the request is now inside the provider call

        # The "+" button, mid-flight.
        status, new_thread = _call(base, "POST", "/v1/conversations", {})
        assert status == 200, new_thread
        thread_n = ((new_thread.get("thread") or {}) or {}).get("id")
        assert thread_n and thread_n != thread_a

        worker.join(timeout=30)
        assert holder.get("r", (None,))[0] == 200, holder

        # First message in the new conversation.
        status, chat_n = _call(base, "POST", "/v1/chat",
                               {"input": NOVEMBER_FIRST, "thread_id": thread_n,
                                "provider": "mock"})
        assert status == 200, chat_n

        # What the provider was actually handed for that turn.
        # blocks[-1] is not it: response-first cognition (f78c3f6d) logs the
        # previous turn's own world-routing prompt ("USER: …\n\nSAI: …") on
        # the worker after this chat prompt is already written. That call is
        # about thread A, and the new conversation's transcript stays clean.
        blocks = [b for b in prompt_log.read_text(encoding="utf-8").split("=====PROMPT=====") if b.strip()]
        chat_prompts = [b for b in blocks if "NOVEMBER_SENTINEL" in b and "SAI:" not in b]
        assert chat_prompts, "the new conversation's chat prompt was not logged"
        n_prompt = chat_prompts[-1]
        leaked = [m for m in ALPHA_MARKERS if m in n_prompt]
        assert not leaked, (
            f"thread A content reached the new conversation over HTTP: {leaked}\n"
            f"prompt was:\n{n_prompt}"
        )
        assert "NOVEMBER_SENTINEL" in n_prompt

        # And the persisted transcripts stayed separate.
        status, detail_n = _call(base, "GET", f"/v1/conversations/{thread_n}")
        blob_n = json.dumps(detail_n, ensure_ascii=False)
        assert not [m for m in ALPHA_MARKERS if m in blob_n]

        status, detail_a = _call(base, "GET", f"/v1/conversations/{thread_a}")
        blob_a = json.dumps(detail_a, ensure_ascii=False)
        assert "ALPHA_INFLIGHT_SENTINEL" in blob_a, "A's own turn must still be in A"
        assert "NOVEMBER_SENTINEL" not in blob_a
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
