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


@pytest.mark.parametrize("claim, quote", [
    ("老苔酵種每 24 小時餵一次。", "老苔酵種每 24 小時餵一次，不是每 12 小時。"),  # P66
    ("紅曦七號的株距是 50 公分。", "紅曦七號的株距是 50 公分，而不是 60 公分。"),  # P67
    ("The trial steeps coffee for 12 hours.",
     "After the recount, the trial steeps coffee for 12 hours, not 18 hours."),
])
def test_model_contradicted_on_contrast_x_claim_is_uncertain_neutral(claim, quote):
    """LIB-IDEAL-004-CONTRAST-001: local saw X, not Y; claim is X; model CONTRADICTED → NEUTRAL, not CONTRADICTED."""
    assert _label(claim, quote) == (UNCHECKED, None)
    assert _label(claim, quote, model=CONTRADICTED) == (NEUTRAL, "contrast")
    assert _label(claim, quote, model=ENTAILED) == (ENTAILED, "model")  # a model may still say ENTAILED
    assert _label(claim, quote, model=NEUTRAL) == (NEUTRAL, "model")
    # The Y of the same quote stays a firm CONTRADICTED; the model cannot demote that away.
    y = ("老苔酵種每 12 小時餵一次。" if "24" in claim else
         "紅曦七號的株距是 60 公分。" if "50" in claim else
         "The trial steeps coffee for 18 hours.")
    assert _label(y, quote)[0] == CONTRADICTED
    assert support.firm(support.local_checks(y, quote))
    assert _label(y, quote, model=CONTRADICTED)[0] == CONTRADICTED
    assert _label(y, quote, model=ENTAILED)[0] == CONTRADICTED


def test_parse_labels_keeps_only_given_ids_and_the_three_labels():
    answer = json.dumps({"labels": [{"id": "w0.c1", "label": "entailed", "why": "free text"},
                                    {"id": "w0.c2", "label": "TRUE"}, {"id": "w9.c9", "label": "NEUTRAL"},
                                    {"id": "w0.c1", "label": "CONTRADICTED"}], "note": "ignore me"})
    assert support.parse_labels(answer, {"w0.c1", "w0.c2"}) == {"w0.c1": ENTAILED}
    assert support.parse_labels("not json", {"w0.c1"}) == {}


def test_fixture_error_rate_and_safety():
    from scripts.eval_support import evaluate

    report = evaluate()
    assert report["pairs"] >= 100  # 60 in round 1, 26 more in round 2, 16 more in round 3
    assert set(report["gold"]) == {ENTAILED, CONTRADICTED, NEUTRAL}
    # Local checks never say ENTAILED, and none of the handed-off cases is left UNCHECKED.
    assert all(report["matrix"][g].get(ENTAILED, 0) == 0 for g in report["matrix"])
    wrong = {w["id"] for w in report["misjudged"]}
    assert not wrong & {"P28", "P30", "P47"}
    # Round 2: no gold ENTAILED pair is CONTRADICTED, every "X, not Y" correction is right, and true
    # contradictions did not drop (15 of the first 19, plus both new Y claims).
    assert report["false_contradicted_on_entailed"] == []
    assert not wrong & {f"P{n}" for n in range(61, 73)}
    assert report["matrix"][CONTRADICTED][CONTRADICTED] >= 17
    assert not wrong & {f"P{n}" for n in range(87, 103)}  # round 3: verbatim, negative restatements, multi-clause
    assert report["error_rate"] <= 0.2  # measured 0.147 on 102 pairs (support/3); a regression guard, not a target


# -- round 3: the claim is scoped like the quote ------------------------------------------------------------

SENT = "After the recount, the trial steeps coffee for 12 hours, not 18 hours."


@pytest.mark.parametrize("claim, quote", [
    (SENT, SENT),
    ("The trial does not steep the coffee for 18 hours.", SENT),
    ("The cafe does not use filtered water.", "The cafe uses tap water, not filtered water."),
    ("The beans are not roasted dark.", "The beans are roasted light rather than dark."),
    ("Bread is not baked with dry heat.", "Bread is baked with steam instead of dry heat."),
    ("團隊的目標不是行覆蓋率", "團隊的目標是 80% 的分支覆蓋率，不是行覆蓋率。"),
    ("冷萃並非浸泡 18 小時", "並非浸泡 18 小時，而是浸泡 12 小時"),
])
def test_a_claim_that_carries_the_not_y_part_is_never_contradicted(claim, quote):
    assert _label(claim, quote)[0] != CONTRADICTED


