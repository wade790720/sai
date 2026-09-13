"""Model Router — Sai is not tied to any single model."""

from __future__ import annotations

import os
import shutil
import subprocess
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

import httpx

from sai.paths import load_models_config


@dataclass
class ModelResponse:
    text: str
    provider: str
    model: str
    mock: bool = False
    error: Optional[str] = None
    metadata: Optional[dict[str, Any]] = None


class ModelProvider(ABC):
    name: str = "base"

    @abstractmethod
    def available(self) -> bool:
        ...

    @abstractmethod
    def generate(self, prompt: str, **kwargs: Any) -> ModelResponse:
        ...


class MockProvider(ModelProvider):
    name = "mock"

    def available(self) -> bool:
        return True

    def generate(self, prompt: str, **kwargs: Any) -> ModelResponse:
        return ModelResponse(
            text=f"[mock] Acknowledged: {prompt[:200]}",
            provider=self.name,
            model="mock-v0",
            mock=True,
        )


class OpenAICompatibleProvider(ModelProvider):
    def __init__(
        self,
        name: str,
        base_url: str,
        model: str,
        api_key: str = "ollama",
        timeout: float = 30.0,
    ) -> None:
        self.name = name
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.timeout = timeout

    def available(self) -> bool:
        try:
            with httpx.Client(timeout=2.0) as client:
                # Prefer models endpoint; fall back to root
                for path in ("/models", ""):
                    try:
                        r = client.get(
                            f"{self.base_url}{path}",
                            headers={"Authorization": f"Bearer {self.api_key}"},
                        )
                        if r.status_code < 500:
                            return True
                    except Exception:
                        continue
            return False
        except Exception:
            return False

    def generate(self, prompt: str, **kwargs: Any) -> ModelResponse:
        try:
            with httpx.Client(timeout=self.timeout) as client:
                r = client.post(
                    f"{self.base_url}/chat/completions",
                    headers={
                        "Authorization": f"Bearer {self.api_key}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": kwargs.get("model", self.model),
                        "messages": [{"role": "user", "content": prompt}],
                        "temperature": kwargs.get("temperature", 0.2),
                    },
                )
                r.raise_for_status()
                data = r.json()
                text = data["choices"][0]["message"]["content"]
                return ModelResponse(
                    text=text,
                    provider=self.name,
                    model=self.model,
                    mock=False,
                    metadata={"usage": data.get("usage")},
                )
        except Exception as exc:  # noqa: BLE001
            return ModelResponse(
                text="",
                provider=self.name,
                model=self.model,
                mock=False,
                error=str(exc),
            )


class HermesProvider(ModelProvider):
    name = "hermes"

    CANDIDATE_PATHS = [
        Path(os.environ.get("LOCALAPPDATA", "")) / "hermes" / "hermes-agent" / "hermes",
        Path(os.environ.get("USERPROFILE", ""))
        / "AppData"
        / "Local"
        / "hermes"
        / "hermes-agent"
        / "hermes",
    ]

    def _resolve_cmd(self) -> Optional[list[str]]:
        which = shutil.which("hermes")
        if which:
            return [which]
        for path in self.CANDIDATE_PATHS:
            if path.is_file():
                # Windows launcher script — invoke via python if needed
                return [str(path)]
        return None

    def available(self) -> bool:
        return self._resolve_cmd() is not None

    def generate(self, prompt: str, **kwargs: Any) -> ModelResponse:
        cmd = self._resolve_cmd()
        if not cmd:
            return ModelResponse(
                text="",
                provider=self.name,
                model="hermes",
                error="hermes CLI not found",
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
                metadata={"version": version, "cmd": cmd},
            )
        except Exception as exc:  # noqa: BLE001
            return ModelResponse(
                text="",
                provider=self.name,
                model="hermes",
                error=str(exc),
            )


