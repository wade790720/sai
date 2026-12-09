"""Slop ratchet: known slop may only shrink, file by file.

    python tests/test_slop_ratchet.py          # list every hit
    python tests/test_slop_ratchet.py --write  # record lower counts
    python tests/test_slop_ratchet.py --init   # create the first baseline

The baseline must equal the code, so a fix lowers it in the same commit.
No key may sit above main's baseline (origin/main), so a hand edit cannot raise it.
"""
import ast
import io
import json
import os
import re
import subprocess
import sys
import tokenize
from collections import Counter
from pathlib import Path

import pytest

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
BASELINE = Path(__file__).with_name("slop_baseline.json")
MAX_LINES = 1000
SCANNED = ["sai", "scripts", "tests", "extension", "ui/src", "ui/e2e", "ui/scripts", ":(glob)ui/*.config.*"]
SUFFIXES = {".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".mts", ".cjs", ".css"}
PY_SUPPRESS = re.compile(
    r"#\s*(noqa|type:\s*ignore|pragma:\s*no cover|ruff:\s*noqa|pyright:|mypy:"
    r"|pylint:\s*(disable|skip-file)|nosec)",
    re.IGNORECASE,
)
# tsc reads a TS directive from the last line of a block comment, after any text, so it counts anywhere.
JS_SUPPRESS = re.compile(
    r"(?://[ \t]*|/\*[\s*]*)(?:eslint-disable|oxlint-disable)|@ts-(?:ignore|expect-error|nocheck)\b")
BROAD = {"Exception", "BaseException"}


def _is_broad(expr: ast.expr) -> bool:
    if isinstance(expr, ast.Name):
        return expr.id in BROAD
    if isinstance(expr, ast.Attribute):
        return expr.attr in BROAD
    return False


def _broad_handler(handler: ast.ExceptHandler) -> bool:
    if handler.type is None:
        return True
    types = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
    return any(_is_broad(t) for t in types)


def _broad_suppress(call: ast.Call) -> bool:
    """contextlib.suppress(Exception) swallows errors the same way a silent except does."""
    func = call.func
    named_suppress = (isinstance(func, ast.Name) and func.id == "suppress") or (
        isinstance(func, ast.Attribute) and func.attr == "suppress")
    return named_suppress and any(_is_broad(arg) for arg in call.args)


def _silent(stmt: ast.stmt) -> bool:
    if isinstance(stmt, (ast.Pass, ast.Continue, ast.Break)):
        return True
    if isinstance(stmt, ast.Expr):
        return isinstance(stmt.value, ast.Constant)
    if not isinstance(stmt, ast.Return):
        return False
    if stmt.value is None:
        return True
    try:
        ast.literal_eval(stmt.value)
    except (ValueError, TypeError):
        return False
    return True


def _always_true(test: ast.expr) -> bool:
    if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.Or):
        return any(_always_true(v) for v in test.values)
    if isinstance(test, ast.Tuple):
        return bool(test.elts)
    return isinstance(test, ast.Constant) and bool(test.value)


def _line_count(src: str) -> int:
    newlines = src.count("\n")
    if src and not src.endswith("\n"):
        return newlines + 1
    return newlines


def hits(rel: str, src: str) -> list[tuple[str, int]]:
    """(rule, line) for each piece of slop in one file."""
    out = []
    if _line_count(src) > MAX_LINES:
        out.append(("big_file", 1))
    if not rel.endswith(".py"):
        for match in JS_SUPPRESS.finditer(src):
            out.append(("suppression", src.count("\n", 0, match.start()) + 1))
        return out
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.ExceptHandler) and _broad_handler(node) and all(map(_silent, node.body)):
            out.append(("silent_except", node.lineno))
        elif isinstance(node, ast.Call) and _broad_suppress(node):
            out.append(("silent_except", node.lineno))
        elif isinstance(node, ast.Assert) and _always_true(node.test):
            out.append(("dead_assert", node.lineno))
    for tok in tokenize.generate_tokens(io.StringIO(src).readline):
        if tok.type == tokenize.COMMENT and PY_SUPPRESS.search(tok.string):
            out.append(("suppression", tok.start[0]))
    return out


def scan() -> list[tuple[str, str, int]]:
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", *SCANNED],
        cwd=ROOT, capture_output=True, check=True).stdout.decode("utf-8")
    out = []
    for rel in sorted(filter(None, listed.split("\0"))):
        path = ROOT / rel
        if path.suffix not in SUFFIXES or rel.startswith("tests/fixtures/"):
            continue
        if path.is_file():
            out += [(rule, rel, line) for rule, line in hits(rel, path.read_text(encoding="utf-8-sig"))]
    return out


def counts(found: list[tuple[str, str, int]]) -> dict[str, int]:
    return dict(sorted(Counter(f"{rule} {rel}" for rule, rel, _ in found).items()))


def _rule(key: str) -> str:
    return key.split(" ", 1)[0]


