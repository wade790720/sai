"""Slop ratchet: known slop may only shrink, file by file.

    python tests/test_slop_ratchet.py          # list every hit
    python tests/test_slop_ratchet.py --write  # record lower counts
    python tests/test_slop_ratchet.py --init   # create a missing baseline

The baselines must equal the code, so a fix lowers them in the same commit.
No key may sit above what the same rules find in origin/main's code, so a hand edit cannot raise it.
A big file's key holds its line count, so it may not grow.
"""
import ast
import io
import json
import os
import re
import subprocess
import sys
import tokenize
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from pathlib import Path

import pytest

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
BASELINE = Path(__file__).with_name("slop_baseline.json")
# A big file's value is its line count, not a hit count, so it lives in its own file.
LINES_BASELINE = Path(__file__).with_name("big_file_lines.json")
MAX_LINES = 1000
SUFFIXES = {".py", ".pyi", ".ts", ".tsx", ".cts", ".mts", ".js", ".jsx", ".mjs", ".cjs", ".css"}
# Every tracked or untracked file with a listed suffix is scanned, except these exact paths.
NOT_SCANNED: frozenset[str] = frozenset()
PY_SUPPRESS = re.compile(
    r"#\s*(noqa|type:\s*ignore|pragma:\s*no cover|ruff:\s*noqa|pyright:|mypy:"
    r"|pylint:\s*(disable|skip-file)|nosec)",
    re.IGNORECASE,
)
# tsc reads a TS directive from the last line of a block comment, after any text, so it counts anywhere.
JS_SUPPRESS = re.compile(
    r"(?://[ \t]*|/\*[\s*]*)(?:eslint-disable|oxlint-disable)|@ts-(?:ignore|expect-error|nocheck)\b")
BROAD = {"Exception", "BaseException"}
GROW = {"append", "extend", "insert", "add"}
COPY = {"tuple", "list", "set", "frozenset"}


def _parts(expr: ast.expr) -> list[ast.expr]:
    """The expression and, for a call, its receiver and every argument, keywords included, all the way down."""
    if not isinstance(expr, ast.Call):
        return [expr]
    inner = [*expr.args, *(keyword.value for keyword in expr.keywords)]
    if isinstance(expr.func, ast.Attribute):
        inner.append(expr.func.value)
    return [expr, *(part for arg in inner for part in _parts(arg))]


def _bindings(tree: ast.AST) -> tuple[dict[str, list[ast.expr]], set[str]]:
    """Each value a plain name is bound to anywhere in the file, and the names whose value is known.

    `E = Exception`, `E, F = X, Y`, `E += (X,)`, `E.append(X)`, `for E in (X, Y)`, `import x as E`.
    A name bound only by `+=`, `.append` or a loop target is not known: its value is only part of what it holds.
    """
    bound: dict[str, list[ast.expr]] = defaultdict(list)
    known: set[str] = set()

    def bind(target: ast.expr, value: ast.expr) -> None:
        if isinstance(target, ast.Name):
            bound[target.id].append(value)
            known.add(target.id)
        elif (
            isinstance(target, (ast.Tuple, ast.List))
            and isinstance(value, (ast.Tuple, ast.List))
            and len(target.elts) == len(value.elts)
        ):
            for t, v in zip(target.elts, value.elts):
                bind(t, v)

    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                bind(target, node.value)
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign, ast.NamedExpr)) and isinstance(node.target, ast.Name):
            if node.value is not None:
                bound[node.target.id].append(node.value)
                if not isinstance(node, ast.AugAssign):
                    known.add(node.target.id)
        elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
            # A loop variable takes each item in turn, so the whole iterable counts as the value of every name in it.
            # So do a call's receiver and arguments at any depth: `enumerate(zip(...))`, `{...}.items()`, `f(x=...)`.
            for name in ast.walk(node.target):
                if isinstance(name, ast.Name):
                    bound[name.id].extend(_parts(node.iter))
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in GROW
            and isinstance(node.func.value, ast.Name)
        ):
            bound[node.func.value.id].extend(node.args)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                if alias.asname:
                    bound[alias.asname].append(ast.Name(alias.name.rsplit(".", 1)[-1]))
                    known.add(alias.asname)
    return bound, known


