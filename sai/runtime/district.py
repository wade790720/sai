"""Facts for the star-map district panel, per domain.

Every number is read from what is already stored: daily snapshots (growth), the change log
(this month, last 30 days), confirmed Personal Context (goals), the world graph (challenged
and unconfirmed knowledge) and the unknowns of sai/runtime/world_links.py. No model call.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from sai.changes import CONCEPT_CREATED, CONCEPTS_MERGED, ChangeLogStore
from sai.knowledge.concept_key import concept_key
from sai.runtime import world_links
from sai.runtime.domain_candidate import AUTOMATION_LEVELS, DEFAULT_AUTOMATION
from sai.runtime.letter import confirmed_context
from sai.runtime.versions import _shape, ensure_today_snapshot, history
from sai.text_fold import fold_script

MAX_MONTHS = 8
MAX_GOALS = 5
MAX_OPENS = 6
TIDY_DAYS = 30
MIN_CJK_KEY = 3  # a 2-character CJK name (目標, 計畫) appears in almost any goal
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


def _local_day(at: str, offset_minutes: int) -> str:
    when = datetime.fromisoformat(at.replace("Z", "+00:00"))
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return (when + timedelta(minutes=offset_minutes)).date().isoformat()


def _prev_month(month: str) -> str:
    year, mon = int(month[:4]), int(month[5:7])
    return f"{year - 1}-12" if mon == 1 else f"{year}-{mon - 1:02d}"


def _month_ends(core: Any) -> dict[str, dict[str, int]]:
    """Month -> domain id -> source count, from the last snapshot of each month."""
    out: dict[str, dict[str, int]] = {}
    for snap in sorted(history(core), key=lambda r: str(r.get("date", ""))):
        try:
            out[str(snap["date"])[:7]] = {str(d["id"]): int(d["source_count"]) for d in snap.get("domains", [])}
        except (KeyError, TypeError, ValueError):
            continue
    return out


def _opens(node_by_domain: list[dict[str, Any]], asked: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    red, pen = [], []
    for n in sorted(node_by_domain, key=lambda n: str(n.get("title", ""))):
        challenged = sum(1 for h in n.get("growth_history") or [] if h.get("kind") == "challenged")
        if challenged:
            red.append({"k": "red", "title": n["title"], "n": challenged, "ref": str(n["id"])})
        elif n.get("kind") == "CLAIM" and n.get("lifecycle") != "CONFIRMED":
            pen.append({"k": "pen", "title": n["title"], "ref": str(n["id"])})
    ask = [{"k": "ask", "title": u["question"], "n": u["asked"]} for u in asked]
    every = red + ask + pen
    return every[:MAX_OPENS], max(0, len(every) - MAX_OPENS)


def districts(core: Any, offset_minutes: int = 0, now: Optional[datetime] = None) -> dict[str, dict[str, Any]]:
    now = now or datetime.now(timezone.utc)
    local = now + timedelta(minutes=offset_minutes)
    month, today = local.strftime("%Y-%m"), local.date().isoformat()
    tidy_from = (local - timedelta(days=TIDY_DAYS)).date().isoformat()

    ensure_today_snapshot(core)
    graph = core.world_graph.build()
    current = {d["id"]: d for d in _shape(graph)[0]}
    ends = _month_ends(core)
    unknowns = world_links.unknowns(core)

    placed: dict[str, set[str]] = {}
    for p in graph.get("placements", []):
        placed.setdefault(str(p["domain_ref"]), set()).add(str(p["knowledge_ref"]))
    nodes = {str(n["id"]): n for n in graph.get("knowledge_nodes", [])}

    log = ChangeLogStore().query(since=min(month + "-01", tidy_from), kind=f"{CONCEPT_CREATED},{CONCEPTS_MERGED}",
                                 tenant_id=core.workspace_id, offset_minutes=offset_minutes)["changes"]
    days = [(c, _local_day(str(c["at"]), offset_minutes)) for c in log]

    goals = [i for i in confirmed_context(core.personal_context, core.workspace_id) if i.category in GOAL_CATEGORIES]

    out: dict[str, dict[str, Any]] = {}
    for dom in graph.get("domains", []):
        did = str(dom["id"])
        mine = placed.get(did, set())
        titles = [str(nodes[i].get("title") or "") for i in mine if i in nodes]
        names = [t for t in [*titles, str(dom.get("display_name") or dom.get("label") or "")] if t.strip()]
        sources = current.get(did, {}).get("source_count", 0)
        before = ends.get(_prev_month(month), {}).get(did)
        months = [{"month": m, "sources": by[did]} for m, by in sorted(ends.items()) if did in by][-MAX_MONTHS:]
        opens, more = _opens([nodes[i] for i in mine if i in nodes], [u for u in unknowns if u["near"] == did])
        level = (dom.get("metadata") or {}).get("automation")
        out[did] = {
            "sources": sources,
            "since": str(dom.get("created_at") or ""),
            "last_seen": str(dom.get("last_observed_at") or ""),
            "months": months,
            "month": {
                "sources_added": None if before is None else sources - before,
                "concepts_new": sum(1 for c, d in days if c["kind"] == CONCEPT_CREATED and c["subject_id"] in mine and d[:7] == month),
            },
            "tidy": sum(1 for c, d in days if c["kind"] == CONCEPTS_MERGED and c["subject_id"] in mine and tidy_from <= d <= today),
            "goals": [i.title for i in goals if any(_mentions(f"{i.title} {i.content}", n) for n in names)][:MAX_GOALS],
            "opens": opens,
            "opens_more": more,
            "automation": level if level in AUTOMATION_LEVELS else DEFAULT_AUTOMATION,
        }
    return out
