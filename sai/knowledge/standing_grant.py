"""Fold, pick and pause rules for the standing Library grant (ADR-134 points 1 to 5)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sai.jsonl_store import read_jsonl_safe
from sai.knowledge.workspace_store import WorkspaceKnowledgeError, default_workspace_root, safe_scope_dir
from sai.models.egress import egress_host, host_stays_here
from sai.models.provider_keys import billing

PURPOSE = "library_auto_growth"
PERIOD = timedelta(days=30)
#: In a source's metadata: the consent that was in force when its import began.
IMPORT_CONSENT = "import_consent"
#: Renew when this much of the current 30-day period is left, so one daily check writes one row.
RENEW_WITHIN = timedelta(days=29)
ASK = frozenset(
    {
        "AUTH_FAILED",
        "BILLING_REQUIRED",
        "signed_out",
        "key_removed",
        "invalid_chain",
        "engine_changed",
        "paid_became_first",
        "provider_changed",
    }
)


def fold_rows(rows: list[Any]) -> dict[str, dict[str, Any]]:
    """Latest grant per id. A renewed row extends expiry. A revoke wins whatever the order."""
    latest: dict[str, dict[str, Any]] = {}
    revoked: dict[str, str] = {}
    for row in rows:
        if not isinstance(row, dict) or not row.get("id"):
            continue
        key = str(row["id"])
        if row.get("type") == "renewed":
            base = latest.get(key)
            if base is None or base.get("purpose") != PURPOSE:
                continue
            latest[key] = {
                **base,
                "expires_at": row["expires_at"],
                "period_started_at": row.get("period_started_at") or row.get("at"),
                "renewed_at": row.get("at"),
                "at": row.get("at") or base.get("at"),
            }
        elif row.get("revoked_at") and key in latest:
            pass
        else:
            latest[key] = row
        if row.get("revoked_at"):
            revoked[key] = str(row["revoked_at"])
    for key, at in revoked.items():
        if key in latest:
            latest[key] = {**latest[key], "revoked_at": at}
    return latest


def fold_file(path: Any) -> dict[str, dict[str, Any]]:
    rows, _stats = read_jsonl_safe(path)
    return fold_rows(rows)


def newest(path: Any, workspace_id: str) -> dict[str, Any] | None:
    """The newest standing grant by its place in the file, revoked or not: two times can be in the wrong order when the
    clock went back. A revoke row wins whatever the order."""
    mine = [
        g for g in fold_file(path).values() if g.get("workspace_id") == workspace_id and g.get("purpose") == PURPOSE
    ]
    return mine[-1] if mine else None


def in_use(auto: Any) -> set[str]:
    """The sources in use now. The files count too: a stop can come before Knowledge has read a new one."""
    folder = safe_scope_dir(auto.core.knowledge.root, auto.library.workspace_id)
    start, end = "bundle.workspace.", ".yaml"
    runs = {path.name[len(start) : -len(end)] for path in folder.glob(f"{start}*{end}")}
    return {f"source.ingest.{run}" for run in runs}.union(auto.library._active_ids())


def stored_list(grant: dict[str, Any]) -> list[str] | None:
    """The older sources this grant names. None: it is from before `in_use`, or the field is damaged."""
    ids = grant.get("in_use")
    return ids if isinstance(ids, list) and all(isinstance(sid, str) for sid in ids) else None


def older_sources(auto: Any, grant: dict[str, Any]) -> list[str]:
    """The stored list. Without one, every source in use now counts as older, except those that came under this grant,
    so nothing is sent that the grant did not send before."""
    ids = stored_list(grant)
    return sorted(in_use(auto) - (auto._came(grant) or set())) if ids is None else ids


def public(grant: dict[str, Any]) -> dict[str, Any]:
    """The grant as an answer carries it, without what only this module reads."""
    return {k: v for k, v in grant.items() if k not in ("in_use", "consent")}


def consent_of(grant: dict[str, Any]) -> dict[str, Any]:
    """{id, include} of the consent the person gave. A grant that Sai wrote after a provider change goes on with the
    person's. One from before this field does not say what the person chose, so it counts as new sources only."""
    kept = grant.get("consent")
    if isinstance(kept, dict) and kept.get("id") and kept.get("include"):
        return kept
    by_sai = (grant.get("authorization") or {}).get("via") == "settings"
    return {"id": grant["id"], "include": "new" if by_sai else grant["include"]}


