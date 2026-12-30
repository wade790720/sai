"""SAI-721 (ADR-156): after a person calls a file Personal, no surface shows its name or a concept that only it gave. The
stored rows stay, and all of it comes back when the file is called Knowledge again."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote

import pytest

from sai.changes import ChangeLogStore
from sai.cognition.candidates import CandidateKind, KnowledgeCandidate
from sai.runtime import letter
from sai.runtime.weekly import WeeklyStore, monday_of
from tests.knowledge.test_intake_collection import http, post
from tests.knowledge.test_library_reorg import _region
from tests.knowledge.test_sai725_sai_uses_it import add, server, sid_of
from tests.knowledge.test_sai725_taken_away import NAME, TEXT, take

__all__ = ["server"]

#: In the file's name and in the name of each concept that only this file gave.
MARK, SHARED, OWN, OTHER = "藍鯨", "成本表", "小店定價", "成本.txt"
SAID = "你讀了藍鯨那一份。"


class Shown:
    """Two files in one region, and what Sai made of them: concepts, a link, a letter and a weekly summary."""

    def __init__(self, server: Any, patch: pytest.MonkeyPatch) -> None:
        self.server = server
        self.core, self.base = server
        self.cid, items = add(self.base, {NAME: TEXT})
        self.sid = sid_of(items[NAME])
        _cid, others = add(self.base, {OTHER: "成本先列房租。\n再列材料。\n"})
        self.other = sid_of(others[OTHER])
        self.core.growth.candidates._persist = True
        self.only = self.grow(CandidateKind.CONCEPT, f"{MARK}定價法", {"id": f"concept.{MARK}"}, [self.sid])
        self.shared = self.grow(CandidateKind.CONCEPT, SHARED, {"id": "concept.cost"}, [self.sid, self.other])
        self.own = self.grow(CandidateKind.CONCEPT, OWN, {"id": "concept.own"}, [self.sid], born=[])
        ends = {"id": "relation.1", "source_ref": f"concept.{MARK}", "target_ref": "concept.cost"}
        self.grow(CandidateKind.RELATION, f"{MARK} → 成本", ends, [self.other])
        for name in ("定價", "店面"):
            place = {"knowledge_ref": self.only, "domain_ref": _region(self.core, name).id}
            assert post(self.base, "/v1/world/placements", place)[0] == 200
        no = {"target_ref": f"concept.{MARK}", "stance": "CHALLENGES", "summary": "不同意"}
        self.grow(CandidateKind.EVIDENCE, "不同意", no, [self.other])
        note = {"target_ref": "concept.cost", "stance": "CHALLENGES", "summary": f"{MARK}那一份不同意"}
        self.grow(CandidateKind.EVIDENCE, "不同意", note, [self.sid])
        patch.setattr(letter, "router_writer", lambda _router: self.write)
        self.letter()
        now = datetime.now(timezone.utc)
        cited = next(r for r in self.changes() if r["subject_id"] == self.sid and r["kind"] == "source_imported")
        week = {"tenant_id": self.core.workspace_id, "week": monday_of(None, 0).isoformat(), "at": now.isoformat()}
        WeeklyStore().append(week | {"version": 1, "sentences": [{"text": SAID, "cites": [cited["id"]]}]})

    def grow(self, kind: Any, title: str, payload: dict[str, Any], refs: list[str], born: Any = None) -> str:
        born = refs if born is None else born
        row = KnowledgeCandidate(
            kind=kind,
            owner=self.core.growth.ref,
            title=title,
            payload=payload,
            source_refs=refs,
            provenance={"origin": "SOURCE_GROUNDED", "source_refs": born},
        )
        return str(self.core.growth.candidates.append(row).id)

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

    nodes = {str(node["id"]) for node in shown.get("/v1/world/graph")["graph"]["knowledge_nodes"]}
    assert nodes == {str(node["id"]) for node in shown.get("/v1/universe")["candidates"]} == {shown.shared, shown.own}

    again, _items = add(shown.base, {NAME: TEXT})
    assert post(shown.base, f"/v1/collections/{again}/confirm", {"routes": {NAME: "knowledge"}})[0] == 200
    assert post(shown.base, f"/v1/collections/{again}/activate", {})[0] == 200
    assert shown.naming() == before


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
