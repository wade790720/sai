"""Owner order for library shelves. With no row, shelves stay first-shelved.

One append-only row names the order of topics in a domain, or of sources on
one shelf. The latest row for that place wins. A row this build does not
know (a different v) is skipped, so the existing order remains.
"""

from __future__ import annotations

from typing import Any, Callable, TypeVar

ORDER_VERSION = 1
KINDS = frozenset({"topics", "sources"})

T = TypeVar("T")


def place(items: list[T], ids: list[str] | None, key: Callable[[T], str]) -> list[T]:
    """Names in `ids` come first, in that order. The rest keep their order."""
    if not ids:
        return list(items)
    rank: dict[str, int] = {}
    for ident in ids:
        if ident not in rank:
            rank[ident] = len(rank)
    known = [item for item in items if key(item) in rank]
    rest = [item for item in items if key(item) not in rank]
    known.sort(key=lambda item: rank[key(item)])
    return known + rest


def apply_source_order(
    items: list[dict[str, Any]], orders: dict[tuple[str, str, str], list[str]],
) -> list[dict[str, Any]]:
    """Reorder sources inside the slots their shelf already occupies.

    A shelf with no recorded order stays in the order it arrived in.
    """
    positions: dict[tuple[str, str, str], list[int]] = {}
    for index, item in enumerate(items):
        slot = ("sources", str(item.get("domain") or ""), str(item.get("topic") or ""))
        if slot in orders:
            positions.setdefault(slot, []).append(index)
    if not positions:
        return list(items)
    out = list(items)
    for slot, indexes in positions.items():
        group = [items[i] for i in indexes]
        placed = place(group, orders[slot], lambda row: str(row["id"]))
        for index, item in zip(indexes, placed):
            out[index] = item
    return out


def clean_ids(kind: str, raw: Any) -> list[str]:
    if kind not in KINDS or not isinstance(raw, list):
        raise ValueError("ids")
    found: list[str] = []
    for item in raw:
        if not isinstance(item, str):
            continue
        label = " ".join(item.split()) if kind == "topics" else item.strip()
        if label and label not in found:
            found.append(label)
    return found


def read_orders(rows: list[Any]) -> dict[tuple[str, str, str], list[str]]:
    found: dict[tuple[str, str, str], list[str]] = {}
    for row in rows:
        parsed = _parse(row)
        if parsed is None:
            continue
        found[(parsed["kind"], parsed["domain"], parsed["topic"])] = parsed["ids"]
    return found


def _parse(row: Any) -> dict[str, Any] | None:
    if not isinstance(row, dict) or row.get("v") != ORDER_VERSION:
        return None
    kind = row.get("kind")
    if kind not in KINDS:
        return None
    domain = " ".join(str(row.get("domain") or "").split())
    topic = " ".join(str(row.get("topic") or "").split())
    if not domain or (kind == "topics" and topic):
        return None
    ids = row.get("ids")
    if not isinstance(ids, list):
        return None
    clean: list[str] = []
    for item in ids:
        if not isinstance(item, str):
            continue
        label = " ".join(item.split()) if kind == "topics" else item.strip()
        if label and label not in clean:
            clean.append(label)
    if not clean:
        return None
    return {"kind": kind, "domain": domain, "topic": topic, "ids": clean}
