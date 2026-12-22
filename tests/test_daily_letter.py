
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from sai import changes
from sai.changes import ChangeLogStore
from sai.knowledge.library_jobs import FAILED, PARTIAL, SUCCEEDED
from sai.runtime import letter as letter_mod
from sai.runtime.cognition_job import PHASE_SKIPPED, PHASE_SUCCEEDED, CognitionJobStore
from sai.runtime.context import ContextAssembler
from sai.runtime.core import SaiCore
from sai.runtime.letter import AnswerError, LetterStore, answer_question, confirmed_context, store_tally, today_letter
from sai.runtime.personal_context import PersonalContextStore, select_relevant_context
from tests.http_json import _call
from tests.test_reset_context_workspace import _serve
from tests.test_sync_call import returns_in_time, stuck_model

WS = "workspace.local-default"


class Writer:
    def __init__(self, answer):
        self.answer, self.calls = answer, []

    def __call__(self, system, prompt):
        self.calls.append(prompt)
        return self.answer, "" if self.answer else "provider_error", {"provider": "fake", "model": "m"}


def _change(kind=changes.SOURCE_IMPORTED, summary="Imported notes.md", tenant=WS, at=None):
    when = at or datetime.now(timezone.utc) - timedelta(minutes=5)
    return ChangeLogStore().append({"id": f"chg_{summary[:8]}{when.timestamp():.0f}", "tenant_id": tenant, "version": 1,
                                    "at": when.isoformat(timespec="seconds"), "kind": kind, "subject_kind": "source",
                                    "subject_id": "src1", "summary": summary, "refs": []})


def _letter(writer, **kw):
    return today_letter(tenant_id=WS, offset_minutes=kw.pop("offset", 0), writer=writer, context=kw.pop("context", []),
                        tally=kw.pop("tally", lambda since, until: {}),
                        now=kw.pop("now", datetime.now(timezone.utc) + timedelta(seconds=2)), **kw)


def _answer(row, extra=None):
    body = {"paragraphs": [[{"text": "讀了一份筆記。", "refs": [row["id"]]}, {"text": "沒有依據的一句。", "refs": ["nope"]}]],
            "insight": None, "questions": [{"text": "這份筆記屬於哪個主題？", "refs": [row["id"]]}]}
    return json.dumps({**body, **(extra or {})}, ensure_ascii=False)


def test_no_change_is_empty_with_no_model_call_and_nothing_stored():
    writer = Writer("{}")
    letter = _letter(writer)
    assert (letter["status"], letter["total"], letter["paragraphs"]) == ("empty", 0, [])
    assert writer.calls == [] and not LetterStore().path.exists()


def test_written_letter_keeps_only_sentences_with_a_real_basis_and_is_stored_once():
    row = _change()
    writer = Writer(_answer(row))
    first = _letter(writer)
    assert first["status"] == "written" and first["counts"] == {"source_imported": 1}
    assert [s["text"] for p in first["paragraphs"] for s in p] == ["讀了一份筆記。"]
    assert first["evidence"][row["id"]]["label"] == "Imported notes.md"
    assert first["questions"][0]["refs"] == [row["id"]]
    assert _letter(writer) == first and len(writer.calls) == 1
    assert "tenant_id" not in first


def test_letter_with_no_grounded_sentence_is_failed_not_invented():
    row = _change()
    bad = json.dumps({"paragraphs": [[{"text": "編的。", "refs": ["x"]}]]})
    letter = _letter(Writer(bad))
    assert letter["status"] == "failed" and letter["paragraphs"] == [] and letter["counts"] == {"source_imported": 1}
    assert row["id"]


def test_failed_call_is_stored_so_reload_does_not_pay_again_and_retry_calls_once_more():
    row = _change()
    broken = Writer(None)
    assert _letter(broken)["status"] == "failed"
    assert _letter(broken)["status"] == "failed" and len(broken.calls) == 1
    good = Writer(_answer(row))
    assert _letter(good, retry=True)["status"] == "written" and len(good.calls) == 1
    assert _letter(good, retry=True)["status"] == "written" and len(good.calls) == 1


