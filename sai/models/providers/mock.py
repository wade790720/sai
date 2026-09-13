"""Mock model provider."""

from __future__ import annotations

from typing import Any

from sai.models.base import ModelProvider
from sai.models.schema import Capability, ModelResponse


class MockProvider(ModelProvider):
    name = "mock"
    capabilities = {
        Capability.GENERAL.value,
        Capability.FAST.value,
        Capability.CODING.value,
        Capability.REASONING.value,
        Capability.KNOWLEDGE_EXTRACTION.value,
        Capability.VISUAL_DESIGN.value,
    }

    def available(self) -> bool:
        return True

    def configured(self) -> bool:
        return True

    def generate(self, prompt: str, **kwargs: Any) -> ModelResponse:
        # Surface a short acknowledgment; include a snippet so multi-turn
        # context tests can verify Alpha-style continuity through the prompt.
        snippet = prompt.strip().replace("\n", " ")
        if len(snippet) > 180:
            snippet = snippet[:177] + "..."
        return ModelResponse(
            text=f"[mock] Sai (development fallback). Acknowledged: {snippet}",
            provider=self.name,
            model="mock-v0",
            mock=True,
            status="ok",
            metadata={"development_fallback": True},
        )
