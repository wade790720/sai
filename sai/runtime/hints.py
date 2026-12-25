"""SAI-701. At most two passages of the person's own Library that can help with what they just described.

The screen asks for a run's hints after it shows the answer, so the answer never waits for them.
They are found by meaning, so they need the retrieval grant of ADR-108 and Sai's server on this computer. Else there is
none and nothing is sent. A server on another host gets no question for hints, because its consent text does not name
them. No chat model writes any of it.
A hint is not evidence: it never enters knowledge_basis, citations or growth.
"""

from __future__ import annotations

import json
import logging
import re
import threading
from collections import Counter
from collections.abc import Iterator
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from sai.cognition.candidates import CandidateKind
from sai.connectors.web.script_data import HEADING, QUIZ, page_heading
from sai.errors import PersistenceError
from sai.jsonl_store import append_jsonl_line, read_jsonl_safe
from sai.models.base import LOOPBACK
from sai.models.call_log import call_scope
from sai.models.secrets import scrub_secrets
from sai.paths import get_sai_root
from sai.runtime.knowledge_retriever import question_tokens, unasked_layout
from sai.runtime.lexical_bridge import EN_STOPWORDS
from sai.runtime.local_dates import local_date
from sai.vocabulary import REJECTED_STATUS

_log = logging.getLogger(__name__)

VERSION = 1
MAX_HINTS = 2
#: Measured on the tuning half of a set of 46 situations over 78 real sources, and on 16 more messages that need no hint
#: (2026-12-24, Qwen3-Embedding-0.6B and Qwen3-Reranker-0.6B). 30 sections found more than 20 (2026-12-23). The section floor
#: and the sentence floor gave the wanted source for 7 of 15 and no hint on the 24 that need none; a section floor
#: of 0.9 gave 8 of 15 and 2 of 24, and one of 0.5 gave 10 of 15 and 4 of 24. Measure again before another reranker.
SECTIONS = 30
SECTION_MIN = 0.95
#: A good section can hold a sentence about nothing.
QUOTE_MIN = 0.7
WINDOW_CHARS = 500
WINDOW_MAX = 900
QUOTE_CHARS = (12, 140)
#: The least shared wording to name, in characters, and the most, in words.
SHARED_CHARS = 4
SHARED_WORDS = 8
#: A segment and the sentence to quote from it.
Quoted = tuple[Any, str]
#: Answers whose hints nobody asked for yet. A client that never asks must not fill the memory.
MAX_WAITING = 50

_NEAR = (
    "Instruct: Given a situation a person describes, retrieve notes whose advice, method or idea would help them\n"
    "Query: {}"
)
_HELPS = "哪一段筆記的做法或觀念，能幫到這個人？他說：{}"
_SENTENCE = re.compile(r"[^\n。！？!?]+[。！？!?]*[」』）)]?")
_LIST_MARK = re.compile(r"^(?:[\s>#*+•-]+|\d+[.)、]\s*|\[[ xX]\]\s*)+")
_CLAUSE_END = re.compile(r"[^\w\s'’-]+|\n")
#: Wording that is no reason: a digit, a number word, a Chinese clause cut out of 「兩, 三個月」 or 「1,200 萬元」, and one
#: word alone in a language with spaces ("should").
_NO_REASON = re.compile(
    r"\d|\b(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve"
    r"|(?:thir|four|fif|six|seven|eigh|nine)teen|(?:twen|thir|for|fif|six|seven|eigh|nine)ty"
    r"|hundreds?|thousands?|millions?|billions?|dozens?|half)\b"
    r"|^[二兩两三四五六七八九十百千萬万億亿幾几]|[一二兩两三四五六七八九十百千萬万億亿幾几]$|^[^\s\u3040-\u9fff]+$",
    re.IGNORECASE,
)
#: Sai's name, but not in Sai's, sai.yaml, 「Sai 的…」 or 「Sai 怎麼…」, where it is what the sentence is about.
_NAME = r"(?<![A-Za-z0-9_'’/.@-])@?sai(?![A-Za-z0-9_'’/-]|\.\w|\s*(?:的|如何|怎麼(?!辦)))"
_MARK = r"[^\w\s'’\"“”「」『』《》<>()（）\[\]`/@-]|\n"
#: The name as a form of address: it opens a clause, alone or after one short word (hi, 謝謝; not how or does), or it
#: closes one.
_HELLO = rf"(?!(?:{'|'.join(sorted(EN_STOPWORDS))})\s)[A-Za-z]{{1,5}}\s|[\u3040-\u9fff]{{1,2}}\s?"
_ADDRESS = re.compile(
    rf"(?:^|(?<={_MARK}))(\s{{0,4}}(?:{_HELLO})?){_NAME}[\s,，、]{{0,4}}"
    rf"|[\s,，、]{{0,4}}{_NAME}(?=\s*(?:$|{_MARK}))",
    re.IGNORECASE,
)
_NOT_PROSE = re.compile(r"!\[|\]\(|https?://|[|<>{}=]")


