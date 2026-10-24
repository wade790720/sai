"""Suite-wide safety nets (TEST-ISOLATION-001). See tests/sandbox.py."""

from __future__ import annotations

import os
from collections import Counter

import pytest

from tests.sandbox import SANDBOX, make_test_root

SANDBOX.install()
_DETECTED: list[tuple[str, str]] = []


def pytest_configure(config):
    config.addinivalue_line("markers", "real_provider: may call a real model provider; runs only with "
                                       "SAI_TEST_REAL_PROVIDERS=1 and still inside the sandbox")


@pytest.fixture(autouse=True)
def _sai_sandbox(tmp_path, request):
    """Every test: its own SAI_ROOT (temp data root), writes into real data
    refused, network egress refused unless explicitly opted in.

    Its own MonkeyPatch, not the test's: a test calling monkeypatch.undo()
    (003B/003C helpers do) must not be able to put SAI_ROOT back on the real
    root mid-test — seen during TEST-ISOLATION-001, caught by assert_isolated."""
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
        for name in SANDBOX.credential_env:
            monkeypatch.delenv(name, raising=False)
        from sai.models import secrets

        secrets.reset_dotenv_cache_for_tests()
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


@pytest.fixture(autouse=True)
def _answer_then_relate_off():
    """RUNTIME-ANSWER-THEN-RELATE-001: the product default is ON (config
    runtime.answer_then_relate); the suite runs the earlier flow so that
    existing tests stay unchanged. Tests of the feature pass
    SaiCore(answer_then_relate=True). Own MonkeyPatch: some tests call
    monkeypatch.undo() mid-test."""
    mp = pytest.MonkeyPatch()
    mp.setattr("sai.runtime.core.answer_then_relate_from_config", lambda: False)
    yield
    mp.undo()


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
