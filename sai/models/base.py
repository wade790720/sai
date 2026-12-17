"""Base ModelProvider contract."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Optional

from sai.models.schema import Capability, ModelRequest, ModelResponse, ProviderStatus


class ModelProvider(ABC):
    name: str = "base"
    capabilities: set[str] = {Capability.GENERAL.value}

    @abstractmethod
    def available(self) -> bool:
        """True if provider can accept work (typically: enabled + configured)."""

    def configured(self) -> bool:
        """True if credentials/config required for this provider are present."""
        return self.available()

    def enabled(self) -> bool:
        return True

    def declared_capabilities(self) -> list[str]:
        return sorted(self.capabilities)

    @abstractmethod
    def generate(self, prompt: str, **kwargs: Any) -> ModelResponse:
        ...

    #: RUNTIME-CHAT-003C: True only for adapters that put images on the wire.
    supports_images: bool = False
    #: Chat turns pass on_chunk only when this is true. Others return one block.
    supports_stream: bool = False

    def generate_request(self, request: ModelRequest, **kwargs: Any) -> ModelResponse:
        """Preferred entry. Adapters may override for system/max_tokens mapping."""
        if request.images and not self.supports_images:
            from sai.models.schema import ModelResponse, ProviderErrorCode

            return ModelResponse(text="", provider=self.name, model=str(kwargs.get("model") or getattr(self, "model", "")),
                                 status="error", error="this adapter cannot send images",
                                 error_code=ProviderErrorCode.VISION_UNSUPPORTED.value)
        merged = {**kwargs}
        if request.images:
            merged["images"] = request.images
        if request.temperature is not None:
            merged.setdefault("temperature", request.temperature)
        if request.max_tokens is not None:
            merged.setdefault("max_tokens", request.max_tokens)
        if request.system is not None:
            merged.setdefault("system", request.system)
        extra = (request.metadata or {}).get("extra_body")
        if isinstance(extra, dict) and extra:
            merged.setdefault("extra_body", extra)
        return self.generate(request.prompt, **merged)

    def status_snapshot(self, *, model: Optional[str] = None) -> ProviderStatus:
        configured = False
        available = False
        err = None
        try:
            configured = self.configured()
            available = self.available()
        except Exception as exc:
            from sai.models.secrets import redact

            err = redact(str(exc))
        return ProviderStatus(
            provider=self.name,
            enabled=self.enabled(),
            configured=configured,
            available=available,
            model=model,
            error_code=None if available else ("NOT_CONFIGURED" if not configured else "UNKNOWN"),
            safe_message=err,
            capabilities=self.declared_capabilities(),
        )
