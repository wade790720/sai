"""Which claim wordings a model read as saying the same (ADR-137).

The Owner-started support check of a region first shows a model the region's claims together and lets it name the ones
that may say the same (`to_name`, `name_same`): two wordings of one thought often share no word. Naming merges nothing.
It then asks about each named pair, and about pairs of related claims, one row each way: does the wording of B say
claim A. Two wordings are the same only when a model said ENTAILED both ways. ClaimStore.read then
folds them into one claim; no claim row is rewritten. The person can say that two wordings are not the same. That
answer holds in both directions, wins over any model's, and the pair is not asked about again.

`claim_wordings.jsonl` beside the claim store keeps one row per answer and direction, and one row (kind "named") per
answer that named claims, so the same claims are not shown together twice. A row of kind "written" says which sources
the call that wrote some wordings read (ADR-157). The file holds keys, not text.
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from datetime import datetime, timezone
from functools import cached_property
from itertools import combinations
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ValidationError

from sai.jsonl_store import append_jsonl_line, read_jsonl_safe
from sai.knowledge.claim_meaning import fold_order, normalize_claim_text, related
from sai.knowledge.claim_models import SupportLabel, sha
from sai.model_json import first_object
from sai.models.provider_chain import NOT_JSON, used_up, walk
from sai.models.schema import Capability, ModelRequest
from sai.runtime import support
from sai.runtime.fence import FENCE_RULE, fence

if TYPE_CHECKING:
    from sai.knowledge.claims import Claim

FILE_NAME = "claim_wordings.jsonl"
#: The most claims one call names from. A longer region is shown in halves, every half with every other.
NAME_AT_ONCE = 120
#: The most pairs of one answer that are all asked about. The preview counts one row per claim shown, so 60 pairs asked
#: both ways are all the rows a full list of 120 gets. An answer that names more is asked about one claim at a time
#: (`_by_heads`): 12 wordings of one thought are 66 pairs, and 11 of them settle it. An answer that needs more than 60
#: pairs that way too is refused.
NAMED_AT_MOST = NAME_AT_ONCE // 2
TOO_MANY = "named_too_many"
NAME_SYSTEM = (
    "You get numbered claims. Put together the claims that may say the same thing in other words, also when they share "
    "no word. Each group is checked again later, so name a group when you are not sure. Leave out claims that only "
    "share a topic, or that give another number, condition or advice. Reply with JSON only, exactly this shape: "
    '{"groups": [[1, 2]]}. Use only the numbers given. With no such claims the list is empty. Write nothing else. '
    + FENCE_RULE
)


class WordingRow(BaseModel):
    v: Literal[1] = 1
    workspace_id: str
    claim: str
    quote: str
    label: SupportLabel
    model: str
    at: str
    by: Literal["sai", "owner"] = "sai"


class NamedRow(BaseModel):
    """One answer to `name_same`: the claims the model saw together, and the groups it named."""

    v: Literal[1] = 1
    kind: Literal["named"] = "named"
    workspace_id: str
    claims: list[str]
    groups: list[list[str]]
    model: str
    at: str


class WrittenRow(BaseModel):
    """The wordings that one reading of these sources wrote."""

    v: Literal[1] = 1
    kind: Literal["written"] = "written"
    workspace_id: str
    claims: list[str]
    sources: list[str]
    at: str


def name_prompt(texts: Sequence[str]) -> str:
    return "CLAIMS:\n" + fence("CLAIMS", "\n".join(f"{n}. {' '.join(t.split())}" for n, t in enumerate(texts, 1)))


def name_same(
    router: Any,
    texts: Sequence[str],
    *,
    provider: str,
    models: list[str],
    purpose: str,
    metadata: dict[str, Any] | None,
    before: Callable[[str | None], str | None],
) -> tuple[list[list[int]], dict[str, Any]]:
    """One call, sent as support.model_check sends its own: the groups of `texts` (by index) that may say the same, and
    the call record with an `error` when no usable answer came."""
    request = ModelRequest(
        prompt=name_prompt(texts),
        system=NAME_SYSTEM,
        capability=Capability.FAST.value,
        temperature=0,
        max_tokens=support.MODEL_OUTPUT_TOKENS,
        metadata={"purpose": purpose, **(metadata or {})},
    )
    try:
        response, attempts, stop = walk(
            router, request, provider=provider, models=models, task_type=purpose, before=before
        )
    except Exception as exc:
        return [], {"error": type(exc).__name__}
    record: dict[str, Any] = {"attempts": attempts, "answered_model": getattr(response, "model", None)}
    if stop:
        return [], {**record, "error": stop}
    if response.status != "ok" or getattr(response, "error", None) or response.provider != provider:
        code = getattr(response, "error_code", None) or "provider_error"
        return [], {**record, "error": "model_chain_used_up" if used_up(response, attempts) else code}
    groups = (first_object(response.text or "") or {}).get("groups")
    known = range(1, len(texts) + 1)
    if not isinstance(groups, list) or not all(
        isinstance(g, list) and all(type(n) is int and n in known for n in g) for g in groups
    ):
        return [], {**record, "error": NOT_JSON}
    named = [sorted({n - 1 for n in g}) for g in groups]
    if _too_many(named) and len({(g[0], n) for g in named for n in g[1:]}) > NAMED_AT_MOST:
        return [], {**record, "error": TOO_MANY}
    return [g for g in named if len(g) > 1], record


def _too_many(groups: Iterable[Sequence[Any]]) -> bool:
    """Whether these groups name too many pairs to ask about each."""
    return len({frozenset(pair) for g in groups for pair in combinations(g, 2)}) > NAMED_AT_MOST


def _wording(one: str, two: str) -> str:
    return "|".join(sorted((one, two)))


def _key(text: str) -> str:
    return sha(normalize_claim_text(text))[:16]


def to_compare(claims: Sequence[Claim], region_id: str) -> dict[str, str]:
    """The claims of this region as {key: text}. A claim that repeats another is left out: the one it is folded into
    stands for it."""
    return {_key(c.text): c.text for c in claims if region_id in c.region_ids and not c.fold_into}


class Wordings:
    """The answers of one workspace, read once. The newest answer on a direction wins."""

    def __init__(self, path: Path, workspace_id: str) -> None:
        self.path, self.workspace_id = path, workspace_id
        self._labels: dict[tuple[str, str], str] = {}
        self._apart: set[tuple[str, str]] = set()
        self._named_raw: list[dict[str, Any]] = []
        self._written_raw: list[dict[str, Any]] = []
        for raw in read_jsonl_safe(path)[0]:
            if raw.get("kind") == "written":
                self._written_raw.append(raw)
                continue
            if raw.get("kind") == "named":
                self._named_raw.append(raw)
                continue
            try:
                row = WordingRow.model_validate(raw)
            except ValidationError:
                continue
            if row.workspace_id == workspace_id:
                self._take(row)

    def _named(self) -> Iterator[NamedRow]:
        """Checked only when a check is planned or runs: every read of the claims loads this file."""
        for raw in self._named_raw:
            try:
                row = NamedRow.model_validate(raw)
            except ValidationError:
                continue
            if row.workspace_id == self.workspace_id:
                yield row

    @cached_property
    def _written(self) -> dict[str, list[frozenset[str]]]:
        """{wording: the sources read by each call that wrote it}. Read only when a claim lost a source."""
        out: dict[str, list[frozenset[str]]] = defaultdict(list)
        for raw in self._written_raw:
            try:
                row = WrittenRow.model_validate(raw)
            except ValidationError:
                continue
            for key in row.claims if row.workspace_id == self.workspace_id and row.sources else ():
                out[key].append(frozenset(row.sources))
        return out

    def read_by_calls(self) -> set[str]:
        return {sid for calls in self._written.values() for call in calls for sid in call}

    def written_without(self, text: str, gone: Collection[str]) -> bool:
        """Whether a call that read none of the sources `gone` wrote this wording."""
        return any(call.isdisjoint(gone) for call in self._written.get(_key(text), ()))

    def wrote(self, texts: Iterable[str], sources: Iterable[str]) -> None:
        """Keeps that one reading of `sources` wrote these wordings."""
        row = WrittenRow(
            workspace_id=self.workspace_id,
            claims=sorted({_key(text) for text in texts}),
            sources=sorted(sources),
            at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        )
        append_jsonl_line(self.path, json.dumps(row.model_dump(mode="json")))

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

    def add_named(self, texts: Sequence[str], groups: Iterable[Iterable[int]], model: str) -> set[str]:
        """Keeps one answer of `name_same`. Returns the named pairs, as the `wording` of their rows in `to_ask`."""
        keys = [_key(text) for text in texts]
        row = NamedRow(
            workspace_id=self.workspace_id,
            claims=keys,
            groups=[[keys[n] for n in group] for group in groups],
            model=model,
            at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        )
        append_jsonl_line(self.path, json.dumps(row.model_dump(mode="json")))
        self._named_raw.append(row.model_dump(mode="json"))
        return {_wording(*pair) for group in row.groups for pair in combinations(group, 2)}

    def big_groups_of(self, rows: Iterable[dict[str, Any]]) -> set[str]:
        """The pairs of the groups `_by_heads` walks, between the claims these rows of `to_ask` show already."""
        shown = {key for r in rows for key in str(r.get("wording", "")).split("|")}
        groups = [g for row in self._named() if _too_many(row.groups) for g in row.groups]
        return {_wording(*pair) for g in groups for pair in combinations(shown.intersection(g), 2)}

    def to_name(self, claims: Sequence[Claim], region_id: str) -> list[dict[str, str]]:
        """The lists of claims of this region that a model has not seen together yet, each {key: text} for one call."""
        texts = to_compare(claims, region_id)
        seen: dict[str, set[str]] = {key: {key} for key in texts}
        for row in self._named():
            for key in row.claims:
                if key in seen:
                    seen[key].update(row.claims)
        keys, half = list(texts), NAME_AT_ONCE // 2
        halves = [keys[i : i + half] for i in range(0, len(keys), half)]
        lists = [keys] if len(halves) < 3 else [[*one, *two] for one, two in combinations(halves, 2)]
        return [{key: texts[key] for key in own} for own in lists if any(not seen[key].issuperset(own) for key in own)]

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

    def to_ask(
        self,
        claims: Sequence[Claim],
        region_id: str,
        among: Collection[str] | None = None,
        named: Collection[str] = (),
    ) -> list[dict[str, Any]]:
        """The unanswered directions between a claim of this region and one of any region that a model named together
        or that share enough words, in support.model_check's shape. Of the second kind, two wordings with other numbers
        or another negation are two claims and are not asked about. The second directions come after all first ones: when a model
        said no to the first, the pair is settled and the second is not asked. `among` are the `wording`s of rows that
        were asked for before: only those pairs are looked at, because two texts stay as close as they were, and what
        a model's answer gives to ask of the pairs `named`."""
        keys = [_key(c.text) for c in claims]
        at: dict[str, list[int]] = defaultdict(list)
        for n, key in enumerate(keys):
            at[key].append(n)
        chosen = self._named_pairs(claims, keys, at) if among is None or named else set[str]()
        if among is not None:
            chosen = {*among, *chosen.intersection(named)}
        split = (pair.split("|") for pair in chosen)
        pairs = {(min(n, m), max(n, m)) for one, two in split for n in at.get(one, ()) for m in at.get(two, ())}
        if among is None:
            guards = [support.claim_guard(c.text) for c in claims]
            for n, m, _near in related([c.text for c in claims]):
                if n < m and all(guards[n][part] == guards[m][part] for part in ("quantities", "negated")):
                    pairs.add((n, m))
        first: dict[str, dict[str, Any]] = {}
        second: dict[str, dict[str, Any]] = {}
        for n, m in sorted(pairs):
            a, b = claims[n], claims[m]
            if region_id not in {*a.region_ids, *b.region_ids}:
                continue
            if (a.fold_into or a.id) == (b.fold_into or b.id) or self._same(keys[n], keys[m]) is not None:
                continue
            for rows, x, y, pair in ((first, a, b, (keys[n], keys[m])), (second, b, a, (keys[m], keys[n]))):
                row_id = sha("wording", *pair)[:16]
                if pair not in self._labels and row_id not in first and row_id not in second:
                    rows[row_id] = {
                        "id": row_id,
                        "claim_id": x.id,
                        "text": x.text,
                        "citations": [{"quote": y.text}],
                        "support": {"checks": []},
                        "wording": _wording(*pair),
                    }
        return [*first.values(), *second.values()]

    def _named_pairs(self, claims: Sequence[Claim], keys: Sequence[str], at: Mapping[str, Sequence[int]]) -> set[str]:
        """The `wording`s to ask of what models named together: every pair, or `_by_heads` when that is too many."""
        out = set[str]()
        for row in self._named():
            if not _too_many(row.groups):
                out |= {_wording(*pair) for group in row.groups for pair in combinations(group, 2)}
                continue
            for group in row.groups:
                standing = (claims[n] for key in group for n in at.get(key, ()) if not claims[n].fold_into)
                order = dict.fromkeys(_key(c.text) for c in sorted(standing, key=fold_order))
                out |= self._by_heads([*order])
        return out

    def _by_heads(self, keys: Sequence[str]) -> set[str]:
        """Of a group in fold_order: each claim with the first one before it that it is not known to differ from. That is
        the claim it would be folded into, so no other pair is needed until the answer is no."""
        out = set[str]()
        for n, key in enumerate(keys):
            head = next((head for head in keys[:n] if self._same(head, key) is not False), None)
            if head is not None:
                out.add(_wording(head, key))
        return out