def _file(key: str) -> str:
    return key.split(" ", 1)[1]


def per_rule(per_file: dict[str, int]) -> Counter:
    total = Counter()
    for key, n in per_file.items():
        total[_rule(key)] += n
    return total


def refused(was: dict[str, int], now: dict[str, int]) -> list[str]:
    """Keys --write must not record: a file got more slop, or a new file has slop.

    A new key is allowed only as a moved or renamed file: the new keys of a rule
    hold no more hits than the keys of that rule whose file is gone from the
    working tree. A fix in a file that still exists pays for nothing elsewhere.
    A git rename always removes the old path, so it counts as gone.
    """
    gone = per_rule({key: n for key, n in was.items() if key not in now and not (ROOT / _file(key)).exists()})
    added = per_rule({key: n for key, n in now.items() if key not in was})
    out = []
    for key, n in now.items():
        if key in was:
            if n > was[key]:
                out.append(f"{key}: {was[key]} -> {n}")
        elif added[_rule(key)] > gone[_rule(key)]:
            out.append(f"{key}: new, {n}")
    return out


def write_baseline(path: Path, now: dict[str, int], init: bool) -> str | None:
    """Write `now` to `path`, or return why not."""
    if init:
        if path.is_file():
            return f"{path.name} exists. Use --write."
    else:
        if not path.is_file():
            return f"{path.name} is missing. Creating the first baseline needs --init."
        bad = refused(json.loads(path.read_text(encoding="utf-8")), now)
        if bad:
            return "Not written, slop went up:\n" + "\n".join(bad)
    path.write_text(json.dumps(now, indent=2) + "\n", encoding="utf-8")
    return None


def test_slop_only_shrinks():
    now, was = counts(scan()), json.loads(BASELINE.read_text(encoding="utf-8"))
    diff = [f"{k}: {was.get(k, 0)} -> {now.get(k, 0)}" for k in sorted(now | was) if now.get(k, 0) != was.get(k, 0)]
    assert not diff, "More: fix the code. Fewer: run python tests/test_slop_ratchet.py --write\n" + "\n".join(diff)


def _git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True)


def require_origin_main() -> None:
    """Skip outside CI when origin/main is missing; in CI that is an error."""
    try:
        has_ref = _git("rev-parse", "--verify", "-q", "origin/main^{commit}").returncode == 0
    except FileNotFoundError:
        has_ref = False
    if not has_ref:
        assert not os.environ.get("GITHUB_ACTIONS"), "origin/main is missing: CI must fetch it before pytest"
        pytest.skip("origin/main is not available here")


def assert_not_above_main(baseline: Path) -> None:
    require_origin_main()
    rel = baseline.relative_to(ROOT).as_posix()
    if not _git("ls-tree", "--name-only", "origin/main", "--", rel).stdout.strip():
        return  # main has no baseline yet, nothing to compare
    shown = _git("show", f"origin/main:{rel}")
    assert shown.returncode == 0, shown.stderr.decode("utf-8", "replace")
    # A branch behind a main that lowered a key fails here until it is rebased (AGENTS.md rule 2).
    bad = refused(json.loads(shown.stdout), json.loads(baseline.read_text(encoding="utf-8")))
    assert not bad, f"{baseline.name} is above main's. Fix the code instead:\n" + "\n".join(bad)


def test_baseline_not_above_main():
    assert_not_above_main(BASELINE)


def test_rules_catch_slop_and_pass_handled_code():
    logged = "try:\n    f()\nexcept Exception:\n    log()\n"
    assert hits("a.py", logged) == []
    assert hits("a.py", "try:\n    f()\nexcept (OSError, Exception):\n    pass\n") == [("silent_except", 3)]
    assert hits("a.py", "try:\n    f()\nexcept OSError:\n    pass\n") == []
    assert hits("a.py", "def g():\n    try:\n        f()\n    except:\n        return {}\n") == [("silent_except", 4)]
    assert hits("a.py", "assert x or True\nassert (x, 'm')\nassert x\n") == [("dead_assert", 1), ("dead_assert", 2)]
    assert hits("a.py", "s = '# noqa'\nimport b  # noqa: F401\n") == [("suppression", 2)]
    assert hits("a.ts", "// eslint-disable-next-line x\nconst a = 1\n") == [("suppression", 1)]
    assert hits("a.css", "\n" * 1001) == [("big_file", 1)]


def test_silent_except_forms():
    assert hits("a.py", "try:\n    f()\nexcept Exception:\n    ...\n") == [("silent_except", 3)]
    assert hits("a.py", "try:\n    f()\nexcept Exception:\n    None\n") == [("silent_except", 3)]
    assert hits("a.py", "try:\n    f()\nexcept Exception:\n    'ignored'\n") == [("silent_except", 3)]
    assert hits("a.py", "for x in y:\n    try:\n        f()\n    except Exception:\n        break\n") == [
        ("silent_except", 4)]
    assert hits("a.py", "with contextlib.suppress(Exception):\n    f()\n") == [("silent_except", 1)]
    assert hits("a.py", "with suppress(OSError, BaseException):\n    f()\n") == [("silent_except", 1)]
    assert hits("a.py", "with suppress(OSError):\n    f()\n") == []
    assert hits("a.py", "try:\n    f()\nexcept builtins.Exception:\n    pass\n") == [("silent_except", 3)]
    assert hits("a.py", "def g():\n    try:\n        f()\n    except Exception:\n        return {[]: 1}\n") == []


