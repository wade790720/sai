"""A handbook from several sources: written first, then every quote checked word for word (ADR-135).

Synthetic providers on a real router and a real HTTP server. No network, no keys, no paid calls.
"""

from __future__ import annotations

import json
import re
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from sai.jsonl_store import read_jsonl_safe
from sai.models.schema import ModelRequest, ModelResponse
from tests.knowledge import test_auto_growth as ag
from tests.knowledge.test_intake_collection import http, post
from tests.knowledge.test_lib_grant_chain_001 import Fake

server = ag.server  # the runtime fixture of test_auto_growth

HANDBOOK = "/v1/library/handbook"
#: A sentence of every source, after the source's title.
SAID = "這是一個可重複使用的原則"
IN_SOURCE = f"。{SAID}。"
ADDED = "這一段是寫的人自己加的提醒。"
FORGED = "這一段說來源講過一句它沒有講過的話。"
BODY = f"""# 店面手冊

先看原則，再看做法。

- 甲{SAID}。
- {FORGED}

## 怎麼做

{ADDED}
"""


class Writer(Fake):
    """Writes BODY, then answers the questions about it. `rules` maps words of a passage to its match entry."""

    def __init__(self, name: str = "qwen") -> None:
        super().__init__(name, "qwen-a")
        self.body = BODY
        self.rules: dict[str, dict[str, Any]] = {
            f"甲{SAID}": {"covers": "all", "quotes": [{"source": "S1", "quote": SAID}]},
        }
        self.questions = ["第一家店的押金談到多少？"]
        self.seen: list[tuple[str, ModelRequest]] = []
        self.errors: dict[str, str] = {}
        self.wait: Callable[[], Any] | None = None
        self.window: int | None = None

    def context_window(self, _model: str) -> int | None:
        return self.window

    def generate_request(self, req: ModelRequest, model: str | None = None) -> ModelResponse:
        purpose, system = req.metadata.get("purpose"), req.system or ""
        step = (
            "claims" if purpose == "essence"
            else "match" if '"passages"' in system
            else "review" if '"questions"' in system
            else "write"
        )  # fmt: skip
        self.seen.append((step, req))
        if self.wait:
            self.wait()
        code = self.errors.get(step)
        text = "" if code else getattr(self, step)(req.prompt)
        return ModelResponse(
            text=text, provider=self.name, model=model or "qwen-a", latency_ms=1.0, error=code, error_code=code,
            status="error" if code else "ok", usage={"input_tokens": 900, "output_tokens": 100},
        )  # fmt: skip

    def write(self, _prompt: str) -> str:
        return self.body

    def match(self, prompt: str) -> str:
        rows = []
        for pid, text in re.findall(r"^\[(p\d+)\]\n(.*?)(?=\n\n|\n[^\n]*\Z)", prompt, re.DOTALL | re.MULTILINE):
            entry = next((e for words, e in self.rules.items() if words in text), {"covers": "none", "quotes": []})
            rows.append({"id": pid, **entry})
        return json.dumps({"passages": rows}, ensure_ascii=False)

    def review(self, _prompt: str) -> str:
        return json.dumps({"questions": self.questions, "unused": [{"source": "S2", "reason": "講的是另一件事。"}]})

    def claims(self, prompt: str) -> str:
        sid = json.loads(next(line for line in prompt.splitlines() if line.startswith('{"id"')))["id"]
        logic = {
            "text": f"甲{SAID}",
            "source_ids": [sid],
            "kind": "stated",
            "support": [{"source_id": sid, "quote": SAID}],
        }
        return json.dumps({"summary": "", "logic": [logic], "stances": [], "conflicts": []}, ensure_ascii=False)

    @property
    def steps(self) -> list[str]:
        return [step for step, _request in self.seen]

    def prompt(self, step: str) -> str:
        return next(request.prompt for name, request in reversed(self.seen) if name == step)


@pytest.fixture
def shop(server):
    core, base, router = server
    writer = router.providers["qwen"] = Writer()
    sids = ag.import_files(base, {"a.html": "甲", "b.html": "乙"}, body=IN_SOURCE)
    return core, base, writer, sids


def imported(base: str, files: dict[str, str]) -> list[str]:
    """Markdown files, each its own import, with their line breaks."""
    ids: list[str] = []
    for name, text in files.items():
        cid = post(base, "/v1/collections", {"name": name})[1]["collection"]["id"]
        assert ag.put(base, cid, name, text.encode())[0] == 201
        post(base, f"/v1/collections/{cid}/inventory", {})
        ids += [f"source.ingest.{r}" for r in post(base, f"/v1/collections/{cid}/release", {})[1]["activated"]]
    assert len(ids) == len(files)
    return ids


def overview(base: str, sids: list[str], **more: str) -> dict[str, Any]:
    query = "&".join(f"{k}={v}" for k, v in {"source_ids": ",".join(sids), **more}.items())
    status, body = http("GET", f"{base}{HANDBOOK}?{query}")
    assert status == 200, body
    return body


def press(base: str, sids: list[str], **more: Any) -> tuple[int, dict[str, Any]]:
    shown = overview(base, sids)["preview"]
    consent = {k: shown[k] for k in ("purpose", "provider", "chain", "scope", "calls")}
    return post(base, HANDBOOK, {"source_ids": sids, "consent": consent, **more})


def wait(base: str, started: tuple[int, dict[str, Any]]) -> dict[str, Any]:
    status, body = started
    assert status == 202, body
    end = time.time() + 20
    while time.time() < end:
        job = http("GET", f"{base}{HANDBOOK}/jobs/{body['job']['id']}")[1]["job"]
        if job["state"] != "RUNNING":
            return job
        time.sleep(0.02)
    raise AssertionError(job)


def made(base: str, sids: list[str]) -> dict[str, Any]:
    job = wait(base, press(base, sids))
    assert job["state"] == "DONE", job
    status, body = http("GET", f"{base}{HANDBOOK}/{job['handbook_id']}")
    assert status == 200
    return body["handbook"]


def passage(book: dict[str, Any], words: str) -> dict[str, Any]:
    return next(p for p in book["passages"] if words in p["text"])


def rows(core: Any, name: str = "handbooks.jsonl") -> list[dict[str, Any]]:
    return read_jsonl_safe(Path(core.library.file).parent / name)[0]


