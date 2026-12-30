"""SAI-304 (ADR-112), SAI-383: a claim's regions are derived from it when read; nothing is stored."""

from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from typing import Literal

import pytest

from sai.jsonl_store import append_jsonl_line
from sai.knowledge import claims as claims_mod
from sai.knowledge.claim_models import claim_keys
from sai.knowledge.claims import ClaimError, ClaimStore, EvidenceRef, ResearchBlock
from sai.knowledge.primary_region import RegionIndex
from sai.runtime import support
from sai.runtime.source_passage import Headed
from tests.knowledge.test_source_revisions import _present

WS = "workspace.local-default"
OK = {"label": "SUPPORTED", "basis": "quote_in_shown_passage"}
BAD = {"label": "FAILED", "basis": "quote_in_shown_passage"}


class FakeLibrary:
    def __init__(self, tmp: Path, placed: dict[str, str | None]) -> None:
        self.file = tmp / "library" / "shelves.jsonl"
        self.workspace_id = WS
        self.placed = placed
        self.builds = 0

    def region_index(self, shelves=None):
        self.builds += 1
        return RegionIndex(source_ids=tuple(self.placed), names={"dom_a": "企業管理", "dom_b": "人工智慧"},
                           primary={sid: dom for sid, dom in self.placed.items() if dom})

    def headed(self, _source_id):
        return Headed("")


def _store(tmp: Path, placed: dict[str, str | None] | None = None) -> ClaimStore:
    return ClaimStore.for_library(FakeLibrary(tmp, placed or {"s1": "dom_a", "s2": "dom_b", "s3": None}))


def _ref(
    source: str,
    quote: str,
    key: str | None = None,
    *,
    context: str | None = "",
    origin: Literal["essence", "contradiction", "conversation", "research"] = "essence",
) -> EvidenceRef:
    """`context` left out: the quote is a whole sentence of its source."""
    context = quote if context == "" else context
    return EvidenceRef(source_id=source, quote=quote, independence_key=key or source, context=context, origin=origin)


def _lines(store: ClaimStore) -> list[str]:
    return store.file.read_text(encoding="utf-8").splitlines() if store.file.exists() else []


def test_a_claim_is_in_the_primary_regions_of_its_evidence_sources(tmp_path):
    store = _store(tmp_path)
    one = store.propose("導入後成本降低", [_ref("s1", "成本降低")], [OK])
    assert one.region_ids == ["dom_a"]
    both = store.propose("導入後成本降低", [_ref("s2", "成本降低")], [OK])
    assert both.id == one.id and both.region_ids == ["dom_a", "dom_b"]
    assert [c.id for c in store.list(region_id="dom_a")] == [one.id] == [c.id for c in store.list(region_id="dom_b")]
    assert len(store.list(scope="library")) == 1
    assert all(not json.loads(line)["claim_topics"] for line in _lines(store))


def test_a_source_without_a_region_puts_the_claim_in_unplaced(tmp_path):
    store = _store(tmp_path)
    claim = store.propose("沒有區域的句子", [_ref("s3", "沒有區域")], [OK])
    assert claim.region_ids == [] and store.get(claim.id)[0].region_ids == []
    assert store.list(region_id="dom_a") == [] and [c.id for c in store.list()] == [claim.id]


def test_a_moved_source_takes_its_claims_along_and_writes_no_claim_row(tmp_path):
    store = _store(tmp_path)
    claim = store.propose("句子", [_ref("s1", "引文一")], [OK])
    before = store.file.read_bytes()
    store.library.placed["s1"] = "dom_b"
    moved = store.get(claim.id)[0]
    assert moved.region_ids == ["dom_b"] and moved.support[0].id == claim.support[0].id
    assert store.list(region_id="dom_a") == [] and [c.id for c in store.list(region_id="dom_b")] == [claim.id]
    assert store.file.read_bytes() == before


def test_one_read_builds_the_region_index_once(tmp_path):
    store = _store(tmp_path)
    for n in range(3):
        store.propose(f"第 {n} 句", [_ref("s1", f"引文 {n}"), _ref("s2", f"另一段 {n}")], [OK, OK])
    store.library.builds = 0
    assert len(store.list()) == 3 and store.library.builds == 1


def test_old_topic_links_still_load_and_are_ignored(tmp_path):
    store = _store(tmp_path)
    claim = store.propose("句子", [_ref("s1", "引文一")], [OK])
    old = json.loads(_lines(store)[0])
    old["op_id"] = "op_from_before_sai_383"
    old["claims"] = []
    old["claim_evidence"] = []
    old["claim_support"] = []
    old["claim_topics"] = [{"tenant_id": WS, "claim_id": claim.id, "topic_id": "tpc_retired", "basis": "evidence",
                            "evidence_id": claim.support[0].id, "at": "2026-11-01T00:00:00+00:00"}]
    append_jsonl_line(store.file, json.dumps(old, ensure_ascii=False))
    assert store.verify()["ok"] and store.verify()["ops"] == 2
    assert store.get(claim.id)[0].region_ids == ["dom_a"]


