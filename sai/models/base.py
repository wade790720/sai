from __future__ import annotations

import os
import ssl
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, ClassVar
from urllib.parse import urlparse

import httpx

from sai.models.schema import Capability, ModelRequest, ModelResponse, ProviderStatus

#: The hosts that are this computer. Text sent to any other host leaves it, whatever the provider is called.
LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})


class CertificateFileError(httpx.TransportError):
    """The certificate file cannot be read, so nothing was sent."""


@dataclass(frozen=True)
class FileState:
    """What a file holds, or None when it cannot be opened. The content is compared and not hashed: for a file of
    240 KB a hash takes 0.1 ms and a comparison 0.006 ms."""

    path: str
    content: bytes | None = field(hash=False, repr=False)


def file_state(path: str | None) -> FileState | None:
    """What changes when a person repairs this file, also when only the access to it or its content changes."""
    if not path:
        return None
    try:
        with open(path, "rb") as file:
            return FileState(path, file.read())
    except OSError:
        return FileState(path, None)


def tls_context(trust_env: bool) -> ssl.SSLContext:
    """The TLS context that requests share. httpx loads the certificates again for each client and each proxy
    in the environment, and with OpenSSL 3 on Windows (Python 3.11 and up) one load takes over half a second.

    Call it where the request handles its errors: a certificate file that cannot be read raises CertificateFileError
    here. A failed load is not kept, and a changed SSL_CERT_FILE is loaded again, so a repaired file works at once."""
    return _load(trust_env, file_state(os.environ.get("SSL_CERT_FILE")) if trust_env else None)


@lru_cache(maxsize=4)
def _load(trust_env: bool, person_file: FileState | None) -> ssl.SSLContext:
    try:
        return httpx.create_ssl_context(trust_env=trust_env)
    except OSError as exc:
        which = "in SSL_CERT_FILE" if person_file else "of the certifi package"
        raise CertificateFileError(f"the certificate file {which} cannot be read: {exc}") from exc


def host_of(url: object) -> str:
    """The host that a request to this address goes to. An address that cannot be read has an "unknown" one."""
    try:
        return urlparse(str(url or "")).hostname or "unknown"
    except ValueError:
        return "unknown"


def client_options(url: object) -> dict[str, Any]:
    """httpx options for requests to this address. One to this computer never goes through a proxy from the
    environment, which may be elsewhere; https to it still reads the person's SSL_CERT_FILE."""
    away = host_of(url) not in LOOPBACK
    return {"trust_env": away, "verify": tls_context(away or str(url).startswith("https:"))}


def http_client(url: object, **kwargs: Any) -> httpx.Client:
    return httpx.Client(**client_options(url), **kwargs)


def configured_now(provider: Any) -> bool:
    """Whether a routing decision may use this provider. A provider with a login answers configured() from its
    last check, which can be missing or old, so routing asks signed_in(), which waits."""
    check = getattr(provider, "signed_in", None) or getattr(provider, "configured", None)
    return check is None or bool(check())


class ModelProvider(ABC):
    name: str = "base"
    capabilities: ClassVar[set[str]] = {Capability.GENERAL.value}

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
    #: True when generate() takes should_stop and ends a running call that does not stream.
    supports_stop: bool = False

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

    def status_snapshot(self, *, model: str | None = None) -> ProviderStatus:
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
