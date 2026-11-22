"""Suite-wide safety nets (TEST-ISOLATION-001). See tests/sandbox.py."""

from __future__ import annotations

import os
import threading
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from tests.sandbox import SANDBOX, make_test_root

SANDBOX.install()
_DETECTED: list[tuple[str, str]] = []

# TEST-SPEED-001: ModelRouter's local provider probes SAI_LOCAL_BASE_URL on
# every fresh router. On this Windows host a closed port hangs for the full
# httpx 2s timeout (twice per probe ≈ 4s). Point every test at a tiny loopback
# sink that answers 503 immediately so available() returns False without a
# product-code change. Each xdist worker gets its own session-scoped sink.
_LOCAL_PROBE_BASE: str | None = None

# Curated developer subset (pytest -m quick). All AUDIT-* files, all docs
# portal / validate-adjacent tests, plus one representative file per major
# area. Kept short enough for ≤ 5 minutes after the probe-sink speedup.
_QUICK_RELPATHS = frozenset(
    {
        # docs / living docs
        "test_dev_docs_portal_bundle.py",
        "test_dev_docs_portal_roadmap.py",
        "test_devlog_spec_version.py",
        "test_devlog_mirror.py",
        "test_docs_context_budget.py",
        "test_terminology.py",
        "test_prose_style.py",
        "test_data_safety_001.py",
        "test_scripts_runtime_guard.py",
        # one file per top-level area
        "test_event_bus.py",
        "test_interrupt.py",
        "test_model_router.py",
        "test_turn_cost_001.py",
        "test_runtime002.py",
        "test_runtime003.py",
        "test_mvp001.py",
        "test_mvp002.py",
        "test_mvp003.py",
        "test_test_isolation_001.py",
        "test_test_isolation_002.py",
        "test_ui_fixtures_300.py",
        "test_foundation_corr001.py",
        "test_knowledge_trust_001.py",
        "test_home_model_switch.py",
        "test_lib_routing_rule_001.py",
        "test_living_001.py",
        "test_cors_origins_env.py",
        "test_sec_http_host_001.py",
        "test_core_append_integrity_001.py",
        "test_change_log.py",
        "test_data_compat.py",
        "test_weekly_review.py",
        "test_about_you_330.py",
        "test_self_portrait.py",
        "test_context_portrait.py",
        "knowledge/test_knowledge_scope.py",
        "knowledge/test_refined_documents.py",
        "knowledge/test_refined_as_is.py",
        "knowledge/test_instagram_import.py",
        "runtime/test_core_public_surface.py",
        "ui/test_attachment_composer_003d.py",
    }
)


class _LocalProbeSink(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802. BaseHTTPRequestHandler API
        self.send_response(503)
        self.end_headers()

    def log_message(self, *_args):  # silence per-request noise
        return


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "real_provider: may call a real model provider; runs only with "
        "SAI_TEST_REAL_PROVIDERS=1 and still inside the sandbox",
    )
    config.addinivalue_line(
        "markers",
        "serial: timing- or contention-sensitive; schedule via xdist loadgroup",
    )
    config.addinivalue_line(
        "markers",
        "quick: developer per-ticket subset (TEST-SPEED-001); ≤ 5 minutes",
    )
    config.addinivalue_line(
        "markers",
        "slow: known multi-second cases; keep in the full suite",
    )


@pytest.fixture(scope="session", autouse=True)
def _local_probe_sink():
    """Session sink for SAI_LOCAL_BASE_URL (TEST-SPEED-001 clue 1)."""
    global _LOCAL_PROBE_BASE
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _LocalProbeSink)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    _LOCAL_PROBE_BASE = f"http://127.0.0.1:{httpd.server_address[1]}/v1"
    try:
        yield _LOCAL_PROBE_BASE
    finally:
        httpd.shutdown()
        httpd.server_close()
        _LOCAL_PROBE_BASE = None


