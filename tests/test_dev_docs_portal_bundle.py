"""DEV-DOCS-PORTAL-001 §4 test 2: every docs page and heading in the bundle
carries a source_path and a line, and both point into a real file."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, REPO / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def bundle() -> dict:
    return _load("build_docs_bundle").build_bundle()


def _check(ref: dict, where: str) -> list[str]:
    """The file exists, the line is inside it, and a heading's line holds its title."""
    path = REPO / str(ref.get("source_path", ""))
    if not ref.get("source_path") or not path.is_file():
        return [f"{where}: missing file {ref.get('source_path')!r}"]
    lines = path.read_text(encoding="utf-8").splitlines()
    problems = []
    for item in [ref, *ref.get("headings", [])]:
        line = item.get("line")
        if not isinstance(line, int) or not 1 <= line <= max(len(lines), 1):
            problems.append(f"{where}: line {line!r} outside 1..{len(lines)}")
        elif item is not ref and item["title"].split()[0].strip("`*_[") not in lines[line - 1]:
            problems.append(f"{where}: line {line} does not hold {item['title']!r}")
    return problems


def test_every_handbook_page_and_heading_points_into_its_file(bundle):
    pages = bundle["handbook"]["pages"]
    assert pages, "the handbook has pages"
    problems = []
    for page_id, page in pages.items():
        if page.get("missing"):
            continue
        assert page["source_path"].startswith("docs/handbook/"), page_id
        assert page["headings"], f"{page_id} has headings"
        problems += _check(page, page_id)
    assert not problems, problems


def test_every_canonical_source_and_section_points_into_its_file(bundle):
    sources = bundle["sources"]
    for rel in ("docs/source/SPEC.yaml", "docs/source/CURRENT_STATE.json", "docs/source/DECISIONS.json", "docs/source/ROADMAP.yaml"):
        assert rel in sources and sources[rel]["headings"], rel
    problems = [p for rel, ref in sources.items() for p in _check(ref, rel)]
    assert not problems, problems


def test_paths_are_repo_relative_so_a_build_carries_no_machine_path(bundle):
    refs = [*bundle["sources"].values(), *(p for p in bundle["handbook"]["pages"].values() if not p.get("missing"))]
    for ref in refs:
        assert not Path(ref["source_path"]).is_absolute() and "\\" not in ref["source_path"], ref["source_path"]


def test_markdown_headings_skip_fences_and_match_the_ui_outline():
    builder = _load("build_docs_bundle")
    text = "# Title\n\n```\n# not a heading\n```\n## A [link](x.md) and `code`\n### Third ###\n"
    assert builder.markdown_headings(text) == [
        {"title": "Title", "level": 1, "line": 1},
        {"title": "A link and code", "level": 2, "line": 6},
        {"title": "Third", "level": 3, "line": 7},
    ]


# Product names and version numbers (v1) may stay in Latin letters; every other nav word is Chinese.
_NAV_PRODUCT_NAMES = ("Sai", "Google Drive")


def test_nav_titles_do_not_mix_chinese_and_english():
    import re

    import yaml

    index = yaml.safe_load((REPO / "docs" / "handbook" / "index.yaml").read_text(encoding="utf-8"))
    titles = [index["title"]]
    for section in index["sections"]:
        titles.append(section["title"])
        titles.extend(page["title"] for page in section.get("pages", []))
    mixed = []
    for title in titles:
        rest = title
        for name in _NAV_PRODUCT_NAMES:
            rest = rest.replace(name, "")
        if re.search(r"[A-Za-z]", re.sub(r"v[0-9][0-9.]*", "", rest)):
            mixed.append(title)
    assert mixed == [], f"nav titles mix Chinese and English: {mixed}"
