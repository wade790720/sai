from __future__ import annotations

import json
import os
import stat
import sys
import textwrap
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from sai.models.provider_keys import control_view
from sai.models.providers import codex_cli
from sai.models.providers.codex_cli import CodexCliProvider, LoginState
from sai.models.routing import ModelRouter

FAKE = textwrap.dedent(
    r'''
    import os, sys, time
    state = os.environ["FAKE_CODEX_DIR"]
    signed = os.path.join(state, "signed")
    release = os.path.join(state, "release")
    with open(os.path.join(state, "calls.log"), "a") as f:
        f.write(" ".join(sys.argv[1:]) + "\n")
    args = sys.argv[1:]
    if args == ["login", "status"]:
        if os.path.exists(signed):
            print("Logged in using ChatGPT")
            sys.exit(0)
        print("Not logged in")
        sys.exit(1)
    if args == ["login"]:
        for _ in range(200):
            if os.path.exists(release):
                break
            time.sleep(0.05)
        open(signed, "w").close()
    elif args == ["logout"]:
        if os.path.exists(signed):
            os.remove(signed)
    '''
)


@pytest.fixture()
def fake_cli(tmp_path, monkeypatch):
    state = tmp_path / "state"
    state.mkdir()
    script = tmp_path / "fake_codex.py"
    script.write_text(FAKE, encoding="utf-8")
    if os.name == "nt":
        exe = tmp_path / "fake_codex.cmd"
        exe.write_text(f'@"{sys.executable}" "{script}" %*\r\n', encoding="utf-8")
    else:
        exe = tmp_path / "fake_codex"
        exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n', encoding="utf-8")
        exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("FAKE_CODEX_DIR", str(state))
    monkeypatch.setenv("SAI_CODEX_BIN", str(exe))
    return state


def calls(state) -> list[str]:
    log = state / "calls.log"
    return log.read_text().splitlines() if log.exists() else []


def wait_until(predicate, seconds=10.0) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.05)
    return False


def make_router(monkeypatch, flag=None):
    if flag is None:
        monkeypatch.delenv("SAI_CODEX_SUBSCRIPTION", raising=False)
    else:
        monkeypatch.setenv("SAI_CODEX_SUBSCRIPTION", flag)
    return ModelRouter(config={"providers": {}, "routing_rules": {"default": ["mock"]}})




def test_login_runs_once_and_the_result_shows_at_once(fake_cli):
    p = CodexCliProvider()
    assert p.login_state() is LoginState.SIGNED_OUT
    assert p.start_login() == "started"
    assert p.login_in_progress
    assert p.start_login() == "running"
    assert wait_until(lambda: "login" in calls(fake_cli))
    assert calls(fake_cli).count("login") == 1

    (fake_cli / "release").write_text("")
    assert wait_until(lambda: not p.login_in_progress)
    assert p.login_state() is LoginState.SIGNED_IN
    assert p._login_proc is None


def _slow_cli(monkeypatch):
    """`codex login status` that answers only when the test lets it."""
    go, asked = threading.Event(), []

    def run(args, timeout, **_kw):
        asked.append(args[1:])
        assert go.wait(20)
        return "Logged in using ChatGPT", "", 0, None

    monkeypatch.setattr(codex_cli, "_run_cli", run)
    monkeypatch.setattr(CodexCliProvider, "resolve_command", lambda self: "codex")
    return go, asked


def test_configured_answers_at_once_and_learns_the_login_in_the_background(monkeypatch):
    go, asked = _slow_cli(monkeypatch)
    p = CodexCliProvider()
    assert [p.configured() for _ in range(3)] == [False] * 3
    assert wait_until(lambda: asked) and len(asked) == 1
    go.set()
    assert wait_until(p.configured)

    go.clear()
    checked_at, state = p._login
    p._login = (checked_at - p.LOGIN_CHECK_TTL_S - 1, state)
    assert p.configured(), "an old answer is served while the new check runs"
    go.set()
    assert wait_until(lambda: len(asked) == 2 and not p._refreshing.locked())


