"""Sai doctor: non-fatal environment checks."""

from __future__ import annotations

import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import Any

from sai.paths import ensure_data_dirs, get_sai_root, load_models_config, load_permissions_config, load_sai_config


def _check(name: str, status: str, detail: str = "") -> dict[str, str]:
    return {"name": name, "status": status, "detail": detail}


def run_doctor() -> dict[str, Any]:
    checks: list[dict[str, str]] = []
    root = get_sai_root()

    checks.append(_check("Python", "ok", sys.version.split()[0]))

    git = shutil.which("git")
    checks.append(_check("Git", "ok" if git else "warn", git or "not found"))

    checks.append(
        _check("Hermes", "warn", "ignored for v0.1 - out of scope, not a blocker")
    )

    required = [
        root / "config",
        root / "sai",
        root / "data" / "memory",
        root / "data" / "logs",
        root / "scripts",
        root / "tests",
    ]
    ensure_data_dirs()
    missing = [str(p) for p in required if not p.exists()]
    checks.append(
        _check(
            "Project directories",
            "ok" if not missing else "fail",
            "all present" if not missing else f"missing: {missing}",
        )
    )

    try:
        perms = load_permissions_config()
        checks.append(_check("Permissions", "ok" if perms else "warn", "loaded" if perms else "empty"))
    except Exception as exc:
        checks.append(_check("Permissions", "fail", str(exc)))

    try:
        db = root / "data" / "memory" / "sai_memory.db"
        db.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(db))
        conn.execute("SELECT 1")
        conn.close()
        checks.append(_check("SQLite", "ok", str(db)))
    except Exception as exc:
        checks.append(_check("SQLite", "fail", str(exc)))

    try:
        from sai.models import ModelRouter

        router = ModelRouter()
        st = router.status()
        local = st.get("providers", {}).get("local_openai_compatible", {})
        if local.get("available"):
            checks.append(_check("Local model endpoint", "ok", "reachable"))
        else:
            checks.append(
                _check(
                    "Local model endpoint",
                    "warn",
                    local.get("error") or "not reachable — mock fallback active",
                )
            )
    except Exception as exc:
        checks.append(_check("Local model endpoint", "warn", str(exc)))

    env_notes = []
    for key in ("SAI_ROOT", "SAI_LOCAL_BASE_URL", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
        env_notes.append(f"{key}={'set' if os.environ.get(key) else 'unset'}")
    checks.append(_check("Environment variables", "ok", "; ".join(env_notes)))

    try:
        from sai.models import ModelRouter

        router = ModelRouter()
        for name in ("anthropic", "openai"):
            p = router.providers.get(name)
            if p is None:
                checks.append(_check(f"Provider {name}", "warn", "not registered"))
                continue
            if p.configured():
                checks.append(_check(f"Provider {name}", "ok", f"configured model={getattr(p, 'model', '?')}"))
            else:
                checks.append(_check(f"Provider {name}", "warn", "NOT_CONFIGURED"))
    except Exception as exc:
        checks.append(_check("Cloud providers", "warn", str(exc)))

    try:
        cfg = load_sai_config()
        models = load_models_config()
        checks.append(
            _check(
                "Config files",
                "ok" if cfg and models else "warn",
                f"sai.yaml keys={len(cfg)} models.yaml keys={len(models)}",
            )
        )
    except Exception as exc:
        checks.append(_check("Config files", "fail", str(exc)))

    fails = sum(1 for c in checks if c["status"] == "fail")
    warns = sum(1 for c in checks if c["status"] == "warn")
    oks = sum(1 for c in checks if c["status"] == "ok")
    summary = f"{oks} ok, {warns} warn, {fails} fail"
    return {"root": str(root), "checks": checks, "summary": summary, "ok": fails == 0}
