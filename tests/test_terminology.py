"""Retired terms stay out of the UI text and the handbook.

The retired-terms table and the allow-list live in the glossary page; this test
reads them from there so there is exactly one list.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GLOSSARY = ROOT / "docs" / "handbook" / "glossary.md"
LOCALES = ROOT / "ui" / "src" / "locales"
UI_SRC = ROOT / "ui" / "src"
HANDBOOK = ROOT / "docs" / "handbook"
UI_SOURCE_SUFFIXES = {".ts", ".tsx", ".js", ".jsx", ".html", ".css"}
SCOPE_ALL = "全部"
SCOPE_LOCALES = "翻譯檔"
SCOPE_STRINGS = "翻譯檔與程式字串"
SCOPE_LOCALES_HANDBOOK = "翻譯檔與手冊"
# One key per line in the locale files; only the value after `"key": ` is text a person sees.
JSON_VALUE = re.compile(r'^\s*"[^"]*"\s*:\s*(.*)$')
PLACEHOLDER = re.compile(r"\{\{[^}]*\}\}")
# shortcut: one-line literals only; a template literal that spans lines is not read. Upgrade with a real tokenizer if one slips through.
STRING_LITERAL = re.compile(r"""(['"`])((?:\\.|(?!\1).)*)\1""")


def _table(heading: str) -> list[list[str]]:
    lines = GLOSSARY.read_text(encoding="utf-8").splitlines()
    start = lines.index(heading)
    rows: list[list[str]] = []
    for line in lines[start + 1:]:
        if line.startswith("## "):
            break
        if line.startswith("|") and not set(line) <= set("|- "):
            rows.append([c.strip() for c in line.strip().strip("|").split("|")])
    return rows[1:]  # drop the header row


def retired_terms() -> list[tuple[str, str, str]]:
    return [(term, repl, scope) for term, repl, scope in _table("## 停用名詞清單")]


def allowed_phrases() -> list[str]:
    return [row[0] for row in _table("## 允許清單")]


def _pattern(term: str, case_sensitive: bool = False) -> re.Pattern[str]:
    if term.isascii():
        flags = 0 if case_sensitive else re.IGNORECASE
        return re.compile(rf"(?<![A-Za-z]){re.escape(term)}(?![A-Za-z])", flags)
    return re.compile(re.escape(term))


def find_terms(text: str, terms, allowed, case_sensitive: bool = False) -> list[tuple[str, str]]:
    """Return (term, replacement) for each retired term in text, longest match only."""
    text = PLACEHOLDER.sub(" ", text)  # {{domain}} is a variable name, not displayed text
    for phrase in allowed:
        text = re.sub(re.escape(phrase), " ", text, flags=re.IGNORECASE)
    hits = [(t, r) for t, r, _ in terms if _pattern(t, case_sensitive).search(text)]
    return [(t, r) for t, r in hits if not any(t != u and t.lower() in u.lower() for u, _ in hits)]


def scan(path: Path, terms, allowed, json_values: bool = False, strings_only: bool = False) -> list[str]:
    """strings_only: read only the quoted literals of a code line, with English matched case-sensitively
    (so a route or key such as 'library' is not text a person sees)."""
    out = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if json_values:
            m = JSON_VALUE.match(line)
            line = m.group(1) if m else line
        if strings_only:
            line = "\n".join(m.group(2) for m in STRING_LITERAL.finditer(line))
        for term, repl in find_terms(line, terms, allowed, case_sensitive=strings_only):
            out.append(f"{path.relative_to(ROOT).as_posix()}:{n}: 「{term}」已停用，改用「{repl}」")
    return out


def _ui_source_files():
    for p in UI_SRC.rglob("*"):
        rel = p.relative_to(UI_SRC).as_posix()
        if (p.suffix in UI_SOURCE_SUFFIXES and p.is_file()
                and not rel.startswith(("locales/", "generated/", "test/"))
                and ".test." not in p.name and ".spec." not in p.name):
            yield p


def test_glossary_has_the_retired_terms_list():
    terms = retired_terms()
    assert {"圖書館", "領域", "主題", "星系", "架位", "移架"} <= {t for t, _, _ in terms}
    assert {s for _, _, s in terms} == {SCOPE_ALL, SCOPE_LOCALES, SCOPE_STRINGS, SCOPE_LOCALES_HANDBOOK}


def test_no_retired_terms_in_ui_or_handbook():
    terms, allowed = retired_terms(), allowed_phrases()
    everywhere = [t for t in terms if t[2] == SCOPE_ALL]
    in_handbook = [t for t in terms if t[2] in (SCOPE_ALL, SCOPE_LOCALES_HANDBOOK)]
    in_strings = [t for t in terms if t[2] == SCOPE_STRINGS]
    found: list[str] = []
    for p in sorted(LOCALES.rglob("*.json")):
        found += scan(p, terms, allowed, json_values=True)
    for p in sorted(_ui_source_files()):
        found += scan(p, everywhere, allowed)
        found += scan(p, in_strings, allowed, strings_only=True)
    for p in sorted(HANDBOOK.rglob("*")):
        if p.is_file() and p != GLOSSARY and p.suffix in {".md", ".yaml", ".yml"}:
            found += scan(p, in_handbook, allowed)
    assert not found, "停用名詞仍在使用（名詞表：docs/handbook/glossary.md）：\n" + "\n".join(found)


def test_scan_flags_a_planted_term_with_file_line_and_replacement(tmp_path, monkeypatch):
    monkeypatch.setitem(globals(), "ROOT", tmp_path)
    f = tmp_path / "x.json"
    f.write_text('{\n  "title": "知識宇宙",\n  "theme": "外觀主題",\n  "domain": "Region"\n}\n', encoding="utf-8")
    assert scan(f, retired_terms(), allowed_phrases(), json_values=True) == [
        "x.json:2: 「知識宇宙」已停用，改用「星圖」",
    ]


def test_code_strings_are_checked_but_identifiers_are_not(tmp_path, monkeypatch):
    monkeypatch.setitem(globals(), "ROOT", tmp_path)
    f = tmp_path / "x.tsx"
    f.write_text("import { Library } from 'icons'\n"
                 "const a = view === 'library' // 主題 in a comment\n"
                 "const b = pick('跨主題的支持', 'Sources / Library')\n", encoding="utf-8")
    terms = [t for t in retired_terms() if t[2] == SCOPE_STRINGS]
    assert scan(f, terms, allowed_phrases(), strings_only=True) == [
        "x.tsx:3: 「主題」已停用，改用「區域」",
        "x.tsx:3: 「Library」已停用，改用「Archive」",
    ]


def test_allow_list_matches_the_whole_phrase_only():
    terms, allowed = retired_terms(), allowed_phrases()
    assert find_terms("例如你多次聊到同一個主題", terms, allowed) == []
    assert find_terms("把來源移到同一個主題", terms, allowed) == [("主題", "區域")]
