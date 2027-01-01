"""The paths that still sent what a person took away: an index build that is running, reranking, the names of concepts
grown from a source, a request that waits for a lock, and an older Google Drive import of the same file (ADR-138
point 7). The tests read the text that was sent."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import time
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from sai import changes
from sai.connectors.cache import ConnectorCache
from sai.connectors.gdrive import DriveAdapter, adapter
from sai.knowledge import library_reorg, vector_index
from sai.knowledge.ingestion.stored import Choices
from sai.knowledge.taken_away import keep_original
from sai.models.embedding import Embedded, Reranked
from sai.runtime import hints, letter, weekly
from sai.runtime.hybrid_retriever import HybridRetriever
from sai.runtime.routes import gdrive
from tests.knowledge.test_auto_growth import drain, turn_on
from tests.knowledge.test_handbook import press
from tests.knowledge.test_intake_collection import by_path, http, post, put
from tests.knowledge.test_sai683_import_edges import _held_by_another_program
from tests.knowledge.test_sai725_sai_uses_it import add, in_use, server, sid_of
from tests.knowledge.test_sai725_taken_away import (
    CHOICES,
    FILE,
    MARK,
    NAME,
    PLAIN,
    TEXT,
    Sent,
    _asked,
    _organise,
    drive,
    pick,
    reachable,
    sent,
    start_again,
    take,
)
from tests.knowledge.test_sai_718_unreadable_collection_file import _forget, _path, _sid, _start, _version
from tests.test_gdrive_connector import FakeDrive
from tests.test_gdrive_connector import _pdf as one_page
from tests.test_living_003 import concept, proposal

__all__ = ["drive", "sent", "server"]

CONCEPT = "藍鯨定價法"
#: Matches the concept by its words, and names neither the concept nor its source.
NEAR = "另一份筆記也講定價法，先問客人再寫價錢。\n每週檢查一次價目表。\n"
CLEAN = "每天打烊後擦桌子和地板。\n"
WAYS = ["nothing", *CHOICES]
#: How a handbook ends when a source leaves: the reason, and that nothing may have been charged.
GONE = (("source_deleted", False), ("source_not_active", False))


class Embedder:
    """A fake embedding server that keeps what it was sent. `then` runs once, while its first request is out."""

    name, embedding_model, dim, host = "fake", "e", 2, "127.0.0.1"

    def __init__(self) -> None:
        self.embedded: list[str] = []
        self.ranked: list[str] = []
        self.then: Callable[[], None] | None = None
        self.then_ranked: Callable[[], None] | None = None

    def embed(self, texts: list[str]) -> Embedded:
        self.embedded.extend(texts)
        if self.then and "probe" not in texts:
            then, self.then = self.then, None
            then()
        return Embedded([[1.0, 0.5]] * len(texts), 0, "fp")

    def rerank(self, _question: str, texts: list[str]) -> Reranked:
        self.ranked.extend(texts)
        if self.then_ranked:
            then, self.then_ranked = self.then_ranked, None
            then()
        return Reranked([(n, 0.99) for n in range(len(texts))], 0)


@pytest.fixture
def hybrid(server: Any, tmp_path: Path) -> Iterator[HybridRetriever]:
    core, _base = server
    yield HybridRetriever(
        core.assembler.knowledge_retriever, embedder=Embedder(), index_root=tmp_path / "ix", permit=lambda _chars: None
    )


@pytest.mark.parametrize("how", WAYS)
def test_a_running_index_build_sends_nothing_of_a_source_taken_away_meanwhile(
    server: Any, hybrid: HybridRetriever, monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    core, base = server
    monkeypatch.setattr(vector_index, "BATCH", 1)
    for n in range(2):
        add(base, {f"排班{n}.txt": f"第{n}份。{PLAIN}"})
    cid, items = add(base, {NAME: TEXT})
    add(base, {"清潔.txt": CLEAN})
    model = hybrid.embedder
    model.then = lambda: take(server, how, cid, sid_of(items[NAME]))
    items_of = hybrid._items
    monkeypatch.setattr(hybrid, "_items", lambda found: sorted(items_of(found), key=lambda i: MARK in i.text))

    hybrid.build(core.workspace_id)

    assert any("每天打烊後" in text for text in model.embedded)
    assert any(MARK in text for text in model.embedded) is (how == "nothing")


@pytest.mark.parametrize("how", WAYS)
@pytest.mark.parametrize("during", ["embedding", "reranking", "a failed embedding"])
def test_a_question_reranks_and_answers_with_nothing_of_a_source_taken_away_meanwhile(
    server: Any, hybrid: HybridRetriever, how: str, during: str
) -> None:
    core, base = server
    cid, items = add(base, {NAME: TEXT, "清潔.txt": f"定價表貼在牆上。{CLEAN}"})
    hybrid.build(core.workspace_id)
    model = hybrid.embedder

    def choose() -> None:
        take(server, how, cid, sid_of(items[NAME]))
        if during == "a failed embedding":
            raise TimeoutError

    if during == "reranking":
        model.then_ranked = choose
    else:
        model.then = choose
    found = hybrid.retrieve(request_text="定價要先問客人嗎", workspace_id=core.workspace_id)
    assert found.trace["mode"] == ("lexical" if during == "a failed embedding" else "hybrid")
    assert any(MARK in item.excerpt for item in found) is (how == "nothing")
    if during == "embedding":
        assert model.ranked and any(MARK in text for text in model.ranked) is (how == "nothing")


@pytest.mark.parametrize("how", WAYS)
@pytest.mark.parametrize("during", ["embedding", "reranking"])
def test_the_hints_after_an_answer_rerank_nothing_of_a_source_taken_away_meanwhile(
    server: Any, hybrid: HybridRetriever, how: str, during: str
) -> None:
    core, base = server
    long = "藍鯨定價法先問客人願意付多少錢再決定價格。藍鯨定價法適合新開的小店，因為成本還不清楚。"
    cid, items = add(base, {NAME: f"# 定價\n\n{long}\n"})
    hybrid.build(core.workspace_id)
    core.assembler.hybrid_retriever = hybrid
    model = hybrid.embedder
    setattr(
        model,
        "then" if during == "embedding" else "then_ranked",
        lambda: take(server, how, cid, sid_of(items[NAME])),
    )
    hints.find(core, "新開的小店要怎麼決定價格", set())
    if during == "embedding":
        assert any(MARK in text for text in model.ranked) is (how == "nothing")
    else:
        assert (len(model.ranked) > 1) is (how == "nothing")


def _grown(server: Any) -> tuple[str, str]:
    """A source whose growth gave the concept CONCEPT, with the standing grant on."""
    core, base = server
    turn_on(base)
    qwen = core.router.providers["qwen"]
    qwen.grown = json.dumps(proposal(concepts=[concept(CONCEPT)]))
    cid, items = add(base, {NAME: TEXT})
    drain(core)
    qwen.grown = json.dumps(proposal())
    assert [c.title for c in core.growth.candidates.list(owner=core.growth.ref, limit=9)] == [CONCEPT]
    return cid, sid_of(items[NAME])


def _growth(prompts: Sent) -> list[str]:
    return [prompt for prompt in prompts if "SOURCE (activated by the person):" in prompt]


@pytest.mark.parametrize("how", WAYS)
@pytest.mark.parametrize("when", ["before", "while it waits for the lock"])
def test_a_later_growth_request_does_not_name_what_grew_from_a_source_taken_away(
    server: Any, sent: Sent, monkeypatch: pytest.MonkeyPatch, how: str, when: str
) -> None:
    core, base = server
    cid, sid = _grown(server)
    sent.clear()
    if when == "before":
        take(server, how, cid, sid)
    add(base, {"別的.txt": NEAR})
    if when != "before":
        _choose_while_it_waits(core, monkeypatch, "growth", lambda: take(server, how, cid, sid))
    drain(core)
    assert len(_growth(sent)) == 1, list(core.auto_growth.queue().items.values())
    [prompt] = _growth(sent)
    assert (MARK in prompt) is (how == "nothing")


@pytest.mark.parametrize("how", WAYS)
def test_an_activated_concept_of_a_source_taken_away_is_not_named_either(server: Any, how: str) -> None:
    from sai.knowledge.models import Concept

    core, base = server
    cid, items = add(base, {NAME: TEXT})
    sid = sid_of(items[NAME])
    [bundle] = core.knowledge.list_bundles(scope_id=core.workspace_id)
    bundle.concepts.append(Concept(id="concept.whale", canonical_name=CONCEPT, source_refs=[sid]))
    if how == "withdrawn":  # the bundle stays in Knowledge until the next start
        core.library.withdraw(sid, reason="withdrawn")
    else:
        take(server, how, cid, sid)
    assert any(MARK in row["label"] for row in core.growth.existing_context(NEAR)) is (how == "nothing")


def test_a_concept_that_another_source_gave_too_is_still_named(server: Any) -> None:
    core, base = server
    cid, sid = _grown(server)
    core.router.providers["qwen"].grown = json.dumps(proposal(concepts=[concept(CONCEPT)]))
    add(base, {"別的.txt": NEAR})
    drain(core)
    take(server, "deleted", cid, sid)
    assert any(MARK in row["label"] for row in core.growth.existing_context(NEAR))


def _choose_while_it_waits(core: Any, monkeypatch: pytest.MonkeyPatch, step: str, choose: Callable[[], None]) -> None:
    """The first request of this step has its prompt, and the person chooses before the queue's lock is free."""
    real = core.auto_growth.reserve
    waited: list[int] = []

    def reserve(item: Any, *args: Any, **kw: Any) -> Any:
        if item["step"] == step and not waited:
            waited.append(1)
            choose()
        return real(item, *args, **kw)

    monkeypatch.setattr(core.auto_growth, "reserve", reserve)


