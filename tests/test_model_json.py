"""SAI-620 S14 and S15: every pipeline reads the JSON of a model answer the same way."""

from __future__ import annotations

import json
from pathlib import Path

from sai.attachments import vision
from sai.cognition.growth_engine import parse_proposal
from sai.model_json import first_object, without_reasoning
from sai.models.schema import ModelResponse
from sai.runtime import essence, refine, research, support, understand

TRAILING = '{"concepts": []}\nNo new concepts {none}.'


class _Router:
    def generate_request(self, *_a: object, **_k: object) -> ModelResponse:
        return ModelResponse(text=TRAILING, provider="fake", model="fake-1")


def test_text_after_the_object_is_ignored_in_all_five(tmp_path: Path) -> None:
    run = research.new_run(
        workspace_id="workspace.local-default",
        thread_id=None,
        client_turn_id="turn_json0001",
        sai_run_id="run",
        trigger_origin="USER_TYPED",
        ui_mode=False,
        request_text="q",
    )
    coord = research.ResearchCoordinator(
        research.ResearchStore(persist=True, persist_dir=tmp_path),
        run,
        router=_Router(),
        provider_hint=None,
        allow_fallback=True,
        emit=lambda *_a, **_k: None,
    )
    assert coord.call("plan", "sys", "prompt", structured=True) == {"concepts": []}
    assert parse_proposal(TRAILING) == {"concepts": []}
    assert understand.answer_ok("map:0", TRAILING)
    assert refine.answer_ok('{"sections": [], "key_points": []}\nNo new concepts {none}.')
    assert essence.summary_of('{"summary": "One line."}\nNo new concepts {none}.') == "One line."


def test_too_deep_or_no_object_is_none() -> None:
    assert first_object('{"a":' * 3000) is None
    assert first_object("[" * 40 + "]" * 40) is None
    assert first_object("no json here") is None
    assert first_object('Sure: {"pairs": []} and also {"pairs": [1]}') == {"pairs": []}
    assert first_object('{"pairs": [] trailing') is None


def test_string_path_reads_a_verdicts_object_with_inner_objects() -> None:
    raw = '{"verdicts": [{"q": 1, "verdict": "ALLOW"}, {"q": 2, "verdict": "REJECT"}], "note": "x"}'
    assert research._json_objects(raw) == [
        {"verdicts": [{"q": 1, "verdict": "ALLOW"}, {"q": 2, "verdict": "REJECT"}], "note": "x"}
    ]
    assert research.parse_verdicts(raw, 2) == [True, False]


def test_deep_nesting_in_the_string_path_does_not_raise() -> None:
    assert research.parse_verdicts('{"a":' * 3000, 2) is None


LEDGER_FINAL = {"entries": [{"claim": "c", "source": "S1", "quote": "q", "relation": "CHALLENGES"}]}


def test_a_think_block_is_not_the_answer() -> None:
    ledger = (
        '<think>Draft {"entries": [{"claim": "c", "source": "S1", "quote": "q", "relation": "SUPPORTS"}]}'
        " but the quote says the opposite.</think>"
        '{"entries": [{"claim": "c", "source": "S1", "quote": "q", "relation": "CHALLENGES"}]}'
    )
    assert first_object(ledger) == LEDGER_FINAL
    assert research.wants_web(first_object('<think>{"web": true}? Not asked.</think>{"web": false}')) is False
    assert essence.summary_of('<think>{"summary": "draft"}</think>{"summary": "final"}') == "final"
    assert parse_proposal('<think>{"note": 1}</think>{"concepts": [{"name": "x"}]}') == {"concepts": [{"name": "x"}]}
    plan = research.clean_plan(
        first_object('<THINK>{"note": 1}</THINK>{"research_question": "real", "subquestions": ["a"]}'), "typed"
    )
    assert plan["research_question"] == "real"
    assert first_object('<think>{"note": 1}</think>\n{"verdicts": ["ALLOW"]}') == {"verdicts": ["ALLOW"]}


def test_an_unclosed_think_block_at_the_start_leaves_nothing() -> None:
    assert without_reasoning('  <think>{"web": true} and then the answer was cut off') == ""
    assert first_object('<THINK>{"web": true}') is None


TAG_IN_HEADING = '{"sections": [{"heading": "What the <think> tag does", "segment": "s1"}], "key_points": []}'
TAGS_IN_SUMMARY = "Qwen wraps reasoning in <think> and </think> tags before it answers."