Matcher = Callable[[ast.expr], bool]


def _matchers(tree: ast.AST) -> tuple[Matcher, Matcher, Matcher]:
    """(is_broad, is_suppress, is_quiet) for this file, following aliases to a fixed point.

    is_quiet matches a suppress that already holds a broad type: `partial(suppress, Exception)`.
    Scope is ignored, so a rebound name counts if any binding matches: a false hit is loud, a miss is not.
    """
    bound, known_names = _bindings(tree)
    broad, suppress, quiet, partial = set(BROAD), {"suppress"}, set[str](), {"partial"}

    def is_partial(expr: ast.expr) -> bool:
        if isinstance(expr, ast.Name):
            return expr.id in partial
        return isinstance(expr, ast.Attribute) and expr.attr in partial

    def partial_args(expr: ast.expr) -> list[ast.expr]:
        """The arguments of `partial(f, ...)` under any name, else []."""
        return expr.args if isinstance(expr, ast.Call) and is_partial(expr.func) else []

    def is_broad(expr: ast.expr) -> bool:
        if isinstance(expr, ast.Name):
            return expr.id in broad
        if isinstance(expr, ast.Attribute):
            return expr.attr in broad
        if isinstance(expr, (ast.Tuple, ast.List)):
            return any(map(is_broad, expr.elts))
        if isinstance(expr, ast.NamedExpr):
            return is_broad(expr.value)
        if isinstance(expr, ast.BinOp):
            return is_broad(expr.left) or is_broad(expr.right)
        if isinstance(expr, ast.Subscript):
            return is_broad(expr.value)
        if isinstance(expr, ast.IfExp):
            return is_broad(expr.body) or is_broad(expr.orelse)
        if isinstance(expr, ast.BoolOp):
            return any(map(is_broad, expr.values))
        if isinstance(expr, ast.Dict):
            return any(is_broad(part) for part in (*expr.keys, *expr.values) if part is not None)
        if isinstance(expr, ast.Call) and isinstance(expr.func, ast.Name) and expr.func.id in COPY:
            return any(map(is_broad, expr.args))
        if isinstance(expr, ast.Starred):
            value = expr.value
            known = isinstance(value, (ast.Tuple, ast.List, ast.NamedExpr)) or (
                isinstance(value, ast.Name) and value.id in known_names
            )
            # Anything else unpacked (`*errs.ALL`, `*errs()`, an unbound name) may hold anything, so it counts.
            return is_broad(value) if known else True
        return False

    def is_suppress(expr: ast.expr) -> bool:
        if isinstance(expr, ast.Name):
            return expr.id in suppress
        if isinstance(expr, ast.Attribute):
            return expr.attr in suppress
        args = partial_args(expr)
        return bool(args) and is_suppress(args[0])

    def is_quiet(expr: ast.expr) -> bool:
        if isinstance(expr, ast.Name):
            return expr.id in quiet
        if isinstance(expr, ast.Attribute):
            return expr.attr in quiet
        args = partial_args(expr)
        return bool(args) and (is_quiet(args[0]) or (is_suppress(args[0]) and any(map(is_broad, args[1:]))))

    for names, match in ((partial, is_partial), (broad, is_broad), (suppress, is_suppress), (quiet, is_quiet)):
        grew = True
        while grew:
            new = {name for name, values in bound.items() if name not in names and any(map(match, values))}
            names |= new
            grew = bool(new)
    return is_broad, is_suppress, is_quiet


def _literal(expr: ast.expr) -> bool:
    try:
        ast.literal_eval(expr)
    except (ValueError, TypeError):
        return False
    return True