def _candidate(store: ClaimStore, text: str = "成本降低 30%") -> claims_mod.Claim:
    return _present(store.propose(text, [_ref("s1", text)], [OK]))


def test_every_allowed_transition(tmp_path):
    store = _store(tmp_path)
    c = _candidate(store)
    c = store.act(c.id, "confirm", c.version)
    assert (c.status, c.version) == ("confirmed", 2)
    same = store.act(c.id, "confirm", c.version)
    assert same.version == 2 and len(_lines(store)) == 2
    c = store.act(c.id, "retire", c.version)
    assert c.status == "retired"
    c = store.act(c.id, "restore", c.version)
    assert c.status == "confirmed"
    c = store.act(c.id, "reject", c.version)
    assert c.status == "rejected"
    c = store.act(c.id, "correct", c.version, text="成本降低 25%")
    assert (c.status, c.text) == ("confirmed", "成本降低 25%")
    c = store.act(c.id, "archive", c.version)
    assert c.status == "archived"
    c = store.act(c.id, "restore", c.version)
    assert c.status == "confirmed"
    versions = store.get(c.id)[1]
    assert [v.event for v in versions] == ["proposed", "confirmed", "retired", "restored", "rejected", "corrected",
                                           "archived", "restored"]


@pytest.mark.parametrize("setup, action", [
    ([], "retire"), ([], "restore"), (["confirm", "retire"], "reject"), (["confirm", "retire"], "retire"),
    (["reject"], "reject"), (["reject"], "confirm"), (["archive"], "confirm"), (["archive"], "reject"),
    (["archive"], "archive"), ([], "nonsense"),
])
def test_a_disallowed_transition_is_refused_and_writes_nothing(tmp_path, setup, action):
    store = _store(tmp_path)
    c = _candidate(store)
    for step in setup:
        c = store.act(c.id, step, c.version)
    before = _lines(store)
    with pytest.raises(ClaimError) as exc:
        store.act(c.id, action, c.version)
    assert exc.value.code == ("bad_action" if action == "nonsense" else "bad_transition")
    assert exc.value.status == (400 if action == "nonsense" else 409)
    assert _lines(store) == before


@pytest.mark.parametrize("path, prior", [([], "candidate"), (["confirm"], "confirmed"), (["reject"], "rejected"),
                                         (["confirm", "retire"], "retired")])
def test_restore_returns_to_the_status_before_archive(tmp_path, path, prior):
    store = _store(tmp_path)
    c = _candidate(store)
    for step in path:
        c = store.act(c.id, step, c.version)
    c = store.act(c.id, "archive", c.version)
    assert c.status == "archived" and store.get(c.id)[1][-1].prior_status == prior
    assert store.act(c.id, "restore", c.version).status == prior


def test_a_rejected_wording_blocks_later_proposals_and_a_correction_moves_on(tmp_path):
    store = _store(tmp_path)
    c = _candidate(store, "會降低成本")
    c = store.act(c.id, "reject", c.version)
    c = store.act(c.id, "correct", c.version, text="在流程標準化之後會降低成本")
    assert c.status == "confirmed"
    before = _lines(store)
    assert store.propose("會降低成本", [_ref("s2", "會降低成本")], [OK]) is None
    assert _lines(store) == before
    joined = store.propose("在流程標準化之後會降低成本", [_ref("s2", "會降低成本")], [OK])
    assert joined.id == c.id and len(joined.support) == 2


def test_correcting_a_rejected_claim_with_the_same_text_brings_it_back_and_evidence_joins_it(tmp_path):
    store = _store(tmp_path)
    c = _candidate(store, "會降低成本")
    c = store.act(c.id, "reject", c.version)
    c = store.act(c.id, "correct", c.version, text="會降低成本")
    assert c.status == "confirmed" and c.quote_only_count == 1
    again = store.propose("會降低成本", [_ref("s2", "會降低成本")], [OK])
    assert again is not None and again.id == c.id and again.quote_only_count == 2


def test_a_proposal_equivalent_to_a_retired_claim_only_adds_evidence(tmp_path):
    store = _store(tmp_path)
    c = _candidate(store)
    c = store.act(c.id, "confirm", c.version)
    c = store.act(c.id, "retire", c.version)
    again = store.propose("成本降低 30%", [_ref("s2", "成本降低 30%")], [OK])
    assert again.id == c.id and again.status == "retired" and len(again.support) == 2