def test_one_sentence_writes_it_and_every_passage_says_what_it_quotes(shop) -> None:
    core, base, writer, sids = shop

    book = made(base, sids)

    request = next(r for step, r in writer.seen if step == "write")
    ask = request.prompt.split("\n\n")[0]
    assert ask == "把這些來源整理成一份好讀的文件，用台灣的繁體中文寫。"
    assert all(word not in request.prompt.split("<")[0] for word in ("引用", "出處", "段落", "章節", "字數"))
    assert "Reply with JSON" not in request.system
    assert book["status"] == "COMPLETE" and book["version"] == 1 and book["body"].startswith("# 店面手冊")
    added = passage(book, ADDED)
    assert added["marks"] == ["sai"] and added["citations"] == []
    found = passage(book, f"甲{SAID}")["citations"][0]
    assert found["quote"] == f"{SAID}。" and found["source_id"] == sids[0], (
        "the quote gets the end mark of its sentence"
    )
    assert found["quote"] in found["context"] and set(found) == {
        "by", "source_id", "segment_id", "page", "quote", "context", "lead_in"}  # fmt: skip
    # The segment id opens the original passage (SAI-441), and that passage holds the quote.
    near = http("GET", f"{base}/v1/library/sources/{sids[0]}/passage?segment_id={found['segment_id']}")[1]["segments"]
    assert any(SAID in seg["text"] for seg in near if seg["id"] == found["segment_id"])
    assert {row["workspace_id"] for row in rows(core)} == {core.workspace_id} and {r["v"] for r in rows(core)} == {1}


def test_a_quote_the_source_does_not_hold_is_never_stored_as_a_source(shop) -> None:
    _core, base, writer, sids = shop
    forged = "這是一個可以重複使用的原則"  # one character more than the source
    writer.rules[FORGED] = {"covers": "all", "quotes": [{"source": "S1", "quote": forged}]}
    writer.rules[ADDED] = {"covers": "all", "quotes": [{"source": "S9", "quote": SAID}]}

    book = made(base, sids)

    kept = [c["quote"] for p in book["passages"] for c in p["citations"]]
    assert kept == [f"{SAID}。"]
    assert passage(book, ADDED)["marks"] == ["sai"], "a source that is not in the run is no source"
    assert "sai" in passage(book, FORGED)["marks"]
    assert {r["reason"] for r in book["quote_check"]["rejected"]} == {"not_verbatim", "unknown_source"}
    assert forged in {r["quote"] for r in book["quote_check"]["rejected"]}
    assert book["quote_check"]["verbatim"] == book["quote_check"]["total"] - len(book["quote_check"]["rejected"])


def test_every_source_is_cited_or_listed_with_the_reason(shop) -> None:
    _core, base, _writer, sids = shop
    book = made(base, sids)
    assert {s["id"]: s["cited"] for s in book["sources"]} == {sids[0]: 1, sids[1]: 0}
    assert [(n["id"], n["reason"], n["detail"]) for n in book["not_used"]] == [
        (sids[1], "no_passage", "講的是另一件事。")
    ]


def test_answers_are_used_in_the_next_run_and_marked_as_the_persons(shop) -> None:
    _core, base, writer, sids = shop
    first = made(base, sids)
    question = first["questions"][0]
    assert question["text"] == "第一家店的押金談到多少？"
    answer = "押金談到兩個月，簽約前一天才定下來。"
    status, body = post(
        base, f"{HANDBOOK}/{first['id']}/answers", {"answers": [{"question_id": question["id"], "text": answer}]}
    )
    assert status == 200 and body["handbook"]["replies"][0]["in_handbook"] is False

    writer.body = f"{BODY}\n押金談到兩個月。\n"
    writer.rules["押金談到兩個月"] = {"covers": "all", "quotes": [{"source": "A1", "quote": answer}]}
    second = made(base, sids)

    assert second["version"] == 2 and answer in writer.prompt("write")
    mine = passage(second, "押金談到兩個月")
    assert mine["marks"] == ["quotes_person"] and mine["citations"][0]["question_id"] == question["id"]
    assert second["answers"][0]["used"] == 1 and second["replies"][0]["in_handbook"] is True
    assert [v["version"] for v in overview(base, sids)["versions"]] == [1, 2]
    bad = {"answers": [{"question_id": "q_unknown", "text": "x"}]}
    assert post(base, f"{HANDBOOK}/{first['id']}/answers", bad)[0] == 404


def test_a_source_read_in_part_makes_the_handbook_partial(server) -> None:
    _core, base, router = server
    router.providers["qwen"] = Writer()
    sids = ag.import_files(base, {"a.html": "甲", "b.html": "乙"}, body=SAID + "。" + "這裡是很長的內文。" * 2_000)

    book = made(base, sids)

    assert book["status"] == "PARTIAL"
    assert {"code": "partly_read", "source_ids": sids} in book["reasons"]
    assert all(s["chars_read"] < s["chars_total"] and s["shown"] != "whole" for s in book["sources"])


def test_a_lost_check_leaves_its_passages_unchecked_and_the_complete_version_on_show(shop) -> None:
    _core, base, writer, sids = shop
    good = made(base, sids)
    writer.errors["match"] = "TIMEOUT"

    book = made(base, sids)

    assert book["status"] == "PARTIAL" and {"code": "passages_not_checked"} in book["reasons"]
    assert passage(book, ADDED)["marks"] == ["unchecked"]
    assert {n["reason"] for n in book["not_used"]} == {"not_checked"}
    shown = overview(base, sids)
    assert shown["handbook"]["id"] == good["id"] and shown["newer_partial"]["id"] == book["id"]
    assert shown["job"]["uncertain"] is True and shown["job"]["resumable"] is True


