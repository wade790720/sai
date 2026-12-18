"""Ruff and mypy findings may only shrink, file by file, the way the slop ratchet works.

    python -m tests.test_code_rules          # list every finding
    python -m tests.test_code_rules --write  # record lower counts, or what a rule newly in extend-select finds
    python -m tests.test_code_rules --init   # create the first baseline
    python -m tests.test_code_rules --repin  # record new counts after a version bump

A key counts one rule in one file ("ruff:F401 sai/x.py"), so a new finding fails even in a
file that already has old findings of that rule. A fixed finding pays for a new one only when
its file is gone from the working tree (a move or a rename). A file split into two, with the
old file kept, therefore fails for the new file's findings. What a count cannot see: a new
finding that lands in the same change that fixes an old one of the same rule in the same file.

Only tracked files are checked (git ls-files): git add a new file before running this.

The counts hold for the tool and library versions in constraints.txt, which CI installs.
A version change there may move counts; --repin records them, only when a version in
constraints.txt differs from the merge base with origin/main, no other file does except the
baseline, and no untracked file ruff or mypy could read exists.

The counts also hold only for the [tool.ruff*] and [tool.mypy*] tables in REVIEWED_CONFIG. Both
tools run with --config pyproject.toml and without RUFF_* or MYPY* variables, so they read no other
config, and a tracked ruff.toml, mypy.ini or nested tool section fails a test.

ruff format checks only the lines this branch changed since its merge base with origin/main (on a
push to main, since CODE_RULES_BASE), so old files are not reformatted wholesale.

The files in tests/strict_modules.json, and every Python file under sai/ that the merge base with
origin/main does not have, must pass mypy --strict with no error. Every listed file exists. The list only grows:

    python -m tests.test_code_rules --strict-add  # add every sai/ file that passes mypy --strict today
"""

import json
import os
import re
import subprocess
import sys
from collections import Counter
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

import pytest

from tests.test_slop_ratchet import assert_not_above_main, refused, require_origin_main, write_baseline

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CONFIG = ROOT / "pyproject.toml"
CONSTRAINTS = ROOT / "constraints.txt"
BASELINE = Path(__file__).with_name("code_rules_baseline.json")
STRICT = Path(__file__).with_name("strict_modules.json")
REPIN_FILES = {"constraints.txt", "tests/code_rules_baseline.json"}
# Every [tool.ruff*] and [tool.mypy*] table of pyproject.toml. An ignore, exclude or override there
# hides findings the way an inline suppression comment does, so changing either side needs the Owner's yes.
REVIEWED_CONFIG = {
    "ruff": {
        "line-length": 120,
        "target-version": "py310",
        "lint": {
            "ignore": ["BLE001", "S101", "S311"],
            "extend-select": ["S"],
            "per-file-ignores": {
                "scripts/**": ["S310", "S603", "S607"],
                "tests/**": ["S105", "S106", "S108", "S310", "S603", "S607"],
            },
        },
    },
    "mypy": {
        "files": ["sai", "scripts", "tests"],
        "python_version": "3.10",
        "platform": "linux",
        "ignore_missing_imports": True,
        "explicit_package_bases": True,
    },
}
OTHER_CONFIGS = {"ruff.toml", ".ruff.toml", "mypy.ini", ".mypy.ini", "setup.cfg", "pyproject.toml"}
HUNK = re.compile(r"^@@ -\S+ \+(\d+)(?:,(\d+))? @@", re.MULTILINE)
PIN = re.compile(r"^([\w.-]+)==([^\s;]+)", re.MULTILINE)