def _in_force(grant: dict[str, Any] | None) -> str | None:
    return None if grant is None or grant.get("revoked_at") else str(consent_of(grant)["id"])


def consent_id(auto: Any) -> str | None:
    """The consent in force now. An import reads it before its first step and keeps it (IMPORT_CONSENT)."""
    return _in_force(auto.grant())


def consent_on_file(workspace_id: str) -> str | None:
    """`consent_id` for an import from the command line, where no Sai runs. A scope id that names no
    folder of ours has none: the activation refuses it."""
    try:
        folder = safe_scope_dir(default_workspace_root(), workspace_id) / "library"
    except WorkspaceKnowledgeError:
        return None
    return _in_force(newest(folder / "grants.jsonl", workspace_id))


def held(auto: Any, grant: dict[str, Any], source_ids: list[str]) -> set[str]:
    """Those the person left out with new sources only: their import did not begin under this consent, or does not say
    so. Every source comes from an import (run_ingestion), so none is held for want of one."""
    consent = consent_of(grant)
    if consent["include"] != "new":
        return set()
    metas = {sid: getattr(auto.library._find_source(sid), "metadata", None) or {} for sid in source_ids}
    return {sid for sid, meta in metas.items() if meta.get(IMPORT_CONSENT) != consent["id"]}


def same_consent(auto: Any, grant: dict[str, Any]) -> tuple[set[str], str]:
    """The grants of this grant's consent, and when the person gave it. After a provider change there are several."""
    consent = consent_of(grant)["id"]
    grants = {key: g for key, g in fold_file(auto.jobs.grants_file).items() if g.get("purpose") == PURPOSE}
    first = grants.get(consent, grant)
    given = str((first.get("authorization") or {}).get("at") or first.get("at") or "")
    return {grant["id"], *(key for key, g in grants.items() if consent_of(g)["id"] == consent)}, given


def sent_before(auto: Any, grant: dict[str, Any], sent_under: str) -> bool:
    """Whether the person, with new sources only, left out what went out under the grant `sent_under`. A grant that
    Sai wrote belongs to the same consent. One that is not in the file counts as another consent."""
    now, then = consent_of(grant), fold_file(auto.jobs.grants_file).get(sent_under)
    return now["include"] == "new" and (then is None or consent_of(then)["id"] != now["id"])


def list_in_use(auto: Any) -> None:
    """Gives a grant without a usable list one, once."""
    with auto._locked(), auto.jobs._lock:
        grant = auto.grant()
        if grant is None or grant.get("revoked_at") or stored_list(grant) is not None:
            return
        auto.jobs._append(auto.jobs.grants_file, {**grant, "in_use": older_sources(auto, grant)})


def pay_per_use(provider: str | None) -> bool:
    return provider is not None and billing(provider) == "paid"


def _models(router: Any, provider: str) -> list[str]:
    from sai.models.provider_chain import provider_chain
    from sai.models.schema import Capability

    growth = provider_chain(router, provider, Capability.KNOWLEDGE_EXTRACTION.value)
    refine = provider_chain(router, provider, Capability.FAST.value)
    names = list(dict.fromkeys([*growth, *refine]))
    if names:
        return names
    model = getattr((getattr(router, "providers", None) or {}).get(provider), "model", None)
    return [str(model)] if model else [""]


def _lasting_refusal(router: Any, provider: str) -> str | None:
    health = getattr(router, "health", None)
    if health is None:
        return None
    mark = health.key_mark(provider) if hasattr(health, "key_mark") else None
    code = getattr(mark, "last_error_code", None) if mark is not None else None
    if code in ("AUTH_FAILED", "BILLING_REQUIRED"):
        return str(code)
    models = _models(router, provider)
    codes = []
    for model in models:
        state = health.get(provider, model) if hasattr(health, "get") else None
        codes.append(getattr(state, "last_error_code", None) if state is not None else None)
    if models and all(c == "INVALID_MODEL" for c in codes):
        return "invalid_chain"
    if any(c in ("AUTH_FAILED", "BILLING_REQUIRED") for c in codes) and all(
        c in ("AUTH_FAILED", "BILLING_REQUIRED", "INVALID_MODEL") for c in codes
    ):
        for item in codes:
            if item == "AUTH_FAILED" or item == "BILLING_REQUIRED":
                return str(item)
    return None