def test_a_run_without_a_body_stores_no_handbook_and_the_next_press_goes_on(shop) -> None:
    core, base, writer, sids = shop
    writer.errors["write"] = "TIMEOUT"
    job = wait(base, press(base, sids))
    assert (job["state"], job["error"], job["uncertain"], job["handbook_id"]) == ("FAILED", "TIMEOUT", True, None)
    assert not [r for r in rows(core) if r["type"] == "handbook"] and overview(base, sids)["handbook"] is None
    assert writer.steps == ["write"], "a request that may be charged is not sent again without the person"

    writer.errors = {"review": "PROVIDER_ERROR"}
    again = wait(base, press(base, sids))
    assert again["id"] == job["id"] and again["status"] == "PARTIAL"
    writer.errors, writer.seen = {}, []
    done = wait(base, press(base, sids))
    assert done["handbook_id"] == again["handbook_id"] and done["status"] == "COMPLETE"
    assert writer.steps == ["review"], "stored answers are used, not paid for again"
    assert overview(base, sids)["handbook"]["version"] == 1


def test_a_stopped_run_says_whether_the_next_press_goes_on_with_it(shop) -> None:
    """The interface compares the scope of the job with that of the plan, and says before the press what it would do."""
    _core, base, writer, sids = shop
    first = made(base, sids)
    writer.errors["review"] = "TIMEOUT"
    stopped = wait(base, press(base, sids))
    shown = overview(base, sids)
    assert shown["job"]["resumable"] is True and shown["job"]["scope"] == shown["preview"]["scope"]

    answer = {"question_id": first["questions"][0]["id"], "text": "兩個月。"}
    assert post(base, f"{HANDBOOK}/{first['id']}/answers", {"answers": [answer]})[0] == 200
    shown = overview(base, sids)
    assert shown["job"]["resumable"] is True and shown["job"]["scope"] != shown["preview"]["scope"]
    assert wait(base, press(base, sids))["id"] != stopped["id"]


def test_the_end_of_a_run_names_its_target_whether_or_not_a_handbook_was_stored(shop) -> None:
    """The interface opens the region page from this id; an id of a stored handbook says nothing about the region."""
    core, base, writer, sids = shop
    writer.errors["write"] = "TIMEOUT"
    wait(base, press(base, sids))
    writer.errors = {}
    wait(base, press(base, sids))
    until = time.time() + 20
    while len(ends := [e["safe_metadata"] for e in core.job_events() if e["safe_metadata"]["job"] == "handbook"]) < 2:
        assert time.time() < until
        time.sleep(0.02)
    assert [e["result"] for e in ends] == ["failed", "done"]
    assert [e["open"] for e in ends] == [{"view": "handbook", "id": f"sources:{','.join(sorted(sids))}"}] * 2


def test_a_cut_off_answer_is_no_handbook(shop, monkeypatch) -> None:
    core, base, writer, sids = shop
    whole = writer.generate_request

    def cut(req: ModelRequest, model: str | None = None) -> ModelResponse:
        response = whole(req, model)
        response.truncated = True
        return response

    monkeypatch.setattr(writer, "generate_request", cut)
    job = wait(base, press(base, sids))
    assert (job["state"], job["error"]) == ("FAILED", "cut_off")
    assert not [r for r in rows(core) if r["type"] == "handbook"]


def test_a_second_press_joins_the_run_and_a_restart_shows_it_cut_off(shop) -> None:
    from sai.runtime import handbook

    core, base, writer, sids = shop
    gate = threading.Event()
    writer.wait = lambda: gate.wait(20)
    first = press(base, sids)
    second = press(base, sids)
    assert second[1]["job"]["id"] == first[1]["job"]["id"]
    job_id = first[1]["job"]["id"]
    while not writer.seen:
        time.sleep(0.01)
    handbook._LIVE.discard(job_id)  # as a new process sees the file
    cut_off = http("GET", f"{base}{HANDBOOK}/jobs/{job_id}")[1]["job"]
    handbook._LIVE.add(job_id)
    assert (cut_off["state"], cut_off["uncertain"], cut_off["resumable"]) == ("INTERRUPTED", True, True)
    gate.set()
    assert wait(base, first)["state"] == "DONE"
    assert writer.steps.count("write") == 1
    assert len([r for r in rows(core) if r["type"] == "handbook"]) == 1


def test_claims_are_updated_and_the_saved_essence_stays(shop) -> None:
    from sai.knowledge.claims import ClaimStore
    from sai.runtime import essence

    core, base, _writer, sids = shop
    key = "sources:" + ",".join(sorted(sids))
    old = {"key": key, "saved_at": "2026-11-01T00:00:00+00:00", "result": {"ok": True, "logic": [], "stances": []}}
    file = Path(core.library.file).parent / "essence.jsonl"
    assert file == essence._file(core)
    file.write_text(json.dumps(old, ensure_ascii=False) + "\n", encoding="utf-8")
    before = file.read_bytes()
    assert essence.saved(core, {"source_ids": sids}) is not None

    book = made(base, sids)

    assert book["claims"] == 1
    assert [c.text for c in ClaimStore.for_library(core.library).list()] == [f"甲{SAID}"]
    assert file.read_bytes() == before and essence.saved(core, {"source_ids": sids}) is not None


def test_a_handbook_is_never_a_source(shop) -> None:
    core, base, writer, sids = shop
    before = {s["id"] for s in core.library.list_sources()}
    queued = dict(core.auto_growth.queue().items)
    made(base, sids)
    made(base, sids)
    assert {s["id"] for s in core.library.list_sources()} == before
    assert core.auto_growth.queue().items == queued
    assert ADDED not in writer.prompt("write") and ADDED not in writer.prompt("claims")
    # What chat retrieval and growth read is the knowledge store and the claims; neither holds the handbook's words.
    held = [seg.text for source in core.knowledge.list_sources(scope_id=core.workspace_id)
            for seg in core.knowledge.get_segments(source.id, scope_id=core.workspace_id)]  # fmt: skip
    assert held and not [text for text in held if ADDED in text]
    retriever = core.assembler.knowledge_retriever
    for words in (ADDED, SAID):
        found = retriever.retrieve(request_text=words, workspace_id=core.workspace_id)
        assert ADDED not in str(found)
    assert found, "the sources themselves are found"


