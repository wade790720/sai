"""RESEARCH-ORIGIN-FALLBACK-001.

A planner that labels extra words USER_ORIGIN no longer ends the search.
check_query still reports FORGED_ORIGIN. The service re-checks that query as
RESEARCH_DERIVED and sends it only when the existing grounding check allows it.
MOCK search only. TEST-ISOLATION-001.
"""

from __future__ import annotations

import json
from pathlib import Path

from sai.models.schema import ModelResponse
from sai.runtime import search as S
from tests.test_living_004c_search import LEAD_A, FakeBrave, Scripted, _core, _go, _plan, _run

QUESTION = "幫我研究 2026 年諾貝爾物理學獎得主是誰"
QUERY = "2026 Nobel Prize in Physics"


def test_check_query_still_calls_extra_words_forged() -> None:
    assert S.check_query(QUERY, "USER_ORIGIN", denied_terms=set(), question=QUESTION) == (None, "FORGED_ORIGIN")


def test_mislabeled_user_origin_is_searched_once_when_grounding_allows(tmp_path: Path) -> None:
    brave = FakeBrave({QUERY: [LEAD_A]})
    core = _core(tmp_path, brave=brave, router=Scripted(plan=_plan({"query": QUERY, "origin": "USER_ORIGIN"})))
    _go(core, text=QUESTION, key="k-origin-allow")
    assert brave.queries == [QUERY]
    run = _run(core)
    assert run["usage"]["search_calls"] == 1
    down = next(a for a in run["search"]["audit"] if a.get("error_code") == "GATEWAY_ORIGIN_DOWNGRADED")
    assert down["status"] == "DOWNGRADED" and down["origin"] == "USER_ORIGIN" and down["query"] is None
    executed = [a for a in run["search"]["audit"] if a.get("query")]
    assert len(executed) == 1 and executed[0]["query"] == QUERY and executed[0]["origin"] == "RESEARCH_DERIVED"
    assert QUERY not in json.dumps(down)


class _Reject(Scripted):
    def generate_request(self, request, **kw):
        if (request.metadata or {}).get("research_stage") == "query_check":
            self.calls.append(("query_check", request.prompt, request.system))
            n = sum(1 for line in request.prompt.splitlines() if line[:1] == "Q" and line[1:2].isdigit())
            return ModelResponse(text=json.dumps({"verdicts": ["REJECT"] * n}), provider="fake", model="fake-1")
        return super().generate_request(request, **kw)


def test_mislabeled_user_origin_stays_refused_when_grounding_rejects(tmp_path: Path) -> None:
    brave = FakeBrave()
    core = _core(tmp_path, brave=brave, router=_Reject(plan=_plan({"query": QUERY, "origin": "USER_ORIGIN"})))
    _go(core, text=QUESTION, key="k-origin-reject")
    assert brave.queries == []
    run = _run(core)
    assert run["usage"]["search_calls"] == 0
    refused = [a for a in run["search"]["audit"] if a["status"] == "REFUSED"]
    assert [a["error_code"] for a in refused] == ["GATEWAY_UNGROUNDED"]
    assert refused[0]["query"] is None and QUERY not in json.dumps(run["search"]["audit"])
    assert any(a.get("error_code") == "GATEWAY_ORIGIN_DOWNGRADED" for a in run["search"]["audit"])
