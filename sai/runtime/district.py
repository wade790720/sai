"""Facts for the star-map district panel, per domain.

Every number is read from what is already stored: confirmed Personal Context
(goals), the world graph (challenged concepts) and the unknowns of
sai/runtime/world_links.py. No model call.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from sai.knowledge.concept_key import concept_key
from sai.knowledge.primary_region import region_one_tap_rejectable
from sai.knowledge.region_names import kept_regions
from sai.runtime import world_links
from sai.runtime.letter import confirmed_context
from sai.runtime.versions import _shape, concept_regions
from sai.text_fold import fold_script
from sai.vocabulary import REJECTED_STATUS

MAX_GOALS = 5
MAX_OPENS = 6
MIN_CJK_KEY = 3
GOAL_CATEGORIES = ("GOAL", "PROJECT")


def _words(text: str) -> str:
    folded = fold_script(unicodedata.normalize("NFKC", text).casefold())
    return " " + " ".join(re.findall(r"[\w+#]+", folded)) + " "


def _mentions(goal: str, name: str) -> bool:
    """ASCII names must match whole words; CJK names need 3 or more characters."""
    if name.isascii():
        words = _words(name).strip()
        return bool(words) and f" {words} " in _words(goal)
    key = concept_key(name)
    return len(key) >= MIN_CJK_KEY and key in concept_key(goal)


def _opens(node_by_domain: list[dict[str, Any]], asked: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    red = []
    for n in sorted(node_by_domain, key=lambda n: str(n.get("title", ""))):
        challenged = sum(1 for h in n.get("growth_history") or [] if h.get("kind") == "challenged")
        if challenged:
            red.append({"k": "red", "title": n["title"], "n": challenged, "ref": str(n["id"])})
    ask = [{"k": "ask", "title": u["question"], "n": u["asked"]} for u in asked]
    every = red + ask
    return every[:MAX_OPENS], max(0, len(every) - MAX_OPENS)


def districts(core: Any) -> dict[str, dict[str, Any]]:
    graph = core.world_graph.build()
    current = {d["id"]: d for d in _shape(graph)[0]}
    unknowns = world_links.unknowns(core, graph)

    placed: dict[str, set[str]] = {}
    for know, doms in concept_regions(graph).items():
        for dom in doms:
            placed.setdefault(dom, set()).add(know)
    nodes = {str(n["id"]): n for n in graph.get("knowledge_nodes", [])}

    goals = [i for i in confirmed_context(core.personal_context, core.workspace_id) if i.category in GOAL_CATEGORIES]
    live = [
        p for p in core.domain_placements.list_all(workspace_id=core.workspace_id) if p.lifecycle != REJECTED_STATUS
    ]

    unnamed = kept_regions(core.library)
    out: dict[str, dict[str, Any]] = {}
    for dom in graph.get("domains", []):
        did = str(dom["id"])
        mine = placed.get(did, set())
        titles = [str(nodes[i].get("title") or "") for i in mine if i in nodes]
        names = [t for t in [*titles, str(dom.get("display_name") or dom.get("label") or "")] if t.strip()]
        sources = current.get(did, {}).get("source_count", 0)
        opens, more = _opens([nodes[i] for i in mine if i in nodes], [u for u in unknowns if u["near"] == did])
        stored = core.domain_candidates.get(did, workspace_id=core.workspace_id)
        out[did] = {
            "sources": sources,
            "since": str(dom.get("created_at") or ""),
            "last_seen": str(dom.get("last_observed_at") or ""),
            "goals": [i.title for i in goals if any(_mentions(f"{i.title} {i.content}", n) for n in names)][:MAX_GOALS],
            "opens": opens,
            "opens_more": more,
            "rejectable": region_one_tap_rejectable(stored, live),
            "name_from_personal": did in unnamed,
        }
    return out
