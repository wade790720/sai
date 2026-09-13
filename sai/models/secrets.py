"""Backend-only credential access for model providers.

Keys are read from environment (optionally via project .env).
Never log, serialize, or return raw key values.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Optional

_ENV_LOADED = False

# Patterns that look like API keys in free text
_SECRET_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"sk-proj-[A-Za-z0-9_\-]{8,}"),
]


def load_dotenv_once() -> None:
    """Load project `.env` into process env if python-dotenv is available."""
    global _ENV_LOADED
    if _ENV_LOADED:
        return
    _ENV_LOADED = True
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    try:
        from sai.paths import get_sai_root

        env_path = get_sai_root() / ".env"
    except Exception:  # noqa: BLE001
        env_path = Path(".env")
    if env_path.is_file():
        load_dotenv(env_path, override=False)


def get_api_key(env_name: str) -> Optional[str]:
    """Return API key from environment, or None if unset/empty."""
    load_dotenv_once()
    value = os.environ.get(env_name, "")
    value = value.strip()
    return value or None


def is_configured(env_name: str) -> bool:
    return get_api_key(env_name) is not None


def redact(text: str) -> str:
    """Remove plausible secret substrings from error / log text."""
    if not text:
        return text
    out = text
    for pat in _SECRET_PATTERNS:
        out = pat.sub("[REDACTED]", out)
    # Also redact known env values if present in process
    for env_name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "SAI_LOCAL_API_KEY"):
        key = os.environ.get(env_name, "").strip()
        if key and len(key) >= 8 and key in out:
            out = out.replace(key, "[REDACTED]")
    return out


def scrub_secrets(obj: Any) -> Any:
    """Recursively scrub strings that look like secrets."""
    if isinstance(obj, dict):
        return {
            k: scrub_secrets(v)
            for k, v in obj.items()
            if k.lower() not in {"api_key", "authorization", "token", "secret", "password"}
        }
    if isinstance(obj, list):
        return [scrub_secrets(x) for x in obj]
    if isinstance(obj, str):
        return redact(obj)
    return obj
