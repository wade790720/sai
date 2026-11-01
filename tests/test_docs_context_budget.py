"""Split canonical docs and the reading budget (DOCS-CONTEXT-BUDGET-001)."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest
import yaml

from sai import docs_source as ds

REPO = Path(__file__).resolve().parent.parent
SOURCE = REPO / "docs" / "source"


def _load_script(name: str):
    spec = importlib.util.spec_from_file_location(name, REPO / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


@pytest.fixture
def split_tree(tmp_path: Path) -> Path:
    """A tiny split docs/source: two SPEC sections (one key twice), STATE with $file and $dir, two ADRs."""
    src = tmp_path / "docs" / "source"
    _write(src / "spec" / "system.yaml", 'system:\n  version: "1.2"\n# trailing comment\n')
    _write(src / "spec" / "growth.yaml", "growth:\n  a: 1\n")
    _write(src / "spec" / "growth-2.yaml", "growth:\n  a: 2\n")
    _write(src / "SPEC.yaml", yaml.safe_dump({
        "_index": "test", "system_version": "1.2",
        "sections": ["spec/system.yaml", "spec/growth.yaml", "spec/growth-2.yaml"],
    }, sort_keys=False))
    _write(src / "state" / "phase.json", json.dumps("long phase text") + "\n")
    _write(src / "state" / "systems" / "b.json", json.dumps({"status": "verified"}) + "\n")
    _write(src / "state" / "systems" / "a.json", json.dumps({"status": "partial"}) + "\n")
    _write(src / "CURRENT_STATE.json", json.dumps({
        "_index": "test", "last_updated": "2026-11-01", "phase": {"$file": "state/phase.json"},
        "systems": {"$dir": "state/systems", "order": ["b", "a"]},
    }))
    for i, title in ((1, "One"), (2, "Two")):
        _write(src / "decisions" / f"ADR-00{i}.json", json.dumps(
            {"id": f"ADR-00{i}", "title": title, "status": "accepted", "decision": "x"}))
    rows = [ds.decision_index_row(json.loads((src / "decisions" / f"ADR-00{i}.json").read_text()), f"decisions/ADR-00{i}.json")
            for i in (1, 2)]
    _write(src / "DECISIONS.json", ds.dump_decision_index(rows))
    return src


def test_split_tree_loads_like_the_single_files(split_tree):
    assert ds.spec_text(split_tree / "SPEC.yaml") == (
        'system:\n  version: "1.2"\n# trailing comment\ngrowth:\n  a: 1\ngrowth:\n  a: 2\n')
    assert ds.load_spec(split_tree / "SPEC.yaml") == {"system": {"version": "1.2"}, "growth": {"a": 2}}
    state = ds.load_state(split_tree / "CURRENT_STATE.json")
    assert state == {"last_updated": "2026-11-01", "phase": "long phase text",
                     "systems": {"b": {"status": "verified"}, "a": {"status": "partial"}}}
    assert list(state["systems"]) == ["b", "a"], "order comes from the index, not the file names"
    assert [d["decision"] for d in ds.load_decisions(split_tree / "DECISIONS.json")] == ["x", "x"]
    errors, _ = ds.check_layout(split_tree)
    assert any("'growth' more than once" in e for e in errors), "a repeated SPEC key is an error, not a warning"


def test_single_files_still_load(tmp_path):
    spec = _write(tmp_path / "SPEC.yaml", 'system:\n  version: "9.9"\n')
    state = _write(tmp_path / "CURRENT_STATE.json", '{"systems": {"x": {"status": "verified"}}}')
    decisions = _write(tmp_path / "DECISIONS.json", '[{"id": "ADR-001", "status": "accepted"}]')
    assert ds.load_spec(spec)["system"]["version"] == "9.9"
    assert ds.load_state(state) == {"systems": {"x": {"status": "verified"}}}
    assert ds.load_decisions(decisions) == [{"id": "ADR-001", "status": "accepted"}]


@pytest.mark.parametrize("damage, expected", [
    (lambda s: (s / "spec" / "growth.yaml").unlink(), "missing section file"),
    (lambda s: _write(s / "spec" / "stray.yaml", "stray: 1\n"), "not listed in SPEC.yaml"),
    (lambda s: _write(s / "spec" / "growth.yaml", "growth: 1\nother: 2\n"), "exactly one top-level key"),
    (lambda s: _write(s / "spec" / "system.yaml", 'system:\n  version: "1.3"\n'), "system_version"),
    (lambda s: (s / "state" / "systems" / "a.json").unlink(), "missing file for 'systems.a'"),
    (lambda s: _write(s / "state" / "orphan.json", "1\n"), "not named in CURRENT_STATE.json"),
    (lambda s: _write(s / "decisions" / "ADR-002.json", json.dumps(
        {"id": "ADR-002", "title": "Renamed", "status": "accepted"})), "differs from decisions/ADR-002.json"),
    (lambda s: _write(s / "decisions" / "ADR-003.json", json.dumps(
        {"id": "ADR-003", "title": "New", "status": "proposed"})), "not in DECISIONS.json"),
])
def test_layout_check_catches_index_drift(split_tree, damage, expected):
    damage(split_tree)
    errors, _ = ds.check_layout(split_tree)
    assert any(expected in e for e in errors), errors


def test_budget_fails_an_oversized_tier0_and_respects_exemptions(tmp_path, monkeypatch):
    _write(tmp_path / "AGENTS.md", "word " * 12000)
    _write(tmp_path / "docs" / "source" / "BRIEF.md", "# brief\n")
    _write(tmp_path / ".cursor" / "rules" / "always.mdc", "---\nalwaysApply: true\n---\nshort\n")
    _write(tmp_path / ".cursor" / "rules" / "optional.mdc", "---\nalwaysApply: false\n---\n" + "x " * 50000)
    big = _write(tmp_path / "docs" / "source" / "state" / "big.json", json.dumps("y " * 20000))
    errors = ds.check_budget(tmp_path)
    assert any(e.startswith("reading budget: tier0") for e in errors)
    assert any("AGENTS.md is" in e for e in errors)
    assert not any("optional.mdc" in e for e in errors), "only alwaysApply rules count toward tier 0"
    assert any("state/big.json" in e for e in errors)
    monkeypatch.setitem(ds.BUDGET_EXEMPT, "docs/source/state/big.json", "test")
    assert not any("state/big.json" in e for e in ds.check_budget(tmp_path))
    assert big.is_file()


def test_estimate_counts_cjk_per_character():
    assert ds.estimate_tokens("知識庫") == 3
    assert ds.estimate_tokens("a" * 36) == 10


def test_repo_layout_brief_and_budget_hold():
    errors, _ = ds.check_layout(SOURCE)
    assert errors == []
    assert (SOURCE / ds.BRIEF_FILE).read_text(encoding="utf-8") == ds.build_brief(SOURCE)
    assert ds.check_budget(REPO) == []
    tier0 = next(r for r in ds.budget_report(REPO) if r["name"].startswith("tier0"))
    assert tier0["tokens"] <= ds.BUDGETS["tier0"]


def test_repo_spec_index_names_every_section_once():
    index = ds.spec_index(SOURCE / ds.SPEC_FILE)
    assert index is not None and len(index["sections"]) == len(set(index["sections"]))
    assert index["system_version"] == ds.load_spec(SOURCE / ds.SPEC_FILE)["system"]["version"]


def test_log_tail_filters_and_keeps_order(tmp_path):
    log = _write(tmp_path / "LOG.jsonl", "\n".join(json.dumps(
        {"timestamp": f"2026-11-0{i}T00:00:00+08:00", "task_id": t, "objective": f"o{i}", "result": "SUCCESS"})
        for i, t in enumerate(["A-1", "B-1", "A-2", "C-1"], 1)) + "\n")
    assert [r["task_id"] for r in ds.log_tail(log, n=2)] == ["A-2", "C-1"]
    assert [r["task_id"] for r in ds.log_tail(log, n=5, task="a-")] == ["A-1", "A-2"]
    assert ds.log_line(ds.log_tail(log, n=1)[0]) == "2026-11-04 C-1 [SUCCESS] o4"


def test_bundle_still_carries_whole_documents():
    builder = _load_script("build_docs_bundle")
    bundle = builder.build_bundle()
    assert bundle["spec"] == ds.load_spec(SOURCE / ds.SPEC_FILE)
    assert bundle["state"] == ds.load_state(SOURCE / ds.STATE_FILE)
    assert bundle["decisions"] == ds.load_decisions(SOURCE / ds.DECISIONS_FILE)
    adr_lines = {h["title"] for h in bundle["sources"]["docs/source/DECISIONS.json"]["headings"]}
    assert {d["id"] for d in bundle["decisions"]} <= adr_lines, "every ADR keeps a line to open in the editor"


# --- Archiving (DOCS-ARCHIVE-001): move, never delete -------------------------

def test_archive_moves_parts_and_keeps_the_layout_valid(split_tree):
    split_tree_spec = split_tree / "SPEC.yaml"
    (split_tree / "spec" / "growth-2.yaml").unlink()  # one growth section, so the tree starts valid
    text = split_tree_spec.read_text().replace("- spec/growth-2.yaml\n", "")
    split_tree_spec.write_text(text)
    assert ds.check_layout(split_tree)[0] == []

    assert ds.archive_spec_section(split_tree, "growth") == "spec/archive/growth.yaml"
    assert "growth" not in ds.load_spec(split_tree_spec)
    assert "archived:\n- spec/archive/growth.yaml" in split_tree_spec.read_text()

    ds.archive_state(split_tree, "systems.a")
    ds.archive_state(split_tree, "phase")
    ds.archive_state(split_tree, "last_updated")  # an inline value gets its own archive file
    state = ds.load_state(split_tree / "CURRENT_STATE.json")
    assert state == {"systems": {"b": {"status": "verified"}}}
    assert json.loads((split_tree / "state" / "archive" / "systems" / "a.json").read_text()) == {"status": "partial"}
    assert json.loads((split_tree / "state" / "archive" / "last_updated.json").read_text()) == "2026-11-01"

    ds.archive_adr(split_tree, "ADR-001", "superseded", "replaced", ["ADR-002"], on="2026-11-01")
    archived = json.loads((split_tree / "decisions" / "archive" / "ADR-001.json").read_text())
    assert archived["status"] == "superseded" and archived["decision"] == "x"
    assert archived["retired"] == {"on": "2026-11-01", "reason": "replaced", "superseded_by": ["ADR-002"]}
    assert not (split_tree / "decisions" / "ADR-001.json").exists()
    assert len(ds.load_decisions(split_tree / "DECISIONS.json")) == 2, "a retired ADR is still history"

    assert ds.check_layout(split_tree)[0] == []


def test_layout_check_catches_archive_drift(split_tree):
    (split_tree / "spec" / "growth-2.yaml").unlink()
    (split_tree / "SPEC.yaml").write_text((split_tree / "SPEC.yaml").read_text().replace("- spec/growth-2.yaml\n", ""))
    ds.archive_adr(split_tree, "ADR-002", "deprecated", "old", on="2026-11-01")
    _write(split_tree / "spec" / "archive" / "stray.yaml", "stray: 1\n")
    _write(split_tree / "state" / "archive" / "stray.json", "1\n")
    rows = json.loads((split_tree / "DECISIONS.json").read_text())
    rows[0]["status"] = "deprecated"  # retired status, but the file is not in archive/
    (split_tree / "decisions" / "ADR-001.json").write_text(json.dumps({**json.loads(
        (split_tree / "decisions" / "ADR-001.json").read_text()), "status": "deprecated"}))
    (split_tree / "DECISIONS.json").write_text(ds.dump_decision_index(rows))
    errors, _ = ds.check_layout(split_tree)
    assert any("spec/archive/stray.yaml is not listed" in e for e in errors), errors
    assert any("state/archive/stray.json is not named" in e for e in errors), errors
    assert any("ADR-001: status 'deprecated' and location" in e for e in errors), errors
    assert not any("ADR-002" in e for e in errors), errors


def test_repo_retired_adrs_live_in_archive_and_the_brief_counts_only_active():
    rows = json.loads((SOURCE / ds.DECISIONS_FILE).read_text(encoding="utf-8"))
    retired = [r for r in rows if r["status"] in ds.RETIRED_STATUSES]
    assert retired and all(r["file"].startswith("decisions/archive/") for r in retired)
    brief = (SOURCE / ds.BRIEF_FILE).read_text(encoding="utf-8")
    assert f"{len(rows) - len(retired)} in effect" in brief
