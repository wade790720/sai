"""Candidate recall traceability without granting a proposal source authority."""

from sai.runtime.candidate_recall import RecalledCandidate
from sai.runtime.conversation import ConversationStore
from sai.runtime.schema import SaiRequest
from tests.isolation import isolated_core


def test_recalled_candidate_is_traced_and_survives_replay(tmp_path, monkeypatch):
    core = isolated_core(tmp_path)
    core.conversations = ConversationStore(persist=True, persist_dir=tmp_path / "conversations")
    candidate = RecalledCandidate(
        id="cand_test", kind="CONCEPT", status="CANDIDATE", title="Loss Aversion",
        excerpt="A hypothesis, not a source", score=3.0,
    )
    monkeypatch.setattr(core.growth, "recall", lambda _text: [candidate])
    # RUNTIME-ANSWER-THEN-RELATE-001: PERSONAL ('for me'), so Candidates are recalled.
    request = SaiRequest(input="Explain loss aversion for me")

    response, thread = core.chat(request, async_cognition=True, client_turn_id="ctid_candidate-0001")
    expected = [{"id": "cand_test", "kind": "CONCEPT", "status": "CANDIDATE"}]
    assert response.status in ("ok", "degraded")  # the isolated mock may be a fallback
    assert response.run.candidates_used == expected
    assert response.metadata["candidates_used"] == expected
    assert response.metadata["citations"] == []
    assert response.run.citation_catalog == []
    assert response.run.knowledge_used == []

    saved = core.conversations.list_messages(thread["id"])[-1]
    assert saved.metadata["candidates_used"] == expected
    replay, _ = core.chat(request, async_cognition=True, client_turn_id="ctid_candidate-0001")
    assert replay.metadata["turn"]["replayed"] is True
    assert replay.metadata["candidates_used"] == expected
    assert replay.metadata["citations"] == []
    # A WORLD question leaves Candidates out (architect decision 5).
    assert core.handle(SaiRequest(input="Explain loss aversion")).run.candidates_used == []


def test_no_recalled_candidate_has_empty_trace(tmp_path, monkeypatch):
    core = isolated_core(tmp_path)
    monkeypatch.setattr(core.growth, "recall", lambda _text: [])
    response = core.handle(SaiRequest(input="Hello"))
    assert response.metadata["candidates_used"] == []
    assert response.run.candidates_used == []
