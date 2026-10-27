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
# SELF-DOCUMENT-001: the item lines of a narrative prompt (self_document.narrative_prompt).
_NARRATIVE_ITEM = re.compile(r"^\[(ctx_[0-9a-f]+)\] .*?: (.+)$", re.M)


def scripted_narrative(prompt: str) -> str:
    """MOCK: one sentence per item, each ending with that item's id, so the cites check keeps it."""
    return "".join(f"你說過：{content.strip().rstrip('。.')}。[{cid}]" for cid, content in _NARRATIVE_ITEM.findall(prompt))


# RUNTIME-ANSWER-THEN-RELATE-001: the catalogue lines of a Librarian prompt (librarian.build_prompt).
_CATALOGUE_ROW = re.compile(r"^\{.*\}$", re.M)


def scripted_librarian(prompt: str) -> str:
    """MOCK: relates the first two catalogue entries and names one id that is
    not in the catalogue, so the drop check is visible in the run summary."""
    import json

    rows = [json.loads(r) for r in _CATALOGUE_ROW.findall(prompt.split("CATALOGUE", 1)[-1])]
    answer = prompt.split("\nANSWER (", 1)[-1].split("\n", 1)[-1].split("\n\nCATALOGUE", 1)[0]
    first = re.split(r"(?<=[。.!?！？])", answer.strip(), maxsplit=1)[0]
    related = [{"id": r["id"], "why": f"MOCK 示範：你存過的「{r['title']}」和這題有關。", "supports": first}
               for r in rows[:2]]
    related.append({"id": "S99", "why": "MOCK: not in the catalogue", "supports": ""})
    return json.dumps({"related": related, "none": not rows}, ensure_ascii=False)


def scripted_reorg(prompt: str) -> str:
    """MOCK: shelves every catalogue source on 示範 / its topic and marks the new name as MOCK."""
    import json

    rows = [json.loads(r) for r in _CATALOGUE_ROW.findall(prompt.split("CATALOGUE:", 1)[-1])]
    proposals = [{"source_id": r["id"], "domain": "示範", "topic": (r["topic"] if r["topic"] != "檔案" else "示範主題")[:20],
                  "title": f"{r['title'][:60]}（MOCK 整理）", "reason": "MOCK 示範：沒有呼叫模型。"} for r in rows]
    return json.dumps({"proposals": proposals}, ensure_ascii=False)


class DemoProvider(MockProvider):
    """Same slot and contract as MockProvider; deterministic scripted text."""

    def generate(self, prompt: str, **kwargs: Any) -> ModelResponse:
        from sai.runtime.librarian import LIBRARIAN_PROMPT_HEAD
        from sai.runtime.self_document import NARRATIVE_PROMPT_HEAD
        from sai.sandbox.seed import scripted_reply

        if prompt.startswith(NARRATIVE_PROMPT_HEAD):
            return ModelResponse(text=scripted_narrative(prompt), provider=self.name, model="sandbox-demo-v1",
                                 mock=True, status="ok", metadata={"sandbox_demo": True, "scripted_narrative": True})
        from sai.knowledge.library_reorg import REORG_PROMPT_HEAD

        if prompt.startswith(REORG_PROMPT_HEAD):
            return ModelResponse(text=scripted_reorg(prompt), provider=self.name, model="sandbox-demo-v1",
                                 mock=True, status="ok", metadata={"sandbox_demo": True, "scripted_reorg": True})
        if prompt.startswith(LIBRARIAN_PROMPT_HEAD):
            return ModelResponse(text=scripted_librarian(prompt), provider=self.name, model="sandbox-demo-v1",
                                 mock=True, status="ok", metadata={"sandbox_demo": True, "scripted_librarian": True})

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
