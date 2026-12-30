"""SAI-721 (ADR-156): a summary, an earlier version of it, a claim, a quote and a handbook that Sai wrote from a file are
not shown while that file is Personal. What the person wrote stays, and all of it comes back with Knowledge."""

from __future__ import annotations

import json
from typing import Any

import pytest

from sai.knowledge import claim_check
from sai.knowledge.claims import ClaimStore
from tests.knowledge import test_handbook as books
from tests.knowledge.test_intake_collection import http, post
from tests.knowledge.test_library_reorg import _region
from tests.knowledge.test_sai725_sai_uses_it import add, server, sid_of
from tests.knowledge.test_sai725_taken_away import NAME, QUOTE, TEXT, take
from tests.knowledge.test_sai_729_claims_judged import _check, _same_text

__all__ = ["server"]

MARK, OTHER = "藍鯨", "成本.txt"
BOTH, MINE = "先列成本再列客人", "客人願意付的錢比成本重要"
OTHER_TEXT = f"成本先列房租再列材料。\n{BOTH}。\n每個月看一次水電。\n"


def stated(text: str, *quotes: tuple[str, str]) -> dict[str, Any]:
    support = [{"source_id": sid, "quote": quote} for sid, quote in quotes]
    return {"text": text, "source_ids": [sid for sid, _q in quotes], "kind": "stated", "support": support}


class Written:
    """One region with the file that becomes Personal and another one, and what Sai wrote from the two."""

    def __init__(self, server: Any) -> None:
        self.server = server
        self.core, self.base = server
        self.cid, items = add(self.base, {NAME: f"{TEXT}{BOTH}。\n"})
        self.sid = sid_of(items[NAME])
        _cid, others = add(self.base, {OTHER: OTHER_TEXT})
        self.other = sid_of(others[OTHER])
        self.region = _region(self.core, "開店").id
        for sid in (self.sid, self.other):
            self.core.library.move_to_region(sid, self.region)

    def summarise(self, summary: str, logic: list[dict[str, Any]]) -> None:
        answer = {"summary": summary, "logic": logic, "stances": [], "conflicts": []}
        self.core.router.providers["qwen"].grown = json.dumps(answer, ensure_ascii=False)
        status, body = post(self.base, "/v1/essence", {"region_id": self.region, "language": "zh-TW"})
        assert status == 200 and body["ok"], body

    def get(self, path: str) -> dict[str, Any]:
        status, body = http("GET", self.base + path)
        assert status == 200, body
        return dict(body)

    def summary(self) -> dict[str, Any]:
        return dict(self.get(f"/v1/essence?region_id={self.region}&language=zh-TW")["essence"])

    def versions(self) -> list[str]:
        rows = self.get(f"/v1/versions/region:{self.region}?language=zh-TW")["versions"]
        return [f"{row['n']} {row['text']}" for row in rows]

    def claims(self) -> dict[str, dict[str, Any]]:
        rows = self.get("/v1/claims?scope=library&status=all")["claims"]
        return {row["text"]: row for row in rows}

    def act(self, claim: dict[str, Any], action: str, **more: Any) -> tuple[int, dict[str, Any]]:
        return post(self.base, f"/v1/claims/{claim['id']}/{action}", {"version": claim["version"], **more})

    def personal(self) -> None:
        take(self.server, "personal", self.cid, self.sid)

    def knowledge(self) -> None:
        again, _items = add(self.base, {NAME: f"{TEXT}{BOTH}。\n"})
        assert post(self.base, f"/v1/collections/{again}/confirm", {"routes": {NAME: "knowledge"}})[0] == 200
        assert post(self.base, f"/v1/collections/{again}/activate", {})[0] == 200


@pytest.fixture
def written(server: Any) -> Written:
    return Written(server)


def test_a_summary_and_its_versions_are_shown_without_what_a_personal_file_gave(written: Written) -> None:
    alone, both = written.other, [written.sid, written.other]
    written.core.library.move_to_region(written.sid, _region(written.core, "別處").id)
    written.summarise("只從成本寫的。", [stated("成本先列房租再列材料", (alone, "成本先列房租再列材料"))])
    written.core.library.move_to_region(written.sid, written.region)
    written.summarise(f"{MARK}那份說先問客人。", [stated(QUOTE, (written.sid, QUOTE))])
    before, versions = written.summary(), written.versions()
    assert set(before["used"]) == set(both) and len(versions) == 2

    written.personal()
    now = written.summary()
    assert (now["ok"], now["logic"], now["summary"], now["used"]) == (True, [], "", [])
    assert (now["stale"], now["stale_reason"], now["at"]) == (True, "source_personal", before["at"])
    assert MARK not in json.dumps(now, ensure_ascii=False)
    assert written.versions() == versions[:1] == ["1 只從成本寫的。"]

    written.summarise("再做一次，只從成本寫的。", [stated("成本先列房租再列材料", (alone, "成本先列房租再列材料"))])
    assert written.summary()["summary"] == "再做一次，只從成本寫的。"
    assert written.versions() == ["1 只從成本寫的。", "3 再做一次，只從成本寫的。"]
    written.knowledge()
    assert written.versions() == [*versions, "3 再做一次，只從成本寫的。"]


