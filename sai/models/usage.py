"""Sai-observed usage (RUNTIME-SETTINGS-002).

What Sai itself saw in inference responses — request counts and the token
figures each provider returned. It is NOT the provider account's total: other
apps share the key, and nothing here knows the account's allocation. The UI
labels it "Sai observed" for that reason, and never turns it into a percentage
unless the user configured a SAI_TRACKED quota (RUNTIME-SETTINGS-002.4).

Token formula for SAI_TRACKED consumption (RUNTIME-SETTINGS-002.4.1):
  prefer provider total_tokens when present and trustworthy
  else input_tokens + output_tokens
Never add cached_tokens again — for OpenAI-compatible / Qwen, cached is a
subset of prompt/input. cached_tokens stays on the row for diagnostics only.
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


def row_consumption(row: dict[str, Any]) -> int:
    """Tokens Sai counts toward a SAI_TRACKED quota for one observed row.

    Prefer stored total_tokens; otherwise input + output. Never + cached_tokens.
    """
    total = _as_nonneg_int(row.get("total_tokens"))
    if total is not None:
        return total
    return int(row.get("input_tokens") or 0) + int(row.get("output_tokens") or 0)


def estimate_sai_tracked(
    *,
    total: int,
    baseline_used: int,
    observed_since_baseline: int,
    label: str = "免費額度",
    baseline_at: Optional[str] = None,
    expiration: Optional[str] = None,
) -> dict[str, Any]:
    """Estimate remaining from user baseline + Sai observations after baseline_at.

    estimated_used = baseline_used + observed_since_baseline
    Observations at/before baseline_at must already be reflected in baseline_used
    (recalibration sets baseline_at=now so prior rows are not counted again).
    """
    total_i = max(0, int(total))
    baseline_i = max(0, int(baseline_used))
    since_i = max(0, int(observed_since_baseline))
    estimated_used = baseline_i + since_i
    remaining = total_i - estimated_used
    if total_i <= 0:
        pct = 0.0
    else:
        pct = max(0.0, min(100.0, (remaining / total_i) * 100.0))
    return {
        "source": "SAI_TRACKED",
        "label": label or "免費額度",
        "total": total_i,
        "baseline_used": baseline_i,
        "baseline_at": baseline_at,
        "expiration": expiration,
        "observed_since_baseline": since_i,
        "estimated_used": estimated_used,
        "estimated_remaining": remaining,
        "percent_remaining": round(pct, 1),
        "exhausted": remaining <= 0,
    }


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

    def tokens_since(self, provider: str, model: str, since: Optional[str]) -> int:
        """Sum consumption for (provider, model) with at >= since (ISO compare).

        Rows strictly before baseline_at are excluded so recalibration does not
        double-count tokens already folded into baseline_used.
        """
        total = 0
        for r in self._rows:
            if r.get("provider") != provider or r.get("model") != model:
                continue
            at = str(r.get("at") or "")
            if since and at < since:
                continue
            total += row_consumption(r)
        return total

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