def _silent(stmt: ast.stmt) -> bool:
    if isinstance(stmt, (ast.Pass, ast.Continue, ast.Break)):
        return True
    if isinstance(stmt, ast.Expr):
        return isinstance(stmt.value, ast.Constant)
    if isinstance(stmt, (ast.Return, ast.Assign, ast.AnnAssign)):
        return stmt.value is None or _literal(stmt.value)
    return False


def _silent_body(body: list[ast.stmt]) -> bool:
    """Every statement is silent, or returns a name the body only set to a literal: `x = None; return x`."""
    assigned = {
        target.id
        for stmt in body
        if isinstance(stmt, (ast.Assign, ast.AnnAssign))
        for target in (stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target])
        if isinstance(target, ast.Name)
    }
    return all(
        _silent(stmt)
        or (isinstance(stmt, ast.Return) and isinstance(stmt.value, ast.Name) and stmt.value.id in assigned)
        for stmt in body
    )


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
    """(rule, line) for each piece of slop in one file; for big_file the number is the line count."""
    out = []
    if _line_count(src) > MAX_LINES:
        out.append(("big_file", _line_count(src)))
    if Path(rel).suffix.lower() not in {".py", ".pyi"}:
        for match in JS_SUPPRESS.finditer(src):
            out.append(("suppression", src.count("\n", 0, match.start()) + 1))
        return out
    tree = ast.parse(src)
    is_broad, is_suppress, is_quiet = _matchers(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler) and (node.type is None or is_broad(node.type)):
            if _silent_body(node.body):
                out.append(("silent_except", node.lineno))
        elif (
            isinstance(node, ast.Call)
            and is_suppress(node.func)
            and (is_quiet(node.func) or any(map(is_broad, node.args)))
        ):
            out.append(("silent_except", node.lineno))
        elif isinstance(node, ast.Assert) and _always_true(node.test):
            out.append(("dead_assert", node.lineno))
    for tok in tokenize.generate_tokens(io.StringIO(src).readline):
        if tok.type == tokenize.COMMENT and PY_SUPPRESS.search(tok.string):
            out.append(("suppression", tok.start[0]))
    return out


def scanned(rel: str) -> bool:
    return Path(rel).suffix.lower() in SUFFIXES and rel not in NOT_SCANNED


class Unscannable(AssertionError):
    """Files the rules cannot read; `found` holds the hits in every other file."""

    def __init__(self, bad: list[str], found: list[tuple[str, str, int]]):
        super().__init__("These files cannot be scanned, fix them:\n" + "\n".join(bad))
        self.found = found


def _found(files: Iterable[tuple[str, bytes]]) -> list[tuple[str, str, int]]:
    """Hits in every file; raises Unscannable naming each file that is not UTF-8 or not valid Python."""
    found: list[tuple[str, str, int]] = []
    bad: list[str] = []
    for rel, raw in files:
        try:
            # Universal newlines, as read_text gives.
            src = raw.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
            found += [(rule, rel, line) for rule, line in hits(rel, src)]
        except (UnicodeDecodeError, SyntaxError, ValueError) as error:  # ValueError: a NUL byte before Python 3.12
            bad.append(f"{rel}: {error}")
    if bad:
        raise Unscannable(bad, found)
    return found


def scan() -> list[tuple[str, str, int]]:
    """Hits in the working tree, tracked and untracked files alike."""
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=ROOT,
        capture_output=True,
        check=True,
    ).stdout.decode("utf-8")
    rels = [rel for rel in sorted(set(filter(None, listed.split("\0")))) if scanned(rel) and (ROOT / rel).is_file()]
    return _found((rel, (ROOT / rel).read_bytes()) for rel in rels)