def test_what_a_run_refuses_before_it_sends(shop) -> None:
    _core, base, writer, sids = shop
    assert post(base, HANDBOOK, {"source_ids": sids})[1]["error"] == "consent_required"
    assert post(base, HANDBOOK, {})[1]["error"] == "target_required"
    assert post(base, HANDBOOK, {"source_ids": sids[:1]})[1]["error"] == "too_few_sources"
    assert post(base, HANDBOOK, {"source_ids": [sids[0], "nope"]})[0] == 404
    assert post(base, HANDBOOK, {"region_id": "dom_nope"})[0] == 404
    assert http("GET", f"{base}{HANDBOOK}?region_id=dom_nope")[0] == 404
    shown = overview(base, sids)["preview"]
    consent = {k: shown[k] for k in ("purpose", "provider", "chain", "scope", "calls")}
    changed = post(base, HANDBOOK, {"source_ids": sids, "consent": {**consent, "scope": "0"}})
    assert changed[0] == 409 and changed[1]["reason"] == "scope_changed"
    assert post(base, HANDBOOK, {"source_ids": sids, "standing": True}) == (409, {"ok": False, "error": "standing_off"})
    assert http("GET", f"{base}{HANDBOOK}/jobs/nope")[0] == 404 and http("GET", f"{base}{HANDBOOK}/nope")[0] == 404
    assert writer.seen == []


def test_the_standing_grant_runs_it_and_counts_every_request(server) -> None:
    core, base, router = server
    grant = ag.turn_on(base, include="new")
    sids = ag.import_files(base, {"a.html": "甲", "b.html": "乙"}, body=IN_SOURCE)
    writer = router.providers["qwen"] = Writer()
    job = wait(base, press(base, sids, standing=True))
    assert job["state"] == "DONE" and job["status"] == "COMPLETE", job
    assert ag.shown(base)["grant"]["used_tokens"] == 1000 * len(writer.seen)
    writer.errors["write"] = "TIMEOUT"
    lost = wait(base, press(base, sids, standing=True))
    assert lost["error"] == "TIMEOUT"
    items = [i for i in core.auto_growth.queue().items.values() if i["step"] == "handbook"]
    assert [i["state"] for i in items] == ["uncertain"]
    assert grant["id"] == core.auto_growth.grant()["id"]


def test_rows_of_another_workspace_or_version_are_not_read(shop) -> None:
    core, base, _writer, sids = shop
    book = made(base, sids)
    file = Path(core.library.file).parent / "handbooks.jsonl"
    row = next(r for r in rows(core) if r["type"] == "handbook")
    with file.open("a", encoding="utf-8") as out:
        for extra in ({"workspace_id": "workspace.other", "id": "hb_other"}, {"v": 99, "id": "hb_future"}):
            out.write(json.dumps({**row, **extra}, ensure_ascii=False) + "\n")
    assert http("GET", f"{base}{HANDBOOK}/hb_other")[0] == 404
    assert http("GET", f"{base}{HANDBOOK}/hb_future")[0] == 404
    assert http("GET", f"{base}{HANDBOOK}/{book['id']}")[0] == 200


def grown(base: str, titles: str = "甲乙", size: int = 3_000) -> list[str]:
    """Sources too long for a small model: `size` sentences each."""
    files = {f"{n}.html": title for n, title in enumerate(titles)}
    return ag.import_files(base, files, body=IN_SOURCE + "這裡是很長的內文。" * size)


def stored_job(base: str, sids: list[str]) -> dict[str, Any]:
    return overview(base, sids)["job"]


def test_the_reading_size_is_part_of_the_consent(server) -> None:
    _core, base, router = server
    writer = router.providers["qwen"] = Writer()
    writer.window = 400_000
    sids = grown(base)
    shown = overview(base, sids)["preview"]
    assert {s["shown"] for s in shown["sources"]} == {"whole"}
    consent = {k: shown[k] for k in ("purpose", "provider", "chain", "scope", "calls")}
    writer.window = None
    refused = post(base, HANDBOOK, {"source_ids": sids, "consent": consent})
    assert refused[0] == 409 and refused[1]["reason"] == "scope_changed" and writer.seen == []


@pytest.mark.parametrize("failed", ["write", "match"])
def test_a_smaller_model_begins_a_new_run_at_its_own_size(server, failed: str) -> None:
    _core, base, router = server
    writer = router.providers["qwen"] = Writer()
    writer.window, writer.errors = 400_000, {failed: "INVALID_REQUEST"}
    sids = grown(base)
    first = wait(base, press(base, sids))
    writer.window, writer.errors, writer.seen = 32_000, {}, []

    done = wait(base, press(base, sids))

    assert done["id"] != first["id"] and done["state"] == "DONE"
    read = sum(s["chars_read"] for s in overview(base, sids)["preview"]["sources"])
    assert read <= 12_000 and all(len(r.prompt) < 20_000 for _step, r in writer.seen)
    assert writer.steps[0] == "write", "the body was written from another reading, so it is written again"


def test_a_new_size_that_changes_no_request_pays_nothing_twice(shop) -> None:
    _core, base, writer, sids = shop
    writer.window, writer.errors = 400_000, {"review": "INVALID_REQUEST"}
    first = wait(base, press(base, sids))
    writer.window, writer.errors, writer.seen = 200_000, {}, []

    done = wait(base, press(base, sids))

    assert done["id"] != first["id"] and done["status"] == "COMPLETE" and writer.steps == ["review"]


def test_another_provider_never_goes_on_with_a_run(shop) -> None:
    core, base, writer, sids = shop
    writer.errors = {"match": "INVALID_REQUEST"}
    first = wait(base, press(base, sids))
    other = core.router.providers["local_openai_compatible"] = Writer("local_openai_compatible")
    core.library_reorg.route = lambda: ("local_openai_compatible", "other-1")

    done = wait(base, press(base, sids))

    assert done["id"] != first["id"] and done["provider"] == "local_openai_compatible"
    assert other.steps[0] == "write" and "match" in other.steps


def test_the_person_can_leave_a_stuck_run_and_start_over(shop) -> None:
    _core, base, writer, sids = shop
    writer.errors = {"match": "INVALID_REQUEST"}
    first = wait(base, press(base, sids))
    assert wait(base, press(base, sids))["id"] == first["id"], "the same run goes on"
    writer.errors, writer.seen = {}, []
    writer.body = BODY + "\n新的一段話。\n"

    done = wait(base, press(base, sids, restart=True))

    assert done["id"] != first["id"] and done["status"] == "COMPLETE"
    assert "新的一段話" in overview(base, sids)["handbook"]["body"]
    assert writer.steps == ["write", "match", "review"], "the claims do not depend on the body and were paid for"


