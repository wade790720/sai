"""A field the answer carries is the same after it is saved and after a retried send replays it."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from sai.runtime import turn_record
from sai.runtime.schema import SaiResponse

pytestmark = pytest.mark.quick

_NOTICE = {"mode": "lexical", "reason": "timeout"}
_SET = {
    "truncated": True,
    "citations": [{"cite_id": "S1"}],
    "candidates_used": ["c1"],
    "read_sources": [{"kind": "web"}],
    "attachment_reads": [{"kind": "pdf"}],
    "about_you_used": {"count": 1},
    "portrait_used": {"version": 2},
    "retrieval": _NOTICE,
    "source_mix": {"total": 1},
    "follow_ups": ["next?"],
    "relate": {"ran": True},
    "discovery": [{"id": "d1"}],
    "model_switches": [{"from": "a"}],
    "research": {"id": "r1"},
    "error_code": "TIMEOUT",
    "stopped": True,
}


def _replay(response: SaiResponse) -> SaiResponse:
    saved = turn_record.saved_metadata(response, key=None, post_turn="inline", keep_job_inputs=False)
    return turn_record.replayed_response(SimpleNamespace(run_id=response.run_id, content=response.text, metadata=saved))


def test_every_listed_field_survives_save_and_replay() -> None:
    assert set(_SET) == set(turn_record._ALWAYS) | set(turn_record._WHEN_SET)
    first = SaiResponse(run_id="run_1", text="answer", status="degraded", metadata={**_SET, "usage": {"total": 9}})

    again = _replay(first)

    assert again.metadata == _SET
    assert (again.run_id, again.text, again.status, again.degraded) == ("run_1", "answer", "degraded", True)


def test_an_empty_answer_replays_with_empty_receipts_and_nothing_else() -> None:
    again = _replay(SaiResponse(run_id="run_2", text="", status="ok", metadata={"follow_ups": [], "relate": None}))

    assert again.metadata == {
        "truncated": False,
        "citations": [],
        "candidates_used": [],
        "read_sources": [],
        "attachment_reads": [],
    }


def test_a_full_retrieval_trace_is_kept_as_the_notice_a_person_sees() -> None:
    trace = {"mode": "lexical", "reason": "timeout", "char_budget": 4000, "matched_sources": ["s1"]}
    assert turn_record.kept_when_set({"retrieval": trace}) == {"retrieval": _NOTICE}
    assert turn_record.kept_when_set({"retrieval": {"mode": "hybrid"}}) == {}


def test_job_inputs_are_stored_only_for_a_keyed_turn_that_queues_a_job() -> None:
    response = SaiResponse(
        run_id="run_3", text="a", status="ok", provider="alpha", metadata={"knowledge_basis": [{"source_id": "s1"}]}
    )
    key = {"client_turn_id": "turn-key-1", "turn_id": "turn_1", "turn_fingerprint": "f"}

    saved = turn_record.saved_metadata(response, key=key, post_turn="async", keep_job_inputs=True)

    assert saved["client_turn_id"] == "turn-key-1" and saved["turn_id"] == "turn_1"
    assert saved["post_turn"] == "async"
    assert saved["post_turn_basis"] == [{"source_id": "s1"}] and saved["post_turn_provider"] == "alpha"
    assert "turn_fingerprint" not in saved
