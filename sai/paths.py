"""Shared paths and config loading for Sai."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml

# Default project root (v0.1 fixed location)
DEFAULT_SAI_ROOT = Path(r"C:\Users\Wade_TPE\Documents\Sai")


def get_sai_root() -> Path:
    """Resolve Sai project root from env or default."""
    env = os.environ.get("SAI_ROOT")
    if env:
        return Path(env).expanduser().resolve()
    # Prefer package-relative root (parent of sai/)
    package_root = Path(__file__).resolve().parent.parent
    if (package_root / "config" / "sai.yaml").exists():
        return package_root
    return DEFAULT_SAI_ROOT


def get_data_dir() -> Path:
    return get_sai_root() / "data"


def _canonical(path: Path) -> str:
    # realpath follows junctions/symlinks; normcase makes C:\SAI == c:\sai
    return os.path.normcase(os.path.realpath(path))


def _inside(target: str, root: str) -> bool:
    try:
        return os.path.commonpath([target, root]) == root
    except ValueError:  # different drives
        return False


def real_data_dirs() -> list[str]:
    """The person's real Sai data: this checkout, the default root, a root the
    parent process vouches for (SAI_REAL_ROOT), and a SAI_ROOT from .env files."""
    package_root = Path(__file__).resolve().parent.parent
    roots = {package_root, DEFAULT_SAI_ROOT}
    if os.environ.get("SAI_REAL_ROOT"):
        roots.add(Path(os.environ["SAI_REAL_ROOT"]))
    try:
        from dotenv import dotenv_values

        for name in (".env", ".env.local"):
            value = dotenv_values(package_root / name).get("SAI_ROOT") if (package_root / name).is_file() else None
            if value:
                roots.add(Path(value))
    except ImportError:
        pass
    return sorted({_canonical(r / "data") for r in roots})


def assert_isolated_root() -> None:
    """TEST-ISOLATION-002: a process started for an isolated smoke carries
    SAI_REQUIRE_ISOLATED_ROOT=1 and must exit before touching any file when its
    root is missing or resolves to the person's real data."""
    if os.environ.get("SAI_REQUIRE_ISOLATED_ROOT") != "1":
        return
    raw = (os.environ.get("SAI_ROOT") or "").strip()
    if not raw:
        raise SystemExit("ISOLATION GUARD: SAI_REQUIRE_ISOLATED_ROOT=1 but SAI_ROOT is not set")
    data = _canonical(Path(raw).expanduser() / "data")
    for real in real_data_dirs():
        if _inside(data, real) or _inside(real, data):
            raise SystemExit("ISOLATION GUARD: SAI_ROOT resolves to the person's real Sai data; refusing to start")


def load_yaml(relative_path: str) -> dict[str, Any]:
    path = get_sai_root() / relative_path
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return data


def load_sai_config() -> dict[str, Any]:
    return load_yaml("config/sai.yaml")


def load_models_config() -> dict[str, Any]:
    return load_yaml("config/models.yaml")


def load_permissions_config() -> dict[str, Any]:
    return load_yaml("config/permissions.yaml")


def ensure_data_dirs() -> None:
    root = get_sai_root()
    for sub in ("memory", "logs", "events", "outcomes", "reviews", "proposals", "conversations", "cache"):
        (root / "data" / sub).mkdir(parents=True, exist_ok=True)
    (root / "data" / "events" / "runtime").mkdir(parents=True, exist_ok=True)
    (root / "data" / "knowledge" / "staging").mkdir(parents=True, exist_ok=True)
