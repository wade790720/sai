#!/usr/bin/env python3
"""Developer smoke check for Sai model providers (RUNTIME-001 / RUNTIME-001V).

Never prints API keys. Providers are checkable independently.

Usage:
  python scripts/check_models.py
  python scripts/check_models.py --provider anthropic --live
  python scripts/check_models.py --live
  python scripts/check_models.py --live --router   # also smoke via ModelRouter
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from sai.models import ModelRequest, ModelRouter
from sai.models.secrets import load_dotenv_once, scrub_secrets

SMOKE_PROMPT = "Reply with exactly: SAI_OK"
EXPECTED = "SAI_OK"


def _ok_text(text: str) -> bool:
    return EXPECTED in (text or "").strip().upper().replace(" ", "") or EXPECTED in (text or "")


def _print_provider(name: str, info: dict[str, Any]) -> None:
    print(f"\n{name}")
    print(f"  enabled:       {info.get('enabled')}")
    print(f"  configured:    {'yes' if info.get('configured') else 'no'}")
    print(f"  model:         {info.get('model') or '—'}")
    if info.get("health_model"):
        print(f"  health_model:  {info.get('health_model')}")
    status = info.get("status") or ("available" if info.get("available") else "unavailable")
    print(f"  status:        {status}")
    if info.get("latency_ms") is not None:
        print(f"  latency:       {info['latency_ms']:.0f} ms")
    if info.get("usage") is not None:
        print(f"  usage:         {info['usage']}")
    if info.get("smoke_text") is not None:
        print(f"  smoke_text:    {info['smoke_text']!r}")
    if info.get("smoke_ok") is not None:
        print(f"  smoke_ok:      {info['smoke_ok']}")
    if info.get("error_code"):
        print(f"  error_code:    {info['error_code']}")
    if info.get("safe_message"):
        print(f"  message:       {info['safe_message']}")


def _live_provider(provider: Any) -> dict[str, Any]:
    if not provider.configured():
        info = provider.status_snapshot(model=getattr(provider, "model", None)).to_safe_dict()
        info["health_model"] = getattr(provider, "health_model", None)
        info["status"] = "NOT_CONFIGURED"
        info["smoke_ok"] = False
        return info

    smoke = provider.smoke_check()
    smoke_ok = smoke.status == "ok" and _ok_text(smoke.text or "")
    return scrub_secrets(
        {
            "enabled": provider.enabled(),
            "configured": True,
            "available": smoke_ok,
            "status": "available" if smoke_ok else (smoke.error_code or "ERROR"),
            "model": getattr(provider, "model", None),
            "health_model": getattr(provider, "health_model", None),
            "smoke_model": smoke.model,
            "latency_ms": smoke.latency_ms,
            "error_code": None if smoke_ok else smoke.error_code,
            "safe_message": None if smoke_ok else smoke.error,
            "usage": smoke.usage,
            "smoke_text": (smoke.text or "")[:80],
            "smoke_ok": smoke_ok,
        }
    )


def _router_smoke(router: ModelRouter, provider_name: str) -> dict[str, Any]:
    p = router.providers.get(provider_name)
    if p is None or not p.configured():
        return {"provider": provider_name, "ok": False, "error_code": "NOT_CONFIGURED"}
    health = getattr(p, "health_model", None) or getattr(p, "model", None)
    result = router.generate_request(
        ModelRequest(prompt=SMOKE_PROMPT, max_tokens=16),
        provider=provider_name,
        allow_fallback=False,
        model=health,
    )
    ok = result.status == "ok" and _ok_text(result.text or "")
    return scrub_secrets(
        {
            "provider": provider_name,
            "ok": ok,
            "via": "ModelRouter.generate_request",
            "preferred_provider": (result.metadata or {}).get("preferred_provider", provider_name),
            "final_provider": result.provider,
            "model": result.model or health,
            "latency_ms": result.latency_ms,
            "usage": result.usage,
            "smoke_text": (result.text or "")[:80],
            "error_code": None if ok else result.error_code,
            "safe_message": None if ok else result.error,
            "degraded": (result.metadata or {}).get("degraded", False),
        }
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check Sai model provider connectivity")
    parser.add_argument(
        "--provider",
        choices=["anthropic", "openai", "all"],
        default="all",
        help="Provider to check (default: all)",
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="Perform minimal real API smoke request when configured",
    )
    parser.add_argument(
        "--router",
        action="store_true",
        help="Also run provider-neutral ModelRouter smoke (implies --live)",
    )
    parser.add_argument("--json", action="store_true", help="Machine-readable JSON output")
    args = parser.parse_args(argv)
    if args.router:
        args.live = True

    load_dotenv_once()
    router = ModelRouter()

    names = ["anthropic", "openai"] if args.provider == "all" else [args.provider]
    report: dict[str, Any] = {"live": args.live, "providers": {}, "router": {}}

    for name in names:
        provider = router.providers.get(name)
        if provider is None:
            info = {
                "enabled": False,
                "configured": False,
                "available": False,
                "status": "NOT_CONFIGURED",
                "model": None,
                "error_code": "NOT_CONFIGURED",
                "safe_message": "provider not registered",
                "smoke_ok": False,
            }
        elif args.live:
            info = _live_provider(provider)
        else:
            info = provider.status_snapshot(model=getattr(provider, "model", None)).to_safe_dict()
            info["health_model"] = getattr(provider, "health_model", None)
            info["status"] = "configured" if info.get("configured") else "NOT_CONFIGURED"

        report["providers"][name] = scrub_secrets(info)
        if not args.json:
            _print_provider(name, report["providers"][name])

        if args.router and provider is not None:
            rinfo = _router_smoke(router, name)
            report["router"][name] = rinfo
            if not args.json:
                print(f"  router_smoke:  {'ok' if rinfo.get('ok') else 'FAIL'}")
                if rinfo.get("latency_ms") is not None:
                    print(f"  router_ms:     {rinfo['latency_ms']:.0f}")

    report = scrub_secrets(report)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print("\n(No credentials are printed.)")

    # Exit nonzero only when --live and a configured provider failed smoke
    if args.live:
        for name, info in report["providers"].items():
            if info.get("configured") and not info.get("smoke_ok"):
                return 1
            if args.router and name in report.get("router", {}):
                if info.get("configured") and not report["router"][name].get("ok"):
                    return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