def test_python_suppression_forms():
    assert hits("a.py", "import b  # NOQA\n") == [("suppression", 1)]
    assert hits("a.py", "# ruff: noqa\n") == [("suppression", 1)]
    assert hits("a.py", "x = f()  # pyright: ignore[reportGeneralTypeIssues]\n") == [("suppression", 1)]
    assert hits("a.py", "# mypy: ignore-errors\n") == [("suppression", 1)]
    assert hits("a.py", "# pylint: disable=broad-except\n") == [("suppression", 1)]
    assert hits("a.py", "# pyright: basic\n") == [("suppression", 1)]
    assert hits("a.py", "# pyright: reportGeneralTypeIssues=false\n") == [("suppression", 1)]
    assert hits("a.py", '# mypy: disable-error-code="attr-defined"\n') == [("suppression", 1)]
    assert hits("a.py", "# pylint: skip-file\n") == [("suppression", 1)]
    assert hits("a.py", "subprocess.run(cmd, shell=True)  # nosec\n") == [("suppression", 1)]


def test_js_suppression_forms():
    assert hits("a.ts", "/** @ts-ignore */\nconst a: string = 1\n") == [("suppression", 1)]
    assert hits("a.ts", "const a = 1\n/*\n  oxlint-disable\n*/\nconst x: any = 1\n") == [("suppression", 2)]
    assert hits("a.tsx", "{/* eslint-disable-line */}\n") == [("suppression", 1)]
    assert hits("a.ts", "//\nconst eslint = 'eslint-disable'\n") == []
    assert hits("a.ts", "/**\n * The value is checked upstream.\n * @ts-ignore */\nconst a: string = 1\n") == [
        ("suppression", 3)]
    assert hits("a.ts", "/* reason:\n   @ts-ignore */\nconst a: string = 1\n") == [("suppression", 2)]
    assert hits("a.ts", "/* checked upstream\n@ts-expect-error */\nconst a: string = 1\n") == [("suppression", 2)]


def test_big_file_without_trailing_newline():
    assert hits("a.py", "x = 1\n" * 1000 + "x = 1") == [("big_file", 1)]
    assert hits("a.py", "x = 1\n" * 1000) == []


def test_write_refuses_more_slop():
    assert refused({"silent_except a.py": 2}, {"silent_except a.py": 1}) == []
    assert refused({"silent_except a.py": 1}, {"silent_except a.py": 2}) == ["silent_except a.py: 1 -> 2"]
    # A fix in b.py does not pay for a new hit in a.py.
    assert refused({"silent_except a.py": 1, "silent_except b.py": 1}, {"silent_except a.py": 2}) == [
        "silent_except a.py: 1 -> 2"]
    assert refused({"silent_except a.py": 1}, {"silent_except a.py": 1, "silent_except c.py": 1}) == [
        "silent_except c.py: new, 1"]


def test_write_allows_a_moved_file_only():
    assert refused({"silent_except old.py": 2}, {"silent_except new.py": 2}) == []
    assert refused({"silent_except old.py": 1}, {"silent_except new.py": 2}) == ["silent_except new.py: new, 2"]
    assert refused({"suppression old.py": 1}, {"silent_except new.py": 1}) == ["silent_except new.py: new, 1"]
    # Fixes in a.py do not pay for c.py taking more than the b.py that disappeared.
    was = {"silent_except a.py": 5, "silent_except b.py": 1}
    now = {"silent_except a.py": 1, "silent_except c.py": 5}
    assert refused(was, now) == ["silent_except c.py: new, 5"]


def test_write_needs_init_for_the_first_baseline(tmp_path):
    path = tmp_path / "slop_baseline.json"
    now = {"silent_except a.py": 1}
    assert "--init" in write_baseline(path, now, init=False)
    assert not path.exists()
    assert write_baseline(path, now, init=True) is None
    assert json.loads(path.read_text(encoding="utf-8")) == now
    assert "exists" in write_baseline(path, {"silent_except a.py": 5}, init=True)
    assert json.loads(path.read_text(encoding="utf-8")) == now


def main() -> int:
    found = scan()
    for rule, rel, line in found:
        print(f"{rel}:{line}  {rule}")
    print(dict(Counter(rule for rule, _, _ in found)))
    init = "--init" in sys.argv
    if init or "--write" in sys.argv:
        error = write_baseline(BASELINE, counts(found), init)
        if error:
            print(error)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