def first_standing_provider(router: Any, *, prefer_mock: bool = False, wait: bool = False) -> str | None:
    """First Settings-order provider that can take the grant. Cooling still counts as first. `wait` as in
    ModelRouter.eligible_providers."""
    if router is None:
        return None
    names: list[str] = []
    if hasattr(router, "eligible_providers"):
        found = router.eligible_providers(wait=wait) or []
        names = [str(name) for name in found]
    elif hasattr(router, "providers"):
        names = [str(name) for name in router.providers]
    for name in names:
        if name == "mock" and not prefer_mock:
            continue
        if _lasting_refusal(router, name):
            continue
        return name
    if prefer_mock and "mock" in (getattr(router, "providers", None) or {}):
        available = getattr(router, "provider_available", None)
        if not callable(available) or available("mock"):
            return "mock"
    return None


def shown_grant(grant: dict[str, Any], used_tokens: int) -> dict[str, Any]:
    """The grant as Settings shows it."""
    local = host_stays_here(grant["provider"], grant["egress_host"])
    return {**public(grant), "used_tokens": used_tokens, "local": local}


def grant_ask(router: Any, grant: dict[str, Any], *, prefer_mock: bool = False) -> str | None:
    """Why the standing grant must stop and ask, or None."""
    provider = grant["provider"]
    if router is None:
        return "no_model"
    engine = (getattr(router, "providers", None) or {}).get(provider)
    if engine is None:
        return "key_removed"
    if provider == "codex_subscription":
        login = getattr(engine, "login_state", None)
        state = login() if callable(login) else None
        signed = getattr(state, "value", state)
        if signed in ("SIGNED_OUT", "signed_out"):
            return "signed_out"
    if hasattr(router, "route_disabled") and router.route_disabled(provider):
        return "provider_changed"
    eligible = None
    if hasattr(router, "eligible_providers"):
        eligible = list(router.eligible_providers() or [])
    if eligible is not None and provider not in eligible:
        configured = getattr(engine, "configured", None)
        if callable(configured) and not configured():
            return "key_removed"
        if not first_standing_provider(router, prefer_mock=prefer_mock):
            return "no_model"
        return "provider_changed"
    if egress_host(router, provider) != grant["egress_host"]:
        return "engine_changed"
    lasting = _lasting_refusal(router, provider)
    if lasting == "invalid_chain":
        return "invalid_chain"
    if lasting:
        return lasting
    first = first_standing_provider(router, prefer_mock=prefer_mock)
    if first and first != provider:
        if pay_per_use(first) and not pay_per_use(provider):
            return "paid_became_first"
        return "provider_changed"
    return None


def period_start(grant: dict[str, Any]) -> str:
    return str(grant.get("period_started_at") or (grant.get("authorization") or {}).get("at") or grant.get("at") or "")


def used_in_period(rows: list[dict[str, Any]], grant: dict[str, Any]) -> int:
    """The tokens these rows of auto_growth.jsonl spent in the current period of this grant. A send names its period.
    One from before that field counts from the first row of the period on, whatever its own time says."""
    start = period_start(grant)
    begun = start == (grant.get("authorization") or {}).get("at")  # never renewed: every send of the grant counts
    sends: dict[str, int] = {}
    used = 0
    for row in rows:
        kind, key = row.get("type"), str(row.get("id") or "")
        begun = begun or str(row.get("at") or "") >= start
        if kind == "send" and row.get("grant_id") == grant["id"]:
            if row["period"] == start if "period" in row else begun:
                sends[key] = int(row["tokens"])
                used += sends[key]
        elif kind == "settle" and key in sends:
            used += int(row["tokens"]) - sends.pop(key)
    return used


def should_renew(grant: dict[str, Any], *, now: datetime | None = None) -> bool:
    if grant.get("revoked_at"):
        return False
    now = now or datetime.now(timezone.utc)
    expires = datetime.fromisoformat(grant["expires_at"])
    left = expires - now
    return timedelta(0) < left <= RENEW_WITHIN


def renewed_row(grant: dict[str, Any], *, now: datetime | None = None) -> dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    expires = datetime.fromisoformat(grant["expires_at"])
    return {
        "id": grant["id"],
        "v": grant.get("v", 1),
        "type": "renewed",
        "purpose": PURPOSE,
        "workspace_id": grant["workspace_id"],
        "expires_at": (expires + PERIOD).isoformat(),
        "period_started_at": now.isoformat(),
        "at": now.isoformat(),
    }
