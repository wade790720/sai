"""Provider-neutral model schemas (RUNTIME-001).

Provider SDK payloads must NOT leak into Sai Core — adapters translate.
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
    # RUNTIME-SETTINGS-002: an account out of allocation or money is neither a
    # bad key nor a flaky network. Collapsing them into AUTH_FAILED /
    # PROVIDER_ERROR sent people to rotate a key that was fine.
    QUOTA_EXHAUSTED = "QUOTA_EXHAUSTED"
    BILLING_REQUIRED = "BILLING_REQUIRED"
    INVALID_REQUEST = "INVALID_REQUEST"
    # RUNTIME-CHAT-003C: images were sent to a route that cannot see them. Never
    # a network call — refused before it (a text model may otherwise accept the
    # request and silently answer without the image; seen live on qwen-plus).
    VISION_UNSUPPORTED = "VISION_UNSUPPORTED"


# The ticket's canonical category names for the codes that predate it. One
# vocabulary on the wire (events already carry the old names); the UI shows
# the category.
ERROR_CATEGORY = {
    "INVALID_MODEL": "MODEL_UNAVAILABLE",
    "NETWORK": "NETWORK_ERROR",
    "TIMEOUT": "NETWORK_ERROR",
    "PROVIDER_ERROR": "PROVIDER_UNAVAILABLE",
    "MALFORMED": "INVALID_REQUEST",
}


def error_category(code: Optional[str]) -> Optional[str]:
    return ERROR_CATEGORY.get(code or "", code) if code else None


# Failures that may safely try another provider without marking degraded
TRANSIENT_ERRORS = {
    ProviderErrorCode.TIMEOUT,
    ProviderErrorCode.NETWORK,
    ProviderErrorCode.RATE_LIMITED,
    ProviderErrorCode.PROVIDER_ERROR,
    ProviderErrorCode.INVALID_REQUEST,
}

# Configuration / availability faults — fallback may preserve availability but MUST set degraded
CONFIGURATION_ERRORS = {
    ProviderErrorCode.NOT_CONFIGURED,
    ProviderErrorCode.AUTH_FAILED,
    ProviderErrorCode.INVALID_MODEL,
    ProviderErrorCode.QUOTA_EXHAUSTED,
    ProviderErrorCode.BILLING_REQUIRED,
}

# Backward-compatible alias used by older imports/tests
FALLBACKABLE_ERRORS = TRANSIENT_ERRORS | CONFIGURATION_ERRORS

# Never fallback
NO_FALLBACK_ERRORS = {
    ProviderErrorCode.MALFORMED,
}


# REALUSE-CORR-001: the output budget was a bare `or 512` inside SaiCore, and
# the UI never sends one, so 512 tokens was the real ceiling on every answer —
# a five-section reply stopped inside item one. Normalized here so one number
# governs every provider instead of a magic value per call site. Conservative
# on purpose: comfortably inside the output limit of every model Sai routes to.
DEFAULT_MAX_OUTPUT_TOKENS = 4096

# Provider-reported reasons that mean "the model was cut off", normalized
# across the OpenAI (`length`) and Anthropic (`max_tokens`) vocabularies.
TRUNCATION_FINISH_REASONS = frozenset({"length", "max_tokens", "MAX_TOKENS"})


def is_truncated_finish(finish_reason: Optional[str]) -> bool:
    """True when the provider stopped because it ran out of output budget.

    An unknown or absent reason is NOT truncation: a provider that omits the
    field must not make every answer look broken.
    """
    return bool(finish_reason) and str(finish_reason) in TRUNCATION_FINISH_REASONS


@dataclass(frozen=True)
class ImageInput:
    """A sanitized, bounded image for a vision-capable route (RUNTIME-CHAT-003C).
    Bytes only travel inside the provider call — never into metadata, events,
    logs or responses (repr hides them)."""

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
    """Normalized provider response — never includes API keys."""

    text: str
    provider: str
    model: str
    mock: bool = False
    status: str = "ok"  # ok | error | not_configured
    error: Optional[str] = None
    error_code: Optional[str] = None
    latency_ms: Optional[float] = None
    usage: Optional[dict[str, Any]] = None
    # REALUSE-CORR-001: every adapter used to read only the message content, so
    # an answer cut off by the output budget was indistinguishable from one
    # that finished. The raw reason is kept as well as the normalized flag,
    # because the vocabularies differ per provider and the raw value is what a
    # future reader will need when a new provider behaves differently.
    finish_reason: Optional[str] = None
    truncated: bool = False
    metadata: Optional[dict[str, Any]] = None

    def to_safe_dict(self) -> dict[str, Any]:
        data = asdict(self)
        # Defense in depth — scrub accidental secret leakage
        from sai.models.secrets import scrub_secrets

        return scrub_secrets(data)


@dataclass
class ProviderStatus:
    """Safe provider status for CLI / future Settings UI."""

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
