"""Which claim wordings a model read as saying the same (ADR-137).

The Owner-started support check of a region also asks about pairs of related claims, one row each way: does the
wording of B say claim A. Two wordings are the same only when a model said ENTAILED both ways. ClaimStore.read then
folds them into one claim; no claim row is rewritten. The person can say that two wordings are not the same. That
answer holds in both directions, wins over any model's, and the pair is not asked about again.

`claim_wordings.jsonl` beside the claim store keeps one row per answer and direction. It holds keys, not text.
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ValidationError

from sai.jsonl_store import append_jsonl_line, read_jsonl_safe
from sai.knowledge.claim_meaning import normalize_claim_text, related
from sai.knowledge.claim_models import SupportLabel, sha
from sai.runtime import support

if TYPE_CHECKING:
    from sai.knowledge.claims import Claim

FILE_NAME = "claim_wordings.jsonl"


class WordingRow(BaseModel):
    v: Literal[1] = 1
    workspace_id: str
    claim: str
    quote: str
    label: SupportLabel
    model: str
    at: str
    by: Literal["sai", "owner"] = "sai"


def _key(text: str) -> str:
    return sha(normalize_claim_text(text))[:16]


class Wordings:
    """The answers of one workspace, read once. The newest answer on a direction wins."""

    def __init__(self, path: Path, workspace_id: str) -> None:
        self.path, self.workspace_id = path, workspace_id
        self._labels: dict[tuple[str, str], str] = {}
        self._apart: set[tuple[str, str]] = set()
        for raw in read_jsonl_safe(path)[0]:
            try:
                row = WordingRow.model_validate(raw)
            except ValidationError:
                continue
            if row.workspace_id == workspace_id:
                self._take(row)

    def _take(self, row: WordingRow) -> None:
        if row.by == "owner":
            self._apart |= {(row.claim, row.quote), (row.quote, row.claim)}
        else:
            self._labels[(row.claim, row.quote)] = row.label

    def split(self, a: str, b: str) -> None:
        """The person's answer: these two wordings are not the same."""
        self.add(a, b, support.NEUTRAL, "", by="owner")

    def add(self, claim: str, quote: str, label: str, model: str, *, by: Literal["sai", "owner"] = "sai") -> None:
        row = WordingRow.model_validate(
            {
                "workspace_id": self.workspace_id,
                "claim": _key(claim),
                "quote": _key(quote),
                "label": label,
                "model": model,
                "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "by": by,
            }
        )
        append_jsonl_line(self.path, json.dumps(row.model_dump(mode="json")))
        self._take(row)

    def same(self, a: str, b: str) -> bool | None:
        """True or False once the two wordings are settled, None while an answer is missing."""
        return self._same(_key(a), _key(b))

    def _same(self, one: str, two: str) -> bool | None:
        labels = {self._labels.get((one, two)), self._labels.get((two, one))}
        if (one, two) in self._apart or labels - {None, support.ENTAILED}:
            return False
        return None if None in labels else True

    def settled(self, texts: Mapping[str, str]) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
        """For claims given as {id: text}: per claim, the claims a model read as the same, and those the person said
        are not. Walks the stored answers, not every pair of claims."""
        ids: dict[str, set[str]] = defaultdict(set)
        for claim_id, text in texts.items():
            ids[_key(text)].add(claim_id)

        def linked(pairs: Iterable[tuple[str, str]]) -> dict[str, set[str]]:
            out: dict[str, set[str]] = defaultdict(set)
            for one, two in pairs:
                for claim_id in ids.get(one, ()):
                    out[claim_id] |= ids.get(two, set())
            return out

        return linked(pair for pair in self._labels if self._same(*pair)), linked(self._apart)

    def to_ask(self, claims: Sequence[Claim], region_id: str) -> list[dict[str, Any]]:
        """The unanswered directions between related claims of this region, in support.model_check's shape. Two
        wordings with other numbers or another negation are two claims and are not asked about."""
        guards = [support.claim_guard(c.text) for c in claims]
        keys = [_key(c.text) for c in claims]
        rows = []
        for n, m, _near in related([c.text for c in claims]):
            a, b = claims[n], claims[m]
            if n > m or region_id not in {*a.region_ids, *b.region_ids}:
                continue
            if (a.fold_into or a.id) == (b.fold_into or b.id) or self._same(keys[n], keys[m]) is not None:
                continue
            if any(guards[n][part] != guards[m][part] for part in ("quantities", "negated")):
                continue
            for x, y, pair in ((a, b, (keys[n], keys[m])), (b, a, (keys[m], keys[n]))):
                if pair not in self._labels:
                    rows.append(
                        {
                            "id": sha("wording", *pair)[:16],
                            "claim_id": x.id,
                            "text": x.text,
                            "citations": [{"quote": y.text}],
                            "support": {"checks": []},
                            "wording": "|".join(sorted(pair)),
                        }
                    )
        return rows