def test_a_stale_version_is_refused_and_a_resend_of_the_same_action_writes_nothing(tmp_path):
    store = _store(tmp_path)
    c = _candidate(store)
    store.act(c.id, "confirm", 1)
    before = _lines(store)
    with pytest.raises(ClaimError) as exc:
        store.act(c.id, "reject", 1)
    assert exc.value.code == "stale_version" and _lines(store) == before
    assert store.act(c.id, "confirm", 1).version == 2 and _lines(store) == before


def test_correct_cannot_create_a_twin_of_another_live_claim(tmp_path):
    store = _store(tmp_path)
    a = _candidate(store, "成本降低 30%")
    b = _candidate(store, "成本降低 20%")
    before = _lines(store)
    with pytest.raises(ClaimError) as exc:
        store.act(b.id, "correct", b.version, text="成本降低 ３０％")
    assert exc.value.code == "duplicate_of" and exc.value.extra["duplicate_of"] == a.id and _lines(store) == before


def test_quote_only_until_a_model_says_entailed(tmp_path):
    store = _store(tmp_path)
    c = _candidate(store)
    assert (c.support_count, c.quote_only_count, c.mismatch_count) == (0, 1, 0)
    c = store.set_support(c.support[0].id, "ENTAILED", "prov/model", support.SUPPORT_VERSION)
    assert (c.support_count, c.quote_only_count) == (1, 0)


def test_only_a_model_makes_a_quote_a_counter(tmp_path):
    """ADR-137: a literal contradiction is a reason to ask, and the model's answer stands."""
    store = _store(tmp_path)
    c = store.propose("成本降低 30%", [_ref("s1", "成本增加 30%")], [OK])
    ev = c.support[0].id
    assert support.combine(support.local_checks("成本降低 30%", "成本增加 30%")) == ("NEUTRAL", "direction")
    assert (c.support_count, c.quote_only_count, c.counter_count) == (0, 1, 0)
    c = store.set_support(ev, "CONTRADICTED", "prov/model", support.SUPPORT_VERSION)
    assert (c.support[0].support_label, c.support[0].set_by, c.counter_count) == ("CONTRADICTED", "model", 1)
    c = store.set_support(ev, "ENTAILED", "prov/model", support.SUPPORT_VERSION)
    assert (c.support[0].support_label, c.support_count, c.counter_count) == ("ENTAILED", 1, 0)


def test_only_a_model_makes_a_mismatch(tmp_path):
    store = _store(tmp_path)
    unread = store.propose("喝水會降低成本", [_ref("s1", "如果流程標準化，會降低成本")], [OK])
    assert unread.support[0].set_by == "condition" and (unread.mismatch_count, unread.quote_only_count) == (0, 1)
    modelled = store.set_support(unread.support[0].id, "NEUTRAL", "prov/model", support.SUPPORT_VERSION)
    assert modelled.mismatch_count == 1
    unsure = store.propose("價格較不穩定", [_ref("s2", "價格穩定，供應不穩定")], [OK])
    label = unsure.support[0]
    assert label.support_label in ("UNCHECKED", "NEUTRAL") and unsure.mismatch_count == 0 and unsure.quote_only_count == 1


def test_model_labels_can_go_back_and_forth_and_every_write_lands(tmp_path):
    store = _store(tmp_path)
    c = _candidate(store)
    ev = c.support[0].id
    for label in ("ENTAILED", "CONTRADICTED", "ENTAILED"):
        c = store.set_support(ev, label, "prov/model", support.SUPPORT_VERSION)
    assert c.support[0].support_label == "ENTAILED" and len(_lines(store)) == 4
    same = store.set_support(ev, "ENTAILED", "prov/model", support.SUPPORT_VERSION)
    assert len(_lines(store)) == 4 and same.support_count == 1


def test_an_older_support_version_is_rechecked_on_read_without_rewriting_the_file(tmp_path, monkeypatch):
    store = _store(tmp_path)
    c = store.propose("成本降低 30%", [_ref("s1", "成本增加 30%", context="導入後成本增加 30%。")], [OK])
    before, now = store.file.read_text(encoding="utf-8"), support.SUPPORT_VERSION
    monkeypatch.setattr(support, "SUPPORT_VERSION", "support/999")
    again = store.get(c.id)[0]
    assert again.support[0].support_label == "NEUTRAL" and again.support[0].support_version == now
    assert store.file.read_text(encoding="utf-8") == before


