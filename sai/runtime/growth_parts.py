"""A source longer than one growth request, read to its end (ADR-141).

    segments ──► parts of understand/1 ──► one request per part ──► one merge request ──► concept candidates
                                                 │                        │
                                  answer in understand.jsonl       only which concepts are the same

- Every request goes through the guard of the standing grant. One that is lost, refused or stopped ends the run, and
  the run writes no candidate. The next run sends only what has no stored answer.
- A part whose answer cannot be used is asked again only when the person presses 再試一次, once for each press. What the
  other parts gave is written, and the growth event says `partial`.
- Only a concept whose quote stands in the source becomes a candidate, always through CognitivePlane.
- The growth event of a source read to its end holds `reading`. A long source without it was read by the old rule, which
  stopped after the first 12,000 characters.
"""

from __future__ import annotations

import time
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from sai.cognition.candidates import CandidateError
from sai.cognition.capabilities import CapabilityDenied, CognitivePlane, CognitiveProvenance, ProvenanceOrigin
from sai.cognition.grounding import MAX_QUOTE_CHARS, quote_in_segment
from sai.cognition.growth_engine import EXTRACTION_MAX_OUTPUT_TOKENS, MAX_INPUT_CHARS, GrowthOutcome, _aliases
from sai.knowledge.auto_growth_guard import ANSWERED_BADLY, Stopped
from sai.knowledge.auto_growth_queue import DONE, FAILED, PENDING, SKIPPED, UNCERTAIN
from sai.knowledge.concept_key import concept_key
from sai.knowledge.independence import source_independence_key
from sai.models.provider_chain import walk
from sai.models.schema import Capability, ModelRequest
from sai.runtime import understand
from sai.runtime.fence import fence
from sai.vocabulary import REJECTED_STATUS

MAX_SOURCE_CONCEPTS = 40
READING_VERSION = 1
QUOTES_VERSION = 1
START_ONLY = "start_only"
#: The most characters one concept takes in the merge request: id, name, definition and the marks between them.
_ITEM_CHARS = 27 + 120 + 400

Held = dict[tuple[str, str], dict[str, Any]]


class NoAnswer(RuntimeError):
    """A request brought no answer. Nothing more is sent in this run."""


@dataclass
class Reading:
    """What the parts of one source gave. `concepts` are those with a quote found in the source, in reading order."""

    parts: int
    read: int
    concepts: list[dict[str, Any]]
    merged: bool
    quotes_discarded: int

    @property
    def whole(self) -> bool:
        return self.read == self.parts


def is_long(text: str) -> bool:
    return len(text.strip()) > MAX_INPUT_CHARS


def run_id_of(source_id: str) -> str:
    return source_id.removeprefix("source.ingest.")


def answers_of(library: Any, source_id: str, rows: list[dict[str, Any]]) -> Held:
    """The latest stored answer to each question about this text, whichever model gave it and whichever source with the
    text was asked about: a copy is not paid for again, also when that request had another title. A good one is not
    hidden by a later bad one."""
    content_hash = library.content_hash(source_id)
    out: Held = {}
    for row in rows:
        if (
            row.get("type") != "answer"
            or row.get("content_hash") != content_hash
            or row.get("pipeline") != understand.PIPELINE_VERSION
        ):
            continue
        key = (str(row.get("phase")), str(row.get("hash")))
        if not row.get("bad") or key not in out or out[key].get("bad"):
            out[key] = row
    return out


def _phase(part: dict[str, Any]) -> tuple[str, str]:
    return f"map:{part['index']}", str(part["hash"])


def _good(held: Held, part: dict[str, Any]) -> bool:
    row = held.get(_phase(part))
    return row is not None and not row.get("bad")


def _closed(row: dict[str, Any] | None, pressed: str | None) -> bool:
    """Whether this question is not asked again: it has a usable answer, or an unusable one that came after the last
    press of 再試一次. The row names that press, so a clock that went back changes nothing."""
    return row is not None and (not row.get("bad") or row.get("pressed") == pressed)


