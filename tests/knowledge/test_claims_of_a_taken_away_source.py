"""No claim, pair of wordings or contradiction pair from a source the person took away reaches a model (ADR-137 point 8,
ADR-138 point 7)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from sai.knowledge import claim_check
from sai.knowledge.claims import ClaimStore
from sai.runtime import support, understand
from tests.knowledge.test_library_reorg import _region
from tests.knowledge.test_sai725_sai_uses_it import add, server, sid_of
from tests.knowledge.test_sai725_taken_away import CHOICES, NAME, take
from tests.knowledge.test_sai_729_claims_judged import AGAIN, COLD, ONCE, ROUTE, WARM, _answers, _claim, _consent

__all__ = ["server"]

#: What each check asks about, as (claim, quote): each claim's own quote and the wordings both ways, or the opposites.
ASKED = {
    "support": {(t, t) for t in (ONCE, WARM, AGAIN, COLD)} | {(ONCE, AGAIN), (AGAIN, ONCE), (WARM, COLD), (COLD, WARM)},
    "contradictions": {(WARM, COLD), (COLD, WARM)},
}
TAKEN = {ONCE, WARM}


class Check:
    """One region with two sources that say related things. `sid` is the one the person takes away."""

    def __init__(self, server: Any, kind: str) -> None:
        self.server, self.kind, self.asked = server, kind, list[tuple[str, str]]()
        core, base = server
        self.cid, items = add(base, {NAME: f"{ONCE}。\n{WARM}。\n", "別本.txt": f"{AGAIN}。\n{COLD}。\n"})
        self.sid, other = sid_of(items[NAME]), sid_of(items["別本.txt"])
        self.region = _region(core, "發酵").id
        self.store = ClaimStore.for_library(core.library)
        for sid, texts in ((self.sid, (ONCE, WARM)), (other, (AGAIN, COLD))):
            core.library.move_to_region(sid, self.region)
            for text in texts:
                _claim(self.store, sid, text)

    def take(self, how: str) -> None:
        take(self.server, how, self.cid, self.sid)

    def run(self, router: Any) -> dict[str, Any]:
        shown = claim_check.preview(self.store, router, ROUTE, self.region, self.kind)
        if not shown["ok"]:
            return shown
        body = {"region_id": self.region, "consent": _consent(shown)}
        return dict(claim_check.run(self.store, router, ROUTE, body, self.kind)["check"])


@pytest.mark.parametrize("kind", ASKED)
@pytest.mark.parametrize("how", ["nothing", *CHOICES])
def test_a_check_asks_nothing_from_a_source_that_was_taken_away(server: Any, kind: str, how: str) -> None:
    check = Check(server, kind)
    check.take(how)

    def label(claim: str, quote: str) -> str:
        check.asked.append((claim, quote))
        return support.NEUTRAL

    check.run(_answers(label))
    kept = {pair for pair in ASKED[kind] if how == "nothing" or not TAKEN & {*pair}}
    assert set(check.asked) == kept


@pytest.mark.parametrize("kind", ASKED)
@pytest.mark.parametrize("how", ["nothing", *CHOICES])
def test_a_source_taken_away_after_the_first_batch_is_not_in_the_next(
    server: Any, monkeypatch: pytest.MonkeyPatch, kind: str, how: str
) -> None:
    monkeypatch.setattr(claim_check, "BATCH", 1)
    check = Check(server, kind)

    def label(claim: str, quote: str) -> str:
        if not check.asked:
            check.take(how)
        check.asked.append((claim, quote))
        return support.NEUTRAL

    done = check.run(_answers(label))
    later = check.asked[1:]
    assert any(TAKEN & {*pair} for pair in later) is (how == "nothing")
    assert (done["error"], done["not_checked"]) == (None, 0)


@pytest.mark.parametrize("kind", ASKED)
@pytest.mark.parametrize("how", ["nothing", *CHOICES])
def test_the_next_model_is_not_asked_about_a_source_taken_away_while_the_first_refused(
    server: Any, monkeypatch: pytest.MonkeyPatch, kind: str, how: str
) -> None:
    monkeypatch.setattr(understand, "support_models", lambda *_a: ["first", "second"])
    check = Check(server, kind)

    def label(claim: str, quote: str) -> str:
        check.asked.append((claim, quote))
        return support.NEUTRAL

    answers = _answers(label)
    real, refused, prompts = answers.generate_request, list[str](), list[str]()

    def refuse_first(request: Any, task_type: Any = None, **kw: Any) -> Any:
        if kw["model"] == "second":
            prompts.append(request.prompt)
            return real(request, task_type, **kw)
        if not refused:
            check.take(how)
        refused.append(kw["model"])
        return SimpleNamespace(
            status="error", error="quota", error_code="QUOTA_EXHAUSTED", text="", model="first", provider=ROUTE[0]
        )

    monkeypatch.setattr(answers, "generate_request", refuse_first)
    done = check.run(answers)
    assert refused
    assert any(text in prompt for text in TAKEN for prompt in prompts) is (how == "nothing")
    assert set(check.asked) == {pair for pair in ASKED[kind] if how == "nothing" or not TAKEN & {*pair}}
    assert (done["error"], done["not_checked"]) == (None, 0)


def test_a_turned_off_source_is_not_half_of_a_question_and_comes_back_with_it(server: Any) -> None:
    check = Check(server, "support")
    core, _base = server
    same = _answers(lambda claim, quote: support.ENTAILED if claim == quote else support.CONTRADICTED)
    for kind in ASKED:
        check.kind = kind
        check.run(same)
    assert any(c.question for c in check.store.list())
    check.take("off")
    assert not any(c.question for c in check.store.list())
    core.library.set_off([check.sid], False)
    assert any(c.question for c in check.store.list())