def _run(*args: str) -> subprocess.CompletedProcess:
    # RUFF_* and MYPY* variables (RUFF_OUTPUT_FILE, MYPYPATH) would change what the tools read or print.
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("RUFF_", "MYPY"))}
    return subprocess.run(
        [sys.executable, "-m", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=False, env=env
    )


def _git(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-c", "core.quotePath=false", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=check,
    )


def _rel(path: str) -> str:
    return (ROOT / path).resolve().relative_to(ROOT.resolve()).as_posix()


def tracked(*pathspecs: str) -> list[str]:
    # shortcut: the paths go on one command line (18k characters for 569 files on 2026-12-09); Windows allows
    # 32767, so pass them in batches or through a file once the tracked Python files near 1000.
    listed = _git("ls-files", "-z", "--", *pathspecs).stdout.split("\0")
    return [rel for rel in listed if rel.endswith(".py") and (ROOT / rel).is_file()]


def ruff_findings(*paths: str) -> list[tuple[str, str]]:
    files = paths or tracked("*.py")
    r = _run("ruff", "check", "--config", str(CONFIG), "--output-format", "json", "--exit-zero", *files)
    assert r.returncode == 0, r.stdout + r.stderr
    return [(f"ruff:{d['code'] or 'syntax-error'}", _rel(d["filename"])) for d in json.loads(r.stdout)]


def mypy_findings(*paths: str) -> list[tuple[str, str]]:
    files = paths or tracked("sai", "scripts", "tests")
    r = _run("mypy", "--config-file", str(CONFIG), "--output", "json", *files)
    # Exit 2 means mypy stopped before checking (a syntax error, a module found twice).
    assert r.returncode in (0, 1), r.stdout + r.stderr
    rows = [json.loads(line) for line in r.stdout.splitlines() if line.startswith("{")]
    return [(f"mypy:{d['code'] or 'misc'}", _rel(d["file"])) for d in rows if d["severity"] == "error"]


def strict_errors(*paths: str) -> dict[str, list[str]]:
    # Its own cache, so the strict run does not invalidate the cache of the baseline run.
    flags = ["--strict", "--cache-dir", ".mypy_cache/strict", "--output", "json"]
    r = _run("mypy", "--config-file", str(CONFIG), *flags, *paths)
    assert r.returncode in (0, 1), r.stdout + r.stderr
    out: dict[str, list[str]] = {rel: [] for rel in paths}
    for line in r.stdout.splitlines():
        d = json.loads(line) if line.startswith("{") else {}
        rel = _rel(d["file"]) if d.get("severity") == "error" else None
        if rel in out:
            out[rel].append(f"{rel}:{d['line']}: {d['message']}  [{d['code'] or 'misc'}]")
    return out


def strict_list() -> list[str]:
    return json.loads(STRICT.read_text(encoding="utf-8"))


def require_merge_base() -> str:
    base = merge_base()
    assert base, (
        "origin/main is missing, or shares no commit with HEAD (a shallow fetch), so the strict list cannot be "
        "compared with main: run git fetch origin main. CI fetches it before the Code rules step."
    )
    return base


def strict_base() -> str:
    """The commit the strict list is compared with: the merge base with origin/main. On a push to main that
    is the pushed commit itself, so CI passes the commit before the push in CODE_RULES_BASE, used unless it
    is unset, all zeros (a new branch) or missing from the clone."""
    base = require_merge_base()
    before = os.environ.get("CODE_RULES_BASE", "").strip()
    if base != _git("rev-parse", "HEAD").stdout.strip() or not before.strip("0"):
        return base
    return before if _git("cat-file", "-e", f"{before}^{{commit}}", check=False).returncode == 0 else base


def new_sai_files(base: str) -> list[str]:
    old = set(_git("ls-tree", "-r", "--name-only", "-z", base, "--", "sai").stdout.split("\0"))
    return [rel for rel in tracked("sai") if rel not in old]


def dropped_entries(on_main: list[str], ours: list[str]) -> list[str]:
    return [rel for rel in on_main if rel not in ours and (ROOT / rel).is_file()]


def counts(found: list[tuple[str, str]]) -> dict[str, int]:
    return dict(sorted(Counter(f"{rule} {rel}" for rule, rel in found).items()))


def merge_base() -> str | None:
    return _git("merge-base", "origin/main", "HEAD", check=False).stdout.strip() or None


def pinned(text: str) -> set[tuple[str, str]]:
    return set(PIN.findall(text))


def pins_changed() -> bool:
    base = merge_base()
    if base is None:
        return False
    was = pinned(_git("show", f"{base}:constraints.txt", check=False).stdout)
    if was == pinned((ROOT / "constraints.txt").read_text(encoding="utf-8")):
        return False
    changed = set(_git("diff", "--name-only", "-z", base).stdout.split("\0")) - {""}
    readable = ["*.py", "*.pyi", "*.toml", "*.ini", "*.cfg"]
    untracked = _git("ls-files", "-z", "--others", "--exclude-standard", "--", *readable).stdout.strip("\0")
    return changed <= REPIN_FILES and not untracked


def tool_config(text: str) -> dict:
    tools = tomllib.loads(text).get("tool", {})
    return {name: table for name, table in tools.items() if name.startswith(("ruff", "mypy"))}


def stray_tool_configs() -> list[str]:
    listed = _git("ls-files", "-z", "--", *(f"*{name}" for name in OTHER_CONFIGS)).stdout.split("\0")
    stray = []
    for rel in listed:
        name = rel.rsplit("/", 1)[-1]
        if name not in OTHER_CONFIGS or rel == "pyproject.toml" or not (ROOT / rel).is_file():
            continue
        text = (ROOT / rel).read_text(encoding="utf-8", errors="replace")
        if name.endswith(("ruff.toml", "mypy.ini")) or re.search(r"^\[(mypy|tool[.:](ruff|mypy))", text, re.MULTILINE):
            stray.append(rel)
    return sorted(stray)


def test_tools_are_the_pinned_versions():
    pins = dict(re.findall(r'"(ruff|mypy)==([^"]+)"', CONFIG.read_text(encoding="utf-8")))
    assert set(pins) == {"ruff", "mypy"}, pins
    constrained = {name: v for name, v in pinned(CONSTRAINTS.read_text(encoding="utf-8")) if name in pins}
    assert constrained == pins, "constraints.txt and pyproject.toml differ"
    ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert '-e ".[dev]" -c constraints.txt' in ci, "the ci.yml python job must install with -c constraints.txt"
    for tool, want in pins.items():
        try:
            installed = version(tool)
        except PackageNotFoundError:
            installed = "missing"
        assert installed == want, f"{tool} {installed}, the baseline needs {want}: pip install -e .[dev]"


def test_findings_only_shrink():
    now, was = counts(ruff_findings() + mypy_findings()), json.loads(BASELINE.read_text(encoding="utf-8"))
    diff = [f"{k}: {was.get(k, 0)} -> {now.get(k, 0)}" for k in sorted(now | was) if now.get(k, 0) != was.get(k, 0)]
    assert not diff, "More: fix the code. Fewer: run python -m tests.test_code_rules --write\n" + "\n".join(diff)


def test_baseline_not_above_main():
    if pins_changed():
        pytest.skip(
            "a version bump in constraints.txt with no other change, so --repin may raise counts: "
            "check that each changed key fits the versions that changed"
        )
    assert_not_above_main(BASELINE, newly_selected())


def newly_selected() -> re.Pattern[str] | None:
    """Keys of the ruff rules this branch adds to extend-select. Main's baseline cannot hold them yet, so the
    branch that selects a rule records what main's code already has; test_findings_only_shrink still pins them.
    """
    shown = _git("show", "origin/main:pyproject.toml", check=False).stdout
    was = tool_config(shown).get("ruff", {}).get("lint", {}).get("extend-select", []) if shown else []
    now = tool_config(CONFIG.read_text(encoding="utf-8")).get("ruff", {}).get("lint", {}).get("extend-select", [])
    main_baseline = _git("show", f"origin/main:{BASELINE.relative_to(ROOT).as_posix()}", check=False).stdout
    return rule_keys(new_prefixes(set(now) - set(was), json.loads(main_baseline) if main_baseline else {}))


def new_prefixes(added: set[str], main_keys: dict[str, int]) -> set[str]:
    # A rule ruff already checks by default has keys on main: adding it to extend-select must not unlock its counts.
    return {p for p in added if not any((keys := rule_keys({p})) and keys.match(k) for k in main_keys)}


def test_a_rule_main_already_counts_is_not_exempt():
    main_keys = {"ruff:UP045 sai/attachments/vision.py": 3, "ruff:SIM102 sai/runtime/core.py": 1}
    assert new_prefixes({"S", "UP"}, main_keys) == {"S"}


def rule_keys(prefixes: set[str]) -> re.Pattern[str] | None:
    # A digit after the prefix, so S does not also match SIM.
    return re.compile(rf"ruff:({'|'.join(sorted(prefixes))})\d") if prefixes else None


def test_rule_keys_match_only_their_own_codes():
    keys = rule_keys({"S"})
    assert keys and keys.match("ruff:S603 sai/runtime/core.py")
    assert not keys.match("ruff:SIM102 sai/runtime/core.py")
    assert not keys.match("mypy:S603 sai/runtime/core.py")
    assert rule_keys(set()) is None


def test_checks_see_a_new_lint_and_type_error(tmp_path, monkeypatch):
    monkeypatch.setattr(sys.modules[__name__], "ROOT", tmp_path)
    monkeypatch.setenv("RUFF_OUTPUT_FILE", str(tmp_path / "elsewhere.json"))
    monkeypatch.setenv("MYPYPATH", str(tmp_path / "stubs"))
    _write(tmp_path, "stubs/typed.pyi", "count: str\n")
    (tmp_path / "lint.py").write_text("import os\n", encoding="utf-8")
    (tmp_path / "typed.py").write_text("count: int = 'one'\n", encoding="utf-8")
    assert ("ruff:F401", "lint.py") in ruff_findings("lint.py")
    assert mypy_findings("typed.py") == [("mypy:assignment", "typed.py")]


def test_strict_modules_pass_mypy_strict():
    listed = strict_list()
    assert listed == sorted(set(listed)), "keep tests/strict_modules.json sorted, each file once"
    checked = sorted(set(listed) | set(new_sai_files(strict_base())))
    errors = [e for found in strict_errors(*checked).values() for e in found]
    assert not errors, (
        "These files are on tests/strict_modules.json, or are new under sai/, and must pass mypy --strict. "
        "Fix each line in the code: handle the None branch before using the value, give each function, "
        "parameter and container its real type. No # type: ignore, Any or cast, and the file stays on the list.\n"
        + "\n".join(errors)
    )


def test_strict_list_files_exist():
    gone = [rel for rel in strict_list() if not (ROOT / rel).is_file()]
    assert not gone, (
        "tests/strict_modules.json lists files that no longer exist. Remove these lines, or run "
        "python -m tests.test_code_rules --strict-add, which drops them:\n" + "\n".join(gone)
    )


def test_strict_list_only_grows():
    base = strict_base()
    rel = STRICT.relative_to(ROOT).as_posix()
    if not _git("ls-tree", "--name-only", base, "--", rel).stdout.strip():
        return
    dropped = dropped_entries(json.loads(_git("show", f"{base}:{rel}").stdout), strict_list())
    assert not dropped, (
        "tests/strict_modules.json lost entries that main has. Put them back and fix the file's mypy --strict "
        "errors instead. An entry may leave only when its file no longer exists in the working tree (deleted, or "
        "moved and listed under its new path):\n" + "\n".join(dropped)
    )


def test_new_sai_files_are_on_the_strict_list():
    listed = set(strict_list())
    missing = [rel for rel in new_sai_files(strict_base()) if rel not in listed]
    assert not missing, (
        "New Python files under sai/ go on tests/strict_modules.json and pass mypy --strict. Add them with "
        "python -m tests.test_code_rules --strict-add, or by hand in sorted order:\n" + "\n".join(missing)
    )


def test_strict_checks_see_a_none_path_and_a_new_file(behind_main):
    _write(behind_main, "sai/__init__.py", "")
    _write(behind_main, "sai/host.py", "def host(x: str | None) -> str:\n    return x.lower()\n")
    _git_in(behind_main, "add", "sai")
    assert new_sai_files(merge_base() or "") == ["sai/__init__.py", "sai/host.py"]
    assert [e.split(": ", 1)[0] for e in strict_errors("sai/host.py")["sai/host.py"]] == ["sai/host.py:2"]
    assert dropped_entries(["sai/host.py", "sai/gone.py"], []) == ["sai/host.py"]


def test_strict_checks_compare_a_push_to_main_with_the_commit_before_it(tmp_path, monkeypatch):
    _git_in(tmp_path, "init", "-q")
    _write(tmp_path, "sai/kept.py", "")
    _write(tmp_path, "tests/strict_modules.json", '["sai/kept.py"]\n')
    _git_in(tmp_path, "add", ".")
    _git_in(tmp_path, "commit", "-qm", "main before the push")
    before = _git_in(tmp_path, "rev-parse", "HEAD")
    _write(tmp_path, "sai/new.py", "")
    _write(tmp_path, "tests/strict_modules.json", "[]\n")
    _git_in(tmp_path, "add", ".")
    _git_in(tmp_path, "commit", "-qm", "pushed: drops a listed file that exists, adds an unlisted one")
    _git_in(tmp_path, "update-ref", "refs/remotes/origin/main", "HEAD")
    head = _git_in(tmp_path, "rev-parse", "HEAD")
    module = sys.modules[__name__]
    monkeypatch.setattr(module, "ROOT", tmp_path)
    monkeypatch.setattr(module, "STRICT", tmp_path / "tests" / "strict_modules.json")
    for unusable in ("", "0" * 40, "1" * 40):
        monkeypatch.setenv("CODE_RULES_BASE", unusable)
        assert strict_base() == head
    monkeypatch.setenv("CODE_RULES_BASE", before)
    assert strict_base() == before
    with pytest.raises(AssertionError, match="sai/kept.py"):
        test_strict_list_only_grows()
    with pytest.raises(AssertionError, match="sai/new.py"):
        test_new_sai_files_are_on_the_strict_list()


def changed_python_lines() -> dict[str, list[str]] | None:
    if merge_base() is None:
        return None
    base = strict_base()
    # Fixed prefixes: diff.noprefix or diff.mnemonicPrefix would hide every "+++ b/" line.
    prefixes = ["--src-prefix=a/", "--dst-prefix=b/"]
    diff = _git("diff", "-U0", "--no-color", "--no-ext-diff", *prefixes, "--diff-filter=AMR", base, "--", "*.py").stdout
    out: dict[str, list[str]] = {}
    for part in diff.split("\ndiff --git "):
        name = re.search(r"^\+\+\+ b/(.+)$", part, re.MULTILINE)
        if name:
            # The end line is exclusive: "--range=5-7" formats lines 5 and 6.
            ranges = [(int(start), int(n or 1)) for start, n in HUNK.findall(part)]
            out[name.group(1)] = [f"{start}-{start + n}" for start, n in ranges if n]
    untracked = _git("ls-files", "--others", "--exclude-standard", "--", "*.py").stdout
    out.update((rel, [""]) for rel in untracked.splitlines())
    return {rel: ranges for rel, ranges in out.items() if ranges}


def test_changed_lines_are_formatted():
    require_origin_main()
    changed = changed_python_lines()
    if changed is None:
        pytest.skip("origin/main and HEAD share no commit here (a shallow fetch), so this branch's lines are unknown")
    if not changed:
        pytest.skip("no Python file differs from the base (strict_base), so no line is format-checked")
    failed = []
    for rel, ranges in changed.items():
        for span in ranges:
            r = _run("ruff", "format", "--check", "--config", str(CONFIG), *([f"--range={span}"] if span else []), rel)
            if r.returncode != 0:
                failed.append(r.stdout + r.stderr)
    assert not failed, "Run ruff format on the lines you changed:\n" + "\n".join(failed)


def test_a_fix_pays_only_for_a_moved_file():
    kept = {"ruff:F401 sai/runtime/events.py": 1}
    assert refused(kept, {"ruff:F401 sai/runtime/weekly.py": 1}) == ["ruff:F401 sai/runtime/weekly.py: new, 1"]
    assert refused({"ruff:F401 sai/runtime/gone.py": 1}, {"ruff:F401 sai/runtime/weekly.py": 1}) == []
    split = {"ruff:F401 sai/runtime/events.py": 1, "ruff:F401 sai/runtime/weekly.py": 2}
    assert refused({"ruff:F401 sai/runtime/events.py": 3}, split) == ["ruff:F401 sai/runtime/weekly.py: new, 2"]


def _git_in(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    ).stdout.strip()


def _write(repo: Path, rel: str, text: str) -> None:
    (repo / rel).parent.mkdir(parents=True, exist_ok=True)
    (repo / rel).write_text(text, encoding="utf-8")


@pytest.fixture
def behind_main(tmp_path, monkeypatch):
    _git_in(tmp_path, "init", "-q")
    for rel in ("old.py", "mine.py", "表.py"):
        _write(tmp_path, rel, "x=1\ny=2\n")
    _write(tmp_path, "constraints.txt", "ruff==1\n")
    _git_in(tmp_path, "add", ".")
    _git_in(tmp_path, "commit", "-qm", "base")
    cut = _git_in(tmp_path, "rev-parse", "HEAD")
    _write(tmp_path, "old.py", "x=1\ny=3\n")
    _git_in(tmp_path, "commit", "-qam", "main edits an unformatted line")
    _git_in(tmp_path, "update-ref", "refs/remotes/origin/main", "HEAD")
    _git_in(tmp_path, "checkout", "-q", "-b", "branch", cut)
    for rel in ("mine.py", "表.py"):
        _write(tmp_path, rel, "x=1\ny=2\nz = 3\n")
    _git_in(tmp_path, "commit", "-qam", "branch")
    monkeypatch.setattr(sys.modules[__name__], "ROOT", tmp_path)
    return tmp_path


def test_format_check_sees_only_the_branch_lines(behind_main):
    assert changed_python_lines() == {"mine.py": ["3-4"], "表.py": ["3-4"]}


def test_format_check_ignores_diff_prefix_settings(behind_main):
    _git_in(behind_main, "config", "diff.noprefix", "true")
    assert changed_python_lines() == {"mine.py": ["3-4"], "表.py": ["3-4"]}


def test_format_check_on_a_push_to_main_sees_the_pushed_lines(tmp_path, monkeypatch):
    _git_in(tmp_path, "init", "-q")
    _write(tmp_path, "kept.py", "x = 1\n")
    _git_in(tmp_path, "add", ".")
    _git_in(tmp_path, "commit", "-qm", "main before the push")
    before = _git_in(tmp_path, "rev-parse", "HEAD")
    _write(tmp_path, "kept.py", "x = 1\ny=2\n")
    _git_in(tmp_path, "commit", "-qam", "pushed: an unformatted line")
    _git_in(tmp_path, "update-ref", "refs/remotes/origin/main", "HEAD")
    monkeypatch.setattr(sys.modules[__name__], "ROOT", tmp_path)
    monkeypatch.setenv("CODE_RULES_BASE", before)
    assert changed_python_lines() == {"kept.py": ["2-3"]}
    with pytest.raises(AssertionError, match="kept.py"):
        test_changed_lines_are_formatted()


def test_lint_sees_tracked_files_only(behind_main):
    _write(behind_main, ".gitignore", "ignored.py\n")
    _write(behind_main, "ignored.py", "import os\n")
    _git_in(behind_main, "add", "-f", "ignored.py")
    _write(behind_main, "scratch.py", "import os\n")
    assert {rel for rule, rel in ruff_findings() if rule == "ruff:F401"} == {"ignored.py"}


def test_repin_needs_a_version_change_and_no_python_change(behind_main):
    _git_in(behind_main, "checkout", "-q", "-b", "bump", "origin/main")
    assert not pins_changed()
    _write(behind_main, "constraints.txt", "# bump\nruff==1\n\n")
    assert not pins_changed(), "a comment is not a version change"
    _write(behind_main, "constraints.txt", "ruff==2 ; python_version >= '3.10'\n    # via sai\n")
    assert pins_changed()
    _write(behind_main, "mine.py", "x=1\ny=2\nz = 3\n")
    assert not pins_changed(), "a pin bump lands without other changes"


def test_the_branch_python_change_blocks_repin(behind_main):
    _write(behind_main, "constraints.txt", "ruff==2\n")
    assert not pins_changed()


def test_repin_refuses_any_change_but_the_pins_and_the_baseline(behind_main):
    _git_in(behind_main, "checkout", "-q", "-b", "bump", "origin/main")
    _write(behind_main, "constraints.txt", "ruff==2\n")
    _write(behind_main, "tests/code_rules_baseline.json", "{}\n")
    _git_in(behind_main, "add", ".")
    assert pins_changed()
    _write(behind_main, "stubs/events.pyi", "x: int\n")
    assert not pins_changed(), "mypy reads an untracked stub"
    (behind_main / "stubs/events.pyi").unlink()
    _write(behind_main, "pyproject.toml", '[tool.ruff.lint]\nignore = ["BLE001"]\n')
    assert not pins_changed(), "an untracked config file"
    _git_in(behind_main, "add", "pyproject.toml")
    assert not pins_changed(), "a staged config change"


def test_tool_config_is_the_reviewed_one():
    assert tool_config(CONFIG.read_text(encoding="utf-8")) == REVIEWED_CONFIG, (
        "[tool.ruff*] or [tool.mypy*] in pyproject.toml differs from REVIEWED_CONFIG. A config change decides what "
        "the checks see, so it is a reviewed change: it needs the Owner's yes before either side is edited."
    )


def test_ruff_and_mypy_pin_the_same_python():
    mypy_target = "py" + REVIEWED_CONFIG["mypy"]["python_version"].replace(".", "")
    assert REVIEWED_CONFIG["ruff"].get("target-version") == mypy_target, (
        "ruff needs its own target-version, or requires-python in [project] decides what it checks"
    )


@pytest.mark.parametrize(
    "added",
    [
        '[tool.ruff.lint.extend-per-file-ignores]\n"sai/runtime/events.py" = ["F401"]\n',
        '[[tool.mypy.overrides]]\nmodule = "sai.runtime.weekly"\nignore_errors = true\n',
        "[tool.ruff-extra]\nx = 1\n",
    ],
)
def test_a_config_ignore_or_override_is_not_the_reviewed_config(added):
    assert tool_config(CONFIG.read_text(encoding="utf-8") + "\n" + added) != REVIEWED_CONFIG


def test_no_other_ruff_or_mypy_config_is_tracked():
    assert stray_tool_configs() == []


def test_stray_configs_are_found(behind_main):
    _write(behind_main, "sai/ruff.toml", "")
    _write(behind_main, ".mypy.ini", "")
    _write(behind_main, "setup.cfg", "[mypy]\nignore_errors = True\n")
    _write(behind_main, "pkg/pyproject.toml", "[tool.ruff]\nexclude = ['*']\n")
    _write(behind_main, "other/setup.cfg", "[metadata]\nname = x\n")
    _write(behind_main, "other/pyproject.toml", "[project]\nname = 'x'\n")
    _write(behind_main, "untracked/mypy.ini", "")
    _git_in(behind_main, "add", "sai", ".mypy.ini", "setup.cfg", "pkg", "other")
    assert stray_tool_configs() == [".mypy.ini", "pkg/pyproject.toml", "sai/ruff.toml", "setup.cfg"]


def strict_add() -> int:
    passing = [rel for rel, found in strict_errors(*tracked("sai")).items() if not found]
    listed = [rel for rel in strict_list() if (ROOT / rel).is_file()]
    STRICT.write_text(json.dumps(sorted(set(listed) | set(passing)), indent=2) + "\n", encoding="utf-8")
    print(f"{len(set(listed) | set(passing))} files on {STRICT.name}")
    return 0


def main() -> int:
    if "--strict-add" in sys.argv:
        return strict_add()
    found = ruff_findings() + mypy_findings()
    for rule, rel in found:
        print(f"{rel}  {rule}")
    print(dict(Counter(rule for rule, _ in found)))
    if "--repin" in sys.argv:
        if not pins_changed():
            print("--repin needs a version change in constraints.txt and no other change. Fix the code instead.")
            return 1
        BASELINE.write_text(json.dumps(counts(found), indent=2) + "\n", encoding="utf-8")
        return 0
    init = "--init" in sys.argv
    if init or "--write" in sys.argv:
        error = write_baseline(BASELINE, counts(found), init, newly_selected())
        if error:
            print(error)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