@pytest.mark.parametrize("how", WAYS)
@pytest.mark.parametrize("step", ["growth", "refine"])
def test_a_source_taken_away_while_its_own_request_waits_for_the_lock_is_not_sent(
    server: Any, sent: Sent, monkeypatch: pytest.MonkeyPatch, how: str, step: str
) -> None:
    core, base = server
    turn_on(base)
    cid, items = add(base, {NAME: TEXT})
    sid = sid_of(items[NAME])
    _choose_while_it_waits(core, monkeypatch, step, lambda: take(server, how, cid, sid))
    drain(core)
    steps = {"growth": _growth(sent), "refine": [p for p in sent if "key_points" in p]}
    assert any(MARK in prompt for prompt in steps[step]) is (how == "nothing")
    item = core.auto_growth.queue().items[f"{step}:{sid}"]
    if how != "nothing":
        assert (item["state"], item["reason"]) in (("skipped", "source_not_active"), ("skipped", "source_deleted"))


@pytest.mark.parametrize("how", WAYS)
@pytest.mark.parametrize("step", ["essence", "handbook"])
def test_a_pressed_run_under_the_grant_does_not_send_a_source_taken_away_while_it_waits(
    server: Any, sent: Sent, monkeypatch: pytest.MonkeyPatch, how: str, step: str
) -> None:
    core, base = server
    turn_on(base)
    cid, items = add(base, {NAME: TEXT, "排班.txt": PLAIN})
    drain(core)
    sent.clear()
    sids = [sid_of(item) for item in items.values()]
    _choose_while_it_waits(core, monkeypatch, step, lambda: take(server, how, cid, sid_of(items[NAME])))
    route = "/v1/essence" if step == "essence" else "/v1/library/handbook"
    if step == "essence":
        post(base, route, {"source_ids": sids, "standing": True})
    else:
        body = press(base, sids, standing=True)[1]
        end = time.time() + 20
        while (job := http("GET", f"{base}{route}/jobs/{body['job']['id']}")[1]["job"])["state"] == "RUNNING":
            assert time.time() < end
            time.sleep(0.02)
        assert how == "nothing" or (job["error"], job["uncertain"]) in GONE
    assert any(MARK in prompt for prompt in sent) is (how == "nothing")