def test_a_mismatch_saved_under_support_5_is_rechecked_with_the_sai_605_number_rules(tmp_path, monkeypatch):
    store = _store(tmp_path)
    with monkeypatch.context() as old:
        old.setattr(support, "SUPPORT_VERSION", "support/5")
        firm = [{"check": "numbers", "result": "fail", "label": "NEUTRAL"}]
        old.setattr(support, "local_checks", lambda *_a, **_k: firm)
        c = store.propose("先做好一件事。", [_ref("s1", "先把這件事做好。", context="先把這件事做好。")], [OK])
        assert c.mismatch_count == 1 and c.support[0].support_label == "NEUTRAL"
    before = store.file.read_text(encoding="utf-8")
    again = store.get(c.id)[0]
    assert again.mismatch_count == 0 and again.support[0].support_label != "NEUTRAL"
    assert store.file.read_text(encoding="utf-8") == before


def test_a_counter_saved_by_an_older_negation_check_stops_counting_on_read(tmp_path, monkeypatch):
    claim, quote = "Sai 的核心策略問題，是能否運用對使用者過去的理解，提升當下協助的價值。", \
        "Sai 能不能因為了解一個人的過去，在今天給出更有價值的協助"
    store = _store(tmp_path)
    with monkeypatch.context() as old:
        old.setattr(support, "SUPPORT_VERSION", "support/4")
        old.setattr(support, "local_checks", lambda c, q, context=None: support._checks(c, q, context))
        pattern = support._NOT_NEGATION.pattern
        old.setattr(support, "_NOT_NEGATION", re.compile(pattern[pattern.index("不同|") :], re.IGNORECASE))
        c = store.propose(claim, [_ref("s1", quote, context=quote)], [OK])
        stored = json.loads(_lines(store)[-1])["claim_support"][0]["checks"]
        assert support.combine(stored)[0] == "CONTRADICTED"
    before = store.file.read_text(encoding="utf-8")
    again = store.get(c.id)[0]
    assert again.counter_count == 0 and again.support[0].support_label != "CONTRADICTED"
    assert store.file.read_text(encoding="utf-8") == before


A_NOT_A = "Sai 能不能提升協助的價值"


def _old_negation(mp):
    pattern = support._NOT_NEGATION.pattern
    mp.setattr(support, "_NOT_NEGATION", re.compile(pattern[pattern.index("不同|") :], re.IGNORECASE))


def test_a_wording_stored_under_an_older_negation_rule_still_matches_its_claim(tmp_path, monkeypatch):
    store = _store(tmp_path)
    with monkeypatch.context() as old:
        _old_negation(old)
        a = store.propose(A_NOT_A, [_ref("s1", "q1", context="q1")], [OK])
        old_key = claim_keys(A_NOT_A)[2]
    assert claim_keys(A_NOT_A)[2] != old_key
    before = store.file.read_text(encoding="utf-8")
    assert store.live_match_id(A_NOT_A) == a.id
    assert store.file.read_text(encoding="utf-8") == before
    b = store.propose(A_NOT_A, [_ref("s2", "q2", context="q2")], [OK])
    assert b.id == a.id and len(store.list()) == 1 and len(b.support) == 2


def test_a_wording_rejected_under_an_older_negation_rule_stays_rejected(tmp_path, monkeypatch):
    store = _store(tmp_path)
    with monkeypatch.context() as old:
        _old_negation(old)
        a = store.propose(A_NOT_A, [_ref("s1", "q1", context="q1")], [OK])
        store.act(a.id, "reject", a.version)
    before = _lines(store)
    assert store.propose(A_NOT_A, [_ref("s2", "q2", context="q2")], [OK]) is None
    assert _lines(store) == before


def test_a_research_claim_stored_under_an_older_negation_rule_is_still_found(tmp_path, monkeypatch):
    store = _store(tmp_path)
    ref = EvidenceRef(source_id="run1", quote="", independence_key="run1", origin="research",
                      research=ResearchBlock(research_run_id="run1", claim_index=0))
    with monkeypatch.context() as old:
        _old_negation(old)
        a = store.propose(A_NOT_A, [ref], [OK], by="owner")
    found = store.find_research_claim("run1", 0, A_NOT_A)
    assert found is not None and found.id == a.id


def test_a_tag_question_stored_while_its_comma_did_not_end_the_question_still_matches(tmp_path, monkeypatch):
    text = "他現在不在家，對吧？"
    store = _store(tmp_path)
    with monkeypatch.context() as old:
        old.setattr(
            support,
            "_NOT_NEGATION",
            re.compile(
                support._NOT_NEGATION.pattern.replace(
                    "(?=[^，,、：:。！!；;\\n嗎]*[？?])", "(?=[^。！!；;\\n嗎]*[？?])"
                ),
                re.IGNORECASE,
            ),
        )
        a = store.propose(text, [_ref("s1", "q1", context="q1")], [OK])
        old_key = claim_keys(text)[2]
    assert claim_keys(text)[2] != old_key
    before = store.file.read_text(encoding="utf-8")
    assert store.live_match_id(text) == a.id
    assert store.file.read_text(encoding="utf-8") == before