def _plain(text: str) -> str:
    """The words without the marks of bold and code."""
    return re.sub(r"\*\*|`", "", text)


def _sentences(text: str) -> Iterator[str]:
    """The sentences that can be quoted. One with a key in it would be stored redacted, so not word for word."""
    low, high = QUOTE_CHARS
    for found in _SENTENCE.finditer(_plain(text)):
        said = _LIST_MARK.sub("", found.group()).strip()
        if low <= len(said) <= high and not _NOT_PROSE.search(said) and scrub_secrets(said) == said:
            yield said


def _around(section: list[Any], at: int) -> list[Any]:
    """The segments beside `at` in its section, enough to read what it is about."""
    first = last = at
    size = len(section[at].text)
    while size < WINDOW_CHARS and (first > 0 or last < len(section) - 1):
        if last < len(section) - 1:
            last += 1
            size += len(section[last].text)
        if size < WINDOW_CHARS and first > 0:
            first -= 1
            size += len(section[first].text)
    return section[first : last + 1]


def _clauses(text: str) -> list[list[str]]:
    """The words of each clause. Chinese has no spaces between words, so a Chinese clause is one word here."""
    return [words for part in _CLAUSE_END.split(text) if (words := part.split())]


def _by_clause(text: str) -> str:
    """One clause a line, each word between spaces, so `" word "` is in it only as a whole word."""
    return "\n".join(f" {' '.join(words)} " for words in _clauses(text)).casefold()


def _shared(question: str, passage: str) -> str:
    """The longest wording that the person and the passage both use, in whole words or whole Chinese clauses. Never one
    with a number: 5.5 小時, 5 到 6 小時 and .5 小時 all hold "5 小時" or "6 小時", which the person did not say."""
    asked = _by_clause(question)
    runs = (
        " ".join(words[a:b])
        for words in _clauses(passage)
        for a in range(len(words))
        for b in range(a + 1, min(a + SHARED_WORDS, len(words)) + 1)
    )
    both = (
        r
        for r in runs
        if len(r) >= SHARED_CHARS and not _NO_REASON.search(r) and f" {r} ".casefold() in asked and question_tokens(r)
    )
    return max(both, key=len, default="")


def _sections(core: Any) -> dict[tuple[str, str], list[Any]]:
    """The segments of each section that is in the Library now, by (source, heading). A quiz is no advice."""
    found: dict[tuple[str, str], list[Any]] = {}
    for c in core.assembler.knowledge_retriever.candidates(core.workspace_id):
        if c.type == "SOURCE" and not (c.title.startswith(HEADING) and QUIZ in c.title):
            found.setdefault((c.source_id, c.title), []).append(c)
    return found


def _titles(core: Any) -> dict[str, str]:
    """The latest version of each source that is not withdrawn."""
    return {str(row["id"]): str(row["title"]) for row in core.library.list_sources()}


def _left(section: list[Any], alone: bool, wrong: set[tuple[str, str]], quotes: set[str]) -> list[Any]:
    """The segments of a section that may still be shown. A refused segment takes its whole section with it. In a source
    that is one section (`alone`) it takes only itself, or one click would hide the source."""
    left = [
        c
        for c in section
        if (c.source_id, c.object_id) not in wrong and not any(quote in _plain(c.text) for quote in quotes)
    ]
    return left if alone or len(left) == len(section) else []


def _wrong_segments(core: Any) -> set[tuple[str, str]]:
    """Where a concept the person rejected was read, as (source, segment)."""
    found = set()
    rejected = core.growth.candidates.list(
        owner=core.growth.ref, kind=CandidateKind.CONCEPT, status=REJECTED_STATUS, limit=100_000
    )
    for concept in rejected:
        read = concept.provenance or {}
        named = re.match(r"segment\.\w+", str(read.get("support") or ""))
        segment = str(read.get("segment_id") or (named.group() if named else ""))
        if segment:
            found |= {(ref, segment) for ref in (*concept.source_refs, f"source.ingest.{concept.run_id}")}
    return found


