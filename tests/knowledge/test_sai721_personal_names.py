"""SAI-721 (ADR-156): after a person calls a file Personal, no surface shows its name or a concept that only it gave. The
stored rows stay, and all of it comes back when the file is called Knowledge again."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote

import pytest

from sai.changes import ChangeLogStore
from sai.cognition.candidates import KnowledgeCandidateStore
from sai.knowledge.models import Concept
from sai.knowledge.personal_only import personal_only
from sai.runtime import letter
from sai.runtime.weekly import WeeklyStore, monday_of
from tests.knowledge.test_auto_growth import drain, turn_on
from tests.knowledge.test_intake_collection import http, post
from tests.knowledge.test_library_reorg import _region
from tests.knowledge.test_sai725_sai_uses_it import add, in_use, server, sid_of
from tests.knowledge.test_sai725_taken_away import NAME, TEXT, take
from tests.test_living_003 import concept, proposal

__all__ = ["server"]

#: In the file's name and in the name of each concept that only this file gave.
MARK, SHARED, OWN, OTHER = "藍鯨", "成本表", "小店定價", "成本.txt"
#: A sentence of each file, which every concept of the file quotes.
LINE, OTHER_LINE = "先列成本，再列客人", "成本先列房租"
SAID = "你讀了藍鯨那一份。"


class Shown:
    """Two files in one region, and what Sai made of them: concepts, a link, a letter and a weekly summary. Sai read
    both files the way it does with 自動整理 on, and the person proposed one concept before that."""

    def __init__(self, server: Any, patch: pytest.MonkeyPatch) -> None:
        self.server = server
        self.core, self.base = server
        self.candidates = self.core.growth.candidates
        self.candidates._persist = self.core.personal_context._persist = True
        self.core.auto_growth._queue_organize = lambda: None
        turn_on(self.base)
        self.own = self.propose(OWN)["candidate"]["id"]
        self.cid, self.sid = self.read({NAME: TEXT}, [f"{MARK}定價法", SHARED, OWN])
        self.only, self.shared = self.id_of(f"{MARK}定價法"), self.id_of(SHARED)
        link = {"source": f"concept.{MARK}定價法", "target": f"concept.{SHARED}", "relation_type": "RELATED_TO"}
        doubt = {"target": f"concept.{MARK}定價法", "summary": "不同意"}
        _cid, self.other = self.read(
            {OTHER: f"{OTHER_LINE}。\n再列材料。\n"}, [SHARED], OTHER_LINE, relations=[link], challenge=[doubt]
        )
        for name in ("定價", "店面"):
            place = {"knowledge_ref": self.only, "domain_ref": _region(self.core, name).id}
            assert post(self.base, "/v1/world/placements", place)[0] == 200
        patch.setattr(letter, "router_writer", lambda _router: self.write)
        self.letter()
        now = datetime.now(timezone.utc)
        cited = next(r for r in self.changes() if r["subject_id"] == self.sid and r["kind"] == "source_imported")
        week = {"tenant_id": self.core.workspace_id, "week": monday_of(None, 0).isoformat(), "at": now.isoformat()}
        WeeklyStore().append(week | {"version": 1, "sentences": [{"text": SAID, "cites": [cited["id"]]}]})

    def read(self, files: dict[str, str], names: list[str], line: str = LINE, **more: Any) -> tuple[str, str]:
        """The person imports one file and Sai reads it. Every item quotes `line`."""
        why = {"origin": "SOURCE_GROUNDED", "support": line, "rationale": "之後還用得到"}
        found = [concept(name, aliases=[f"{MARK}的{name}"] if line == LINE else [], **why) for name in names]
        items = {kind: [why | item for item in rows] for kind, rows in more.items()}
        self.core.router.providers["qwen"].grown = json.dumps(proposal(concepts=found, **items))
        cid, got = add(self.base, files)
        drain(self.core)
        return cid, sid_of(got[next(iter(files))])

    def propose(self, name: str) -> dict[str, Any]:
        status, body = post(self.base, "/v1/growth/candidates", {"canonical_name": name})
        assert status in (200, 201), body
        return dict(body)

    def id_of(self, title: str) -> str:
        return next(
            str(row.id) for row in self.candidates.list(owner=self.core.growth.ref, limit=99) if row.title == title
        )

    def merge(self, keep: str, drop: str) -> None:
        assert post(self.base, "/v1/knowledge/merge", {"keep": keep, "drop": [drop]})[0] == 200

    def call_it_knowledge(self) -> str:
        again, _items = add(self.base, {NAME: TEXT})
        assert post(self.base, f"/v1/collections/{again}/confirm", {"routes": {NAME: "knowledge"}})[0] == 200
        assert post(self.base, f"/v1/collections/{again}/activate", {})[0] == 200
        return again

    def names(self) -> dict[str, str]:
        """The concepts of the concept list. The star map shows each of them, and one that was merged away as well."""
        nodes = self.get("/v1/world/graph")["graph"]["knowledge_nodes"]
        listed = {
            str(n["id"]): str(n["title"]) for n in self.get("/v1/universe")["candidates"] if n["kind"] == "CONCEPT"
        }
        assert {str(node["title"]) for node in nodes if node["kind"] == "CONCEPT"} >= set(listed.values())
        return listed

    def write(self, _system: str, prompt: str) -> tuple[str, str, dict[str, Any]]:
        rows = {r["subject_id"]: r["id"] for r in self.changes() if r["id"] in prompt}
        mine = {"text": SAID, "refs": [rows[self.sid]]}
        both = [mine, {"text": "你讀了成本。", "refs": [rows[self.other]]}]
        body = {"paragraphs": [both], "insight": mine, "questions": both}
        return json.dumps(body, ensure_ascii=False), "", {}

    def changes(self) -> list[dict[str, Any]]:
        return list(ChangeLogStore().query(tenant_id=self.core.workspace_id)["changes"])

    def get(self, path: str) -> dict[str, Any]:
        status, body = http("GET", self.base + path)
        assert status == 200, body
        return dict(body)

    def letter(self) -> dict[str, Any]:
        return dict(self.get("/v1/letter/today")["letter"])

    def naming(self) -> list[str]:
        """The surfaces whose answer holds the file's name, a concept only it gave, or its words."""
        paths = {
            "star map": "/v1/world/graph",
            "links": "/v1/world/links",
            "districts": "/v1/world/districts",
            "concepts": "/v1/universe",
            "search": f"/v1/knowledge/search?q={quote(MARK)}",
            "library": "/v1/library/sources",
            "source page": f"/v1/library/sources/{self.other}",
            "changes": "/v1/changes",
            "weekly review": "/v1/reviews/weekly",
            "letter": "/v1/letter/today",
        }
        answers = {name: self.get(path) for name, path in paths.items()}
        del answers["star map"]["graph"]["self_items"]  # 關於你: the note that Personal makes of the file
        return [name for name, answer in answers.items() if MARK in json.dumps(answer, ensure_ascii=False)]


