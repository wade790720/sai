"""Codex subscription provider: answers through the official `codex exec` CLI.

The Owner signs in to Codex with their own ChatGPT account (`codex login`).
Sai never reads, copies or forwards that login: it only starts the CLI, which
uses it. This is a Codex *agent* run, not an OpenAI API call, so:

- every call runs with the least the CLI allows: read-only sandbox, no shell,
  no web search, no plugins/apps, ephemeral session, an empty scratch folder
  as its workspace, and Sai's own API keys removed from its environment;
- a Codex signed in with an API key is refused, so a "subscription" call never
  bills the API in secret;
- usage is what the CLI reports per turn (Codex adds its own agent prompt, so
  input tokens are high even for short questions). The plan's remaining
  allowance is not exposed; it is shown in ChatGPT settings → Usage.

OpenAI permits ChatGPT-plan use for local, personal apps, not for hosted or
commercial services. Keep this provider local and single-user.
"""

from __future__ import annotations

import ctypes
import enum
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Sequence
from contextlib import suppress
from typing import Any, ClassVar

from sai.models.base import ModelProvider
from sai.models.errors import RETIRED, classify
from sai.models.schema import Capability, ModelResponse, ProviderErrorCode
from sai.models.secrets import redact

E = ProviderErrorCode

#: Windows opens a console for a console program when Sai has none of its own, as in the desktop app.
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


_desktop_seen: tuple[float, str | None] | None = None


def _desktop_app_codex() -> str | None:
    """The CLI the Codex desktop app bundles on Windows. Its WindowsApps folder
    cannot be listed, so ask Windows where the package lives. A found path is kept
    while it exists (an app update moves it); "none" is kept for NOT_FOUND_TTL_S,
    so an app installed while Sai runs is found on the next recheck."""
    global _desktop_seen
    if os.name != "nt":
        return None
    seen = _desktop_seen
    if seen and seen[1] and os.path.isfile(seen[1]):
        return seen[1]
    if seen and not seen[1] and time.monotonic() - seen[0] < CodexCliProvider.NOT_FOUND_TTL_S:
        return None
    found = _ask_windows_for_desktop_codex()
    _desktop_seen = (time.monotonic(), found)
    return found


def _ask_windows_for_desktop_codex() -> str | None:
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "(Get-AppxPackage OpenAI.Codex).InstallLocation"],
            capture_output=True,
            text=True,
            timeout=20,
            creationflags=NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    for loc in reversed([ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]):
        exe = os.path.join(loc, "app", "resources", "codex.exe")
        if os.path.isfile(exe):
            return exe
    return None


_DISABLED_FEATURES = (
    "shell_tool", "apps", "plugins", "multi_agent", "image_generation",
    "browser_use", "computer_use", "hooks",
)

_TOOL_ITEMS = {"command_execution", "file_change", "mcp_tool_call", "web_search"}

_STATUS = r"(?<![a-z0-9])(?:status|http|code|error)\W{0,3}"
#: A 5xx in the forms the CLI prints: `unexpected status 503 ...` and, from its HTTP library, `503 Service Unavailable`.
_STATED_5XX = re.compile(
    r"(?:" + _STATUS + r"|(?<![a-z0-9])(?:status_?code\W{1,4}|http/\d(?:\.\d)?\s))5\d\d\b"
    r"|(?<![\w.])5\d\d (?:internal server error|bad gateway|service unavailable|gateway time-?out)\b"
)
#: The CLI drops the status of some failures. A stream cut before its end may have been served, and a 503 with the code
#: `slow_down` reads like a refusal: `rate limit exceeded: ...`. A real 429 states its status or the usage limit.
_NO_STATUS = re.compile(r"^(?:stream disconnected before completion|rate limit exceeded):")
_STATED_4XX = re.compile(_STATUS + r"4\d\d\b")
_CODEX_RULES: tuple[tuple[re.Pattern[str], E], ...] = (
    (re.compile(r"usage[ _]?limit"), E.QUOTA_EXHAUSTED),
    (
        re.compile(
            r"\bnot logged in\b|(?<!\bthe )(?<!\ba )\blog in\b(?! (?:[/~.\\]|[a-z]:))"
            r"|\bsign in\b|\bcodex login\b|\brefresh token\b"
            r"|\b(?:please |re-?)login\b|\blogin (?:required|expired|again)\b"
            r"|\bunauthorized\b|" + _STATUS + r"401\b"
        ),
        E.AUTH_FAILED,
    ),
    (
        re.compile(r"\brate[ _-]?limit|\btoo many requests\b|" + _STATUS + r"429\b"),
        E.RATE_LIMITED,
    ),
)


