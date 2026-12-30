"""SAI-677: Self items the person stated may start ADMITTED (ADR-134 point 9)."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from sai import vocabulary
from sai.knowledge.claims_personal import personal_context_claims
from sai.runtime.context import ContextAssembler
from sai.runtime.letter import confirmed_context
from sai.runtime.personal_context import (
    PersonalContextOrigin,
    PersonalContextStore,
    select_relevant_context,
)
from sai.runtime.self_admission import ADMITTED_STATUS, may_admit, whole_sentence_quote
from sai.runtime.self_document import is_settled
from sai.runtime.self_portrait import inputs as portrait_inputs
from sai.runtime.self_portrait.inputs import Checker, gather
from sai.runtime.self_portrait.schema import CONVERSATION, GUESS, Cite, Sentence
from sai.runtime.world_router import PersonalWorldRouter, WorldRouterInput, looks_sensitive
from sai.vocabulary import CANDIDATE_STATUS, CONFIRMED_STATUS
from tests.test_living_003 import FakeRouter

WORKSPACE = "workspace.local-default"


def _route(user_text: str, content: str, category: str = "PREFERENCE", origin: str = "USER_STATEMENT", **extra: Any):
    store = PersonalContextStore(persist=False)
    world = PersonalWorldRouter(
        workspace_id=WORKSPACE,
        personal_context=store,
        router=FakeRouter(
            {
                "self_items": [
                    {
                        "category": category,
                        "title": content[:20],
                        "content": content,
                        "origin": origin,
                        "sensitive": False,
                        **extra,
                    }
                ],
                "domain_signals": [],
            }
        ),
        enabled=True,
    )
    world.route(
        WorldRouterInput(
            workspace_id=WORKSPACE,
            thread_id="thr_1",
            run_id="run_1",
            user_text=user_text,
            assistant_text="好",
        )
    )
    return store.list_active(workspace_id=WORKSPACE)


def test_plain_first_person_preference_is_admitted_never_confirmed() -> None:
    items = _route("我比較喜歡用表格整理資料。", "我比較喜歡用表格整理資料。")
    assert len(items) == 1
    assert items[0].lifecycle == ADMITTED_STATUS
    assert items[0].lifecycle != CONFIRMED_STATUS
    assert items[0].origin == PersonalContextOrigin.DECLARED.value
    assert "confirmed_by" not in items[0].metadata


def test_conditional_reported_novel_and_church_stay_out() -> None:
    assert _route("如果我是素食者。", "如果我是素食者。")[0].lifecycle == CANDIDATE_STATUS
    mom = _route("我媽說，我很懶。", "我很懶。")
    assert mom[0].lifecycle == CANDIDATE_STATUS
    novel = _route("我在寫小說。", "我在寫小說。", category="PROJECT")
    assert novel[0].lifecycle == ADMITTED_STATUS
    church = _route("我每週日去教會。", "我每週日去教會。", category="INTEREST")
    assert church[0].lifecycle == CANDIDATE_STATUS
    assert looks_sensitive("我每週日去教會。")


def test_xiaoshuo_shuoming_zhuyaoshi_are_not_markers() -> None:
    assert whole_sentence_quote("我在寫小說。", "我在寫小說。")
    assert whole_sentence_quote("我習慣把說明寫在前面。", "我習慣把說明寫在前面。")
    assert whole_sentence_quote("我的目標主要是做設計。", "我的目標主要是做設計。")
    assert may_admit(
        category="PREFERENCE",
        user_text="我的目標主要是做設計。",
        content="我的目標主要是做設計。",
        declared=True,
        sensitive=False,
        rejected_before=False,
    )


def test_quoted_or_pasted_or_wrong_kind_or_guess_is_not_admitted() -> None:
    quoted = _route("他寫「我比較喜歡用表格整理資料。」", "我比較喜歡用表格整理資料。")
    assert quoted[0].lifecycle == CANDIDATE_STATUS
    pasted = _route("```\n我比較喜歡用表格整理資料。\n```", "我比較喜歡用表格整理資料。")
    assert pasted[0].lifecycle == CANDIDATE_STATUS
    value = _route("我重視誠實。", "我重視誠實。", category="VALUE")
    assert value[0].lifecycle == CANDIDATE_STATUS
    guess = _route("我比較喜歡用表格整理資料。", "我比較喜歡用表格整理資料。", origin="ASSISTANT_INFERENCE")
    assert guess[0].lifecycle == CANDIDATE_STATUS


def test_rejected_statement_is_not_formed_again() -> None:
    store = PersonalContextStore(persist=False)
    first = store.create(
        category="PREFERENCE",
        title="表格",
        content="我比較喜歡用表格整理資料。",
        workspace_id=WORKSPACE,
        origin="DECLARED",
        lifecycle=ADMITTED_STATUS,
    )
    store.reject(first.id)
    world = PersonalWorldRouter(
        workspace_id=WORKSPACE,
        personal_context=store,
        router=FakeRouter(
            {
                "self_items": [
                    {
                        "category": "PREFERENCE",
                        "title": "表格",
                        "content": "我比較喜歡用表格整理資料。",
                        "origin": "USER_STATEMENT",
                        "sensitive": False,
                    }
                ],
                "domain_signals": [],
            }
        ),
        enabled=True,
    )
    outcome = world.route(
        WorldRouterInput(
            workspace_id=WORKSPACE,
            thread_id="t",
            run_id="r",
            user_text="我比較喜歡用表格整理資料。",
            assistant_text="好",
        )
    )
    assert store.list_active(workspace_id=WORKSPACE) == []
    assert any(s.get("reason") == "statement_rejected_before" for s in outcome.skipped)


def test_old_rows_without_admitted_still_load(tmp_path: Path) -> None:
    path = tmp_path / "items.jsonl"
    path.write_text(
        json.dumps(
            {
                "id": "ctx_oldrow0001",
                "workspace_id": WORKSPACE,
                "category": "PREFERENCE",
                "title": "茶",
                "content": "喜歡茶",
                "origin": "DECLARED",
                "created_at": "2026-01-01T00:00:00+00:00",
                "updated_at": "2026-01-01T00:00:00+00:00",
                "status": "active",
                "provenance": "manual",
                "lifecycle": "CONFIRMED",
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    store = PersonalContextStore(persist=True, persist_dir=tmp_path)
    item = store.get("ctx_oldrow0001")
    assert item is not None and item.lifecycle == CONFIRMED_STATUS


def test_readers_take_admitted_and_leave_guesses_out() -> None:
    store = PersonalContextStore(persist=False)
    admitted = store.create(
        category="PREFERENCE",
        title="表格",
        content="我比較喜歡用表格整理資料。",
        workspace_id=WORKSPACE,
        origin="DECLARED",
        lifecycle=ADMITTED_STATUS,
    )
    guess = store.create(
        category="PREFERENCE", title="猜", content="可能喜歡咖啡", workspace_id=WORKSPACE, origin="INFERRED"
    )
    confirmed = store.create(category="GOAL", title="半馬", content="跑半馬", workspace_id=WORKSPACE)
    picked = select_relevant_context(store.list_active(workspace_id=WORKSPACE), request_text="整理資料 表格")
    assert admitted.id in {i.id for i in picked}
    assert guess.id not in {i.id for i in picked}
    assert is_settled(admitted) and not is_settled(guess) and is_settled(confirmed)
    letter_ids = {i.id for i in confirmed_context(store, WORKSPACE)}
    assert admitted.id in letter_ids and guess.id not in letter_ids
    assert "ADMITTED" not in vocabulary.__all__
    assert not hasattr(vocabulary, "ADMITTED_STATUS")


def test_portrait_basis_treats_admitted_like_the_persons_message() -> None:
    store = PersonalContextStore(persist=False)
    admitted = store.create(
        category="PREFERENCE",
        title="表格",
        content="我比較喜歡用表格整理資料。",
        workspace_id=WORKSPACE,
        origin="DECLARED",
        lifecycle=ADMITTED_STATUS,
    )
    guess = store.create(
        category="PREFERENCE", title="猜", content="可能喜歡咖啡", workspace_id=WORKSPACE, origin="INFERRED"
    )

    class _Core:
        workspace_id = WORKSPACE
        personal_context = store
        about_you = type("A", (), {"reading_enabled": staticmethod(lambda _t: False)})()
        conversations = None

    checker = Checker(cast(Any, _Core()), WORKSPACE)
    admitted_sentence = Sentence("s1", "你用表格整理資料。", (Cite("pc", id=admitted.id),), CONVERSATION)
    guess_sentence = Sentence("s2", "你可能喜歡咖啡。", (Cite("pc", id=guess.id),), GUESS)
    assert checker.basis(admitted_sentence) == CONVERSATION
    assert checker.basis(guess_sentence) == GUESS


def test_repeat_of_a_guess_upgrades_to_admitted_never_confirmed() -> None:
    store = PersonalContextStore(persist=False)
    guess = store.create(
        category="PREFERENCE",
        title="表格",
        content="我比較喜歡用表格整理資料。",
        workspace_id=WORKSPACE,
        origin="INFERRED",
    )
    world = PersonalWorldRouter(
        workspace_id=WORKSPACE,
        personal_context=store,
        router=FakeRouter(
            {
                "self_items": [
                    {
                        "category": "PREFERENCE",
                        "title": "表格",
                        "content": "我比較喜歡用表格整理資料。",
                        "origin": "USER_STATEMENT",
                        "sensitive": False,
                    }
                ],
                "domain_signals": [],
            }
        ),
        enabled=True,
    )
    world.route(
        WorldRouterInput(
            workspace_id=WORKSPACE,
            thread_id="t",
            run_id="r",
            user_text="我比較喜歡用表格整理資料。",
            assistant_text="好",
        )
    )
    again = store.get(guess.id)
    assert again is not None and again.lifecycle == ADMITTED_STATUS
    assert again.lifecycle != CONFIRMED_STATUS
    claims = personal_context_claims(store, WORKSPACE)
    assert claims[0].status == "confirmed"
    store.reject(guess.id)
    rejected = store.get(guess.id)
    assert rejected is not None and rejected.lifecycle == "REJECTED"


def test_question_marks_are_not_admitted() -> None:
    for text in ("我比較喜歡用表格整理資料？", "我比較喜歡用表格整理資料?"):
        items = _route(text, text)
        assert items[0].lifecycle == CANDIDATE_STATUS
        assert whole_sentence_quote(text, text) is None
    asked = _route("我比較喜歡用表格整理資料嗎。", "我比較喜歡用表格整理資料嗎。")
    assert asked[0].lifecycle == CANDIDATE_STATUS


def test_question_mark_after_stop_or_bang_is_not_admitted() -> None:
    for text in (
        "我比較喜歡用表格整理資料!?",
        "我比較喜歡用表格整理資料！？",
        "我比較喜歡用表格整理資料。？",
        "我比較喜歡用表格整理資料。?",
        "我比較喜歡用表格整理資料! ?",
        "我比較喜歡用表格整理資料\n？",
    ):
        items = _route(text, text)
        assert items[0].lifecycle == CANDIDATE_STATUS
        assert whole_sentence_quote(text, text) is None
        assert select_relevant_context(items, request_text="整理資料 表格") == []
    dropped = _route("我比較喜歡用表格整理資料!?", "我比較喜歡用表格整理資料")
    assert dropped[0].lifecycle == CANDIDATE_STATUS
    later = _route("我比較喜歡用表格整理資料。這樣對嗎？", "我比較喜歡用表格整理資料。")
    assert later[0].lifecycle == ADMITTED_STATUS
    assert later[0].lifecycle != CONFIRMED_STATUS


def test_question_after_stop_plus_another_mark_is_not_admitted() -> None:
    for text in (
        "我比較喜歡用表格整理資料。!?",
        "我比較喜歡用表格整理資料。！？",
        "我比較喜歡用表格整理資料。!？",
        "我比較喜歡用表格整理資料。！?",
        "我比較喜歡用表格整理資料。…？",
        "我比較喜歡用表格整理資料。～？",
        "我比較喜歡用表格整理資料。、？",
        "我比較喜歡用表格整理資料！。？",
    ):
        items = _route(text, text)
        assert items[0].lifecycle == CANDIDATE_STATUS
        assert whole_sentence_quote(text, text) is None
        assert select_relevant_context(items, request_text="整理資料 表格") == []
    dropped = _route("我比較喜歡用表格整理資料。!?", "我比較喜歡用表格整理資料")
    assert dropped[0].lifecycle == CANDIDATE_STATUS
    later = _route("我比較喜歡用表格整理資料。這樣對嗎？", "我比較喜歡用表格整理資料。")
    assert later[0].lifecycle == ADMITTED_STATUS
    assert later[0].lifecycle != CONFIRMED_STATUS


def test_colleague_said_is_reported_speech() -> None:
    items = _route("我同事說我比較喜歡用表格整理資料。", "我同事說我比較喜歡用表格整理資料。")
    assert items[0].lifecycle == CANDIDATE_STATUS
    assert whole_sentence_quote("我同事說我比較喜歡用表格整理資料。", "我同事說我比較喜歡用表格整理資料。") is None
    assert select_relevant_context(items, request_text="整理資料 表格") == []


def test_bare_ruo_is_conditional_and_ruogan_is_not() -> None:
    cond = _route("我若有空就用表格整理資料。", "我若有空就用表格整理資料。")
    assert cond[0].lifecycle == CANDIDATE_STATUS
    assert whole_sentence_quote("我若有空就用表格整理資料。", "我若有空就用表格整理資料。") is None
    kept = _route("我想寫若干篇文章。", "我想寫若干篇文章。")
    assert kept[0].lifecycle == ADMITTED_STATUS
    assert kept[0].lifecycle != CONFIRMED_STATUS


def test_friend_said_is_reported_speech() -> None:
    items = _route("我朋友說我比較喜歡用表格整理資料。", "我朋友說我比較喜歡用表格整理資料。")
    assert items[0].lifecycle == CANDIDATE_STATUS
    assert whole_sentence_quote("我朋友說我比較喜歡用表格整理資料。", "我朋友說我比較喜歡用表格整理資料。") is None


def test_rejected_statement_stays_rejected_when_the_stop_is_dropped() -> None:
    store = PersonalContextStore(persist=False)
    first = store.create(
        category="PREFERENCE",
        title="表格",
        content="我比較喜歡用表格整理資料。",
        workspace_id=WORKSPACE,
        origin="DECLARED",
        lifecycle=ADMITTED_STATUS,
    )
    store.reject(first.id)
    world = PersonalWorldRouter(
        workspace_id=WORKSPACE,
        personal_context=store,
        router=FakeRouter(
            {
                "self_items": [
                    {
                        "category": "PREFERENCE",
                        "title": "表格",
                        "content": "我比較喜歡用表格整理資料",
                        "origin": "USER_STATEMENT",
                        "sensitive": False,
                    }
                ],
                "domain_signals": [],
            }
        ),
        enabled=True,
    )
    outcome = world.route(
        WorldRouterInput(
            workspace_id=WORKSPACE,
            thread_id="t",
            run_id="r",
            user_text="我比較喜歡用表格整理資料",
            assistant_text="好",
        )
    )
    assert store.list_active(workspace_id=WORKSPACE) == []
    assert any(s.get("reason") == "statement_rejected_before" for s in outcome.skipped)


def test_restating_a_guess_does_not_count_as_the_persons_confirmation() -> None:
    store = PersonalContextStore(persist=False)
    guess = store.create(
        category="PREFERENCE",
        title="表格",
        content="我比較喜歡用表格整理資料。",
        workspace_id=WORKSPACE,
        origin="INFERRED",
    )
    world = PersonalWorldRouter(
        workspace_id=WORKSPACE,
        personal_context=store,
        router=FakeRouter(
            {
                "self_items": [
                    {
                        "category": "PREFERENCE",
                        "title": "表格",
                        "content": "我比較喜歡用表格整理資料。",
                        "origin": "USER_STATEMENT",
                        "sensitive": False,
                    }
                ],
                "domain_signals": [],
            }
        ),
        enabled=True,
    )
    world.route(
        WorldRouterInput(
            workspace_id=WORKSPACE,
            thread_id="t",
            run_id="r",
            user_text="我比較喜歡用表格整理資料。",
            assistant_text="好",
        )
    )
    again = store.get(guess.id)
    assert again is not None and again.lifecycle == ADMITTED_STATUS
    assert again.lifecycle != CONFIRMED_STATUS
    block = ContextAssembler._format_personal_context(cast(Any, None), [again])
    assert "the person confirmed it" not in block
    assert again.origin == PersonalContextOrigin.DECLARED.value


def test_we_and_my_friend_are_not_first_person() -> None:
    we = _route("我們比較喜歡用表格整理資料。", "我們比較喜歡用表格整理資料。")
    assert we[0].lifecycle == CANDIDATE_STATUS
    friend = _route("我的朋友比較喜歡用表格整理資料。", "我的朋友比較喜歡用表格整理資料。")
    assert friend[0].lifecycle == CANDIDATE_STATUS
    mine = _route("我比較喜歡用表格整理資料。", "我比較喜歡用表格整理資料。")
    assert mine[0].lifecycle == ADMITTED_STATUS


def test_portrait_prompt_does_not_label_admitted_as_confirmed(monkeypatch: pytest.MonkeyPatch) -> None:
    store = PersonalContextStore(persist=False)
    store.create(
        category="PREFERENCE",
        title="表格",
        content="我比較喜歡用表格整理資料。",
        workspace_id=WORKSPACE,
        origin="DECLARED",
        lifecycle=ADMITTED_STATUS,
    )
    store.create(category="GOAL", title="半馬", content="跑半馬", workspace_id=WORKSPACE)

    class _Core:
        library = None
        workspace_id = WORKSPACE
        personal_context = store
        about_you = type("A", (), {"reading_enabled": staticmethod(lambda _t: False)})()
        conversations = type(
            "C", (), {"user_messages": staticmethod(lambda _t: []), "all_messages": staticmethod(lambda _t: [])}
        )()

    monkeypatch.setattr(portrait_inputs, "personal_only", lambda _library: SimpleNamespace(kept_notes=set()))
    prompt = "\n".join(gather(cast(Any, _Core()), WORKSPACE, None, "zh-TW").lines)
    confirmed_at = prompt.find("Confirmed:")
    admitted_at = prompt.find("Admitted:")
    assert admitted_at >= 0
    admitted_line = next(line for line in prompt.splitlines() if "我比較喜歡用表格整理資料。" in line)
    confirmed_block = prompt[confirmed_at:admitted_at] if confirmed_at >= 0 and confirmed_at < admitted_at else ""
    assert admitted_line not in confirmed_block
    assert "跑半馬" in prompt


def test_correct_rejects_admitted_rather_than_archiving_it() -> None:
    store = PersonalContextStore(persist=False)
    item = store.create(
        category="PREFERENCE",
        title="表格",
        content="我比較喜歡用表格整理資料。",
        workspace_id=WORKSPACE,
        origin="DECLARED",
        lifecycle=ADMITTED_STATUS,
    )
    new = store.correct(item.id, content="我比較喜歡用清單整理資料。")
    old = store.get(item.id)
    assert new.lifecycle == CONFIRMED_STATUS
    assert old is not None
    assert (old.status, old.lifecycle, old.metadata["reason"]) == ("archived", "REJECTED", "owner_corrected")


def test_confirm_does_not_write_admitted_as_confirmed() -> None:
    store = PersonalContextStore(persist=False)
    item = store.create(
        category="PREFERENCE",
        title="表格",
        content="我比較喜歡用表格整理資料。",
        workspace_id=WORKSPACE,
        origin="DECLARED",
        lifecycle=ADMITTED_STATUS,
    )
    again = store.confirm(item.id)
    assert again is not None and again.lifecycle == ADMITTED_STATUS
    assert again.lifecycle != CONFIRMED_STATUS


def test_same_title_different_content_does_not_admit_the_guess() -> None:
    store = PersonalContextStore(persist=False)
    guess = store.create(
        category="PREFERENCE",
        title="表格",
        content="可能喜歡表格",
        workspace_id=WORKSPACE,
        origin="INFERRED",
    )
    world = PersonalWorldRouter(
        workspace_id=WORKSPACE,
        personal_context=store,
        router=FakeRouter(
            {
                "self_items": [
                    {
                        "category": "PREFERENCE",
                        "title": "表格",
                        "content": "我比較喜歡用表格整理資料。",
                        "origin": "USER_STATEMENT",
                        "sensitive": False,
                    }
                ],
                "domain_signals": [],
            }
        ),
        enabled=True,
    )
    world.route(
        WorldRouterInput(
            workspace_id=WORKSPACE,
            thread_id="t",
            run_id="r",
            user_text="我比較喜歡用表格整理資料。",
            assistant_text="好",
        )
    )
    leftover = store.get(guess.id)
    assert leftover is not None
    assert leftover.content == "可能喜歡表格"
    assert leftover.lifecycle == CANDIDATE_STATUS
    assert leftover.origin == PersonalContextOrigin.INFERRED.value
    stored = [i.content for i in store.list_all(workspace_id=WORKSPACE)]
    assert "我比較喜歡用表格整理資料。" in stored
    admitted = [i for i in store.list_active(workspace_id=WORKSPACE) if i.content == "我比較喜歡用表格整理資料。"]
    assert len(admitted) == 1
    assert admitted[0].lifecycle == ADMITTED_STATUS
    assert admitted[0].lifecycle != CONFIRMED_STATUS
    assert admitted[0].origin == PersonalContextOrigin.DECLARED.value
    picked = select_relevant_context(store.list_active(workspace_id=WORKSPACE), request_text="整理資料 表格")
    picked_ids = {i.id for i in picked}
    assert admitted[0].id in picked_ids
    assert guess.id not in picked_ids
    world.route(
        WorldRouterInput(
            workspace_id=WORKSPACE,
            thread_id="t",
            run_id="r2",
            user_text="我比較喜歡用表格整理資料。",
            assistant_text="好",
        )
    )
    restated = [i for i in store.list_active(workspace_id=WORKSPACE) if i.content == "我比較喜歡用表格整理資料。"]
    assert len(restated) == 1
    still_guess = store.get(guess.id)
    assert still_guess is not None and still_guess.lifecycle == CANDIDATE_STATUS
