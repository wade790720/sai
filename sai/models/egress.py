"""Where the text of a model request goes, and whether it leaves this computer. The host decides, never the name."""

from __future__ import annotations

from typing import Any

from sai.models.base import LOOPBACK, host_of


def egress_host(router: Any, provider: str) -> str:
    """The host a provider's requests go to. A local provider sends nothing out."""
    if provider == "mock":
        return "local"
    if provider == "codex_subscription":
        # The Codex CLI opens the connection itself, so the provider has no base URL.
        return "chatgpt.com"
    p = (getattr(router, "providers", None) or {}).get(provider)
    base = getattr(p, "base_url", None)
    if not base and provider == "anthropic":
        from sai.models.providers.anthropic import ANTHROPIC_API_URL

        base = ANTHROPIC_API_URL
    return host_of(base)


def host_stays_here(provider: str | None, host: str | None) -> bool:
    """Text sent to this host stays on this computer. An unknown host is away."""
    return provider == "mock" or host in LOOPBACK


def stays_here(router: Any, provider: str | None) -> bool:
    return bool(provider) and host_stays_here(provider, egress_host(router, str(provider)))