def find(core: Any, question: str, shown: set[str]) -> list[dict[str, str]]:
    """The hints for one question, best first. `shown` are the sources that the answer already names."""
    # The Library can hold documents about Sai, so the name alone would match them.
    said, question = question, _ADDRESS.sub(r"\1", question).strip()
    retriever = getattr(core.assembler, "hybrid_retriever", None)
    if (
        not question_tokens(question)
        or retriever is None
        or retriever.embedder is None
        or retriever.embedder.host not in LOOPBACK
        or retriever.permit(len(question))
    ):
        return []
    titles = _titles(core)
    # A copy under a title that the answer names is that source.
    used = {titles[source] for source in shown if source in titles}
    wrong, rejected = _wrong_segments(core), core.hints.rejected_quotes(core.workspace_id)
    sections = _sections(core)
    parts = Counter(source for source, _heading in sections)
    open_to = [
        left
        for (source, _heading), section in sections.items()
        if titles.get(source) not in {None, *used} and (left := _left(section, parts[source] == 1, wrong, rejected))
    ]
    # The reason quotes the person, so it reads what they wrote, with the name in it.
    return [_hint(said, titles, *found) for found in _by_meaning(core, retriever, question, open_to, titles)]


def _by_meaning(
    core: Any, retriever: Any, question: str, open_to: list[list[Any]], titles: dict[str, str]
) -> list[Quoted]:
    asked = question_tokens(question)
    place = {
        (c.bundle_id, c.object_id): (section, at)
        for section in open_to
        for at, c in enumerate(section)
        if not unasked_layout(c, asked)
    }
    near = retriever.embedder.embed([_NEAR.format(question)])
    live = retriever.live(core.workspace_id)
    pool: list[list[Any]] = []
    seen: set[int] = set()
    for key, _cosine in retriever.index(core.workspace_id).search(near.vectors[0], SECTIONS * 3, near.fingerprint):
        section, at = place.get(key, ([], 0))
        if not section or id(section) in seen or key not in live:
            continue
        seen.add(id(section))
        pool.append(_around(section, at))
        if len(pool) == SECTIONS:
            break

    best: dict[str, list[tuple[Any, str]]] = {}
    for at, score in _rank(retriever, question, [_read(window) for window in pool]):
        if score < SECTION_MIN or len(best) == MAX_HINTS:
            break
        lines = [(c, said) for c in pool[at] for said in _sentences(c.text)]
        if lines:
            best.setdefault(titles[pool[at][0].source_id], lines)

    live = retriever.live(core.workspace_id)
    said_by = [
        (title, c, said) for title, lines in best.items() for c, said in lines if (c.bundle_id, c.object_id) in live
    ]
    quotes: dict[str, Quoted] = {}
    for at, score in _rank(retriever, question, [said for _title, _c, said in said_by]):
        title, segment, said = said_by[at]
        if score >= QUOTE_MIN:
            quotes.setdefault(title, (segment, said))
    return [quotes[title] for title in best if title in quotes]


def _read(window: list[Any]) -> str:
    return "\n".join([window[0].title, *(c.text for c in window)])[:WINDOW_MAX]


def _rank(retriever: Any, question: str, texts: list[str]) -> list[tuple[int, float]]:
    if not texts or retriever.permit(len(question) + sum(len(t) for t in texts)):
        return []
    with call_scope(stage="hints"):
        scores: list[tuple[int, float]] = retriever.embedder.rerank(_HELPS.format(question), texts).scores
    return scores


def _hint(question: str, titles: dict[str, str], segment: Any, quote: str) -> dict[str, str]:
    heading = page_heading(segment.title).strip()
    return {
        "id": f"hint_{uuid4().hex[:12]}",
        "source_id": segment.source_id,
        "segment_id": segment.object_id,
        "title": titles[segment.source_id],
        "heading": heading,
        "quote": quote,
        "shared": _shared(question, f"{heading}\n{quote}"),
    }


