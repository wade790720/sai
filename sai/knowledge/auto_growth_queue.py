"""The automatic growth queue, read from the rows of auto_growth.jsonl (row kinds: auto_growth.py)."""

from __future__ import annotations

from typing import Any

PENDING, SENT, DONE, SKIPPED, UNCERTAIN, FAILED = "pending", "sent", "done", "skipped", "uncertain", "failed"

#: The origin of an item a person asked for again. It goes first, and once without the longer rest after rate limits.
RETRY = "retry"


def rests(item: dict[str, Any] | None) -> bool:
    """Whether this item waits as long as the queue does after a rate limit."""
    return item is None or item["origin"] != RETRY


class _Queue:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.items: dict[str, dict[str, Any]] = {}
        #: The sends of each item without a settle row, each with the sources it names (organise runs only).
        self.open: dict[str, dict[str, list[str]]] = {}
        self.queued_at: dict[str, str] = {}
        self.sent_under: dict[str, set[str]] = {}
        sends: dict[str, dict[str, Any]] = {}
        for row in rows:
            kind, key = row.get("type"), str(row.get("id") or "")
            if kind == "item":
                self.queued_at.setdefault(key, str(row.get("at") or ""))
                asked = row["state"] == PENDING and row.get("origin") == RETRY
                pressed = row.get("at") if asked else self.items.get(key, {}).get("pressed")
                self.items[key] = {**row, "pressed": pressed}  # when the person last pressed 再試一次
                still_out = set(row.get("waiting") or [])
                self.open[key] = {s: ids for s, ids in self.open.get(key, {}).items() if s in still_out}
            elif kind == "send":
                sends[key] = row
                self.sent_under.setdefault(row["grant_id"], set()).add(row["item"])
                if row["item"] not in self.items:
                    continue
                self.open.setdefault(row["item"], {})[key] = list(row.get("source_ids") or [])
                item = self.items[row["item"]]
                before = item["before"] if item["state"] == SENT else item["state"]
                self.items[row["item"]] = {**item, "state": SENT, "before": before, "grant_id": row["grant_id"]}
            elif kind == "settle" and key in sends:
                sent = sends.pop(key)
                self.open.get(sent["item"], {}).pop(key, None)

    def waiting(self, item_id: str, guard: Any) -> list[str]:
        """The open sends of this item that other runs than `guard` made."""
        return [s for s in self.open.get(item_id, {}) if s not in guard.sends]

    def out(self) -> set[str]:
        """The sources of every organise request that left and whose item has not ended."""
        return {sid for item_id in self.open for sid in self.out_of(item_id)}

    def out_of(self, item_id: str) -> set[str]:
        return {sid for ids in self.open.get(item_id, {}).values() for sid in ids}

    def pending(self) -> list[dict[str, Any]]:
        return sorted(
            (i for i in self.items.values() if i["state"] == PENDING),
            key=lambda i: (rests(i), i["origin"] == "backfill"),
        )
