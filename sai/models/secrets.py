"""Backend-only credential access for model providers.

Precedence (RUNTIME-001V):
  1. process environment variables (always win)
  2. project `.env.local`
  3. project `.env` (optional convention)

Never log, serialize, or return raw key values.
Never overwrite an existing user's secret file from code.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Optional

_ENV_LOADED = False

_SECRET_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"sk-proj-[A-Za-z0-9_\-]{8,}"),
]


def _project_root() -> Path:
    try:
        from sai.paths import get_sai_root

        return get_sai_root()
    except Exception:  # noqa: BLE001
        return Path.cwd()


def load_dotenv_once(*, force: bool = False) -> None:
    """Load `.env` then `.env.local` without overriding existing process env."""
    global _ENV_LOADED
    if _ENV_LOADED and not force:
        return
    _ENV_LOADED = True
    try:
        from dotenv import dotenv_values
    except ImportError:
        return

    root = _project_root()
    merged: dict[str, str] = {}
    for name in (".env", ".env.local"):
        path = root / name
        if not path.is_file():
            continue
        values = dotenv_values(path) or {}
        for key, value in values.items():
            if key and value is not None:
                # Later file (.env.local) overwrites earlier (.env) in the merge map
                merged[str(key)] = str(value)

    for key, value in merged.items():
        # Process environment always wins
        if key in os.environ and os.environ.get(key, "") != "":
            continue
        os.environ[key] = value


def reset_dotenv_cache_for_tests() -> None:
    """Test helper — allow reload after env mutation."""
    global _ENV_LOADED
    _ENV_LOADED = False


def get_api_key(env_name: str) -> Optional[str]:
    """Return API key from environment (after dotenv merge), or None if unset/empty."""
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