def test_the_claims_are_paid_for_once_while_the_sources_are_the_same(shop) -> None:
    _core, base, writer, sids = shop
    first = made(base, sids)
    question = first["questions"][0]["id"]
    post(base, f"{HANDBOOK}/{first['id']}/answers", {"answers": [{"question_id": question, "text": "兩個月。"}]})
    writer.seen = []

    second = made(base, sids)

    assert (second["version"], second["claims"], writer.steps) == (2, 1, ["write", "match", "review"])
    writer.seen = []
    shown = overview(base, sids, subject="rent")["preview"]
    consent = {k: shown[k] for k in ("purpose", "provider", "chain", "scope", "calls")}
    wait(base, post(base, HANDBOOK, {"source_ids": sids, "subject": "rent", "consent": consent}))
    assert "claims" in writer.steps, "the subject is part of what the claims are made from"


def test_the_claims_are_read_again_when_a_model_reads_more_of_the_sources(server) -> None:
    _core, base, router = server
    writer = router.providers["qwen"] = Writer()
    sids = grown(base)
    wait(base, press(base, sids))
    small = len(writer.prompt("claims"))
    writer.seen = []
    wait(base, press(base, sids))
    assert "claims" not in writer.steps, "the same reading is paid for once"
    writer.window, writer.seen = 400_000, []

    wait(base, press(base, sids))

    assert writer.steps.count("claims") == 1 and len(writer.prompt("claims")) > 5 * small
    writer.seen = []
    wait(base, press(base, sids))
    assert "claims" not in writer.steps


def test_the_wish_to_start_over_holds_until_a_body_is_written(shop) -> None:
    _core, base, writer, sids = shop
    writer.window, writer.errors = 400_000, {"match": "INVALID_REQUEST"}
    wait(base, press(base, sids))
    writer.errors = {"write": "TIMEOUT"}
    wait(base, press(base, sids, restart=True))
    writer.window, writer.errors, writer.seen = 200_000, {}, []

    done = wait(base, press(base, sids))

    assert done["status"] == "COMPLETE" and writer.steps[0] == "write", "not the body the person had left"


def two_services(server) -> tuple[Any, str, Writer, Writer, list[str]]:
    """Without a grant a run goes to `other`; the grant of ag.turn_on goes to qwen, the first in the Settings order."""
    core, base, router = server
    sids = grown(base)
    writer = router.providers["qwen"] = Writer()
    other = router.providers["local_openai_compatible"] = Writer("local_openai_compatible")
    core.library_reorg.route = lambda: ("local_openai_compatible", "other-1")
    return core, base, writer, other, sids


def test_the_plan_under_the_grant_names_the_service_that_will_answer(server, monkeypatch) -> None:
    """A run stopped at one service and the grant names another: only then can the page say that a new version comes."""
    core, base, writer, other, sids = two_services(server)
    other.errors = {"match": "INVALID_REQUEST"}
    first = wait(base, press(base, sids))
    assert first["provider"] == "local_openai_compatible" and first["resumable"]
    ag.turn_on(base, include="new")

    page = overview(base, sids)
    assert page["preview"]["provider"] == "qwen"
    assert (page["standing"]["on"], page["standing"]["paused"]) == (True, False)
    done = wait(base, press(base, sids, standing=True))
    assert done["id"] != first["id"] and done["provider"] == "qwen" and writer.steps[0] == "write"

    active = core.library._active_ids
    monkeypatch.setattr(core.library, "_active_ids", lambda: active() - {sids[0]})
    page = overview(base, sids)
    assert page["standing"] is None, "the grant covers active sources only, so this run asks for a consent"
    assert page["preview"]["provider"] == "local_openai_compatible"


def test_a_standing_run_that_differs_from_the_shown_plan_is_refused(server) -> None:
    _core, base, router = server
    ag.turn_on(base, include="new")
    writer = router.providers["qwen"] = Writer()
    writer.window = 400_000
    sids = grown(base)
    shown = overview(base, sids)["preview"]
    consent = {k: shown[k] for k in ("purpose", "provider", "chain", "scope", "calls")}
    writer.window = None

    refused = post(base, HANDBOOK, {"source_ids": sids, "standing": True, "consent": consent})
    unseen = post(base, HANDBOOK, {"source_ids": sids, "standing": True})

    assert refused[0] == 409 and refused[1]["error"] == "consent_mismatch" and refused[1]["reason"] == "scope_changed"
    assert unseen[0] == 400 and unseen[1]["error"] == "consent_required"
    assert writer.seen == []


@pytest.mark.parametrize(
    "url,local",
    [("http://127.0.0.1:11434/v1", True), ("http://localhost:1/v1", True), ("http://[::1]:1/v1", True),
     ("http://192.168.1.20:11434/v1", False), ("https://models.example.com/v1", False), ("http://local/v1", False), (None, False)],
)  # fmt: skip
def test_the_host_says_whether_the_text_stays_here(server, url: str | None, local: bool) -> None:
    core, base, router = server
    sids = ag.import_files(base, {"a.html": "甲", "b.html": "乙"}, body=IN_SOURCE)
    for name in ("local_openai_compatible", "qwen"):  # whatever the service is called
        router.providers[name].base_url = url
        core.library_reorg.route = lambda name=name: (name, "m")
        assert overview(base, sids)["preview"]["local"] is local


def test_a_standing_run_reads_the_size_of_the_grants_model(server) -> None:
    _core, base, writer, other, sids = two_services(server)
    ag.turn_on(base, include="new")
    other.window = 400_000
    assert "whole" not in {s["shown"] for s in overview(base, sids)["preview"]["sources"]}

    job = wait(base, press(base, sids, standing=True))

    assert job["provider"] == "qwen" and other.seen == []
    assert len(writer.prompt("write")) < 20_000


def test_a_last_row_that_is_not_written_does_not_lock_the_target(shop, monkeypatch) -> None:
    from sai.runtime import handbook_store

    _core, base, writer, sids = shop
    real = handbook_store.append

    def full(library: Any, name: str, row: dict[str, Any]) -> dict[str, Any]:
        if name == handbook_store.JOBS and row.get("state") == "DONE":
            raise OSError("disk full")
        return real(library, name, row)

    monkeypatch.setattr(handbook_store, "append", full)
    job = wait(base, press(base, sids))
    assert (job["state"], job["resumable"]) == ("INTERRUPTED", True)
    monkeypatch.setattr(handbook_store, "append", real)
    writer.seen = []
    done = wait(base, press(base, sids))
    assert (done["id"], done["state"]) == (job["id"], "DONE") and writer.seen == []