def test_the_summary_comes_back_when_the_file_is_knowledge_again(written: Written) -> None:
    written.summarise(f"{MARK}那份說先問客人。", [stated(QUOTE, (written.sid, QUOTE))])
    before = written.summary()
    written.personal()
    assert written.summary()["logic"] == []
    written.knowledge()
    after = written.summary()
    assert (after["logic"], after["summary"], after["evidence"]) == (
        before["logic"],
        before["summary"],
        before["evidence"],
    )


def test_a_summary_does_not_name_a_personal_file_it_did_not_read(written: Written, monkeypatch: Any) -> None:
    from sai.runtime import essence

    monkeypatch.setattr(essence, "_full_text", lambda _core, sid: None if sid == written.sid else OTHER_TEXT)
    written.summarise("只從成本寫的。", [stated("成本先列房租再列材料", (written.other, "成本先列房租再列材料"))])
    assert [one["id"] for one in written.summary()["unread"]] == [written.sid]
    written.personal()
    now = written.summary()
    assert (now["summary"], now["unread"]) == ("只從成本寫的。", [])


def test_a_claim_that_sai_wrote_from_a_personal_file_is_not_shown(written: Written) -> None:
    rent, sid, other = "成本先列房租再列材料", written.sid, written.other
    logic = [stated(QUOTE, (sid, QUOTE)), stated(rent, (other, rent)), stated(BOTH, (sid, BOTH), (other, BOTH))]
    written.summarise("都有。", [*logic, stated("最後才寫價錢", (sid, "最後才寫價錢"))])
    before = written.claims()
    assert set(before) == {QUOTE, rent, BOTH, "最後才寫價錢"}
    assert written.act(before["最後才寫價錢"], "correct", text=MINE)[0] == 200
    corrected = written.claims()[MINE]

    written.personal()
    shown = written.claims()
    assert set(shown) == {rent, MINE}
    assert {row["text"] for row in written.get(f"/v1/claims?region_id={written.region}")["claims"]} == {rent}
    for text in (QUOTE, BOTH):
        assert http("GET", f"{written.base}/v1/claims/{before[text]['id']}")[1]["error"] == "not_found"
        assert written.act(before[text], "confirm") == (404, {"ok": False, "error": "not_found"})
    one = written.get(f"/v1/claims/{corrected['id']}")
    assert (one["claim"]["text"], one["claim"]["support"]) == (MINE, [])
    assert [row["text"] for row in one["versions"]] == [MINE]
    status, answer = written.act(corrected, "archive")
    assert status == 200 and "最後才寫價錢" not in json.dumps(answer, ensure_ascii=False)

    written.knowledge()
    after = written.claims()
    assert {text: after[text]["support"][0]["ref"]["quote"] for text in (QUOTE, BOTH)} == {QUOTE: QUOTE, BOTH: BOTH}
    assert next(row["text"] for row in written.get(f"/v1/claims/{corrected['id']}")["versions"]) == "最後才寫價錢"


def test_a_quote_that_a_personal_file_added_later_leaves_and_the_claim_stays(written: Written) -> None:
    written.summarise("只有成本。", [stated(BOTH, (written.other, BOTH))])
    written.summarise("兩份都說。", [stated(BOTH, (written.sid, BOTH))])
    claim = written.claims()[BOTH]
    assert {one["ref"]["source_id"] for one in claim["support"]} == {written.sid, written.other}
    written.personal()
    now = written.get(f"/v1/claims/{claim['id']}")["claim"]
    assert [one["ref"]["source_id"] for one in now["support"]] == [written.other]
    assert now["quote_only_count"] + now["support_count"] == 1


def test_the_last_check_does_not_repeat_the_words_of_a_personal_file(written: Written) -> None:
    rent = "成本先列房租再列材料"
    written.summarise("都有。", [stated(QUOTE, (written.sid, QUOTE)), stated(rent, (written.other, rent))])
    state = f"/v1/claims/support-check?region_id={written.region}"
    store = ClaimStore.for_library(written.core.library)
    _check(store, written.region, _same_text)
    assert QUOTE in json.dumps(written.get(state)["last"], ensure_ascii=False)
    written.personal()
    last = written.get(state)["last"]
    assert [row["text"] for row in last["results"]] == [rent]
    kept = claim_check.last(store, written.region)
    assert kept is not None and len(kept["results"]) == 2


