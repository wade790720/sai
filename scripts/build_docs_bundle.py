#!/usr/bin/env python3
"""
Build frontend documentation bundle from canonical docs/source.

Output:
  ui/src/generated/docs.bundle.json

DO NOT EDIT the generated file manually.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "docs" / "source"
CONTENT = ROOT / "docs" / "content"
HANDBOOK = ROOT / "docs" / "handbook"
DIAGRAMS = ROOT / "docs" / "diagrams"
SCENES = ROOT / "docs" / "source" / "scenes"
OUT = ROOT / "ui" / "src" / "generated" / "docs.bundle.json"


def build_scenes() -> dict[str, dict]:
    """Bundle docs/source/scenes/*.yaml keyed by scene path (e.g. 'sai/memory').

    Each entry carries the parsed fields plus `raw` (original YAML source) so
    the UI's Source View never needs a client-side YAML serializer.
    """
    scenes: dict[str, dict] = {}
    if not SCENES.exists():
        return scenes
    for path in sorted(SCENES.glob("*.yaml")):
        raw = path.read_text(encoding="utf-8")
        data = yaml.safe_load(raw)
        if not isinstance(data, dict):
            continue
        scene_path = str((data.get("scene") or {}).get("path") or "")
        if not scene_path:
            continue
        scenes[scene_path] = {**data, "raw": raw, "file": path.name}
    return scenes


def read_jsonl(path: Path) -> list[dict]:
    rows: list[dict] = []
    if not path.exists():
        return rows
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def parse_requirements(path: Path) -> list[dict]:
    deps = []
    if not path.exists():
        return deps
    for line in path.read_text(encoding="utf-8").splitlines():
        raw = line.strip()
        if not raw or raw.startswith("#"):
            continue
        name = re.split(r"[><=;]", raw, maxsplit=1)[0].strip()
        deps.append({"name": name, "constraint": raw, "ecosystem": "python"})
    return deps


def parse_package_json(path: Path) -> list[dict]:
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    out = []
    for section in ("dependencies", "devDependencies"):
        for name, version in (data.get(section) or {}).items():
            out.append(
                {
                    "name": name,
                    "version": version,
                    "ecosystem": "npm",
                    "section": section,
                }
            )
    return out


def rel_path(path: Path) -> str:
    """Repo-relative POSIX path. The UI adds the checkout root in dev only, so a build carries no machine path."""
    return path.resolve().relative_to(ROOT).as_posix()


_MD_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_MD_FENCE = re.compile(r"^\s*(```|~~~)")


def markdown_headings(text: str) -> list[dict]:
    """Headings with their 1-based line, cleaned like the UI's documentOutline (headingIds.ts)."""
    out: list[dict] = []
    fence = False
    for number, line in enumerate(text.splitlines(), 1):
        if _MD_FENCE.match(line):
            fence = not fence
            continue
        if fence:
            continue
        match = _MD_HEADING.match(line)
        if not match:
            continue
        title = re.sub(r"[`*_]", "", re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", match.group(2)))
        out.append({"title": title, "level": len(match.group(1)), "line": number})
    return out


# One pattern per canonical source: the lines a reader jumps to (top-level keys, ADR ids, roadmap nodes).
SOURCE_HEADINGS: dict[str, re.Pattern] = {
    "docs/source/SPEC.yaml": re.compile(r"^([A-Za-z_][\w-]*):"),
    "docs/source/CURRENT_STATE.json": re.compile(r'^  "([^"]+)":'),
    "docs/source/DECISIONS.json": re.compile(r'^    "id":\s*"([^"]+)"'),
    "docs/source/LOG.jsonl": re.compile(r"(?!)"),
    "docs/source/ROADMAP.yaml": re.compile(r"^  - id:\s*([\w.-]+)|^([A-Za-z_][\w-]*):"),
    "docs/source/OPEN_QUESTIONS.json": re.compile(r'^  "([^"]+)":'),
    "docs/handbook/index.yaml": re.compile(r"^([A-Za-z_][\w-]*):"),
    "requirements.txt": re.compile(r"(?!)"),
    "ui/package.json": re.compile(r'^  "([^"]+)":'),
}


def build_sources() -> dict[str, dict]:
    """Where each canonical file and its sections start, for "open in editor" (DEV-DOCS-PORTAL-001)."""
    sources: dict[str, dict] = {}
    for rel, pattern in SOURCE_HEADINGS.items():
        path = ROOT / rel
        if not path.is_file():
            continue
        headings = []
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            match = pattern.match(line)
            if match:
                headings.append({"title": next(g for g in match.groups() if g), "line": number})
        sources[rel] = {
            "source_path": rel,
            "line": 1,
            "headings": headings,
        }
    return sources


def build_handbook() -> dict:
    """Bundle human handbook markdown + nav from docs/handbook/index.yaml.

    Narrative only — does NOT replace docs/source canonical truth.
    """
    index_path = HANDBOOK / "index.yaml"
    if not index_path.exists():
        return {"title": None, "locale": None, "landing": None, "sections": [], "pages": {}}

    index = yaml.safe_load(index_path.read_text(encoding="utf-8")) or {}
    pages: dict[str, dict] = {}
    sections_out: list[dict] = []

    for section in index.get("sections") or []:
        sec = {
            "id": section.get("id"),
            "title": section.get("title"),
            "pages": [],
        }
        for page in section.get("pages") or []:
            rel = str(page.get("path") or "")
            page_id = str(page.get("id") or "")
            if not rel or not page_id:
                continue
            md_path = HANDBOOK / rel
            body = md_path.read_text(encoding="utf-8") if md_path.is_file() else ""
            entry = {
                "id": page_id,
                "title": page.get("title") or page_id,
                "path": rel.replace("\\", "/"),
                "section_id": section.get("id"),
                "body": body,
                "missing": not md_path.is_file(),
            }
            if md_path.is_file():
                entry.update(source_path=rel_path(md_path), line=1, headings=markdown_headings(body))
            pages[page_id] = entry
            sec["pages"].append(
                {"id": page_id, "title": entry["title"], "path": entry["path"]}
            )
        sections_out.append(sec)

    return {
        "title": index.get("title"),
        "locale": index.get("locale"),
        "landing": index.get("landing"),
        "sections": sections_out,
        "pages": pages,
    }


def read_or_empty(path: Path, parse) -> dict:
    """A checkout without docs/source (a UI-only build) gets an empty bundle, not a failed build."""
    if not path.is_file():
        print(f"missing {path.name}: writing an empty section")
        return {}
    return parse(path.read_text(encoding="utf-8")) or {}


def main() -> int:
    bundle = build_bundle()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote {OUT} ({OUT.stat().st_size} bytes)")
    return 0


def build_bundle() -> dict:
    spec = read_or_empty(SOURCE / "SPEC.yaml", yaml.safe_load)
    state = read_or_empty(SOURCE / "CURRENT_STATE.json", json.loads)
    decisions = read_or_empty(SOURCE / "DECISIONS.json", json.loads)
    log = read_jsonl(SOURCE / "LOG.jsonl")

    content = {}
    if CONTENT.exists():
        for md in CONTENT.glob("*.md"):
            content[md.stem] = md.read_text(encoding="utf-8")

    diagrams = {}
    if DIAGRAMS.exists():
        for dj in DIAGRAMS.glob("*.json"):
            diagrams[dj.stem] = json.loads(dj.read_text(encoding="utf-8"))

    packages = {
        "python": parse_requirements(ROOT / "requirements.txt"),
        "npm": parse_package_json(ROOT / "ui" / "package.json"),
    }

    roadmap = None
    roadmap_path = SOURCE / "ROADMAP.yaml"
    if roadmap_path.exists():
        roadmap = yaml.safe_load(roadmap_path.read_text(encoding="utf-8"))

    open_questions = None
    oq_path = SOURCE / "OPEN_QUESTIONS.json"
    if oq_path.exists():
        open_questions = json.loads(oq_path.read_text(encoding="utf-8"))

    # Aggregate lessons from log
    lessons = []
    for entry in log:
        task_id = str(entry.get("task_id") or "")
        area = task_id.split("-")[0].lower() if task_id else "general"
        for lesson in entry.get("lessons") or []:
            text = lesson if isinstance(lesson, str) else json.dumps(lesson, ensure_ascii=False)
            lessons.append(
                {
                    "text": text,
                    "task_id": entry.get("task_id"),
                    "result": entry.get("result"),
                    "timestamp": entry.get("timestamp"),
                    "area": area or "general",
                }
            )

    sorted_log = sorted(log, key=lambda e: str(e.get("timestamp", "")), reverse=True)

    counts = {"SUCCESS": 0, "PARTIAL": 0, "FAILED": 0, "ROLLED_BACK": 0}
    for e in log:
        r = e.get("result")
        if r in counts:
            counts[r] += 1

    return {
        "_generated": True,
        "_do_not_edit": "Generated by scripts/build_docs_bundle.py — DO NOT EDIT MANUALLY",
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "spec": spec,
        "state": state,
        "decisions": decisions,
        "log": sorted_log,
        "log_counts": counts,
        "lessons": lessons,
        "content": content,
        "handbook": build_handbook(),
        "diagrams": diagrams,
        "packages": packages,
        "scenes": build_scenes(),
        "roadmap": roadmap,
        "open_questions": open_questions,
        "sources": build_sources(),
    }


if __name__ == "__main__":
    raise SystemExit(main())
