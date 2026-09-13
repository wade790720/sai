#!/usr/bin/env python3
"""Developer smoke check for Sai model providers (RUNTIME-001).

Never prints API keys. Providers are checkable independently.

Usage:
  python scripts/check_models.py
  python scripts/check_models.py --provider anthropic
  python scripts/check_models.py --provider openai --live
  python scripts/check_models.py --live   # real minimal API calls when keys exist
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from sai.models import ModelRouter
from sai.models.secrets import load_dotenv_once, scrub_secrets


def _print_provider(name: str, info: dict[str, Any]) -> None:
    print(f"\n{name}")
    print(f"  enabled:     {info.get('enabled')}")
    print(f"  configured:  {'yes' if info.get('configured') else 'no'}")
    print(f"  model:       {info.get('model') or '—'}")
    print(f"  status:      {'available' if info.get('available') else 'unavailable'}")
    if info.get("latency_ms") is not None:
        print(f"  latency:     {info['latency_ms']:.0f} ms")
    if info.get("error_code"):
        print(f"  error_code:  {info['error_code']}")
    if info.get("safe_message"):
        print(f"  message:     {info['safe_message']}")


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
    parser.add_argument("--json", action="store_true", help="Machine-readable JSON output")
    args = parser.parse_args(argv)

    load_dotenv_once()
    router = ModelRouter()

    names = ["anthropic", "openai"] if args.provider == "all" else [args.provider]
    report: dict[str, Any] = {"live": args.live, "providers": {}}

    for name in names:
        provider = router.providers.get(name)
        if provider is None:
            info = {
                "enabled": False,
                "configured": False,
                "available": False,
                "model": None,
                "error_code": "NOT_CONFIGURED",
                "safe_message": "provider not registered",
            }
        elif args.live and hasattr(provider, "smoke_check"):
            if not provider.configured():
                info = provider.status_snapshot(model=getattr(provider, "model", None)).to_safe_dict()
                info["safe_message"] = info.get("safe_message") or "NOT_CONFIGURED"
            else:
                smoke = provider.smoke_check()
                info = {
                    "enabled": provider.enabled(),
                    "configured": True,
                    "available": smoke.status == "ok",
                    "model": smoke.model,
                    "latency_ms": smoke.latency_ms,
                    "error_code": smoke.error_code,
                    "safe_message": smoke.error,
                    "usage": smoke.usage,
                    "smoke_text": (smoke.text or "")[:80],
                }
        else:
            info = provider.status_snapshot(model=getattr(provider, "model", None)).to_safe_dict()

        report["providers"][name] = scrub_secrets(info)
        if not args.json:
            _print_provider(name, report["providers"][name])

    report = scrub_secrets(report)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print("\n(No credentials are printed. Use --live for real smoke when keys exist.)")

    # Exit 0 even if not configured — absence is informational, not process failure
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
