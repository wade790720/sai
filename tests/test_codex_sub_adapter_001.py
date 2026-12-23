from __future__ import annotations

import json
import os
import sys
import textwrap
import time

import pytest

from sai.models.providers import codex_cli
from sai.models.providers.codex_cli import CodexCliProvider, LoginState
from sai.models.routing import ModelRouter
from sai.models.schema import ImageInput, ModelRequest, ModelResponse

FAKE = textwrap.dedent(
    r"""
    import json, os, sys, time
    mode = sys.argv[1]
    prompt = sys.stdin.read()
    def ev(**k): print(json.dumps(k), flush=True)
    ev(type="thread.started", thread_id="t-1")
    ev(type="turn.started")
    if mode == "ok":
        ev(type="item.completed", item={"id": "i0", "type": "reasoning", "text": "thinking"})
        ev(type="item.completed", item={"id": "i1", "type": "agent_message", "text": "答：" + prompt.splitlines()[-3]})
        ev(type="turn.completed", usage={"input_tokens": 120, "cached_input_tokens": 100, "output_tokens": 7, "reasoning_output_tokens": 2})
    elif mode == "usage_limit":
        ev(type="turn.failed", error={"message": "You've hit your usage limit. Try again later."})
    elif mode == "rate_limit":
        ev(type="error", message="stream error: 429 Too Many Requests")
    elif mode == "logged_out":
        ev(type="error", message="401 Unauthorized: please sign in again (refresh token expired)")
    elif mode == "tool":
        ev(type="item.completed", item={"id": "i1", "type": "command_execution", "command": "dir"})
        ev(type="item.completed", item={"id": "i2", "type": "agent_message", "text": "done"})
        ev(type="turn.completed", usage={"input_tokens": 1, "output_tokens": 1})
    elif mode == "env":
        leaked = [k for k in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "CODEX_API_KEY") if k in os.environ]
        ev(type="item.completed", item={"id": "i1", "type": "agent_message", "text": "leaked=" + ",".join(leaked)})
        ev(type="turn.completed", usage={"input_tokens": 1, "output_tokens": 1})
    elif mode == "empty":
        ev(type="turn.completed", usage={"input_tokens": 1, "output_tokens": 0})
    elif mode == "slow":
        time.sleep(30)
    elif mode == "image":
        seen = [(os.path.basename(p), open(p, "rb").read()[:4].hex()) for p in sys.argv[2:]]
        ev(type="item.completed", item={"id": "i1", "type": "agent_message", "text": json.dumps(seen)})
        ev(type="turn.completed", usage={"input_tokens": 1, "output_tokens": 1})
    """
)


class FakeCodex(CodexCliProvider):
    def __init__(self, tmp_path, mode, *, login=LoginState.SIGNED_IN, **kw):
        super().__init__(**kw)
        self.script = tmp_path / "fake_codex.py"
        self.script.write_text(FAKE, encoding="utf-8")
        self.mode, self._fake_login, self.started = mode, login, 0

    def resolve_command(self):
        return "codex"

    def login_state(self, *, refresh=False):
        return self._fake_login

    def build_command(self, cmd, workdir, model, images=()):
        self.started += 1
        self.images = list(images)
        return [sys.executable, str(self.script), self.mode, *images]


def test_answer_usage_and_backend_label(tmp_path):
    r = FakeCodex(tmp_path, "ok").generate("台灣的首都？", system="用繁體中文")
    assert r.status == "ok" and r.text.startswith("答：")
    assert r.provider == "codex_subscription" and r.model == "codex-default"
    assert r.usage == {"input_tokens": 120, "output_tokens": 7, "cache_read_input_tokens": 100,
                       "reasoning_output_tokens": 2}
    assert r.metadata["backend"] == "codex_cli_agent" and r.metadata["thread_id"] == "t-1"
    assert "tool_items" not in r.metadata


@pytest.mark.parametrize(
    "mode, code",
    [
        ("usage_limit", "QUOTA_EXHAUSTED"),
        ("rate_limit", "RATE_LIMITED"),
        ("logged_out", "AUTH_FAILED"),
        ("empty", "EMPTY_ANSWER"),
    ],
)
def test_failures_have_their_own_code(tmp_path, mode, code):
    r = FakeCodex(tmp_path, mode).generate("x")
    assert r.status == "error" and r.error_code == code and r.text == ""