@pytest.fixture
def shown(server: Any, monkeypatch: pytest.MonkeyPatch) -> Shown:
    return Shown(server, monkeypatch)


def test_no_surface_names_a_personal_file_or_a_concept_that_only_it_gave(shown: Shown) -> None:
    before, stored = shown.naming(), shown.changes()
    assert len(before) == 10
    take(shown.server, "personal", shown.cid, shown.sid)
    assert shown.naming() == []
    assert shown.changes()[: len(stored)] == stored
    assert shown.core.growth.candidates.get(shown.only) is not None

    assert shown.names() == {shown.shared: SHARED, shown.own: OWN}

    shown.call_it_knowledge()
    assert shown.naming() == before
    told = [row["summary"] for row in shown.get("/v1/changes")["changes"]]
    assert {row["summary"] for row in stored} <= set(told) and f"Added PREFERENCE: {NAME.removesuffix('.txt')}" in told


@pytest.mark.parametrize("how", ["off", "deleted", "withdrawn"])
def test_a_deleted_or_turned_off_file_keeps_its_concepts(shown: Shown, how: str) -> None:
    take(shown.server, how, shown.cid, shown.sid)
    nodes = {str(node["id"]) for node in shown.get("/v1/world/graph")["graph"]["knowledge_nodes"]}
    assert {shown.only, shown.shared, shown.own} <= nodes
    imported = [row["summary"] for row in shown.get("/v1/changes")["changes"] if row["subject_id"] == shown.sid]
    assert any(MARK in summary for summary in imported)