def sizes(held: Held, item: dict[str, Any], segments: list[Any], text: str) -> list[int]:
    """Text and answer allowance of every request that growing this source can still send, one number each."""
    if not text:
        return []
    if not is_long(text):
        return [min(len(text), MAX_INPUT_CHARS) + EXTRACTION_MAX_OUTPUT_TOKENS]
    parts = understand.windows(segments)
    ask = [part for part in parts if not _closed(held.get(_phase(part)), item.get("pressed"))]
    heading = max((len(str(understand._field(seg, "heading") or "")) for seg in segments), default=0)
    merge = len(parts) * understand.MAX_CONCEPTS * (_ITEM_CHARS + heading)
    return [
        *(len(part["text"]) + understand.MAX_OUTPUT_TOKENS for part in ask),
        merge + understand.CONSOLIDATE_OUTPUT_TOKENS,
    ]


def read(
    library: Any, guard: Any, source_id: str, segments: list[Any], *, models: list[str], pressed: str | None = None
) -> Reading:
    """Ask about every part that has no stored answer, then once which concepts are the same. Raises Stopped or
    NoAnswer at the first request without an answer. `pressed`: when the person last pressed 再試一次. An answer from
    before that press that could not be used is asked for again."""
    provider = guard.grant["provider"]
    head, parts = library.head(source_id) or {}, understand.windows(segments)
    held = answers_of(library, source_id, understand._rows(library))
    off = any(understand.thinking_off(provider, model, guard) for model in models)

    def ask(phase: str, digest: str, system: str, prompt: str, budget: int) -> str | None:
        row = held.get((phase, digest))
        if row is not None and _closed(row, pressed):
            return None if row.get("bad") else str(row["text"])
        request = ModelRequest(
            prompt=prompt,
            system=system,
            capability=Capability.KNOWLEDGE_EXTRACTION.value,
            temperature=0,
            max_tokens=budget,
            metadata={"extra_body": {"enable_thinking": False}} if off else {},
        )
        start = time.perf_counter()
        response, _attempts, _stop = walk(
            guard, request, provider=provider, models=models, task_type="knowledge_extraction"
        )
        code = getattr(response, "error_code", None)
        failed = getattr(response, "status", "ok") != "ok" or getattr(response, "error", None)
        if response is None or failed and code not in ANSWERED_BADLY:
            raise NoAnswer(str(code or "no_answer"))
        key = {
            "workspace_id": library.workspace_id,
            "source_id": source_id,
            "content_hash": head.get("content_hash"),
            "pipeline": understand.PIPELINE_VERSION,
            "provider": provider,
            "model": getattr(response, "model", None),
        }
        ms = round((time.perf_counter() - start) * 1000, 1)
        row = {**understand.answer_row(key, phase, digest, response, ms, off), "pressed": pressed}
        understand._append(library, row)
        guard.finish()  # settled as soon as it is stored: a stop from here on leaves nothing in doubt
        return None if row.get("bad") else str(row["text"])

    by_id = {str(understand._field(seg, "id")): seg for seg in segments}
    done, dropped = 0, 0
    groups: dict[str, dict[str, Any]] = {}
    for part in parts:
        phase, digest = _phase(part)
        prompt = understand.map_prompt(part, len(parts), head.get("title") or source_id)
        text = ask(phase, digest, understand.MAP_SYSTEM, prompt, understand.MAX_OUTPUT_TOKENS)
        parsed = understand.parse_window(text, part, by_id) if text is not None else None
        if parsed is None:
            continue
        done += 1
        for concept in parsed["concepts"]:
            cite = concept["citations"][0]
            if not quote_in_segment(segments, str(cite["quote"] or "")[:MAX_QUOTE_CHARS], cite["segment_id"]):
                dropped += 1
            elif name := concept_key(concept["name"]):
                if name in groups:
                    understand._absorb(groups[name], concept)
                else:
                    groups[name] = concept
    concepts, merged = list(groups.values()), True
    if len(concepts) > 1:
        rows = understand.item_rows(concepts, [])
        text = ask(
            "consolidate",
            understand._digest(understand.ITEMS_HEAD + rows),
            understand.CONSOLIDATE_SYSTEM,
            understand.ITEMS_HEAD + fence("ITEMS", rows),
            understand.CONSOLIDATE_OUTPUT_TOKENS,
        )
        merged = text is not None
        if text is not None:
            concepts = understand.apply_consolidation(text, concepts, [])[0]
    return Reading(len(parts), done, concepts, merged, dropped)