def _against(store: ClaimStore, c: claims_mod.Claim, ref: EvidenceRef, check: dict = OK) -> claims_mod.Claim:
    """Counter evidence that a model read as opposite to the claim."""
    c = store.add_evidence(c.id, "counter", ref, check)
    return store.set_support(c.counter[-1].id, "CONTRADICTED", "prov/model", support.SUPPORT_VERSION)


def test_a_counter_quote_with_other_figures_counts_as_a_counter_once_a_model_says_so(tmp_path):
    store = _store(tmp_path)
    c = _candidate(store)
    ref = _ref("s2", "成本增加 10%", origin="contradiction")
    literal = store.add_evidence(c.id, "counter", ref, OK)
    assert (literal.counter_count, literal.counter[0].counted) == (0, None)
    c = _against(store, c, ref)
    assert c.counter_count == 1 and c.counter[0].support_label == "CONTRADICTED"


def test_evidence_from_one_document_counts_once_and_failed_quotes_count_nowhere(tmp_path):
    store = _store(tmp_path)
    c = store.propose("成本降低 30%", [_ref("s1", "成本降低 30%", "doc"), _ref("s2", "成本降低 30%。", "doc")], [OK, OK])
    assert c.quote_only_count == 1 and len(c.support) == 2
    c = store.add_evidence(c.id, "support", _ref("s3", "成本降低 30%", "other"), BAD)
    assert c.quote_only_count == 1 and c.support[-1].counted is None


def test_a_material_correction_resets_the_counts_and_keeps_the_old_evidence(tmp_path):
    store = _store(tmp_path)
    c = _candidate(store)
    c = store.set_support(c.support[0].id, "ENTAILED", "prov/model", support.SUPPORT_VERSION)
    c = _against(store, c, _ref("s2", "成本增加 10%", origin="contradiction"))
    assert (c.support_count, c.counter_count) == (1, 1)
    c = store.act(c.id, "correct", c.version, text="成本降低 20%")
    assert (c.support_count, c.quote_only_count, c.mismatch_count, c.counter_count) == (0, 0, 0, 0)
    assert len(c.support) == 1 and len(c.counter) == 1 and not c.support[0].current
    again = store.propose("成本降低 20%", [_ref("s1", "成本降低 30%")], [OK])
    assert again.id == c.id and len(again.support) == 2 and again.support[-1].current


def test_disputed_is_derived_from_op_order_and_survives_archive(tmp_path):
    store = _store(tmp_path)
    c = _candidate(store)
    c = store.act(c.id, "confirm", c.version)
    c = _against(store, c, _ref("s2", "成本增加 10%", origin="contradiction"))
    assert c.review == "disputed" and c.status == "confirmed"
    c = store.act(c.id, "confirm", c.version)
    assert c.review == "none" and store.get(c.id)[1][-1].event == "reviewed"
    c = store.set_support(c.counter[0].id, "CONTRADICTED", "prov/model", support.SUPPORT_VERSION)
    assert c.review == "none"
    c = _against(store, c, _ref("s3", "成本沒有降低", "other", origin="contradiction"))
    assert c.review == "disputed"
    c = store.act(c.id, "archive", c.version)
    c = store.act(c.id, "restore", c.version)
    assert c.review == "disputed"
    assert [x.id for x in store.list(scope="library", review="disputed")] == [c.id]


@pytest.mark.parametrize("a, b", [
    ("10²", "102"), ("5%", "5"), ("12 小時", "12 天"), ("會降低成本", "不會降低成本"),
    ("會降低成本", "如果流程標準化，會降低成本"), ("2024 年增加", "2025 年增加"), ("目前成本高", "過去成本高"),
    ("可能降低", "降低"), ("1,000 人", "1000 人"),
])
def test_wordings_that_are_different_claims(a, b):
    assert claim_keys(a)[:1] + claim_keys(a)[2:] != claim_keys(b)[:1] + claim_keys(b)[2:]


@pytest.mark.parametrize("a, b", [("成本降低 30%。", "成本降低 30%"), ("３０％", "30%"), ("３．５％", "3.5%"), ("成本，降低", "成本 降低")])
def test_wordings_that_are_one_claim(a, b):
    assert (claim_keys(a)[0], claim_keys(a)[2]) == (claim_keys(b)[0], claim_keys(b)[2])


