"""Script folding for matching only (INGEST-CLEAN-001). No Sai imports, so any layer can use it."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def _t2s_table() -> dict[int, str]:
    """OpenCC's Traditional-to-Simplified character table (first candidate per character)."""
    import opencc  # opencc-python-reimplemented: data only, no native code

    table: dict[int, str] = {}
    path = Path(opencc.__file__).parent / "dictionary" / "TSCharacters.txt"
    for line in path.read_text(encoding="utf-8").splitlines():
        trad, _, simp = line.partition("\t")
        if len(trad) == 1 and simp:
            table[ord(trad)] = simp.split(" ")[0]
    if not table:
        raise RuntimeError(f"OpenCC character table is empty: {path}")
    return table


def fold_script(text: str) -> str:
    """Traditional to Simplified Chinese, for matching only (INGEST-CLEAN-001).

    Stored text, quotes and what the user sees never pass through this. Folding
    goes to Simplified because Traditional to Simplified is many-to-one (發/髮 → 发),
    so it is deterministic. Character table only: no phrase rules, no model.
    """
    return (text or "").translate(_t2s_table())
