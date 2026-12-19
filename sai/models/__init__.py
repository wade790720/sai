"""Model Router (RUNTIME-001): Anthropic Messages and OpenAI Responses adapters behind ModelRouter."""

from __future__ import annotations

from sai.models.base import ModelProvider
from sai.models.providers import (
    AnthropicProvider,
    HermesProvider,
    MockProvider,
    OpenAICompatibleProvider,
    OpenAIProvider,
)
from sai.models.routing import CAPABILITY_ROUTES, ModelRouter
from sai.models.schema import (
    CONFIGURATION_ERRORS,
    NO_FALLBACK_ERRORS,
    TRANSIENT_ERRORS,
    Capability,
    ModelRequest,
    ModelResponse,
    ProviderErrorCode,
    ProviderStatus,
)
from sai.models.secrets import get_api_key, load_dotenv_once, redact, scrub_secrets

__all__ = [
    "AnthropicProvider",
    "CAPABILITY_ROUTES",
    "CONFIGURATION_ERRORS",
    "Capability",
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
