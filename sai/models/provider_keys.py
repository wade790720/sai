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
        id="groq",
        label="Groq",
        env="GROQ_API_KEY",
        tier="free",
        provider="groq",
        docs_url="https://console.groq.com/keys",
        note="Groq free tier · open models (gpt-oss, Qwen …)",
    ),
    ProviderKeySlot(
        id="qwen",
        label="Qwen",
        env="DASHSCOPE_API_KEY",
        tier="free",
        provider="qwen",
        docs_url="https://home.qwencloud.com/",
        note="DashScope intl OpenAI-compatible (CN: set QWEN_BASE_URL)",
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


# --- Provider Control Center (RUNTIME-SETTINGS-002) -------------------------

# What each provider's authoritative usage would need, and why Sai does not
# show it. Stated rather than guessed: no bar is drawn without a denominator.
_USAGE_CAPABILITY = {
    "openai": "Organization Usage/Costs API requires an admin key; Sai holds an inference key only.",
    "anthropic": "Usage & Cost Admin API requires an Admin API key; Sai holds an inference key only.",
    "qwen": "No documented API returns remaining free-tier allocation per key/model; see the console.",
    "kimi": "No usage API integrated.",
    "groq": "No usage API integrated.",
    "local_openai_compatible": "Local model — no provider quota.",
}

_LOCAL = {"local_openai_compatible"}
_ORDER = ("anthropic", "openai", "kimi", "groq", "qwen", "local_openai_compatible")


def control_view(router: Any) -> dict[str, Any]:
    """Everything the Settings page shows, from one call. Never a key: the
    credential appears as configured + the ···last4 hint that already existed."""
    import time

    from sai.models.route_health import _iso

    now = time.time()
    routes = router.health.snapshot()
    usage = router.usage.summary()
    cfg = router.config.get("providers", {})
    slots = {s.provider: s for s in PROVIDER_KEY_SLOTS}

    cards: list[dict[str, Any]] = []
    for name in _ORDER:
        p = router.providers.get(name)
        if p is None:
            continue
        slot = slots.get(name)
        model = getattr(p, "model", None)
        src = router.model_sources.get(name) or {}
        source = router.model_source(name)
        configured = bool(p.configured()) if hasattr(p, "configured") else True
        current = next((r for r in routes if r["provider"] == name and r["model"] == model), None)
        health = current["health"] if current else "UNKNOWN"
        if not configured:
            health = "NOT_CONFIGURED"
        model_s = str(model or "")
        tracked_models: dict[str, Any] = {}
        raw_quotas = (router.settings.get(name).get("quotas") or {})
        if isinstance(raw_quotas, dict):
            from sai.models.usage import estimate_sai_tracked

            for qm, qcfg in raw_quotas.items():
                if not isinstance(qcfg, dict) or int(qcfg.get("total") or 0) <= 0:
                    continue
                since = router.usage.tokens_since(name, str(qm), qcfg.get("baseline_at"))
                tracked_models[str(qm)] = estimate_sai_tracked(
                    total=int(qcfg["total"]),
                    baseline_used=int(qcfg.get("baseline_used") or 0),
                    observed_since_baseline=since,
                    label=str(qcfg.get("label") or "免費額度"),
                    baseline_at=qcfg.get("baseline_at"),
                    expiration=qcfg.get("expiration"),
                )
                # MODEL-CHAIN-001: "EXPIRED" / "NEARLY_USED" / None, the same test routing uses.
                tracked_models[str(qm)]["window"] = qcfg.get("window")
                tracked_models[str(qm)]["quota_state"] = router.quota_state(name, str(qm))
        tracked = tracked_models.get(model_s)
        cards.append(
            {
                "id": name,
                "label": slot.label if slot else "Local model",
                "kind": "local" if name in _LOCAL else "cloud",
                "configured": configured,
                "enabled": not router.route_disabled(name),
                "credential": (
                    {"env": slot.env, "hint": key_hint(slot.env), "docs_url": slot.docs_url}
                    if slot
                    else None
                ),
                "model": model,
                "model_source": source,
                "env_var": src.get("env_var"),
                "env_model": src.get("env_model"),
                "config_model": src.get("config_model"),
                # Settings beat the environment; say so instead of hiding it.
                "env_overridden": source == "settings"
                and bool(src.get("env_model"))
                and src.get("env_model") != model,
                "endpoint": getattr(p, "base_url", None),
                "known_models": list((cfg.get(name) or {}).get("known_models") or []),
                "health": health,
                "route": current,
                "other_routes": [
                    r for r in routes if r["provider"] == name and r["model"] != model
                ],
                "usage_observed": [u for u in usage if u["provider"] == name],
                "usage_provider_reported": None,
                "usage_tracked": tracked,
                "usage_tracked_models": tracked_models,
                "usage_capability": _USAGE_CAPABILITY.get(name, "No usage API integrated."),
            }
        )

    # What the next ordinary request would try first: configured, on, and
    # not cooling down. Predicted, not promised — a live call can still fail.
    next_route = next(
        (
            {"provider": c["id"], "model": c["model"]}
            for c in cards
            if c["configured"] and c["enabled"] and c["health"] not in ("BLOCKED", "DEGRADED")
        ),
        None,
    )
    last = router.last_success
    return {
        "active": (
            {**last, "at": _iso(last["at"])} if last else None
        ),
        "next_route": next_route,
        "fallback_order": [c["id"] for c in cards],
        "unavailable_routes": sum(
            1 for c in cards if c["enabled"] and c["health"] in ("BLOCKED", "DEGRADED")
        ),
        "providers": cards,
        "generated_at": _iso(now),
    }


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
