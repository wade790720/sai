"""SAI-768: a path in .semgrep/rules that names no file leaves its rule without anything to scan, and CI stays green."""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def test_every_path_of_a_semgrep_rule_names_a_file() -> None:
    rules = [
        rule
        for file in sorted((ROOT / ".semgrep" / "rules").glob("*.yaml"))
        for rule in yaml.safe_load(file.read_text(encoding="utf-8"))["rules"]
    ]
    assert rules
    gone = [
        (rule["id"], path)
        for rule in rules
        for paths in rule["paths"].values()
        for path in paths
        if not any(ROOT.glob(path.strip("/")))
    ]
    assert gone == []
