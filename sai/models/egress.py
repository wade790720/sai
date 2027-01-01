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


def host_moved(router: Any, agreed: dict[str, Any]) -> bool:
    """Whether the service of `agreed`, a preview or a grant, answers on another host than the person agreed to.
    A job asks this before each call: the address can change while it runs."""
    return bool(egress_host(router, agreed["provider"]) != agreed["egress_host"])


class HostMoved(RuntimeError):
    """No request leaves: the service answers on another host than the person agreed to."""


class OnAgreedHosts:
    """A router for one run that sends only to these services, {provider: host}, each while it is on its host."""

    def __init__(self, router: Any, hosts: dict[str, str]) -> None:
        self._router, self._hosts = router, hosts

    def __getattr__(self, name: str) -> Any:
        return getattr(self._router, name)

    def generate_request(self, request: Any, *, provider: str, **kwargs: Any) -> Any:
        if host_moved(self._router, {"provider": provider, "egress_host": self._hosts.get(provider)}):
            raise HostMoved
        return self._router.generate_request(request, provider=provider, **kwargs)


def host_stays_here(provider: str | None, host: str | None) -> bool:
    """Text sent to this host stays on this computer. An unknown host is away."""
    return provider == "mock" or host in LOOPBACK


def stays_here(router: Any, provider: str | None) -> bool:
    return bool(provider) and host_stays_here(provider, egress_host(router, str(provider)))
