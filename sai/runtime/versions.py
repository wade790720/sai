"""Append-only history: topic-summary versions and daily world-graph snapshots.

Two JSONL files next to the library. Rows are never rewritten. Both carry a
`tenant_id` and a format `version` so they map onto Postgres tables later.
A snapshot holds numbers and ids only, never text. It is not a world_reset
snapshot, which is a full backup for restore.
"""

from __future__ import annotations

import json
import logging
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sai.changes import SUMMARY_REVISED, record_change
from sai.jsonl_store import append_jsonl_line

_log = logging.getLogger(__name__)
FORMAT_VERSION = 1
_LOCK = threading.Lock()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _local_day() -> str:
    return datetime.now().astimezone().date().isoformat()


def _dir(core: Any) -> Path | None:
    shelves = getattr(getattr(core, "library", None), "file", None)
    return Path(shelves).parent if shelves else None


def _rows(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def _append(path: Path, row: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    append_jsonl_line(path, json.dumps(row, ensure_ascii=False))


def list_versions(core: Any, subject_id: str, language: str = "") -> list[dict[str, Any]]:
    path = _dir(core)
    if path is None:
        return []
    with _LOCK:
        rows = _rows(path / "summary_versions.jsonl")
    tenant = core.workspace_id
    return [r for r in rows if r.get("subject_id") == subject_id and r.get("tenant_id") == tenant
            and (not language or r.get("language", "") == language)]


def add_version(
    core: Any, subject_id: str, text: str, why: str, source_ids: list[str], language: str = ""
) -> dict[str, Any] | None:
    """The one place a summary version is added. Returns the new row, or None
    when the text is unchanged or the write failed (a lost version never loses the answer)."""
    path = _dir(core)
    if path is None or not subject_id or not text:
        return None
    try:
        with _LOCK:
            rows = [r for r in _rows(path / "summary_versions.jsonl")
                    if r.get("subject_id") == subject_id and r.get("tenant_id") == core.workspace_id
                    and r.get("language", "") == language]
            if rows and rows[-1].get("text") == text:
                return None
            row = {"id": "ver." + uuid.uuid4().hex[:12], "tenant_id": core.workspace_id, "version": FORMAT_VERSION,
                   "subject_id": subject_id, "language": language, "n": len(rows) + 1, "text": text,
                   "why": why if rows else "first",
                   "source_ids": list(source_ids), "at": _now().isoformat(timespec="seconds")}
            _append(path / "summary_versions.jsonl", row)
    except OSError:
        _log.warning("summary version not saved: %s", subject_id, exc_info=True)
        return None
    record_change(SUMMARY_REVISED, subject_kind="essence", subject_id=subject_id, summary=f"Summary revised: {subject_id}"[:120],
                  refs=[row["id"], str(row["n"]), *row["source_ids"]], tenant_id=core.workspace_id)
    return row


def concept_regions(graph: dict[str, Any]) -> dict[str, set[str]]:
    """Knowledge id -> the domains it shows in: its placements, or the regions of its sources (SAI-554)."""
    by_concept: dict[str, set[str]] = {}
    for p in graph.get("placements", []):
        by_concept.setdefault(str(p["knowledge_ref"]), set()).add(str(p["domain_ref"]))
    for n in graph.get("knowledge_nodes", []):
        for dom in n.get("derived_region_ids") or []:
            by_concept.setdefault(str(n["id"]), set()).add(str(dom))
    return by_concept


def shared_concepts(graph: dict[str, Any]) -> dict[tuple[str, str], list[str]]:
    """Per domain pair (sorted): the concepts shown in both. This is what a star-map link is."""
    by_concept = concept_regions(graph)
    pairs: dict[tuple[str, str], list[str]] = {}
    for know in sorted(by_concept):
        ordered = sorted(by_concept[know])
        for i, a in enumerate(ordered):
            for b in ordered[i + 1:]:
                pairs.setdefault((a, b), []).append(know)
    return pairs


def _shape(graph: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    concepts: dict[str, set[str]] = {}
    sources: dict[str, set[str]] = {}
    for d in graph.get("domains", []):
        concepts[str(d["id"])] = set()
        sources[str(d["id"])] = set()
    for p in graph.get("placements", []):
        sources.setdefault(str(p["domain_ref"]), set()).update(str(s) for s in p.get("support_refs") or [])
    for know, doms in concept_regions(graph).items():
        for dom in doms:
            concepts.setdefault(dom, set()).add(know)
    domains = [
        {"id": k, "source_count": len(sources.get(k, ())), "concept_count": len(concepts[k])} for k in sorted(concepts)
    ]
    links = [{"a": a, "b": b, "count": len(ks)} for (a, b), ks in sorted(shared_concepts(graph).items())]
    return domains, links


def ensure_today_snapshot(core: Any, graph: dict[str, Any] | None = None) -> None:
    """Add today's snapshot when none exists. Called on a world-graph read, with the graph that read built."""
    path = _dir(core)
    if path is None:
        return
    today = _local_day()
    file = path / "world_snapshots.jsonl"
    try:
        with _LOCK:
            if any(r.get("date") == today and r.get("tenant_id") == core.workspace_id for r in _rows(file)):
                return
            domains, links = _shape(graph if graph is not None else core.world_graph.build())
            _append(file, {"id": "snap." + today, "tenant_id": core.workspace_id, "version": FORMAT_VERSION,
                           "date": today, "domains": domains, "links": links,
                           "at": _now().isoformat(timespec="seconds")})
    except Exception as exc:
        _log.warning("world snapshot not written to %s (%s)", file, type(exc).__name__)


def history(core: Any, since: str = "") -> list[dict[str, Any]]:
    path = _dir(core)
    if path is None:
        return []
    with _LOCK:
        rows = _rows(path / "world_snapshots.jsonl")
    return [r for r in rows if r.get("tenant_id") == core.workspace_id and r.get("date", "") >= since]
