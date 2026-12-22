"""Every locale key is one the interface can show."""

from __future__ import annotations

import json
import re

from sai.paths import get_sai_root

UI = get_sai_root() / "ui" / "src"
LOCALES = UI / "locales"

PLURAL = re.compile(r"_(zero|one|two|few|many|other)$")
# The closing quote is only looked at, so two strings side by side are both found.
LITERAL = re.compile(r"""['"`](?:\w+:)?([\w.-]+)(?=\\?['"`])""")
TEMPLATE = re.compile(r"`(?:\w+:)?([\w.-]*\.[\w-]*)\$\{")
NESTED = re.compile(r"\$t\((?:\w+:)?([\w.-]+)")


def key_uses(source: str) -> tuple[set[str], set[str]]:
    """The keys named in full, and the prefixes that code completes at run time."""
    names = set(LITERAL.findall(source)) | set(NESTED.findall(source))
    return names, set(TEMPLATE.findall(source)) | {name for name in names if name.endswith(".")}


def leaves(node: dict, at: str = "") -> set[str]:
    out: set[str] = set()
    for name, value in node.items():
        out |= leaves(value, f"{at}{name}.") if isinstance(value, dict) else {at + name}
    return out


def unused(keys: set[str], source: str) -> list[str]:
    names, prefixes = key_uses(source)
    return sorted(
        k
        for k in keys
        if PLURAL.sub("", k) not in names and k not in names and not any(k.startswith(p) for p in prefixes)
    )


def interface_source() -> str:
    files = [
        f
        for f in UI.rglob("*")
        if f.suffix in {".ts", ".tsx", ".js"}
        and ".test." not in f.name
        and not {"generated", "test"} & set(f.relative_to(UI).parts)
    ]
    text = "\n".join(f.read_text(encoding="utf-8") for f in files)
    texts = "\n".join(f.read_text(encoding="utf-8") for f in LOCALES.rglob("*.json"))
    return f"{text}\n{' '.join(m.group(0) for m in NESTED.finditer(texts))}"


def test_the_reader_knows_every_way_the_interface_names_a_key():
    source = r"""
      t(on ? 'a.on':'a.off'); t('shell:b.title'); t(`c.${x}`); T('d.'+k); t('n', {count})
      "<span data-i18n=\"e.markup\"></span>"  "f": "$t(g.nested) more"
    """
    used = {"a.on", "a.off", "b.title", "c.any", "d.any", "n_one", "n_other", "e.markup", "g.nested"}
    assert unused(used | {"a.gone", "h.gone"}, source) == ["a.gone", "h.gone"]


def test_every_locale_key_is_used():
    source = interface_source()
    found = {}
    for path in sorted(LOCALES.rglob("*.json")):
        if gone := unused(leaves(json.loads(path.read_text(encoding="utf-8"))), source):
            found[f"{path.parent.name}/{path.name}"] = gone
    assert not found, f"no code names these keys; delete them from both languages: {found}"
