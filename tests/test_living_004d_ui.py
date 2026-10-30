"""LIVING-004D — static UI checks: bilingual copy for every new code, the
evidence view's accessibility contract, and a preview that can never save."""

from __future__ import annotations

import json
from pathlib import Path

from sai.runtime import research as R

UI = Path(__file__).resolve().parents[1] / "ui" / "src"


def _loc(loc: str, ns: str = "home") -> dict:
    return json.loads((UI / "locales" / loc / f"{ns}.json").read_text("utf-8"))


def _keys(d: dict, prefix: str = "") -> set[str]:
    out = set()
    for k, v in d.items():
        out |= _keys(v, f"{prefix}{k}.") if isinstance(v, dict) else {prefix + k}
    return out


def test_every_new_code_has_zh_and_en_copy() -> None:
    zh, en = _loc("zh-TW")["research"], _loc("en")["research"]
    for block in ("evidence", "evidenceLimit", "unresolved", "proposal"):
        assert _keys(zh[block]) == _keys(en[block]), block
    for code in R.EVIDENCE_LIMITATIONS:
        assert code in zh["evidenceLimit"] and code in en["evidenceLimit"], code
    for code in R.EVIDENCE_UNRESOLVED:
        assert code in zh["unresolved"], code
    for code in R.EVIDENCE_RELATIONS:
        assert code in zh["evidence"]["relation"] and code in en["evidence"]["relation"], code
    for code in R.CLAIM_STATUSES:
        assert code in zh["claim"] and code in en["claim"], code
    for code in ("RUN_NOT_ELIGIBLE", "NO_ELIGIBLE_EVIDENCE"):
        assert code in zh["proposal"]["reason"], code
    zc, ec = _loc("zh-TW")["circuit"], _loc("en")["circuit"]
    stages = ("PLANNING", "PLANNED", "SEARCHING", "ACQUIRING", "ASSESSING", "ASSESSED", "SYNTHESIZING",
              "COMPLETED", "PARTIAL", "CANCELLED", "TIMED_OUT", "FAILED")
    for s in stages:
        assert s in zc["researchStage"] and s in ec["researchStage"], s
    for loc in ("zh-TW", "en"):
        chips = _loc(loc, "board")["chip"]
        assert chips["research"] and chips["search"] and chips["provider_tavily"]


def test_evidence_view_is_keyboard_and_screen_reader_friendly() -> None:
    src = (UI / "features" / "home" / "ResearchEvidence.tsx").read_text("utf-8")
    assert "aria-expanded" in src and 'role="dialog"' in src and 'aria-modal="true"' in src
    assert "Escape" in src and "aria-labelledby" in src and 'aria-live="polite"' in src
    assert ".focus()" in src  # evidence jumps to its source; the dialog returns focus on close
    panel = (UI / "features" / "home" / "ResearchPanel.tsx").read_text("utf-8")
    assert "tabIndex={s.cite_id ? -1 : undefined}" in panel and "sourceAnchor(" in panel


def test_preview_never_writes_through_governance_routes_and_keeps_wording_out_of_urls() -> None:
    src = (UI / "features" / "home" / "ResearchEvidence.tsx").read_text("utf-8")
    api = (UI / "lib" / "runtimeApi.ts").read_text("utf-8")
    assert "runtimeResearchClaimPreview" in src
    # found in the smoke: an edited wording must not read as if the old counts support it
    assert "p.edited && " in src and "research.proposal.originalEvidence" in src
    for forbidden in ("/confirm", "/revise", "growth/candidates", "runtimeConfirm", "method: 'PUT'"):
        assert forbidden not in src, forbidden
    fn = api[api.index("export async function runtimeResearchClaimPreview"):]
    fn = fn[:fn.index("\n}\n")]
    assert "method: 'POST'" in fn and "wording" in fn.split("body:")[1] and "?wording" not in fn


def test_blocked_queries_are_not_reported_as_no_search(tmp_path) -> None:
    """Found in the 004D smoke: a consented run whose every query was blocked said 'Sai
    does not search the web' — stale since 004C and not what happened."""
    from tests.test_living_004c_search import FakeBrave, Scripted, _core, _go, _plan, _run

    # An address is still a hard refusal. A USER_ORIGIN whose only fault is
    # extra words is downgraded into grounding (RESEARCH-ORIGIN-FALLBACK-001),
    # so it no longer stands in for "every query was blocked".
    core = _core(tmp_path, brave=FakeBrave(), router=Scripted(plan=_plan({"query": "JEV wade@example.com", "origin": "USER_ORIGIN"})))
    _go(core, key="k-4d-blocked")
    run = _run(core)
    assert run["search"]["calls"] == 0 and run["limitations"][0] == "SEARCH_QUERIES_BLOCKED"
    assert "SEARCH_QUERIES_BLOCKED" in R.LIMITATION_CODES
    zh = _loc("zh-TW")["research"]["limit"]
    assert "這個版本" not in zh["NO_SEARCH"] and zh["SEARCH_QUERIES_BLOCKED"]


def test_proposal_dialog_keeps_focus_across_parent_rerenders() -> None:
    """Found in the Epic smoke: the effect depended on the inline onClose, so every
    parent re-render refetched the preview and pulled focus out of the dialog."""
    src = (UI / "features" / "home" / "ResearchEvidence.tsx").read_text("utf-8")
    assert "}, [run.research_run_id, index])" in src and "close.current()" in src
    assert "}, [run.research_run_id, index, onClose])" not in src
