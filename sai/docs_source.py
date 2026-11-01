"""Load and check the canonical docs in docs/source (DOCS-CONTEXT-BUDGET-001).

SPEC.yaml, CURRENT_STATE.json and DECISIONS.json are small indexes. Their
content lives in docs/source/spec/, state/ and decisions/, so a person or an
agent reads only the part a task needs. Code that needs a whole document
loads it here; the result is the same object the single file used to parse to.

    SPEC.yaml          `sections`: files under spec/, concatenated in order
                       (plain text, so comments and duplicate keys behave as before)
    CURRENT_STATE.json each key is inline, {"$file": path} or
                       {"$dir": dir, "order": [names]} (one JSON file per name)
    DECISIONS.json     rows {id, title, status, ..., "file"}; each file holds one ADR
    LOG.jsonl          unchanged single file (row numbers are referenced by
                       scripts/verify_log_corrections.py)

A file without an index (an old checkout, a test fixture) loads as before.
Standard library plus PyYAML only: scripts import this without installing Sai.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Optional

import yaml

INDEX_KEY = "_index"
SPEC_FILE = "SPEC.yaml"
STATE_FILE = "CURRENT_STATE.json"
DECISIONS_FILE = "DECISIONS.json"
LOG_FILE = "LOG.jsonl"
BRIEF_FILE = "BRIEF.md"

#: Reading budget, in estimated tokens. Tier 0 is what every session loads.
BUDGETS = {
    "tier0": 8000,
    "agents": 2500,
    "brief": 3000,
    "part": 8000,
}

#: Files allowed over the part budget, each with the reason. Splitting them would
#: change their content, which this layout never does. Shrink, then remove here.
BUDGET_EXEMPT = {
    "docs/source/state/systems/knowledge-intake-pipeline.json":
        "one ~8.4k-token `note` string of ticket history; trimming it is a content change for its own ticket",
}

_CJK = re.compile(r"[⺀-鿿가-힯豈-﫿＀-￯　-〿]")
_TOP_KEY = re.compile(r"^([A-Za-z_][\w-]*):")


def estimate_tokens(text: str) -> int:
    """Rough token count: one per CJK character, one per 3.6 other characters."""
    cjk = len(_CJK.findall(text))
    return round(cjk + (len(text) - cjk) / 3.6)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _load_json(path: Path) -> Any:
    return json.loads(_read(path))


# --- SPEC -------------------------------------------------------------------

def spec_index(spec_path: Path) -> Optional[dict]:
    """The parsed index, or None when SPEC.yaml is a whole SPEC."""
    data = yaml.safe_load(_read(spec_path))
    if isinstance(data, dict) and INDEX_KEY in data and isinstance(data.get("sections"), list):
        return data
    return None


def spec_text(spec_path: Path) -> str:
    """The whole SPEC as one YAML text, byte for byte what the single file held."""
    index = spec_index(spec_path)
    if index is None:
        return _read(spec_path)
    return "".join(_read(spec_path.parent / rel) for rel in index["sections"])


def load_spec(spec_path: Path) -> dict:
    data = yaml.safe_load(spec_text(spec_path))
    return data if isinstance(data, dict) else {}


def _first_key(text: str) -> Optional[str]:
    """The top-level key a section file holds: its first line that is not blank or a comment."""
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        match = _TOP_KEY.match(line)
        return match.group(1) if match else None
    return None


def spec_sections(spec_path: Path) -> list[tuple[str, str]]:
    """(top-level key, file) for each section, in SPEC order."""
    index = spec_index(spec_path)
    if index is None:
        return []
    out = []
    for rel in index["sections"]:
        out.append((_first_key(_read(spec_path.parent / rel)) or "", rel))
    return out


def duplicate_top_keys(text: str) -> list[str]:
    seen: set[str] = set()
    dupes: list[str] = []
    for line in text.splitlines():
        match = _TOP_KEY.match(line)
        if match:
            key = match.group(1)
            if key in seen and key not in dupes:
                dupes.append(key)
            seen.add(key)
    return dupes


# --- CURRENT_STATE ----------------------------------------------------------

def _is_ref(value: Any) -> bool:
    return isinstance(value, dict) and ("$file" in value or "$dir" in value)


def load_state(state_path: Path) -> dict:
    data = _load_json(state_path)
    if not isinstance(data, dict) or INDEX_KEY not in data:
        return data
    base = state_path.parent
    out: dict[str, Any] = {}
    for key, value in data.items():
        if key == INDEX_KEY:
            continue
        if isinstance(value, dict) and "$file" in value:
            out[key] = _load_json(base / value["$file"])
        elif isinstance(value, dict) and "$dir" in value:
            folder = base / value["$dir"]
            out[key] = {name: _load_json(folder / f"{name}.json") for name in value.get("order") or []}
        else:
            out[key] = value
    return out


def state_part_files(state_path: Path) -> dict[str, Path]:
    """Every file the STATE index names, keyed 'key' or 'key.name'."""
    data = _load_json(state_path)
    files: dict[str, Path] = {}
    if not isinstance(data, dict) or INDEX_KEY not in data:
        return files
    base = state_path.parent
    for key, value in data.items():
        if isinstance(value, dict) and "$file" in value:
            files[key] = base / value["$file"]
        elif isinstance(value, dict) and "$dir" in value:
            for name in value.get("order") or []:
                files[f"{key}.{name}"] = base / value["$dir"] / f"{name}.json"
    return files


# --- DECISIONS --------------------------------------------------------------

def _is_decision_index(rows: Any) -> bool:
    return isinstance(rows, list) and bool(rows) and all(isinstance(r, dict) and "file" in r for r in rows)


def load_decisions(decisions_path: Path) -> list:
    rows = _load_json(decisions_path)
    if not _is_decision_index(rows):
        return rows
    return [_load_json(decisions_path.parent / row["file"]) for row in rows]


INDEX_FIELDS = ("id", "title", "status", "date", "area")


def decision_index_row(decision: dict, rel: str) -> dict:
    row = {k: decision[k] for k in INDEX_FIELDS if k in decision}
    row["file"] = rel
    return row


def dump_decision_index(rows: list[dict]) -> str:
    """One ADR per line, so the index stays short and each id has its own line."""
    body = ",\n".join("  " + json.dumps(row, ensure_ascii=False) for row in rows)
    return "[\n" + body + "\n]\n"


# --- LOG --------------------------------------------------------------------

def load_log(log_path: Path) -> list[dict]:
    if not log_path.exists():
        return []
    return [json.loads(line) for line in _read(log_path).splitlines() if line.strip()]


def log_tail(log_path: Path, n: int = 5, task: Optional[str] = None) -> list[dict]:
    rows = load_log(log_path)
    if task:
        needle = task.lower()
        rows = [r for r in rows if needle in str(r.get("task_id", "")).lower()]
    return rows[-n:] if n > 0 else rows


def log_line(row: dict, width: int = 160) -> str:
    objective = " ".join(str(row.get("objective") or "").split())
    if len(objective) > width:
        objective = objective[: width - 1] + "…"
    return f"{str(row.get('timestamp', ''))[:10]} {row.get('task_id', '')} [{row.get('result', '')}] {objective}"


# --- Layout and budget checks -----------------------------------------------

def _rel(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def check_layout(source: Path) -> tuple[list[str], list[str]]:
    """Index <-> file consistency for the split sources. (errors, warnings)"""
    errors: list[str] = []
    warnings: list[str] = []

    spec_path = source / SPEC_FILE
    index = spec_index(spec_path)
    if index is not None:
        named = []
        for rel in index["sections"]:
            path = source / rel
            if not path.is_file():
                errors.append(f"SPEC.yaml names a missing section file: {rel}")
                continue
            named.append(path.resolve())
            text = _read(path)
            keys = [m.group(1) for m in map(_TOP_KEY.match, text.splitlines()) if m]
            if len(keys) != 1 or _first_key(text) is None:
                errors.append(f"{rel}: a section file holds exactly one top-level key, before any other content ({len(keys)} found)")
            if not text.endswith("\n"):
                errors.append(f"{rel}: must end with a newline")
        for path in sorted((source / "spec").glob("*.yaml")):
            if path.resolve() not in named:
                errors.append(f"spec/{path.name} is not listed in SPEC.yaml sections")
        if not errors:
            full = spec_text(spec_path)
            version = str(((yaml.safe_load(full) or {}).get("system") or {}).get("version", ""))
            if str(index.get("system_version", "")) != version:
                errors.append(f"SPEC.yaml system_version {index.get('system_version')!r} != system.version {version!r} in spec/")
            for key in duplicate_top_keys(full):
                warnings.append(f"SPEC has the top-level key '{key}' more than once; the later section replaces the earlier one when parsed")

    state_path = source / STATE_FILE
    data = _load_json(state_path)
    if isinstance(data, dict) and INDEX_KEY in data:
        named = set()
        for key, path in state_part_files(state_path).items():
            if not path.is_file():
                errors.append(f"CURRENT_STATE.json names a missing file for '{key}': {_rel(path, source)}")
            named.add(path.resolve())
        for key, value in data.items():
            if isinstance(value, dict) and "$dir" in value:
                order = value.get("order") or []
                if len(order) != len(set(order)):
                    errors.append(f"CURRENT_STATE.json {key}.order has duplicate names")
        for path in sorted((source / "state").rglob("*.json")):
            if path.resolve() not in named:
                errors.append(f"{_rel(path, source)} is not named in CURRENT_STATE.json")

    decisions_path = source / DECISIONS_FILE
    rows = _load_json(decisions_path)
    if _is_decision_index(rows):
        named = set()
        for row in rows:
            path = source / row["file"]
            if not path.is_file():
                errors.append(f"DECISIONS.json names a missing file for {row.get('id')}: {row['file']}")
                continue
            named.add(path.resolve())
            full = _load_json(path)
            if decision_index_row(full, row["file"]) != row:
                errors.append(f"DECISIONS.json row {row.get('id')} differs from {row['file']} (run: python scripts/ctx.py reindex)")
        for path in sorted((source / "decisions").glob("*.json")):
            if path.resolve() not in named:
                errors.append(f"decisions/{path.name} is not in DECISIONS.json (run: python scripts/ctx.py reindex)")

    return errors, warnings


def always_on_rules(root: Path) -> list[Path]:
    """Cursor rules loaded into every session (alwaysApply: true)."""
    out = []
    for path in sorted((root / ".cursor" / "rules").glob("*.mdc")):
        head = _read(path).split("---", 2)
        if len(head) >= 3 and re.search(r"^alwaysApply:\s*true\s*$", head[1], re.M):
            out.append(path)
    return out


def budget_report(root: Path) -> list[dict]:
    """One row per checked file or group: {name, tokens, limit}."""
    source = root / "docs" / "source"
    rows: list[dict] = []

    def add(name: str, tokens: int, limit: int) -> None:
        rows.append({"name": name, "tokens": tokens, "limit": limit})

    agents = root / "AGENTS.md"
    brief = source / BRIEF_FILE
    tier0 = [agents, brief, *always_on_rules(root)]
    add("tier0 (" + ", ".join(_rel(p, root) for p in tier0) + ")",
        sum(estimate_tokens(_read(p)) for p in tier0 if p.is_file()), BUDGETS["tier0"])
    if agents.is_file():
        add("AGENTS.md", estimate_tokens(_read(agents)), BUDGETS["agents"])
    if brief.is_file():
        add("docs/source/BRIEF.md", estimate_tokens(_read(brief)), BUDGETS["brief"])
    for name in (SPEC_FILE, STATE_FILE, DECISIONS_FILE):
        path = source / name
        if path.is_file():
            add(f"docs/source/{name}", estimate_tokens(_read(path)), BUDGETS["part"])
    for folder in ("spec", "state", "decisions"):
        for path in sorted((source / folder).rglob("*")):
            if path.is_file():
                add(_rel(path, root), estimate_tokens(_read(path)), BUDGETS["part"])
    return rows


def check_budget(root: Path) -> list[str]:
    errors = []
    for row in budget_report(root):
        if row["tokens"] > row["limit"] and row["name"] not in BUDGET_EXEMPT:
            errors.append(f"reading budget: {row['name']} is ~{row['tokens']} tokens, limit {row['limit']}")
    return errors


# --- BRIEF ------------------------------------------------------------------

def _clip(text: Any, width: int) -> str:
    flat = " ".join(str(text).split())
    return flat if len(flat) <= width else flat[: width - 1] + "…"


def _status_word(value: Any) -> str:
    raw = value.get("status", "") if isinstance(value, dict) else value
    return str(raw).split(";")[0].split(" ")[0].strip().lower() or "?"


def build_brief(source: Path) -> str:
    """The Tier-0 summary every session reads. Deterministic: same sources, same text."""
    spec = load_spec(source / SPEC_FILE)
    state = load_state(source / STATE_FILE)
    decisions = load_decisions(source / DECISIONS_FILE)
    oq_path = source / "OPEN_QUESTIONS.json"
    open_questions = (_load_json(oq_path).get("open") or []) if oq_path.is_file() else []

    version = (spec.get("system") or {}).get("version", "?")
    lines = [
        "# Sai BRIEF",
        "",
        "<!-- Generated by `python scripts/ctx.py brief --write` from docs/source. Do not edit by hand. -->",
        "",
        f"SPEC {version} · CURRENT_STATE updated {state.get('last_updated', '?')} · {state.get('label', '')}".rstrip(" ·"),
        "",
        "## Phase",
        "",
        _clip(state.get("phase", ""), 700),
        "",
    ]

    priorities = state.get("next_priorities") or []
    if isinstance(priorities, list) and priorities:
        lines += [f"## Next priorities (first 5 of {len(priorities)}; all: `python scripts/ctx.py state next_priorities`)", ""]
        lines += [f"- {_clip(p, 260)}" for p in priorities[:5]]
        lines.append("")

    systems = state.get("systems") or {}
    if isinstance(systems, dict) and systems:
        counts: dict[str, int] = {}
        for value in systems.values():
            word = _status_word(value)
            counts[word] = counts.get(word, 0) + 1
        summary = ", ".join(f"{n} {w}" for w, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))
        lines += ["## Systems", "", f"{len(systems)} systems: {summary}.", ""]
        open_items = [(k, _status_word(v)) for k, v in systems.items() if _status_word(v) not in ("verified", "legacy")]
        if open_items:
            lines.append("Not verified: " + ", ".join(f"{k} ({w})" for k, w in open_items) + ".")
            lines.append("")

    lines += ["## Where the rest is", ""]
    keys = [key for key, _ in spec_sections(source / SPEC_FILE)] or list(spec)
    lines.append(f"- SPEC sections ({len(keys)}), one file each in docs/source/spec/: " + ", ".join(keys) + ".")
    state_keys = [k for k in state if k not in ("systems",)]
    lines.append("- CURRENT_STATE parts: systems (docs/source/state/systems/<name>.json), " + ", ".join(state_keys) + ".")
    if decisions:
        last = decisions[-1]
        lines.append(f"- Decisions: {len(decisions)} ADRs in docs/source/decisions/; latest {last.get('id')} — {_clip(last.get('title', ''), 120)}.")
    lines.append(f"- Open questions: {len(open_questions)} in docs/source/OPEN_QUESTIONS.json.")
    lines += [
        "",
        "## Read one part",
        "",
        "```",
        "python scripts/ctx.py spec <key>          # a SPEC section",
        "python scripts/ctx.py state <key>         # a CURRENT_STATE part; systems.<name> for one system",
        "python scripts/ctx.py adr <id>            # one decision",
        "python scripts/ctx.py log --task <id> --n 5",
        "python scripts/ctx.py budget              # reading budget table",
        "```",
        "",
    ]
    return "\n".join(lines)
