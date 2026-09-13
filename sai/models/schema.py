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


# Failures that may safely try another provider without marking degraded
TRANSIENT_ERRORS = {
    ProviderErrorCode.TIMEOUT,
    ProviderErrorCode.NETWORK,
    ProviderErrorCode.RATE_LIMITED,
    ProviderErrorCode.PROVIDER_ERROR,
}

# Configuration / availability faults — fallback may preserve availability but MUST set degraded
CONFIGURATION_ERRORS = {
    ProviderErrorCode.NOT_CONFIGURED,
    ProviderErrorCode.AUTH_FAILED,
    ProviderErrorCode.INVALID_MODEL,
}

# Backward-compatible alias used by older imports/tests
FALLBACKABLE_ERRORS = TRANSIENT_ERRORS | CONFIGURATION_ERRORS

# Never fallback
NO_FALLBACK_ERRORS = {
    ProviderErrorCode.MALFORMED,
}


@dataclass
class ModelRequest:
    """Provider-neutral generation request."""

    prompt: str
    system: Optional[str] = None
    capability: str = Capability.GENERAL.value
    temperature: Optional[float] = None
    max_tokens: Optional[int] = None
    metadata: dict[str, Any] = field(default_factory=dict)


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