@pytest.mark.parametrize("how", WAYS)
def test_the_growth_of_a_conversation_leaves_out_the_excerpt_of_a_source_taken_away_since(
    server: Any, sent: Sent, how: str
) -> None:
    core, base = server
    cid, items = add(base, {NAME: TEXT, "排班.txt": PLAIN})
    basis = [
        {"source_id": sid_of(items[name]), "title": title, "excerpt": text}
        for name, title, text in ((NAME, "定價", TEXT), ("排班.txt", "排班", PLAIN))
    ]
    core.growth.conversation_enabled = True
    take(server, how, cid, sid_of(items[NAME]))
    core.growth.from_conversation(
        thread_id="t", run_id="r", user_text="開店要注意什麼", assistant_text="先排班。", knowledge_basis=basis
    )
    assert sent and all("每個人每週都排兩天休息" in prompt for prompt in sent)
    assert any(MARK in prompt for prompt in sent) is (how == "nothing")


@pytest.mark.parametrize("how", WAYS)
@pytest.mark.parametrize("alone", [True, False], ids=["alone", "with another"])
def test_a_choice_made_while_an_organise_request_waits_for_the_lock_holds_for_it(
    server: Any, sent: Sent, monkeypatch: pytest.MonkeyPatch, how: str, alone: bool
) -> None:
    core, base = server
    turn_on(base)
    cid, items = add(base, {NAME: TEXT} if alone else {NAME: TEXT, "排班.txt": PLAIN})
    sid = sid_of(items[NAME])
    _choose_while_it_waits(core, monkeypatch, "organize", lambda: take(server, how, cid, sid))
    _asked(core, lambda: None)

    drain(core)

    asked = [prompt for prompt in sent if '"proposals"' in prompt]
    assert any(MARK in prompt for prompt in asked) is (how == "nothing")
    assert len(asked) == (0 if alone and how != "nothing" else 1)
    assert (sid in core.library_reorg.asked()) is (how == "nothing")
    rows = [json.loads(line) for line in core.auto_growth.file.read_text(encoding="utf-8").splitlines()]
    out = [r["id"] for r in rows if r["type"] == "send"]
    assert sorted(out) == sorted(r["id"] for r in rows if r["type"] == "settle")
    grant = core.auto_growth.grant()
    settled = sum(r["tokens"] for r in rows if r["type"] == "settle")
    assert core.auto_growth.used_tokens(grant) == settled == 1000 * len(sent)


@pytest.mark.parametrize("how", WAYS)
def test_a_region_name_suggested_for_a_source_taken_away_is_not_in_a_later_organise_request(
    server: Any, sent: Sent, how: str
) -> None:
    core, base = server
    cid, items = add(base, {NAME: TEXT})
    sid = sid_of(items[NAME])
    rows = core.library_reorg.catalogue([sid])
    core.library_reorg._write([{"source_id": sid, "new_region": "藍鯨學"}], rows, model="m")
    assert list(core.library_reorg.suggested_names().values()) == ["藍鯨學"]
    take(server, how, cid, sid)
    add(base, {"排班.txt": PLAIN})
    _organise(core, base, [])
    assert sent and any("藍鯨學" in prompt for prompt in sent) is (how == "nothing")


