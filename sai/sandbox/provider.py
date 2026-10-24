"""Scripted demo provider for the sandbox (ADR-069 (4)): no model, no network.

It takes the "mock" slot in the router, so routing, recall, citations,
excerpts_used and skills_used run through the normal pipeline unchanged.
"""

from __future__ import annotations

import re
from typing import Any

from sai.models.providers.mock import MockProvider
from sai.models.routing import ModelRouter
from sai.models.schema import ModelResponse

_HIGHLIGHT = re.compile(r"^\[(S\d+)\] \(.*?; intent=[A-Z]+\) \"", re.M)
_SKILL = re.compile(r"^\[Skill: ([a-z0-9-]+)\]", re.M)


class DemoProvider(MockProvider):
    """Same slot and contract as MockProvider; deterministic scripted text."""

    def generate(self, prompt: str, **kwargs: Any) -> ModelResponse:
        from sai.sandbox.seed import scripted_reply

        hit, text = scripted_reply(prompt.rsplit("USER: ", 1)[-1])
        cites = _HIGHLIGHT.findall(prompt)[:2]
        if cites:
            text += " " + "".join(f"[{c}]" for c in cites)
        skills = _SKILL.findall(prompt)
        return ModelResponse(text=text, provider=self.name, model="sandbox-demo-v1", mock=True, status="ok",
                             metadata={"development_fallback": True, "sandbox_demo": True,
                                       "tour_question": hit.get("id") if hit else None,
                                       "skills_loaded": skills})


def demo_router() -> ModelRouter:
    """A router whose only provider is the demo provider; settings stay in memory."""
    router = ModelRouter()
    router.providers = {"mock": DemoProvider()}
    router.model_sources = {}
    return router