def test_non_json_answer_is_failed():
    _change()
    assert _letter(Writer("好的，這是信"))["status"] == "failed"


def test_next_day_covers_only_changes_after_the_last_written_letter():
    first_row = _change(summary="first")
    _letter(Writer(_answer(first_row)))
    later = datetime.now(timezone.utc) + timedelta(days=1, seconds=2)
    assert _letter(Writer("{}"), now=later)["status"] == "empty"
    second = _change(summary="second", at=later + timedelta(minutes=30))
    letter = _letter(Writer(_answer(second)), now=later + timedelta(hours=1))
    assert letter["status"] == "written" and letter["total"] == 1


def test_today_is_the_local_day():
    row = _change()
    near_midnight = datetime.now(timezone.utc).replace(hour=20, minute=0, second=0)
    east = _letter(Writer(_answer(row)), offset=8 * 60, now=near_midnight)
    assert east["date"] == (near_midnight + timedelta(hours=8)).date().isoformat()
    west = _letter(Writer(_answer(row)), offset=0, now=near_midnight)
    assert west["date"] == near_midnight.date().isoformat()


def test_other_tenant_changes_do_not_count():
    _change(tenant="workspace.other")
    assert _letter(Writer("{}"))["status"] == "empty"


def test_secret_in_answer_is_scrubbed_before_storage():
    row = _change()
    secret = "sk-" + "a" * 40
    body = {"paragraphs": [[{"text": f"key {secret}", "refs": [row["id"]]}]]}
    _letter(Writer(json.dumps(body)))
    assert secret not in LetterStore().path.read_text("utf-8")


def test_context_is_offered_and_can_be_cited():
    row = _change()
    item = SimpleNamespace(id="pc_1", category="GOAL", title="跑半馬", content="年底前跑完")
    body = {"paragraphs": [[{"text": "你想跑半馬。", "refs": ["pc_1"]}]]}
    writer = Writer(json.dumps(body, ensure_ascii=False))
    letter = _letter(writer, context=[item])
    assert "pc_1" in writer.calls[0] and row["id"] in writer.calls[0]
    assert letter["evidence"]["pc_1"] == {"kind": "context", "label": "跑半馬", "category": "GOAL"}


def test_http_route_with_mock_provider_shows_counts_and_not_written(monkeypatch):
    _change()
    httpd, base = _serve(monkeypatch, SaiCore(prefer_mock=True, development_mode=True))
    try:
        status, body = _call("GET", f"{base}/v1/letter/today?tz_offset_minutes=480")
        assert status == 200 and body["letter"]["status"] == "failed" and body["letter"]["counts"] == {"source_imported": 1}
        assert body["letter"]["error"] and body["letter"]["paragraphs"] == []
        assert _call("GET", f"{base}/v1/letter/today?tz_offset_minutes=9999")[0] == 400
        assert _call("GET", f"{base}/v1/letter/today", origin="https://evil.example") == (
            403, {"ok": False, "error": "forbidden_origin"})
        assert _call("GET", f"{base}/v1/letter/today", origin=None)[0] == 403
    finally:
        httpd.shutdown()
    assert ChangeLogStore().query(tenant_id=WS)["counts"] == {"source_imported": 1}


def test_only_confirmed_context_reaches_the_prompt(tmp_path):
    from sai.runtime.letter import confirmed_context
    from sai.runtime.personal_context import PersonalContextStore

    store = PersonalContextStore(persist=False)
    mine = store.create(category="PREFERENCE", title="declared", content="x", workspace_id=WS)
    store.create(category="PREFERENCE", title="other tenant", content="y", workspace_id="workspace.other")
    candidate = store.create(category="PREFERENCE", title="guess", content="z", workspace_id=WS, origin="INFERRED")
    got = [i.id for i in confirmed_context(store, WS)]
    assert mine.id in got and candidate.id not in got and len(got) == 1