def test_the_import_is_still_counted_and_says_that_it_is_a_personal_file(shown: Shown) -> None:
    counts, told = shown.get("/v1/changes")["counts"], shown.letter()
    take(shown.server, "personal", shown.cid, shown.sid)
    answer = shown.get("/v1/changes")
    (row,) = [r for r in answer["changes"] if r["subject_id"] == shown.sid and r["kind"] == "source_imported"]
    assert (row["summary"], row["personal"]) == ("Imported: a personal file", True)
    assert answer["counts"]["source_imported"] == counts["source_imported"] == 2
    assert answer["counts"]["concept_created"] == counts["concept_created"] - 1
    after = shown.letter()
    assert after["counts"]["source_imported"] == told["counts"]["source_imported"]
    assert after["counts"]["concept_created"] == told["counts"]["concept_created"] - 1
    week = shown.get("/v1/reviews/weekly")
    assert week["summary"] is None and week["numbers"]["changes_by_kind"]["concept_created"] == 2
    assert [e.get("personal") for e in week["evidence"] if e["subject_id"] == shown.sid] == [True]


def test_an_answer_reaches_the_question_the_person_sees(shown: Shown) -> None:
    take(shown.server, "personal", shown.cid, shown.sid)
    today = shown.letter()
    (question,) = today["questions"]
    assert (question["text"], question["index"]) == ("你讀了成本。", 1)
    status, body = post(
        shown.base, "/v1/letter/answer", {"date": today["date"], "index": question["index"], "text": "對"}
    )
    assert status == 200
    (answered,) = body["letter"]["questions"]
    assert answered["text"] == question["text"] and answered["context_id"]
    assert MARK not in json.dumps(body, ensure_ascii=False)


def test_a_letter_that_only_told_of_the_personal_file_says_nothing(shown: Shown) -> None:
    store = letter.LetterStore()
    row = store.rows(shown.core.workspace_id)[-1]
    told = [[row["paragraphs"][0][0]]]
    store.append(row | {"paragraphs": told, "insight": None, "questions": []})
    assert shown.letter()["status"] == "written"
    take(shown.server, "personal", shown.cid, shown.sid)
    assert (shown.letter()["status"], shown.letter()["paragraphs"]) == ("empty", [])


def test_a_personal_file_that_is_imported_again_is_not_named(shown: Shown) -> None:
    take(shown.server, "personal", shown.cid, shown.sid)
    add(shown.base, {f"{MARK}的另一份.txt": TEXT})
    assert shown.naming() == []


def test_a_file_whose_withdrawal_is_not_finished_is_not_named(shown: Shown, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shown.core.library, "leaving", lambda _ws: frozenset({shown.sid}))
    assert MARK not in json.dumps(shown.get("/v1/world/graph"), ensure_ascii=False)
    assert MARK not in json.dumps(shown.get("/v1/changes"), ensure_ascii=False)


def _rewritten(shown: Shown) -> str:
    """No route rewrites a concept yet, so this calls the service that one would."""
    fields = {"canonical_name": "先問客人的定價"}
    shown.core.growth.revise(shown.only, fields=fields, expected_revision=0)
    return shown.only


def _merged(shown: Shown) -> str:
    shown.merge(shown.only, shown.propose("先問客人的定價")["candidate"]["id"])
    return shown.only