class ModelRouter:
    def __init__(self, config: Optional[dict[str, Any]] = None) -> None:
        self.config = config or load_models_config()
        self.providers: dict[str, ModelProvider] = {"mock": MockProvider()}
        self._init_providers()

    def _init_providers(self) -> None:
        import os

        providers_cfg = self.config.get("providers", {})
        local = providers_cfg.get("local_openai_compatible", {})
        if local.get("enabled", True):
            key_env = local.get("api_key_env", "SAI_LOCAL_API_KEY")
            self.providers["local_openai_compatible"] = OpenAICompatibleProvider(
                name="local_openai_compatible",
                base_url=os.environ.get("SAI_LOCAL_BASE_URL", local.get("base_url", "http://127.0.0.1:11434/v1")),
                model=os.environ.get("SAI_LOCAL_MODEL", local.get("model", "qwen2.5:7b")),
                api_key=os.environ.get(key_env, os.environ.get("SAI_LOCAL_API_KEY", "ollama")),
                timeout=float(local.get("timeout_seconds", 30)),
            )
        cloud = providers_cfg.get("cloud_openai_compatible", {})
        if cloud.get("enabled", False):
            key_env = cloud.get("api_key_env", "OPENAI_API_KEY")
            api_key = os.environ.get(key_env, "")
            if api_key:
                self.providers["cloud_openai_compatible"] = OpenAICompatibleProvider(
                    name="cloud_openai_compatible",
                    base_url=cloud.get("base_url", "https://api.openai.com/v1"),
                    model=cloud.get("model", "gpt-4o-mini"),
                    api_key=api_key,
                    timeout=float(cloud.get("timeout_seconds", 60)),
                )
        hermes_cfg = providers_cfg.get("hermes", {})
        if hermes_cfg.get("enabled", True):
            self.providers["hermes"] = HermesProvider()

    def route_model(
        self,
        task_type: str = "default",
        latency_requirement: str = "medium",
        privacy_requirement: str = "balanced",
        complexity: str = "low",
    ) -> ModelProvider:
        rules = self.config.get("routing_rules", {})
        order = list(rules.get(task_type) or rules.get("default") or ["mock"])

        # Adjust by complexity
        if complexity == "high" and "complex_reasoning" in rules:
            order = list(rules["complex_reasoning"]) + [p for p in order if p not in rules["complex_reasoning"]]

        privacy = self.config.get("privacy_preference", {}).get(privacy_requirement, {})
        allow = set(privacy.get("allow") or order)

        latency = self.config.get("latency_preference", {}).get(latency_requirement, {})
        prefer = list(latency.get("prefer") or [])

        candidates = [p for p in prefer + order if p in allow]
        # de-dupe preserve order
        seen = set()
        ordered = []
        for c in candidates + order:
            if c not in seen:
                seen.add(c)
                ordered.append(c)

        for name in ordered:
            provider = self.providers.get(name)
            if provider is None:
                continue
            try:
                if provider.available():
                    return provider
            except Exception:
                continue
        return self.providers["mock"]

    def generate(
        self,
        prompt: str,
        task_type: str = "default",
        latency_requirement: str = "medium",
        privacy_requirement: str = "balanced",
        complexity: str = "low",
        **kwargs: Any,
    ) -> ModelResponse:
        provider = self.route_model(
            task_type=task_type,
            latency_requirement=latency_requirement,
            privacy_requirement=privacy_requirement,
            complexity=complexity,
        )
        result = provider.generate(prompt, **kwargs)
        if result.error and provider.name != "mock":
            return self.providers["mock"].generate(prompt, **kwargs)
        return result

    def status(self) -> dict[str, Any]:
        status = {}
        for name, provider in self.providers.items():
            try:
                status[name] = {"available": provider.available()}
            except Exception as exc:  # noqa: BLE001
                status[name] = {"available": False, "error": str(exc)}
        active = self.route_model()
        return {"providers": status, "active": active.name}