_RETIREMENT_WARNING = re.compile(
    r"^(?=.*\bwarn(?:ing)?\b)(?=.*\b(?:deprecat\w*|" + RETIRED + r")).*$\n?", re.IGNORECASE | re.MULTILINE
)


def _without_retirement_warnings(text: str) -> str:
    return _RETIREMENT_WARNING.sub("", text).strip()


def _classify(message: str, calm: str = "") -> E:
    text = message.lower()
    if _STATED_5XX.search(text) or (_NO_STATUS.search(text) and not _STATED_4XX.search(text)):
        return E.PROVIDER_ERROR
    for pattern, code in _CODEX_RULES:
        if pattern.search(text):
            return code
    return classify(0, "", _without_retirement_warnings(calm or message) or message)


def _child_env() -> dict[str, str]:
    """Sai's environment minus every key: Codex must not find an API key and
    bill it, and Sai's provider keys are none of its business."""
    drop = ("_API_KEY", "_TOKEN", "_SECRET")
    return {k: v for k, v in os.environ.items() if not k.upper().endswith(drop) and k.upper() != "OPENAI_BASE_URL"}


def _end_tree(proc: subprocess.Popen[bytes]) -> None:
    """The CLI may be an npm launcher whose node child does the work, and killing the launcher leaves that child running."""
    if sys.platform == "win32":
        # The system folder from Windows itself, never from the environment or PATH.
        folder = ctypes.create_unicode_buffer(260)
        ctypes.windll.kernel32.GetSystemDirectoryW(folder, len(folder))
        taskkill = os.path.join(folder.value, "taskkill.exe")
        with suppress(OSError, subprocess.SubprocessError):
            subprocess.run(
                [taskkill, "/PID", str(proc.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10,
                check=False,
                creationflags=NO_WINDOW,
            )
    else:
        with suppress(OSError):
            os.killpg(proc.pid, signal.SIGKILL)
    proc.kill()
    proc.wait()


def _run_cli(
    args: list[str],
    timeout: float,
    *,
    stdin_text: str = "",
    should_stop: Callable[[], bool] | None = None,
    cwd: str | None = None,
) -> tuple[str, str, int | None, str | None]:
    """(stdout, stderr, exit code, None | "timeout" | "stopped"). Files, not pipes: a pipe is read until
    every grandchild lets go of it, which can outlast the timeout."""
    with tempfile.TemporaryFile() as given, tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        given.write(stdin_text.encode("utf-8", errors="replace"))
        given.seek(0)
        deadline = time.monotonic() + timeout
        cut: str | None = None
        proc = subprocess.Popen(
            args,
            stdin=given,
            stdout=out,
            stderr=err,
            env=_child_env(),
            cwd=cwd,
            start_new_session=sys.platform != "win32",
            creationflags=NO_WINDOW,
        )
        try:
            while cut is None:
                try:
                    proc.wait(timeout=0.1)
                    break
                except subprocess.TimeoutExpired:
                    if should_stop is not None and should_stop():
                        cut = "stopped"
                    elif time.monotonic() >= deadline:
                        cut = "timeout"
        finally:
            if proc.poll() is None:
                _end_tree(proc)
        out.seek(0)
        err.seek(0)
        return (
            out.read().decode("utf-8", errors="replace"),
            err.read().decode("utf-8", errors="replace"),
            proc.returncode,
            cut,
        )


class LoginState(str, enum.Enum):
    SIGNED_IN = "SIGNED_IN"
    SIGNED_OUT = "SIGNED_OUT"
    NOT_CHATGPT = "NOT_CHATGPT"
    NOT_FOUND = "NOT_FOUND"
    CHECK_FAILED = "CHECK_FAILED"


LOGIN_REASON = {
    LoginState.SIGNED_IN: "signed in with ChatGPT",
    LoginState.SIGNED_OUT: "Codex is not signed in; sign in from Settings",
    LoginState.NOT_CHATGPT: "Codex is signed in without ChatGPT; sign in with ChatGPT",
    LoginState.NOT_FOUND: "codex CLI not found",
    LoginState.CHECK_FAILED: "login check failed",
}


class CodexCliProvider(ModelProvider):
    name = "codex_subscription"
    capabilities: ClassVar[set[str]] = {
        Capability.GENERAL.value,
        Capability.REASONING.value,
        Capability.CODING.value,
        Capability.KNOWLEDGE_EXTRACTION.value,
    }
    supports_images = True
    supports_stop = True
    base_url = "https://chatgpt.com/backend-api/codex"

    LOGIN_CHECK_TTL_S = 60.0
    NOT_FOUND_TTL_S = 5.0
    ROWS_CACHE_S = 600.0
    ROWS_RETRY_S = 60.0
    WINDOW_TIMEOUT_S = 3.0

    def __init__(
        self,
        *,
        model: str = "",
        command: str | None = None,
        timeout: float = 180.0,
        enabled: bool = True,
    ) -> None:
        self.model = model
        self._command = command
        self.timeout = timeout
        self._enabled = enabled
        self._login: tuple[float, LoginState] | None = None
        self._login_lock = threading.Lock()
        self._refreshing = threading.Lock()
        self._rows: tuple[float, list[dict] | None] | None = None
        self._login_proc: subprocess.Popen | None = None

    def enabled(self) -> bool:
        return self._enabled

    def resolve_command(self) -> str | None:
        for cand in (self._command, os.environ.get("SAI_CODEX_BIN")):
            if cand and (os.path.isfile(cand) or shutil.which(cand)):
                return shutil.which(cand) or cand
        return shutil.which("codex") or _desktop_app_codex()

    def _fresh_login(self) -> LoginState | None:
        cached = self._login
        if cached is None or self._login_proc is not None:
            return None
        ttl = self.NOT_FOUND_TTL_S if cached[1] is LoginState.NOT_FOUND else self.LOGIN_CHECK_TTL_S
        return cached[1] if time.monotonic() - cached[0] < ttl else None

    def login_state(self, *, refresh: bool = False) -> LoginState:
        """Usable only when Codex is signed in with ChatGPT. Asks the CLI when the last answer is old."""
        fresh = None if refresh else self._fresh_login()
        if fresh is not None:
            return fresh
        with self._login_lock:
            # A caller that waited here takes the answer the other one just got.
            fresh = None if refresh else self._fresh_login()
            return fresh if fresh is not None else self._check_login()

    def _check_login(self) -> LoginState:
        now = time.monotonic()
        login_proc = self._login_proc
        if login_proc is not None and login_proc.poll() is not None:
            self._login_proc = None
        cmd = self.resolve_command()
        if not cmd:
            state = LoginState.NOT_FOUND
        else:
            try:
                out, err, returncode, cut = _run_cli([cmd, "login", "status"], 20)
                if cut:
                    state = LoginState.CHECK_FAILED
                elif returncode == 0 and "chatgpt" in (out + err).lower():
                    state = LoginState.SIGNED_IN
                elif returncode == 0:
                    state = LoginState.NOT_CHATGPT
                else:
                    state = LoginState.SIGNED_OUT
            except Exception:
                state = LoginState.CHECK_FAILED
        self._login = (now, state)
        return state

    @property
    def login_in_progress(self) -> bool:
        return self._login_proc is not None and self._login_proc.poll() is None

    def start_login(self) -> str:
        """Start `codex login`: the CLI opens the browser and keeps the token, Sai never sees it."""
        if self.login_in_progress:
            return "running"
        cmd = self.resolve_command()
        if not cmd:
            return "not_found"
        self._login_proc = subprocess.Popen(
            [cmd, "login"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=_child_env(),
            creationflags=NO_WINDOW,
        )
        return "started"

    def logout(self) -> None:
        cmd = self.resolve_command()
        # A check that started before the logout must not write its old answer after it.
        with self._login_lock:
            if cmd:
                try:
                    subprocess.run(
                        [cmd, "logout"],
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=20,
                        env=_child_env(),
                        creationflags=NO_WINDOW,
                    )
                except (OSError, subprocess.SubprocessError):
                    pass
            self._login = None

    def list_models(self) -> list[str]:
        """The models the Codex app offers, in its order."""
        return [str(m["slug"]) for m in self._listed_rows()]

    def context_window(self, model: str) -> int | None:
        """Input tokens the model takes, as the Codex CLI reports it; None when unknown.
        "" (the CLI's own default) gets the smallest listed window: any model it picks takes that much."""
        from sai.models.model_catalog import CatalogError

        hit = self._rows
        if hit and time.monotonic() - hit[0] < (self.ROWS_CACHE_S if hit[1] is not None else self.ROWS_RETRY_S):
            rows = hit[1]
        else:
            try:
                rows = self._listed_rows(timeout=self.WINDOW_TIMEOUT_S)
            except CatalogError:
                rows = None
                self._rows = (time.monotonic(), None)
        if rows is None:
            return None
        sizes = [int(m["context_window"]) for m in rows
                 if isinstance(m.get("context_window"), int) and m["context_window"] > 0
                 and (not model or m["slug"] == model)]
        return min(sizes) if sizes else None

    def _listed_rows(self, timeout: float = 30) -> list[dict]:
        """`codex debug models` rows with visibility list. It reads the CLI's model list;
        it calls no model and spends no plan quota. Raises CatalogError."""
        from sai.models.model_catalog import CatalogError

        cmd = self.resolve_command()
        if not cmd:
            raise CatalogError("NOT_FOUND")
        try:
            # A file, not a pipe: after a timeout kill on Windows, a pipe is read until every
            # grandchild (an npm codex.cmd's node) lets go, which would outlast the timeout.
            with tempfile.TemporaryFile() as out:
                proc = subprocess.run(
                    [cmd, "debug", "models"],
                    stdin=subprocess.DEVNULL,
                    stdout=out,
                    stderr=subprocess.DEVNULL,
                    timeout=timeout,
                    env=_child_env(),
                    creationflags=NO_WINDOW,
                )
                out.seek(0)
                text = out.read().decode("utf-8", errors="replace")
            rows = json.loads(text).get("models") if proc.returncode == 0 else None
        except (OSError, subprocess.SubprocessError, ValueError, AttributeError):
            rows = None
        if not isinstance(rows, list):
            raise CatalogError("BAD_RESPONSE")
        listed = [m for m in rows if isinstance(m, dict) and m.get("slug") and m.get("visibility") == "list"]
        self._rows = (time.monotonic(), listed)
        return listed

    def configured(self) -> bool:
        """The last known login, False before the first check. A status read must not wait for the CLI, so
        an old answer is refreshed in the background. Routing asks signed_in()."""
        if self._fresh_login() is None and self._refreshing.acquire(blocking=False):

            def run() -> None:
                try:
                    self.login_state()
                finally:
                    self._refreshing.release()

            threading.Thread(target=run, name="sai-codex-login", daemon=True).start()
        cached = self._login
        return cached is not None and cached[1] is LoginState.SIGNED_IN

    def signed_in(self) -> bool:
        return self.login_state() is LoginState.SIGNED_IN

    def available(self) -> bool:
        return self._enabled and self.signed_in()

    def _error(self, code: E, message: str, model: str, started: float, **meta: Any) -> ModelResponse:
        return ModelResponse(
            text="", provider=self.name, model=model, status="error",
            error=redact(message)[:500], error_code=code.value,
            latency_ms=(time.perf_counter() - started) * 1000,
            metadata={"backend": "codex_cli_agent", **meta},
        )

    def build_command(self, cmd: str, workdir: str, model: str, images: Sequence[str] = ()) -> list[str]:
        args = [
            cmd, "exec", "--json", "--ephemeral", "--skip-git-repo-check",
            "--ignore-user-config", "--ignore-rules",
            "-s", "read-only", "-C", workdir,
            "-c", 'web_search="disabled"',
        ]
        for feature in _DISABLED_FEATURES:
            args += ["--disable", feature]
        if model:
            args += ["-m", model]
        # --image takes several values, so it goes before the flags that end its list, never next to "-".
        args[2:2] = [a for path in images for a in ("--image", path)]
        return args + ["-"]  # prompt on stdin: no length limit, never in the process list

    def generate(self, prompt: str, **kwargs: Any) -> ModelResponse:
        started = time.perf_counter()
        model = str(kwargs.get("model") or self.model or "")
        shown_model = model or "codex-default"
        cmd = self.resolve_command()
        state = self.login_state()
        if state is not LoginState.SIGNED_IN or not cmd:
            code = E.AUTH_FAILED if state is not LoginState.NOT_FOUND and cmd else E.NOT_CONFIGURED
            return self._error(code, LOGIN_REASON[state], shown_model, started)

        system = kwargs.get("system")
        # Codex has no system slot, so the instructions go first in the prompt.
        full_prompt = (
            f"<instructions>\n{system}\n</instructions>\n\n{prompt}" if system else prompt
        ) + "\n\nAnswer directly in text. Do not run commands, read files, or browse."
        timeout = float(kwargs.get("timeout") or self.timeout)

        workdir = tempfile.mkdtemp(prefix="sai-codex-")
        try:
            images = []
            for i, image in enumerate(kwargs.get("images") or []):
                path = os.path.join(workdir, f"image-{i}.{'png' if image.mime == 'image/png' else 'jpg'}")
                with open(path, "wb") as fh:
                    fh.write(image.data)
                images.append(path)
            try:
                out, err, returncode, cut = _run_cli(
                    self.build_command(cmd, workdir, model, images),
                    timeout,
                    stdin_text=full_prompt,
                    should_stop=kwargs.get("should_stop"),
                    cwd=workdir,
                )
            except OSError as exc:
                return self._error(E.NOT_CONFIGURED, f"cannot start codex: {exc}", shown_model, started)
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

        if cut == "timeout":
            return self._error(E.TIMEOUT, f"codex did not answer in {timeout:.0f}s", shown_model, started)
        if cut == "stopped":
            return ModelResponse(
                text="",
                provider=self.name,
                model=shown_model,
                status="ok",
                latency_ms=(time.perf_counter() - started) * 1000,
                metadata={"backend": "codex_cli_agent", "stopped": True},
            )
        return self.parse(out, err, returncode, shown_model, started)

    def parse(self, stdout: str, stderr: str, returncode: int | None, model: str, started: float) -> ModelResponse:
        """Turn the `codex exec --json` event stream into one ModelResponse."""
        answer = ""
        usage: dict[str, Any] | None = None
        failure = ""
        tools: list[str] = []
        thread_id = None
        for line in stdout.splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            kind = ev.get("type")
            if kind == "thread.started":
                thread_id = ev.get("thread_id")
            elif kind == "item.completed":
                item = ev.get("item") or {}
                if item.get("type") == "agent_message":
                    answer = str(item.get("text") or "")  # the last message is the answer
                elif item.get("type") in _TOOL_ITEMS:
                    tools.append(str(item.get("type")))
            elif kind == "turn.completed":
                u = ev.get("usage") or {}
                usage = {
                    "input_tokens": int(u.get("input_tokens") or 0),
                    "output_tokens": int(u.get("output_tokens") or 0),
                    "cache_read_input_tokens": int(u.get("cached_input_tokens") or 0),
                    "reasoning_output_tokens": int(u.get("reasoning_output_tokens") or 0),
                }
            elif kind in ("turn.failed", "error"):
                e = ev.get("error") if isinstance(ev.get("error"), dict) else ev
                failure = str(e.get("message") or ev.get("message") or kind)

        meta: dict[str, Any] = {"backend": "codex_cli_agent", "thread_id": thread_id}
        if tools:
            meta["tool_items"] = tools
        if failure or (returncode not in (0, None) and not answer):
            message = failure or stderr.strip()[-400:] or f"codex exited {returncode}"
            calm = "" if failure else _without_retirement_warnings(stderr)[-400:]
            return self._error(_classify(message, calm), message, model, started, **meta)
        if not answer:
            return self._error(E.EMPTY_ANSWER, "codex returned no answer", model, started, **meta)
        return ModelResponse(
            text=answer, provider=self.name, model=model, status="ok",
            latency_ms=(time.perf_counter() - started) * 1000, usage=usage,
            finish_reason="completed", metadata=meta,
        )