def leave_out(writer: Writer, words: str) -> Callable[[str], str]:
    whole = writer.match

    def answer(prompt: str) -> str:
        rows = json.loads(whole(prompt))["passages"]
        gone = [m[1] for m in re.finditer(r"^\[(p\d+)\]\n(.*)$", prompt, re.MULTILINE) if words in m[2]]
        return json.dumps({"passages": [r for r in rows if r["id"] not in gone] or [{"id": "p0"}]})

    return answer


def test_a_passage_left_out_twice_is_asked_for_alone_at_the_next_press(shop, monkeypatch) -> None:
    _core, base, writer, sids = shop
    monkeypatch.setattr(writer, "match", leave_out(writer, ADDED))
    job = wait(base, press(base, sids))
    assert writer.steps.count("match") == 2 and (job["status"], job["resumable"]) == ("PARTIAL", True)
    assert job["lost"] == [{"step": "again:1", "reason": "left_out"}] and job["uncertain"] is False
    assert passage(overview(base, sids)["handbook"], ADDED)["marks"] == ["unchecked"]
    monkeypatch.undo()
    writer.seen = []

    done = wait(base, press(base, sids))

    assert (done["id"], done["status"], writer.steps) == (job["id"], "COMPLETE", ["match"])
    asked = re.findall(r"^\[p\d+\]\n(.*)$", writer.prompt("match"), re.MULTILINE)
    assert asked == [ADDED]
    assert passage(overview(base, sids)["handbook"], ADDED)["marks"] == ["sai"]


def test_a_refused_quote_is_asked_for_once_more(shop, monkeypatch) -> None:
    _core, base, writer, sids = shop
    good = {"covers": "all", "quotes": [{"source": "S1", "quote": SAID}]}
    bad = {"covers": "all", "quotes": [{"source": "S1", "quote": "來源沒有講過的一句話。"}]}
    whole = writer.match

    def twice(prompt: str) -> str:
        writer.rules[FORGED] = good if writer.steps.count("match") == 2 else bad
        return whole(prompt)

    monkeypatch.setattr(writer, "match", twice)
    book = made(base, sids)
    assert writer.steps.count("match") == 2
    assert (
        passage(book, FORGED)["marks"] == ["quotes_source"]
        and book["quote_check"]["rejected"][0]["reason"] == "not_verbatim"
    )


def test_an_unusable_check_leaves_nothing_marked_as_a_source(shop, monkeypatch) -> None:
    core, base, writer, sids = shop
    monkeypatch.setattr(writer, "match", lambda _prompt: '{"passages": [{"id": "p3", "covers": "all", "quotes"')
    book = made(base, sids)
    content = [p for p in book["passages"] if p["kind"] != "heading"]
    assert {tuple(p["marks"]) for p in content} == {("unchecked",)} and not [c for p in content for c in p["citations"]]
    assert book["status"] == "PARTIAL"
    calls = rows(core, "handbook_jobs.jsonl")[-1]["calls"]
    assert all(c["unusable"] for c in calls if c["step"] == "match") and writer.steps.count("match") >= 2


@pytest.mark.parametrize("step", ["match", "claims"])
def test_a_lost_step_names_the_cap_of_the_grant(server, monkeypatch, step: str) -> None:
    from sai.knowledge.auto_growth_guard import Stopped

    core, base, router = server
    sids = ag.import_files(base, {"a.html": "甲", "b.html": "乙"}, body=IN_SOURCE)
    writer = router.providers["qwen"] = Writer()
    real = core.router.generate_request

    def capped(request: ModelRequest, **kwargs: Any) -> ModelResponse:
        if step == ("claims" if request.metadata.get("purpose") == "essence" else writer.steps and "match"):
            raise Stopped("token_budget")
        return real(request, **kwargs)

    monkeypatch.setattr(core.router, "generate_request", capped)
    job = wait(base, press(base, sids))
    assert "token_budget" in {row["reason"] for row in job["lost"] if row["step"].startswith(step)}
    assert job["uncertain"] is False


@pytest.mark.parametrize("step", ["match", "claims"])
def test_an_unknown_outcome_may_have_been_charged(shop, step: str) -> None:
    _core, base, writer, sids = shop
    writer.errors[step] = "UNKNOWN"
    job = wait(base, press(base, sids))
    assert job["uncertain"] is True and "UNKNOWN" in {row["reason"] for row in job["lost"]}


def test_sources_that_changed_before_the_first_request_stop_the_run(shop, monkeypatch) -> None:
    from sai.runtime import handbook

    _core, base, writer, sids = shop
    shown = overview(base, sids)["preview"]
    consent = {k: shown[k] for k in ("purpose", "provider", "chain", "scope", "calls")}
    real, reads = handbook._read, []

    def changed(*args: Any) -> list[dict[str, Any]]:
        reads.append(1)
        return [{**s, "content_hash": s["content_hash"] if len(reads) == 1 else "new"} for s in real(*args)]

    monkeypatch.setattr(handbook, "_read", changed)
    job = wait(base, post(base, HANDBOOK, {"source_ids": sids, "consent": consent}))
    assert (job["state"], job["error"], writer.seen) == ("FAILED", "source_changed", [])


def test_a_second_copy_of_a_document_is_listed(server) -> None:
    _core, base, router = server
    router.providers["qwen"] = Writer()
    sids = ag.import_files(base, {"a.html": "甲", "b.html": "乙", "c.html": "甲"}, body=IN_SOURCE)
    book = made(base, sids)
    copies = [n["id"] for n in book["not_used"] if n["reason"] == "same_document"]
    assert len(book["sources"]) == 2 and len(copies) == 1 and copies[0] in (sids[0], sids[2])


