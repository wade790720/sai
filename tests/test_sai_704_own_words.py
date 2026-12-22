"""SAI-704: an item the person stated holds their own sentence, and a sentence once called sensitive stays out."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from sai.runtime.personal_context import PersonalContextStore
from sai.runtime.self_admission import ADMITTED_STATUS
from sai.runtime.world_router import PersonalWorldRouter, WorldRouterInput, routing_system_prompt
from sai.vocabulary import CANDIDATE_STATUS
from tests.test_living_003 import FakeRouter

WS = "w"
SAID = "我正在做心理治療。"


def _say(store: PersonalContextStore, text: str, sensitive: Any, title: str = "心理治療") -> None:
    item = {"category": "PROJECT", "title": title, "content": text, "origin": "USER_STATEMENT", "sensitive": sensitive}
    router = FakeRouter({"self_items": [item], "domain_signals": []})
    world = PersonalWorldRouter(workspace_id=WS, personal_context=store, router=router, enabled=True)
    world.route(WorldRouterInput(workspace_id=WS, thread_id="t", run_id="r", user_text=text, assistant_text="好"))


def _lifecycles(store: PersonalContextStore) -> dict[str, str]:
    return {i.content: i.lifecycle for i in store.list_active(workspace_id=WS)}


def test_the_prompt_asks_for_the_persons_own_sentence_and_no_one_off_request() -> None:
    prompt = routing_system_prompt()
    assert "copied exactly" in prompt
    assert "not a durable fact" in prompt


def test_a_sentence_once_called_sensitive_is_not_admitted_when_the_model_changes_its_mind() -> None:
    store = PersonalContextStore(persist=False)
    _say(store, SAID, True)
    assert _lifecycles(store) == {SAID: CANDIDATE_STATUS}
    _say(store, SAID, False)
    assert _lifecycles(store) == {SAID: CANDIDATE_STATUS}


def test_the_answer_is_kept_when_the_sentence_joined_an_older_item_with_the_same_title() -> None:
    store = PersonalContextStore(persist=False)
    old = store.create(
        category="PROJECT",
        title="心理治療",
        content="使用者正在做心理治療。",
        workspace_id=WS,
        lifecycle=CANDIDATE_STATUS,
    )
    _say(store, SAID, True)
    _say(store, SAID, False)
    assert ADMITTED_STATUS not in _lifecycles(store).values()
    # The person never saw that sentence as an item, so the row does not hold its words.
    held = store.get(old.id)
    assert held is not None and "我正在做" not in json.dumps(held.metadata, ensure_ascii=False)


def test_another_sentence_and_another_workspace_are_not_held_back() -> None:
    store = PersonalContextStore(persist=False)
    _say(store, SAID, True)
    _say(store, "我正在做一個讀書會網站。", False, title="讀書會")
    assert _lifecycles(store)["我正在做一個讀書會網站。"] == ADMITTED_STATUS
    for item in store.list_active(workspace_id=WS):
        item.workspace_id = "other"
    _say(store, SAID, False)
    assert _lifecycles(store) == {SAID: ADMITTED_STATUS}


@pytest.mark.parametrize("flag", [None, "false"])
def test_an_unclear_flag_does_not_hold_a_later_clear_one_back(flag: Any) -> None:
    store = PersonalContextStore(persist=False)
    _say(store, "我正在做一個讀書會網站。", flag, title="讀書會")
    _say(store, "我正在做一個讀書會網站。", False, title="讀書會")
    assert _lifecycles(store) == {"我正在做一個讀書會網站。": ADMITTED_STATUS}


def test_the_answer_survives_a_restart_and_rows_without_it_still_load(tmp_path: Path) -> None:
    row = {
        "id": "ctx_old",
        "workspace_id": WS,
        "category": "PROJECT",
        "title": "讀書會",
        "content": "我正在做一個讀書會網站。",
        "origin": "DECLARED",
        "lifecycle": "CANDIDATE",
        "created_at": "2026-11-01T00:00:00+00:00",
        "updated_at": "2026-11-01T00:00:00+00:00",
    }
    (tmp_path / "items.jsonl").write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")
    _say(PersonalContextStore(persist_dir=tmp_path), SAID, True)
    store = PersonalContextStore(persist_dir=tmp_path)
    _say(store, SAID, False)
    _say(store, "我正在做一個讀書會網站。", False, title="讀書會")
    assert _lifecycles(store) == {SAID: CANDIDATE_STATUS, "我正在做一個讀書會網站。": ADMITTED_STATUS}
