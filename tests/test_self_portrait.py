"""ADR-120: 「Sai 認識的你」, the article Sai writes about the person. Every model reply here is a MOCK stub."""

from __future__ import annotations

import json
import re
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Optional, Union

import pytest

from sai.models.providers.mock import MockProvider
from sai.models.routing import ModelRouter
from sai.models.schema import ModelResponse
from sai.runtime.about_you import PORTRAIT_ENABLED, READING_ENABLED, AboutYouRepository
from sai.runtime.conversation import ConversationStore
from sai.runtime.core import SaiCore
from sai.runtime.personal_context import PersonalContextStore
from sai.runtime.self_portrait import (
    AUTHOR_USER,
    CONTEXT_HEADER,
    MESSAGES_CHARS,
    USER_SECTION_CHARS,
    PortraitError,
    PortraitStore,
    PortraitVersion,
    answer_proposal,
    edit_section,
)
from sai.runtime.world_reset import RESET_CONFIRM_VALUE

WS = "workspace.local-default"
OTHER = "workspace.other"
FIXTURE = Path(__file__).parent / "fixtures" / "portrait_v1.jsonl"

Reply = Union[str, Callable[[str], str]]


class _Stub(MockProvider):
    """MOCK: a scripted model reply that poses as a real one (mock=False); records every prompt."""

    def __init__(self, reply: Reply, *, status: str = "ok", truncated: bool = False) -> None:
        super().__init__()
        self.reply, self.status, self.truncated = reply, status, truncated
        self.prompts: list[str] = []
        self.gate: Optional[threading.Event] = None

    def generate(self, prompt: str, **kwargs: Any) -> ModelResponse:
        self.prompts.append(prompt)
        if self.gate is not None:
            self.gate.wait(10)
        text = self.reply(prompt) if callable(self.reply) else self.reply
        return ModelResponse(text=text, provider=self.name, model="stub-v1", mock=False, status=self.status,
                             error_code="provider_error" if self.status != "ok" else None, truncated=self.truncated,
                             usage={"input_tokens": 1200, "output_tokens": 300})


def codes(prompt: str) -> dict[str, str]:
    """{code: text} of every coded line the prompt showed."""
    return {c: t for c, t in re.findall(r"^\s*\[([cgmps]\d+)\] (.+)$", prompt, re.M)}


def messages_read(prompt: str) -> list[str]:
    """The numbers of the 新訊息NN messages the prompt showed as conversation input."""
    return [m.group(1) for c, t in codes(prompt).items() if c.startswith("m") and (m := re.search(r"新訊息(\d\d)", t))]


def code_for(prompt: str, needle: str) -> str:
    return next(c for c, t in codes(prompt).items() if needle in t)


def reply_citing(*needles: str, heading: str = "工作", extra: Optional[list] = None) -> Callable[[str], str]:
    """A reply with one sentence per needle, each citing the input whose text holds it."""
    def build(prompt: str) -> str:
        sentences = [{"text": f"關於{n}的一句。", "cites": [code_for(prompt, n)]} for n in needles]
        return json.dumps({"title": "Sai 認識的你", "sections": [
            {"id": None, "heading": heading, "keep": [], "sentences": sentences}, *(extra or [])]},
            ensure_ascii=False)
    return build


@pytest.fixture()
def stores(tmp_path: Path) -> dict[str, Any]:
    return dict(personal_context=PersonalContextStore(persist=True, persist_dir=tmp_path / "context"),
                conversations=ConversationStore(persist=True, persist_dir=tmp_path / "conversations"),
                about_you=AboutYouRepository(persist=True, persist_dir=tmp_path / "context"),
                portrait=PortraitStore(persist=True, persist_dir=tmp_path / "portrait"))


def make_core(stores: dict[str, Any], reply: Reply, ws: str = WS, *, persist_world: bool = False,
              **kw: Any) -> tuple[SaiCore, _Stub]:
    stub = _Stub(reply, **kw)
    router = ModelRouter()
    router.providers = {"mock": stub}
    return SaiCore(router=router, prefer_mock=True, development_mode=True, workspace_id=ws,
                   persist_world=persist_world, **stores), stub


def run(core: SaiCore, trigger: str = "button", locale: str = "zh-TW") -> dict[str, Any]:
    result = core.portrait.refresh(trigger, locale)
    core.portrait.wait()
    return result


def item(stores: dict[str, Any], title: str, content: str, *, guess: bool = False, ws: str = WS) -> Any:
    if guess:
        return stores["personal_context"].create(category="VALUE", title=title, content=content, origin="INFERRED",
                                                 provenance="future_inference_proposal", workspace_id=ws)
    return stores["personal_context"].create(category="VALUE", title=title, content=content, workspace_id=ws)


def say(stores: dict[str, Any], text: str, *, ws: str = WS, thread: Any = None) -> tuple[Any, Any]:
    conv = stores["conversations"]
    thread = thread or conv.create_thread(workspace_id=ws, title=text[:10])
    message = conv.append_message(thread_id=thread.id, role="USER", content=text, workspace_id=ws)
    conv.append_message(thread_id=thread.id, role="ASSISTANT", content=f"Sai 回答：{text}的事。", workspace_id=ws)
    return thread, message


def latest(core: SaiCore) -> Optional[PortraitVersion]:
    return core.portrait.store.latest(core.workspace_id)


