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

import enum
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from collections.abc import Sequence
from typing import Any, Optional

from sai.models.base import ModelProvider
from sai.models.errors import RETIRED, classify
from sai.models.schema import Capability, ModelResponse, ProviderErrorCode
from sai.models.secrets import redact

E = ProviderErrorCode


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
            capture_output=True, text=True, timeout=20,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    for loc in reversed([ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]):
        exe = os.path.join(loc, "app", "resources", "codex.exe")
        if os.path.isfile(exe):
            return exe
    return None


# Feature switches that would let the agent act instead of answer.
_DISABLED_FEATURES = (
    "shell_tool", "apps", "plugins", "multi_agent", "image_generation",
    "browser_use", "computer_use", "hooks",
)

# Item types that mean the agent used a tool. With the flags above none should
# appear; if one does, the answer is still returned but the call says so.
_TOOL_ITEMS = {"command_execution", "file_change", "mcp_tool_call", "web_search"}

# Checked before the generic classifier: Codex words its own failures. Whole words only, and a
# status code only after "status", "http", "code" or "error": a request id, a token count or a
# file name such as login.py must not read as a refusal. "log in" after an article or before a
# path is a log file ("the log in /tmp").
_STATUS = r"(?<![a-z0-9])(?:status|http|code|error)\W{0,3}"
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


# A warning that a model will retire rides along with the real error: it must not make the model look
# retired. Other warnings (quota, sign-in, billing) still count.
_RETIREMENT_WARNING = re.compile(
    r"^(?=.*\bwarn(?:ing)?\b)(?=.*\b(?:deprecat\w*|" + RETIRED + r")).*$\n?", re.IGNORECASE | re.MULTILINE
)


def _without_retirement_warnings(text: str) -> str:
    return _RETIREMENT_WARNING.sub("", text).strip()


def _classify(message: str, calm: str = "") -> E:
    """calm: the longer stderr message was cut from, retirement warnings removed ("" = use message)."""
    text = message.lower()
    for pattern, code in _CODEX_RULES:
        if pattern.search(text):
            return code
    return classify(0, "", _without_retirement_warnings(calm or message) or message)


