"""Hermes CLI stub provider (optional / often disabled)."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Optional

from sai.models.base import ModelProvider
from sai.models.schema import Capability, ModelResponse
from sai.models.secrets import redact


class HermesProvider(ModelProvider):
    name = "hermes"
    capabilities = {Capability.GENERAL.value, Capability.CODING.value}

    CANDIDATE_PATHS = [
        Path(os.environ.get("LOCALAPPDATA", "")) / "hermes" / "hermes-agent" / "hermes",
        Path(os.environ.get("USERPROFILE", ""))
        / "AppData"
        / "Local"
        / "hermes"
        / "hermes-agent"
        / "hermes",
    ]

    def __init__(self, *, enabled: bool = True) -> None:
        self._enabled = enabled

    def enabled(self) -> bool:
        return self._enabled

    def _resolve_cmd(self) -> Optional[list[str]]:
        which = shutil.which("hermes")
        if which:
            return [which]
        for path in self.CANDIDATE_PATHS:
            if path.is_file():
                return [str(path)]
        return None

    def configured(self) -> bool:
        return self._resolve_cmd() is not None

    def available(self) -> bool:
        return self._enabled and self.configured()

    def generate(self, prompt: str, **kwargs: Any) -> ModelResponse:
        cmd = self._resolve_cmd()
        if not cmd:
            return ModelResponse(
                text="",
                provider=self.name,
                model="hermes",
                status="error",
                error="hermes CLI not found",
                error_code="NOT_CONFIGURED",
            )
        try:
            proc = subprocess.run(
                cmd + ["--version"],
                capture_output=True,
                text=True,
                timeout=8,
            )
            version = (proc.stdout or proc.stderr or "").strip()
            return ModelResponse(
                text=f"[hermes available: {version}] Prompt deferred in v0.1: {prompt[:120]}",
                provider=self.name,
                model="hermes",
                mock=True,
                status="ok",
                metadata={"version": version, "cmd": cmd},
            )
        except Exception as exc:  # noqa: BLE001
            return ModelResponse(
                text="",
                provider=self.name,
                model="hermes",
                status="error",
                error=redact(str(exc)),
                error_code="UNKNOWN",
            )