@pytest.mark.parametrize("how", WAYS)
@pytest.mark.parametrize("when", ["before the batch", "before its retry"])
def test_the_planned_region_names_are_not_shown_once_a_source_they_came_from_is_taken_away(
    server: Any, sent: Sent, monkeypatch: pytest.MonkeyPatch, how: str, when: str
) -> None:
    core, base = server
    monkeypatch.setattr(library_reorg, "BATCH_SIZE", 1)
    add(base, {"排班.txt": PLAIN})
    cid, items = add(base, {NAME: TEXT})
    qwen = core.router.providers["qwen"]
    real = qwen.generate_request
    batches: list[str] = []

    def answer(req: Any, model: str | None = None) -> Any:
        response = real(req, model)
        if "TITLES:" in req.prompt and "CATALOGUE" not in req.prompt:
            response.text = json.dumps({"regions": ["藍鯨學", "開店"]}, ensure_ascii=False)
            if when == "before the batch":
                take(server, how, cid, sid_of(items[NAME]))
        else:
            batches.append(req.prompt)
            response.text = '{"proposals": []}'
            if when == "before its retry" and len(batches) == 1:
                take(server, how, cid, sid_of(items[NAME]))
                response.text = "not json"
        return response

    qwen.generate_request = answer
    _organise(core, base, [])
    later = batches if when == "before the batch" else batches[1:]
    assert later and any("藍鯨學" in prompt for prompt in later) is (how == "nothing")
    assert core.library_jobs.list(1)[0]["state"] == "SUCCEEDED"


@pytest.mark.parametrize("how", WAYS)
@pytest.mark.parametrize("which", ["letter", "weekly"])
def test_the_letter_and_the_weekly_summary_do_not_name_what_was_taken_away(
    server: Any, sent: Sent, monkeypatch: pytest.MonkeyPatch, how: str, which: str
) -> None:
    _core, base = server
    start = datetime.now(timezone.utc)
    monkeypatch.setattr(changes, "_now", lambda: start.isoformat(timespec="seconds"))
    for reader in (letter, weekly):
        monkeypatch.setattr(reader, "_now", lambda: start + timedelta(seconds=2))
    cid, sid = _grown(server)
    add(base, {"排班.txt": PLAIN})
    take(server, how, cid, sid)
    sent.clear()
    if which == "letter":
        http("GET", f"{base}/v1/letter/today")
    else:
        post(base, "/v1/reviews/weekly", {})
    assert sent and all("排班" in prompt for prompt in sent)
    assert any(MARK in prompt for prompt in sent) is (how == "nothing")


def _pdf(pages: list[str]) -> bytes:
    from pypdf import PdfReader, PdfWriter

    out, whole = PdfWriter(), io.BytesIO()
    for n, text in enumerate(pages, 1):
        out.append(PdfReader(io.BytesIO(one_page(f"{text}) Tj 0 -40 Td ({n}"))))
    out.write(whole)
    return whole.getvalue()


BOOK = "book.pdf"
#: The Library drops the page numbers of a PDF and Google Drive keeps them, so the two texts differ.
NUMBERED = _pdf(["Blue whale pricing", "Ask the guest", "Write the price"])


def _older_pick(
    base: str,
    drive: FakeDrive,
    body: bytes = NUMBERED,
    size: str | None = None,
    mime: str = "application/pdf",
    name: str = BOOK,
) -> str:
    """A Drive import from before the SHA-256 of the original was kept."""
    real = DriveAdapter.to_envelope

    def older(self: DriveAdapter, fetched: Any) -> Any:
        envelope = real(self, fetched)
        envelope.metadata.pop("original_sha256")
        return envelope

    record = ConnectorCache.record

    def without_sha(self: ConnectorCache, file_id: str, entry: dict[str, Any]) -> Path:
        return record(self, file_id, {k: v for k, v in entry.items() if k != "picked_sha256"})

    drive.add(FILE, mime, body, name=name, **({"size": size} if size else {}))
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(DriveAdapter, "to_envelope", older)
        patch.setattr(ConnectorCache, "record", without_sha)
        return f"source.ingest.{pick(base)['run_id']}"


def _by_hand(base: str, body: bytes = NUMBERED, name: str = BOOK) -> tuple[str, str]:
    cid = post(base, "/v1/collections", {"name": "", "loose_is_new": True})[1]["collection"]["id"]
    assert put(base, cid, name, body)[0] == 201
    return cid, sid_of(by_path(post(base, f"/v1/collections/{cid}/inventory", {})[1]["collection"])[name])


def _take_book(server: Any, how: str, cid: str, sid: str) -> None:
    _core, base = server
    if how == "personal":
        assert post(base, f"/v1/collections/{cid}/confirm", {"routes": {BOOK: "personal"}})[0] == 200
    else:
        take(server, how, cid, sid)