def _child_env() -> dict[str, str]:
    """Sai's environment minus every key: Codex must not find an API key and
    bill it, and Sai's provider keys are none of its business."""
    drop = ("_API_KEY", "_TOKEN", "_SECRET")
    return {k: v for k, v in os.environ.items() if not k.upper().endswith(drop) and k.upper() != "OPENAI_BASE_URL"}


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
    capabilities = {
        Capability.GENERAL.value,
        Capability.REASONING.value,
        Capability.CODING.value,
        Capability.KNOWLEDGE_EXTRACTION.value,
    }
    supports_images = True
    # The CLI opens the connection itself; this names the host for egress disclosure, Sai never calls it.
    base_url = "https://chatgpt.com/backend-api/codex"

    LOGIN_CHECK_TTL_S = 60.0
    # Short, so a recheck seconds after installing Codex sees it, while batch calls skip the PATH scan.
    NOT_FOUND_TTL_S = 5.0
    ROWS_CACHE_S = 600.0
    ROWS_RETRY_S = 60.0
    WINDOW_TIMEOUT_S = 3.0

    def __init__(
        self,
        *,
        model: str = "",
        command: Optional[str] = None,
        timeout: float = 180.0,
        enabled: bool = True,
    ) -> None:
        self.model = model
        self._command = command
        self.timeout = timeout
        self._enabled = enabled
        self._login: Optional[tuple[float, LoginState]] = None
        self._rows: Optional[tuple[float, Optional[list[dict]]]] = None
        self._login_proc: Optional[subprocess.Popen] = None

    def enabled(self) -> bool:
        return self._enabled

    def resolve_command(self) -> Optional[str]:
        for cand in (self._command, os.environ.get("SAI_CODEX_BIN")):
            if cand and (os.path.isfile(cand) or shutil.which(cand)):
                return shutil.which(cand) or cand
        return shutil.which("codex") or _desktop_app_codex()

    def login_state(self, *, refresh: bool = False) -> LoginState:
        """Usable only when Codex is signed in with ChatGPT."""
        now = time.monotonic()
        login_proc = self._login_proc
        cached = self._login
        if (
            not refresh
            and login_proc is None
            and cached
            and now - cached[0]
            < (self.NOT_FOUND_TTL_S if cached[1] is LoginState.NOT_FOUND else self.LOGIN_CHECK_TTL_S)
        ):
            return cached[1]
        if login_proc is not None and login_proc.poll() is not None:
            self._login_proc = None
        cmd = self.resolve_command()
        if not cmd:
            state = LoginState.NOT_FOUND
        else:
            try:
                proc = subprocess.run(
                    [cmd, "login", "status"], capture_output=True, text=True,
                    encoding="utf-8", errors="replace", timeout=20, env=_child_env(),
                )
                out = (proc.stdout + proc.stderr).strip()
                if proc.returncode == 0 and "chatgpt" in out.lower():
                    state = LoginState.SIGNED_IN
                elif proc.returncode == 0:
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
            [cmd, "login"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, env=_child_env(),
        )
        return "started"

    def logout(self) -> None:
        cmd = self.resolve_command()
        if cmd:
            try:
                subprocess.run(
                    [cmd, "logout"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL, timeout=20, env=_child_env(),
                )
            except (OSError, subprocess.SubprocessError):
                pass
        self._login = None

    def list_models(self) -> list[str]:
        """The models the Codex app offers, in its order."""
        return [str(m["slug"]) for m in self._listed_rows()]

    def context_window(self, model: str) -> Optional[int]:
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
                    [cmd, "debug", "models"], stdin=subprocess.DEVNULL, stdout=out,
                    stderr=subprocess.DEVNULL, timeout=timeout, env=_child_env(),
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
        return self.login_state() is LoginState.SIGNED_IN

    def available(self) -> bool:
        return self._enabled and self.configured()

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
        # Codex has no system slot of its own; the instructions travel first.
        full_prompt = (
            f"<instructions>\n{system}\n</instructions>\n\n{prompt}" if system else prompt
        ) + "\n\nAnswer directly in text. Do not run commands, read files, or browse."
        timeout = float(kwargs.get("timeout") or self.timeout)
        cancel: Optional[threading.Event] = kwargs.get("cancel_event")

        workdir = tempfile.mkdtemp(prefix="sai-codex-")
        try:
            images = []
            for i, image in enumerate(kwargs.get("images") or []):
                path = os.path.join(workdir, f"image-{i}.{'png' if image.mime == 'image/png' else 'jpg'}")
                with open(path, "wb") as fh:
                    fh.write(image.data)
                images.append(path)
            try:
                proc = subprocess.Popen(
                    self.build_command(cmd, workdir, model, images),
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    env=_child_env(),
                    cwd=workdir,
                )
            except OSError as exc:
                return self._error(E.NOT_CONFIGURED, f"cannot start codex: {exc}", shown_model, started)
            out, err, stopped = self._wait(proc, full_prompt, timeout, cancel)
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

        if stopped == "timeout":
            return self._error(E.TIMEOUT, f"codex did not answer in {timeout:.0f}s", shown_model, started)
        if stopped == "cancelled":
            return self._error(E.UNKNOWN, "cancelled", shown_model, started, cancelled=True)
        return self.parse(out, err, proc.returncode, shown_model, started)

    @staticmethod
    def _wait(proc: subprocess.Popen, stdin_text: str, timeout: float,
              cancel: Optional[threading.Event]) -> tuple[str, str, Optional[str]]:
        deadline = time.monotonic() + timeout
        pending: Optional[str] = stdin_text
        while True:
            try:
                out, err = proc.communicate(pending, timeout=0.5)
                return out or "", err or "", None
            except subprocess.TimeoutExpired:
                pending = None  # input is sent once; retries only collect output
                stopped = "cancelled" if cancel is not None and cancel.is_set() else (
                    "timeout" if time.monotonic() >= deadline else None)
                if stopped:
                    proc.kill()
                    out, err = proc.communicate()
                    return out or "", err or "", stopped

    def parse(self, stdout: str, stderr: str, returncode: Optional[int], model: str,
              started: float) -> ModelResponse:
        """Turn the `codex exec --json` event stream into one ModelResponse."""
        answer = ""
        usage: Optional[dict[str, Any]] = None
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
            # Warning lines go before the cut: a cut inside one would leave its words unmarked.
            calm = "" if failure else _without_retirement_warnings(stderr)[-400:]
            return self._error(_classify(message, calm), message, model, started, **meta)
        if not answer:
            return self._error(E.MALFORMED, "codex returned no answer", model, started, **meta)
        return ModelResponse(
            text=answer, provider=self.name, model=model, status="ok",
            latency_ms=(time.perf_counter() - started) * 1000, usage=usage,
            finish_reason="completed", metadata=meta,
        )
