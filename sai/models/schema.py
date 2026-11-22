"""Provider-neutral model schemas (RUNTIME-001).

Provider SDK payloads must not leak into Sai Core; adapters translate them.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any, Optional


class Capability(str, Enum):
    GENERAL = "GENERAL"
    REASONING = "REASONING"
    CODING = "CODING"
    KNOWLEDGE_EXTRACTION = "KNOWLEDGE_EXTRACTION"
    VISUAL_DESIGN = "VISUAL_DESIGN"
    FAST = "FAST"


class ProviderErrorCode(str, Enum):
    NOT_CONFIGURED = "NOT_CONFIGURED"
    AUTH_FAILED = "AUTH_FAILED"
    INVALID_MODEL = "INVALID_MODEL"
    TIMEOUT = "TIMEOUT"
    NETWORK = "NETWORK"
    RATE_LIMITED = "RATE_LIMITED"
    PROVIDER_ERROR = "PROVIDER_ERROR"
    MALFORMED = "MALFORMED"
    UNKNOWN = "UNKNOWN"
    # RUNTIME-SETTINGS-002: an account out of quota or money is neither a bad key
    # nor a network fault. Reporting it as AUTH_FAILED sent people to rotate a good key.
    QUOTA_EXHAUSTED = "QUOTA_EXHAUSTED"
    BILLING_REQUIRED = "BILLING_REQUIRED"
    INVALID_REQUEST = "INVALID_REQUEST"
    # RUNTIME-CHAT-003C: refused before any network call, because a text model
    # may accept images and answer without them (seen on qwen-plus).
    VISION_UNSUPPORTED = "VISION_UNSUPPORTED"


ERROR_CATEGORY = {
    "INVALID_MODEL": "MODEL_UNAVAILABLE",
    "NETWORK": "NETWORK_ERROR",
    "TIMEOUT": "NETWORK_ERROR",
    "PROVIDER_ERROR": "PROVIDER_UNAVAILABLE",
    "MALFORMED": "INVALID_REQUEST",
}


def error_category(code: Optional[str]) -> Optional[str]:
    return ERROR_CATEGORY.get(code or "", code) if code else None


TRANSIENT_ERRORS = {
    ProviderErrorCode.TIMEOUT,
    ProviderErrorCode.NETWORK,
    ProviderErrorCode.RATE_LIMITED,
    ProviderErrorCode.PROVIDER_ERROR,
    ProviderErrorCode.INVALID_REQUEST,
}

CONFIGURATION_ERRORS = {
    ProviderErrorCode.NOT_CONFIGURED,
    ProviderErrorCode.AUTH_FAILED,
    ProviderErrorCode.INVALID_MODEL,
    ProviderErrorCode.QUOTA_EXHAUSTED,
    ProviderErrorCode.BILLING_REQUIRED,
}

FALLBACKABLE_ERRORS = TRANSIENT_ERRORS | CONFIGURATION_ERRORS

NO_FALLBACK_ERRORS = {
    ProviderErrorCode.MALFORMED,
}


# REALUSE-CORR-001: one output budget for every provider. A bare 512 in SaiCore
# cut a five-section answer off inside item one. 4096 fits every model Sai routes to.
DEFAULT_MAX_OUTPUT_TOKENS = 4096

# Cut-off reasons: OpenAI reports `length`, Anthropic reports `max_tokens`.
TRUNCATION_FINISH_REASONS = frozenset({"length", "max_tokens", "MAX_TOKENS"})


def is_truncated_finish(finish_reason: Optional[str]) -> bool:
    """True when the provider stopped because it ran out of output budget."""
    return bool(finish_reason) and str(finish_reason) in TRUNCATION_FINISH_REASONS


@dataclass(frozen=True)
class ImageInput:
    """A sanitized, bounded image for a vision-capable route (RUNTIME-CHAT-003C).
    The bytes go only into the provider call, never into metadata, events,
    logs or responses. repr hides them."""

    mime: str
    data: bytes = field(repr=False)
    width: int = 0
    height: int = 0


@dataclass
class ModelRequest:
    """Provider-neutral generation request."""

    prompt: str
    system: Optional[str] = None
    capability: str = Capability.GENERAL.value
    temperature: Optional[float] = None
    max_tokens: Optional[int] = None
    metadata: dict[str, Any] = field(default_factory=dict)
    #: RUNTIME-CHAT-003C: only for a route declared vision-capable.
    images: list[ImageInput] = field(default_factory=list, repr=False)


@dataclass
class ModelResponse:
    """Normalized provider response: never includes API keys."""

    text: str
    provider: str
    model: str
    mock: bool = False
    status: str = "ok"
    error: Optional[str] = None
    error_code: Optional[str] = None
    latency_ms: Optional[float] = None
    usage: Optional[dict[str, Any]] = None
    # REALUSE-CORR-001: a cut-off answer used to look finished. The raw reason
    # stays beside the flag because each provider names it differently.
    finish_reason: Optional[str] = None
    truncated: bool = False
    metadata: Optional[dict[str, Any]] = None

    def to_safe_dict(self) -> dict[str, Any]:
        data = asdict(self)
        from sai.models.secrets import scrub_secrets

        return scrub_secrets(data)


@dataclass
class ProviderStatus:
    provider: str
    enabled: bool
    configured: bool
    available: bool
    model: Optional[str] = None
    last_check: Optional[str] = None
    latency_ms: Optional[float] = None
    error_code: Optional[str] = None
    safe_message: Optional[str] = None
    capabilities: list[str] = field(default_factory=list)

    def to_safe_dict(self) -> dict[str, Any]:
        from sai.models.secrets import scrub_secrets

        return scrub_secrets(asdict(self))
