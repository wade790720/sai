"""Model Router — Sai is not tied to any single model.

RUNTIME-001: Anthropic Messages + OpenAI Responses adapters via ModelRouter.
"""

from __future__ import annotations

from sai.models.routing import CAPABILITY_ROUTES, ModelRouter
from sai.models.schema import (
    FALLBACKABLE_ERRORS,
    Capability,
    ModelRequest,
    ModelResponse,
    ProviderErrorCode,
    ProviderStatus,
)
from sai.models.secrets import get_api_key, load_dotenv_once, redact, scrub_secrets
from sai.models.base import ModelProvider
from sai.models.providers import (
    AnthropicProvider,
    HermesProvider,
    MockProvider,
    OpenAICompatibleProvider,
    OpenAIProvider,
)

__all__ = [
    "AnthropicProvider",
    "CAPABILITY_ROUTES",
    "Capability",
    "FALLBACKABLE_ERRORS",
    "HermesProvider",
    "ModelProvider",
    "ModelRequest",
    "ModelResponse",
    "ModelRouter",
    "MockProvider",
    "OpenAICompatibleProvider",
    "OpenAIProvider",
    "ProviderErrorCode",
    "ProviderStatus",
    "get_api_key",
    "load_dotenv_once",
    "redact",
    "scrub_secrets",
]