class HintStore:
    """data/outcomes/hints.jsonl, append-only: a row for the hints an answer got, and a row for each click on one."""

    def __init__(self, *, persist: bool = True, persist_dir: Path | None = None) -> None:
        self._dir = (persist_dir or get_sai_root() / "data" / "outcomes") if persist else None
        self._shown: dict[str, dict[str, Any]] = {}
        self._hint: dict[str, tuple[str, dict[str, Any]]] = {}
        #: The latest choice on each hint, the newest click last.
        self._useful: dict[str, bool] = {}
        self._waiting: dict[str, tuple[str, set[str]]] = {}
        self._finding = threading.Lock()
        self._load_stats = {"skipped_lines": 0}
        if self._dir is not None:
            rows, stats = read_jsonl_safe(self._file())
            self._load_stats["skipped_lines"] = stats["skipped_lines"] + sum(not self._take(row) for row in rows)

    def _file(self) -> Path:
        return (self._dir or get_sai_root() / "data" / "outcomes") / "hints.jsonl"

    def _take(self, row: dict[str, Any]) -> bool:
        hints = row.get("hints")
        if not (row.get("workspace_id") and row.get("run_id") and row.get("at")):
            return False
        if isinstance(row.get("useful"), bool) and row.get("hint_id"):
            self._useful.pop(row["hint_id"], None)
            self._useful[row["hint_id"]] = row["useful"]
            return True
        if not isinstance(hints, list) or not all(
            isinstance(h, dict) and h.get("id") and h.get("quote") for h in hints
        ):
            return False
        self._shown[row["run_id"]] = row
        self._hint.update({h["id"]: (row["run_id"], h) for h in hints})
        return True

    def _append(self, workspace_id: str, run_id: str, **values: Any) -> None:
        at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        row = scrub_secrets({"v": VERSION, "workspace_id": workspace_id, "run_id": run_id, "at": at, **values})
        if self._dir is not None:
            try:
                self._dir.mkdir(parents=True, exist_ok=True)
                append_jsonl_line(self._file(), json.dumps(row, ensure_ascii=False))
            except Exception as exc:
                raise PersistenceError(
                    subsystem="hint_store", operation="append", path_category="outcomes", cause=exc
                ) from exc
        self._take(row)

    def expect(self, run_id: str, question: str, shown: set[str]) -> None:
        """An answer is ready. Its hints are found when the screen asks for them."""
        self._waiting[run_id] = (question, shown)
        for old in list(self._waiting)[:-MAX_WAITING]:
            self._waiting.pop(old, None)

    def for_run(self, core: Any, run_id: str) -> list[dict[str, Any]]:
        """The hints of an answer that may still be served, with the person's choice on each."""
        if run_id in self._waiting:
            with self._finding:
                question, shown = self._waiting.get(run_id, ("", set()))
                try:
                    hints = find(core, question, shown)
                    if hints:
                        self._append(core.workspace_id, run_id, hints=hints)
                except Exception as exc:
                    _log.warning("hints skipped (%s)", type(exc).__name__)
                self._waiting.pop(run_id, None)
        row = self._shown.get(run_id)
        if row is None or row["workspace_id"] != core.workspace_id:
            return []
        kept: list[dict[str, Any]] = [{**h, "useful": self._useful.get(h["id"])} for h in row["hints"]]
        titles, wrong, rejected = _titles(core), _wrong_segments(core), self.rejected_quotes(core.workspace_id)
        sections = _sections(core)
        parts = Counter(source for source, _heading in sections)
        holds = {(c.source_id, c.object_id): section for section in sections.values() for c in section}

        def servable(hint: dict[str, Any]) -> bool:
            """Not when its source left the Library, or a refused concept or a quote marked not useful takes it away. The
            hint that was marked stays under its own answer, so the person can change the choice."""
            section = holds.get((hint.get("source_id"), hint.get("segment_id")))
            if section is None or hint["source_id"] not in titles:
                return False
            quotes = set() if hint["useful"] is False else rejected
            left = _left(section, parts[hint["source_id"]] == 1, wrong, quotes)
            return any(c.object_id == hint["segment_id"] for c in left)

        return [h for h in kept if servable(h)]

    def choose(self, workspace_id: str, hint_id: str, useful: bool) -> bool:
        """False when this Workspace has no such hint. The latest choice counts."""
        run_id = self._hint.get(hint_id, ("", {}))[0]
        if self._shown.get(run_id, {}).get("workspace_id") != workspace_id:
            return False
        self._append(workspace_id, run_id, hint_id=hint_id, useful=useful)
        return True

    def _choices(self, workspace_id: str, days: set[date] | None = None, offset: int = 0) -> dict[str, bool | None]:
        """Each passage shown (in those local days), by its quote, with the latest choice on any hint of it."""
        rows = [r for r in list(self._shown.values()) if r["workspace_id"] == workspace_id]
        mine = [h for r in rows if days is None or local_date(r["at"], offset) in days for h in r["hints"]]
        ids = {h["id"] for h in mine}
        found: dict[str, bool | None] = {h["quote"]: None for h in mine}
        for hint_id, useful in list(self._useful.items()):
            if hint_id in ids:
                found[self._hint[hint_id][1]["quote"]] = useful
        return found

    def rejected_quotes(self, workspace_id: str) -> set[str]:
        """By its words, so a new import of the same source stays rejected."""
        return {quote for quote, useful in self._choices(workspace_id).items() if useful is False}

    def week(self, workspace_id: str, monday: date, offset_minutes: int) -> dict[str, Any]:
        """A passage counts once a week, however many answers it came up under. A choice counts in the week its hint
        was shown, whenever it was made."""
        choices = list(
            self._choices(workspace_id, {monday + timedelta(days=n) for n in range(7)}, offset_minutes).values()
        )
        return {
            "week_start": monday.isoformat(),
            "shown": len(choices),
            "useful": choices.count(True),
            "not_useful": choices.count(False),
        }
