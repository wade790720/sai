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
    retired parts      the file is deleted; the index keeps one line
                       {id or key, title, retired_on, replaced_by} (see retired_index).
                       Retired ADR lines sit in decisions/RETIRED.json, so
                       DECISIONS.json grows only with ADRs in effect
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
#: CURRENT_STATE.json: the list of retired lines. SPEC.yaml calls its list `retired`.
RETIRED_KEY = "_retired"
#: What a retired line holds besides its id or key.
RETIRED_FIELDS = ("title", "retired_on", "replaced_by")
SPEC_FILE = "SPEC.yaml"
STATE_FILE = "CURRENT_STATE.json"
DECISIONS_FILE = "DECISIONS.json"
RETIRED_ADRS_FILE = "decisions/RETIRED.json"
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
BUDGET_EXEMPT: dict[str, str] = {
    "docs/source/state/systems/test-isolation.json": "The isolation state file had two tokens of room, so the SAI-637 note stays here instead of rewriting older notes.",
}

_CJK = re.compile(r"[⺀-鿿가-힯豈-﫿＀-￯　-〿]")
_TOP_KEY = re.compile(r"^([A-Za-z_][\w-]*):")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ADR_ID = re.compile(r"ADR-\d+")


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
        if key.startswith("_"):
            continue
        if isinstance(value, dict) and "$file" in value:
            files[key] = base / value["$file"]
        elif isinstance(value, dict) and "$dir" in value:
            for name in value.get("order") or []:
                files[f"{key}.{name}"] = base / value["$dir"] / f"{name}.json"
    return files


def dump_state_index(data: dict) -> str:
    """The STATE index as text: retired lines last, one per line."""
    body = json.dumps({k: v for k, v in data.items() if k != RETIRED_KEY}, ensure_ascii=False, indent=2)
    retired = data.get(RETIRED_KEY)
    if not retired:
        return body + "\n"
    lines = ",\n".join("    " + json.dumps(row, ensure_ascii=False) for row in retired)
    return body[: body.rindex("\n}")] + f',\n  "{RETIRED_KEY}": [\n{lines}\n  ]\n}}\n'


# --- DECISIONS --------------------------------------------------------------

def _is_decision_index(rows: Any) -> bool:
    return isinstance(rows, list) and bool(rows) and all(
        isinstance(r, dict) and ("file" in r or "retired_on" in r) for r in rows)


def load_decisions(decisions_path: Path) -> list:
    rows = _load_json(decisions_path)
    if not _is_decision_index(rows):
        return rows
    return [_load_json(decisions_path.parent / row["file"]) for row in rows if "file" in row]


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
        for path in sorted((source / "spec").rglob("*.yaml")):
            if path.resolve() not in named:
                errors.append(f"{_rel(path, source)} is not listed in SPEC.yaml sections")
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
            if "file" not in row:
                errors.append(
                    f"DECISIONS.json row {row.get('id')} has no file: a retired ADR's line belongs in {RETIRED_ADRS_FILE}"
                )
                continue
            path = source / row["file"]
            if not path.is_file():
                errors.append(f"DECISIONS.json names a missing file for {row.get('id')}: {row['file']}")
                continue
            named.add(path.resolve())
            full = _load_json(path)
            if decision_index_row(full, row["file"]) != row:
                errors.append(f"DECISIONS.json row {row.get('id')} differs from {row['file']} (run: python scripts/ctx.py reindex)")
        for path in adr_files(source):
            if path.resolve() not in named:
                errors.append(f"{_rel(path, source)} is not in DECISIONS.json (run: python scripts/ctx.py reindex)")

    errors.extend(_check_retired(source))
    return errors, warnings


def adr_files(source: Path) -> list[Path]:
    retired = (source / RETIRED_ADRS_FILE).resolve()
    return [p for p in sorted((source / "decisions").rglob("*.json")) if p.resolve() != retired]


def _retired_adr_rows(source: Path) -> list[dict]:
    path = source / RETIRED_ADRS_FILE
    return _load_json(path) if path.is_file() else []


def _live_names(source: Path) -> dict[str, set[str]]:
    """Every name that still has content, per kind, as a retired line would spell it."""
    state = _load_json(source / STATE_FILE)
    live_state = set(state_part_files(source / STATE_FILE))
    if isinstance(state, dict) and INDEX_KEY in state:
        live_state |= {k for k in state if not k.startswith("_")}
    rows = _load_json(source / DECISIONS_FILE)
    adrs = {str(r.get("id")) for r in rows if "file" in r} if _is_decision_index(rows) else set()
    adrs |= {p.stem for p in adr_files(source)}
    sections = (spec_index(source / SPEC_FILE) or {}).get("sections") or []
    spec = {_first_key(_read(source / rel)) or "" for rel in sections if (source / rel).is_file()}
    return {"spec": spec, "state": live_state, "adr": adrs}


def _check_retired(source: Path) -> list[str]:
    """A retired line is complete, names nothing that still has content, and names real ADRs."""
    errors = []
    retired = retired_index(source)
    live = _live_names(source)
    known_adrs = live["adr"] | set(retired["adr"])
    for kind, lines in retired.items():
        for name, line in lines.items():
            label = f"retired {kind} '{name}'"
            for field in RETIRED_FIELDS:
                if not isinstance(line.get(field), str) or not line[field].strip():
                    errors.append(f"{label}: needs '{field}' (title, retired_on, replaced_by; replaced_by may be 'nothing')")
            if not _DATE.match(str(line.get("retired_on", ""))):
                errors.append(f"{label}: retired_on must be YYYY-MM-DD")
            if name in live[kind]:
                errors.append(f"{label} is also live: a retired part has no file and no live index line")
            for adr in _ADR_ID.findall(str(line.get("replaced_by", ""))):
                if adr not in known_adrs:
                    errors.append(
                        f"{label}: replaced_by names {adr}, which is in neither DECISIONS.json nor {RETIRED_ADRS_FILE}"
                    )
    return errors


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
        lines.append(
            f"- Decisions: {len(decisions)} in effect in docs/source/decisions/ "
            f"({len(retired_index(source)['adr'])} retired: one line each in {RETIRED_ADRS_FILE}, content in git history); "
            f"latest {last.get('id')}: {_clip(last.get('title', ''), 120)}."
        )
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


