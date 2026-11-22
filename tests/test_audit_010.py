"""AUDIT-010: an unknown provider name must not be answered by mock, and
growth locks stay on a fixed stripe table.

Item 3 (delete /v1/runtime/shutdown) is not in these tests: the route is what
ui/vite.config.ts uses to restart the runtime. Item 4 (a capability with no chain
of its own uses GENERAL) is MODEL-CHAIN-002 in tests/test_model_chain_001.py.
"""

from __future__ import annotations

from sai.models import ModelResponse, ModelRouter
from sai.runtime.growth_service import GrowthService


class _Ready:
    name = "qwen"
    model = "qwen-test"

    def available(self) -> bool:
        return True

    def generate(self, prompt: str, **_kwargs: object) -> ModelResponse:
        return ModelResponse(text="from-qwen", provider=self.name, model=self.model, status="ok")


def test_unknown_provider_name_is_not_answered_by_mock() -> None:
    router = ModelRouter(
        config={
            "providers": {
                "mock": {"enabled": True},
                "qwen": {"enabled": True, "model": "qwen-test"},
            },
            "routing_rules": {"default": ["qwen", "mock"]},
            "privacy_preference": {"balanced": {"allow": ["qwen", "mock"]}},
            "latency_preference": {"medium": {"prefer": ["qwen"]}},
        }
    )
    router.providers["qwen"] = _Ready()
    result = router.generate("hi", provider="nope")
    assert result.mock is False
    assert result.provider == "qwen"
    assert not (result.text or "").startswith("[mock]")


def test_growth_run_locks_stay_within_64_stripes() -> None:
    service = GrowthService(workspace_id="ws", persist=False, enabled=False)
    for i in range(1000):
        service._lock_for_run(f"run-{i}")
    assert len(service._run_locks) <= 64
    again = service._lock_for_run("run-0")
    assert again is service._lock_for_run("run-0")