def test_timeout_kills_the_process(tmp_path):
    t0 = time.monotonic()
    r = FakeCodex(tmp_path, "slow").generate("x", timeout=1)
    assert r.error_code == "TIMEOUT" and time.monotonic() - t0 < 10


def _npm_style_codex(tmp_path, monkeypatch):
    """A launcher script whose child does the work, as an npm codex.cmd does. The child writes a beat every 50 ms."""
    beat, child = tmp_path / "beat", tmp_path / "child.py"
    child.write_text(
        "import sys, time\n"
        "if sys.argv[1:2] == ['login']: print('Logged in using ChatGPT'); sys.exit(0)\n"
        "for _ in range(400):\n"
        f"    open({str(beat)!r}, 'a').write('.')\n"
        "    time.sleep(0.05)\n",
        encoding="utf-8",
    )
    if os.name == "nt":
        exe = tmp_path / "codex.cmd"
        exe.write_text(f'@"{sys.executable}" "{child}" %*\r\n', encoding="utf-8")
    else:
        exe = tmp_path / "codex"
        exe.write_text(f'#!/bin/sh\n"{sys.executable}" "{child}" "$@"\ntrue\n', encoding="utf-8")
        exe.chmod(0o755)
    monkeypatch.setenv("SAI_CODEX_BIN", str(exe))
    return beat


def _has_ended(beat) -> bool:
    size = beat.stat().st_size
    time.sleep(0.5)
    return beat.stat().st_size == size


def test_a_timeout_holds_and_ends_the_launchers_child(tmp_path, monkeypatch):
    beat = _npm_style_codex(tmp_path, monkeypatch)
    p = CodexCliProvider()
    assert p.login_state() is LoginState.SIGNED_IN
    t0 = time.monotonic()
    r = p.generate("x", timeout=3)
    assert r.error_code == "TIMEOUT" and time.monotonic() - t0 < 12
    assert _has_ended(beat)


def test_stop_ends_a_routed_call_without_blaming_the_route(tmp_path, monkeypatch):
    beat = _npm_style_codex(tmp_path, monkeypatch)
    router = _router(monkeypatch, "1")
    other = Adapter("anthropic")
    router.providers["anthropic"] = other
    t0 = time.monotonic()
    r = router.generate_request(ModelRequest(prompt="x"), on_chunk=lambda _t: None, should_stop=beat.exists)
    assert r.status == "ok" and r.text == "" and r.metadata["stopped"] is True and time.monotonic() - t0 < 15
    assert _has_ended(beat)
    assert r.provider == "codex_subscription" and other.calls == 0
    assert router.health.get("codex_subscription", "") is None and router.last_success is None


def test_signed_out_codex_is_not_started(tmp_path):
    p = FakeCodex(tmp_path, "ok", login=LoginState.SIGNED_OUT)
    r = p.generate("x")
    assert r.error_code == "AUTH_FAILED" and p.started == 0
    assert not p.available()


def test_api_key_login_is_refused(monkeypatch):
    """A Codex signed in with an API key would bill the API: never use it here."""

    def says(text, code=0):
        monkeypatch.setattr(codex_cli, "_run_cli", lambda *a, **k: (text, "", code, None))

    p = CodexCliProvider(command=sys.executable)
    says("Logged in using an API key - sk-***")
    assert p.login_state(refresh=True) is LoginState.NOT_CHATGPT and not p.configured()
    says("Not logged in", 1)
    assert p.login_state(refresh=True) is LoginState.SIGNED_OUT
    says("Logged in using ChatGPT")
    assert p.login_state(refresh=True) is LoginState.SIGNED_IN


def test_sai_keys_never_reach_codex(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-real")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-not-real")
    r = FakeCodex(tmp_path, "env").generate("x")
    assert r.text == "leaked="


def test_tool_use_is_reported(tmp_path):
    r = FakeCodex(tmp_path, "tool").generate("x")
    assert r.status == "ok" and r.metadata["tool_items"] == ["command_execution"]


def test_command_is_least_privilege():
    args = CodexCliProvider().build_command("codex", "/tmp/empty", "gpt-x")
    joined = " ".join(args)
    for flag in ("exec --json --ephemeral", "--ignore-user-config", "-s read-only", "-C /tmp/empty",
                 'web_search="disabled"', "--disable shell_tool", "--disable plugins", "-m gpt-x"):
        assert flag in joined
    assert args[-1] == "-"
    assert "danger" not in joined and "workspace-write" not in joined