def test_routing_waits_for_the_first_login_check(monkeypatch):
    go, asked = _slow_cli(monkeypatch)
    router = make_router(monkeypatch, "1")
    codex = router.providers["codex_subscription"]
    assert not codex.configured()
    threading.Timer(0.3, go.set).start()
    assert router.predicted_answer_route()["provider"] == "codex_subscription"
    assert len(asked) == 1, "routing takes the answer of the check that is already running"


def test_start_login_without_cli_says_not_found(monkeypatch):
    monkeypatch.setattr(CodexCliProvider, "resolve_command", lambda self: None)
    p = CodexCliProvider()
    assert p.start_login() == "not_found"
    assert p.login_state() is LoginState.NOT_FOUND and not p.configured()


def test_codex_installed_after_a_not_found_check_shows_within_seconds(fake_cli, monkeypatch):
    installed = os.environ["SAI_CODEX_BIN"]
    clock = [1000.0]
    monkeypatch.setattr(codex_cli.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(CodexCliProvider, "resolve_command", lambda self: None)
    p = CodexCliProvider()
    assert p.login_state() is LoginState.NOT_FOUND
    monkeypatch.setattr(CodexCliProvider, "resolve_command", lambda self: installed)
    clock[0] += 4
    assert p.login_state() is LoginState.NOT_FOUND
    clock[0] += 2
    assert p.login_state() is LoginState.SIGNED_OUT


def test_a_desktop_app_installed_while_sai_runs_is_found_by_a_recheck(tmp_path, monkeypatch):
    # Only str and os.path inside the os.name patch: on Linux a Path built under os.name == "nt" raises.
    folder, exe = str(tmp_path), str(tmp_path / "app" / "resources" / "codex.exe")
    asked = []
    clock = [1000.0]

    def get_appx_package(*_a, **_k):
        asked.append(1)
        return SimpleNamespace(stdout=folder if os.path.isfile(exe) else "")

    monkeypatch.setattr(codex_cli, "_desktop_seen", None)
    monkeypatch.setattr(codex_cli.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(codex_cli.shutil, "which", lambda *_a, **_k: None)
    monkeypatch.delenv("SAI_CODEX_BIN", raising=False)
    p = CodexCliProvider()
    with monkeypatch.context() as m:
        m.setattr(codex_cli.os, "name", "nt")
        m.setattr(codex_cli.subprocess, "run", get_appx_package)
        assert [p.resolve_command() for _ in range(3)] == [None, None, None]
        assert len(asked) == 1, "a request inside the not-found window does not start powershell"
        os.makedirs(os.path.dirname(exe))
        open(exe, "wb").close()
        clock[0] += codex_cli.CodexCliProvider.NOT_FOUND_TTL_S + 1
        assert p.resolve_command() == exe
        clock[0] += 3600
        assert [p.resolve_command() for _ in range(3)] == [exe] * 3
        assert len(asked) == 2, "a found desktop app is remembered"


def test_logout_calls_the_cli_and_drops_the_cache(fake_cli):
    (fake_cli / "signed").write_text("")
    p = CodexCliProvider()
    assert p.login_state() is LoginState.SIGNED_IN
    p.logout()
    assert "logout" in calls(fake_cli)
    assert p.login_state() is LoginState.SIGNED_OUT




def test_card_shape_and_no_secrets(fake_cli, monkeypatch):
    view = control_view(make_router(monkeypatch))
    card = view["providers"][0]
    assert card["id"] == "codex_subscription"
    assert (card["kind"], card["label"], card["credential"]) == ("subscription", "ChatGPT 訂閱（Codex）", None)
    assert card["login"] == {"state": "SIGNED_OUT", "in_progress": False}
    assert card["enabled"] is False and card["enabled_forced_by"] is None
    assert card["configured"] is False and card["health"] == "NOT_CONFIGURED"
    assert all(c["login"] is None and c["enabled_forced_by"] is None for c in view["providers"][1:])
    text = json.dumps(view)
    assert "auth.json" not in text and str(fake_cli) not in text


def test_forced_card_and_signed_in_health(fake_cli, monkeypatch):
    (fake_cli / "signed").write_text("")
    card = control_view(make_router(monkeypatch, "1"))["providers"][0]
    assert card["enabled"] is True and card["enabled_forced_by"] == "SAI_CODEX_SUBSCRIPTION"
    assert card["login"]["state"] == "SIGNED_IN" and card["configured"] is True


def test_no_card_when_the_flag_is_zero(monkeypatch):
    ids = [c["id"] for c in control_view(make_router(monkeypatch, "0"))["providers"]]
    assert "codex_subscription" not in ids




def _post(url: str, body: dict | None = None) -> tuple[int, dict]:
    req = urllib.request.Request(
        url, data=json.dumps(body).encode() if body is not None else b"",
        headers={"Content-Type": "application/json", "Origin": "http://localhost:5173"}, method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"{}")


@pytest.fixture()
def serve(monkeypatch):
    from sai.runtime import server as server_module
    from sai.runtime.core import SaiCore

    started = []

    def start(router):
        core = SaiCore(router=router, prefer_mock=False, development_mode=True, growth_enabled=False)
        monkeypatch.setattr(server_module, "_CORE", core)
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server_module.SaiRuntimeHandler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        started.append(httpd)
        return f"http://127.0.0.1:{httpd.server_address[1]}"

    yield start
    for httpd in started:
        httpd.shutdown()


def test_login_and_logout_endpoints(fake_cli, monkeypatch, serve):
    base = serve(make_router(monkeypatch))
    status, body = _post(f"{base}/v1/providers/codex_subscription/login")
    assert status == 200 and body["ok"] is True and body["login"] == "started"
    assert body["providers"][0]["login"]["in_progress"] is True
    assert _post(f"{base}/v1/providers/codex_subscription/login", {})[1]["login"] == "running"

    (fake_cli / "release").write_text("")
    assert wait_until(lambda: (fake_cli / "signed").exists())
    status, body = _post(f"{base}/v1/providers/codex_subscription/logout")
    assert status == 200 and body["ok"] is True
    assert body["providers"][0]["login"]["state"] == "SIGNED_OUT"
    assert "logout" in calls(fake_cli)


def test_provider_without_login_is_unsupported(fake_cli, monkeypatch, serve):
    base = serve(make_router(monkeypatch))
    for action in ("login", "logout"):
        status, body = _post(f"{base}/v1/providers/local_openai_compatible/{action}")
        assert (status, body) == (404, {"ok": False, "error": "unsupported"})
    assert _post(f"{base}/v1/providers/nope/login")[0] == 404


def test_forced_switch_cannot_be_changed(fake_cli, monkeypatch, serve):
    base = serve(make_router(monkeypatch, "1"))
    status, body = _post(f"{base}/v1/providers/codex_subscription/settings", {"enabled": False})
    assert (status, body) == (409, {"ok": False, "error": "controlled by SAI_CODEX_SUBSCRIPTION"})


def test_settings_switch_turns_it_on(fake_cli, monkeypatch, serve):
    router = make_router(monkeypatch)
    base = serve(router)
    status, body = _post(f"{base}/v1/providers/codex_subscription/settings", {"enabled": True, "check": False})
    assert status == 200 and body["providers"][0]["enabled"] is True
    assert not router.route_disabled("codex_subscription")




def test_build_command_names_the_model_only_when_chosen():
    p = CodexCliProvider()
    assert p.build_command("codex", "/w", "gpt-a")[-3:] == ["-m", "gpt-a", "-"]
    assert "-m" not in p.build_command("codex", "/w", "")


def test_saved_model_reaches_codex_exec_and_empty_clears_it(fake_cli, monkeypatch, serve):
    (fake_cli / "signed").write_text("")
    router = make_router(monkeypatch, "1")
    base = serve(router)
    codex = router.providers["codex_subscription"]

    status, _ = _post(f"{base}/v1/providers/codex_subscription/settings", {"model": "gpt-a", "check": False})
    assert status == 200 and codex.model == "gpt-a"
    codex.generate("hi")
    assert "-m gpt-a" in calls(fake_cli)[-1]

    status, _ = _post(f"{base}/v1/providers/codex_subscription/settings", {"model": "", "check": False})
    assert status == 200 and codex.model == ""
    assert "model" not in router.settings.get("codex_subscription")
    codex.generate("hi")
    assert calls(fake_cli)[-1].startswith("exec") and "-m" not in calls(fake_cli)[-1].split()