def view(core: SaiCore) -> dict[str, Any]:
    return core.portrait.state()["portrait"]


def sentences(core: SaiCore) -> list[dict]:
    return [s for sec in view(core)["sections"] for s in sec["sentences"]]


def age_runs(core: SaiCore, hours: float) -> None:
    """Move the service's clock forward instead of waiting."""
    real = datetime.now(timezone.utc)
    core.portrait.now = lambda: real + timedelta(hours=hours)


def tick(core: SaiCore) -> None:
    core.portrait.tick(force_check=True)
    core.portrait.wait()


def answer(core: SaiCore, section_id: str, data: dict[str, Any]) -> PortraitVersion:
    return answer_proposal(core, WS, section_id, data)


# --- the switch, the 24-hour rule and unchanged inputs ------------------------------------


def test_switch_off_calls_no_model(stores):
    item(stores, "沉澱", "決策前需要時間沉澱")
    core, stub = make_core(stores, reply_citing("沉澱"))
    stores["about_you"].set_setting(WS, PORTRAIT_ENABLED, False)
    tick(core)
    with pytest.raises(PortraitError) as err:
        core.portrait.refresh("button", "zh-TW")
    assert (err.value.status, err.value.code) == (409, "portrait_off")
    assert stub.prompts == [] and latest(core) is None and core.portrait.store.runs(WS) == []


def test_unchanged_inputs_call_no_model(stores):
    item(stores, "沉澱", "決策前需要時間沉澱")
    core, stub = make_core(stores, reply_citing("沉澱"))
    assert run(core, "open") == {"started": True}
    assert len(stub.prompts) == 1 and latest(core).version == 1
    age_runs(core, 30)
    tick(core)
    assert run(core, "button") == {"started": False, "reason": "unchanged"}
    assert len(stub.prompts) == 1


def test_no_second_write_within_24_hours_but_the_button_still_writes(stores):
    item(stores, "沉澱", "決策前需要時間沉澱")
    core, stub = make_core(stores, reply_citing("沉澱"))
    run(core, "open")
    item(stores, "早起", "每天早上五點起床")
    age_runs(core, 23)
    tick(core)
    assert len(stub.prompts) == 1
    stub.reply = reply_citing("沉澱", "早起")
    assert run(core, "button") == {"started": True}
    assert len(stub.prompts) == 2 and latest(core).version == 2


def test_start_catches_up_a_missed_update(stores):
    item(stores, "沉澱", "決策前需要時間沉澱")
    core, stub = make_core(stores, reply_citing("沉澱"))
    run(core, "open")
    item(stores, "早起", "每天早上五點起床")
    age_runs(core, 25)
    stub.reply = reply_citing("早起")
    core.cognition_worker.start()
    try:
        deadline = datetime.now() + timedelta(seconds=10)
        while len(stub.prompts) < 2 and datetime.now() < deadline:
            threading.Event().wait(0.05)
        core.portrait.wait()
    finally:
        core.cognition_worker.stop()
    assert len(stub.prompts) == 2 and latest(core).version == 2
    assert core.portrait.store.runs(WS)[-1].trigger == "schedule"


def test_a_failure_cools_down_for_an_hour_only(stores):
    item(stores, "沉澱", "決策前需要時間沉澱")
    core, stub = make_core(stores, "not json")
    run(core, "open")
    assert latest(core) is None and core.portrait.store.runs(WS)[-1].outcome == "invalid_reply"
    tick(core)
    assert len(stub.prompts) == 1  # inside the cooldown
    age_runs(core, 2)
    stub.reply = reply_citing("沉澱")
    tick(core)
    assert len(stub.prompts) == 2 and latest(core).version == 1  # the 24-hour rule counts written runs only


def test_first_open_writes_only_when_there_is_no_article(stores):
    item(stores, "沉澱", "決策前需要時間沉澱")
    core, stub = make_core(stores, reply_citing("沉澱"))
    assert run(core, "open")["started"] is True
    item(stores, "早起", "每天早上五點起床")
    assert run(core, "open") == {"started": False, "reason": "exists"}
    assert len(stub.prompts) == 1


def test_too_little_material_calls_no_model(stores):
    core, stub = make_core(stores, reply_citing("x"))
    assert run(core, "open") == {"started": False, "reason": "too_little"}
    assert stub.prompts == [] and core.portrait.store.runs(WS) == []


def test_no_model_route_answers_503(stores, monkeypatch):
    item(stores, "沉澱", "決策前需要時間沉澱")
    core, stub = make_core(stores, reply_citing("沉澱"))
    monkeypatch.setattr(core.portrait, "route", lambda: None)
    with pytest.raises(PortraitError) as err:
        core.portrait.refresh("button", "zh-TW")
    assert err.value.status == 503 and stub.prompts == []


def test_the_plain_mock_writes_nothing(stores):
    """The mock echoes its prompt, codes included: that is not an article."""
    item(stores, "沉澱", "決策前需要時間沉澱")
    core = SaiCore(prefer_mock=True, development_mode=True, workspace_id=WS, **stores)
    run(core, "open")
    assert latest(core) is None and core.portrait.state()["last_outcome"]["outcome"] == "no_model_available"