def scan_ref(ref: str) -> list[tuple[str, str, int]]:
    """Hits in the files of a commit, read from git without a checkout."""
    tree = subprocess.run(["git", "ls-tree", "-r", "-z", ref], cwd=ROOT, capture_output=True, check=True)
    blobs = []
    for entry in filter(None, tree.stdout.decode("utf-8").split("\0")):
        meta, rel = entry.split("\t", 1)
        _, kind, sha = meta.split()
        if kind == "blob" and scanned(rel):
            blobs.append((rel, sha))
    batch = subprocess.run(
        ["git", "cat-file", "--batch"],
        cwd=ROOT,
        capture_output=True,
        check=True,
        input="".join(f"{sha}\n" for _, sha in blobs).encode(),
    ).stdout
    files, pos = [], 0
    for rel, _ in blobs:
        header_end = batch.index(b"\n", pos)
        size = int(batch[pos:header_end].split()[2])
        body = batch[header_end + 1 : header_end + 1 + size]
        files.append((rel, body))
        pos = header_end + 1 + size + 1
    return _found(files)


def counts(found: list[tuple[str, str, int]]) -> dict[str, int]:
    total: Counter[str] = Counter()
    for rule, rel, line in found:
        total[f"{rule} {rel}"] += line if rule == "big_file" else 1
    return dict(sorted(total.items()))


def split(per_file: dict[str, int]) -> dict[Path, dict[str, int]]:
    """Each baseline file and the keys it holds."""
    lines = {key: n for key, n in per_file.items() if _rule(key) == "big_file"}
    return {BASELINE: {key: n for key, n in per_file.items() if key not in lines}, LINES_BASELINE: lines}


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
    diff = []
    for path, now in split(counts(scan())).items():
        was = json.loads(path.read_text(encoding="utf-8"))
        diff += [
            f"{path.name} {k}: {was.get(k, 0)} -> {now.get(k, 0)}"
            for k in sorted(now | was)
            if now.get(k, 0) != was.get(k, 0)
        ]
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
    listed = _git("ls-tree", "--name-only", "origin/main", "--", rel)
    assert listed.returncode == 0, listed.stderr.decode("utf-8", "replace")
    if not listed.stdout.strip():
        return  # main has no baseline yet, nothing to compare
    shown = _git("show", f"origin/main:{rel}")
    assert shown.returncode == 0, shown.stderr.decode("utf-8", "replace")
    bad = refused(json.loads(shown.stdout), json.loads(baseline.read_text(encoding="utf-8")))
    assert not bad, (
        f"{baseline.name} is above main's. Fix the code, or, when main lowered a key after this branch"
        " was cut, rebase on origin/main:\n" + "\n".join(bad)
    )


def test_baseline_not_above_main():
    """No key may sit above what these rules find in main's code.

    Comparing with main's code, not main's baseline file, lets a new rule record slop main
    already has, and still refuses slop this branch adds or a key raised by hand.
    """
    require_origin_main()
    on_main = counts(scan_ref("origin/main"))
    ours = {
        key: n for path in (BASELINE, LINES_BASELINE) for key, n in json.loads(path.read_text(encoding="utf-8")).items()
    }
    bad = refused(on_main, ours)
    assert not bad, (
        "The slop baselines are above main's code. Fix the code, or, when main lowered a key after"
        " this branch was cut, rebase on origin/main:\n" + "\n".join(bad)
    )


def test_rules_catch_slop_and_pass_handled_code():
    logged = "try:\n    f()\nexcept Exception:\n    log()\n"
    assert hits("a.py", logged) == []
    assert hits("a.py", "try:\n    f()\nexcept (OSError, Exception):\n    pass\n") == [("silent_except", 3)]
    assert hits("a.py", "try:\n    f()\nexcept OSError:\n    pass\n") == []
    assert hits("a.py", "def g():\n    try:\n        f()\n    except:\n        return {}\n") == [("silent_except", 4)]
    assert hits("a.py", "assert x or True\nassert (x, 'm')\nassert x\n") == [("dead_assert", 1), ("dead_assert", 2)]
    assert hits("a.py", "s = '# noqa'\nimport b  # noqa: F401\n") == [("suppression", 2)]
    assert hits("a.ts", "// eslint-disable-next-line x\nconst a = 1\n") == [("suppression", 1)]
    assert hits("a.css", "\n" * 1001) == [("big_file", 1001)]


