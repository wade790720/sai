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
    # PROVIDERS-FREE-TIER-001: free-tier OpenAI-compatible providers.
    ProviderKeySlot(
        id="nvidia",
        label="NVIDIA NIM",
        env="NVIDIA_API_KEY",
        tier="free",
        provider="nvidia",
        docs_url="https://build.nvidia.com/",
        note="Trial credits · data goes to NVIDIA (integrate.api.nvidia.com)",
    ),
    ProviderKeySlot(
        id="cerebras",
        label="Cerebras",
        env="CEREBRAS_API_KEY",
        tier="free",
        provider="cerebras",
        docs_url="https://cloud.cerebras.ai/",
        note="Free daily tokens · data goes to Cerebras (api.cerebras.ai)",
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
    "nvidia": "No usage API integrated; trial credits are shown on build.nvidia.com.",
    "cerebras": "No usage API integrated; the daily limit is shown in the Cerebras console.",
    "local_openai_compatible": "Local model — no provider quota.",
    "codex_subscription": "The plan's remaining allowance has no API; see ChatGPT settings → Usage.",
}

# id -> (label, kind) for providers with no key slot.
_CARD_META = {
    "local_openai_compatible": ("Local model", "local"),
    "codex_subscription": ("ChatGPT 訂閱（Codex）", "subscription"),
}
# Env switches that fix a provider on or off, so Settings cannot.
_ENABLED_FORCED_BY = {"codex_subscription": "SAI_CODEX_SUBSCRIPTION"}


def enabled_forced_by(router: Any, name: str) -> Optional[str]:
    return _ENABLED_FORCED_BY.get(name) if router.route_forced(name) else None

_SLOT_BY_PROVIDER = {s.provider: s for s in PROVIDER_KEY_SLOTS}


def billing(name: str) -> str:
    """How a provider bills: subscription, local, free or paid. Shown beside it in
    the chain list; routing reads it for the fallback default."""
    kind = _CARD_META.get(name, ("", "cloud"))[1]
    if kind in ("subscription", "local"):
        return kind
    slot = _SLOT_BY_PROVIDER.get(name)
    return "free" if slot is not None and slot.tier == "free" else "paid"


_ORDER = ("codex_subscription", "anthropic", "openai", "kimi", "groq", "qwen", "nvidia", "cerebras", "local_openai_compatible")


def _chain_view(
    router: Any, name: str, routes: list[dict[str, Any]], tracked: dict[str, Any]
) -> tuple[list[dict[str, Any]], Optional[dict[str, Any]]]:
    """MODEL-CHAIN-001: each configured chain of one provider, model by model,
    and the GENERAL model routing would call now ({model, position, length})."""
    from sai.models.schema import Capability

    cfg = ((router.config.get("providers") or {}).get(name) or {}).get("model_chain") or {}
    if not isinstance(cfg, dict) or not cfg:
        return [], None
    caps = [c.value for c in Capability if c.value in cfg or c is Capability.GENERAL]
    chains: list[dict[str, Any]] = []
    chain_next: Optional[dict[str, Any]] = None
    for cap in caps:
        models = router.model_chain(name, cap)
        rows: list[dict[str, Any]] = []
        in_use: Optional[int] = None
        for i, m in enumerate(models):
            route = next((r for r in routes if r["provider"] == name and r["model"] == m), None)
            state = router.quota_state(name, m) if len(models) > 1 else None
            usable = router.health.cooling(name, m) is None and state is None
            if usable and in_use is None:
                in_use = i
            t = tracked.get(m) or {}
            rows.append({
                "model": m,
                "first": i == 0,
                "health": route["health"] if route else "UNKNOWN",
                "cooldown_until": route["cooldown_until"] if route else None,
                "last_error_code": route["last_error_code"] if route else None,
                "quota_state": state,
                "percent_remaining": t.get("percent_remaining"),
                "expiration": t.get("expiration"),
            })
        if in_use is not None:
            rows[in_use]["in_use"] = True
        chains.append({"capability": cap, "models": rows})
        if cap == Capability.GENERAL.value and len(models) > 1 and in_use is not None:
            chain_next = {"model": models[in_use], "position": in_use + 1, "length": len(models)}
    return chains, chain_next


def control_view(router: Any) -> dict[str, Any]:
    """Everything the Settings page shows, from one call. Never a key: the
    credential appears as configured + the ···last4 hint that already existed."""
    import time

    from sai.models.route_health import _iso

    now = time.time()
    routes = router.health.snapshot()
    usage = router.usage.summary()
    cfg = router.config.get("providers", {})

    cards: list[dict[str, Any]] = []
    for name in router._owner_sorted(list(_ORDER)):
        p = router.providers.get(name)
        if p is None:
            continue
        slot = _SLOT_BY_PROVIDER.get(name)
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
        chains, chain_next = _chain_view(router, name, routes, tracked_models)
        label, kind = _CARD_META.get(name) or (slot.label if slot else name, "cloud")
        login_state = getattr(p, "login_state", None)
        cards.append(
            {
                "id": name,
                "label": label,
                "kind": kind,
                "billing": billing(name),
                "fallback": router.fallback_allowed(name),
                "configured": configured,
                "enabled": not router.route_disabled(name),
                "enabled_forced_by": enabled_forced_by(router, name),
                "login": (
                    {"state": login_state().value, "in_progress": bool(getattr(p, "login_in_progress", False))}
                    if callable(login_state)
                    else None
                ),
                "credential": (
                    {"env": slot.env, "hint": key_hint(slot.env), "docs_url": slot.docs_url,
                     # PROVIDERS-FREE-TIER-001: how many keys rotate (NAME, NAME_2 …); never the keys.
                     "key_count": getattr(p, "key_count", 1 if configured else 0),
                     "note": slot.note}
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
                # MODEL-CHAIN-001: [] when the provider has no model_chain.
                "model_chain": chains,
                "chain_next": chain_next,
            }
        )

    def predicted(c: dict[str, Any]) -> Optional[dict[str, Any]]:
        if not (c["configured"] and c["enabled"]):
            return None
        if c["chain_next"] is not None:  # a chain: the first model routing would call now
            nxt = c["chain_next"]
            return {"provider": c["id"], "model": nxt["model"], "chain_position": nxt["position"],
                    "chain_length": nxt["length"]}
        if any(ch["capability"] == "GENERAL" and len(ch["models"]) > 1 for ch in c["model_chain"]):
            return None  # every model of the chain is cooling down or near its baseline
        if c["health"] in ("BLOCKED", "DEGRADED"):
            return None
        return {"provider": c["id"], "model": c["model"]}

    # What the next ordinary request would try first: configured, on, not
    # cooling down, and allowed by the fallback rule. Predicted, not promised.
    usable = set(router._drop_no_fallback([c["id"] for c in cards]))
    next_route = next((r for r in (predicted(c) for c in cards if c["id"] in usable) if r is not None), None)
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
