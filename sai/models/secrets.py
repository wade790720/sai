"""Backend-only credential access for model providers.

Precedence (RUNTIME-001V):
  1. process environment variables (always win)
  2. project `.env.local`
  3. project `.env` (optional convention)

Never log, serialize, or return raw key values.

RUNTIME-KEYS-001: the local runtime may write allowlisted keys into
`.env.local` when a person submits them in the localhost UI. Keys never go
into YAML, LOG, Knowledge, Templates or git-tracked files.
"""

from __future__ import annotations

import os
import re
import tempfile
import threading
from pathlib import Path
from typing import Any, Optional

_ENV_LOADED = False
_ENV_WRITE_LOCK = threading.RLock()


def _words(long_number: str) -> str:
    # No text fits two of the alternatives: an overlap would make the scan exponential.
    word = r"(?:[A-Z]?[a-z]{1,20}\d{0,4}|[A-Z]{0,20}\d{0,4}|" + long_number + ")"
    return word + r"(?:[_\-]" + word + r"){0,30}(?![A-Za-z0-9_\-])"


# The digits of a cut key look like a timestamp, so numbers of 5 to 14 digits are spared only after one of these
# whole words. Eight digits (a date) are also spared after other letters.
# "ask" is left out: in "=Ask-123456789" the A can belong to the text before a key.
_FILE_WORDS = "|".join(
    rf"(?<=[{w[0].upper()}{w[0]}]{w[1:]}-)(?<![A-Za-z0-9][{w[0].upper()}{w[0]}]{w[1:]}-)"
    for w in ("task", "subtask", "risk", "disk", "desk", "helpdesk", "mask", "flask", "kiosk", "asterisk")
)
# "risk-assessment" is not a key. A plain letter boundary would leak csk- keys and keys after an escape
# (JSON or URL), so only a tail of words after a letter is spared. The word limit keeps the scan linear.
_WORDS_AFTER_LETTER = (
    r"(?<=[A-Za-z]sk-)(?<!csk-)(?<!\\[a-z]sk-)(?<!%[0-9A-Fa-f]{2}sk-)"
    r"(?<!\\u[0-9A-Fa-f]{4}sk-)(?<!\\x[0-9A-Fa-f]{2}sk-)"
    + "(?:" + _words(r"\d{8}") + "|(?:" + _FILE_WORDS + ")" + _words(r"\d{5,14}") + ")"
)

# Ordinary text that starts like a Groq or Google key. A cut key can be all lowercase letters, so any
# word will not do: only fixed words after gsk_ and 1//, and a file name after papaya29 or himalaya29, are spared.
# The length limit keeps the scan linear.
_GSK_NAMES = r"(?:renderer|render_node|transform|rounded_rect)_[a-z_]{1,60}(?![A-Za-z0-9_\-])"
_AFTER_SLASHES = r"(?:completions|embeddings|responses|messages|denominator)(?![A-Za-z0-9_\-])"
_FILE_NAME = r"(?<=apaya29\.|alaya29\.)[a-z]{6,20}\.[a-z]{2,4}(?!\.*[A-Za-z0-9_\-])"

