"""Today's letter (sai/runtime/letter.py): counts from the change log, grounded sentences, one model call a day."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from sai import changes
from sai.changes import ChangeLogStore
from sai.runtime.core import SaiCore
from sai.runtime.letter import LetterStore, today_letter
from tests.test_excerpts_m2 import _call
from tests.test_reset_context_workspace import _serve

WS = "workspace.local-default"


class Writer:
    def __init__(self, answer):
        self.answer, self.calls = answer, []

    def __call__(self, system, prompt):
        self.calls.append(prompt)
        return self.answer, "" if self.answer else "provider_error", {"provider": "fake", "model": "m"}


def _change(kind=changes.SOURCE_IMPORTED, summary="Imported notes.md", tenant=WS, at=None):
    """A change row stamped explicitly, so a window edge never depends on the wall clock."""
    when = at or datetime.now(timezone.utc) - timedelta(minutes=5)
    return ChangeLogStore().append({"id": f"chg_{summary[:8]}{when.timestamp():.0f}", "tenant_id": tenant, "version": 1,
                                    "at": when.isoformat(timespec="seconds"), "kind": kind, "subject_kind": "source",
                                    "subject_id": "src1", "summary": summary, "refs": []})


def _letter(writer, **kw):
    return today_letter(tenant_id=WS, offset_minutes=kw.pop("offset", 0), writer=writer, context=kw.pop("context", []),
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
    assert ChangeLogStore().query()["counts"] == {"source_imported": 1}


def test_only_confirmed_context_reaches_the_prompt(tmp_path):
    from sai.runtime.letter import confirmed_context
    from sai.runtime.personal_context import PersonalContextStore

    store = PersonalContextStore(persist=False)
    mine = store.create(category="PREFERENCE", title="declared", content="x", workspace_id=WS)
    store.create(category="PREFERENCE", title="other tenant", content="y", workspace_id="workspace.other")
    candidate = store.create(category="PREFERENCE", title="guess", content="z", workspace_id=WS, origin="INFERRED")
    got = [i.id for i in confirmed_context(store, WS)]
    assert mine.id in got and candidate.id not in got and len(got) == 1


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
