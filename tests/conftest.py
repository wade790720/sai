"""Suite-wide safety nets."""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _no_real_image_egress(monkeypatch):
    """RUNTIME-CHAT-003C: no test may send image bytes to a real provider.
    Fakes (tests/isolation.py FakeVision) are separate classes and unaffected;
    a test that needs the real wire format injects its own HTTP client."""
    from sai.models.providers.openai_compatible import OpenAICompatibleProvider

    real = OpenAICompatibleProvider.generate

    def guarded(self, prompt, **kwargs):
        if kwargs.get("images") and not kwargs.get("http_client_factory"):
            pytest.fail(f"a test tried to send an image to a real provider ({self.name}/{kwargs.get('model')})")
        return real(self, prompt, **kwargs)

    monkeypatch.setattr(OpenAICompatibleProvider, "generate", guarded)