def test_another_origin_gets_nothing(shop) -> None:
    _core, base, writer, sids = shop
    away = {"Origin": "https://elsewhere.example", "Content-Type": "application/json"}
    for method, path, body in (
        ("GET", f"{HANDBOOK}?source_ids={','.join(sids)}", b""),
        ("POST", HANDBOOK, json.dumps({"source_ids": sids}).encode()),
    ):
        status, answer = http(method, base + path, body, away)
        assert (status, answer) == (403, {"ok": False, "error": "forbidden_origin"})
    assert writer.seen == []


def test_nothing_of_a_deleted_source_is_served(server) -> None:
    core, base, router = server
    writer = router.providers["qwen"] = Writer()
    sids = ag.import_files(base, {"a.html": "甲店", "b.html": "乙店", "c.html": "丙店"}, body=IN_SOURCE)
    head = {sid: f"Alpha Idea {t}店 。" for sid, t in zip(sids, "甲乙丙")}
    writer.body = (
        "# 店面手冊\n\n## 甲的部分\n\n甲說的話。\n\n## 乙的部分\n\n乙說的話。\n\n甲乙都說的話。\n\n錯認甲的話。\n"
    )
    quote = {n: {"source": f"S{n}", "quote": head[sid]} for n, sid in enumerate(sids, 1)}
    writer.rules = {
        "甲說的話": {"covers": "all", "quotes": [quote[1]]},
        "乙說的話": {"covers": "all", "quotes": [quote[2]]},
        "甲乙都說的話": {"covers": "all", "quotes": [quote[1], quote[2]]},
        "錯認甲的話": {"covers": "all", "quotes": [{"source": "S1", "quote": "Alpha Idea 甲店 改過的句子。"}]},
    }
    book = made(base, sids)
    assert passage(book, "甲說的話")["marks"] == ["quotes_source"], book["quote_check"]
    question = book["questions"][0]
    post(base, f"{HANDBOOK}/{book['id']}/answers", {"answers": [{"question_id": question["id"], "text": "兩個月。"}]})

    status, _out = post(base, f"/v1/library/sources/{sids[0]}/delete", {"confirm": True})
    assert status == 200

    for left in (http("GET", f"{base}{HANDBOOK}/{book['id']}")[1]["handbook"], overview(base, sids)["handbook"]):
        said = {p["id"]: (p["marks"], p["text"], p["citations"]) for p in left["passages"]}
        gone = [
            p["id"] for p in book["passages"] if any(w in p["text"] for w in ("甲的部分", "甲說", "甲乙都", "錯認甲"))
        ]
        assert len(gone) == 4 and all(said[pid] == (["removed"], "", []) for pid in gone)
        assert left["body"] == "# 店面手冊\n\n## 乙的部分\n\n乙說的話。"
        assert (left["stale"], left["stale_reason"], left["questions"]) == (True, "source_removed", [])
        assert left["sources"][0]["title"] is None and left["sources"][0]["available"] is False
        assert left["replies"][0]["text"] == "兩個月。"
        assert "甲" not in json.dumps({k: v for k, v in left.items() if k != "replies"}, ensure_ascii=False)
    # The same target is made again from what is left, with the person's answers.
    again = made(base, sids)
    assert again["version"] == 2 and [s["id"] for s in again["sources"]] == sids[1:]
    assert again["answers"][0]["text"] == "兩個月。" and "Alpha Idea 甲" not in writer.prompt("write")
    core.library.restore(sids[0], withdrawn_for="deleted", reason="restored")
    assert passage(http("GET", f"{base}{HANDBOOK}/{book['id']}")[1]["handbook"], "甲說的話")["citations"]


GONE = "甲店的押金是用三張支票分期付清的"
KEPT = "乙店的月租每年都會調漲一次"


@pytest.mark.parametrize(
    ("extra", "rule", "stays"),
    [
        (f"{GONE}。", None, False),  # the match says none: marked as Sai's
        (f"聽人說過，{GONE[2:]}，很省力。", None, False),  # a part of the sentence
        ("**甲店**的押金是用三張支票，分期付清的。", None, False),  # other marks around the same words
        (f"{KEPT}。{GONE}。", {"covers": "part", "quotes": [{"source": "S2", "quote": f"{KEPT}。"}]}, False),
        (f"## {GONE}\n\n{KEPT}。", None, False),  # a heading over a passage that stays
        (f"|{GONE}|年|\n|---|---|\n|{KEPT}|一|", None, False),  # the first row of a table
        ("改寫過的一段話。", {"covers": "all", "quotes": [{"source": "S2", "quote": f"{GONE}。"}]}, True),
        ("改寫過的一段話。", {"covers": "all", "quotes": [{"source": "S7", "quote": f"{GONE}。"}]}, True),
        (f"{GONE}。", {"covers": "all", "quotes": [{"source": "S7", "quote": f"{GONE}。"}]}, False),
        ("*主要參考《甲》《乙》*", None, False),  # the title of the deleted source
        (f"{SAID}，大家都這樣說。", None, True),  # words a source that is left has too
        ("押金要先談清楚，這是我的提醒。", None, True),
    ],
)
def test_copied_words_of_a_deleted_source_are_not_served(
    server, monkeypatch, extra: str, rule: dict[str, Any] | None, stays: bool
) -> None:
    from sai.runtime import handbook

    core, base, router = server
    writer = router.providers["qwen"] = Writer()
    first = ag.import_files(base, {"a.html": "甲"}, body=f"{IN_SOURCE}{GONE}。")
    sids = first + ag.import_files(base, {"b.html": "乙", "c.html": "丙"}, body=f"{IN_SOURCE}{KEPT}。")
    writer.body = f"# 手冊\n\n開頭的一段話。\n\n{extra}\n"
    writer.rules = {extra.split("\n")[0]: rule} if rule else {}
    writer.questions = [f"{GONE}，後來呢？"]
    book = made(base, sids)
    post(base, f"{HANDBOOK}/{book['id']}/answers",
         {"answers": [{"question_id": book["questions"][0]["id"], "text": "後來就搬走了。"}]})  # fmt: skip
    assert extra.split("\n")[0] in book["body"]

    assert core.library.delete(sids[0])
    left = http("GET", f"{base}{HANDBOOK}/{book['id']}")[1]["handbook"]

    assert GONE[2:] not in json.dumps(left, ensure_ascii=False).replace("，", "").replace("*", "")
    assert (extra.split("\n")[0] in left["body"]) is stays and "開頭的一段話" in left["body"]
    assert left["replies"][0]["text"] == "後來就搬走了。" and left["quote_check"]["rejected"] == []
    # A deleted source whose text cannot be read is a source nothing can be checked against.
    real = type(core.library).segments
    monkeypatch.setattr(type(core.library), "segments", lambda lib, sid: [] if sid == sids[0] else real(lib, sid))
    cut = handbook.by_id(core, book["id"])
    assert cut and cut["body"] == ""