def _merged_twice(shown: Shown) -> str:
    cid, _sid = shown.read({"第二份.txt": f"{TEXT}補充一行。\n"}, ["中間的概念"])
    second = shown.id_of("中間的概念")
    shown.merge(second, shown.propose("先問客人的定價")["candidate"]["id"])
    shown.merge(shown.only, second)
    assert post(shown.base, f"/v1/collections/{cid}/confirm", {"routes": {"第二份.txt": "personal"}})[0] == 200
    return shown.only


@pytest.mark.parametrize("made", [_rewritten, _merged, _merged_twice])
def test_a_concept_of_the_person_stays_in_their_words(shown: Shown, made: Any) -> None:
    mine = made(shown)
    before = shown.names()
    assert set(before) == {mine, shown.shared, shown.own}
    take(shown.server, "personal", shown.cid, shown.sid)
    assert shown.names() == {mine: "先問客人的定價", shown.shared: SHARED, shown.own: OWN}
    assert shown.naming() == []
    shown.call_it_knowledge()
    assert shown.names() == before


@pytest.mark.parametrize("typed", [f"{MARK}定價法", f"{MARK}的{MARK}定價法"], ids=["its name", "another name of it"])
def test_a_hidden_concept_that_the_person_proposes_is_shown(shown: Shown, typed: str) -> None:
    take(shown.server, "personal", shown.cid, shown.sid)
    assert shown.only not in shown.names()
    answer = shown.propose(typed)
    assert (answer["candidate"]["id"], answer["candidate"]["title"]) == (shown.only, typed)
    assert shown.names()[shown.only] == typed
    said = shown.candidates.get(shown.only).metadata["user_proposed"]
    shown.propose(typed)
    assert shown.candidates.get(shown.only).metadata["user_proposed"] is said
    again = KnowledgeCandidateStore(persist=True, persist_dir=shown.candidates._file().parent)
    assert again.get(shown.only) == shown.candidates.get(shown.only)


@pytest.mark.parametrize(
    ("name", "text"),
    [(f"{MARK}  定價.txt", TEXT), ("筆記.md", f"# {MARK}{'很長的標題' * 45}\n\n{TEXT}")],
    ids=["two spaces", "long"],
)
def test_the_note_of_a_personal_file_is_found_by_its_run(shown: Shown, name: str, text: str) -> None:
    """The change log keeps a name with its spaces closed up and cut, so no comparison of titles finds it."""
    entry = {"title": f"{MARK} 定價", "content": "我自己寫的", "category": "PREFERENCE"}
    assert post(shown.base, "/v1/context", entry)[0] == 200
    cid, _items = add(shown.base, {name: f"{text}再補一行。\n"})
    assert post(shown.base, f"/v1/collections/{cid}/confirm", {"routes": {name: "personal"}})[0] == 200
    told = [r["summary"] for r in shown.get("/v1/changes")["changes"] if r["kind"] == "personal_context_changed"]
    assert sorted(told) == ["Added PREFERENCE: a personal file", f"Added PREFERENCE: {MARK} 定價"]


def test_an_entry_of_the_person_with_the_title_of_the_file_keeps_its_name(shown: Shown) -> None:
    title = NAME.removesuffix(".txt")
    assert post(shown.base, "/v1/context", {"title": title, "content": "我自己寫的"})[0] == 200
    take(shown.server, "personal", shown.cid, shown.sid)
    told = [r["summary"] for r in shown.get("/v1/changes")["changes"] if r["kind"] == "personal_context_changed"]
    assert sorted(told) == ["Added PREFERENCE: a personal file", f"Added PREFERENCE: {title}"]


def test_the_links_of_a_rewritten_concept_name_it_as_the_person_does(shown: Shown) -> None:
    _rewritten(shown)
    take(shown.server, "personal", shown.cid, shown.sid)
    (link,) = [
        c for c in shown.get(f"/v1/library/sources/{shown.other}")["source"]["candidates"] if c["kind"] == "RELATION"
    ]
    assert link["title"] == "先問客人的定價 RELATED_TO 成本表"
    week = shown.get("/v1/reviews/weekly")["learned"]
    assert [row["title"] for row in week if row["kind"] == "link"] == ["先問客人的定價 → 成本表"]


