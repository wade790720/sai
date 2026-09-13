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
        return ModelResponse(
            text=f"[mock] Acknowledged: {prompt[:200]}",
            provider=self.name,
            model="mock-v0",
            mock=True,
            status="ok",
        )