def in_order(concepts: list[dict[str, Any]], parts: int) -> list[dict[str, Any]]:
    """Most quotes first. Among equals each part gives one concept in turn. The first and the last part come first and
    the others in bit-reversed order, so the turn that the bound cuts short is spread over the whole source."""
    width, turns, rank = parts.bit_length(), Counter[tuple[int, int]](), {}
    for concept in concepts:
        quotes, part = len(concept["citations"]), int(concept["id"][1:].split(".")[0])
        spread = 0 if part in (0, parts - 1) else int(f"{part:0{width}b}"[::-1], 2)
        rank[concept["id"]] = (-quotes, turns[quotes, part], spread, part)
        turns[quotes, part] += 1
    return sorted(concepts, key=lambda concept: rank[concept["id"]])


def places_taken(events: Iterable[Any], run_id: str) -> set[str]:
    """The concepts that took one of the MAX_SOURCE_CONCEPTS places of this run. One that the document had given before
    is in the event of the run too (`met`), and takes none."""
    return {
        cid
        for event in events
        if event.run_id == run_id
        for cid in {*event.candidate_ids} - {*(event.metadata or {}).get("met", ())}
    }


def propose(
    plane: CognitivePlane,
    reading: Reading,
    *,
    rows: list[Any],
    refs_of: Callable[[Any], list[str]],
    known: set[str],
    given: set[str],
    source_ref: str,
    run_id: str,
    title: str | None,
) -> GrowthOutcome:
    """Write the concepts of one reading as candidates and record its growth event.

    `rows` are the concept candidates stored now, newest first, and `known` the keys of activated Knowledge concepts.
    `given` holds the ids that took a place in this run before (`places_taken`). A concept this document already gave
    stays as it is, one the person rejected does not come back, and a concept that another source gave gets this source
    too. One source, which is one version of a document, gives at most MAX_SOURCE_CONCEPTS, in the order of `in_order`.
    """
    outcome = GrowthOutcome(ran=True, quotes_discarded=reading.quotes_discarded)

    def keys(row: Any) -> set[str]:
        before = [str(edit["before"].get("canonical_name") or "") for edit in row.metadata.get("revisions") or []]
        return {concept_key(name) for name in [row.title, *((row.payload or {}).get("aliases") or []), *before]} - {""}

    refused = {key for row in rows if row.status == REJECTED_STATUS for key in keys(row)}
    mine = [row for row in rows if row.run_id == run_id or source_ref in refs_of(row)]
    live = [row for row in [*rows, *mine] if row.status != REJECTED_STATUS and not row.metadata.get("merged_into")]
    by_key = {key: row for row in live for key in keys(row)}  # a row of this document wins, then the oldest
    of_document = {row.id for row in mine}
    room, over = MAX_SOURCE_CONCEPTS - sum(row.run_id == run_id or row.id in given for row in rows), 0
    met: list[str] = []
    for concept in in_order(reading.concepts, reading.parts):
        names = [concept["name"], *(str(m["name"]) for m in concept["merged"] if m.get("name"))]
        wanted = [key for key in map(concept_key, names) if key]
        if refused.intersection(wanted):
            outcome.rejected.append({"kind": "concept", "name": names[0], "reason": "the person rejected this concept"})
            continue
        found = next((by_key[key] for key in wanted if key in by_key), None)
        own = found is not None and found.id in of_document
        if found is not None and own and found.run_id != run_id:
            plane.met(found)
            met.append(found.id)
            continue
        if found is None and known.intersection(wanted):
            continue
        if not own:
            if room <= 0:
                over += 1
                continue
            room -= 1
        name = found.title if found is not None else names[0]
        cites, before = concept["citations"], plane.delta
        try:
            stored = plane.propose_concept(
                canonical_name=name,
                description=concept["definition"] or None,
                aliases=_aliases(names, name),
                quotes={
                    "v": QUOTES_VERSION,
                    "items": [{key: cite[key] for key in ("segment_id", "page", "quote")} for cite in cites],
                },
                provenance=CognitiveProvenance(
                    origin=ProvenanceOrigin.SOURCE_GROUNDED,
                    run_id=run_id,
                    source_refs=[source_ref],
                    support=f"{cites[0]['segment_id']}: {cites[0]['quote'][:300]}",
                    segment_id=cites[0]["segment_id"],
                ),
            )
        except (CandidateError, CapabilityDenied) as exc:
            outcome.rejected.append({"kind": "concept", "name": name, "reason": str(exc)})
            continue
        if plane.delta != before:
            outcome.created.append(stored)
    if over:
        reason = f"{over} more than the bound of {MAX_SOURCE_CONCEPTS} per source"
        outcome.rejected.append({"kind": "concepts", "reason": reason})
    plane.event_metadata.update(
        reading={"v": READING_VERSION, "parts": reading.parts, "read": reading.read, "merged": reading.merged},
        quotes_discarded=reading.quotes_discarded,
        over_bound=over,
        met=met,
        **({} if reading.whole else {"partial": True, "error": "unusable_answer"}),
    )
    outcome.delta = plane.delta
    outcome.known_ids = {c.id for c in outcome.created} - plane.added_ids
    outcome.event = plane.record_growth(summary=f"from activated source {title or run_id}")
    return outcome