def test_switching_language_does_not_rewrite(stores):
    item(stores, "沉澱", "決策前需要時間沉澱")
    core, stub = make_core(stores, reply_citing("沉澱"))
    run(core, "open", "zh-TW")
    assert run(core, "button", "en") == {"started": False, "reason": "unchanged"}
    assert latest(core).locale == "zh-TW" and len(stub.prompts) == 1


# --- checking the reply ---------------------------------------------------------------------


def test_sentences_without_a_valid_cite_are_dropped_and_counted(stores):
    item(stores, "沉澱", "決策前需要時間沉澱")

    def reply(prompt: str) -> str:
        c = code_for(prompt, "沉澱")
        return json.dumps({"title": "t", "sections": [{"id": None, "heading": "h", "sentences": [
            {"text": "有依據。", "cites": [c]}, {"text": "沒有依據。", "cites": []},
            {"text": "不認得的代碼。", "cites": ["c99"]}, {"text": "舊句代碼不能當依據。", "cites": ["s1"]}]}]})

    core, _ = make_core(stores, reply)
    run(core)
    assert [s["text"] for s in sentences(core)] == ["有依據。"]
    last = core.portrait.store.runs(WS)[-1]
    assert (last.outcome, last.dropped_sentences, last.tokens_in, last.tokens_out) == ("written", 3, 1200, 300)


def test_a_sentence_from_the_page_is_led_by_you_wrote_and_labelled(stores):
    stores["about_you"].save(WS, "# 興趣\n\n我喜歡登山", None)

    def reply(prompt: str) -> str:
        p = code_for(prompt, "登山")
        return json.dumps({"title": "t", "sections": [{"id": None, "heading": "興趣", "sentences": [
            {"text": "你喜歡登山。", "cites": [p]}, {"text": "你寫到你喜歡登山。", "cites": [p]}]}]},
            ensure_ascii=False)

    core, _ = make_core(stores, reply)
    run(core)
    got = sentences(core)
    assert [s["text"] for s in got] == ["你寫到：你喜歡登山。", "你寫到你喜歡登山。"]
    assert {s["basis"] for s in got} == {"SELF_PAGE"}
    assert got[0]["cites"][0]["quote"].startswith("興趣")


def test_a_page_switched_off_is_not_read_and_hides_its_sentences(stores):
    stores["about_you"].save(WS, "# 興趣\n\n我喜歡登山", None)
    item(stores, "沉澱", "決策前需要時間沉澱")
    core, stub = make_core(stores, reply_citing("登山", "沉澱"))
    run(core)
    assert len(sentences(core)) == 2
    stores["about_you"].set_setting(WS, READING_ENABLED, False)
    assert [s["text"] for s in sentences(core)] == ["關於沉澱的一句。"]
    stub.reply = reply_citing("沉澱")
    run(core)
    assert "登山" not in stub.prompts[-1]


def test_sai_replies_are_never_evidence(stores):
    say(stores, "我最近在學陶藝")
    core, stub = make_core(stores, reply_citing("陶藝"))
    run(core)
    prompt = stub.prompts[0]
    assert "我最近在學陶藝" in prompt and "Sai 回答" not in prompt
    assert sentences(core)[0]["basis"] == "CONVERSATION"


def test_guesses_are_labelled_and_basis_follows_the_item_now(stores):
    guess = item(stores, "內向", "可能偏內向", guess=True)
    core, stub = make_core(stores, reply_citing("內向"))
    run(core)
    assert sentences(core)[0]["basis"] == "GUESS"
    stores["personal_context"].confirm(guess.id)
    assert sentences(core)[0]["basis"] == "CONFIRMED"


def test_a_truncated_or_failed_reply_keeps_the_previous_version(stores):
    item(stores, "沉澱", "決策前需要時間沉澱")
    core, stub = make_core(stores, reply_citing("沉澱"))
    run(core)
    first = latest(core).id
    for change in ({"truncated": True}, {"status": "error"}, {"reply": "沒有 JSON"},
                   {"reply": json.dumps({"title": "t", "sections": [{"heading": "h", "sentences": [{"text": "x"}]}]})}):
        item(stores, f"新{len(stub.prompts)}", "新的事")
        stub.truncated = change.get("truncated", False)
        stub.status = change.get("status", "ok")
        stub.reply = change.get("reply", reply_citing("沉澱"))
        run(core)
        assert latest(core).id == first
    assert [r.outcome for r in core.portrait.store.runs(WS)] == [
        "written", "invalid_reply", "model_failed", "invalid_reply", "all_dropped"]


def test_a_model_call_that_raises_is_model_failed(stores):
    item(stores, "沉澱", "決策前需要時間沉澱")

    def boom(prompt: str) -> str:
        raise RuntimeError("down")

    core, _ = make_core(stores, boom)
    run(core)
    assert latest(core) is None and core.portrait.store.runs(WS)[-1].outcome == "model_failed"


def test_kept_sentences_keep_their_cites(stores):
    item(stores, "沉澱", "決策前需要時間沉澱")
    core, stub = make_core(stores, reply_citing("沉澱"))
    run(core)
    old = latest(core).sections[0]
    item(stores, "早起", "每天早上五點起床")

    def keep(prompt: str) -> str:
        s = code_for(prompt, "關於沉澱")
        return json.dumps({"title": "t", "sections": [{"id": old.id, "heading": "工作", "keep": [s], "sentences": [
            {"text": "你早起。", "cites": [code_for(prompt, "早起")]}]}]}, ensure_ascii=False)

    stub.reply = keep
    run(core)
    sec = latest(core).sections[0]
    assert sec.id == old.id and sec.sentences[0] == old.sentences[0] and sec.rev == old.rev + 1