@pytest.mark.parametrize("claim, quote", [
    ("The trial steeps coffee for 18 hours.", SENT),
    ("The cafe uses filtered water.", "The cafe uses tap water, not filtered water."),
    ("The beans are roasted dark.", "The beans are roasted light, not dark."),
    ("冷萃浸泡 18 小時", "冷萃浸泡 12 小時，不是 18 小時"),
])
def test_stating_the_y_in_the_quotes_own_frame_is_still_contradicted(claim, quote):
    assert _label(claim, quote)[0] == CONTRADICTED


def test_a_verbatim_x_not_y_claim_goes_to_the_model():
    claims = [{"id": "c1", "text": SENT, "label": "SUPPORTED", "citations": [{"segment_id": "s1", "quote": SENT}]}]
    by_id = {"s1": {"id": "s1", "text": SENT}}
    support.apply(claims, by_id)
    assert claims[0]["support_label"] == UNCHECKED and support.to_ask(claims) == claims
    support.apply(claims, by_id, {"c1": ENTAILED})
    assert claims[0]["support_label"] == ENTAILED


def test_every_corpus_sentence_checked_against_itself_is_never_contradicted():
    import re

    import yaml

    root = Path(support.__file__).resolve().parents[2]
    corpus = yaml.safe_load((root / "tests/fixtures/library_benchmark/corpus.yaml").read_text(encoding="utf-8"))
    texts = [str(line) for doc in corpus["docs"] for line in doc.get("body") or []]
    texts.append((root / "tests/fixtures/long_documents/L001_halvard_cold_brew_trial.md").read_text(encoding="utf-8"))
    sentences = {s.strip() for t in texts for s in re.split(r"(?<=[。！？!?])|(?<=\.)\s+|\n+", t) if len(s.strip()) > 8}
    assert len(sentences) > 300
    wrong = [s for s in sorted(sentences) if support.combine(support.local_checks(s, s, s))[0] == CONTRADICTED]
    assert wrong == []


# -- round 2: the verifier's blocker and notes ---------------------------------------------------------------

@pytest.mark.parametrize("claim, quote", [
    ("The trial steeps coffee for 12 hours", "After the recount, the trial steeps coffee for 12 hours, not 18 hours."),
    ("可頌採用兩次三折加一次四折", "布林朵烘焙坊的可頌採用兩次三折加一次四折，不是三次三折。"),
    ("Release 只從 main 打 tag", "Release 只從 main 打 tag，不從 feature branch。"),
    ("老苔每 24 小時餵一次", "並非每天都要餵，而是每 24 小時餵一次。"),
    ("Annual plans cut churn because buyers decide once", "Annual plans cut churn because buyers decide once rather than monthly."),
    ("麵團發酵需要時間", "麵團發酵不只需要溫度，也需要時間"),
    ("Yeast needs sugar and warmth", "Yeast needs not only sugar but also warmth"),
    ("Resting the dough helps", "There is no doubt that resting the dough helps"),
    ("The recipe works", "It is not untrue that the recipe works"),
    ("Coffee must be fresh", "Coffee cannot be anything but fresh"),
    ("這個步驟很重要", "這個步驟非常重要"),
    ("Coffee helps focus", "Coffee helps focus, if you ask me"),
    ("The starter is ready to use when it doubles", "The starter is ready to use once it doubles"),
    ("這個方案有一個缺點", "這個方案只有一個缺點"),
])
def test_contrast_clauses_and_non_negating_cues_never_flip_the_claim(claim, quote):
    assert _label(claim, quote) == (UNCHECKED, None)


CLAIM_CAN = "Sai 的核心策略問題，是能否運用對使用者過去的理解，提升當下協助的價值。"
QUOTE_CAN = "Sai 能不能因為了解一個人的過去，在今天給出更有價值的協助"


@pytest.mark.parametrize("text", ["能不能", "是不是", "有沒有", "會不會", "要不要", "可不可以", "對不對", "好不好",
                                  "It works whether or not it rains", "Is the starter ready or not?"])
def test_a_not_a_questions_are_not_negations(text):
    assert support._negated(text) is False


