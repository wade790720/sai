"""Sai-observed usage (RUNTIME-SETTINGS-002).

What Sai itself saw in inference responses — request counts and the token
figures each provider returned. It is NOT the provider account's total: other
apps share the key, and nothing here knows the account's allocation. The UI
labels it "Sai observed" for that reason, and never turns it into a percentage.

For OpenAI-compatible / Qwen, cached_tokens is a subset of prompt/input, so a
total is never input + output + cached. The row keeps it for diagnostics only.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from sai.jsonl_store import append_jsonl_line, read_jsonl_safe
from sai.vocabulary import DEFAULT_WORKSPACE_ID


def default_path() -> Path:
    from sai.paths import get_data_dir

    return get_data_dir() / "usage" / "observed.jsonl"


def _as_nonneg_int(value: Any) -> Optional[int]:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        n = int(value)
        return n if n >= 0 else None
    return None


def normalize_usage(usage: Optional[dict[str, Any]]) -> tuple[int, int, int]:
    """(input, output, cached) across the three shapes Sai receives:
    Responses API, Anthropic Messages, Chat Completions."""
    u = usage or {}

    def n(*keys: str) -> int:
        for k in keys:
            v = _as_nonneg_int(u.get(k))
            if v is not None:
                return v
        return 0

    details = u.get("input_tokens_details") or u.get("prompt_tokens_details") or {}
    cached = details.get("cached_tokens") if isinstance(details, dict) else None
    cached_n = _as_nonneg_int(cached)
    if cached_n is None:
        cached_n = n("cache_read_input_tokens")
    return n("input_tokens", "prompt_tokens"), n("output_tokens", "completion_tokens"), int(cached_n)


def normalize_total_tokens(usage: Optional[dict[str, Any]]) -> Optional[int]:
    """Provider-reported total when present (Chat Completions / Responses)."""
    u = usage or {}
    return _as_nonneg_int(u.get("total_tokens"))


class UsageLedger:
    """Append-only. `path=None` keeps it in memory."""

    def __init__(self, path: Optional[Path] = None, *, workspace_id: str = DEFAULT_WORKSPACE_ID) -> None:
        self.path = path
        self.workspace_id = workspace_id
        self._rows: list[dict[str, Any]] = []
        if path is not None:
            # Per-line decode: a torn multibyte tail must not fail the whole load.
            self._rows, _ = read_jsonl_safe(path)
            for r in self._rows:  # rows written before stamping belong to the local Workspace; the file is not rewritten
                r.setdefault("workspace_id", DEFAULT_WORKSPACE_ID)

    def record(self, provider: str, model: str, usage: Optional[dict[str, Any]]) -> None:
        inp, out, cached = normalize_usage(usage)
        total = normalize_total_tokens(usage)
        row: dict[str, Any] = {
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "workspace_id": self.workspace_id,
            "provider": provider,
            "model": model,
            "input_tokens": inp,
            "output_tokens": out,
            "cached_tokens": cached,
            "usage_reported": bool(usage),
        }
        if total is not None:
            row["total_tokens"] = total
        self._rows.append(row)
        if self.path is not None:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                append_jsonl_line(self.path, json.dumps(row))
            except OSError:
                pass  # accounting must never fail an answer

    def summary(self) -> list[dict[str, Any]]:
        by: dict[tuple[str, str], dict[str, Any]] = {}
        for r in self._rows:
            key = (r["provider"], r["model"])
            s = by.setdefault(
                key,
                {
                    "provider": key[0],
                    "model": key[1],
                    "requests": 0,
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "cached_tokens": 0,
                    "first_at": r["at"],
                    "last_at": r["at"],
                },
            )
            s["requests"] += 1
            for k in ("input_tokens", "output_tokens", "cached_tokens"):
                s[k] += int(r.get(k) or 0)
            s["last_at"] = r["at"]
        return list(by.values())