@pytest.mark.parametrize("how", CHOICES)
@pytest.mark.parametrize("known", ["picked again", "never picked again"])
def test_a_choice_reaches_an_older_drive_copy_that_was_read_differently(
    server: Any, sent: Sent, drive: FakeDrive, how: str, known: str
) -> None:
    core, base = server
    old = _older_pick(base, drive, size=None if known == "picked again" else str(len(NUMBERED)))
    if known == "picked again":
        for _ in range(2):
            assert pick(base)["status"] == "UNCHANGED"
        rows = [r for r in core.library._stored_rows() if r.get("original_sha256")]
        assert [(r["v"], r["source_id"]) for r in rows] == [(2, old)]
    asked = len(drive.calls)
    cid, mine = _by_hand(base)
    assert core.library.content_hash(old) != core.library.content_hash(mine)
    assert reachable(core) == {old, mine}

    _take_book(server, how, cid, mine)

    assert reachable(core) == set() and core.library.taken_away([old, mine]) == {old, mine}
    start_again(core)
    assert reachable(core) == set() and len(drive.calls) == asked
    turn_on(base, include="all")
    drain(core)
    assert sent == []


#: Made-up PDFs, and the text the Drive reader got from each with two older pypdf versions.
READINGS = json.loads(
    (Path(__file__).parents[1] / "fixtures/pdf_text_by_pypdf_version.json").read_text(encoding="utf-8")
)
OLDER = ["6.16.1", "6.21.4"]


def _read_before(
    base: str, drive: FakeDrive, monkeypatch: pytest.MonkeyPatch, file: str, version: str
) -> tuple[bytes, str]:
    """The bytes of a made-up PDF, and the older Drive import that this pypdf version read."""
    body = base64.b64decode(READINGS[file]["pdf"])
    with monkeypatch.context() as before:
        before.setattr(adapter, "pdf_text", lambda _data: READINGS[file][version])
        return body, _older_pick(base, drive, body, size=str(len(body)))


@pytest.mark.parametrize("version", OLDER)
@pytest.mark.parametrize("file", ["zh-table", "heading-table"])
def test_a_choice_reaches_an_older_drive_copy_that_another_pypdf_read_with_other_spaces(
    server: Any, drive: FakeDrive, monkeypatch: pytest.MonkeyPatch, file: str, version: str
) -> None:
    core, base = server
    body, old = _read_before(base, drive, monkeypatch, file, version)
    cid, mine = _by_hand(base, body)
    assert reachable(core) == {old, mine}

    take(server, "deleted", cid, mine)

    assert reachable(core) == set() and core.library.taken_away([old, mine]) == {old, mine}


@pytest.mark.parametrize("how", CHOICES)
@pytest.mark.parametrize("version", OLDER)
@pytest.mark.parametrize("file", ["invoice", "stock", "roster", "guests", "lines"])
def test_a_choice_on_one_table_leaves_the_drive_import_of_another_table_in_use(
    server: Any, drive: FakeDrive, monkeypatch: pytest.MonkeyPatch, file: str, version: str, how: str
) -> None:
    """The two files have the same size and the same characters in order. Invoice: one pen at 23, twelve pens at 3.
    Stock: the row without a quantity is 鋼筆1 in one file and 墨水1 in the other. Roster: 陳美玉珍 has the early shift,
    or 陳美 has it and 玉珍 the late one. Guests and lines: the last word of line 1 starts line 2 in the other file."""
    core, base = server
    theirs, old = _read_before(base, drive, monkeypatch, f"{file}-b", version)
    body = base64.b64decode(READINGS[f"{file}-a"]["pdf"])
    assert len(body) == len(theirs)
    cid, mine = _by_hand(base, body)

    _take_book(server, how, cid, mine)

    assert reachable(core) == {old}


@pytest.mark.parametrize("mime, name", [("text/plain", "b.txt"), ("text/markdown", "b.md")])
def test_a_text_file_on_drive_is_a_copy_only_when_its_text_is_equal(
    server: Any, drive: FakeDrive, mime: str, name: str
) -> None:
    core, base = server
    here, there = "藍鯨價目表\n鋼筆 一支\n".encode(), "藍鯨價目表\n鋼筆\n一支\n".encode()
    old = _older_pick(base, drive, there, size=str(len(there)), mime=mime, name=name)
    cid, mine = _by_hand(base, here, "a" + name[1:])
    take(server, "deleted", cid, mine)
    assert len(here) == len(there) and reachable(core) == {old}