def test_every_file_with_a_code_suffix_is_scanned():
    for rel in ("config/x.py", "x.py", "desktop/scripts/x.mjs", "tests/fixtures/x.py", "tools/x.pyi", "a/b.CTS"):
        assert scanned(rel), rel
    assert not scanned("docs/x.md")


def test_a_big_file_may_not_grow():
    was = {"big_file a.py": 1200}
    assert hits("a.py", "x = 1\n" * 1201) == [("big_file", 1201)]
    assert counts([("big_file", "a.py", 1201)]) == {"big_file a.py": 1201}
    assert refused(was, {"big_file a.py": 1201}) == ["big_file a.py: 1200 -> 1201"]
    assert refused(was, {"big_file a.py": 1100}) == []


def test_each_baseline_file_holds_its_own_rules():
    parts = split({"big_file a.py": 1200, "silent_except a.py": 1})
    assert parts == {BASELINE: {"silent_except a.py": 1}, LINES_BASELINE: {"big_file a.py": 1200}}


def test_silent_except_assigning_a_constant():
    assert hits("a.py", "try:\n    f()\nexcept Exception:\n    x = None\n") == [("silent_except", 3)]
    assert hits("a.py", "try:\n    f()\nexcept Exception:\n    x: list = []\n") == [("silent_except", 3)]
    assert hits("a.py", "try:\n    f()\nexcept Exception as e:\n    x = str(e)\n") == []


def test_silent_except_through_an_alias():
    assert hits("a.py", "E = Exception\ntry:\n    f()\nexcept E:\n    pass\n") == [("silent_except", 4)]
    assert hits("a.py", "E = Exception\nF = (OSError, E)\ntry:\n    f()\nexcept F:\n    pass\n") == [
        ("silent_except", 5)
    ]
    assert hits("a.py", "from builtins import Exception as E\ntry:\n    f()\nexcept E:\n    pass\n") == [
        ("silent_except", 4)
    ]
    assert hits("a.py", "try:\n    f()\nexcept (E := Exception):\n    pass\n") == [("silent_except", 3)]
    assert hits("a.py", "E = OSError\ntry:\n    f()\nexcept E:\n    pass\n") == []


def test_suppress_with_unpacked_arguments():
    assert hits("a.py", "with suppress(*ERRS):\n    f()\n") == [("silent_except", 1)]
    assert hits("a.py", "ERRS = (OSError, Exception)\nwith suppress(*ERRS):\n    f()\n") == [("silent_except", 2)]
    assert hits("a.py", "ERRS = (OSError,)\nwith suppress(*ERRS):\n    f()\n") == []


def test_suppress_with_unpacked_attributes_calls_and_sums():
    assert hits("a.py", "import errs\nwith suppress(*errs.ALL):\n    f()\n") == [("silent_except", 2)]
    assert hits("a.py", "with suppress(*errs()):\n    f()\n") == [("silent_except", 1)]
    src = "ERRS = (OSError,)\nERRS = ERRS + (Exception,)\nwith suppress(*ERRS):\n    f()\n"
    assert hits("a.py", src) == [("silent_except", 3)]
    assert hits("a.py", "with suppress(*(OSError, ValueError)):\n    f()\n") == []


def test_silent_except_through_a_sum():
    assert hits("a.py", "try:\n    f()\nexcept (OSError,) + (Exception,):\n    pass\n") == [("silent_except", 3)]
    assert hits("a.py", "try:\n    f()\nexcept (OSError,) + (ValueError,):\n    pass\n") == []


def test_silent_except_through_unpacking_and_attributes():
    assert hits("a.py", "E, F = Exception, OSError\ntry:\n    f()\nexcept E:\n    pass\n") == [("silent_except", 4)]
    assert hits("a.py", "E, F = Exception, OSError\ntry:\n    f()\nexcept F:\n    pass\n") == []
    src = "class C:\n    E = Exception\ntry:\n    f()\nexcept C.E:\n    pass\n"
    assert hits("a.py", src) == [("silent_except", 5)]


