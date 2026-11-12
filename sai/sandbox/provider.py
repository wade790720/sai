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


# ADR-120: the coded input lines of a portrait prompt (self_portrait.gather).
_PORTRAIT_INPUT = re.compile(r"^\[([cgmp]\d+)\] (.+)$", re.M)
_PORTRAIT_HEADINGS = {"c": "MOCK 你確認過的事", "g": "MOCK Sai 的推測", "m": "MOCK 你最近說的話", "p": "MOCK 你自己寫的"}


def scripted_portrait(prompt: str) -> str:
    """MOCK: one section per kind of input, one sentence per input (at most three), each citing its code."""
    import json

    sections = []
    for kind, heading in _PORTRAIT_HEADINGS.items():
        rows = [(code, text) for code, text in _PORTRAIT_INPUT.findall(prompt) if code[0] == kind][:3]
        if rows:
            sections.append({"id": None, "heading": heading, "keep": [], "propose": False, "sentences": [
                {"text": f"MOCK 示範：{text.strip()[:60]}", "cites": [code]} for code, text in rows]})
    return json.dumps({"title": "MOCK Sai 認識的你", "sections": sections}, ensure_ascii=False)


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
    """MOCK: suggests the first region for every catalogue source not in it, or the new region 示範 when
    none exists, with a MOCK display name. The last source gets "no fitting region"."""
    import json

    head, _sep, catalogue = prompt.partition("\n\nSUGGESTED NEW REGIONS:")
    regions = json.loads(head.split("\n", 1)[-1] or "[]")
    rows = [json.loads(r) for r in _CATALOGUE_ROW.findall(catalogue.split("CATALOGUE:", 1)[-1])]
    first = regions[0]["id"] if regions else None
    proposals = [{"source_id": r["id"], "region_id": first, "new_region": None if first else "示範",
                  "title": f"{r['title'][:60]}（MOCK 整理）", "reason": "MOCK 示範：沒有呼叫模型。"}
                 for r in rows if r.get("region_id") != first or first is None]
    if len(proposals) > 1:
        proposals[-1].update(region_id=None, new_region=None, title=None, reason="MOCK 示範：沒有合適的區域。")
    return json.dumps({"proposals": proposals}, ensure_ascii=False)


def scripted_essence(prompt: str) -> str:
    """MOCK: one sentence per evidence label, so every label shows in the sandbox.

    Row 1 quotes its own opening words (SUPPORTED), row 2 is an interpretation (INFERRED),
    the last sentence quotes words that are not in the source (INSUFFICIENT), and the first
    two rows are declared in conflict with real quotes (CONFLICTED).
    """
    import json

    rows = [json.loads(r) for r in _CATALOGUE_ROW.findall(prompt.split("CATALOGUE:", 1)[-1])]
    rows = [r for r in rows if len((r.get("text") or "").strip()) >= 8]
    if not rows:
        return json.dumps({"logic": [], "stances": []})

    def head(row: dict) -> str:
        return " ".join(row["text"].split())[:24].strip()

    first = rows[0]
    logic = [{"text": f"MOCK：{head(first)}", "source_ids": [first["id"]], "kind": "stated",
              "support": [{"source_id": first["id"], "quote": head(first)}]},
             {"text": "MOCK 示範：這是 Sai 的推論，不是來源原文。", "source_ids": [rows[-1]["id"]], "kind": "inferred"},
             {"text": "MOCK 示範：這句的引文不在來源裡。", "source_ids": [first["id"]], "kind": "stated",
              "support": [{"source_id": first["id"], "quote": "這段文字不在任何來源裡"}]}]
    conflicts = []
    if len(rows) > 1:
        conflicts = [{"about": "MOCK 示範", "sides": [
            {"source_id": r["id"], "position": f"MOCK：{head(r)}", "quote": head(r)} for r in rows[:2]]}]
    stances = [{"source_id": r["id"], "position": "MOCK 示範立場。"} for r in rows[:2]]
    summary = f"MOCK 摘要：這份來源從「{head(first)}」談起。這是沙盒的固定文字，不是模型寫的。"
    return json.dumps({"summary": summary, "logic": logic, "stances": stances, "conflicts": conflicts}, ensure_ascii=False)


class DemoProvider(MockProvider):
    """Same slot and contract as MockProvider; deterministic scripted text."""

    def generate(self, prompt: str, **kwargs: Any) -> ModelResponse:
        from sai.runtime.librarian import LIBRARIAN_PROMPT_HEAD
        from sai.runtime.self_document import NARRATIVE_PROMPT_HEAD
        from sai.sandbox.seed import scripted_reply

        from sai.runtime.self_portrait import PORTRAIT_PROMPT_HEAD

        if prompt.startswith(PORTRAIT_PROMPT_HEAD):
            return ModelResponse(text=scripted_portrait(prompt), provider=self.name, model="sandbox-demo-v1",
                                 mock=True, status="ok", metadata={"sandbox_demo": True, "scripted_portrait": True})
        if prompt.startswith(NARRATIVE_PROMPT_HEAD):
            return ModelResponse(text=scripted_narrative(prompt), provider=self.name, model="sandbox-demo-v1",
                                 mock=True, status="ok", metadata={"sandbox_demo": True, "scripted_narrative": True})
        from sai.knowledge.library_reorg import REORG_PROMPT_HEAD

        if prompt.startswith("QUESTION:\n") and "\n\nCATALOGUE:\n" in prompt:
            return ModelResponse(text=scripted_essence(prompt), provider=self.name, model="sandbox-demo-v1",
                                 mock=True, status="ok", metadata={"sandbox_demo": True, "scripted_essence": True})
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