# --- the person's edits ----------------------------------------------------------------------


def _two_sections(prompt: str) -> str:
    return json.dumps({"title": "t", "sections": [
        {"id": None, "heading": "工作", "sentences": [{"text": "工作句。", "cites": [code_for(prompt, "沉澱")]}]},
        {"id": None, "heading": "生活", "sentences": [{"text": "生活句。", "cites": [code_for(prompt, "早起")]}]},
    ]}, ensure_ascii=False)


def test_an_edited_section_is_never_rewritten_and_a_proposal_needs_propose(stores):
    item(stores, "沉澱", "決策前需要時間沉澱")
    item(stores, "早起", "每天早上五點起床")
    core, stub = make_core(stores, _two_sections)
    run(core)
    work = latest(core).sections[0]
    items_before = len(stores["personal_context"].raw_rows())
    edited = edit_section(core.portrait.store, WS, work.id, {"heading": "我的工作", "text": "我自己寫的。",
                                                               "base_rev": work.rev})
    assert edited.sections[0].author == AUTHOR_USER and edited.kind == "USER_EDIT"
    assert len(stores["personal_context"].raw_rows()) == items_before  # no item or claim changes

    def rewrite(propose: bool) -> Callable[[str], str]:
        def build(prompt: str) -> str:
            assert "我自己寫的。" in prompt and f"§{work.id} 「我的工作」 locked" in prompt
            return json.dumps({"title": "t", "sections": [
                {"id": work.id, "heading": "工作", "propose": propose,
                 "sentences": [{"text": "Sai 的新寫法。", "cites": [code_for(prompt, "沉澱")]}]},
                {"id": None, "heading": "生活", "sentences": [{"text": "生活句。", "cites": [code_for(prompt, "早起")]}]},
            ]}, ensure_ascii=False)
        return build

    item(stores, "新事", "新的事")
    stub.reply = rewrite(False)
    run(core)
    sec = latest(core).section(work.id)
    assert (sec.text, sec.author, sec.proposal) == ("我自己寫的。", AUTHOR_USER, None)
    assert latest(core).sections[0].id == work.id  # it keeps its place

    item(stores, "新事二", "又一件")
    stub.reply = rewrite(True)
    run(core)
    sec = latest(core).section(work.id)
    assert sec.text == "我自己寫的。" and sec.proposal is not None and sec.proposal.text == "Sai 的新寫法。"
    assert view(core)["sections"][0]["proposal"] == {"heading": "工作", "text": "Sai 的新寫法。"}

    dismissed = answer(core, work.id, {"action": "dismiss", "base_rev": sec.rev})
    assert dismissed.kind == "PROPOSAL_DISMISSED" and dismissed.section(work.id).proposal is None
    # The same inputs do not bring the same proposal back.
    item(stores, "新事三", "再一件")
    run(core)
    assert latest(core).section(work.id).proposal is None


def test_accepting_a_proposal_keeps_the_section_the_persons(stores):
    item(stores, "沉澱", "決策前需要時間沉澱")
    item(stores, "早起", "每天早上五點起床")
    core, stub = make_core(stores, _two_sections)
    run(core)
    work = latest(core).sections[0]
    edit_section(core.portrait.store, WS, work.id, {"text": "我自己寫的。", "base_rev": work.rev})
    item(stores, "新事", "新的事")
    stub.reply = lambda p: json.dumps({"title": "t", "sections": [{"id": work.id, "heading": "工作", "propose": True,
                                       "sentences": [{"text": "提案。", "cites": [code_for(p, "沉澱")]}]}]})
    run(core)
    sec = latest(core).section(work.id)
    accepted = answer(core, work.id, {"action": "accept", "base_rev": sec.rev})
    after = accepted.section(work.id)
    assert (accepted.kind, after.author, after.text, after.proposal, after.sentences) == (
        "PROPOSAL_ACCEPTED", AUTHOR_USER, "提案。", None, ())


def test_an_edit_from_an_old_rev_is_refused_only_for_that_section(stores):
    item(stores, "沉澱", "決策前需要時間沉澱")
    item(stores, "早起", "每天早上五點起床")
    core, _ = make_core(stores, _two_sections)
    run(core)
    work, life = latest(core).sections
    edit_section(core.portrait.store, WS, work.id, {"text": "一", "base_rev": work.rev})
    with pytest.raises(PortraitError) as err:
        edit_section(core.portrait.store, WS, work.id, {"text": "二", "base_rev": work.rev})
    assert (err.value.status, err.value.extra["current_rev"]) == (409, work.rev + 1)
    # Another section with its own rev still saves.
    assert edit_section(core.portrait.store, WS, life.id, {"text": "三", "base_rev": life.rev}).section(life.id).text == "三"
    with pytest.raises(PortraitError) as err:
        edit_section(core.portrait.store, WS, life.id, {"text": "長" * (USER_SECTION_CHARS + 1), "base_rev": life.rev + 1})
    assert err.value.status == 413


