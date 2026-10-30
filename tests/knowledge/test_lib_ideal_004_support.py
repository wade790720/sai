"""LIB-IDEAL-004: semantic support beside the literal quote label. Local checks and a mock router only."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from sai.runtime import support, understand
from sai.runtime.support import CONTRADICTED, ENTAILED, NEUTRAL, UNCHECKED
from tests.knowledge.test_long_document_understanding import Router, _long_source


def _label(claim: str, quote: str, model: str | None = None) -> tuple[str, str | None]:
    return support.combine(support.local_checks(claim, quote), model)


# -- the cases LIB-IDEAL-003 handed to this ticket: never ENTAILED, even when a model says so -----------------

@pytest.mark.parametrize("claim, quote", [
    ("營收在上半年成長 12%。", "營收在下半年成長 12%。"),
    ("More than 40 patients enrolled.", "Less than 40 patients enrolled."),
    ("The dose is 5 mg/kg.", "The dose is 5 mg/day."),
])
def test_handed_off_cases_are_never_entailed(claim, quote):
    label, by = _label(claim, quote, model=ENTAILED)
    assert label in (CONTRADICTED, NEUTRAL) and by != "model"


@pytest.mark.parametrize("claim, quote, label, by", [
    ("Kestrel Labs unit tests open a real socket.", "Unit tests at Kestrel Labs never open a real socket.",
     CONTRADICTED, "negation"),
    ("可以 rebase 別人已經 pull 過的分支。", "Never rebase a branch that someone else has already pulled.",
     CONTRADICTED, "negation"),
    ("紅曦七號每天最多需要 6 小時日照。", "紅曦七號每天至少需要 6 小時日照。", CONTRADICTED, "direction"),
    ("Rebase onto main after opening a pull request.", "Rebase onto main before opening a pull request.",
     CONTRADICTED, "direction"),
    ("老苔酵種每 12 小時餵一次。", "我們每 24 小時餵一次。", CONTRADICTED, "numbers"),
    ("林曉帆的訓練法每週 2 次輕鬆跑。", "訓練法：每週 3 次輕鬆跑、2 次強度課、1 次長跑。", CONTRADICTED, "numbers"),
    ("每月補充 5 毫克。", "每天補充 5 毫克。", NEUTRAL, "unit"),
    ("The starter is ready to use within 6 hours.", "The starter is ready to use when it doubles within 6 hours.",
     NEUTRAL, "condition"),
    ("The starter is ready within 6 hours if the jar is warm.", "The starter is ready within 6 hours.",
     NEUTRAL, "condition"),
    ("If the grind is finer, extraction drops.", "If the water is harder, extraction drops.", NEUTRAL, "condition"),
    ("Cold brew tastes less bitter than hot brew.", "Cold brew may taste less bitter than hot brew.", NEUTRAL, "hedge"),
])
def test_each_local_check_lowers_and_names_itself(claim, quote, label, by):
    assert _label(claim, quote) == (label, by)
    assert _label(claim, quote, model=ENTAILED) == (label, by)  # a model cannot raise it back


def test_a_clean_pair_stays_unchecked_without_a_model():
    pair = ("Old Moss is fed every 12 hours.", "Old Moss is fed every 12 hours at a ratio of 1:2:2.")
    assert _label(*pair) == (UNCHECKED, None)
    assert _label(*pair, model=ENTAILED) == (ENTAILED, "model")
    assert _label(*pair, model=CONTRADICTED) == (CONTRADICTED, "model")  # lowering is always allowed
    # Translations keep their numbers: 12 hours and 12 小時 are one quantity.
    assert _label("老苔每 12 小時餵。", "Old Moss is fed every 12 hours.") == (UNCHECKED, None)
    assert _label("不超過總跑量的 30%。", "at most 30% of the total.")[0] == UNCHECKED  # a bound, not a negation


def test_parse_labels_keeps_only_given_ids_and_the_three_labels():
    answer = json.dumps({"labels": [{"id": "w0.c1", "label": "entailed", "why": "free text"},
                                    {"id": "w0.c2", "label": "TRUE"}, {"id": "w9.c9", "label": "NEUTRAL"},
                                    {"id": "w0.c1", "label": "CONTRADICTED"}], "note": "ignore me"})
    assert support.parse_labels(answer, {"w0.c1", "w0.c2"}) == {"w0.c1": ENTAILED}
    assert support.parse_labels("not json", {"w0.c1"}) == {}


def test_fixture_error_rate_and_safety():
    from scripts.eval_support import evaluate

    report = evaluate()
    assert 40 <= report["pairs"] <= 60
    assert set(report["gold"]) == {ENTAILED, CONTRADICTED, NEUTRAL}
    # Local checks never say ENTAILED, and none of the handed-off cases is left UNCHECKED.
    assert all(report["matrix"][g].get(ENTAILED, 0) == 0 for g in report["matrix"])
    wrong = {w["id"] for w in report["misjudged"]}
    assert not wrong & {"P28", "P30", "P47"}
    assert report["error_rate"] <= 0.2  # measured 0.15 (support/1); a regression guard, not a target


# -- inside the understand pipeline -------------------------------------------------------------------------

class SupportRouter(Router):
    """The LIB-IDEAL-003 mock, plus the support call: ENTAILED for every claim it is shown, with free text."""

    def __init__(self, label: str = ENTAILED, **kw) -> None:
        super().__init__(**kw)
        self.label = label
        self.support_kw: list[dict] = []

    def generate_request(self, request, **kw):
        if request.prompt.startswith("CLAIMS:"):
            self.calls.append(request.prompt)
            self.support_kw.append(kw)
            ids = [line for line in request.prompt.splitlines() if line and not line.startswith(" ") and line != "CLAIMS:"]
            text = json.dumps({"labels": [{"id": i, "label": self.label, "reason": "SECRET-FREE-TEXT"} for i in ids]})
            return SimpleNamespace(status="ok", text=text, provider=kw.get("provider"), model="m1", usage={})
        return super().generate_request(request, **kw)


def _consent(library, sid, **extra):
    shown = understand.preview(library, ("mock", None), sid)
    return {"consent": {"purpose": understand.PURPOSE, "provider": "mock", "scope": shown["scope"], **extra}}


def test_without_consent_every_label_is_local_and_none_is_entailed(tmp_path: Path):
    library, _service, sid = _long_source(tmp_path)
    router = SupportRouter()
    result = understand.respond(library, router, ("mock", None), sid, _consent(library, sid))
    assert result["ok"] and not any(p.startswith("CLAIMS:") for p in router.calls)
    assert result["support_version"] == support.SUPPORT_VERSION
    for claim in result["claims"]:
        assert claim["quote_label"] == claim["label"]  # the literal label is unchanged
        assert claim["support_label"] in (UNCHECKED, NEUTRAL, CONTRADICTED)
        assert claim["support"]["label"] == claim["support_label"] and claim["support"]["checks"]
        assert claim["citations"][0]["segment_id"]  # still traceable
    hedged = next(c for c in result["claims"] if c["text"].startswith("A longer bulk may"))
    assert hedged["support_label"] == UNCHECKED  # the claim keeps its own hedge


def test_consented_support_call_walks_the_bound_provider_and_stores_no_text(tmp_path: Path):
    library, _service, sid = _long_source(tmp_path)
    router = SupportRouter(quote=lambda text: text.split(" at ")[0] if "fed every" in text else text[:80])
    body = _consent(library, sid, support_check=True, support_calls=1)
    result = understand.respond(library, router, ("mock", None), sid, body)
    assert len(router.support_kw) == 1
    kw = router.support_kw[0]
    assert kw["provider"] == "mock" and kw["allow_fallback"] is False and kw["only_providers"] == frozenset({"mock"})
    by_text = {c["text"]: c for c in result["claims"]}
    fed = by_text["Old Moss is fed every 12 hours at 1:2:2."]
    # The quote stops before 1:2:2: the numbers check lowers it, whatever the model said.
    assert fed["support_label"] == NEUTRAL and fed["support"]["set_by"] == "numbers" and fed["support"]["model"] is None
    plain = by_text["The crumb opens because the dough is fully proofed."]
    assert plain["support_label"] == ENTAILED and plain["support"]["set_by"] == "model"
    assert plain["label"] == understand.SUPPORTED and plain["quote_label"] == understand.SUPPORTED
    record = next(c for c in result["calls"] if c.get("phase") == "support")
    assert record["labelled"] >= 1 and "text" not in record
    stored = understand.store_file(library).read_text(encoding="utf-8")
    assert "SECRET-FREE-TEXT" not in stored and '"phase": "support"' in stored


def test_support_calls_must_match_the_preview(tmp_path: Path):
    library, _service, sid = _long_source(tmp_path)
    router = SupportRouter()
    result = understand.respond(library, router, ("mock", None), sid, _consent(library, sid, support_check=True,
                                                                              support_calls=2))
    assert result["error"] == "consent_mismatch" and result["reason"] == "support_calls_changed"
    assert router.calls == []


def test_a_saved_result_from_before_gets_local_checks_on_read(tmp_path: Path):
    library, _service, sid = _long_source(tmp_path)
    understand.extract(library, Router(), sid)
    path = understand.store_file(library)
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    for row in rows:
        if row.get("type") == "result":
            row["result"].pop("support_version", None)
            for claim in row["result"]["claims"]:
                for key in ("support", "support_label", "quote_label"):
                    claim.pop(key, None)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    got = understand.saved(library, sid)
    assert got["support_version"] == support.SUPPORT_VERSION
    assert all(c["support_label"] in (UNCHECKED, NEUTRAL, CONTRADICTED) for c in got["claims"])
    assert "support_label" not in path.read_text(encoding="utf-8")  # the stored row is never rewritten