def test_silent_except_returning_a_constant_it_set():
    src = "def g():\n    try:\n        f()\n    except Exception:\n        x = None\n        return x\n"
    assert hits("a.py", src) == [("silent_except", 4)]
    src = "def g():\n    try:\n        f()\n    except Exception as e:\n        x = str(e)\n        return x\n"
    assert hits("a.py", src) == []


def test_upper_case_python_suffix_is_parsed_as_python():
    assert hits("A.PY", "try:\n    f()\nexcept Exception:\n    pass\n") == [("silent_except", 3)]


def test_suppress_under_another_name():
    src = "from contextlib import suppress as quiet\nwith quiet(Exception):\n    f()\n"
    assert hits("a.py", src) == [("silent_except", 2)]
    assert hits("a.py", "q = contextlib.suppress\nwith q(Exception):\n    f()\n") == [("silent_except", 2)]
    assert hits("a.py", "from contextlib import suppress as quiet\nwith quiet(OSError):\n    f()\n") == []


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


def test_suppress_with_a_name_grown_in_place():
    src = "ERRS = (OSError,)\nERRS += (Exception,)\nwith suppress(*ERRS):\n    f()\n"
    assert hits("a.py", src) == [("silent_except", 3)]
    assert hits("a.py", "ERRS = (OSError,)\nERRS += (ValueError,)\nwith suppress(*ERRS):\n    f()\n") == []


def test_silent_except_through_a_loop_variable():
    src = "for E in (Exception,):\n    try:\n        f()\n    except E:\n        pass\n"
    assert hits("a.py", src) == [("silent_except", 4)]
    src = "for E in (OSError, ValueError):\n    try:\n        f()\n    except E:\n        pass\n"
    assert hits("a.py", src) == []
    src = "for i, E in enumerate((Exception,)):\n    try:\n        f()\n    except E:\n        pass\n"
    assert hits("a.py", src) == [("silent_except", 4)]


def test_silent_except_through_a_subscript_or_conditional():
    assert hits("a.py", "try:\n    f()\nexcept (Exception, OSError)[0]:\n    pass\n") == [("silent_except", 3)]
    assert hits("a.py", "try:\n    f()\nexcept (Exception if c else OSError):\n    pass\n") == [("silent_except", 3)]
    assert hits("a.py", "try:\n    f()\nexcept (OSError if c else ValueError):\n    pass\n") == []
    assert hits("a.py", "try:\n    f()\nexcept (c and Exception):\n    pass\n") == [("silent_except", 3)]
    assert hits("a.py", "try:\n    f()\nexcept (c or Exception):\n    pass\n") == [("silent_except", 3)]
    assert hits("a.py", "try:\n    f()\nexcept (c or OSError):\n    pass\n") == []


def test_suppress_through_partial():
    src = "q = functools.partial(contextlib.suppress, Exception)\nwith q():\n    f()\n"
    assert hits("a.py", src) == [("silent_except", 2)]
    src = "from functools import partial\nq = partial(suppress)\nwith q(Exception):\n    f()\n"
    assert hits("a.py", src) == [("silent_except", 3)]
    assert hits("a.py", "q = functools.partial(contextlib.suppress, OSError)\nwith q():\n    f()\n") == []
    src = "from functools import partial as P\nq = P(suppress, Exception)\nwith q():\n    f()\n"
    assert hits("a.py", src) == [("silent_except", 3)]
    src = "P = functools.partial\nq = P(suppress, Exception)\nwith q():\n    f()\n"
    assert hits("a.py", src) == [("silent_except", 3)]


def test_suppress_unpacking_a_loop_variable():
    src = "for name, errs in TABLE.items():\n    with suppress(*errs):\n        f()\n"
    assert hits("a.py", src) == [("silent_except", 2)]
    assert hits("a.py", "for errs in TABLE.values():\n    with suppress(*errs):\n        f()\n") == [
        ("silent_except", 2)
    ]
    src = "for i, errs in enumerate(get()):\n    with suppress(*errs):\n        f()\n"
    assert hits("a.py", src) == [("silent_except", 2)]


