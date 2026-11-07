"""Star-map links between domains and the questions Sai answered badly.

Both read what is already stored. No model call and no write.
A link is a concept placed in two domains (the same definition the daily snapshot counts).
An unknown is a question whose stored answer cites nothing.
"""

from __future__ import annotations

from typing import Any

from sai.knowledge.concept_key import concept_key
from sai.runtime.conversation import MessageRole
from sai.runtime.versions import shared_concepts

MAX_LISTED_CONCEPTS = 20
MAX_UNKNOWNS = 12
MIN_QUESTION_KEY = 4  # shorter keys are greetings and thanks, not questions


def links(core: Any) -> list[dict[str, Any]]:
    graph = core.world_graph.build()
    label = {str(n["id"]): str(n.get("title") or n["id"]) for n in graph.get("knowledge_nodes", [])}
    created = {(str(p["knowledge_ref"]), str(p["domain_ref"])): str(p.get("created_at") or "") for p in graph.get("placements", [])}
    out = []
    for (a, b), ids in sorted(shared_concepts(graph).items()):
        # A link exists from the moment its first shared concept sat in both domains.
        since = min(max(created[(k, a)], created[(k, b)]) for k in ids)
        out.append({"a": a, "b": b, "count": len(ids), "since": since,
                    "concepts": [{"id": k, "label": label.get(k, k)} for k in ids[:MAX_LISTED_CONCEPTS]]})
    return out


def _near_domain(key: str, domain_keys: dict[str, set[str]]) -> str:
    """The domain with the most concept names inside the question. Empty when none matches."""
    scored = sorted(((sum(1 for c in ks if c in key), d) for d, ks in domain_keys.items()), key=lambda t: (-t[0], t[1]))
    return scored[0][1] if scored and scored[0][0] else ""


def unknowns(core: Any) -> list[dict[str, Any]]:
    # list_threads never returns a deleted thread, so their questions do not count.
    live = {t.id for t in core.conversations.list_threads(workspace_id=core.workspace_id, limit=100000)}
    by_thread: dict[str, list[Any]] = {}
    for m in sorted(core.conversations.all_messages(core.workspace_id), key=lambda m: m.created_at):
        if m.thread_id in live:
            by_thread.setdefault(m.thread_id, []).append(m)
    groups: dict[str, dict[str, Any]] = {}
    grounded_at: dict[str, str] = {}
    for msgs in by_thread.values():
        for q, a in zip(msgs, msgs[1:]):
            md = a.metadata or {}
            if q.role != MessageRole.USER.value or a.role != MessageRole.ASSISTANT.value:
                continue
            if md.get("status") == "error" or md.get("research"):
                continue
            key = concept_key(q.content)
            if len(key) < MIN_QUESTION_KEY:
                continue
            # An answer read from the person's own file, link or excerpt was answered, cited or not.
            if md.get("citations") or md.get("attachment_reads") or md.get("excerpts_used") or md.get("read_sources"):
                grounded_at[key] = max(grounded_at.get(key, ""), a.created_at)
                continue
            g = groups.setdefault(key, {"key": key, "question": q.content.strip(), "asked": 0, "last_at": ""})
            g["asked"] += 1
            g["question"], g["last_at"] = q.content.strip(), a.created_at
    groups = {k: g for k, g in groups.items() if grounded_at.get(k, "") < g["last_at"]}
    if not groups:
        return []
    graph = core.world_graph.build()
    names = {str(n["id"]): concept_key(str(n.get("title") or "")) for n in graph.get("knowledge_nodes", [])}
    domain_keys: dict[str, set[str]] = {}
    for p in graph.get("placements", []):
        if names.get(str(p["knowledge_ref"])):
            domain_keys.setdefault(str(p["domain_ref"]), set()).add(names[str(p["knowledge_ref"])])
    ranked = sorted(groups.values(), key=lambda g: (g["asked"], g["last_at"]), reverse=True)
    return [{"id": "u." + g["key"][:40], "question": g["question"][:120], "asked": g["asked"], "last_at": g["last_at"],
             "near": _near_domain(g["key"], domain_keys)} for g in ranked[:MAX_UNKNOWNS]]
