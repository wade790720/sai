"""SAI-V4-PRODUCTION-M7 (ADR-069, SPEC `sandbox`): the sandbox Workspace.

Every test runs inside the conftest test sandbox (temp SAI_ROOT, no egress);
the one real child process gets a temp root and a free port.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path

import pytest

from sai import paths
from sai.runtime import server as srv
from sai.runtime.stream import reset_default_publisher_for_tests
from sai.runtime.schema import SaiRequest
from sai.sandbox import (WORKSPACE_ID, SandboxRootError, assert_sandbox_root, delete_sandbox_root,
                         identity_proof, instance_id, sandbox_root_for, scrub_env)
from sai.sandbox import seed as seed_mod
from sai.sandbox.launcher import SandboxError, SandboxLauncher
from sai.sandbox.provider import DemoProvider

ORIGIN = "http://localhost:5173"
TODAY = date(2026, 10, 24)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _call(method: str, url: str, body=None, origin=ORIGIN, timeout: float = 150):
    headers = {"Content-Type": "application/json"}
    if origin:
        headers["Origin"] = origin
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"{}")


@pytest.fixture
def sandbox_core(monkeypatch, _sai_sandbox):
    """A sandbox-mode core built exactly like the --sandbox process builds it."""
    root = sandbox_root_for(_sai_sandbox)
    seed_mod.prepare_root(root)
    monkeypatch.setenv("SAI_ROOT", str(root))
    monkeypatch.setenv("SAI_WORKSPACE_ID", WORKSPACE_ID)
    monkeypatch.setattr(srv, "_SANDBOX", True)
    reset_default_publisher_for_tests()
    core = srv._build_core(True)
    yield core, root
    reset_default_publisher_for_tests()


# -- guard ------------------------------------------------------------------------


def test_guard_accepts_only_a_direct_child_of_data_sandbox(tmp_path):
    real = tmp_path / "person"
    (real / "data" / "sandbox" / "root").mkdir(parents=True)
    (real / "data" / "memory").mkdir()
    extra = [real / "data"]
    ok = assert_sandbox_root(real / "data" / "sandbox" / "root", extra)
    assert ok == os.path.normcase(os.path.realpath(real / "data" / "sandbox" / "root"))

    bad = [
        real,                                            # the person's root itself (contains data)
        real / "data",                                   # data/ itself
        real / "data" / "sandbox",                       # data/sandbox itself
        real / "data" / "memory",                        # another data subfolder
        real / "data" / "memory" / "data" / "sandbox" / "root",  # looks right, but inside data/memory
        real / "data" / "sandbox" / "root" / "data" / "sandbox" / "root",  # nested sandbox
        real / "data" / "sandbox" / ".." / "memory",     # escapes via ..
        real / "data" / "sandbox" / "root" / ".." / ".." / "memory",
        tmp_path / "elsewhere",                          # not under data/sandbox/
        "",
    ]
    for root in bad:
        with pytest.raises(SandboxRootError):
            assert_sandbox_root(root, extra)


def test_guard_refuses_the_real_data_dirs():
    for real in paths.real_data_dirs():
        with pytest.raises(SandboxRootError):
            assert_sandbox_root(real)
        with pytest.raises(SandboxRootError):
            assert_sandbox_root(os.path.dirname(real))
        with pytest.raises(SandboxRootError):
            assert_sandbox_root(os.path.join(real, "memory"))


def _make_link(link: Path, target: Path) -> bool:
    try:
        os.symlink(target, link, target_is_directory=True)
        return True
    except (OSError, NotImplementedError):
        pass
    if os.name == "nt":
        out = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True)
        return out.returncode == 0
    return False


def test_guard_follows_a_link_out_of_data_sandbox(tmp_path):
    real = tmp_path / "person"
    (real / "data" / "sandbox").mkdir(parents=True)
    (real / "data" / "memory").mkdir()
    if not _make_link(real / "data" / "sandbox" / "root", real / "data" / "memory"):
        pytest.skip("cannot create a symlink or junction here")
    with pytest.raises(SandboxRootError):
        assert_sandbox_root(real / "data" / "sandbox" / "root", [real / "data"])
    # reset refuses the linked root, and the link target survives
    (real / "data" / "memory" / "keep.txt").write_text("x")
    with pytest.raises(SandboxRootError):
        delete_sandbox_root(real)
    assert (real / "data" / "memory" / "keep.txt").exists()


def test_reset_deletes_only_the_sandbox_root_and_never_follows_links(tmp_path):
    real = tmp_path / "person"
    root = sandbox_root_for(real)
    (root / "data" / "x").mkdir(parents=True)
    (root / "data" / "x" / "f.txt").write_text("demo")
    (real / "data" / "memory").mkdir(parents=True)
    keep = real / "data" / "memory" / "keep.txt"
    keep.write_text("person")
    (real / "data" / "sandbox" / "sandbox.log").write_text("log")
    _make_link(root / "data" / "link", real / "data" / "memory")  # best effort: needs no privilege as a junction
    assert delete_sandbox_root(real) is True
    assert not root.exists()
    assert keep.read_text() == "person"  # a link inside the root was removed, not walked
    assert (real / "data" / "sandbox" / "sandbox.log").exists()
    assert delete_sandbox_root(real) is False


def test_scrub_env_drops_every_key():
    env = {"OPENAI_API_KEY": "sk-x", "ANTHROPIC_API_KEY": "a", "MOONSHOT_API_KEY": "m", "DASHSCOPE_API_KEY": "d",
           "BRAVE_SEARCH_API_KEY": "b", "NOTION_TOKEN": "n", "SOME_SECRET": "s", "PATH": "p", "SAI_ROOT": "r"}
    env |= {"AWS_ACCESS_KEY_ID": "k", "GITHUB_PAT": "g", "SAI_HOOK_TOKEN": "t", "PYTHONUTF8": "1", "SystemRoot": "w"}
    assert scrub_env(env) == {"PATH": "p", "SAI_ROOT": "r", "PYTHONUTF8": "1", "SystemRoot": "w"}


# -- demo provider ------------------------------------------------------------------


def test_demo_provider_answers_tour_questions_without_network(monkeypatch):
    def no_socket(*a, **k):
        raise AssertionError("the demo provider opened a socket")

    monkeypatch.setattr(socket.socket, "connect", no_socket)
    p = DemoProvider()
    for tour in seed_mod.TOUR_QUESTIONS:
        r = p.generate(f"context\n\nUSER: {tour['question']}")
        assert r.text.startswith(tour.get("reply_en") if tour["question"].isascii() else tour["reply"])
        assert r.metadata["tour_question"] == tour["id"] and r.mock
    for q in ("What did I note about pricing?", "what notes did I take on pricing", "Pricing?", "我對定價記了什麼？",
              "我的定價筆記"):
        assert p.generate(f"USER: {q}").metadata["tour_question"] == "pricing", q
    assert p.generate("USER: 我對定價記了什麼？").text.startswith(seed_mod.TOUR_QUESTIONS[0]["reply"])
    assert p.generate("USER: what is the weather").text == seed_mod.DEFAULT_REPLY_EN
    other = p.generate("USER: 今天天氣如何")
    assert other.text == seed_mod.DEFAULT_REPLY and "示範" in other.text
    cited = p.generate('[S2] (the person\'s own words; intent=APPLY) "x"\n\nUSER: 我標記過哪些複利的重點？')
    assert cited.text.endswith("[S2]")


def test_sandbox_router_has_only_the_demo_provider(sandbox_core):
    core, _ = sandbox_core
    assert list(core.router.providers) == ["mock"] and isinstance(core.router.providers["mock"], DemoProvider)
    assert core.workspace_id == WORKSPACE_ID and core.prefer_mock


# -- seed -------------------------------------------------------------------------------


def _signature(core) -> dict:
    ws = core.workspace_id
    return {
        "highlights": sorted((e.intent, e.quote, e.note, e.anchor["kind"], bool(e.links),
                              e.filing.get("concept_ref") is None)
                             for e in core.excerpts.list(workspace_id=ws, limit=100)),
        "daily": sorted(r.date for r in core.daily.list_reviews(ws)),
        "projects": sorted(i.title for i in core.personal_context.list_by_category("PROJECT", workspace_id=ws)),
        "memory": sorted((r["kind"], r["status"], r["title"]) for r in core.memory_list(kind=None, status=None,
                                                                                       limit=200)),
        "skills": sorted((s.name, s.status) for s in core.skills.list(ws)),
        "outcomes": sorted(o["outcome_type"] for o in core.list_outcomes(limit=50)),
        "concepts": sorted(core.growth.known_concepts().values()),
        "domains": sorted(d.label for d in core.domain_candidates.list_active(workspace_id=ws)),
        "placements": len(core.domain_placements.list_all(workspace_id=ws)),
        "threads": len(core.list_threads()),
    }


def test_seed_creates_every_object_type(sandbox_core):
    core, root = sandbox_core
    marker = seed_mod.ensure_seeded(core, root)
    assert marker["seeded_at"] and (root / seed_mod.SEED_MARKER).exists()
    assert seed_mod.ensure_seeded(core, root)["seeded_at"] == marker["seeded_at"]  # once per root
    ws = core.workspace_id
    sig = _signature(core)

    hl = core.excerpts.list(workspace_id=ws, limit=100)
    assert {e.intent for e in hl} == {"INSIGHT", "DISAGREE", "QUESTION", "APPLY"}
    assert sum(1 for e in hl if e.filing.get("concept_ref") is None) == 1
    assert any(e.links for e in hl)
    assert [e.anchor["source_ref"] for e in hl if e.anchor["kind"] == "video"] == [f"youtube:{seed_mod.VIDEO_ID}"]
    assert all("示範" in (e.note or "") for e in hl)

    assert len(set(sig["daily"])) >= 5
    assert core.personal_context.list_by_category("PROFILE", workspace_id=ws)  # observations appeared
    kinds = {(k, s) for k, s, _ in sig["memory"]}
    assert ("PATTERN", "CONFIRMED") in kinds and any(k == "CASE" for k, _ in kinds)
    pattern = next(r for r in core.memory_list(kind="PATTERN", status="CONFIRMED", limit=5))
    assert pattern["evidence_count"] >= 2

    assert sig["skills"] == [("weekly-review", "ENABLED")]
    assert core.capture.transcript(ws, seed_mod.VIDEO_ID)["lines"][0]["text"].startswith("【示範】")
    projects = core.personal_context.list_by_category("PROJECT", workspace_id=ws)
    assert len(projects) == 2 and all(p.origin == "DECLARED" and "示範" in p.title for p in projects)
    assert len(sig["domains"]) == 3 and len(sig["concepts"]) == 7 and sig["placements"] == 7
    graph = core.world_graph.build()
    placed = [n for n in graph["knowledge_nodes"] if n["domain_placements"]] if "knowledge_nodes" in graph else None
    assert placed is None or len(placed) == 7, sorted(graph)
    assert {"ACCEPTED", "PARTIAL", "REFLECTION"} <= set(sig["outcomes"])
    assert sig["threads"] == 3


def test_seed_is_deterministic(monkeypatch, _sai_sandbox, tmp_path):
    sigs, summaries = [], []
    for n in range(2):
        root = tmp_path / f"r{n}" / "data" / "sandbox" / "root"
        seed_mod.prepare_root(root)
        monkeypatch.setenv("SAI_ROOT", str(root))
        monkeypatch.setenv("SAI_WORKSPACE_ID", WORKSPACE_ID)
        monkeypatch.setattr(srv, "_SANDBOX", True)
        reset_default_publisher_for_tests()
        core = srv._build_core(True)
        summaries.append(seed_mod.seed(core, TODAY))
        sigs.append(_signature(core))
    reset_default_publisher_for_tests()
    assert summaries[0] == summaries[1] and sigs[0] == sigs[1]
    assert summaries[0]["daily_dates"] == ["2026-10-23", "2026-10-22", "2026-10-21", "2026-10-20", "2026-10-19"]


def test_tour_questions_recall_highlights_and_skills(sandbox_core):
    core, root = sandbox_core
    seed_mod.ensure_seeded(core, root)
    by_id = {t["id"]: t["question"] for t in seed_mod.TOUR_QUESTIONS}

    resp, _ = core.chat(SaiRequest(input=by_id["recall"]))
    assert resp.text.startswith(seed_mod.TOUR_QUESTIONS[1]["reply"])
    used = resp.metadata.get("excerpts_used") or []
    assert used and resp.metadata.get("citations"), resp.metadata

    resp, _ = core.chat(SaiRequest(input=by_id["skill"]))
    assert "weekly-review" in resp.text
    assert [s.get("name") for s in resp.metadata.get("skills_used") or []] == ["weekly-review"], resp.metadata

    pricing = next(e.id for e in core.excerpts.list(workspace_id=core.workspace_id, limit=100)
                   if "pricing" in e.note)
    for question in ("What did I note about pricing?", "我對定價記了什麼？"):
        resp, _ = core.chat(SaiRequest(input=question))
        used = [u["excerpt_id"] for u in resp.metadata.get("excerpts_used") or []]
        assert pricing in used and resp.metadata.get("citations"), (question, resp.metadata)
    assert resp.text.startswith(seed_mod.TOUR_QUESTIONS[0]["reply"])

    resp, _ = core.chat(SaiRequest(input="隨便問一個不在導覽裡的問題"))
    assert resp.text.startswith(seed_mod.DEFAULT_REPLY)


def test_sandbox_process_refuses_provider_keys(sandbox_core, monkeypatch):
    core, _ = sandbox_core
    from tests.test_reset_context_workspace import _serve

    httpd, base = _serve(monkeypatch, core)
    try:
        assert _call("POST", f"{base}/v1/providers/keys", {"openai": "sk-test-0000000000"})[0] == 403
        assert _call("GET", f"{base}/v1/sandbox/status")[0] == 404  # no sandbox inside the sandbox
        assert _call("POST", f"{base}/v1/sandbox/start", {})[0] == 404
    finally:
        httpd.shutdown()


# -- launcher ---------------------------------------------------------------------------


class _IdentityServer:
    """Answers GET /v1/sandbox/identity on a port with whatever `ident` holds now.
    `_nonce` in ident: the server adds proof = HMAC(_nonce, challenge) (unless ident fixes a proof)."""

    def __init__(self, port: int, ident: dict) -> None:
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        owner = self
        self.ident = ident

        class H(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                from urllib.parse import parse_qs, urlparse

                ident = dict(owner.ident)
                nonce = ident.pop("_nonce", None)
                challenge = (parse_qs(urlparse(self.path).query).get("challenge") or [""])[0]
                if nonce and challenge and "proof" not in ident:
                    ident["proof"] = identity_proof(nonce, challenge)
                body = json.dumps(ident).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", port), H)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


_PIDS = iter(range(40000, 50000))


class _FakeProc:
    """A sandbox child: answers the identity route with the nonce the launcher passed it."""

    def __init__(self, port: int, nonce: str) -> None:
        self.pid = next(_PIDS)
        self.server = _IdentityServer(port, {"ok": True, "sandbox": True, "workspace_id": WORKSPACE_ID,
                                             "pid": self.pid, "_nonce": nonce})
        self.alive = True
        self.terminated = 0

    def poll(self):
        return None if self.alive else 0

    def terminate(self):
        self.terminated += 1
        if self.alive:
            self.server.close()
        self.alive = False

    def wait(self, timeout=None):
        return 0

    kill = terminate


@pytest.fixture
def fake_launcher(_sai_sandbox):
    calls: list[dict] = []
    port = _free_port()

    def spawn(cmd, **kw):
        calls.append({"cmd": cmd, **kw})
        return _FakeProc(port, kw["env"]["SAI_SANDBOX_NONCE"])

    return SandboxLauncher(_sai_sandbox, port=port, spawn=spawn), calls, _sai_sandbox


def test_launcher_builds_a_keyless_sandbox_command(fake_launcher, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-should-not-pass-0000")
    monkeypatch.setenv("SAI_REQUIRE_ISOLATED_ROOT", "1")
    launcher, calls, sai_root = fake_launcher
    status = launcher.start()
    assert status == {"running": True, "port": launcher.port, "seeded_at": None,
                      "instance_id": status["instance_id"]}
    call = calls[0]
    nonce = call["env"]["SAI_SANDBOX_NONCE"]
    assert len(nonce) == 32 and nonce not in json.dumps(status)  # the parent never returns the nonce
    assert status["instance_id"] == instance_id(nonce)
    assert call["cmd"][1:] == ["-m", "sai.runtime.server", "--sandbox", "--port", str(launcher.port)]
    env = call["env"]
    assert env["SAI_ROOT"] == str(sandbox_root_for(sai_root)) and env["SAI_WORKSPACE_ID"] == WORKSPACE_ID
    assert env["SAI_REAL_ROOT"] == str(sai_root)
    assert not [k for k in env if k.endswith("_API_KEY")] and "SAI_REQUIRE_ISOLATED_ROOT" not in env
    assert Path(call["cwd"]) == Path(srv.__file__).resolve().parents[2]

    assert launcher.start() == status and len(calls) == 1  # one sandbox
    assert launcher.stop()["running"] is False
    assert launcher.status()["running"] is False


def test_launcher_reset_deletes_only_the_sandbox_root(fake_launcher):
    launcher, calls, sai_root = fake_launcher
    person = sai_root / "data" / "memory" / "records.jsonl"
    person.parent.mkdir(parents=True, exist_ok=True)
    person.write_text("person")
    launcher.start()
    (launcher.root / "data").mkdir(parents=True, exist_ok=True)
    (launcher.root / seed_mod.SEED_MARKER).write_text(json.dumps({"seeded_at": "2026-10-24T00:00:00+00:00"}))
    assert launcher.status()["seeded_at"] == "2026-10-24T00:00:00+00:00"
    first = calls and launcher._proc
    status = launcher.reset()
    assert first.terminated == 1 and len(calls) == 2 and status["running"] is True
    assert status["seeded_at"] is None and not (launcher.root / "data").exists()
    assert person.read_text() == "person"
    launcher.stop()


def test_launcher_refuses_a_port_in_use(fake_launcher):
    launcher, calls, _ = fake_launcher
    with socket.socket() as s:
        s.bind(("127.0.0.1", launcher.port))
        s.listen()
        with pytest.raises(SandboxError) as err:
            launcher.start()
    assert err.value.code == "port_in_use" and calls == []


def test_launcher_readiness_refuses_a_foreign_listener(_sai_sandbox):
    """A program that takes the port after the check is never taken for the sandbox."""
    port = _free_port()
    foreign: list[_IdentityServer] = []

    class Child(_FakeProc):
        def __init__(self, nonce):
            self.pid, self.alive, self.terminated = next(_PIDS), True, 0
            # it claims to be a sandbox, but cannot know this launcher's nonce
            foreign.append(_IdentityServer(port, {"sandbox": True, "workspace_id": WORKSPACE_ID, "pid": self.pid,
                                                  "_nonce": "guess"}))

        def terminate(self):
            self.terminated += 1
            self.alive = False

    launcher = SandboxLauncher(_sai_sandbox, port=port, ready_timeout_s=1.5,
                               spawn=lambda cmd, **kw: Child(kw["env"]["SAI_SANDBOX_NONCE"]))
    try:
        with pytest.raises(SandboxError) as err:
            launcher.start()
        assert err.value.code == "sandbox_start_timeout"
        assert launcher.status()["running"] is False and launcher.status()["instance_id"] is None
    finally:
        foreign[0].close()


def test_launcher_status_needs_the_identity_to_still_match(fake_launcher):
    launcher, calls, _ = fake_launcher
    assert launcher.start()["running"] is True
    child = launcher._proc
    good = dict(child.server.ident)
    nonce = good["_nonce"]
    replayed = identity_proof(nonce, "0" * 32)  # a recorded answer to an old challenge
    for bad in ({"pid": child.pid + 1}, {"_nonce": "x" * 32}, {"sandbox": False}, {"workspace_id": "workspace.default"},
                {"proof": replayed}, {"_nonce": None, "nonce": nonce}):
        child.server.ident = {**good, **bad}
        status = launcher.status()
        assert status["running"] is False and status["instance_id"] is None, bad
    child.server.ident = good
    assert launcher.status()["running"] is True
    launcher.stop()


def test_reset_failure_is_a_clean_error_and_starts_nothing(fake_launcher, monkeypatch):
    from sai.sandbox import launcher as launcher_mod

    launcher, calls, _ = fake_launcher
    monkeypatch.setattr(srv, "_SANDBOX_LAUNCHER", launcher)
    launcher.start()

    def locked(_root):
        raise PermissionError("file in use")

    monkeypatch.setattr(launcher_mod, "delete_sandbox_root", locked)
    from tests.test_reset_context_workspace import _serve

    httpd, base = _serve(monkeypatch, object())
    try:
        assert _call("POST", f"{base}/v1/sandbox/reset", {}) == (500, {"ok": False, "error": "sandbox_reset_failed"})
    finally:
        httpd.shutdown()
    assert len(calls) == 1 and launcher.status()["running"] is False  # stopped, not reseeded


def test_prepare_root_wipes_a_root_without_a_marker(tmp_path):
    root = tmp_path / "p" / "data" / "sandbox" / "root"
    (root / "data").mkdir(parents=True)
    (root / "data" / "half.jsonl").write_text("half seeded")
    seed_mod.prepare_root(root)
    assert not (root / "data").exists() and root.is_dir()
    (root / "data").mkdir()
    (root / "data" / "kept.jsonl").write_text("seeded")
    (root / seed_mod.SEED_MARKER).write_text(json.dumps({"seeded_at": "2026-10-24T00:00:00+00:00",
                                                         "version": seed_mod.SEED_VERSION}))
    seed_mod.prepare_root(root)
    assert (root / "data" / "kept.jsonl").read_text() == "seeded"
    # a marker from another seed version: wiped, so the child reseeds
    (root / seed_mod.SEED_MARKER).write_text(json.dumps({"seeded_at": "2026-10-24T00:00:00+00:00", "version": 0}))
    seed_mod.prepare_root(root)
    assert not (root / "data").exists() and seed_mod.read_marker(root) is None


def test_egress_guard_treats_only_exact_loopback_as_local(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", socket.getaddrinfo)
    monkeypatch.setattr(socket.socket, "connect", socket.socket.connect)
    monkeypatch.setattr(socket.socket, "connect_ex", socket.socket.connect_ex)
    from sai.sandbox import install_egress_guard

    install_egress_guard()
    for host in ("evil.localhost", "example.com"):
        with pytest.raises(socket.gaierror):
            socket.getaddrinfo(host, 80)
    assert socket.getaddrinfo("127.0.0.1", 80)


def test_launcher_port_is_configurable(_sai_sandbox, monkeypatch):
    monkeypatch.setenv("SAI_SANDBOX_PORT", "8799")
    assert SandboxLauncher(_sai_sandbox).port == 8799
    monkeypatch.delenv("SAI_SANDBOX_PORT")
    assert SandboxLauncher(_sai_sandbox).port == 8788


def test_sandbox_routes_need_the_ui_origin(fake_launcher, monkeypatch):
    launcher, calls, _ = fake_launcher
    monkeypatch.setattr(srv, "_SANDBOX_LAUNCHER", launcher)
    from tests.test_reset_context_workspace import _serve

    httpd, base = _serve(monkeypatch, object())
    try:
        assert _call("GET", f"{base}/v1/sandbox/status") == (200, {"ok": True, "running": False,
                                                                    "port": launcher.port, "seeded_at": None,
                                                                    "instance_id": None})
        for action in ("start", "reset", "stop"):
            assert _call("POST", f"{base}/v1/sandbox/{action}", {}, origin=None)[0] == 403
            assert _call("POST", f"{base}/v1/sandbox/{action}", {}, origin="https://evil.example")[0] == 403
        assert calls == []
        status, body = _call("POST", f"{base}/v1/sandbox/start", {})
        assert status == 200 and body["running"] is True
        assert _call("POST", f"{base}/v1/sandbox/stop", {})[1]["running"] is False
        assert _call("POST", f"{base}/v1/sandbox/nope", {})[0] == 404
    finally:
        httpd.shutdown()
        launcher.stop()


def test_real_sandbox_process_start_status_reset_stop(_sai_sandbox):
    """One real child: seeds before listening, serves workspace.sandbox, resets, stops."""
    launcher = SandboxLauncher(_sai_sandbox, port=_free_port())
    try:
        status = launcher.start()
        assert status["running"] and status["seeded_at"], (launcher.root.parent / "sandbox.log").read_text("utf-8",
                                                                                                            "replace")
        base = f"http://127.0.0.1:{launcher.port}"
        code, body = _call("GET", f"{base}/v1/status")
        assert code == 200 and json.dumps(body).count(WORKSPACE_ID) >= 1
        code, body = _call("GET", f"{base}/v1/highlights")
        assert code == 200 and len(body.get("items") or body.get("highlights") or []) == 5, body
        assert not (launcher.root / ".env.local").exists() and not (launcher.root / ".env").exists()
        code, ident = _call("GET", f"{base}/v1/sandbox/identity")
        assert code == 200 and ident["sandbox"] is True and ident["workspace_id"] == WORKSPACE_ID
        assert ident["pid"] == launcher._proc.pid and ident["instance_id"] == status["instance_id"]
        first = status["seeded_at"]
        status = launcher.reset()
        assert status["running"] and status["seeded_at"] and status["seeded_at"] >= first
    finally:
        launcher.stop()
    assert launcher.status()["running"] is False


def test_sandbox_child_watches_the_parent_process_not_stdin():
    """A stdin-pipe watch deadlocks every subprocess call (git) in the child on Windows."""
    import subprocess
    import sys

    from sai.sandbox import wait_for_process_exit
    from sai.sandbox.launcher import SandboxLauncher

    env = SandboxLauncher(Path("unused")).env()
    assert env["SAI_SANDBOX_PARENT_PID"].isdigit() and "SAI_SANDBOX_WATCH_STDIN" not in env
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    wait_for_process_exit(proc.pid)  # returns for a process that has exited


def test_identity_route_proves_the_nonce_and_never_returns_it(monkeypatch):
    from tests.test_reset_context_workspace import _serve

    nonce = "ab" * 16
    monkeypatch.setattr(srv, "_SANDBOX", True)
    monkeypatch.setattr(srv, "_SANDBOX_NONCE", nonce)
    httpd, base = _serve(monkeypatch, object())
    try:
        challenge = "c" * 32
        code, ident = _call("GET", f"{base}/v1/sandbox/identity?challenge={challenge}", origin=None)
        assert code == 200 and ident["proof"] == identity_proof(nonce, challenge)
        assert ident["instance_id"] == instance_id(nonce) and ident["sandbox"] is True
        code, plain = _call("GET", f"{base}/v1/sandbox/identity", origin=None)  # the UI's check: no proof
        assert code == 200 and "proof" not in plain and plain["instance_id"] == instance_id(nonce)
        assert nonce not in json.dumps(ident) + json.dumps(plain) and "nonce" not in ident
        for bad in ("xyz", "C" * 32, "a" * 31, "a" * 129):
            assert _call("GET", f"{base}/v1/sandbox/identity?challenge={bad}", origin=None)[0] == 400
    finally:
        httpd.shutdown()


def test_read_identity_ignores_proxies_and_redirects(monkeypatch):
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    from sai.sandbox.launcher import read_identity

    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")  # a proxy here would answer nothing
    monkeypatch.setenv("NO_PROXY", "")

    class Redirect(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            self.send_response(302)
            self.send_header("Location", "http://127.0.0.1:9/v1/sandbox/identity")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *a):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Redirect)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        assert read_identity(httpd.server_address[1], "c" * 32) is None
    finally:
        httpd.shutdown()
        httpd.server_close()
    direct = _IdentityServer(_free_port(), {"sandbox": True})
    try:
        assert read_identity(direct.httpd.server_address[1], "c" * 32) == {"sandbox": True}  # proxy env ignored
    finally:
        direct.close()


@pytest.mark.skipif(os.name != "nt", reason="SO_EXCLUSIVEADDRUSE is Windows-only")
def test_runtime_port_cannot_be_bound_twice_on_windows():
    first = srv._ExclusiveHTTPServer(("127.0.0.1", 0), srv.SaiRuntimeHandler)
    try:
        port = first.server_address[1]
        with socket.socket() as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            with pytest.raises(OSError):
                s.bind(("127.0.0.1", port))
    finally:
        first.server_close()


def test_launcher_caps_the_sandbox_log(fake_launcher):
    launcher, _, _ = fake_launcher
    log = launcher.root.parent / "sandbox.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_bytes(b"x" * (2 * 1024 * 1024))
    launcher.start()
    launcher.stop()
    assert log.stat().st_size == 0 and (log.parent / "sandbox.log.1").stat().st_size == 2 * 1024 * 1024