@pytest.fixture(autouse=True)
def _sai_sandbox(tmp_path, request, _local_probe_sink):
    """Every test: its own SAI_ROOT (temp data root), writes into real data
    refused, network egress refused unless explicitly opted in.

    Its own MonkeyPatch, not the test's: a test calling monkeypatch.undo()
    (003B/003C helpers do) must not be able to put SAI_ROOT back on the real
    root mid-test, seen during TEST-ISOLATION-001, caught by assert_isolated."""
    monkeypatch = pytest.MonkeyPatch()
    root = make_test_root(tmp_path, SANDBOX.protected)
    monkeypatch.setenv("SAI_ROOT", str(root))
    monkeypatch.setenv("SAI_TEST_SANDBOX", "1")
    real = request.node.get_closest_marker("real_provider") is not None
    if real and os.environ.get("SAI_TEST_REAL_PROVIDERS") != "1":
        pytest.skip("real-provider test: opt in with SAI_TEST_REAL_PROVIDERS=1")
    SANDBOX.allow_egress = real
    if not real:
        # No real credential in a normal test, whatever the shell or an earlier
        # dotenv load put in os.environ; the sandbox root has no .env to reload.
        # credential_env can include SAI_LOCAL_BASE_URL when it appears in
        # .env*, strip first, then point probes at the session sink below.
        for name in SANDBOX.credential_env:
            monkeypatch.delenv(name, raising=False)
        # A proxy on loopback (a local Clash or company proxy, a cloud agent proxy)
        # would carry real egress past the non-loopback guard; tests connect directly.
        for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
            monkeypatch.delenv(name, raising=False)
        from sai.models import secrets

        secrets.reset_dotenv_cache_for_tests()
        # Fast-fail local provider probes (TEST-SPEED-001). Only for non-
        # real_provider tests. A live probe must still hit the real local URL.
        # After credential strip so a .env SAI_LOCAL_BASE_URL is not deleted.
        monkeypatch.setenv("SAI_LOCAL_BASE_URL", _local_probe_sink)
        # The shipped retrieval engine is Sai's own server on 127.0.0.1:8091, where the Owner may
        # run the real one; a test that sends retrieval text without its own fake reaches the sink.
        monkeypatch.setenv("SAI_RETRIEVAL_BASE_URL", _local_probe_sink)
        monkeypatch.delenv("SAI_RETRIEVAL_PROVIDER", raising=False)
        # Codex detection runs PowerShell and `codex login status` on the host; codex tests opt back in.
        monkeypatch.setenv("SAI_CODEX_SUBSCRIPTION", "0")
    before = len(SANDBOX.violations)
    try:
        yield root
    finally:
        monkeypatch.undo()
    SANDBOX.allow_egress = False
    new = SANDBOX.violations[before:]
    if new and SANDBOX.enforce:
        pytest.fail("sandbox violation(s): " + "; ".join(new[:5]), pytrace=False)
    _DETECTED.extend((request.node.nodeid, v) for v in new)


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(config, items):
    """Apply quick / xdist_group markers from path rules (TEST-SPEED-001).

    tryfirst so xdist's worker-side loadgroup rewrite (which reads
    xdist_group and suffixes nodeid with @group) sees the mark we add
    from @pytest.mark.serial.
    """
    tests_root = Path(__file__).resolve().parent
    for item in items:
        path = Path(str(item.fspath)).resolve()
        try:
            rel = path.relative_to(tests_root).as_posix()
        except ValueError:
            continue
        name = path.name
        if name.startswith("test_audit") or rel in _QUICK_RELPATHS:
            item.add_marker(pytest.mark.quick)
        if item.get_closest_marker("serial") is not None:
            # Same group → one worker; within a worker they still run in series.
            item.add_marker(pytest.mark.xdist_group(name="serial"))


@pytest.fixture(autouse=True)
def _no_real_image_egress(monkeypatch):
    """RUNTIME-CHAT-003C: no test may send image bytes to a real provider
    (belt and braces with the socket guard). Fakes are unaffected; a test that
    needs the real wire format injects its own HTTP client."""
    from sai.models.providers.openai_compatible import OpenAICompatibleProvider

    real = OpenAICompatibleProvider.generate

    def guarded(self, prompt, **kwargs):
        if kwargs.get("images") and not kwargs.get("http_client_factory"):
            pytest.fail(f"a test tried to send an image to a real provider ({self.name}/{kwargs.get('model')})")
        return real(self, prompt, **kwargs)

    monkeypatch.setattr(OpenAICompatibleProvider, "generate", guarded)


@pytest.fixture
def conversation_growth_on():
    """ADR-064 (B2): conversation growth is off by default (config growth.conversation).
    Tests that exercise conversation growth itself opt in with this fixture. Own
    MonkeyPatch: some tests call monkeypatch.undo() mid-test."""
    mp = pytest.MonkeyPatch()
    mp.setattr("sai.runtime.growth_service.conversation_growth_enabled_from_config", lambda: True)
    yield
    mp.undo()


def pytest_sessionfinish(session, exitstatus):
    if _DETECTED and not SANDBOX.enforce:
        by_kind = Counter(v.split(":")[0] for _, v in _DETECTED)
        print(f"\n[sandbox detect] {len(_DETECTED)} violation(s) in {len({t for t, _ in _DETECTED})} test(s): {dict(by_kind)}")
        seen = set()
        for test, v in _DETECTED:
            key = (test.split("::")[0], v)
            if key not in seen:
                seen.add(key)
                print(f"  {test.split('::')[0]} :: {v}")