_SECRET_PATTERNS = [
    re.compile(r"sk-(?!" + _WORDS_AFTER_LETTER + r")[A-Za-z0-9_\-]{8,}"),
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"sk-proj-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"gsk_(?!" + _GSK_NAMES + r")[A-Za-z0-9_\-]{8,}"),
    re.compile(r"nvapi-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"tvly-[A-Za-z0-9_\-]{8,}"),
    # Google OAuth access / refresh tokens (LIVING-002B).
    re.compile(r"ya29\.(?!" + _FILE_NAME + r")[A-Za-z0-9_\-.]{8,}"),
    re.compile(r"1//(?!" + _AFTER_SLASHES + r")[A-Za-z0-9_\-]{8,}"),
]

_ANY_SECRET = re.compile("|".join(p.pattern for p in _SECRET_PATTERNS))

_REDACT_ENV_NAMES = (
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "SAI_LOCAL_API_KEY",
    "MOONSHOT_API_KEY",
    "KIMI_API_KEY",
    "GROQ_API_KEY",
    "OPENROUTER_API_KEY",
    "DASHSCOPE_API_KEY",
    "QWEN_API_KEY",
    "NVIDIA_API_KEY",
    "CEREBRAS_API_KEY",
    "GOOGLE_DRIVE_CLIENT_SECRET",
    "GOOGLE_DRIVE_REFRESH_TOKEN",
    "GOOGLE_DRIVE_API_KEY",
    "TAVILY_API_KEY",
    "BRAVE_SEARCH_API_KEY",
    "TYPESAFE_API_KEY",
    "GEMINI_API_KEY",
    "YOUTUBE_API_KEY",
    "NOTION_TOKEN",
)


def _project_root() -> Path:
    try:
        from sai.paths import get_sai_root

        return get_sai_root()
    except Exception:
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
                merged[str(key)] = str(value)

    for key, value in merged.items():
        if key in os.environ and os.environ.get(key, "") != "":
            continue
        os.environ[key] = value


def reset_dotenv_cache_for_tests() -> None:
    global _ENV_LOADED
    _ENV_LOADED = False


def get_api_key(env_name: str) -> Optional[str]:
    """Return API key from environment (after dotenv merge), or None if unset/empty."""
    load_dotenv_once()
    value = os.environ.get(env_name, "")
    value = value.strip()
    return value or None


MAX_EXTRA_KEYS = 9


def get_api_keys(env_name: str) -> list[str]:
    """Every key of one provider, in order: NAME, NAME_2, … NAME_9 (gaps skipped, duplicates dropped)."""
    out: list[str] = []
    for name in [env_name] + [f"{env_name}_{i}" for i in range(2, MAX_EXTRA_KEYS + 1)]:
        key = get_api_key(name)
        if key and key not in out:
            out.append(key)
    return out


def is_configured(env_name: str) -> bool:
    return get_api_key(env_name) is not None


def upsert_env_local(env_name: str, value: str) -> Path:
    """Upsert a single KEY=value into project `.env.local` and current process env.

    Does not print or return the secret value. Creates the file if missing.
    """
    with _ENV_WRITE_LOCK:
        return _upsert_env_local(env_name, value)


def remove_env_local(env_name: str) -> Path:
    """Drop KEY from project `.env.local` and the current process env (a revoked credential)."""
    with _ENV_WRITE_LOCK:
        return _upsert_env_local(env_name, None)


def _upsert_env_local(env_name: str, value: Optional[str]) -> Path:
    if not env_name or not re.fullmatch(r"[A-Z][A-Z0-9_]*", env_name):
        raise ValueError("invalid env name")
    if value is not None:
        value = value.strip()
        if not value:
            raise ValueError("empty secret rejected")
        if "\n" in value or "\r" in value:
            raise ValueError("secret value must be a single line")

    root = _project_root()
    path = root / ".env.local"
    lines: list[str] = []
    if path.is_file():
        lines = path.read_text(encoding="utf-8").splitlines()

    key_line = re.compile(rf"\s*(?:export\s+)?(?:{env_name}|'{env_name}')\s*=")
    replaced = False
    new_lines: list[str] = []
    for line in lines:
        if key_line.match(line):
            if value is not None:
                new_lines.append(f"{env_name}={value}")
            replaced = True
        else:
            new_lines.append(line)
    if not replaced and value is not None:
        if new_lines and new_lines[-1].strip() != "":
            new_lines.append("")
        new_lines.append(f"{env_name}={value}")

    # TRACK-A A7: a temp file in the same directory, then os.replace, so a crash
    # never leaves a truncated .env.local. mkstemp creates it owner-only before
    # the secret is written. Windows cannot replace a file that is still open.
    fd, name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=root)
    tmp = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write("\n".join(new_lines) + "\n")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    if value is None:
        os.environ.pop(env_name, None)
    else:
        os.environ[env_name] = value
    reset_dotenv_cache_for_tests()
    load_dotenv_once(force=True)
    return path


def _live_keys() -> list[str]:
    keys = []
    for base in _REDACT_ENV_NAMES:
        for env_name in [base] + [f"{base}_{i}" for i in range(2, MAX_EXTRA_KEYS + 1)]:
            key = os.environ.get(env_name, "").strip()
            if key and len(key) >= 8:
                keys.append(key)
    return keys


def _redact(text: str, keys: list[str]) -> str:
    if not text:
        return text
    out = text
    if _ANY_SECRET.search(out):
        for pat in _SECRET_PATTERNS:
            out = pat.sub("[REDACTED]", out)
    for key in keys:
        if key in out:
            out = out.replace(key, "[REDACTED]")
    return out


def redact(text: str) -> str:
    """Remove plausible secret substrings from error / log text."""
    return _redact(text, _live_keys()) if text else text


def _scrub(obj: Any, keys: list[str]) -> Any:
    if isinstance(obj, dict):
        return {
            k: _scrub(v, keys)
            for k, v in obj.items()
            if k.lower() not in {"api_key", "authorization", "token", "secret", "password"}
        }
    if isinstance(obj, list):
        return [_scrub(x, keys) for x in obj]
    if isinstance(obj, str):
        return _redact(obj, keys)
    return obj


def scrub_secrets(obj: Any) -> Any:
    """Recursively scrub strings that look like secrets."""
    return _scrub(obj, _live_keys())