def test_images_reach_codex_as_files_and_are_removed(tmp_path):
    fake = FakeCodex(tmp_path, "image")
    png, jpg = ImageInput("image/png", b"\x89PNGrest", 2, 2), ImageInput("image/jpeg", b"\xff\xd8\xff\xe0rest", 2, 2)
    r = fake.generate_request(ModelRequest(prompt="read it", images=[png, jpg]))
    assert r.status == "ok"
    assert json.loads(r.text) == [["image-0.png", "89504e47"], ["image-1.jpg", "ffd8ffe0"]]
    assert fake.images and not any(os.path.exists(p) for p in fake.images)


def test_image_flags_precede_the_stdin_prompt():
    # --image takes several values: placed last it would swallow "-" as an image.
    args = CodexCliProvider().build_command("codex", "/tmp/empty", "", ["/tmp/empty/a.png", "/tmp/empty/b.jpg"])
    assert args[:6] == ["codex", "exec", "--image", "/tmp/empty/a.png", "--image", "/tmp/empty/b.jpg"]
    assert args[6].startswith("--") and args[-1] == "-"


NAMES = ("anthropic", "openai", "local_openai_compatible", "mock")


class Adapter:
    def __init__(self, name, code=None):
        self.name, self.model, self.code, self.calls = name, f"{name}-m", code, 0

    def available(self):
        return True

    def generate_request(self, request, **kwargs):
        self.calls += 1
        return ModelResponse(text="" if self.code else f"from {self.name}", provider=self.name, model=self.model,
                             status="error" if self.code else "ok", error=self.code, error_code=self.code)


def _router(monkeypatch, flag):
    if flag is None:
        monkeypatch.delenv("SAI_CODEX_SUBSCRIPTION", raising=False)
    else:
        monkeypatch.setenv("SAI_CODEX_SUBSCRIPTION", flag)
    names = NAMES + ("codex_subscription",)
    cfg = {"providers": {n: {"enabled": False} for n in NAMES},
           "privacy_preference": {"balanced": {"allow": list(names)},
                                  "local_only": {"allow": ["local_openai_compatible", "mock"]}}}
    r = ModelRouter(config=cfg)
    r.health.record_success("local_openai_compatible", "seen", 1.0)
    return r


def _chain(router, privacy="balanced"):
    return router._fallback_chain(provider=None, privacy_requirement=privacy)


def test_flag_zero_leaves_the_gateway_as_it_was(monkeypatch):
    router = _router(monkeypatch, "0")
    assert "codex_subscription" not in router.providers
    assert "codex_subscription" not in _chain(router)


def test_unset_flag_registers_it_off_and_outside_the_chain(monkeypatch):
    router = _router(monkeypatch, None)
    assert isinstance(router.providers["codex_subscription"], CodexCliProvider)
    assert router.route_disabled("codex_subscription") and not router.route_forced("codex_subscription")
    assert "codex_subscription" not in _chain(router)


def test_unset_flag_follows_the_settings_switch(monkeypatch):
    router = _router(monkeypatch, None)
    router.settings.update("codex_subscription", enabled=True)
    assert not router.route_disabled("codex_subscription")
    assert _chain(router)[0] == "codex_subscription"
    router.settings.update("codex_subscription", enabled=False)
    assert "codex_subscription" not in _chain(router)


def test_flag_on_leads_the_chain_but_not_local_only(monkeypatch):
    router = _router(monkeypatch, "1")
    assert isinstance(router.providers["codex_subscription"], CodexCliProvider)
    chain = router._fallback_chain(provider=None, privacy_requirement="balanced")
    assert chain[0] == "codex_subscription" and router.route_forced("codex_subscription")
    local = router._fallback_chain(provider=None, privacy_requirement="local_only")
    assert "codex_subscription" not in local


