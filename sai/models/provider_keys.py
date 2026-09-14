"""Allowlisted provider API-key slots for local Workspace configuration.

UI may collect masked values and POST them to the local runtime only.
Values are written to `.env.local` — never YAML, LOG, Knowledge, or Templates.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

from sai.models.secrets import get_api_key, is_configured, upsert_env_local


@dataclass(frozen=True)
class ProviderKeySlot:
    id: str
    label: str
    env: str
    tier: str  # paid | free
    provider: str  # ModelRouter provider name
    docs_url: str
    note: str = ""


# Fixed slots for the Settings UI (do not invent additional secret sinks here)
PROVIDER_KEY_SLOTS: tuple[ProviderKeySlot, ...] = (
    ProviderKeySlot(
        id="openai",
        label="OpenAI",
        env="OPENAI_API_KEY",
        tier="paid",
        provider="openai",
        docs_url="https://platform.openai.com/api-keys",
        note="Pay-as-you-go API — not ChatGPT Plus",
    ),
    ProviderKeySlot(
        id="anthropic",
        label="Claude",
        env="ANTHROPIC_API_KEY",
        tier="paid",
        provider="anthropic",
        docs_url="https://console.anthropic.com/settings/keys",
        note="Anthropic API — not Claude Pro",
    ),
    ProviderKeySlot(
        id="kimi",
        label="Kimi K3",
        env="MOONSHOT_API_KEY",
        tier="free",
        provider="kimi",
        docs_url="https://platform.kimi.ai/",
        note="Moonshot OpenAI-compatible · model kimi-k3",
    ),
    ProviderKeySlot(
        id="llama4",
        label="Llama 4",
        env="GROQ_API_KEY",
        tier="free",
        provider="llama4",
        docs_url="https://console.groq.com/keys",
        note="Groq free tier · Llama 4 Scout",
    ),
    ProviderKeySlot(
        id="qwen",
        label="Qwen",
        env="DASHSCOPE_API_KEY",
        tier="free",
        provider="qwen",
        docs_url="https://bailian.console.aliyun.com/",
        note="DashScope intl OpenAI-compatible · qwen-plus (CN: set QWEN_BASE_URL)",
    ),
)

_SLOT_BY_ID = {s.id: s for s in PROVIDER_KEY_SLOTS}
_SLOT_BY_ENV = {s.env: s for s in PROVIDER_KEY_SLOTS}


def slot_for(id_or_env: str) -> Optional[ProviderKeySlot]:
    return _SLOT_BY_ID.get(id_or_env) or _SLOT_BY_ENV.get(id_or_env)


def key_hint(env_name: str) -> Optional[str]:
    """Return a non-secret hint like ···abcd (last 4), or None."""
    key = get_api_key(env_name)
    if not key or len(key) < 4:
        return None
    return f"···{key[-4:]}"


def list_key_status() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for slot in PROVIDER_KEY_SLOTS:
        out.append(
            {
                "id": slot.id,
                "label": slot.label,
                "env": slot.env,
                "tier": slot.tier,
                "provider": slot.provider,
                "docs_url": slot.docs_url,
                "note": slot.note,
                "configured": is_configured(slot.env),
                "hint": key_hint(slot.env),
            }
        )
    return out


def save_keys(updates: dict[str, str]) -> dict[str, Any]:
    """Write allowlisted keys to `.env.local`. Empty values are skipped (not cleared).

    `updates` keys may be slot id (`openai`) or env name (`OPENAI_API_KEY`).
    """
    written: list[str] = []
    skipped: list[str] = []
    unknown: list[str] = []

    for raw_key, raw_val in updates.items():
        slot = slot_for(str(raw_key))
        if slot is None:
            unknown.append(str(raw_key))
            continue
        value = (raw_val or "").strip()
        if not value:
            skipped.append(slot.id)
            continue
        # Reject accidental placeholders
        if value in {"••••", "****", "********", "<set>", "REDACTED"}:
            skipped.append(slot.id)
            continue
        upsert_env_local(slot.env, value)
        written.append(slot.id)

    return {
        "ok": True,
        "written": written,
        "skipped": skipped,
        "unknown": unknown,
        "providers": list_key_status(),
    }