def test_an_edit_during_a_run_stays_the_persons(stores):
    item(stores, "沉澱", "決策前需要時間沉澱")
    item(stores, "早起", "每天早上五點起床")
    core, stub = make_core(stores, _two_sections)
    run(core)
    work = latest(core).sections[0]
    item(stores, "新事", "新的事")
    stub.gate = threading.Event()
    stub.reply = lambda p: json.dumps({"title": "t", "sections": [
        {"id": work.id, "heading": "工作", "sentences": [{"text": "Sai 改寫。", "cites": [code_for(p, "沉澱")]}]},
        {"id": None, "heading": "生活", "sentences": [{"text": "生活句。", "cites": [code_for(p, "早起")]}]}]},
        ensure_ascii=False)
    core.portrait.refresh("button", "zh-TW")
    # The run holds no lock the edit needs, and a second run is refused while it waits.
    edit_section(core.portrait.store, WS, work.id, {"text": "我寫的。", "base_rev": work.rev})
    with pytest.raises(PortraitError) as err:
        core.portrait.refresh("button", "zh-TW")
    assert (err.value.status, err.value.code) == (409, "portrait_running")
    stub.gate.set()
    core.portrait.wait()
    sec = latest(core).section(work.id)
    assert (sec.author, sec.text) == (AUTHOR_USER, "我寫的。") and latest(core).kind == "SAI_RUN"


# --- deleted chats and the cursor --------------------------------------------------------------


def test_deleting_a_chat_hides_its_sentences_at_once_and_rewrites_later(stores):
    thread, _ = say(stores, "我最近在學陶藝")
    item(stores, "沉澱", "決策前需要時間沉澱")
    core, stub = make_core(stores, reply_citing("陶藝", "沉澱"))
    run(core)
    assert len(sentences(core)) == 2
    core.delete_thread(thread.id)
    assert [s["text"] for s in sentences(core)] == ["關於沉澱的一句。"]
    from sai.runtime.context import ContextAssembler  # noqa: F401 — the same check feeds the chat digest
    from sai.runtime.self_portrait import context_block

    block, _ = context_block(core, WS, latest(core))
    assert "陶藝" not in block and "沉澱" in block
    age_runs(core, 25)
    stub.reply = reply_citing("沉澱")
    tick(core)
    assert len(stub.prompts) == 2 and "陶藝" not in stub.prompts[-1]


def test_a_deleted_chat_is_never_read(stores):
    thread, _ = say(stores, "這段已經刪掉")
    say(stores, "我最近在學陶藝")
    core, stub = make_core(stores, reply_citing("陶藝"))
    core.delete_thread(thread.id)
    run(core)
    assert "已經刪掉" not in stub.prompts[0]


def test_the_cursor_reads_only_new_messages_within_the_budget(stores):
    conv = stores["conversations"]
    thread, first = say(stores, "第一則，學陶藝")
    core, stub = make_core(stores, reply_citing("陶藝"))
    run(core)
    # Same-second messages after the cursor are read once each, oldest first, up to the budget.
    for n in range(14):
        conv.append_message(thread_id=thread.id, role="USER", content=f"新訊息{n:02d}" + "字" * 990, workspace_id=WS)
    stub.reply = reply_citing("新訊息00")
    run(core)
    prompt = stub.prompts[-1]
    read = messages_read(prompt)
    assert "第一則" not in prompt and read == [f"{n:02d}" for n in range(len(read))]
    assert sum(len(t) for c, t in codes(prompt).items() if c.startswith("m")) <= MESSAGES_CHARS + 20 * len(read)
    assert 0 < len(read) < 14
    assert latest(core).input_digest.endswith(":more")
    stub.reply = reply_citing(f"新訊息{len(read):02d}")
    run(core)
    again = messages_read(stub.prompts[-1])
    assert again and again[0] == f"{len(read):02d}" and not set(again) & set(read)


def test_the_first_version_reads_the_newest_messages_only(stores):
    thread, _ = say(stores, "最舊的一則")
    for n in range(14):
        say(stores, f"較新{n:02d}" + "字" * 990, thread=thread)
    core, stub = make_core(stores, reply_citing("較新13"))
    run(core)
    prompt = stub.prompts[0]
    assert "最舊的一則" not in prompt and "較新13" in prompt and "較新00" not in prompt


# --- tenants, deletion and old rows -------------------------------------------------------------


def test_tenants_never_read_each_other(stores):
    foreign = item(stores, "別人的", "另一個 Workspace 的事", ws=OTHER)
    item(stores, "沉澱", "決策前需要時間沉澱")
    core_a, stub_a = make_core(stores, reply_citing("沉澱"))
    run(core_a)
    assert "另一個 Workspace" not in stub_a.prompts[0]
    core_b, _ = make_core(stores, reply_citing("另一個"), ws=OTHER)
    assert core_b.portrait.state()["portrait"] is None
    run(core_b)
    files = core_a.portrait.store.tenant_files(WS)
    assert all(json.loads(line)["tenant_id"] == WS for line in files["portrait"].read_text("utf-8").splitlines())
    # A pc cite counts only inside its own tenant.
    v = latest(core_b)
    forged = PortraitVersion(**{**v.__dict__, "tenant_id": WS, "id": "por_forged00000", "version": 9})
    core_a.portrait.store.append_version(forged)
    assert all(s["cites"][0]["id"] != foreign.id for s in sentences(core_a))
    assert view(core_a)["sections"] == []