class Grown:
    """Which sources growth has read, from the stored growth events and the queue as they are now."""

    def __init__(self, auto: Any) -> None:
        events = auto.core.growth.growth.list(owner=auto.core.growth.ref, limit=100_000)
        self._auto, self._items = auto, auto.queue().items
        done = [e for e in events if e.run_id and not e.metadata.get("partial")]
        self._any = {str(e.run_id) for e in done}
        self.reading = {str(e.run_id): e.metadata["reading"] for e in done if e.metadata.get("reading")}
        self._content: dict[str, str] = auto.library._lineage_index()["content"]
        self._copies: dict[str, list[str]] = {}
        for sid in auto.library._active_ids() & self._content.keys():
            self._copies.setdefault(self._content[sid], []).append(sid)

    def long(self, source_id: str) -> bool:
        """Read once per source: the text of a source never changes."""
        memo: dict[str, bool] = self._auto.long
        if source_id not in memo:
            text = self._auto._text(self._auto.library.segments(source_id))
            if not text:
                return False
            memo[source_id] = is_long(text)
        return memo[source_id]

    def of(self, source_id: str) -> tuple[bool, bool]:
        """(whether nothing is left to read, whether only the first 12,000 characters were read). A source in use with
        the same content was read for this one too: its concepts name the document that both belong to."""
        same = self._copies.get(self._content.get(source_id, ""), ())
        if any(self._own(one)[0] for one in same if one != source_id):
            return True, False
        return self._own(source_id)

    def _own(self, source_id: str) -> tuple[bool, bool]:
        run = run_id_of(source_id)
        if run in self.reading:
            return True, False
        item = self._items.get(f"growth:{source_id}")
        if (run in self._any or item is not None and item["state"] == DONE) and self.long(source_id):
            return False, True
        return run in self._any, False


def view(auto: Any, source_id: str, grown: Grown, step: dict[str, Any]) -> dict[str, Any]:
    """The growth step of the source page. For a source read in parts it says how many were read, of how many."""
    mark = grown.reading.get(run_id_of(source_id))
    if mark:
        return {**step, "parts": {"read": mark["read"], "total": mark["parts"]}}
    if not grown.long(source_id):
        return step
    if grown.of(source_id)[1] and (step["state"] in (None, DONE) or step["reason"] == "before_switch"):
        return {**step, "state": DONE, "reason": START_ONLY}
    parts = understand.windows(auto.library.segments(source_id))
    held = answers_of(auto.library, source_id, understand._rows(auto.library))
    count = sum(_good(held, part) for part in parts)
    return {**step, "parts": {"read": count, "total": len(parts)}} if count else step


def grow(auto: Any, item: dict[str, Any], guard: Any, segments: list[Any], models: list[str]) -> tuple[str, str | None]:
    """One run of the queue over a long source. Returns the state of the item and why."""
    source_id, library = item["source_id"], auto.library
    if Grown(auto).of(source_id)[0]:
        return DONE, None
    try:
        reading = read(library, guard, source_id, segments, models=models, pressed=item.get("pressed"))
    except (Stopped, NoAnswer) as exc:
        if guard.lost:
            return UNCERTAIN, guard.lost
        return PENDING, guard.stopped or guard.refused or str(exc)
    if not reading.parts:
        return SKIPPED, "no_text"
    gone = auto._source_check()(source_id)
    if gone:  # taken away after the last request left: its answers are kept out of Knowledge
        return SKIPPED, gone
    if reading.read:
        source = library._find_source(source_id)
        auto.core.growth.from_read_source(
            reading,
            run_id=run_id_of(source_id),
            source_ref=source_independence_key(getattr(source, "metadata", None) or {}, source_id),
            title=getattr(source, "title", None),
        )
    return (DONE, None) if reading.whole else (FAILED, "unusable_answer")