def test_codex_answers_first_and_its_failure_is_visible_on_fallback(monkeypatch):
    router = _router(monkeypatch, "1")
    codex = Adapter("codex_subscription")
    router.providers = {n: Adapter(n) for n in NAMES} | {"codex_subscription": codex}
    r = router.generate_request(ModelRequest(prompt="x"))
    assert r.provider == "codex_subscription" and r.text == "from codex_subscription"

    codex.code = "QUOTA_EXHAUSTED"
    r = router.generate_request(ModelRequest(prompt="y"))
    assert r.provider != "codex_subscription"
    assert "codex_subscription" in r.metadata["attempted_providers"]
    hop = next(h for h in r.metadata["attempts"] if h["provider"] == "codex_subscription")
    assert hop["error_code"] == "QUOTA_EXHAUSTED"
    assert r.metadata["degraded"] is True and r.metadata["failed_provider"] == "codex_subscription"

    others = [p for n, p in router.providers.items() if n != "codex_subscription"]
    before = sum(p.calls for p in others)
    r = router.generate_request(ModelRequest(prompt="z"), provider="codex_subscription", allow_fallback=False)
    assert r.status == "error" and sum(p.calls for p in others) == before


def test_shipped_vision_routes_lead_with_the_subscription_and_name_its_host(monkeypatch):
    from sai.paths import load_models_config

    monkeypatch.setenv("SAI_CODEX_SUBSCRIPTION", "1")
    monkeypatch.setattr(CodexCliProvider, "login_state", lambda self, refresh=False: LoginState.SIGNED_IN)
    cfg = load_models_config()
    routes = ModelRouter(config=cfg).vision_routes()
    assert [(r["provider"], r["model"]) for r in routes[:2]] == [
        ("codex_subscription", ""),
        ("groq", "qwen/qwen3.8-27b"),
    ]
    assert routes[0]["eligible"] and routes[0]["egress_host"] == "chatgpt.com"


@pytest.mark.parametrize(
    "message, code",
    [
        ("You've hit your usage limit. Try again later.", "QUOTA_EXHAUSTED"),
        ("UsageLimitExceeded", "QUOTA_EXHAUSTED"),
        ("stream error: 429 Too Many Requests", "RATE_LIMITED"),
        ("unexpected status 429", "RATE_LIMITED"),
        ("rate limit reached", "RATE_LIMITED"),
        ("401 Unauthorized: please sign in again (refresh token expired)", "AUTH_FAILED"),
        ("unexpected status 401", "AUTH_FAILED"),
        ("HTTP 401 from chatgpt.com", "AUTH_FAILED"),
        ("Not logged in. Run codex login", "AUTH_FAILED"),
        ("please log in", "AUTH_FAILED"),
        ("sign in again", "AUTH_FAILED"),
        ("Please login again", "AUTH_FAILED"),
        ("login required", "AUTH_FAILED"),
        ("session expired, re-login", "AUTH_FAILED"),
        ("Login expired", "AUTH_FAILED"),
        ("stream disconnected, request id req_7f401c2e", "PROVIDER_ERROR"),
        ("stream disconnected, request id 9-401-ab", "PROVIDER_ERROR"),
        ("context window exceeded: 140123 tokens", "PROVIDER_ERROR"),
        ("could not read the file login.py", "PROVIDER_ERROR"),
        ("stream disconnected after 14290 bytes", "PROVIDER_ERROR"),
        ("the catalog in the design index broke", "PROVIDER_ERROR"),
        ("see the log in /tmp/codex.log", "PROVIDER_ERROR"),
        ("wrote a log in C:\\Temp\\codex", "PROVIDER_ERROR"),
        ("could not generate limit report", "PROVIDER_ERROR"),
        ("request failed: status_code=401", "AUTH_FAILED"),
        ("request failed: status_code=429", "RATE_LIMITED"),
        ("error_code: 401", "AUTH_FAILED"),
        ("you are being rate-limited", "RATE_LIMITED"),
        ("Log in to continue", "AUTH_FAILED"),
    ],
)
def test_codex_messages_are_classified_by_whole_words(message, code):
    from sai.models.providers.codex_cli import _classify

    assert _classify(message).value == code


@pytest.mark.parametrize(
    "message",
    [
        "unexpected status 503 Service Unavailable: upstream rate limit",
        "exceeded retry limit, last status: 500 Internal Server Error: Resource has been exhausted",
        "unexpected status 502 Bad Gateway: usage limit service unreachable",
        "stream error: 503 too many requests",
    ],
)
def test_a_codex_failure_that_states_a_5xx_is_not_a_refusal(message):
    failed = CodexCliProvider().parse(
        json.dumps({"type": "turn.failed", "error": {"message": message}}), "", 1, "m", 0.0
    )
    assert failed.error_code == "PROVIDER_ERROR", "the request may have been served, so no other model gets it"