def test_without_its_kept_text_an_older_drive_copy_is_tied_by_equal_text_only(
    server: Any, drive: FakeDrive, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, base = server
    body, old = _read_before(base, drive, monkeypatch, "zh-table", "6.21.4")
    core.library._staged.file(old, "normalized.txt").unlink()
    cid, mine = _by_hand(base, body)
    take(server, "deleted", cid, mine)
    assert reachable(core) == {old}


@pytest.mark.parametrize("version", OLDER)
def test_an_older_drive_copy_with_a_space_that_this_pypdf_does_not_read_stays_in_use(
    server: Any, drive: FakeDrive, monkeypatch: pytest.MonkeyPatch, version: str
) -> None:
    """An accepted miss: 12 元 before and 12元 now look the same as one cell and two cells."""
    core, base = server
    body, old = _read_before(base, drive, monkeypatch, "zh-gaps", version)
    cid, mine = _by_hand(base, body)
    take(server, "deleted", cid, mine)
    assert reachable(core) == {old}


@pytest.mark.parametrize("known", ["picked again", "never picked again"])
def test_bytes_called_personal_before_the_older_drive_copy_was_known_to_hold_them_leave(
    server: Any, sent: Sent, drive: FakeDrive, known: str
) -> None:
    core, base = server
    old = _older_pick(base, drive, size=None if known == "picked again" else str(len(NUMBERED)))
    known_later, core.library.drive_original = core.library.drive_original, lambda _source, _shas: None
    cid, mine = _by_hand(base)
    _take_book(server, "personal", cid, mine)
    assert reachable(core) == {old}
    core.library.drive_original = known_later
    if known == "picked again":
        got = pick(base)
        assert (got["state"], got["active"]) == ("personal", False)
        assert core.library.withdrawn_ids(core.workspace_id) == {old, mine}
    assert reachable(core) == set()
    start_again(core)
    assert reachable(core) == set()


#: The file on the computer has Windows line ends, so its text is equal and its bytes are not.
WINDOWS = TEXT.replace("\n", "\r\n").encode()
GOOGLE_DOC = "application/vnd.google-apps.document"


@pytest.mark.parametrize("how", CHOICES)
@pytest.mark.parametrize("mime", ["text/plain", GOOGLE_DOC])
@pytest.mark.parametrize("known", ["picked again", "never picked again"])
def test_a_choice_reaches_an_older_drive_copy_of_equal_text_and_other_bytes(
    server: Any, sent: Sent, drive: FakeDrive, how: str, mime: str, known: str
) -> None:
    core, base = server
    _older_pick(base, drive, TEXT.encode(), mime=mime, name=NAME)
    cid, mine = _by_hand(base, WINDOWS, NAME)
    _cid, other = _by_hand(base, PLAIN.encode(), "排班.txt")
    if known == "picked again":
        assert pick(base)["status"] == "UNCHANGED"

    take(server, how, cid, mine)

    assert reachable(core) == {other}
    start_again(core)
    assert reachable(core) == {other}
    turn_on(base, include="all")
    drain(core)
    assert sent and not any(MARK in prompt for prompt in sent)


@pytest.mark.parametrize("mime", ["text/plain", GOOGLE_DOC])
@pytest.mark.parametrize("when", ["before 停用", "after 停用"])
def test_turning_on_again_brings_back_the_drive_copy_that_was_picked_again(
    server: Any, drive: FakeDrive, mime: str, when: str
) -> None:
    core, base = server
    old = _older_pick(base, drive, TEXT.encode(), mime=mime, name=NAME)
    cid, mine = _by_hand(base, WINDOWS, NAME)
    if when == "before 停用":
        pick(base)
    take(server, "off", cid, mine)
    if when == "after 停用":
        assert pick(base)["state"] == "off"
    assert reachable(core) == set()
    assert post(base, f"/v1/knowledge/{mine.removeprefix('source.ingest.')}/activate", {})[0] == 200
    assert reachable(core) == {old, mine}


@pytest.mark.parametrize("how", CHOICES)
def test_an_older_drive_copy_is_tied_to_every_file_that_matches_it(server: Any, drive: FakeDrive, how: str) -> None:
    """Two files from the computer have its text, and the choice is on the one added last."""
    core, base = server
    old = _older_pick(base, drive, TEXT.encode(), name=NAME, mime="text/plain")
    _by_hand(base, WINDOWS, NAME)
    cid, mine = _by_hand(base, TEXT.encode(), NAME)
    take(server, how, cid, mine)
    assert old not in reachable(core)


def _three(text: str) -> list[bytes]:
    """Three PDFs of other sizes with one text."""
    return [one_page(text) + f"\n% {page}\n".encode() for page in ("lease", "visa", "recipe")]


#: Scans of other pages: the only text in each is the line that the scanner app adds.
SCANS = SCAN, OTHER_SCAN, THIRD_SCAN = _three("Scanned with a phone app")
#: One document, saved three times.
SAVED = _three("Blue whale pricing asks the guest first what they want to pay")
#: The PDFs, and whether equal text makes them one file.
TEXTS = pytest.mark.parametrize("pdfs, one_file", [(SCANS, False), (SAVED, True)], ids=["thin text", "real text"])


@pytest.mark.parametrize("how", CHOICES)
@pytest.mark.parametrize("on_drive", [0, 1, 2], ids=["the same scan", "the other scan", "a third"])
@pytest.mark.parametrize("known", ["picked again", "never picked again"])
@TEXTS
def test_a_choice_on_one_scan_leaves_another_scan_with_the_same_thin_text_in_use(
    server: Any, drive: FakeDrive, how: str, on_drive: int, known: str, pdfs: list[bytes], one_file: bool
) -> None:
    core, base = server
    old = _older_pick(base, drive, pdfs[on_drive], size=str(len(pdfs[on_drive])), name="old.pdf")
    cid, mine = _by_hand(base, pdfs[0])
    _cid, other = _by_hand(base, pdfs[1], "visa.pdf")
    if known == "picked again":
        assert pick(base)["status"] == "UNCHANGED"
    assert reachable(core) == {old, mine, other}

    _take_book(server, how, cid, mine)

    # No dialog asks about Personal, so there equal text is enough while the bytes on Drive are unknown (ADR-175).
    left = {other} if one_file or not on_drive or how == "personal" else {old, other}
    assert reachable(core) == left
    start_again(core)
    assert reachable(core) == left
    if how == "off":
        core.library.set_off([other], True)
        assert post(base, f"/v1/knowledge/{mine.removeprefix('source.ingest.')}/activate", {})[0] == 200
        assert reachable(core) == {old, mine}


@pytest.mark.parametrize("how", CHOICES)
@TEXTS
def test_a_choice_on_one_scan_leaves_the_drive_import_of_another_scan_in_use(
    server: Any, drive: FakeDrive, how: str, pdfs: list[bytes], one_file: bool
) -> None:
    core, base = server
    old = _older_pick(base, drive, pdfs[2], size=str(len(pdfs[2])), name="old.pdf")
    _by_hand(base, pdfs[1], "visa.pdf")
    drive.add("1OtherScanOnDrive_00000000", "application/pdf", pdfs[1], name="visa on drive.pdf")
    assert pick(base)["status"] == "UNCHANGED"
    leaves = one_file or how == "personal"
    others = reachable(core) - ({old} if leaves else set())
    others.add(f"source.ingest.{pick(base, '1OtherScanOnDrive_00000000')['run_id']}")
    cid, mine = _by_hand(base, pdfs[0])

    _take_book(server, how, cid, mine)

    assert len(others) == (2 if leaves else 3) and reachable(core) == others


@TEXTS
def test_deleting_an_older_drive_file_itself_takes_each_file_with_its_real_text(
    server: Any, drive: FakeDrive, pdfs: list[bytes], one_file: bool
) -> None:
    core, base = server
    old = _older_pick(base, drive, pdfs[2], size=str(len(pdfs[2])), name="old.pdf")
    _cid, mine = _by_hand(base, pdfs[0])
    _cid, other = _by_hand(base, pdfs[1], "visa.pdf")
    take(server, "deleted", "", old)
    assert reachable(core) == (set() if one_file else {mine, other})


def test_a_second_pick_with_other_bytes_keeps_the_tie_of_the_first(server: Any, drive: FakeDrive) -> None:
    core, base = server
    old = _older_pick(base, drive)
    pick(base)
    drive.add(FILE, "application/pdf", NUMBERED + b"\n% saved again\n", name=BOOK)
    assert pick(base)["status"] == "UNCHANGED"
    cid, mine = _by_hand(base)
    take(server, "deleted", cid, mine)
    assert core.library.taken_away([old]) == {old} and reachable(core) == set()


def test_picking_again_a_drive_file_that_was_never_in_use_lists_nothing(
    server: Any, drive: FakeDrive, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its bytes are Personal, which only the pick can tell: the two texts differ and the import kept no size."""
    core, base = server
    cid, mine = _by_hand(base)
    _take_book(server, "personal", cid, mine)
    with monkeypatch.context() as stopped:
        stopped.setattr(gdrive, "_activate", lambda *_a: False)
        old = _older_pick(base, drive)
    rows = core.library._stored_rows()

    got = pick(base)

    assert (got["state"], got["active"]) == ("personal", False)
    assert core.library._stored_rows() == rows and core.library.list_sources() == []
    core.library.picked.clear()  # as after a restart
    start_again(core)
    assert old not in in_use(core) and core.library.list_sources() == []
    drive.add(FILE, "application/pdf", NUMBERED + b"\n% saved again\n", name=BOOK)
    assert pick(base)["state"] == "personal"
    core.library.picked.clear()
    start_again(core)
    assert old not in in_use(core) and core.library.list_sources() == []


def test_picking_again_a_drive_file_that_waited_takes_it_into_use_and_keeps_its_sha(
    server: Any, drive: FakeDrive, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, base = server
    with monkeypatch.context() as stopped:
        stopped.setattr(gdrive, "_activate", lambda *_a: False)
        old = _older_pick(base, drive)
    assert pick(base)["active"] is True
    core.library.picked.clear()  # as after a restart
    cid, mine = _by_hand(base)
    take(server, "deleted", cid, mine)
    assert reachable(core) == set() and core.library.taken_away([old]) == {old}


@pytest.mark.parametrize("code", ["PDF_INVALID", "PDF_TIMEOUT", "PDF_TOO_COMPLEX", "WORKER_FAILED"])
def test_a_held_pdf_that_breaks_the_reader_is_no_copy_and_stops_no_check(
    server: Any, drive: FakeDrive, monkeypatch: pytest.MonkeyPatch, code: str
) -> None:
    from sai.attachments import extract

    core, base = server
    old = _older_pick(base, drive, size=str(len(NUMBERED)))
    cid, mine = _by_hand(base)
    now, reads = 1000.0, list[int]()
    monkeypatch.setattr(adapter, "time", SimpleNamespace(monotonic=lambda: now), raising=False)

    def broken(*_a: Any) -> Any:
        reads.append(1)
        return {"ok": False, "code": code}, {}

    with monkeypatch.context() as m:
        m.setattr(extract, "run_pdf_worker", broken)
        _take_book(server, "deleted", cid, mine)
        assert reachable(core) == {old}
    # Each read that takes too long holds the Library for minutes, so one request never waits for a second one.
    assert len(reads) == 1 or code == "WORKER_FAILED"
    # A file the reader cannot read is not asked again. One that took too long is, after a pause.
    source, sha = core.library._staged.source(old), hashlib.sha256(NUMBERED).hexdigest()
    assert core.library.drive_original(source, [sha]) == ({sha} if code == "WORKER_FAILED" else set())
    now += extract.LIMITS.pdf_render_timeout_s
    assert core.library.drive_original(source, [sha]) == ({sha} if code in ("WORKER_FAILED", "PDF_TIMEOUT") else set())


def test_a_read_error_in_the_check_after_the_lock_wait_gives_the_reserved_tokens_back(
    server: Any, sent: Sent, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, base = server
    turn_on(base)
    add(base, {NAME: TEXT})
    reserve, rows = core.auto_growth.reserve, core.library._stored_rows
    failed: list[int] = []

    def held_once() -> Any:
        core.library._stored_rows = rows
        failed.append(1)
        raise PermissionError

    def then_held(item: Any, *args: Any, **kw: Any) -> Any:
        answer = reserve(item, *args, **kw)
        if item["step"] == "organize" and not failed:
            core.library._stored_rows = held_once
        return answer

    monkeypatch.setattr(core.auto_growth, "reserve", then_held)
    drain(core)
    assert failed and core.auto_growth.used_tokens(core.auto_growth.grant()) == 1000 * len(sent)


def test_a_file_of_the_same_size_with_other_text_is_not_a_copy_of_the_older_drive_file(
    server: Any, drive: FakeDrive
) -> None:
    core, base = server
    other = NUMBERED.replace(b"whale", b"shark")
    assert len(other) == len(NUMBERED) and other != NUMBERED
    old = _older_pick(base, drive, other, size=str(len(other)))
    cid, mine = _by_hand(base)
    _take_book(server, "deleted", cid, mine)
    assert reachable(core) == {old}


def test_a_held_file_that_is_locked_is_compared_the_next_time(
    server: Any, drive: FakeDrive, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, base = server
    old = _older_pick(base, drive, size=str(len(NUMBERED)))
    _cid, mine = _by_hand(base)
    blob = core.collections.blobs.blob_path(core.library.held(core.workspace_id)[mine.removeprefix("source.ingest.")])
    with monkeypatch.context() as held:
        _held_by_another_program(held, blob)
        core.library.whole_document(mine)
    assert set(core.library.whole_document(mine)) == {old, mine}


def test_the_stored_sha_changes_nothing_else_about_a_source(server: Any) -> None:
    core, base = server
    _cid, items = add(base, {NAME: TEXT})
    sid = sid_of(items[NAME])
    before = http("GET", f"{base}/v1/library/sources/{sid}")[1]["source"]

    def sha_rows() -> list[tuple[str, str]]:
        rows = core.library._stored_rows()
        return [(row["source_id"], row["original_sha256"]) for row in rows if row.get("original_sha256")]

    assert sha_rows() == []
    keep_original(core.library, sid, "a" * 64)
    keep_original(core.library, sid, "a" * 64)
    after = http("GET", f"{base}/v1/library/sources/{sid}")[1]["source"]
    assert sha_rows() == [(sid, "a" * 64)] and core.library.skipped_lines() == 0
    assert before == after


@pytest.mark.parametrize("asked", ["the version without a row", "the shown copy of the hidden version"])
def test_a_version_in_use_without_a_library_row_is_part_of_the_document(
    monkeypatch: pytest.MonkeyPatch, asked: str
) -> None:
    """Writing its row failed at the import, and it is linked only to a version whose file cannot be read."""
    core = _start()
    first_cid, first = _version(core, TEXT.encode())
    with monkeypatch.context() as broken:
        broken.setattr(core.library, "add", lambda *_a, **_kw: 1 / 0)
        broken.setattr(core.library, "on_promoted", lambda *_a, **_kw: [])
        _cid, second = _version(core, PLAIN.encode())
    copy = _version(core, TEXT.encode(), "別處/定價.txt")[1]
    assert _sid(second) in {s.id for s in core.knowledge.list_sources(scope_id=core.workspace_id)}
    assert _sid(second) not in core.library._current_map()
    whole = {_sid(run) for run in (first, second, copy)}
    assert set(core.library.whole_document(_sid(first))) == whole
    _forget(core)
    with monkeypatch.context() as held:
        _held_by_another_program(held, _path(core, first_cid))
        given = second if asked == "the version without a row" else copy
        assert set(core.library.whole_document(_sid(given))) == whole


def test_the_personal_choice_alone_takes_a_source_out_of_retrieval(
    server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The choice is about the bytes, so it holds before any row says that the source is withdrawn."""
    core, base = server
    _cid, items = add(base, {NAME: TEXT})
    sha = core.library.held(core.workspace_id)[items[NAME]["run_id"]]
    monkeypatch.setattr(core.library, "choices", lambda _ws: Choices({sha: "personal"}, {}, {}, {}))
    assert reachable(core) == set()