# Each of these is slop the ratchet must keep catching: the hits in origin/main's tests (809889a7), the ways
# main's ratchet hits an unpacked loop or += name, and every form named in SAI-562, SAI-614 and their reviews. A change to the matchers that lets one through fails here.
CAUGHT = [
    "try:\n    f()\nexcept Exception:\n    pass\n",
    "try:\n    f()\nexcept Exception:\n    None\n",
    "try:\n    f()\nexcept Exception:\n    'ignored'\n",
    "try:\n    f()\nexcept Exception:\n    x: list = []\n",
    "for x in y:\n    try:\n        f()\n    except Exception:\n        break\n",
    "def g():\n    try:\n        f()\n    except Exception:\n        x = None\n        return x\n",
    "ERRS = (OSError,)\nERRS = ERRS + (Exception,)\nwith suppress(*ERRS):\n    f()\n",
    "class C:\n    E = Exception\ntry:\n    f()\nexcept C.E:\n    pass\n",
    "try:\n    f()\nexcept (OSError, Exception):\n    pass\n",
    "def g():\n    try:\n        f()\n    except:\n        return {}\n",
    "try:\n    f()\nexcept Exception:\n    x = None\n",
    "try:\n    f()\nexcept Exception:\n    ...\n",
    "try:\n    f()\nexcept builtins.Exception:\n    pass\n",
    "E = Exception\ntry:\n    f()\nexcept E:\n    pass\n",
    "E = Exception\nF = (OSError, E)\ntry:\n    f()\nexcept F:\n    pass\n",
    "from builtins import Exception as E\ntry:\n    f()\nexcept E:\n    pass\n",
    "try:\n    f()\nexcept (E := Exception):\n    pass\n",
    "E, F = Exception, OSError\ntry:\n    f()\nexcept E:\n    pass\n",
    "try:\n    f()\nexcept (OSError,) + (Exception,):\n    pass\n",
    "with suppress(*ERRS):\n    f()\n",
    "ERRS = (OSError, Exception)\nwith suppress(*ERRS):\n    f()\n",
    "import errs\nwith suppress(*errs.ALL):\n    f()\n",
    "with suppress(*errs()):\n    f()\n",
    "with contextlib.suppress(Exception):\n    f()\n",
    "with suppress(OSError, BaseException):\n    f()\n",
    "q = contextlib.suppress\nwith q(Exception):\n    f()\n",
    "from contextlib import suppress as quiet\nwith quiet(Exception):\n    f()\n",
    "ERRS += (OSError,)\nwith suppress(*ERRS):\n    f()\n",
    "for errs in TABLE.values():\n    with suppress(*errs):\n        f()\n",
    "for name, errs in TABLE.items():\n    with suppress(*errs):\n        f()\n",
    "for i, errs in enumerate(get()):\n    with suppress(*errs):\n        f()\n",
    "x = [suppress(*errs) for errs in TABLE]\n",
    "ERRS = (OSError,)\nERRS += (Exception,)\nwith suppress(*ERRS):\n    f()\n",
    "for E in (Exception,):\n    try:\n        f()\n    except E:\n        pass\n",
    "ERRS = (Exception,)\nfor E in ERRS:\n    try:\n        f()\n    except E:\n        pass\n",
    "for i, E in enumerate((Exception,)):\n    try:\n        f()\n    except E:\n        pass\n",
    "for E, _ in [(Exception, 1)]:\n    try:\n        f()\n    except E:\n        pass\n",
    "for E, x in zip((Exception,), y):\n    try:\n        f()\n    except E:\n        pass\n",
    "for i, (E, x) in enumerate([(Exception, 1)]):\n    try:\n        f()\n    except E:\n        pass\n",
    "x = [g for i, E in enumerate((Exception,))]\ntry:\n    f()\nexcept E:\n    pass\n",
    "try:\n    f()\nexcept (Exception, OSError)[0]:\n    pass\n",
    "try:\n    f()\nexcept (Exception if c else OSError):\n    pass\n",
    "try:\n    f()\nexcept (c and Exception):\n    pass\n",
    "try:\n    f()\nexcept (c or Exception):\n    pass\n",
    "E = c or Exception\ntry:\n    f()\nexcept E:\n    pass\n",
    "with suppress(c or Exception):\n    f()\n",
    "q = functools.partial(contextlib.suppress, Exception)\nwith q():\n    f()\n",
    "from functools import partial\nq = partial(suppress)\nwith q(Exception):\n    f()\n",
    "from functools import partial as P\nq = P(suppress, Exception)\nwith q():\n    f()\n",
    "P = functools.partial\nq = P(suppress, Exception)\nwith q():\n    f()\n",
    "P = functools.partial\nP2 = P\nq = P2(suppress, Exception)\nwith q():\n    f()\n",
    "from functools import partial as P\nwith P(suppress, Exception)():\n    f()\n",
    "import functools as ft\nq = ft.partial(suppress, Exception)\nwith q():\n    f()\n",
    "for i, (E, x) in enumerate(zip((Exception,), y)):\n    try:\n        f()\n    except E:\n        pass\n",
    "for k, E in {'a': Exception}.items():\n    try:\n        f()\n    except E:\n        pass\n",
    "TABLE = {'a': Exception}\nfor k, E in TABLE.items():\n    try:\n        f()\n    except E:\n        pass\n",
    "for i, E in enumerate(iterable=(Exception,)):\n    try:\n        f()\n    except E:\n        pass\n",
    "ERRS = [OSError]\nERRS.append(Exception)\nwith suppress(*ERRS):\n    f()\n",
    "ERRS = [OSError]\nERRS.extend([Exception])\nwith suppress(*ERRS):\n    f()\n",
    "ERRS = [OSError]\nERRS.append(Exception)\ntry:\n    f()\nexcept tuple(ERRS):\n    pass\n",
]