def test_newer_guesses_do_not_hide_confirmed_context():
    store = PersonalContextStore(persist=False)
    for n in range(letter_mod.MAX_CONTEXT):  # the store lists items of the same second in creation order
        store.create(category="GOAL", title=f"guess {n}", content="z", workspace_id=WS, origin="INFERRED")
    goal = store.create(category="GOAL", title="跑半馬", content="年底前跑完", workspace_id=WS)
    assert [i.id for i in confirmed_context(store, WS)] == [goal.id]
    for n in range(letter_mod.MAX_CONTEXT):
        store.create(category="GOAL", title=f"declared {n}", content="z", workspace_id=WS)
    assert len(confirmed_context(store, WS)) == letter_mod.MAX_CONTEXT


def _pc_change(subject_id, summary):
    return ChangeLogStore().append({"id": f"chg_{subject_id}", "tenant_id": WS, "version": 1,
                                    "at": (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat(timespec="seconds"),
                                    "kind": changes.PERSONAL_CONTEXT_CHANGED, "subject_kind": "personal_context",
                                    "subject_id": subject_id, "summary": summary, "refs": []})


def test_candidate_and_deleted_context_changes_count_but_never_reach_the_model_or_storage():
    kept = _pc_change("pc_ok", "Added GOAL: 跑半馬")
    _pc_change("pc_guess", "Added GOAL: 秘密猜測")
    _pc_change("pc_gone", "Deleted GOAL: 已刪標題")
    item = SimpleNamespace(id="pc_ok", category="GOAL", title="跑半馬", content="x")
    body = {"paragraphs": [[{"text": "你加了目標。", "refs": [kept["id"]]},
                            {"text": "有猜測。", "refs": ["chg_pc_guess"]}]]}
    writer = Writer(json.dumps(body, ensure_ascii=False))
    letter = _letter(writer, context=[item])
    assert "跑半馬" in writer.calls[0] and "秘密猜測" not in writer.calls[0] and "已刪標題" not in writer.calls[0]
    assert letter["counts"] == {"personal_context_changed": 3} and letter["total"] == 3
    assert [s["text"] for p in letter["paragraphs"] for s in p] == ["你加了目標。"]
    stored = LetterStore().path.read_text("utf-8")
    assert "秘密猜測" not in stored and "已刪標題" not in stored


def test_only_unconfirmed_context_changes_make_no_call():
    _pc_change("pc_guess", "Added GOAL: 猜測")
    writer = Writer("{}")
    letter = _letter(writer)
    assert (letter["status"], letter["total"]) == ("empty", 1) and writer.calls == []


def test_sentence_with_a_number_missing_from_its_evidence_is_dropped():
    row = _change(summary="Imported notes-2024.md")
    body = {"paragraphs": [[{"text": "讀了 notes-2024.md。", "refs": [row["id"]]},
                            {"text": "共讀了 37 份。", "refs": [row["id"]]}]]}
    letter = _letter(Writer(json.dumps(body, ensure_ascii=False)))
    assert [s["text"] for p in letter["paragraphs"] for s in p] == ["讀了 notes-2024.md。"]


def _decision(kind, subject_id, summary, minutes_ago):
    return ChangeLogStore().append({"id": f"chg_{kind}_{subject_id}", "tenant_id": WS, "version": 1,
                                    "at": (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).isoformat(timespec="seconds"),
                                    "kind": kind, "subject_kind": "concept", "subject_id": subject_id,
                                    "summary": summary, "refs": []})


def test_a_day_with_only_a_rejection_makes_no_call():
    _decision(changes.CONCEPT_REJECTED, "c_zed", "Rejected concept: 被拒的名字", 5)
    writer = Writer("{}")
    letter = _letter(writer)
    assert (letter["status"], letter["total"]) == ("empty", 1) and writer.calls == []


def test_a_rejected_name_is_gone_with_its_proposal_but_an_accepted_one_stays():
    _decision(changes.CONCEPT_CREATED, "c_zed", "New concept: 被拒的名字", 20)
    _decision(changes.CONCEPT_REJECTED, "c_zed", "Rejected concept: 被拒的名字", 5)
    kept = _decision(changes.CONCEPT_ACCEPTED, "c_ok", "Accepted concept: 採納的名字", 6)
    writer = Writer(json.dumps({"paragraphs": [[{"text": "採納了一個概念。", "refs": [kept["id"]]}]]}, ensure_ascii=False))
    letter = _letter(writer)
    assert "採納的名字" in writer.calls[0] and "被拒的名字" not in writer.calls[0]
    assert letter["total"] == 3 and "被拒的名字" not in LetterStore().path.read_text("utf-8")



FAR = "2999-01-01T00:00:00+00:00"
PAST = "2000-01-01T00:00:00+00:00"


def _core(library=None):
    return SimpleNamespace(library=library, cognition_jobs=CognitionJobStore(persist=False),
                           library_jobs=SimpleNamespace(list=lambda limit: []), workspace_id=WS)


def _contradiction(tmp_path):
    from sai.knowledge import contradictions
    from tests.knowledge.test_contradictions import _two

    library, store, _ids, x, y = _two(tmp_path)
    assert letter_mod._contradictions(library, "", FAR) == 0
    assert contradictions.record_local(library)["written"] == 2
    return library, store, x, y


def test_two_claims_that_counter_each_other_are_one_contradiction_in_the_window_only(tmp_path):
    library, _store, _x, _y = _contradiction(tmp_path)
    assert letter_mod._contradictions(library, "", FAR) == 1
    assert letter_mod._contradictions(library, FAR, FAR) == 0
    assert letter_mod._contradictions(library, "", PAST) == 0


def test_a_pair_that_counters_each_other_is_one_when_a_quote_also_supports_a_third_claim(tmp_path):
    from sai.knowledge import contradictions
    from tests.knowledge.test_contradictions import _claim, _two

    library, store, ids, _x, y = _two(tmp_path)
    _claim(store, ids[1], "老苔酵種的餵養時間", y.text)
    assert contradictions.record_local(library)["written"] == 2
    assert letter_mod._contradictions(library, "", FAR) == 1


def test_a_decided_contradiction_is_not_counted(tmp_path):
    library, store, x, y = _contradiction(tmp_path)
    store.act(x.id, "reject", x.version)
    assert letter_mod._contradictions(library, "", FAR) == 1
    store.act(y.id, "reject", y.version)
    assert letter_mod._contradictions(library, "", FAR) == 0


def test_another_tenants_claim_ops_are_not_read(tmp_path):
    library, store, _x, _y = _contradiction(tmp_path)
    lines = store.file.read_text("utf-8").replace(str(library.workspace_id), "workspace.other")
    store.file.write_text(lines, "utf-8")
    assert letter_mod._contradictions(library, "", FAR) == 0


def test_counts_reach_the_letter_but_claim_text_never_reaches_the_prompt_or_storage(tmp_path):
    library, _store, x, _y = _contradiction(tmp_path)
    row = _change()
    writer = Writer(_answer(row))
    letter = _letter(writer, tally=store_tally(_core(library)))
    assert letter["status"] == "written" and (letter["contradictions"], letter["background_jobs"]) == (1, 0)
    assert x.text not in writer.calls[0]
    assert x.text not in LetterStore().path.read_text("utf-8")


def test_contradiction_only_day_shows_the_number_with_no_model_call_and_nothing_stored(tmp_path):
    library, _store, _x, _y = _contradiction(tmp_path)
    ChangeLogStore().path.unlink()
    writer = Writer("{}")
    letter = _letter(writer, tally=store_tally(_core(library)))
    assert (letter["status"], letter["contradictions"]) == ("empty", 1) and writer.calls == []
    assert not LetterStore().path.exists()


def _job(store, run, phase=PHASE_SUCCEEDED, workspace=WS):
    job = store.enqueue(run_id=run, thread_id="t", workspace_id=workspace, universe_id="u", user_text="q", assistant_text="a")
    store.update_phase(job.id, "growth", status=phase)
    return store.mark_succeeded(job.id)


def _library_job(tmp_path, **router_kw):
    from tests.knowledge import test_library_jobs as lib

    router = lib.FakeRouter(**router_kw)
    jobs, reorg, _service, ids = lib._setup(tmp_path, router)
    router.reply = lib._reply(ids)
    return jobs, lib._job(jobs, reorg)[1]


def test_background_count_is_finished_work_of_this_workspace_in_the_window(tmp_path):
    chat = CognitionJobStore(persist=False)
    _job(chat, "did-work")
    _job(chat, "all-switched-off", phase=PHASE_SKIPPED)
    _job(chat, "other-workspace", workspace="workspace.other")
    chat.enqueue(run_id="still-pending", thread_id="t", workspace_id=WS, universe_id="u", user_text="q", assistant_text="a")
    jobs, job = _library_job(tmp_path)
    assert jobs.process(job["id"])["state"] == SUCCEEDED
    assert letter_mod._background_jobs(chat, jobs, WS, "", FAR) == 2
    assert letter_mod._background_jobs(chat, jobs, WS, FAR, FAR) == 0
    assert letter_mod._background_jobs(chat, jobs, WS, "", PAST) == 0
    assert not letter_mod._within("not a time", "", FAR)


def test_a_job_with_a_time_past_the_last_utc_moment_is_skipped_and_the_others_still_count():
    jobs = SimpleNamespace(list=lambda limit: [{"state": SUCCEEDED, "at": "9999-12-31T23:00:00-05:00"},
                                               {"state": SUCCEEDED, "at": PAST}])
    assert letter_mod._background_jobs(CognitionJobStore(persist=False), jobs, WS, "", FAR) == 1


@pytest.mark.parametrize("router_kw, state", [({"raises": RuntimeError("timeout")}, PARTIAL), ({"status": "error"}, FAILED)])
def test_a_library_job_that_did_not_succeed_is_not_counted(tmp_path, router_kw, state):
    chat = CognitionJobStore(persist=False)
    jobs, job = _library_job(tmp_path, **router_kw)
    assert letter_mod._background_jobs(chat, jobs, WS, "", FAR) == 0
    assert jobs.process(job["id"])["state"] == state
    assert letter_mod._background_jobs(chat, jobs, WS, "", FAR) == 0


def test_a_store_that_cannot_be_read_shows_no_number_and_the_letter_is_still_written():
    row = _change()

    def broken(limit):
        raise OSError("disk")

    core = SimpleNamespace(library=None, cognition_jobs=CognitionJobStore(persist=False),
                           library_jobs=SimpleNamespace(list=broken), workspace_id=WS)
    letter = _letter(Writer(_answer(row)), tally=store_tally(core))
    assert letter["status"] == "written" and letter["contradictions"] is None and letter["background_jobs"] is None




def _written():
    row = _change()
    return _letter(Writer(_answer(row)))


def _reply(store, letter, **kw):
    return answer_question(**{"tenant_id": WS, "date": letter["date"], "index": 0, "text": "放在跑步主題",
                              "context_store": store, **kw})


def _model_block(store):
    picked = select_relevant_context(store.list_active(workspace_id=WS), request_text="這份筆記屬於哪個主題 跑步")
    return ContextAssembler._format_personal_context(None, picked)


def test_an_answer_is_the_owners_own_statement_held_as_a_candidate_that_no_prompt_reads():
    letter = _written()
    store = PersonalContextStore(persist=False)
    after = _reply(store, letter)
    item = store.get(after["questions"][0]["context_id"])
    assert (item.lifecycle, item.origin, item.provenance, item.workspace_id) == (
        "CANDIDATE", "DECLARED", "explicit_user_statement", WS)
    assert item.metadata["letter_date"] == letter["date"]
    assert confirmed_context(store, WS) == [] and _model_block(store) == ""
    assert "放在跑步主題" not in LetterStore().path.read_text("utf-8")


def test_the_owner_reviews_the_question_with_the_answer_and_the_title_stays_the_question():
    letter = _written()
    store = PersonalContextStore(persist=False)
    item = store.get(_reply(store, letter)["questions"][0]["context_id"])
    question = letter["questions"][0]["text"]
    assert item.content == f"問：{question}／答：放在跑步主題"
    assert item.title == question


def test_a_confirmed_answer_reaches_the_model_as_the_owners_words_not_as_an_inference():
    letter = _written()
    store = PersonalContextStore(persist=False)
    item = store.confirm(_reply(store, letter)["questions"][0]["context_id"])
    assert [i.id for i in confirmed_context(store, WS)] == [item.id]
    block = _model_block(store)
    assert "放在跑步主題" in block and "Sai inferred" not in block


def test_the_stored_letter_remembers_the_answer_and_a_second_click_writes_nothing():
    letter = _written()
    store = PersonalContextStore(persist=False)
    first = _reply(store, letter)
    assert _reply(store, letter, text="另一個答案") == first
    assert len(store.list_active(workspace_id=WS)) == 1
    assert _letter(Writer("{}"))["questions"][0]["context_id"] == first["questions"][0]["context_id"]


@pytest.mark.parametrize("kw, code, status", [
    ({"text": "  "}, "answer_empty", 400), ({"text": "x" * 1001}, "answer_too_long", 400),
    ({"text": 123}, "answer_empty", 400), ({"text": ["放在跑步主題"]}, "answer_empty", 400), ({"text": None}, "answer_empty", 400),
    ({"index": 9}, "not_found", 404), ({"index": True}, "not_found", 404), ({"index": "0"}, "not_found", 404),
    ({"date": "1999-01-01"}, "not_found", 404), ({"tenant_id": "workspace.other"}, "not_found", 404),
])
def test_a_bad_answer_writes_nothing(kw, code, status):
    letter = _written()
    store = PersonalContextStore(persist=False)
    with pytest.raises(AnswerError) as err:
        _reply(store, letter, **kw)
    assert (err.value.code, err.value.status) == (code, status) and store.list_active(workspace_id=WS) == []


def test_a_secret_in_an_answer_is_scrubbed():
    secret = "sk-" + "a" * 40
    letter = _written()
    store = PersonalContextStore(persist=False)
    after = _reply(store, letter, text=f"key {secret}")
    assert secret not in store.get(after["questions"][0]["context_id"]).content


def test_http_answer_route_is_for_the_local_ui_only(monkeypatch):
    letter = _written()
    core = SaiCore(prefer_mock=True, development_mode=True)
    httpd, base = _serve(monkeypatch, core)
    body = {"date": letter["date"], "index": 0, "text": "放在跑步主題"}
    try:
        assert _call("POST", f"{base}/v1/letter/answer", body, origin="https://evil.example")[0] == 403
        assert core.personal_context.list_active(workspace_id=core.workspace_id) == []
        assert _call("POST", f"{base}/v1/letter/answer", {**body, "index": 7})[0] == 404
        status, got = _call("POST", f"{base}/v1/letter/answer", body)
        assert status == 200 and got["letter"]["questions"][0]["context_id"]
    finally:
        httpd.shutdown()


def test_a_stuck_model_fails_the_letter_at_the_deadline_and_a_retry_still_writes(monkeypatch):
    row = _change()
    core = SaiCore(prefer_mock=True, development_mode=True)
    httpd, base = _serve(monkeypatch, core)
    try:
        with stuck_model(monkeypatch) as stuck:
            core.router = stuck
            status, body = returns_in_time(lambda: _call("GET", f"{base}/v1/letter/today?tz_offset_minutes=0"))
    finally:
        httpd.shutdown()
    got = body["letter"]
    assert (status, got["status"], got["error"], got["paragraphs"]) == (200, "failed", "TIMEOUT", [])
    assert stuck.kwargs[0]["deadline_s"] == 0.2 and stuck.kwargs[0]["task_type"] == "daily_letter"
    assert _letter(Writer(_answer(row)), retry=True)["status"] == "written"


@pytest.mark.parametrize(
    "around, status",
    [
        ("%s\nNote: {done}.", "written"),
        ("<think>{draft}</think>%s", "written"),
        ('%s\nCorrection: {"paragraphs": []}', "failed"),
    ],
)
def test_a_letter_is_read_past_notes_and_reasoning_but_not_past_a_second_answer(around, status):
    row = _change()
    assert _letter(Writer(around % _answer(row)))["status"] == status
