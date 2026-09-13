"""Local model adapters."""

from sai.models.providers.hermes import HermesProvider
from sai.models.providers.mock import MockProvider
from sai.models.providers.openai_compatible import OpenAICompatibleProvider

__all__ = ["HermesProvider", "MockProvider", "OpenAICompatibleProvider"]