def test_a_guard_that_raises_keys_the_claim_by_its_exact_text(tmp_path, monkeypatch):
    class Broken:
        def finditer(self, text):
            raise ValueError("boom")

    monkeypatch.setattr(support, "_TIME_WORDS", Broken())
    _text_key, guard, key = claim_keys("成本降低 30%")
    assert guard.ok is False and key.startswith("raw:")
    assert claim_keys("成本降低 30%")[2] == key
    assert claim_keys("成本降低 31%")[2] != key
    store = _store(tmp_path)
    c = _candidate(store)
    assert _candidate(store).id == c.id and len(_lines(store)) == 1
    store.act(c.id, "reject", 1)
    assert store.propose("成本降低 30%", [_ref("s2", "x")], [OK]) is None


def test_a_torn_last_line_is_skipped_and_the_next_write_is_clean(tmp_path):
    store = _store(tmp_path)
    c = _candidate(store)
    with store.file.open("ab") as f:
        f.write(b'{"format": 1, "op_id": "half')
    assert store.integrity()["skipped_lines"] == 1 and [x.id for x in store.list(scope="library")] == [c.id]
    store.act(c.id, "confirm", 1)
    assert store.integrity() == {"skipped_lines": 1, "duplicate_ops": 0, "invalid_ops": 0}
    assert store.get(c.id)[0].status == "confirmed" and len(_lines(store)) == 3


def test_a_write_that_landed_but_raised_is_not_written_twice(tmp_path, monkeypatch):
    store = _store(tmp_path)
    c = _candidate(store)
    real = claims_mod.append_jsonl_line

    def landed_then_raised(path, line):
        real(path, line)
        raise OSError("disk said no after the write")

    monkeypatch.setattr(claims_mod, "append_jsonl_line", landed_then_raised)
    with pytest.raises(OSError):
        store.act(c.id, "confirm", 1)
    monkeypatch.setattr(claims_mod, "append_jsonl_line", real)
    again = store.act(c.id, "confirm", 1)
    assert again.version == 2 and len(_lines(store)) == 2
    nxt = store.act(c.id, "reject", 2)
    assert nxt.version == 3 and store.verify()["ok"]
    monkeypatch.setattr(claims_mod, "append_jsonl_line", landed_then_raised)
    with pytest.raises(OSError):
        store.set_support(c.support[0].id, "ENTAILED", "prov/model", support.SUPPORT_VERSION)
    monkeypatch.setattr(claims_mod, "append_jsonl_line", real)
    store.set_support(c.support[0].id, "ENTAILED", "prov/model", support.SUPPORT_VERSION)
    assert sum(1 for line in _lines(store) if '"set_support"' in line) == 1


def test_a_duplicated_op_counts_once_and_an_invalid_op_is_dropped_whole(tmp_path):
    store = _store(tmp_path)
    c = _candidate(store)
    line = _lines(store)[0]
    append_jsonl_line(store.file, line)
    assert store.integrity()["duplicate_ops"] == 1 and len(store.get(c.id)[1]) == 1
    bad = json.loads(line)
    bad["op_id"] = "op_bad"
    bad["claims"] = []
    bad["claim_evidence"][0]["claim_id"] = "clm_nope"
    append_jsonl_line(store.file, json.dumps(bad, ensure_ascii=False))
    report = store.verify()
    assert report["integrity"]["invalid_ops"] == 1 and report["invalid"][0]["op_id"] == "op_bad"
    assert len(store.get(c.id)[0].support) == 1


def test_an_op_failure_writes_nothing(tmp_path, monkeypatch):
    store = _store(tmp_path)
    monkeypatch.setattr(claims_mod, "append_jsonl_line", lambda path, line: (_ for _ in ()).throw(OSError("ops")))
    with pytest.raises(OSError):
        _candidate(store)
    assert store.verify()["ok"] and not store.file.exists()