def test_tenant_ids_cannot_leave_the_folder(stores):
    store = stores["portrait"]
    for bad in ("../x", "a/b", ".hidden", "", "x" * 65):
        with pytest.raises(ValueError):
            store.tenant_files(bad)


def test_a_reset_deletes_this_tenant_only_and_restore_brings_it_back(stores):
    item(stores, "沉澱", "決策前需要時間沉澱")
    item(stores, "別人", "B 的事", ws=OTHER)
    core_a, _ = make_core(stores, reply_citing("沉澱"), persist_world=True)
    core_b, _ = make_core(stores, reply_citing("B 的事"), ws=OTHER)
    run(core_a)
    run(core_b)
    reset = core_a.world_reset
    result = reset.reset(actor="test", confirm=RESET_CONFIRM_VALUE)
    assert latest(core_a) is None and not stores["portrait"].tenant_files(WS)["portrait"].exists()
    assert latest(core_b) is not None and result.counts["portrait_versions"] == 1
    reset.restore(snapshot_id=result.snapshot_id, actor="test")
    assert latest(core_a) is not None


def test_a_reset_during_a_run_succeeds_and_the_run_writes_nothing(stores):
    item(stores, "沉澱", "決策前需要時間沉澱")
    core, stub = make_core(stores, reply_citing("沉澱"), persist_world=True)
    reset = core.world_reset
    stub.gate = threading.Event()
    core.portrait.refresh("button", "zh-TW")
    reset.reset(actor="test", confirm=RESET_CONFIRM_VALUE)
    stub.gate.set()
    core.portrait.wait()
    assert latest(core) is None and core.portrait.state()["last_outcome"]["outcome"] == "discarded"


def test_rows_of_schema_version_1_still_load(stores):
    store = stores["portrait"]
    path = store.tenant_files(WS)["portrait"]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(FIXTURE.read_text("utf-8"), encoding="utf-8")
    v = store.latest(WS)
    assert (v.schema_version, v.version, v.title, len(v.sections)) == (1, 2, "Sai 認識的你", 2)
    assert v.sections[1].author == AUTHOR_USER and v.sections[0].sentences[0].cites[0].kind == "pc"
    assert v.cursor.ids_at == ("msg_000000000001",)


def test_http_routes(stores, monkeypatch):
    from tests.test_excerpts_m2 import _call
    from tests.test_reset_context_workspace import _serve

    item(stores, "沉澱", "決策前需要時間沉澱")
    core, stub = make_core(stores, reply_citing("沉澱"))
    httpd, base = _serve(monkeypatch, core)
    try:
        status, body = _call("GET", f"{base}/v1/self/portrait")
        assert status == 200 and body["portrait"] is None and body["enabled"] is True and body["has_material"]
        status, body = _call("POST", f"{base}/v1/self/portrait/refresh", {"trigger": "open", "locale": "zh-TW"})
        assert (status, body["started"]) == (202, True)
        core.portrait.wait()
        status, body = _call("GET", f"{base}/v1/self/portrait")
        sec = body["portrait"]["sections"][0]
        assert body["last_run"]["outcome"] == "written" and sec["items"]
        assert sec["sentences"][0]["cites"][0]["claim_id"]
        status, body = _call("POST", f"{base}/v1/self/portrait/sections/{sec['id']}",
                             {"text": "我寫的", "base_rev": sec["rev"]})
        assert status == 200 and body["portrait"]["sections"][0]["author"] == "USER"
        status, body = _call("POST", f"{base}/v1/self/portrait/sections/{sec['id']}",
                             {"text": "再寫", "base_rev": sec["rev"]})
        assert (status, body["error"]) == (409, "section_conflict")
        status, body = _call("PUT", f"{base}/v1/about-you/settings", {"portrait_enabled": False})
        assert status == 200 and body["portrait_enabled"] is False and body["reading_enabled"] is True
        status, body = _call("POST", f"{base}/v1/self/portrait/refresh", {"trigger": "button"})
        assert (status, body["error"]) == (409, "portrait_off")
        # A write from a foreign page is refused before anything runs.
        status, _ = _call("POST", f"{base}/v1/self/portrait/refresh", {"trigger": "button"}, origin="https://evil.example")
        assert status == 403
    finally:
        httpd.shutdown()
    assert len(stub.prompts) == 1


def test_the_sandbox_provider_writes_a_mock_article(stores):
    from sai.sandbox.provider import demo_router

    item(stores, "沉澱", "決策前需要時間沉澱")
    say(stores, "我最近在學陶藝")
    core = SaiCore(router=demo_router(), prefer_mock=True, development_mode=True, workspace_id=WS, **stores)
    run(core, "open")
    v = latest(core)
    assert v is not None and v.run["mock"] == "sandbox scripted portrait" and v.title.startswith("MOCK")


