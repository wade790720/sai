"""Model Router — Sai is not tied to any single model.

RUNTIME-001: Anthropic Messages + OpenAI Responses adapters via ModelRouter.
"""

from __future__ import annotations

from sai.models.schema import (
    CONFIGURATION_ERRORS,
    FALLBACKABLE_ERRORS,
    NO_FALLBACK_ERRORS,
    TRANSIENT_ERRORS,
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
from sai.models.routing import CAPABILITY_ROUTES, ModelRouter

__all__ = [
    "AnthropicProvider",
    "CAPABILITY_ROUTES",
    "CONFIGURATION_ERRORS",
    "Capability",
    "FALLBACKABLE_ERRORS",
    "HermesProvider",
    "ModelProvider",
    "ModelRequest",
    "ModelResponse",
    "ModelRouter",
    "MockProvider",
    "NO_FALLBACK_ERRORS",
    "OpenAICompatibleProvider",
    "OpenAIProvider",
    "ProviderErrorCode",
    "ProviderStatus",
    "TRANSIENT_ERRORS",
    "get_api_key",
    "load_dotenv_once",
    "redact",
    "scrub_secrets",
]