def test_narrow_twins_of_nested_loop_and_grown_list_forms_pass():
    loop = "    try:\n        f()\n    except E:\n        pass\n"
    assert hits("a.py", "for i, (E, x) in enumerate(zip((OSError,), y)):\n" + loop) == []
    assert hits("a.py", "for k, E in {'a': OSError}.items():\n" + loop) == []
    assert hits("a.py", "for i, E in enumerate(iterable=(OSError,)):\n" + loop) == []
    assert hits("a.py", "ERRS = [OSError]\nERRS.append(ValueError)\nwith suppress(*ERRS):\n    f()\n") == []
    src = "ERRS = [OSError]\nERRS.append(ValueError)\ntry:\n    f()\nexcept tuple(ERRS):\n    pass\n"
    assert hits("a.py", src) == []


def test_every_known_slop_form_is_still_caught():
    missed = [src for src in CAUGHT if "silent_except" not in {rule for rule, _ in hits("a.py", src)}]
    assert missed == []


def test_a_file_that_cannot_be_read_fails_by_name_and_the_rest_are_scanned():
    files = [
        ("bad.py", b"def (:\n"),
        ("latin.py", b"x = '\xe9'\n"),
        ("nul.py", b"x = 1\0\n"),
        ("slop.py", b"try:\n    f()\nexcept Exception:\n    pass\n"),
    ]
    with pytest.raises(Unscannable) as caught:
        _found(files)
    message = str(caught.value)
    assert "bad.py: invalid syntax" in message
    assert "latin.py: 'utf-8' codec can't decode" in message
    assert "nul.py: " in message
    assert caught.value.found == [("silent_except", "slop.py", 3)]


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
    assert hits("a.py", "x = 1\n" * 1000 + "x = 1") == [("big_file", 1001)]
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
        print(f"{rel}  big_file, {line} lines" if rule == "big_file" else f"{rel}:{line}  {rule}")
    print(dict(Counter(rule for rule, _, _ in found)))
    init = "--init" in sys.argv
    if not init and "--write" not in sys.argv:
        return 0
    errors = [error for path, now in split(counts(found)).items() if (error := write_baseline(path, now, init))]
    print("\n".join(errors))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
