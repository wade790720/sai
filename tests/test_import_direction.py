"""Import directions from tests/import_rules.json, read from each file's AST.

A string passed to importlib is not seen.
"""

import ast
import json
from pathlib import Path

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
RULES = json.loads(Path(__file__).with_name("import_rules.json").read_text(encoding="utf-8"))["rules"]


def _under(name: str, prefix: str) -> bool:
    return name == prefix or name.startswith(prefix + ".")


def imported(rel: str, src: str) -> list[tuple[str, int]]:
    """(dotted name, line) of each import in the file at `rel`; `from a import b` gives a.b."""
    package = rel.removesuffix(".py").replace("/", ".").removesuffix(".__init__").split(".")
    if not rel.endswith("__init__.py"):
        package = package[:-1]
    out = []
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Import):
            out += [(alias.name, node.lineno) for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = ".".join(package[: len(package) - node.level + 1] if node.level else [])
            module = ".".join(filter(None, [base, node.module or ""]))
            out += [(f"{module}.{alias.name}", node.lineno) for alias in node.names]
    return out


def violations(rule: dict, sources: dict[str, str]) -> tuple[list[str], list[dict]]:
    """Imports that break the rule, and the rule's exceptions that matched nothing."""
    used, out = set(), []
    for rel, src in sorted(sources.items()):
        if not rel.startswith(rule["files"]):
            continue
        for name, line in imported(rel, src):
            if not any(_under(name, p) for p in rule["forbidden"]):
                continue
            allowed = [i for i, e in enumerate(rule["exceptions"]) if e["file"] == rel and _under(name, e["module"])]
            used.update(allowed)
            if not allowed:
                out.append(f"{rel}:{line} imports {name}")
    return out, [e for i, e in enumerate(rule["exceptions"]) if i not in used]


def _sources(prefix: str) -> dict[str, str]:
    return {
        p.relative_to(ROOT).as_posix(): p.read_text(encoding="utf-8-sig") for p in sorted((ROOT / prefix).rglob("*.py"))
    }


def test_imports_follow_the_rules():
    failures = []
    for rule in RULES:
        bad, stale = violations(rule, _sources(rule["files"]))
        failures += [f"{rule['id']}: {v} (see {rule['source']})" for v in bad]
        failures += [f"{rule['id']}: exception no longer used, delete it: {e['file']} -> {e['module']}" for e in stale]
    assert not failures, "\n".join(failures)


def test_every_exception_has_a_reason():
    for rule in RULES:
        assert rule["source"].strip() and rule["forbidden"], rule["id"]
        assert all(e["reason"].strip() for e in rule["exceptions"]), rule["id"]


def test_rules_catch_relative_and_aliased_imports():
    rule = {
        "files": "sai/runtime/",
        "forbidden": ["sai.core"],
        "exceptions": [{"file": "sai/runtime/a.py", "module": "sai.core.identity"}],
    }
    sources = {
        "sai/runtime/a.py": "from sai.core.identity import SaiIdentity\nimport sai.core.orchestrator as o\n",
        "sai/runtime/b.py": "def f():\n    from ..core import event_bus\n",
        "sai/runtime/sub/__init__.py": "from ...core.learning_engine import LearningEngine\n",
        "sai/runtime/c.py": "from sai import paths\nfrom sai.corex import y\nfrom . import core\n",
        "sai/models/d.py": "import sai.core.event_bus\n",
    }
    assert violations(rule, sources) == (
        [
            "sai/runtime/a.py:2 imports sai.core.orchestrator",
            "sai/runtime/b.py:2 imports sai.core.event_bus",
            "sai/runtime/sub/__init__.py:1 imports sai.core.learning_engine.LearningEngine",
        ],
        [],
    )
    assert violations(rule, {"sai/runtime/a.py": "import json\n"}) == ([], rule["exceptions"])