def test_the_article_never_reaches_growth_or_world(stores):
    import pathlib

    import sai

    root = pathlib.Path(sai.__file__).parent
    readers = [*root.glob("cognition/*.py"), *root.glob("runtime/growth*.py"), *root.glob("runtime/world_router.py"),
               *root.glob("runtime/domain*.py")]
    assert readers
    for path in readers:
        assert "self_portrait" not in path.read_text(encoding="utf-8"), path.name
    item(stores, "沉澱", "決策前需要時間沉澱")
    core, _ = make_core(stores, reply_citing("沉澱"))
    before = (len(stores["personal_context"].raw_rows()), core.growth.candidates.stats())
    run(core)
    assert (len(stores["personal_context"].raw_rows()), core.growth.candidates.stats()) == before


# --- review round: replies with nothing left, wrong types, stale proposals, files, the switch ----


def _propose_for(section_id: str, needle: str, text: str = "Sai 的新寫法。") -> Callable[[str], str]:
    def build(prompt: str) -> str:
        return json.dumps({"title": "t", "sections": [
            {"id": section_id, "heading": "工作", "propose": True,
             "sentences": [{"text": text, "cites": [code_for(prompt, needle)]}]}]}, ensure_ascii=False)
    return build


def _edited_with_proposal(stores: dict[str, Any], needle: str,
                          new_input: Callable[[], Any] = lambda: None) -> tuple[SaiCore, _Stub, str]:
    """An article whose first section the person rewrote, then a run that proposes new text for it citing `needle`
    and writes a Sai section 「生活」. `new_input` adds what that run reads besides one new item."""
    core, stub = make_core(stores, _two_sections)
    run(core)
    work = latest(core).sections[0]
    edit_section(core.portrait.store, WS, work.id, {"text": "我自己寫的。", "base_rev": work.rev})
    item(stores, "新事", "新的事")
    new_input()
    stub.reply = lambda p: json.dumps({"title": "t", "sections": [
        {"id": work.id, "heading": "工作", "propose": True,
         "sentences": [{"text": "Sai 的新寫法。", "cites": [code_for(p, needle)]}]},
        {"id": None, "heading": "生活", "sentences": [{"text": "生活句。", "cites": [code_for(p, "早起")]}]}]},
        ensure_ascii=False)
    run(core)
    assert view(core)["sections"][0]["proposal"] is not None
    return core, stub, work.id


def test_a_reply_with_nothing_left_keeps_sais_sections_beside_an_earlier_proposal(stores):
    item(stores, "沉澱", "決策前需要時間沉澱")
    item(stores, "早起", "每天早上五點起床")
    core, stub, _ = _edited_with_proposal(stores, "沉澱")
    before = latest(core)
    item(stores, "新事二", "又一件")
    stub.reply = json.dumps({"title": "t", "sections": [
        {"id": None, "heading": "h", "sentences": [{"text": "沒有依據。", "cites": ["c99"]}]}]})
    run(core)
    assert core.portrait.store.runs(WS)[-1].outcome == "all_dropped"
    assert latest(core).id == before.id and any(s.heading == "生活" for s in latest(core).sections)


def test_a_reply_with_only_a_proposal_keeps_sais_sections(stores):
    item(stores, "沉澱", "決策前需要時間沉澱")
    item(stores, "早起", "每天早上五點起床")
    core, stub = make_core(stores, _two_sections)
    run(core)
    work = latest(core).sections[0]
    edit_section(core.portrait.store, WS, work.id, {"text": "我自己寫的。", "base_rev": work.rev})
    sai_before = [s.id for s in latest(core).sections if s.author == "SAI"]
    assert sai_before
    item(stores, "新事", "新的事")
    stub.reply = lambda p: json.dumps({"title": "t", "sections": [
        {"id": work.id, "heading": "工作", "propose": True,
         "sentences": [{"text": "Sai 的新寫法。", "cites": [code_for(p, "沉澱")]}]}]}, ensure_ascii=False)
    run(core)
    assert view(core)["sections"][0]["proposal"] is not None
    assert [s.id for s in latest(core).sections if s.author == "SAI"] == sai_before


def test_a_cite_in_full_width_brackets_is_read(stores):
    item(stores, "沉澱", "決策前需要時間沉澱")
    core, stub = make_core(stores, lambda p: json.dumps({"title": "t", "sections": [
        {"id": None, "heading": "h", "sentences": [{"text": "句。", "cites": [f"【{code_for(p, '沉澱')}】"]}]}]},
        ensure_ascii=False))
    run(core)
    assert core.portrait.store.runs(WS)[-1].outcome == "written"


@pytest.mark.parametrize("bad", [{"keep": 5}, {"sentences": [{"text": "x", "cites": 3}]}, {"sentences": "x"},
                                 {"keep": [1]}])
def test_a_reply_with_a_field_of_the_wrong_type_is_an_invalid_reply(stores, bad):
    item(stores, "沉澱", "決策前需要時間沉澱")
    core, stub = make_core(stores, reply_citing("沉澱"))
    run(core)
    first = latest(core).id
    item(stores, "新事", "新的事")
    stub.reply = json.dumps({"title": "t", "sections": [{"id": None, "heading": "h", **bad}]})
    run(core)
    last = core.portrait.store.runs(WS)[-1]
    assert (last.outcome, last.error, latest(core).id) == ("invalid_reply", "ReplyShapeError", first)


