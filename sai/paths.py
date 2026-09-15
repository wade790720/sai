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