def test_a_note_keeps_the_title_that_the_person_gave_it(shown: Shown) -> None:
    take(shown.server, "personal", shown.cid, shown.sid)
    (note,) = shown.core.personal_context.list_all(workspace_id=shown.core.workspace_id)
    shown.core.personal_context.update_supersede(note.id, content="改過的內容")
    head = shown.core.personal_context.list_active(workspace_id=shown.core.workspace_id)[0]
    shown.core.personal_context.update_supersede(head.id, title="我的定價想法")
    told = [r["summary"] for r in shown.get("/v1/changes")["changes"] if r["kind"] == "personal_context_changed"]
    file = "PREFERENCE: a personal file"
    assert set(told) == {f"Added {file}", "Updated PREFERENCE: 我的定價想法", f"Updated {file}"}


def test_a_link_to_an_accepted_concept_that_only_the_file_gave_is_hidden(
    shown: Shown, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An accepted concept is in the knowledge bundle of its file, which is still there while the file leaves."""
    store, ws = shown.core.knowledge, shown.core.workspace_id
    accepted = Concept(id="concept.accepted", canonical_name="先問客人", source_refs=[shown.sid])
    bundle = next(b for b in store.list_bundles(scope_id=ws) if any(s.id == shown.sid for s in b.sources))
    store._write_bundle(ws, bundle.model_copy(update={"concepts": [accepted]}))
    store.reload()
    link = {"source": "concept.accepted", "target": f"concept.{SHARED}", "relation_type": "SUPPORTS"}
    shown.read({"第三份.txt": f"{OTHER_LINE}。\n還有水電。\n"}, [SHARED], OTHER_LINE, relations=[link])

    def linked() -> bool:
        page = shown.get("/v1/world/graph")["graph"]
        return "concept.accepted" in json.dumps(page, ensure_ascii=False)

    assert linked()
    monkeypatch.setattr(shown.core.library, "leaving", lambda _ws: frozenset({shown.sid}))
    assert not linked()


def test_a_week_with_nothing_but_a_hidden_concept_is_not_offered(shown: Shown) -> None:
    """`latest_ended_week` is the week that the page opens: an empty one tells nothing."""
    log = ChangeLogStore()
    row = next(r for r in shown.changes() if r["kind"] == "concept_created" and r["subject_id"] == shown.only)
    long_ago = datetime.now(timezone.utc) - timedelta(days=14)
    log.append({**row, "id": "chg_two_weeks_ago", "at": long_ago.isoformat()})
    week = shown.get("/v1/reviews/weekly")["latest_ended_week"]
    assert week == monday_of(long_ago.date().isoformat(), 0).isoformat()
    take(shown.server, "personal", shown.cid, shown.sid)
    assert shown.get("/v1/reviews/weekly")["latest_ended_week"] is None


def test_a_version_in_use_keeps_the_concepts_when_a_later_version_is_personal(shown: Shown) -> None:
    """Both versions carry the key of the file, so the key alone does not say that only the Personal one gave it."""
    name = "計畫.txt"  # a file that Sai takes for a personal one, so that Knowledge is the person's choice

    cid, items = add(shown.base, {name: f"{TEXT}第一版。\n"}, loose=False)
    assert post(shown.base, f"/v1/collections/{cid}/confirm", {"routes": {name: "knowledge"}})[0] == 200
    assert post(shown.base, f"/v1/collections/{cid}/activate", {})[0] == 200
    first = sid_of(items[name])
    found = concept("第一版的概念", origin="SOURCE_GROUNDED", support=LINE)
    shown.core.router.providers["qwen"].grown = json.dumps(proposal(concepts=[found]))
    drain(shown.core)
    cid, items = add(shown.base, {name: f"{TEXT}第二版。\n"}, loose=False)
    second = sid_of(items[name])
    assert post(shown.base, f"/v1/collections/{cid}/confirm", {"routes": {name: "personal"}})[0] == 200
    personal = personal_only(shown.core.library)
    assert personal.sources == {second} and first in in_use(shown.core)
    assert "第一版的概念" in shown.names().values()
