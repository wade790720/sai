"""Live model lists for the Settings picker (RUNTIME-SETTINGS-GROQ-001).

A hardcoded `known_models` list goes stale the day a provider retires a
model (live: Groq dropped Llama 4 Scout, and the picker kept offering it).
The picker now asks the provider's own `/models` with the configured key,
keeps only chat models, caches the answer briefly, and falls back to the
config list — saying which one it is showing.
"""

from __future__ import annotations

import re
import threading
import time
from typing import Any

import httpx

CACHE_S = 600.0

#: Not chat models: speech, TTS, safety classifiers, embeddings, images.
#: ponytail: id heuristic — providers expose no uniform "chat" flag.
_NOT_CHAT = re.compile(
    r"whisper|tts|orpheus|playai|prompt-guard|safeguard|llama-guard|embed|moderation|rerank|"
    r"dall-e|gpt-image|image|wanx|audio|transcribe|realtime|search-preview",
    re.I,
)
ANTHROPIC_MODELS_URL = "https://api.anthropic.com/v1/models"


class CatalogError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _key(provider: Any) -> str:
    resolve = getattr(provider, "_resolve_key", None)
    return str((resolve() if callable(resolve) else getattr(provider, "api_key", "")) or "")


def fetch_models(provider: Any, *, timeout: float = 8.0) -> list[str]:
    """Chat model ids the provider says this key can use. Raises CatalogError."""
    lister = getattr(provider, "list_models", None)
    if callable(lister):  # a CLI provider lists its own models; it has no key or /models URL
        return lister()
    key = _key(provider)
    if not key:
        raise CatalogError("NOT_CONFIGURED")
    if getattr(provider, "name", "") == "anthropic":
        url, headers = ANTHROPIC_MODELS_URL, {"x-api-key": key, "anthropic-version": "2023-06-01"}
    else:
        url, headers = f"{provider.base_url}/models", {"Authorization": f"Bearer {key}"}
    try:
        r = httpx.get(url, headers=headers, timeout=timeout, params={"limit": 200})
    except httpx.HTTPError:
        raise CatalogError("UNREACHABLE") from None
    if r.status_code in (401, 403):
        raise CatalogError("AUTH_FAILED")
    if r.status_code >= 400:
        raise CatalogError(f"HTTP_{r.status_code}")
    try:
        rows = r.json().get("data") or []
    except ValueError:
        raise CatalogError("BAD_RESPONSE") from None
    ids = {str(m.get("id")) for m in rows if isinstance(m, dict) and m.get("id") and m.get("active", True)}
    return sorted(i for i in ids if not _NOT_CHAT.search(i))


class ModelCatalog:
    def __init__(self) -> None:
        self._cache: dict[str, tuple[float, list[str]]] = {}
        self._lock = threading.Lock()

    def view(self, name: str, provider: Any, config_models: list[str], *, refresh: bool = False) -> dict[str, Any]:
        """{models, source: live|config, current_model, current_listed, error}."""
        current = str(getattr(provider, "model", "") or "")
        with self._lock:
            hit = self._cache.get(name)
        error = None
        if hit and not refresh and time.monotonic() - hit[0] < CACHE_S:
            models, source = hit[1], "live"
        else:
            try:
                models, source = fetch_models(provider), "live"
                with self._lock:
                    self._cache[name] = (time.monotonic(), models)
            except CatalogError as exc:
                models, source, error = list(config_models), "config", exc.code
        return {
            "provider": name,
            "models": models,
            "source": source,
            "current_model": current,
            # live list without the configured model = the provider no longer serves it;
            # "" (the CLI's own default) is never in a list
            "current_listed": current in models if source == "live" and current else None,
            "error": error,
        }


__all__ = ["CatalogError", "ModelCatalog", "fetch_models"]