@pytest.mark.parametrize(
    ("title", "text", "extra", "quote", "stays"),
    [
        ("原子習慣", "每天進步一點點就好。", "原子習慣這本書說，押金要先談。", None, False),
        ("原子習慣", "每天進步一點點就好。", "**原子習慣**：押金要先談。", None, False),
        ("原子習慣", "每天進步一點點就好。", f"出自原子習慣。{KEPT}。", f"{KEPT}。", False),
        ("Atomic Habits", "Get better every day.", "As atomic habits puts it, start small.", None, False),
        # Under 4 characters or 2 words a title is an ordinary word: only in quotation marks is it the title.
        ("談判", "每天進步一點點就好。", "談判之前，押金要先談。", None, True),
        ("談判", "每天進步一點點就好。", "《談判》說，押金要先談。", None, False),
        ("Focus", "Get better every day.", "Focus on the deposit first.", None, True),
        ("Focus", "Get better every day.", 'As "focus" puts it, start small.', None, False),
        # A source that is left has these words too.
        ("調漲一次", "每天進步一點點就好。", "調漲一次之前，押金要先談。", None, True),
        # Ordinary wording of the deleted source, in a passage that quotes a source that is left.
        ("甲", "這件事沒有想像中那麼簡單，押金要先談。", f"{KEPT}，這件事沒有想像中那麼簡單。", f"{KEPT}。", True),
        ("甲", "At the end of the day you pay.", f"At the end of the day, {KEPT}。", f"{KEPT}。", True),
        ("甲", "這件事沒有想像中那麼簡單，押金要先談。", "這件事沒有想像中那麼簡單。", None, False),
    ],
)
def test_the_title_and_the_ordinary_words_of_a_deleted_source(
    server, title: str, text: str, extra: str, quote: str | None, stays: bool
) -> None:
    core, base, router = server
    writer = router.providers["qwen"] = Writer()
    sids = imported(base, {f"{title}.md": f"# {title}\n\n{text}", "b.md": f"{KEPT}。", "c.md": "第三份來源的一句話。"})
    writer.body = f"# 手冊\n\n開頭的一段話。\n\n{extra}\n"
    writer.rules = {extra: {"covers": "part", "quotes": [{"source": "S2", "quote": quote}]}} if quote else {}
    book = made(base, sids)
    assert book["sources"][0]["title"] == title
    assert passage(book, extra)["marks"] == (["quotes_source", "sai"] if quote else ["sai"])

    assert core.library.delete(sids[0])

    left = http("GET", f"{base}{HANDBOOK}/{book['id']}")[1]["handbook"]
    assert (extra in left["body"]) is stays and "開頭的一段話" in left["body"]


def test_a_question_keeps_its_mark_over_the_route(server) -> None:
    _core, base, router = server
    writer = router.providers["qwen"] = Writer()
    sids = imported(base, {"a.md": "月租可以降到 38,000 元 ？", "b.md": f"{KEPT}。"})
    said = "月租可以降到 38,000 元。"
    writer.body = f"# 手冊\n\n{said}\n"
    writer.rules = {said: {"covers": "all", "quotes": [{"source": "S1", "quote": "月租可以降到 38,000 元"}]}}
    found = passage(made(base, sids), said)
    assert [c["quote"] for c in found["citations"]] == ["月租可以降到 38,000 元 ？"]
    assert found["marks"] == ["quotes_source", "sai"], "the source asks what the passage states"


@pytest.mark.parametrize("line", ["#1 的店面才是好方法。", "#先降價 是一個好方法。"])
def test_half_a_sentence_after_a_number_sign_is_refused_over_the_route(server, line: str) -> None:
    _core, base, router = server
    writer = router.providers["qwen"] = Writer()
    sids = imported(base, {"a.md": f"今年的店面月租我絕對不認為會是\n{line}", "b.md": f"{KEPT}。"})
    said = "這是一個好方法。"
    writer.body = f"# 手冊\n\n{said}\n"
    writer.rules = {said: {"covers": "all", "quotes": [{"source": "S1", "quote": line}]}}
    book = made(base, sids)
    found = passage(book, said)
    assert (found["marks"], found["citations"]) == (["sai"], [])
    assert {r["reason"] for r in book["quote_check"]["rejected"]} == {"cut_out"}


def test_a_source_deleted_during_a_run_is_not_sent_again(shop) -> None:
    core, base, writer, sids = shop
    writer.wait = lambda: core.library.delete(sids[0])
    job = wait(base, press(base, sids))
    assert writer.steps == ["write"] and "source_deleted" in {row["reason"] for row in job["lost"]}
    assert all(p["marks"] in (["sai"], ["removed"]) for p in
               http("GET", f"{base}{HANDBOOK}/{job['handbook_id']}")[1]["handbook"]["passages"])  # fmt: skip


def test_a_handbook_call_has_its_own_timeout(shop) -> None:
    import yaml

    from sai.models.provider_chain import LIBRARY_USES
    from sai.models.routing import ModelRouter
    from sai.runtime import handbook, refine

    shipped = yaml.safe_load((Path(__file__).parents[2] / "config/models.yaml").read_text(encoding="utf-8"))
    router = ModelRouter(config=shipped)
    assert router.library_call_timeout_seconds(handbook.TASK) == 900 and handbook.TASK in LIBRARY_USES
    assert router.library_call_timeout_seconds(refine.PURPOSE) == 300
    core, base, writer, sids = shop
    real, tasks = core.router.generate_request, []

    def noted(request: ModelRequest, **kwargs: Any) -> ModelResponse:
        tasks.append(kwargs.get("task_type"))
        return real(request, **kwargs)

    core.router.generate_request = noted
    made(base, sids)
    assert tasks[:3] == [handbook.TASK] * 3 and handbook.MANY_PASSAGES == 145 and writer.steps[0] == "write"
