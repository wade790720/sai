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
#: CURRENT_STATE.json: {"keys": [...], "systems": [...]} moved to state/archive/.
ARCHIVED_KEY = "_archived"
#: ADR statuses that mean "no longer in effect"; their files live in decisions/archive/.
RETIRED_STATUSES = ("deprecated", "superseded")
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
BUDGET_EXEMPT: dict[str, str] = {}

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
        if key.startswith("_"):
            continue  # _index, _archived: layout metadata, not state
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
        if key.startswith("_"):
            continue
        if isinstance(value, dict) and "$file" in value:
            files[key] = base / value["$file"]
        elif isinstance(value, dict) and "$dir" in value:
            for name in value.get("order") or []:
                files[f"{key}.{name}"] = base / value["$dir"] / f"{name}.json"
    return files


def state_archive_files(state_path: Path) -> dict[str, Path]:
    """Archived STATE entries ('key' or 'systems.name') and their files in state/archive/."""
    data = _load_json(state_path)
    archived = data.get(ARCHIVED_KEY) if isinstance(data, dict) else None
    if not isinstance(archived, dict):
        return {}
    base = state_path.parent / "state" / "archive"
    files = {k: base / f"{k}.json" for k in archived.get("keys") or []}
    files.update({f"systems.{n}": base / "systems" / f"{n}.json" for n in archived.get("systems") or []})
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
        archived = [source / rel for rel in index.get("archived") or []]
        for path in archived:
            if not path.is_file():
                errors.append(f"SPEC.yaml archived names a missing file: {_rel(path, source)}")
        for path in sorted((source / "spec" / "archive").glob("*.yaml")):
            if path.resolve() not in {a.resolve() for a in archived}:
                errors.append(f"spec/archive/{path.name} is not listed in SPEC.yaml archived")
        if not errors:
            full = spec_text(spec_path)
            version = str(((yaml.safe_load(full) or {}).get("system") or {}).get("version", ""))
            if str(index.get("system_version", "")) != version:
                errors.append(f"SPEC.yaml system_version {index.get('system_version')!r} != system.version {version!r} in spec/")
            for key in duplicate_top_keys(full):
                errors.append(f"SPEC has the top-level key '{key}' more than once; the later section would silently replace the earlier one")

    state_path = source / STATE_FILE
    data = _load_json(state_path)
    if isinstance(data, dict) and INDEX_KEY in data:
        named = set()
        live = state_part_files(state_path)
        archived = state_archive_files(state_path)
        for key in set(live) & set(archived):
            errors.append(f"CURRENT_STATE '{key}' is both live and archived")
        for key, path in {**live, **archived}.items():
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
            in_archive = row["file"].startswith("decisions/archive/")
            if in_archive != (row.get("status") in RETIRED_STATUSES):
                errors.append(f"{row.get('id')}: status {row.get('status')!r} and location {row['file']} disagree "
                              "(retired ADRs live in decisions/archive/, others do not)")
        for path in sorted((source / "decisions").rglob("*.json")):
            if path.resolve() not in named:
                errors.append(f"{_rel(path, source)} is not in DECISIONS.json (run: python scripts/ctx.py reindex)")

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
    active = [d for d in decisions if d.get("status") not in RETIRED_STATUSES]
    if active:
        last = active[-1]
        lines.append(f"- Decisions: {len(active)} in effect in docs/source/decisions/ ({len(decisions) - len(active)} retired in decisions/archive/); "
                     f"latest {last.get('id')} — {_clip(last.get('title', ''), 120)}.")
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


# --- Archiving (DOCS-ARCHIVE-001): move, never delete -----------------------

def archive_spec_section(source: Path, key: str) -> str:
    """Move one SPEC section to spec/archive/ and list it under `archived`. Text edit, so comments stay."""
    spec_path = source / SPEC_FILE
    hits = [rel for k, rel in spec_sections(spec_path) if k == key]
    if len(hits) != 1:
        raise ValueError(f"SPEC section '{key}': {len(hits)} found")
    rel = hits[0]
    target = f"spec/archive/{Path(rel).name}"
    (source / "spec" / "archive").mkdir(parents=True, exist_ok=True)
    (source / rel).rename(source / target)
    text = _read(spec_path)
    line = f"- {rel}\n"
    if text.count(line) != 1:
        raise ValueError(f"SPEC.yaml lists {rel} {text.count(line)} times")
    text = text.replace(line, "")
    if "\narchived:\n" not in text:
        text = text.rstrip("\n") + "\narchived:\n"
    text = text.rstrip("\n") + f"\n- {target}\n"
    spec_path.write_text(text, encoding="utf-8", newline="\n")
    return target


def archive_state(source: Path, key: str) -> str:
    """Move one CURRENT_STATE entry ('key' or 'systems.name') to state/archive/."""
    state_path = source / STATE_FILE
    data = _load_json(state_path)
    archived = data.setdefault(ARCHIVED_KEY, {"keys": [], "systems": []})
    base = source / "state" / "archive"
    if key.startswith("systems."):
        name = key.split(".", 1)[1]
        order = data["systems"]["order"]
        if name not in order:
            raise ValueError(f"no live system '{name}'")
        src = source / data["systems"]["$dir"] / f"{name}.json"
        dst = base / "systems" / f"{name}.json"
        order.remove(name)
        archived.setdefault("systems", []).append(name)
    else:
        if key not in data or key.startswith("_"):
            raise ValueError(f"no live CURRENT_STATE key '{key}'")
        value = data.pop(key)
        dst = base / f"{key}.json"
        if isinstance(value, dict) and "$file" in value:
            src = source / value["$file"]
        else:
            src = None
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
        archived.setdefault("keys", []).append(key)
    if src is not None:
        dst.parent.mkdir(parents=True, exist_ok=True)
        src.rename(dst)
    # keep the metadata keys first
    ordered = {k: data[k] for k in (INDEX_KEY, ARCHIVED_KEY) if k in data}
    ordered.update({k: v for k, v in data.items() if k not in ordered})
    state_path.write_text(json.dumps(ordered, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return _rel(dst, source)


def archive_adr(source: Path, adr_id: str, status: str, reason: str, superseded_by: Optional[list[str]] = None,
                on: str = "") -> str:
    """Mark one ADR deprecated or superseded, record why, and move it to decisions/archive/."""
    if status not in RETIRED_STATUSES:
        raise ValueError(f"status must be one of {RETIRED_STATUSES}")
    path = source / DECISIONS_FILE
    rows = _load_json(path)
    row = next((r for r in rows if r.get("id") == adr_id), None)
    if row is None:
        raise ValueError(f"no decision {adr_id}")
    src = source / row["file"]
    decision = _load_json(src)
    decision["status"] = status
    retired = {"on": on, "reason": reason}
    if superseded_by:
        retired["superseded_by"] = list(superseded_by)
    decision["retired"] = retired
    rel = f"decisions/archive/{adr_id}.json"
    (source / "decisions" / "archive").mkdir(parents=True, exist_ok=True)
    (source / rel).write_text(json.dumps(decision, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    if src.resolve() != (source / rel).resolve():
        src.unlink()
    rows = [decision_index_row(decision, rel) if r is row else r for r in rows]
    path.write_text(dump_decision_index(rows), encoding="utf-8", newline="\n")
    return rel