def test_a_proposal_whose_cite_is_gone_is_hidden_refused_and_cleared(stores):
    item(stores, "沉澱", "決策前需要時間沉澱")
    item(stores, "早起", "每天早上五點起床")
    said: list = []
    core, stub, work_id = _edited_with_proposal(stores, "陶藝", lambda: said.append(say(stores, "我最近在學陶藝")))
    thread = said[0][0]
    rev = latest(core).section(work_id).rev
    core.delete_thread(thread.id)
    assert view(core)["sections"][0]["proposal"] is None
    with pytest.raises(PortraitError) as err:
        answer(core, work_id, {"action": "accept", "base_rev": rev})
    assert (err.value.status, err.value.code) == (409, "proposal_stale")
    item(stores, "新事二", "又一件")
    stub.reply = reply_citing("沉澱")
    run(core)
    assert latest(core).kind == "SAI_RUN" and latest(core).section(work_id).proposal is None


def test_a_proposal_is_hidden_when_the_page_switch_goes_off(stores):
    stores["about_you"].save(WS, "# 興趣\n\n我喜歡登山", None)
    item(stores, "沉澱", "決策前需要時間沉澱")
    item(stores, "早起", "每天早上五點起床")
    core, _, _ = _edited_with_proposal(stores, "登山")
    stores["about_you"].set_setting(WS, READING_ENABLED, False)
    assert view(core)["sections"][0]["proposal"] is None


def test_a_dismissed_proposal_returns_when_its_input_or_its_text_changes(stores):
    guess = item(stores, "內向", "可能偏內向", guess=True)
    item(stores, "沉澱", "決策前需要時間沉澱")
    item(stores, "早起", "每天早上五點起床")
    core, stub, work_id = _edited_with_proposal(stores, "內向")
    stub.reply = _propose_for(work_id, "內向")
    answer(core, work_id, {"action": "dismiss", "base_rev": latest(core).section(work_id).rev})
    item(stores, "新事二", "又一件")
    run(core)
    assert latest(core).section(work_id).proposal is None  # the same text on the same inputs stays dismissed
    stores["personal_context"].confirm(guess.id)  # the same item id, its content changed
    run(core)
    assert latest(core).section(work_id).proposal is not None
    answer(core, work_id, {"action": "dismiss", "base_rev": latest(core).section(work_id).rev})
    item(stores, "新事三", "再一件")
    stub.reply = _propose_for(work_id, "內向", text="Sai 換一種寫法。")
    run(core)
    assert latest(core).section(work_id).proposal.text == "Sai 換一種寫法。"


def test_a_page_quote_no_longer_on_the_page_is_hidden(stores):
    stores["about_you"].save(WS, "# 興趣\n\n我喜歡登山", None)
    item(stores, "沉澱", "決策前需要時間沉澱")
    core, _ = make_core(stores, reply_citing("登山", "沉澱"))
    run(core)
    assert len(sentences(core)) == 2
    stores["about_you"].save(WS, "# 興趣\n\n我喜歡游泳", stores["about_you"].latest_version(WS).version_id)
    assert [s["text"] for s in sentences(core)] == ["關於沉澱的一句。"]


def test_cite_markers_of_every_form_are_stripped(stores):
    item(stores, "沉澱", "決策前需要時間沉澱")
    text = "一句[c1, m2]。二句（c1、p3）。三句【m2】。四句(g1; s2)。"
    core, _ = make_core(stores, lambda p: json.dumps({"title": "t", "sections": [{"id": None, "heading": "h",
                        "sentences": [{"text": text, "cites": [code_for(p, "沉澱")]}]}]}, ensure_ascii=False))
    run(core)
    assert [s["text"] for s in sentences(core)] == ["一句。二句。三句。四句。"]


def test_a_tenant_id_with_dots_never_shares_a_file_with_another_tenant(stores):
    store = stores["portrait"]
    assert set(store.tenant_files("a").values()).isdisjoint(store.tenant_files("a.runs").values())
    # The first run-log name is still read, and a reset of "a" leaves the version file of "a.runs" alone.
    legacy = store.directory().resolve() / "a.runs.jsonl"
    legacy.parent.mkdir(parents=True, exist_ok=True)
    legacy.write_text(json.dumps({"schema_version": 1, "tenant_id": "a", "trigger": "button",
                                  "outcome": "written", "input_digest": "x"}) + "\n", encoding="utf-8")
    assert [r.outcome for r in store.runs("a")] == ["written"]
    assert legacy in store.owned_files("a").values()
    store.append_version(PortraitVersion(tenant_id="a.runs", version=1, kind="SAI_RUN", locale="zh-TW", title="t",
                                         sections=(), cursor=None, input_digest=""))
    assert store.tenant_files("a.runs")["portrait"] == legacy
    assert legacy not in store.owned_files("a").values()


@pytest.mark.parametrize("reply", [reply_citing("沉澱"), "not json"])
def test_switching_off_during_a_run_keeps_nothing_of_it(stores, reply):
    item(stores, "沉澱", "決策前需要時間沉澱")
    core, stub = make_core(stores, reply)
    stub.gate = threading.Event()
    core.portrait.refresh("button", "zh-TW")
    stores["about_you"].set_setting(WS, PORTRAIT_ENABLED, False)
    stub.gate.set()
    core.portrait.wait()
    assert latest(core) is None and core.portrait.store.runs(WS) == []
    assert core.portrait.state()["last_outcome"]["outcome"] == "portrait_off"