# --- Retiring: delete the file, keep one index line -------------------------

def retired_index(source: Path) -> dict[str, dict[str, dict]]:
    """The retired lines of the three indexes: {'spec': {key: line}, 'state': {key: line}, 'adr': {id: line}}."""
    spec = spec_index(source / SPEC_FILE) or {}
    state = _load_json(source / STATE_FILE)
    return {
        "spec": {str(r.get("key")): r for r in spec.get("retired") or []},
        "state": {str(r.get("key")): r for r in (state.get(RETIRED_KEY) or [] if isinstance(state, dict) else [])},
        "adr": {str(r.get("id")): r for r in _retired_adr_rows(source)},
    }


#: Where the deleted file of each kind was, as a git pathspec; `**/` also matches the old archive/ folders.
_HISTORY_GLOB = {
    "spec": "docs/source/spec/**/{name}.yaml",
    "state": "docs/source/state/**/{name}.json",
    "adr": "docs/source/decisions/**/{name}.json",
}


def retired_note(kind: str, name: str, line: dict) -> str:
    """What a reader gets for a retired id: its index line and how to read the deleted content."""
    glob = _HISTORY_GLOB[kind].format(name=name.rsplit(".", 1)[-1])
    return "\n".join([
        f"# {name} was retired on {line.get('retired_on')}: {line.get('title')}",
        f"# replaced by: {line.get('replaced_by')}",
        "# The file is deleted. Its content is in git history:",
        f'#   git log -1 -p --diff-filter=D -- ":(glob){glob}"',
    ])


def _retired_line(name_field: str, name: str, title: str, on: str, replaced_by: str) -> dict:
    return {name_field: name, "title": title, "retired_on": on, "replaced_by": replaced_by or "nothing"}


def retire_spec_section(source: Path, key: str, title: str, on: str, replaced_by: str = "nothing") -> None:
    """Delete one SPEC section file and list it under `retired`. Text edit, so comments stay."""
    spec_path = source / SPEC_FILE
    hits = [rel for k, rel in spec_sections(spec_path) if k == key]
    if len(hits) != 1:
        raise ValueError(f"SPEC section '{key}': {len(hits)} found")
    rel = hits[0]
    text = _read(spec_path)
    line = f"- {rel}\n"
    if text.count(line) != 1:
        raise ValueError(f"SPEC.yaml lists {rel} {text.count(line)} times")
    text = text.replace(line, "")
    if "\nretired:\n" not in text:
        text = text.rstrip("\n") + "\nretired:\n"
    # JSON is a YAML flow mapping, and its quoted date stays a string instead of a YAML timestamp.
    text = text.rstrip("\n") + "\n- " + json.dumps(_retired_line("key", key, title, on, replaced_by), ensure_ascii=False) + "\n"
    (source / rel).unlink()
    spec_path.write_text(text, encoding="utf-8", newline="\n")


def retire_state(source: Path, key: str, title: str, on: str, replaced_by: str = "nothing") -> None:
    """Delete one CURRENT_STATE entry ('key', or 'dir.name' such as systems.<name>) and list it under _retired."""
    state_path = source / STATE_FILE
    data = _load_json(state_path)
    head, _, name = key.partition(".")
    value = data.get(head)
    if head.startswith("_") or head not in data:
        raise ValueError(f"no live CURRENT_STATE key '{head}'")
    is_dir = isinstance(value, dict) and "$dir" in value
    if name:
        if not is_dir or name not in (value.get("order") or []):
            raise ValueError(f"no live CURRENT_STATE entry '{key}'")
        value["order"].remove(name)
        (source / value["$dir"] / f"{name}.json").unlink()
    elif is_dir:
        raise ValueError(f"'{head}' is a folder of entries: retire each as {head}.<name>")
    else:
        data.pop(head)
        if isinstance(value, dict) and "$file" in value:
            (source / value["$file"]).unlink()
    data.setdefault(RETIRED_KEY, []).append(_retired_line("key", key, title, on, replaced_by))
    state_path.write_text(dump_state_index(data), encoding="utf-8", newline="\n")


def retire_adr(source: Path, adr_id: str, on: str, replaced_by: str = "nothing") -> None:
    """Delete one ADR file; its index row moves to decisions/RETIRED.json as the retired line."""
    path = source / DECISIONS_FILE
    rows = _load_json(path)
    row = next((r for r in rows if r.get("id") == adr_id and "file" in r), None)
    if row is None:
        raise ValueError(f"no decision in effect with id {adr_id}")
    retired = [*_retired_adr_rows(source), _retired_line("id", adr_id, row.get("title", ""), on, replaced_by)]
    (source / row["file"]).unlink()
    (source / RETIRED_ADRS_FILE).write_text(dump_decision_index(retired), encoding="utf-8", newline="\n")
    path.write_text(dump_decision_index([r for r in rows if r is not row]), encoding="utf-8", newline="\n")