def test_a_claim_hidden_with_a_personal_file_is_not_checked_though_its_words_stand_in_another(written: Written) -> None:
    """ADR-157 lets such a claim go out after 停用 or 刪除. For Personal, ADR-156 comes first: no screen lists it."""
    rent = "成本先列房租再列材料"
    both = stated(BOTH, (written.sid, BOTH), (written.other, BOTH))
    written.summarise("都有。", [both, stated(rent, (written.other, rent))])
    store = ClaimStore.for_library(written.core.library)
    assert {claim.text for claim in store.askable()} == {BOTH, rent}
    written.personal()
    assert set(written.claims()) == {rent}
    asking = store.read_askable()
    assert [[claim.text for claim in rows] for rows in (asking.claims, asking.held)] == [[rent], [BOTH]]
    _check(store, written.region, _same_text)
    last = written.get(f"/v1/claims/support-check?region_id={written.region}")["last"]
    assert [row["text"] for row in last["results"]] == [rent]
    written.knowledge()
    assert {claim.text for claim in store.askable()} == {BOTH, rent}


def test_a_handbook_written_from_a_personal_file_has_no_text_until_it_is_knowledge(written: Written) -> None:
    writer = written.core.router.providers["qwen"] = books.Writer()
    told = "漲價以前先去聽買的人怎麼想。"
    writer.body = f"# 手冊\n\n{told}\n\n- {MARK}那份先問客人。\n"
    writer.questions = ["漲價那一次客人怎麼說？"]
    writer.rules = {}
    sids = [written.sid, written.other]
    book = books.made(written.base, sids)
    url = f"{written.base}{books.HANDBOOK}/{book['id']}"
    answer = {"answers": [{"question_id": book["questions"][0]["id"], "text": "他們說可以。"}]}
    assert post(written.base, f"{books.HANDBOOK}/{book['id']}/answers", answer)[0] == 200
    before = http("GET", url)[1]["handbook"]

    written.personal()
    answers = [http("GET", url)[1]["handbook"], books.overview(written.base, sids)["handbook"]]
    answers.append(post(written.base, f"{books.HANDBOOK}/{book['id']}/answers", answer)[1]["handbook"])
    for now in answers:
        assert (now["passages"], now["body"], now["questions"]) == ([], "", [])
        assert (now["stale"], now["stale_reason"]) == (True, "source_personal")
        assert [(one["question"], one["text"]) for one in now["replies"]] == [(None, "他們說可以。")]
        said = json.dumps(now, ensure_ascii=False)
        assert MARK not in said and told not in said and "漲價" not in said

    written.knowledge()
    after = http("GET", url)[1]["handbook"]
    assert (after["body"], after["questions"], after["replies"]) == (
        before["body"],
        before["questions"],
        before["replies"],
    )


def test_a_new_handbook_is_not_sent_a_question_from_a_personal_file(written: Written) -> None:
    writer = written.core.router.providers["qwen"] = books.Writer()
    writer.body, writer.questions, writer.rules = "# 手冊\n\n一段話。\n", ["漲價那一次客人怎麼說？"], {}
    _cid, more = add(written.base, {"排班.txt": "每個人每週都排兩天休息。\n店長先排自己。\n"})
    written.core.library.move_to_region(sid_of(more["排班.txt"]), written.region)
    shown = written.get(f"{books.HANDBOOK}?region_id={written.region}")["preview"]
    ask = {"region_id": written.region, "consent": books.agreed(shown)}
    job = books.wait(written.base, post(written.base, books.HANDBOOK, ask))
    book = written.get(f"{books.HANDBOOK}/{job['handbook_id']}")["handbook"]
    answer = {"answers": [{"question_id": book["questions"][0]["id"], "text": "他們說可以。"}]}
    assert post(written.base, f"{books.HANDBOOK}/{book['id']}/answers", answer)[0] == 200
    written.personal()

    writer.seen.clear()
    writer.body, writer.questions = "# 手冊\n\n只從兩份寫的一段話。\n", []
    shown = written.get(f"{books.HANDBOOK}?region_id={written.region}")["preview"]
    again = {"region_id": written.region, "consent": books.agreed(shown)}
    books.wait(written.base, post(written.base, books.HANDBOOK, again))
    prompts = "\n".join(request.prompt for _step, request in writer.seen)
    assert "他們說可以。" in prompts and "漲價" not in prompts and MARK not in prompts
    now = written.get(f"{books.HANDBOOK}?region_id={written.region}")["handbook"]
    assert (now["version"], now["stale_reason"], "只從兩份寫的一段話" in now["body"]) == (2, None, True)