def test_claims_check_reports_each_file_state(tmp_path, monkeypatch, capsys):
    import scripts.claims_check as check

    store = _store(tmp_path)
    c = _candidate(store)
    append_jsonl_line(store.file, _lines(store)[0])
    with store.file.open("ab") as f:
        f.write(b"{torn")
    monkeypatch.setattr(check, "Library", lambda ws, root: store.library)
    assert check.main(["--knowledge-root", str(tmp_path)]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["integrity"] == {"skipped_lines": 1, "duplicate_ops": 1, "invalid_ops": 0}
    assert report["claims"] == 1 and c.id


def _pc(tmp_path):
    from sai.runtime.personal_context import PersonalContextStore

    return PersonalContextStore(persist=True, persist_dir=tmp_path / "ctx")


def test_personal_context_items_map_to_the_four_statuses(tmp_path):
    from sai.knowledge.claims_personal import personal_context_claims

    store = _pc(tmp_path)
    cand = store.create(category="GOAL", title="g", content="想學日文", origin="INFERRED", workspace_id=WS)
    conf = store.create(category="GOAL", title="g2", content="想跑馬拉松", workspace_id=WS)
    rej = store.create(category="GOAL", title="g3", content="想搬家", origin="INFERRED", workspace_id=WS)
    store.reject(rej.id)
    gone = store.create(category="GOAL", title="g4", content="想換工作", workspace_id=WS)
    store.deactivate(gone.id)
    by_id = {c.id: c for c in personal_context_claims(store, WS, "goal")}
    assert {by_id[cand.id].status, by_id[conf.id].status, by_id[rej.id].status, by_id[gone.id].status} == {
        "candidate", "confirmed", "rejected", "archived"}
    assert all(c.version == 1 and c.support_count == 0 and c.quote_only_count == 0 for c in by_id.values())
    assert personal_context_claims(store, WS, "PROFILE") == []


def test_personal_context_corrections_keep_the_root_id_and_count_versions(tmp_path):
    from sai.knowledge.claims_personal import personal_context_act, personal_context_claims, personal_context_get

    store = _pc(tmp_path)
    root = store.create(category="GOAL", title="g", content="想學日文", origin="INFERRED", workspace_id=WS)
    c = personal_context_act(store, WS, root.id, "correct", 1, "想學韓文")
    c = personal_context_act(store, WS, c.id, "correct", 2, "想學法文")
    assert c.id == root.id and c.version == 3 and c.text == "想學法文" and c.status == "confirmed"
    assert [i.title for i in store.list_all(workspace_id=WS) if i.status == "active"] == ["想學法文"]
    assert [x.id for x in personal_context_claims(store, WS)] == [root.id]
    with pytest.raises(ClaimError) as exc:
        personal_context_act(store, WS, root.id, "confirm", 1)
    assert exc.value.code == "stale_version"
    for action in ("retire", "restore"):
        with pytest.raises(ClaimError) as exc:
            personal_context_act(store, WS, root.id, action, 3)
        assert exc.value.code == "not_supported_for_personal_context" and exc.value.status == 400
    assert personal_context_get(store, WS, root.id).version == 3


def test_a_rejected_personal_context_item_can_be_corrected_once_and_not_archived(tmp_path):
    from sai.knowledge.claims_personal import personal_context_act, personal_context_get

    store = _pc(tmp_path)
    root = store.create(category="GOAL", title="g", content="想學日文", origin="INFERRED", workspace_id=WS)
    assert personal_context_act(store, WS, root.id, "reject", 1).status == "rejected"
    with pytest.raises(ClaimError) as exc:
        personal_context_act(store, WS, root.id, "archive", 1)
    assert exc.value.code == "not_supported_for_personal_context"
    results: list = []
    gate = threading.Barrier(2)

    def correct():
        gate.wait()
        try:
            results.append(personal_context_act(store, WS, root.id, "correct", 1, "想學韓文"))
        except ClaimError as err:
            results.append(err.code)

    threads = [threading.Thread(target=correct) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(type(r).__name__ for r in results) == ["Claim", "str"]
    heads = [i for i in store.list_all(workspace_id=WS) if i.supersedes == root.id]
    assert len(heads) == 1 and heads[0].lifecycle == "CONFIRMED" and heads[0].status == "active"
    claim = personal_context_get(store, WS, root.id)
    assert claim.status == "confirmed" and claim.version == 2
    assert store.get(root.id).lifecycle == "REJECTED"


def test_counter_quote_check_locates_the_quote_and_skips_the_figure_match(tmp_path):
    from sai.knowledge.claims import counter_quote_check

    source = "導入一年後，成本增加 10%。部分廠商宣稱成本增加 50%。"
    passed = counter_quote_check(source, "成本增加 10%", source_id="s2")
    assert passed["label"] == "SUPPORTED" and passed["checks"][0]["ok"] and passed["checks"][0]["source_id"] == "s2"
    assert set(passed) == {"label", "basis", "checks"}
    framed = counter_quote_check(source, "成本增加 50%")
    assert framed["label"] == "FAILED" and "framed" in framed["checks"][0]["reason"]
    missing = counter_quote_check(source, "成本增加 20%")
    assert missing["label"] == "FAILED" and missing["checks"][0]["reason"] == "the quote is not in the source"
    store = _store(tmp_path)
    c = _against(store, _candidate(store), _ref("s2", "成本增加 10%", origin="contradiction"), passed)
    assert c.counter_count == 1
    c = _against(store, c, _ref("s1", "成本增加 50%", origin="contradiction"), framed)
    assert c.counter_count == 1 and c.counter[-1].counted is None


def test_set_support_reruns_local_checks_from_an_older_support_version(tmp_path, monkeypatch):
    store = _store(tmp_path)
    with monkeypatch.context() as patch:
        patch.setattr(support, "SUPPORT_VERSION", "support/0")
        patch.setattr(support, "local_checks", lambda *_a, **_k: [])
        c = store.propose("成本降低 30%", [_ref("s1", "成本增加 30%", context="導入後成本增加 30%。")], [OK])
    ev = c.support[0].id
    c = store.set_support(ev, "ENTAILED", "prov/model", support.SUPPORT_VERSION)
    row = json.loads(_lines(store)[-1])["claim_support"][0]
    assert row["checks"] and row["support_version"] == support.SUPPORT_VERSION
    assert c.support[0].support_label == "ENTAILED" and c.support_count == 1


def test_get_returns_the_versions_and_integrity_of_the_same_read(tmp_path):
    store = _store(tmp_path)
    c = _candidate(store)
    claim, versions, integrity = store.get(c.id)
    assert claim.id == c.id and len(versions) == 1 and integrity == {"skipped_lines": 0, "duplicate_ops": 0, "invalid_ops": 0}


def _pc_item(store, status: str):
    item = store.create(category="GOAL", title="g", content="想學日文", origin="INFERRED", workspace_id=WS)
    if status == "confirmed":
        store.confirm(item.id)
    elif status == "rejected":
        store.reject(item.id)
    elif status == "archived":
        store.deactivate(item.id)
    return item


@pytest.mark.parametrize("status, action", [
    ("rejected", "confirm"), ("archived", "confirm"), ("archived", "correct"),
    ("rejected", "reject"), ("archived", "reject"), ("archived", "archive"),
])
def test_a_personal_context_action_outside_the_table_is_409_and_writes_nothing(tmp_path, status, action):
    from sai.knowledge.claims_personal import personal_context_act, personal_context_get

    store = _pc(tmp_path)
    item = _pc_item(store, status)
    assert personal_context_get(store, WS, item.id).status == status
    before = [repr(i) for i in store.list_all(workspace_id=WS)]
    with pytest.raises(ClaimError) as exc:
        personal_context_act(store, WS, item.id, action, 1, "想學韓文" if action == "correct" else None)
    assert (exc.value.code, exc.value.status, exc.value.extra["current"]) == ("bad_transition", 409, status)
    assert [repr(i) for i in store.list_all(workspace_id=WS)] == before


def test_an_inference_whose_confirmation_lapsed_lists_as_candidate_until_confirmed_again(tmp_path):
    from sai.knowledge.claims_personal import personal_context_act, personal_context_claims

    store = _pc(tmp_path)
    item = store.create(category="GOAL", title="g", content="想學日文", origin="INFERRED", lifecycle="CONFIRMED",
                        workspace_id=WS)
    assert store.get(item.id).needs_reconfirmation
    assert [c.status for c in personal_context_claims(store, WS)] == ["candidate"]
    assert personal_context_act(store, WS, item.id, "confirm", 1).status == "confirmed"
    assert not store.get(item.id).needs_reconfirmation
    assert [c.status for c in personal_context_claims(store, WS)] == ["confirmed"]


def test_confirming_a_confirmed_personal_context_item_writes_nothing(tmp_path, monkeypatch):
    from sai.knowledge.claims_personal import personal_context_act

    store = _pc(tmp_path)
    item = _pc_item(store, "confirmed")
    monkeypatch.setattr(store, "confirm", lambda *_a, **_k: pytest.fail("confirm reached the store"))
    assert personal_context_act(store, WS, item.id, "confirm", 1).status == "confirmed"


_NEAR = "團隊每季回顧定價留存與交付並把結論寫進備忘供下一季對照使用"
_NEAR_AGAIN = _NEAR + "並"


def test_a_same_source_near_wording_is_not_written(tmp_path):
    store = _store(tmp_path)
    first = store.propose(_NEAR, [_ref("s1", "回顧定價")], [OK])
    again = store.propose(_NEAR_AGAIN, [_ref("s1", "寫進備忘")], [OK])
    assert again is not None and again.id == first.id
    assert len(store.list()) == 1 and len(_lines(store)) == 1
    assert store.get(first.id)[0].text == _NEAR


def test_a_different_wording_from_the_same_source_is_still_added(tmp_path):
    store = _store(tmp_path)
    first = store.propose(_NEAR, [_ref("s1", "回顧定價")], [OK])
    other = store.propose("客戶已經決定停用這套方案並改走另一條收費路徑", [_ref("s1", "停用")], [OK])
    assert other.id != first.id and len(store.list()) == 2


def test_a_near_wording_from_another_source_is_still_added(tmp_path):
    store = _store(tmp_path)
    first = store.propose(_NEAR, [_ref("s1", "回顧定價")], [OK])
    other = store.propose(_NEAR_AGAIN, [_ref("s2", "寫進備忘")], [OK])
    assert other.id != first.id and {c.id for c in store.list()} == {first.id, other.id}