@pytest.mark.parametrize("text, negated", [("不能", True), ("沒有", True), ("不是", True), ("不是不", False),
                                           ("是不是不能", True), ("It does not work", True)])
def test_real_negations_still_count(text, negated):
    assert support._negated(text) is negated


@pytest.mark.parametrize("claim, quote", [
    ("他現在在家", "他現在不在家"), ("每個人都同意", "但是不是每個人都同意"), ("這個功能能用", "這個功能不能用"),
    ("機會會再來", "機會不會再來"), ("第一一定最好", "第一不一定最好"), ("AI 智能能取代人類", "AI 智能不能取代人類"),
    ("他現在在家", "他現在不在家嗎？"), ("他現在在家", "他現在不在家呢")])
def test_a_real_negation_inside_a_compound_is_not_read_as_a_question(claim, quote):
    """現在不在 has the shape of 在不在, but the 不 denies: it must stay a negation and contradict the claim."""
    assert support._negated(quote) is True
    assert _label(claim, quote) == (CONTRADICTED, "negation")


@pytest.mark.parametrize("text", ["他能不能來", "我們是不是錯了", "系統能不能用？"])
def test_a_not_a_after_a_pronoun_or_in_a_question_is_not_negation(text):
    assert support._negated(text) is False


@pytest.mark.parametrize("text", ["他現在不在家，對吧？", "這個功能不能用，是吧？", "他現在不在家，是不是？",
                                  "這個功能不能用, right?"])
def test_a_tag_question_after_a_comma_does_not_hide_the_denial_before_it(text):
    """The ？ belongs to the tag (對吧, 是吧), not to 現在不在 or 功能不能 in the clause before the comma."""
    assert support.claim_guard(text)["negated"] is True


def test_every_bound_word_still_reads_as_no_negation():
    words = [w for w in support._NOT_NEGATION.pattern.split("|") if w and all("一" <= ch <= "鿿" for ch in w)]
    assert len(words) > 20 and not [w for w in words if support._negated(w)]


def test_a_quote_asking_can_or_cannot_does_not_contradict_a_claim_saying_whether():
    checks = support.local_checks(CLAIM_CAN, QUOTE_CAN, QUOTE_CAN)
    assert not [c for c in checks if c["check"] == "negation" and c["result"] == "fail"]
    assert support.combine(checks)[0] != CONTRADICTED


def test_the_y_of_a_correction_is_still_contradicted():
    quote = "After the recount, the trial steeps coffee for 12 hours, not 18 hours."
    assert _label("The trial steeps coffee for 18 hours", quote)[0] == CONTRADICTED


def test_an_uncertain_negation_is_neutral_but_still_goes_to_the_model():
    claim, quote = "Kestrel Labs unit tests replace network calls with fakes", \
        "Unit tests at Kestrel Labs never open a real socket; network calls are replaced by fakes."
    checks = support.local_checks(claim, quote)
    assert support.combine(checks) == (NEUTRAL, "negation") and not support.firm(checks)
    assert support.combine(checks, ENTAILED) == (ENTAILED, "model")  # the model resolves it
    record = {"id": "w0.c1", "text": claim, "citations": [{"quote": quote}],
              "support": {"label": NEUTRAL, "checks": checks}}
    assert support.to_ask([record]) == [record]
    # A firm failure is never sent: the model could not raise it.
    firm = support.local_checks("Kestrel Labs unit tests open a real socket", quote)
    assert support.firm(firm) and support.to_ask([{**record, "support": {"checks": firm}}]) == []


def test_combine_says_entailed_only_when_a_model_did():
    import yaml

    from scripts.eval_support import FIXTURE

    bogus = [{"check": "x", "result": "fail", "label": ENTAILED}, {"check": "y", "result": "pass"}]
    assert support.combine(bogus) == (UNCHECKED, None)
    assert support.combine(bogus, "entailed") == (UNCHECKED, None)  # only the exact label counts
    for pair in yaml.safe_load(FIXTURE.read_text(encoding="utf-8"))["pairs"]:
        checks = support.local_checks(pair["claim"], pair["quote"], pair.get("context"))
        for model in (None, NEUTRAL, CONTRADICTED, "BOGUS"):
            assert support.combine(checks, model)[0] != ENTAILED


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
