"""Same-source claim wording. The strings are the requirement, not the helper's output."""

from sai.knowledge.claim_meaning import fold_claims, normalize_claim_text, same_claim_meaning, token_jaccard

_BASE = "團隊每季回顧定價留存與交付並把結論寫進備忘供下一季對照使用"
_SOURCES = frozenset({"src-a"})


def test_normalize_folds_punctuation_width_space_and_case():
    assert normalize_claim_text("  Hello，World　") == "hello,world"
    assert normalize_claim_text("Hello,  World") == "hello, world"


def test_the_same_sources_and_a_repeated_character_count_as_one():
    assert token_jaccard(_BASE, _BASE + "並") == 1.0
    assert same_claim_meaning(_BASE, _SOURCES, _BASE + "並", _SOURCES)


def test_another_source_stays_separate():
    assert not same_claim_meaning(_BASE, _SOURCES, _BASE + "並", frozenset({"src-b"}))


def test_an_empty_source_set_stays_separate():
    assert not same_claim_meaning(_BASE, frozenset(), _BASE, frozenset())


def test_a_negation_stays_separate_even_when_most_tokens_match():
    left = "公司每季會向留下的客戶持續收費並把金額寫進合約備忘直到期限結束"
    right = "公司每季不會向留下的客戶持續收費並把金額寫進合約備忘直到期限結束"
    assert token_jaccard(left, right) >= 0.92
    assert not same_claim_meaning(left, _SOURCES, right, _SOURCES)


def test_a_low_overlap_stays_separate():
    other = "客戶已經決定停用這套方案並改走另一條收費路徑"
    assert token_jaccard(_BASE, other) < 0.92
    assert not same_claim_meaning(_BASE, _SOURCES, other, _SOURCES)


def test_fold_keeps_the_earliest_and_does_not_chain():
    early = ("c1", "2026-01-01T00:00:00Z", _BASE, _SOURCES)
    later = ("c2", "2026-01-02T00:00:00Z", _BASE + "並", _SOURCES)
    other = ("c3", "2026-01-03T00:00:00Z", "客戶已經決定停用這套方案並改走另一條收費路徑", _SOURCES)
    assert fold_claims([later, early, other]) == {"c2": "c1"}
