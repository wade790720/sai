"""CI runs the rules in .semgrep/rules, but a rule that scans nothing or stops nothing leaves CI green.

A path that names no file, a severity under ERROR (the scan reads only ERROR) and an example file that is gone all do that.
"""

import re
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
RULES = ROOT / ".semgrep" / "rules"
EXAMPLE_SUFFIX = {"python": ".py", "typescript": ".ts", "javascript": ".ts"}


def _rules() -> list[tuple[Path, dict[str, Any]]]:
    rules = [
        (file, rule)
        for file in sorted(RULES.glob("*.yaml"))
        for rule in yaml.safe_load(file.read_text(encoding="utf-8"))["rules"]
    ]
    assert rules
    return rules


def test_every_path_of_a_semgrep_rule_names_a_file() -> None:
    gone = [
        (rule["id"], path)
        for _, rule in _rules()
        for paths in rule["paths"].values()
        for path in paths
        if not any(ROOT.glob(path.strip("/")))
    ]
    assert gone == []


def test_every_semgrep_rule_stops_the_scan() -> None:
    assert [rule["id"] for _, rule in _rules() if rule["severity"] != "ERROR"] == []


def test_every_semgrep_rule_has_examples_in_each_of_its_languages() -> None:
    missing = []
    for file, rule in _rules():
        for language in rule["languages"]:
            examples = file.with_suffix(EXAMPLE_SUFFIX[language])
            text = examples.read_text(encoding="utf-8") if examples.is_file() else ""
            missing += [
                (rule["id"], examples.name, mark)
                for mark in ("ruleid", "ok")
                if not re.search(rf"(?m)^\s*(#|//) {mark}: {re.escape(rule['id'])}$", text)
            ]
    assert missing == []