def test_a_tag_inside_the_answer_is_the_answers_own_text() -> None:
    assert first_object(TAG_IN_HEADING) == json.loads(TAG_IN_HEADING)
    assert refine.answer_ok(TAG_IN_HEADING)
    assert essence.summary_of(json.dumps({"summary": TAGS_IN_SUMMARY})) == TAGS_IN_SUMMARY
    labels = '{"labels": [{"id": "c1", "label": "ENTAILED", "why": "<think>"}]}'
    assert support.parse_labels(labels, {"c1"}) == {"c1": "ENTAILED"}
    proposal = '{"concepts": [{"name": "The <think> tag", "quote": "uses <think>"}]}'
    assert parse_proposal(proposal) == json.loads(proposal)
    assert research.wants_web(first_object('{"web": true, "reason": "asks about <think> today"}')) is True
    assert first_object('The <think> tag: {"a": 1}') == {"a": 1}
    after_reasoning = '<think>x</think>{"summary": "ends with </think>", "n": 1}'
    assert first_object(after_reasoning) == {"summary": "ends with </think>", "n": 1}


def test_a_closing_tag_alone_ends_the_reasoning() -> None:
    assert first_object('Maybe {"web": true}? no.</think>{"web": false}') == {"web": False}
    assert first_object('Not asked, so no.\n</think>\n\n{"web": false}') == {"web": False}
    assert first_object('Draft {"web": tr no.</THINK >{"web": false}') == {"web": False}
    assert essence.summary_of('{"summary": "draft"} is wrong.</think>{"summary": "final"}') == "final"


def test_an_opening_tag_with_attributes_opens_reasoning() -> None:
    assert first_object('<think type="x">{"web": true}</think>{"web": false}') == {"web": False}
    assert first_object('<think>{"a": 1}</think>\n<think>{"a": 2}</think>{"a": 3}') == {"a": 3}


def test_a_fenced_draft_inside_the_reasoning_is_not_the_proposal() -> None:
    draft = '<think>Maybe\n```json\n{"concepts": [{"name": "draft"}]}\n```\nno, wrong.</think>\n'
    assert parse_proposal(draft + '{"concepts": [{"name": "final"}]}') == {"concepts": [{"name": "final"}]}
    assert parse_proposal('<think>{"note": 1}</think>\n```json\n{"concepts": []}\n```') == {"concepts": []}
    assert parse_proposal('```json\n{"concepts": [{"name": "the </think> tag"}]}\n```') == {
        "concepts": [{"name": "the </think> tag"}]
    }


def test_a_proposal_with_a_second_object_after_it_is_unreadable() -> None:
    import pytest

    from sai.cognition.growth_engine import GrowthError

    with pytest.raises(GrowthError):
        parse_proposal('{"concepts": [{"name": "draft"}]}\n{"concepts": [{"name": "final"}]}')
    assert parse_proposal('{"concepts": []}\nNo new concepts {none}.') == {"concepts": []}


def test_a_code_fence_inside_a_proposal_string_is_its_own_text() -> None:
    proposal = {"concepts": [{"canonical_name": "print", "description": 'Use:\n```python\nprint({"a": 1})\n```\nso.'}]}
    assert parse_proposal(json.dumps(proposal)) == proposal
    assert parse_proposal(f"```json\n{json.dumps(proposal)}\n```") == proposal


def test_a_fenced_proposal_is_read_past_the_prose_before_it() -> None:
    assert parse_proposal('EXISTING {id} is reused.\n```json\n{"concepts": []}\n```') == {"concepts": []}
    assert parse_proposal('Draft {"concepts": [1]}\n```json\n{"concepts": []}\n```') == {"concepts": []}


def test_two_fenced_proposals_are_unreadable() -> None:
    import pytest

    from sai.cognition.growth_engine import GrowthError

    with pytest.raises(GrowthError):
        parse_proposal('```json\n{"concepts": [1]}\n```\nCorrected:\n```json\n{"concepts": []}\n```')


IMAGE = '{"image_kind": "photo", "visible_text": "{EXIT}", "description": "a door", "uncertain": ""}'
IMAGE_FIELDS = {"image_kind": "photo", "visible_text": "{EXIT}", "description": "a door", "uncertain": ""}


def test_an_image_reading_survives_text_and_reasoning_around_it() -> None:
    for raw in (IMAGE, f"```json\n{IMAGE}\n```", f"{IMAGE} Note: {{done}}", f"<think>{{sign}}?</think>{IMAGE}"):
        assert vision.parse(raw) == IMAGE_FIELDS


def test_an_image_reading_that_is_not_one_object_is_refused() -> None:
    for raw in ("", "no json", "[1, 2]", '{"visible_text": "cut', f"{IMAGE}\n{IMAGE}", '{"a":' * 3000):
        assert vision.parse(raw) is None
