"""SAI-352: a source longer than one growth request is read to its end, part by part (ADR-141).

Synthetic providers on a real router and a real HTTP server. No network, no keys, no paid calls.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any

import pytest

from sai.cognition.capabilities import CognitivePlane
from sai.cognition.growth_engine import (
    MAX_INPUT_CHARS,
    GrowthInput,
    GrowthOrigin,
    build_extraction_prompt,
    extraction_system_prompt,
)
from sai.knowledge.auto_growth import CODEX_OVERHEAD, AutoGrowth
from sai.models.schema import ModelRequest, ModelResponse
from sai.runtime import growth_parts, understand
from tests.knowledge.test_auto_growth import (
    Model,
    drain,
    import_files,
    plan_router,
    server,
    shown,
    turn_off,
    turn_on,
    use,
    view,
)
from tests.knowledge.test_intake_collection import http, post

__all__ = ["server"]

LINE = re.compile(r"^\[(segment\.\d+)[^\]]*\] (.*)$", re.MULTILINE)
OLD_LINE = re.compile(r"^\[(segment\.\d+)\]\n(.*)$", re.MULTILINE)
NAMED = re.compile(r"(概念[^：。]+)：([^。]+。)")
#: Forty-six different characters, one for each made-up concept name.
LETTERS = "天地玄黃宇宙洪荒日月盈昃辰宿列張寒來暑往秋收冬藏閏餘成歲律呂調陽雲騰致雨露結為霜金生麗水玉出"
FILLER = "這一段是一般的說明文字，用來把文件拉長，沒有定義任何名詞。" * 6


class Reader(Model):
    """Answers a part with the concepts its text defines, `概念甲：定義。`, each with that sentence as its quote."""

    def __init__(self, name: str = "qwen", model: str = "qwen-a") -> None:
        super().__init__(name, model)
        self.asked: list[str] = []
        self.requests: list[ModelRequest] = []
        self.same: list[list[str]] = []
        self.bad: set[str] = set()
        self.quote: Callable[[str], str] = lambda text: text
        self.on: dict[str, Callable[[], None]] = {}
        self.fail: dict[str, str] = {}

    def generate_request(self, req: ModelRequest, model: str | None = None) -> ModelResponse:
        if "key_points" in (req.system or ""):
            return super().generate_request(req, model)
        found = re.match(r"PART (\d+) OF", req.prompt)
        what = f"part {found[1]}" if found else "merge" if req.prompt.startswith("ITEMS") else "whole"
        self.asked.append(what)
        self.requests.append(req)
        if what in self.on:
            self.on[what]()
        if code := self.fail.get(what):
            return ModelResponse(
                text="", provider=self.name, model=model or self.model, status="error", error=code, error_code=code
            )
        return ModelResponse(
            text="not json" if what in self.bad else json.dumps(self.answer(what, req.prompt), ensure_ascii=False),
            provider=self.name,
            model=model or self.model,
            status="ok",
            usage=self.usage,
        )

    def answer(self, what: str, prompt: str) -> dict[str, Any]:
        if what == "merge":
            ids = {
                name: cid for cid, name in re.findall(r"^(\S+) \| concept \| [^|]* \| ([^:]+):", prompt, re.MULTILINE)
            }
            return {"same": [[ids[name] for name in group if name in ids] for group in self.same]}
        rows = [
            {"name": name, "definition": says, "segment_id": sid, "quote": self.quote(f"{name}：{says}")}
            for sid, text in (OLD_LINE if what == "whole" else LINE).findall(prompt)
            for name, says in NAMED.findall(text)
        ]
        if what != "whole":
            return {"concepts": rows, "claims": []}
        return {
            "concepts": [
                {
                    "canonical_name": row["name"],
                    "description": row["definition"],
                    "origin": "SOURCE_GROUNDED",
                    "rationale": "reusable",
                    "segment_id": row["segment_id"],
                    "support": row["quote"],
                }
                for row in rows
            ]
        }


def text_of(**said: str) -> str:
    """Paragraphs that make at least six parts. `said` puts sentences into the part of that number, from p1."""
    each = understand.WINDOW_CHARS // len(FILLER) + 1
    paragraphs = []
    for n in range(1, 7):
        paragraphs += [said.get(f"p{n}", ""), *[f"{n}-{k} {FILLER}" for k in range(each)]]
    return "</p><p>".join([*filter(None, paragraphs), said.get("last", "")])


def reader(core: Any) -> Reader:
    model = Reader()
    core.router.providers["qwen"] = model
    return model


def concepts(core: Any) -> dict[str, Any]:
    return {c.title: c for c in core.growth.candidates.list(owner=core.growth.ref, limit=1000)}


def test_a_concept_only_in_the_last_part_becomes_a_candidate(server) -> None:
    core, base, _router = server
    model = reader(core)
    turn_on(base)
    [sid] = import_files(
        base, {"a.html": "甲"}, body=text_of(p1="概念開頭：第一段的定義。", last="概念結尾：只有最後一段有。")
    )
    drain(core)

    assert {"概念開頭", "概念結尾"} <= set(concepts(core))
    assert view(base, sid)["growth"]["state"] == "done"
    assert len([a for a in model.asked if a.startswith("part")]) > 3


def grown_from(core: Any, base: str, model: Reader, **said: str) -> tuple[Reader, str]:
    turn_on(base)
    [sid] = import_files(base, {"a.html": "甲"}, body=text_of(**said))
    return model, sid


def growth(base: str, sid: str) -> dict[str, Any]:
    return view(base, sid)["growth"]


def events(core: Any, sid: str) -> list[Any]:
    run = sid.removeprefix("source.ingest.")
    return [e for e in core.growth.growth.list(owner=core.growth.ref, limit=1000) if e.run_id == run]


def go_on(core: Any) -> None:
    """The queue may send again: the route is healthy and nothing holds it."""
    core.router.health.clear()
    core.auto_growth._hold = None
    drain(core)


def restart(core: Any) -> None:
    core.auto_growth.release()
    core.auto_growth = core.library_jobs.auto_growth = AutoGrowth(core)
    core.auto_growth._queue_organize = lambda: None


def press(base: str, sid: str) -> None:
    assert post(base, "/v1/library/auto-growth/retry", {"source_id": sid})[0] == 200


def grow_by_the_old_rule(core: Any, base: str, monkeypatch, **said: str) -> tuple[Reader, str]:
    with monkeypatch.context() as patch:
        patch.setattr(growth_parts, "is_long", lambda _text: False)
        model, sid = grown_from(core, base, reader(core), **said)
        drain(core)
    assert model.asked == ["whole"] and len(events(core, sid)) == 1
    core.auto_growth.long.clear()
    return model, sid


def test_a_source_of_12000_characters_is_one_request_with_the_same_prompt(server) -> None:
    core, base, _router = server
    model = reader(core)
    turn_on(base)
    [sid] = import_files(base, {"a.html": "甲"}, body="概念短：短文也有。" + "字" * 11_000)
    segments = core.library.segments(sid)
    text = core.auto_growth._text(segments)
    room = MAX_INPUT_CHARS - len(text)
    segments[-1].text += "尾" * room
    core.library.segments = lambda _sid: segments
    drain(core)

    source = core.library._find_source(sid)
    pass_input = GrowthInput(
        origin=GrowthOrigin.ACTIVATED_SOURCE,
        reference=sid.removeprefix("source.ingest."),
        text=core.auto_growth._text(segments),
        source_ref=sid,
        title=source.title,
        source_authority=source.metadata.get("transcript_authority"),
    )
    assert len(pass_input.text) == MAX_INPUT_CHARS and model.asked == ["whole"]
    [request] = model.requests
    marks = re.compile(r"[0-9a-f]{12} (?=BEGIN|END)")
    assert marks.sub("", request.prompt) == marks.sub("", build_extraction_prompt(pass_input, []))
    assert request.system == extraction_system_prompt() and request.max_tokens == 8192
    assert "parts" not in growth(base, sid) and "reading" not in events(core, sid)[0].metadata
    assert not understand.store_file(core.library).exists()


def test_the_page_says_how_many_parts_were_read(server) -> None:
    core, base, _router = server
    model, sid = grown_from(core, base, reader(core), last="概念結尾：只有最後一段有。")
    assert growth(base, sid) == {"state": "pending", "reason": None, "until": None}
    drain(core)
    total = len(understand.windows(core.library.segments(sid)))
    assert growth(base, sid) == {
        "state": "done",
        "reason": None,
        "until": None,
        "parts": {"read": total, "total": total},
    }
    assert model.asked == [f"part {n + 1}" for n in range(total)], "one concept needs no merge request"
    [event] = events(core, sid)
    assert event.metadata["reading"] == {"v": 1, "parts": total, "read": total, "merged": True}


def test_a_concept_in_several_parts_is_one_candidate_with_each_quote(server) -> None:
    core, base, _router = server
    model = reader(core)
    model.same = [["概念甲", "概念甲的別名"]]
    said = {
        "p1": "概念甲：開頭說到。",
        "p3": "概念 甲：中間說到。",
        "p5": "概念甲的別名：後面說到。",
        "last": "概念乙：另一個。",
    }
    grown_from(core, base, model, **said)
    drain(core)

    found = concepts(core)
    assert set(found) == {"概念甲", "概念乙"} and model.asked[-1] == "merge"
    one = found["概念甲"]
    quotes = one.metadata["quotes"]
    assert quotes["v"] == 1
    assert [q["quote"] for q in quotes["items"]] == [
        "概念甲：開頭說到",
        "概念 甲：中間說到",
        "概念甲的別名：後面說到",
    ]
    assert len({q["segment_id"] for q in quotes["items"]}) == 3
    assert one.status == "CANDIDATE" and one.payload["aliases"] == ["概念甲的別名"]
    assert one.provenance["segment_id"] == quotes["items"][0]["segment_id"]
    assert one.provenance["support"] == f"{one.provenance['segment_id']}: 概念甲：開頭說到"
    assert one.provenance["origin"] == "SOURCE_GROUNDED" and one.source_refs


def test_a_concept_whose_quote_is_not_in_the_source_is_counted_and_not_written(server) -> None:
    core, base, _router = server
    model = reader(core)
    model.quote = lambda text: "原文裡沒有這句話的任何字" if "捏造" in text else text
    _model, sid = grown_from(core, base, model, p2="概念捏造：引文對不上。", last="概念真的：引文對得上。")
    drain(core)
    assert set(concepts(core)) == {"概念真的"}
    assert events(core, sid)[0].metadata["quotes_discarded"] == 1


@pytest.mark.parametrize("long", [False, True])
def test_a_short_and_a_long_source_have_one_quote_check(server, long) -> None:
    """The quote stands in the source, and nothing more: not whether the source only reports it, nor its figures."""
    core, base, _router = server
    model = reader(core)
    quotes = {"概念天數": "概念天數：要等", "概念捏造": "原文裡沒有這句話的任何字"}
    model.quote = lambda text: quotes.get(text.split("：")[0], text)
    said = {"p1": "概念天數：要等 12 天。", "p2": "概念捏造：引文對不上。", "last": "據說 概念傳言：一定會漲。"}
    turn_on(base)
    [sid] = import_files(base, {"a.html": "甲"}, body=text_of(**said) if long else "</p><p>".join(["", *said.values()]))
    drain(core)
    assert (model.asked == ["whole"]) is not long
    assert set(concepts(core)) == {"概念天數", "概念傳言"}
    assert events(core, sid)[0].metadata["quotes_discarded"] == 1


def named(letters: str) -> str:
    return "</p><p>".join(f"概念{ch}：這是定義。" for ch in letters)


def many(letters: str, **more: str) -> dict[str, str]:
    """Up to eight concepts in each part."""
    return {**{f"p{n + 1}": named(letters[n * 8 : n * 8 + 8]) for n in range(6)}, **more}


def names_of(letters: str) -> set[str]:
    return {f"概念{ch}" for ch in letters}


def test_a_source_gives_at_most_40_concepts_most_quotes_first_then_each_part_in_turn(server) -> None:
    core, base, _router = server
    _model, sid = grown_from(core, base, reader(core), **many(LETTERS[:43], last=named(LETTERS[24:32])))
    drain(core)
    left_out = names_of(LETTERS[15] + LETTERS[23] + LETTERS[39])
    assert set(concepts(core)) == names_of(LETTERS[:43]) - left_out, "those of the fourth part have two quotes each"
    assert events(core, sid)[0].metadata["over_bound"] == 3


def test_a_source_of_more_parts_than_places_is_covered_from_its_start_to_its_end(server) -> None:
    core, base, _router = server
    reader(core)
    count = len(LETTERS)
    filler = FILLER * (3300 // len(FILLER))
    turn_on(base)
    body = "</p><p>".join(["", *(f"概念{ch}：這是定義。{filler}" for ch in LETTERS)])
    [sid] = import_files(base, {"a.html": "甲"}, body=body)
    drain(core)
    assert growth(base, sid)["parts"] == {"read": count, "total": count}
    kept = set(concepts(core))
    left_out = [n for n, ch in enumerate(LETTERS) if f"概念{ch}" not in kept]
    assert len(kept) == 40 and names_of(LETTERS[0] + LETTERS[22] + LETTERS[-1]) <= kept
    assert not {n + 1 for n in left_out} & set(left_out), "no two parts side by side are left out"
    assert {3 * n // count for n in left_out} == {0, 1, 2}, "each third of the source gives up some"


@pytest.mark.parametrize("before, new", [(40, 1), (30, 16)])
def test_the_bound_is_for_one_version_of_a_document(server, before, new) -> None:
    core, base, _router = server
    reader(core)
    old, added = LETTERS[:before], LETTERS[before : before + new]
    first = text_of(**many(old))
    second = text_of(**many(old, last=named(added[:8]) + "</p><p>" + FILLER * 18 + "</p><p>" + named(added[8:])))
    turn_on(base)
    for body in (first, second):  # the same path again is a new version of the document
        [sid] = import_files(base, {"a.html": "甲"}, body=body)
        drain(core)
    assert set(concepts(core)) == names_of(old + added)
    [event] = events(core, sid)
    assert event.delta.concepts_added == new and event.metadata["over_bound"] == 0


def test_a_part_read_later_finds_no_place_in_a_source_that_gave_40(server) -> None:
    core, base, _router = server
    model = reader(core)
    model.bad = {"part 1"}
    turn_on(base)
    import_files(base, {"s.html": "短"}, body="</p><p>" + named(LETTERS[9]))
    drain(core)
    [sid] = import_files(base, {"a.html": "甲"}, body=text_of(**many(LETTERS)))
    drain(core)
    first = concepts(core)
    assert len(first) == len(LETTERS) - 8
    core.growth.reject(first[f"概念{LETTERS[8]}"].id)
    model.bad = set()
    press(base, sid)
    drain(core)
    assert len(concepts(core)) == 40 and events(core, sid)[0].metadata["over_bound"] == len(LETTERS) - 40


def test_the_concepts_of_an_older_version_take_no_place_of_a_part_read_later(server) -> None:
    core, base, _router = server
    model = reader(core)
    turn_on(base)
    old, new = LETTERS[:36], LETTERS[36:44]
    for body in (text_of(**many(old)), text_of(**many(old, last=named(new)))):
        [sid] = import_files(base, {"a.html": "甲"}, body=body)
        drain(core)
        model.bad = {f"part {growth(base, sid)['parts']['total']}"}
    assert set(concepts(core)) == names_of(old)
    model.bad = set()
    press(base, sid)
    drain(core)
    assert set(concepts(core)) == names_of(old + new)


def test_a_concept_another_source_gave_takes_one_of_the_40_places(server) -> None:
    core, base, _router = server
    reader(core)
    turn_on(base)
    import_files(base, {"s.html": "短"}, body="</p><p>" + named(LETTERS[0]))
    drain(core)
    [sid] = import_files(base, {"a.html": "甲"}, body=text_of(**many(LETTERS[:41])))
    drain(core)
    [event] = events(core, sid)
    assert len(event.candidate_ids) == 40 and event.metadata["over_bound"] == 1


def test_a_rejected_concept_does_not_come_back_under_another_of_its_names(server) -> None:
    core, base, _router = server
    model = reader(core)
    turn_on(base)
    import_files(base, {"s.html": "短"}, body="</p><p>概念舊名：短文說的。")
    drain(core)
    core.growth.reject(concepts(core)["概念舊名"].id)
    model.same = [["概念新名", "概念舊名"]]
    said = {"p1": "概念新名：開頭說到。", "p3": "概念舊名：中間說到。", "last": "概念結尾：最後。"}
    import_files(base, {"a.html": "甲"}, body=text_of(**said))
    drain(core)
    assert set(concepts(core)) == {"概念舊名", "概念結尾"}


def test_a_concept_the_person_renamed_does_not_come_back_under_its_old_name(server, monkeypatch) -> None:
    core, base, _router = server
    _model, _sid = grow_by_the_old_rule(core, base, monkeypatch, **SAID)
    changes = {"fields": {"canonical_name": "開場原則"}, "expected_revision": 0}
    core.growth.revise(concepts(core)["概念開頭"].id, **changes)
    restart(core)
    drain(core)
    assert set(concepts(core)) == {"開場原則", "概念留著", "概念結尾"}


def test_a_concept_merged_into_another_is_not_met_again_by_itself(server) -> None:
    core, base, _router = server
    model = reader(core)
    model.bad = {"part 2"}
    said = {"p1": "概念併掉：第一段。", "p2": "概念二：第二段。", "last": "概念留下：最後。"}
    _model, sid = grown_from(core, base, model, **said)
    drain(core)
    found = concepts(core)
    core.growth.candidates.merge(found["概念留下"].id, [found["概念併掉"].id])
    model.bad = set()
    press(base, sid)
    drain(core)
    after = concepts(core)
    assert set(after) == {*found, "概念二"}
    assert set(events(core, sid)[0].candidate_ids) == {after["概念留下"].id, after["概念二"].id}


def test_a_later_unusable_answer_does_not_hide_a_good_one(server) -> None:
    core, base, _router = server
    model = reader(core)
    model.fail = {"part 3": "TIMEOUT"}
    _model, sid = grown_from(core, base, model, p1="概念開頭：第一段。", last="概念結尾：最後一段。")
    drain(core)
    good = next(row for row in understand._rows(core.library) if row["phase"] == "map:0")
    understand._append(core.library, {**good, "text": "not json", "bad": True})
    model.fail = {}
    press(base, sid)
    go_on(core)
    assert model.asked.count("part 1") == 1
    assert growth(base, sid)["state"] == "done" and set(concepts(core)) == {"概念開頭", "概念結尾"}


@pytest.mark.parametrize("stop", ["rate limit", "restart"])
@pytest.mark.parametrize("still_bad", [False, True])
def test_one_press_asks_each_unusable_part_once_more_also_after_a_stop(server, monkeypatch, stop, still_bad) -> None:
    core, base, _old = server
    use(core, plan_router())
    model = core.router.providers["codex_subscription"] = Reader("codex_subscription", "")
    model.bad = {"part 2", "part 4"}
    said = {"p1": "概念開頭：第一段。", "p2": "概念二：第二段。", "p4": "概念四：第四段。", "last": "概念結尾：最後。"}
    _model, sid = grown_from(core, base, model, **said)
    drain(core)
    assert growth(base, sid)["state"] == "failed"

    sent = len(model.asked)
    model.bad = {"part 2", "part 4"} if still_bad else set()
    press(base, sid)
    [item] = [i for i in core.auto_growth.queue().pending() if i["step"] == "growth"]
    estimate = core.auto_growth._requests([item], "codex_subscription", 3500)
    if stop == "rate limit":
        model.fail = {"part 4": "RATE_LIMITED"}
        drain(core)
        assert growth(base, sid)["state"] == "pending" and model.asked[sent:] == ["part 2", "part 4"]
        model.fail = {}
        sent += 1  # the refused request brought nothing, so part 4 leaves once more
    else:
        _cut(monkeypatch, core.auto_growth, "settle", after=True)
        with pytest.raises(SystemExit):
            drain(core)
        restart(core)
    [item] = [i for i in core.auto_growth.queue().items.values() if i["step"] == "growth"]
    assert len(core.auto_growth._requests([item], "codex_subscription", 3500)) == len(estimate) - 1, (
        "part 2 has its answer"
    )
    go_on(core)
    for _ in range(2):
        restart(core)
        go_on(core)
    asked_again = model.asked[sent:] if stop == "restart" else ["part 2", *model.asked[sent + 1 :]]
    assert asked_again == ["part 2", "part 4", *([] if still_bad else ["merge"])]
    assert len(estimate) == 3
    assert growth(base, sid)["state"] == ("failed" if still_bad else "done")

    if still_bad:
        sent, model.bad = len(model.asked), set()
        press(base, sid)
        drain(core)
        assert model.asked[sent:] == ["part 2", "part 4", "merge"] and growth(base, sid)["state"] == "done"


@pytest.mark.parametrize("code, state", [("TIMEOUT", "uncertain"), ("QUOTA_EXHAUSTED", "pending")])
def test_a_part_without_an_answer_ends_the_run_and_only_it_and_later_parts_are_sent_again(server, code, state) -> None:
    core, base, _old = server
    router = plan_router()
    use(core, router)
    model = router.providers["codex_subscription"] = Reader("codex_subscription", "")
    model.fail = {"part 3": code}
    _model, sid = grown_from(core, base, model, p1="概念開頭：第一段。", last="概念結尾：最後一段。")
    drain(core)
    assert model.asked == ["part 1", "part 2", "part 3"], "nothing leaves after a request without an answer"
    assert growth(base, sid)["state"] == state and growth(base, sid)["parts"]["read"] == 2
    assert concepts(core) == {} and events(core, sid) == []

    model.fail = {}
    if state == "uncertain":
        go_on(core)
        assert len(model.asked) == 3, "only the person sends a request again whose outcome is unknown"
        press(base, sid)
    go_on(core)
    total = growth(base, sid)["parts"]["total"]
    assert model.asked[3:] == [*(f"part {n}" for n in range(3, total + 1)), "merge"]
    assert set(concepts(core)) == {"概念開頭", "概念結尾"} and growth(base, sid)["state"] == "done"


def test_a_lost_merge_request_writes_nothing_until_the_person_asks_again(server) -> None:
    core, base, _router = server
    model = reader(core)
    model.fail = {"merge": "TIMEOUT"}
    _model, sid = grown_from(core, base, model, p1="概念開頭：第一段。", last="概念結尾：最後一段。")
    drain(core)
    assert model.asked.count("merge") == 1 and concepts(core) == {} and growth(base, sid)["state"] == "uncertain"
    model.fail, before = {}, len(model.asked)
    press(base, sid)
    go_on(core)
    assert model.asked[before:] == ["merge"] and len(concepts(core)) == 2


def test_an_unusable_part_leaves_the_source_partly_read_and_the_rest_is_kept(server) -> None:
    core, base, _router = server
    model = reader(core)
    model.bad = {"part 2"}
    _model, sid = grown_from(core, base, model, p1="概念開頭：第一段。", p2="概念二：第二段。", last="概念結尾：最後。")
    drain(core)
    got = growth(base, sid)
    assert (got["state"], got["reason"]) == ("failed", "unusable_answer")
    assert got["parts"]["read"] == got["parts"]["total"] - 1
    first = concepts(core)
    assert set(first) == {"概念開頭", "概念結尾"} and events(core, sid)[0].metadata["partial"] is True

    sent = len(model.asked)
    restart(core)
    drain(core)
    assert len(model.asked) == sent, "an answer that cannot be used is not asked for again by itself"

    model.bad = set()
    press(base, sid)
    drain(core)
    assert model.asked[sent:] == ["part 2", "merge"] and growth(base, sid)["state"] == "done"
    after = concepts(core)
    assert set(after) == {*first, "概念二"} and all(after[name] == first[name] for name in first)
    assert [e.delta.concepts_added for e in reversed(events(core, sid))] == [2, 1]


def test_an_unusable_merge_answer_keeps_the_concepts_as_the_parts_gave_them(server) -> None:
    core, base, _router = server
    model = reader(core)
    model.bad = {"merge"}
    _model, sid = grown_from(core, base, model, p1="概念開頭：第一段。", last="概念結尾：最後一段。")
    drain(core)
    assert growth(base, sid)["state"] == "done" and len(concepts(core)) == 2
    assert events(core, sid)[0].metadata["reading"]["merged"] is False


@pytest.mark.parametrize("when", ["part 2", "merge"])
def test_a_source_taken_away_during_the_run_gives_no_candidate(server, when) -> None:
    core, base, _router = server
    model = reader(core)
    _model, sid = grown_from(core, base, model, p1="概念開頭：第一段。", last="概念結尾：最後一段。")
    model.on[when] = lambda: core.library.delete(sid)
    drain(core)
    assert model.asked[-1] == when and concepts(core) == {} and events(core, sid) == []
    assert core.auto_growth.queue().items[f"growth:{sid}"]["state"] == "skipped"


def test_a_grant_turned_off_during_the_run_stops_it_and_the_next_grant_goes_on(server) -> None:
    core, base, _router = server
    model = reader(core)
    grant = turn_on(base)
    [sid] = import_files(base, {"a.html": "甲"}, body=text_of(last="概念結尾：最後一段。"))
    model.on["part 2"] = lambda: turn_off(base, grant)
    drain(core)
    assert model.asked == ["part 1", "part 2"] and growth(base, sid)["reason"] == "off"
    model.on = {}
    turn_on(base, include="waiting")
    drain(core)
    assert model.asked.count("part 1") == model.asked.count("part 2") == 1
    assert growth(base, sid)["state"] == "done" and "概念結尾" in concepts(core)


def test_the_token_limit_stops_between_two_parts(server) -> None:
    core, base, _router = server
    model = reader(core)
    model.usage = {"input_tokens": 9000, "output_tokens": 1000}
    turn_on(base, max_tokens=25_000)
    [sid] = import_files(base, {"a.html": "甲"}, body=text_of(last="概念結尾：最後一段。"))
    drain(core)
    assert model.asked == ["part 1", "part 2"], "20,000 used, and a part needs more than 5,000"
    got = growth(base, sid)
    assert (got["state"], got["reason"], got["parts"]["read"]) == ("pending", "token_budget", 2)


def _cut(monkeypatch, target: Any, name: str, *, after: bool, when: Callable[..., bool] = lambda *_a: True) -> None:
    """The process ends right before or after `name` runs."""
    real = getattr(target, name)

    def cut(*args: Any, **kwargs: Any) -> Any:
        if not when(*args):
            return real(*args, **kwargs)
        monkeypatch.setattr(target, name, real)
        if after:
            real(*args, **kwargs)
        raise SystemExit

    monkeypatch.setattr(target, name, cut)


@pytest.mark.parametrize(
    "point, uncertain, repeats",
    [("sent", True, 1), ("stored", True, 0), ("settled", False, 0), ("one candidate", False, 0), ("event", False, 0)],
)
def test_a_stop_at_any_point_loses_no_answer_and_writes_no_concept_twice(
    server, monkeypatch, point, uncertain, repeats
) -> None:
    core, base, _router = server
    model = reader(core)
    _model, sid = grown_from(core, base, model, p1="概念開頭：第一段。", last="概念結尾：最後一段。")
    if point == "sent":
        model.on["part 2"] = lambda: (_ for _ in ()).throw(SystemExit())
    elif point == "stored":
        _cut(monkeypatch, understand, "_append", after=True, when=lambda _lib, row: row["phase"] == "map:1")
    elif point == "settled":
        _cut(monkeypatch, core.auto_growth, "settle", after=True)
    elif point == "one candidate":
        _cut(monkeypatch, CognitivePlane, "propose_concept", after=True)
    else:
        _cut(monkeypatch, CognitivePlane, "record_growth", after=True)
    with pytest.raises(SystemExit):
        drain(core)
    model.on = {}
    restart(core)
    drain(core)
    if uncertain:
        assert growth(base, sid)["state"] == "uncertain" and concepts(core) == {}
        press(base, sid)
        drain(core)

    total = growth(base, sid)["parts"]["total"]
    assert growth(base, sid)["state"] == "done"
    assert len(model.asked) == total + 1 + repeats, "the parts and the merge, and again only what had no stored answer"
    rows = core.growth.candidates.list(owner=core.growth.ref, limit=1000)
    assert sorted(c.title for c in rows) == ["概念結尾", "概念開頭"]
    assert not any((c.metadata or {}).get("synonym_hits") for c in rows)
    [event] = events(core, sid)
    assert event.delta.concepts_added == 2 and set(event.candidate_ids) == {c.id for c in rows}


@pytest.mark.parametrize("provider", ["qwen", "codex_subscription"])
def test_the_estimate_is_the_requests_that_leave_and_no_less_than_what_is_counted(server, provider) -> None:
    core, base, _old = server
    if provider == "codex_subscription":
        use(core, plan_router())
    model = core.router.providers[provider] = Reader(provider, "" if provider != "qwen" else "qwen-a")
    model.usage = None
    [sid] = import_files(base, {"a.html": "甲"}, body=text_of(p1="概念開頭：第一段。", last="概念結尾：最後一段。"))
    core.library.segments(sid)
    auto = core.auto_growth
    estimate = auto._requests([{"step": "growth", "source_id": sid}], provider, 3500)
    grant = turn_on(base, backfill=True)
    auto.run_next()
    extra = CODEX_OVERHEAD if provider == "codex_subscription" else 0
    counted = [len(r.system or "") + len(r.prompt) + int(r.max_tokens or 0) + extra for r in model.requests]
    assert len(estimate) == len(model.asked) == growth(base, sid)["parts"]["total"] + 1
    assert all(planned >= real for planned, real in zip(estimate, counted))
    assert auto.used_tokens(grant) == sum(counted), "with no usage reported, each request keeps its estimate"


def test_the_estimate_leaves_out_the_parts_that_have_an_answer(server) -> None:
    core, base, _router = server
    model = reader(core)
    model.fail = {"part 3": "TIMEOUT"}
    _model, sid = grown_from(core, base, model, last="概念結尾：最後一段。")
    drain(core)
    item = core.auto_growth.queue().items[f"growth:{sid}"]
    total = len(understand.windows(core.library.segments(sid)))
    assert len(core.auto_growth._requests([item], "qwen", 3500)) == total - 2 + 1


def test_the_preview_counts_the_parts_a_press_still_asks_after_the_switch_set_it_aside(server) -> None:
    core, base, _router = server
    model = reader(core)
    model.bad = {"part 2", "part 4"}
    said = {"p1": "概念開頭：第一段。", "p2": "概念二：第二段。", "p4": "概念四：第四段。", "last": "概念結尾：最後。"}
    _model, sid = grown_from(core, base, model, **said)
    drain(core)
    model.bad = set()
    press(base, sid)
    turn_on(base, include="new")
    assert core.auto_growth.queue().items[f"growth:{sid}"]["state"] == "skipped"

    preview, sent = shown(base)["preview"]["backfill"], len(model.asked)
    turn_on(base, include="all")
    drain(core)
    assert model.asked[sent:] == ["part 2", "part 4", "merge"] and preview["calls"] == 3


SAID = {"p1": "概念開頭：第一段。</p><p>概念留著：第一段也有。", "last": "概念結尾：最後一段。"}


def test_a_source_read_by_the_old_rule_is_read_again_once_and_keeps_what_it_gave(server, monkeypatch) -> None:
    core, base, _router = server
    model, sid = grow_by_the_old_rule(core, base, monkeypatch, **SAID)
    old = concepts(core)
    core.growth.confirm(old["概念開頭"].id)
    core.growth.reject(old["概念留著"].id)
    decided = concepts(core)
    got = growth(base, sid)
    assert (got["state"], got["reason"]) == ("done", "start_only") and "parts" not in got

    restart(core)
    drain(core)
    after = concepts(core)
    assert set(after) == {*decided, "概念結尾"} and all(after[name] == decided[name] for name in decided)
    assert growth(base, sid)["parts"]["read"] == growth(base, sid)["parts"]["total"]
    assert events(core, sid)[0].delta.concepts_added == 1

    sent = len(model.asked)
    for _ in range(2):
        restart(core)
        drain(core)
    assert len(model.asked) == sent


@pytest.mark.parametrize("include, read", [("new", False), ("waiting", False), ("all", True)])
def test_a_later_grant_reads_an_older_source_again_only_when_the_person_included_it(
    server, monkeypatch, include, read
) -> None:
    core, base, _router = server
    model, sid = grow_by_the_old_rule(core, base, monkeypatch, **SAID)
    preview = shown(base)["preview"]["backfill"]
    total = len(understand.windows(core.library.segments(sid)))
    assert preview["sources"] == 1 and preview["calls"] == total + 1
    turn_on(base, include=include)
    restart(core)
    run_id = sid.removeprefix("source.ingest.")
    assert post(base, f"/v1/knowledge/{run_id}/activate", {})[0] == 200
    drain(core)
    assert (len(model.asked) > 1) is read
    assert ("概念結尾" in concepts(core)) is read
    assert growth(base, sid)["reason"] == (None if read else "start_only")


def test_the_page_says_only_the_start_was_read_after_a_new_switch_set_the_reading_aside(server, monkeypatch) -> None:
    core, base, _router = server
    _model, sid = grow_by_the_old_rule(core, base, monkeypatch, **SAID)
    turn_on(base, include="all")
    turn_on(base, include="new")
    assert core.auto_growth.queue().items[f"growth:{sid}"]["reason"] == "before_switch"
    assert (growth(base, sid)["state"], growth(base, sid)["reason"]) == ("done", "start_only")


def test_a_concept_another_source_gave_gets_this_source_too(server) -> None:
    core, base, _router = server
    model = reader(core)
    turn_on(base)
    [short] = import_files(base, {"s.html": "短"}, body="</p><p>概念共同：短文說的。")
    drain(core)
    [first] = concepts(core).values()
    [sid] = import_files(base, {"a.html": "甲"}, body=text_of(last="概念共同：長文說的。"))
    drain(core)
    [both] = concepts(core).values()
    assert both.id == first.id and set(both.source_refs) == {short, sid} and model.asked[0] == "whole"
    assert events(core, sid)[0].delta.concepts_strengthened == 1


def test_the_domain_signals_come_once_from_the_new_concepts(server, monkeypatch) -> None:
    core, base, _router = server
    seen: list[list[str]] = []
    real = core.growth.domain_formation.evaluate_source_growth

    def watch(outcome: Any, **kwargs: Any) -> Any:
        seen.append([c.title for c in outcome.created])
        return real(outcome, **kwargs)

    monkeypatch.setattr(core.growth.domain_formation, "evaluate_source_growth", watch)
    grow_by_the_old_rule(core, base, monkeypatch, **SAID)
    restart(core)
    drain(core)
    assert seen == [["概念開頭", "概念留著"], ["概念結尾"]]


def test_a_source_with_no_concept_is_read_once(server) -> None:
    core, base, _router = server
    model, sid = grown_from(core, base, reader(core))
    drain(core)
    sent = len(model.asked)
    restart(core)
    drain(core)
    assert len(model.asked) == sent and growth(base, sid)["state"] == "done" and concepts(core) == {}
    assert events(core, sid)[0].delta.is_empty()


def test_the_page_lists_the_concept_of_the_last_part(server) -> None:
    core, base, _router = server
    _model, sid = grown_from(core, base, reader(core), last="概念結尾：只有最後一段有。")
    drain(core)
    source = http("GET", f"{base}/v1/library/sources/{sid}")[1]["source"]
    assert [(c["title"], c["status"]) for c in source["concepts"]] == [("概念結尾", "CANDIDATE")]
