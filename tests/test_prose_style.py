"""Writing rules (AGENTS.md, Writing): the repository passes scripts/prose_check.py.

The checker reads prose only (comments, docstrings, Markdown, docs/source and
locale strings), so these tests pin both directions: slop in prose fails, and
code that happens to hold the same characters passes.
"""
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("prose_check", ROOT / "scripts" / "prose_check.py")
pc = importlib.util.module_from_spec(_spec)
sys.modules["prose_check"] = pc  # dataclasses look the module up while it loads
_spec.loader.exec_module(pc)


def rules(rel: str, src: str) -> list[str]:
    return [f.rule for f in pc.check_file(rel, src)]


def test_repository_follows_the_writing_rules():
    found = pc.run({f: None for f in pc.tracked_files()})
    assert not found, "\n".join(map(str, found[:40])) + "\n\nRun: python scripts/prose_check.py"


def test_python_comment_and_docstring_are_checked_but_strings_are_not():
    src = '"""Loads the file — then parses it."""\nEMPTY = "—"\nx = 1  # cached — never refetched\n'
    assert rules("a.py", src) == ["13", "13"]


def test_js_comments_are_checked_and_strings_regex_and_templates_are_not():
    src = (
        "const a = '— not prose', b = `x ${y} — z`, r = /a—b/;\n"
        "// one line — a comment\n"
        "/* block — comment */\n"
    )
    assert rules("a.ts", src) == ["13", "13"]


def test_a_lone_dash_symbol_passes():
    for line in ["| — | — |", "排名 —，檢索池排名 —，not_found", "顯示「—」", "(A 記為 —)"]:
        assert rules("a.md", line + "\n") == [], line


def test_markdown_rules():
    assert rules("a.md", "**Promise:** Sai must not resend it.\n") == ["16"]
    assert rules("a.md", "**日期：** 2026-11-22\n") == []  # a field, not a header
    assert rules("a.md", "## Reading The Whole Atlas\n") == ["17"]
    assert rules("a.md", "We delve into it.\n") == ["7"]
    assert rules("a.md", "```\nx — y\n```\n> quoted — model text\n") == []
    assert rules("a.md", "He said “hi”.\n") == ["19", "19"]
    assert rules("a.md", "Strip `“”` from titles.\n") == []  # inline code


def test_ignore_marker():
    assert rules("a.py", "x = 1  # don’t — kept on purpose (unslop: ignore)\n") == []
